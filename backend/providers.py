"""仅后端持有密钥。持久化仅保存 Windows 当前用户 DPAPI 密文。"""

import os, json, time, ctypes as ct, base64, threading, secrets
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from .cli import ROOT, Fault
from .model import settings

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
        self.state = (
            json.loads(path.read_text("utf8"))
            if path.exists()
            else dict(default="", items={})
        )
        for i, p in self.state["items"].items():
            if p.get("sealed"):
                try:
                    v = json.loads(protect(base64.b64decode(p["sealed"]), True))
                    if v[:3] == [i, p["provider"], p["base"]]:
                        self.keys[i] = v[3]
                except Exception:
                    pass

    def update(self, action, v):
        i = v.get("id", "")
        with self.lock:
            items = self.state["items"]
            if i and i not in items:
                raise ValueError()
            if action == "save":
                i = i or uuid4().hex
                p = {k: v[k].strip() for k in ("name", "provider", "model", "base")}
                p["base"] = p["base"].rstrip("/")
                validate(p["base"])
                p["timeout"] = int(v.get("timeout", 45))
                if (
                    not p["name"]
                    or p["provider"] not in BASE
                    or not 3 <= p["timeout"] <= 120
                ):
                    raise ValueError()
                old = items.get(i, {})
                same = all(old.get(k) == p[k] for k in ("provider", "base"))
                key = v.get("key") or (self.keys.get(i, "") if same else "")
                if key and any(key in x for x in [p["name"], p["model"], p["base"]]):
                    raise ValueError()
                self.keys[i] = key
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
                self.stats.pop(i, None)
                self.state["default"] = i
            elif action == "default":
                self.state["default"] = i
            elif action in ("delete", "clear") and i:
                self.keys.pop(i, None)
                self.stats.pop(i, None)
                items[i].pop("sealed", None)
                if action == "delete":
                    items.pop(i)
                    if self.state["default"] == i:
                        self.state["default"] = ""
            else:
                raise ValueError()
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state), "utf8")
            tmp.replace(self.path)

    def current(self):
        with self.lock:
            i = self.state["default"]
            if i:
                p = self.state["items"][i].copy()
                p.pop("sealed", None)
                return p, self.keys.get(i, "")
            env = settings()
            if not env["enabled"]:
                raise Fault("请先配置模型")
            return dict(
                provider="Ollama" if env["provider"] == "ollama" else "自定义",
                model=env["model"],
                timeout=60,
                base=(os.getenv("BOARDPILOT_URL") or BASE["Ollama"]).rstrip("/"),
                name="环境变量",
            ), os.getenv("BOARDPILOT_KEY", "") if env["remote"] else ""

    def public(self):
        with self.lock:
            try:
                active = self.current()[0]
            except Fault:
                active = None
            return dict(
                bases=BASE,
                active=active,
                selected=self.state["default"],
                items=[
                    dict(
                        {k: v for k, v in p.items() if k != "sealed"},
                        id=i,
                        hasKey=bool(self.keys.get(i)),
                        remember=bool(p.get("sealed")),
                        stats=self.stats.get(i, {}),
                    )
                    for i, p in self.state["items"].items()
                ],
            )


registry = Registry(ROOT / ".runtime" / "models.json")
router = APIRouter()
nonce = secrets.token_urlsafe()


def call(p, key, messages=None, limit=800, timeout=None):
    base = p["base"]
    validate(base)
    local = p["provider"] == "Ollama"
    if not local and not key:
        raise Fault("缺少密钥")
    if messages and not p["model"]:
        raise Fault("请填写型号")
    start = time.monotonic()
    with registry.lock:
        i = registry.state["default"]
        stat = registry.stats.setdefault(i, {"calls": 0})
        stat["calls"] += 1
        stat["state"] = "失败"
    try:
        with httpx.Client(
            trust_env=False, timeout=timeout or p["timeout"], follow_redirects=False
        ) as client:
            headers = {"Authorization": "Bearer " + key} if key else {}
            if not messages:
                r = client.get(
                    base + ("/api/tags" if local else "/models"), headers=headers
                )
            else:
                body = dict(model=p["model"], messages=messages, stream=False)
                if local:
                    body.update(format="json", options={"num_predict": limit})
                else:
                    body.update(
                        response_format={"type": "json_object"},
                        **{
                            (
                                "max_completion_tokens"
                                if p["provider"] == "OpenAI"
                                else "max_tokens"
                            ): limit
                        },
                    )
                r = client.post(
                    base + ("/api/chat" if local else "/chat/completions"),
                    headers=headers,
                    json=body,
                )
            if r.status_code != 200:
                raise Fault("HTTP " + str(r.status_code))
            if key and key in r.text:
                raise Fault("响应包含敏感内容，已拒收")
            a = r.json()
            if not messages:
                out = [
                    str(x["name" if local else "id"])[:120]
                    for x in a["models" if local else "data"][:500]
                ]
                tokens = None
            else:
                out = (
                    a["message"]["content"]
                    if local
                    else a["choices"][0]["message"]["content"]
                )
                tokens = (
                    a.get("prompt_eval_count", 0) + a.get("eval_count", 0)
                    if local
                    else (a.get("usage") or {}).get("total_tokens")
                )
                if type(tokens) != int or tokens <= 0:
                    tokens = None
                if not isinstance(out, str):
                    raise ValueError()
            stat.update(state="成功", tokens=tokens)
            return out, tokens
    except Fault:
        raise
    except httpx.TimeoutException:
        raise Fault("请求超时") from None
    except Exception:
        raise Fault("连接失败或协议不兼容") from None
    finally:
        stat["ms"] = round((time.monotonic() - start) * 1000)


@router.post("/api/local/{action}")
def manage(action: str, request: Request, v: dict):
    try:
        if action == "init":
            return dict(**registry.public(), nonce=nonce)
        if request.headers.get("x-session") != nonce:
            raise Fault("请刷新页面")
        extra = {}
        if action in ("list", "test"):
            p, key = registry.current()
            if v.get("active") != p or v.get("consent") is not True:
                raise Fault("请重新确认发送目标")
            if action == "list":
                extra["models"] = call(p, key)[0]
            else:
                raw, _ = call(
                    p, key, [dict(role="user", content='Return JSON {"ok":true}')], 64
                )
                if json.loads(raw).get("ok") is not True:
                    raise Fault("未通过 JSON 测试")
        else:
            registry.update(action, v)
        return dict(**registry.public(), **extra)
    except Fault as e:
        return {"error": str(e)}
    except Exception:
        return {"error": "配置或响应无效，请检查地址、型号和超时"}
