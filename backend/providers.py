"""仅后端持有密钥。持久化仅保存 Windows 当前用户 DPAPI 密文。"""

import os, json, time, ctypes as ct, base64, threading, secrets
from urllib.parse import urlsplit
from uuid import uuid4
import httpx
from fastapi import APIRouter, Request
from .cli import Fault
from .runtime import DATA
from copy import deepcopy
from .model import settings

FIRST_DATA_SECONDS = 210
IDLE_SECONDS = 75
BASE = {
    "OpenAI": "https://api.openai.com/v1",
    "DeepSeek": "https://api.deepseek.com",
    "通义千问": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "Ollama": "http://127.0.0.1:11434",
    "自定义": "",
}


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def protect(data, decode=False):
    buf = ct.create_string_buffer(data)
    src = Blob(len(data), ct.addressof(buf))
    out = Blob()
    fn = (
        ct.windll.crypt32.CryptUnprotectData
        if decode
        else ct.windll.crypt32.CryptProtectData
    )
    if not fn(ct.byref(src), None, None, None, None, 1, ct.byref(out)):
        raise OSError()
    try:
        return ct.string_at(out.data, out.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(out.data))


def validate(base):
    u = urlsplit(base)
    if (
        not u.hostname
        or u.username is not None
        or u.password is not None
        or u.query
        or u.fragment
        or "\\" in base
        or any(x.isspace() for x in base)
        or "%" in base
    ):
        raise ValueError()
    if u.scheme != "https" and not (
        u.scheme == "http" and u.hostname in ("127.0.0.1", "::1")
    ):
        raise ValueError()
    if httpx.URL(base).host != u.hostname:
        raise ValueError()


class Registry:
    def __init__(self, path):
        self.path = path
        self.keys = {}
        self.stats = {}
        self.lock = threading.RLock()
        self.epoch = uuid4().hex
        self.unavailable = False
        try:
            self.state = (
                json.loads(path.read_text("utf8"))
                if path.exists()
                else dict(default="", items={})
            )
            items = self.state["items"]
            if not isinstance(items, dict) or any(
                not isinstance(p, dict) for p in items.values()
            ):
                raise ValueError()
            if self.state["default"] and self.state["default"] not in items:
                raise ValueError()
        except (OSError, ValueError, KeyError, TypeError):
            self.state = dict(default="", items={})
            self.unavailable = True

    def _key(self, i, p):
        if i not in self.keys and p.get("sealed"):
            try:
                v = json.loads(protect(base64.b64decode(p["sealed"]), True))
                if v[:3] != [i, p["provider"], p["base"]]:
                    raise ValueError()
                self.keys[i] = v[3]
            except Exception:
                raise Fault("当前账户无法解密该配置，请重新填写或清除密钥") from None
        return self.keys.get(i, "")

    def update(self, action, v):
        i = v.get("id", "")
        with self.lock:
            if self.unavailable:
                raise Fault("配置损坏，已保护原文件，请先恢复 models.json")
            if (
                self.path.exists()
                and json.loads(self.path.read_text("utf8")) != self.state
            ):
                raise Fault("配置已由其它实例更新，请重启当前服务再保存")
            state = deepcopy(self.state)
            items = state["items"]
            keys = self.keys.copy()
            if i and i not in items:
                raise ValueError()
            if action == "save":
                i = i or uuid4().hex
                p = {k: v[k].strip() for k in ("name", "provider", "model", "base")}
                p["base"] = p["base"].rstrip("/")
                validate(p["base"])
                p["output"] = v.get("output", "auto")
                if p["output"] not in ("auto", "stream", "plain"):
                    raise ValueError()
                p["timeout"] = int(v.get("timeout", 300))
                if (
                    not p["name"]
                    or p["provider"] not in BASE
                    or not 3 <= p["timeout"] <= 300
                ):
                    raise ValueError()
                old = items.get(i, {})
                same = all(old.get(k) == p[k] for k in ("provider", "base"))
                key = v.get("key") or (self._key(i, old) if same else "")
                if key and any(key in x for x in [p["name"], p["model"], p["base"]]):
                    raise ValueError()
                keys[i] = key
                if key and v.get("remember") is True:
                    try:
                        p["sealed"] = base64.b64encode(
                            protect(
                                json.dumps([i, p["provider"], p["base"], key]).encode()
                            )
                        ).decode()
                    except Exception:
                        p["fallback"] = True
                items[i] = p
                state["default"] = i
            elif action == "default":
                state["default"] = i
            elif action in ("delete", "clear") and i:
                keys.pop(i, None)
                items[i].pop("sealed", None)
                if action == "delete":
                    items.pop(i)
                    if state["default"] == i:
                        state["default"] = ""
            else:
                raise ValueError()
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state), "utf8")
            tmp.replace(self.path)
            self.state, self.keys = state, keys
            self.epoch = uuid4().hex
            if action != "default":
                self.stats.pop(i, None)

    def current(self, resolve=True):
        with self.lock:
            if self.unavailable:
                raise Fault("配置损坏，已保护原文件，请先恢复 models.json")
            i = self.state["default"]
            if i:
                p = self.state["items"][i].copy()
                p.pop("sealed", None)
                p.update(profile_id=i, epoch=self.epoch)
                return p, self._key(i, self.state["items"][i]) if resolve else ""
            env = settings()
            if not env["enabled"]:
                raise Fault("请先配置模型")
            return dict(
                provider="Ollama" if env["provider"] == "ollama" else "自定义",
                model=env["model"],
                timeout=60,
                base=(os.getenv("BOARDPILOT_URL") or BASE["Ollama"]).rstrip("/"),
                name="环境变量",
                epoch=self.epoch,
                output=os.getenv("BOARDPILOT_OUTPUT", "auto"),
            ), os.getenv("BOARDPILOT_KEY", "") if env["remote"] and resolve else ""

    def public(self):
        with self.lock:
            try:
                active = self.current(resolve=False)[0]
            except Fault:
                active = None
            return dict(
                bases=BASE,
                unavailable=self.unavailable,
                active=active,
                selected=self.state["default"],
                items=[
                    dict(
                        {k: v for k, v in p.items() if k != "sealed"},
                        id=i,
                        hasKey=bool(self.keys.get(i) or p.get("sealed")),
                        remember=bool(p.get("sealed")),
                        stats=self.stats.get(i, {}),
                    )
                    for i, p in self.state["items"].items()
                ],
            )


