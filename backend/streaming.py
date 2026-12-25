"""只组装协议，不调工具。错误采用安全短语映射，不回显用户负载。"""

import json
import re
import threading
import socket
from contextlib import contextmanager
from .cli import Fault


class NeedsStream(Fault):
    pass


def failure(status, text, key):
    prefix = f"HTTP {status}" if status else "流内错误"
    if key and text.strip() == key:
        raise Fault(prefix)
    try:
        obj = json.loads(text)
        err = obj.get("error", obj)
        text = err.get("message", "") if isinstance(err, dict) else str(err)
    except (ValueError, AttributeError):
        pass
    text = str(text).lower()[:8192]
    if status in (400, 422) and re.search(
        r"requires? streaming generation|stream(?:ing)? (?:must be|is required to be) (?:set to )?true|set [\x22\x27\x60]?stream[\x22\x27\x60]? to true|only supports streaming|streaming is required|必须(?:启用|使用)流式",
        text,
    ):
        raise NeedsStream(prefix + " · 服务要求流式生成（stream=true）")
    for pattern, reason in [
        ("response_format|json_object", "服务拒绝 JSON 输出格式参数"),
        ("max_completion_tokens|max_tokens", "生成长度参数不兼容"),
        ("context_length|context length", "上下文过长"),
        ("invalid api key|invalid_api_key|unauthorized", "认证失败"),
        ("model_not_found|model not found", "模型不可用"),
        ("quota|insufficient balance", "额度或余额不足"),
        ("rate.limit|too many requests", "请求频率受限"),
        ("stream", "流式参数或服务异常"),
    ]:
        if re.search(pattern, text):
            raise Fault(prefix + " · " + reason)
    reason = {
        400: "请求参数被拒绝",
        401: "认证失败",
        403: "权限不足",
        404: "模型或接口不存在",
        429: "请求受限",
    }.get(status, "服务返回错误")
    raise Fault(prefix + " · " + reason + "（未识别详情已隐藏）")


@contextmanager
def interruptible(guard):
    """在同步客户端等待下一块时也响应取消和总时限。"""
    sock = None

    def trace(name, info):
        nonlocal sock
        if name.endswith(("connect_tcp.complete", "start_tls.complete")):
            stream = info.get("return_value")
            if stream:
                sock = stream.get_extra_info("socket")
        if name.endswith("send_request_headers.started"):
            guard()

    def bind(request):
        request.extensions["trace"] = trace
        guard()

    stopped = threading.Event()
    error = []

    def watch():
        while not stopped.wait(0.1):
            try:
                guard()
            except Fault as exc:
                error.append(exc)
                if sock:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                break

    worker = threading.Thread(target=watch, daemon=True)
    worker.start()
    try:
        yield bind
    finally:
        stopped.set()
        worker.join()
        if error:
            raise error[0] from None


def packets(response, local, guard):
    """httpx 先增量解码 UTF-8，再按 SSE 空行或 NDJSON 行分帧。"""
    response.encoding = "utf-8"
    data = []
    event = ""
    size = 0
    for line in response.iter_lines():
        guard()
        size += len(line)
        if size > 2000000 or "\ufffd" in line:
            raise Fault("流过大或编码异常")
        if local:
            if line.strip():
                yield line
        elif not line:
            if event == "error":
                failure(None, "\n".join(data), "")
            if data:
                yield "\n".join(data)
            event = ""
            data = []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))


def preview(raw, key):
    # 只显示显式公开的摘要前缀，永不显示 reasoning、工具参数或部分方案。
    match = re.match(r'^\s*\{\s*"summary"\s*:\s*"((?:[^"\\]|\\.)*)', raw)
    if not match:
        return ""
    try:
        value = json.loads('"' + match[1] + '"')
    except ValueError:
        return ""
    if key:
        if key in value:
            return ""
        for n in range(min(len(value), len(key) - 1), 0, -1):
            if value.endswith(key[:n]):
                value = value[:-n]
                break
    return value[:1000]


def decode(response, local, key, stats, guard, progress, received=lambda: None):
    pieces = []
    tool = ""
    args = ""
    end = False
    finish = None
    tokens = None

    for line in packets(response, local, guard):
        if line.strip() == "[DONE]" and not local:
            end = True
            break
        try:
            obj = json.loads(line)
        except ValueError:
            raise Fault("流式 JSON 损坏或不完整") from None
        if not isinstance(obj, dict):
            raise Fault("流式事件格式异常")
        if obj.get("error") or obj.get("type") == "error":
            failure(None, line, key)
        if (
            obj.get("choices")
            or obj.get("message")
            or obj.get("done")
            or obj.get("usage")
        ):
            received()
        if local:
            part = obj.get("message") or {}
            if obj.get("done") is True:
                finish = obj.get("done_reason", "stop")
                end = True
                if all(
                    type(obj.get(k)) == int for k in ("prompt_eval_count", "eval_count")
                ):
                    tokens = obj["prompt_eval_count"] + obj["eval_count"]
        else:
            usage = obj.get("usage") or {}
            cached = (usage.get("prompt_tokens_details") or {}).get(
                "cached_tokens", usage.get("prompt_cache_hit_tokens")
            )
            if type(cached) == int:
                stats["cached"] = cached
            if type(usage.get("total_tokens")) == int:
                tokens = usage["total_tokens"]
            if not obj.get("choices"):
                continue
            choice = obj["choices"][0]
            if (
                len(obj["choices"]) != 1
                or choice.get("index", 0) != 0
                or finish is not None
            ):
                raise Fault("多候选或结束后仍有数据")
            part = choice.get("delta") or {}
            finish = choice.get("finish_reason")
        if finish not in (None, "stop", "tool_calls"):
            raise Fault("模型生成被截断或拒绝")
        chunk = part.get("content") or ""
        if not isinstance(chunk, str):
            raise Fault("非文本响应")
        if chunk:
            pieces.append(chunk)
            progress(preview("".join(pieces), key))
        calls = part.get("tool_calls") or []
        for c in calls:
            if len(calls) != 1 or c.get("index", 0) != 0:
                raise Fault("不支持并行工具请求")
            fn = c["function"]
            tool += fn.get("name") or ""
            fragment = fn.get("arguments", "")
            args += json.dumps(fragment) if isinstance(fragment, dict) else fragment
        if end:
            break
    guard()
    if not end or finish is None:
        raise Fault("流式响应不完整，缺少结束事件")
    raw = "".join(pieces)
    if tool or args or finish == "tool_calls":
        if not tool or raw.strip() or (not local and finish != "tool_calls"):
            raise Fault("不完整或混合的工具请求")
        from .design import Step, TOOLS

        try:
            values = json.loads(args)
            if not isinstance(values, dict) or "action" in values or tool not in TOOLS:
                raise ValueError()
            raw = Step(action=tool, **values).model_dump_json()
        except (ValueError, TypeError):
            raise Fault("工具名称或完整参数无效") from None
        stats["tools"] = "已解析单工具请求"
    if not raw.strip():
        raise Fault("流式响应没有可展示内容")
    return raw, tokens