registry = Registry(DATA / "models.json")
router = APIRouter()
nonce = secrets.token_urlsafe()


def call(
    p,
    key,
    messages=None,
    limit=800,
    timeout=None,
    *,
    retry=None,
    guard=lambda: None,
    progress=lambda _: None,
    timing=None,
):
    from .streaming import decode, failure, NeedsStream, interruptible
    from .meter import attempt_record

    base = p["base"]
    validate(base)
    local = p["provider"] == "Ollama"
    if not local and not key:
        raise Fault("缺少密钥")
    if messages and not p["model"]:
        raise Fault("请填写型号")
    start = time.monotonic()
    deadline = start + (timeout or p["timeout"])
    metrics = timing if timing is not None else {}
    last = None

    def check():
        guard()
        now = time.monotonic()
        if now >= deadline:
            raise Fault("请求超时：已达单次总时限")
        if last is None and now - start >= FIRST_DATA_SECONDS:
            raise Fault("首次响应超时：210 秒未收到有效数据")
        if last is not None and now - last >= IDLE_SECONDS:
            raise Fault("流式空闲超时：75 秒无有效数据")

    def received():
        nonlocal last
        check()
        last = time.monotonic()
        ms = round((last - start) * 1000)
        metrics.setdefault("first_data_ms", ms)
        metrics.update(last_data_ms=ms, phase="接收模型输出")

    with registry.lock:
        i = registry.state["default"]
        if i and any(
            registry.state["items"][i].get(k) != p.get(k)
            for k in ("provider", "base", "model", "name")
        ):
            i = ""
        stat = registry.stats.setdefault(i, {"calls": 0})
    mode = p.get("output", "auto")
    streaming = mode == "stream" or mode == "auto" and stat.get("required", False)
    field = "inference" if messages else "listing"
    stat[field] = "失败"
    if messages:
        stat.update(first=None, tokens=None, structured="未验证")

    def record_first(response):
        if messages:
            stat["first"] = round((time.monotonic() - start) * 1000)
            metrics.update(header_ms=stat["first"], phase="等待首个有效数据")

    try:
        headers = {"Authorization": "Bearer " + key} if key else {}
        for attempt in range(2):
            check()
            metrics.update(phase="等待响应头", stream=streaming)
            with (
                interruptible(check) as bind,
                httpx.Client(
                    trust_env=False,
                    timeout=max(0.01, deadline - time.monotonic()),
                    follow_redirects=False,
                    event_hooks={"request": [bind], "response": [record_first]},
                ) as client,
                attempt_record() as receipt,
            ):
                stat["calls"] = stat.get("calls", 0) + 1
                if not messages:
                    r = client.get(
                        base + ("/api/tags" if local else "/models"), headers=headers
                    )
                    if r.status_code != 200:
                        failure(r.status_code, r.text, key)
                    a = r.json()
                    names = [
                        str(x["name" if local else "id"])[:120]
                        for x in a["models" if local else "data"][:500]
                    ]
                    if key and any(key in x for x in names):
                        raise Fault("响应包含敏感内容")
                    stat[field] = "成功"
                    receipt["ok"] = True
                    return names, None
                body = dict(model=p["model"], messages=messages, stream=streaming)
                if local:
                    body.update(format="json", options={"num_predict": limit})
                else:
                    body["response_format"] = {"type": "json_object"}
                    body[
                        "max_completion_tokens"
                        if p["provider"] == "OpenAI"
                        else "max_tokens"
                    ] = limit
                url = base + ("/api/chat" if local else "/chat/completions")
                if streaming:
                    stat.pop("cached", None)
                    stat["streaming"] = "本次未完成"
                    with client.stream("POST", url, headers=headers, json=body) as r:
                        if r.status_code != 200:
                            r.read()
                            failure(r.status_code, r.text, key)
                        out, tokens = decode(
                            r, local, key, stat, check, progress, received
                        )
                    metrics["cached"] = stat.get("cached")
                    stat["streaming"] = "已接收完整流"
                else:
                    r = client.post(url, headers=headers, json=body)
                    if r.status_code != 200:
                        try:
                            failure(r.status_code, r.text, key)
                        except NeedsStream:
                            stat["required"] = True
                            if attempt or mode != "auto" or retry is None:
                                raise
                            check()
                            retry()
                            streaming = True
                            continue
                    received()
                    if key and key in r.text:
                        raise Fault("响应包含敏感内容，已拒收")
                    a = r.json()
                    if a.get("error"):
                        failure(None, r.text, key)
                    if local:
                        if (
                            a.get("done") is not True
                            or a.get("done_reason", "stop") != "stop"
                            or a["message"].get("tool_calls")
                        ):
                            raise Fault("非流式响应不完整")
                        out = a["message"]["content"]
                        tokens = (
                            a["prompt_eval_count"] + a["eval_count"]
                            if all(
                                type(a.get(k)) is int and a[k] >= 0
                                for k in ("prompt_eval_count", "eval_count")
                            )
                            else None
                        )
                    else:
                        if len(a["choices"]) != 1:
                            raise Fault("非流式响应必须为单一候选")
                        choice = a["choices"][0]
                        if (
                            choice.get("finish_reason") != "stop"
                            or choice.get("index", 0) != 0
                            or choice["message"].get("tool_calls")
                            or choice["message"].get("refusal")
                        ):
                            raise Fault("非流式响应被截断或不完整")
                        out = choice["message"]["content"]
                        tokens = (a.get("usage") or {}).get("total_tokens")
                check()
                if not isinstance(out, str) or not out.strip():
                    raise Fault("空响应")
                if key and key in out:
                    raise Fault("响应包含敏感内容，已拒收")
                if type(tokens) != int or tokens <= 0:
                    tokens = None
                stat.update(inference="成功", tokens=tokens)
                receipt.update(ok=True, tokens=tokens)
                try:
                    parsed = json.loads(out)
                    if key and key in json.dumps(parsed, ensure_ascii=False):
                        raise Fault("响应包含敏感内容，已拒收")
                    stat["structured"] = (
                        "JSON 对象通过" if isinstance(parsed, dict) else "未通过"
                    )
                except ValueError:
                    stat["structured"] = "未通过"
                return out, tokens
    except Fault:
        raise
    except httpx.TimeoutException:
        check()
        raise Fault("请求超时：网络等待超限") from None
    except httpx.HTTPError:
        raise Fault("网络中断或连接失败，未采纳结果") from None
    except Exception:
        raise Fault("响应格式或协议不兼容") from None
    finally:
        metrics["total_ms"] = round((time.monotonic() - start) * 1000)
        stat["ms" if messages else "list_ms"] = metrics["total_ms"]


@router.post("/api/local/{action}")
def manage(action: str, request: Request, v: dict):
    try:
        if action == "init":
            return dict(**registry.public(), nonce=nonce)
        if request.headers.get("x-session") != nonce:
            raise Fault("请刷新页面")
        extra = {}
        if action in ("list", "test"):
            if (
                v.get("consent") is not True
                or v.get("active") != registry.current(resolve=False)[0]
            ):
                raise Fault("请重新确认发送目标")
            p, key = registry.current()

            def guard():
                if p != v["active"] or registry.current() != (p, key):
                    raise Fault("发送目标或授权已改变，请重新确认")

            if action == "list":
                extra["models"] = call(p, key, guard=guard)[0]
            else:

                def allow_retry():
                    if v.get("maxCalls") != 2 or registry.current() != (p, key):
                        raise Fault("服务要求流式生成，请改用流式或授权额外一次请求")

                raw, _ = call(
                    p,
                    key,
                    [dict(role="user", content='Return JSON {"ok":true}')],
                    64,
                    retry=allow_retry,
                    guard=guard,
                )
                if (
                    registry.stats.get(registry.state["default"], {}).get("structured")
                    != "JSON 对象通过"
                    or json.loads(raw).get("ok") is not True
                ):
                    raise Fault("未通过 JSON 测试")
        else:
            registry.update(action, v)
        return dict(**registry.public(), **extra)
    except Fault as e:
        return {"error": str(e)}
    except Exception:
        return {"error": "配置或响应无效，请检查地址、型号和超时"}
