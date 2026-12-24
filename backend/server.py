import hashlib
import json
import os
import secrets
import socket
import subprocess
import threading
import time
import webbrowser
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import VERSION
from .cli import CLI, ROOT, Fault, now
from .facts import anonymous, build
from .model import Chat, Task, analyse, settings

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
lock = threading.Lock()
cli = CLI()
host = ""
cache = {}
runtime = ROOT / ".runtime"
runtime.mkdir(exist_ok=True)
try:
    commit = (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=3, stderr=subprocess.DEVNULL
        )
        .decode()
        .strip()
    )
except (OSError, subprocess.SubprocessError):
    commit = None


@app.middleware("http")
async def local(request: Request, call_next):
    if (
        request.headers.get("host") != host
        or request.headers.get("origin", "http://" + host) != "http://" + host
        or request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none")
        or (
            request.url.path.startswith("/api/")
            and request.headers.get("x-boardpilot") != "local"
        )
    ):
        return JSONResponse({"error": "仅限本机工作台"}, 403)
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit() or int(size) > 65536:
            return JSONResponse({"error": "请求过大"}, 413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


class Query(BaseModel):
    sid: str = ""
    token: str = ""
    task: Task | None = None
    doc: str = ""
    revision: str = ""
    view: str = "image"
    page: str = ""
    part: str = ""
    net: str = ""


def run(action, q, record):
    if action == "status":
        return dict(
            **cli.doctor(), sessions=cli.sessions(), model=settings(), app=VERSION
        )
    if action == "select":
        cache.clear()
        ident = cli.identity(q.sid, 5)
        token = secrets.token_hex(16)
        cache.update(sid=q.sid, token=token, identity=ident)
        return dict(identity=ident, token=token)
    if not q.token or q.token != cache.get("token") or q.sid != cache.get("sid"):
        raise Fault("STALE：请重新选择工程")
    ident = cache["identity"]
    if action == "read":
        cache.pop("project", None)
        raw = cli.read(q.sid, ident)
        p = build(raw)
        cache["project"] = p
        record.update(revision=p.evidence.revision, facts=anonymous(p), result=p.state)
        return p.model_dump()
    if cli.identity(q.sid) != ident:
        cache.clear()
        raise Fault("STALE：工程已切换，请重新选择")
    if action == "check":
        return dict(identity_valid=True, freshness="UNKNOWN")
    p = cache.get("project")
    if not p:
        raise Fault("NO_DATA")
    if action == "preview":
        if p.evidence.revision != q.revision:
            raise Fault("STALE：快照已变化")
        result = cli.preview(q.sid, p, q)
        if cli.identity(q.sid) != ident:
            raise Fault("STALE：工程已切换")
        return dict(**result, revision=q.revision, captured=now())
    if action == "export":
        fresh = build(cli.read(q.sid, ident))
        if fresh.evidence.revision != p.evidence.revision:
            raise Fault("STALE：快照已变化，请刷新后再导出")
        record.update(revision=fresh.evidence.revision, result="MATCH_AT_READ")
        return anonymous(fresh)
    if action == "analyse" and q.task:
        if not q.task.consent or not settings()["enabled"]:
            raise Fault("MODEL_DISABLED：需要配置模型并确认发送")
        record.update(
            model=settings(),
            revision=p.evidence.revision,
            input_sha256=hashlib.sha256(q.task.model_dump_json().encode()).hexdigest(),
            locks=q.task.locks,
        )
        # Fresh read prevents decisions based on same-project edits.
        fresh = build(cli.read(q.sid, ident))
        if fresh.evidence.revision != p.evidence.revision:
            raise Fault("STALE：工程内容改变，请刷新")
        output = analyse(fresh, q.task, Chat())
        if cli.identity(q.sid) != ident:
            raise Fault("STALE：分析时工程切换")
        record.update(
            model=settings(),
            usage=output["usage"],
            result=output["status"],
            revision=p.evidence.revision,
        )
        return output
    raise Fault("UNKNOWN_ACTION")


@app.post("/api/{action}")
def api(action: str, q: Query):
    if action not in {
        "status",
        "select",
        "read",
        "export",
        "analyse",
        "check",
        "preview",
    }:
        return JSONResponse({"error": "未知操作"}, 404)
    with lock:
        cli.events.clear()
        start = time.monotonic()
        record = dict(
            run_id=uuid4().hex,
            case_id=None,
            experiment_group=None,
            time=now(),
            commit=commit,
            version=VERSION,
            action_type=action,
            model=None,
            usage=None,
            result=None,
            error=None,
        )
        try:
            out = run(action, q, record)
            response = {"data": out}
        except (
            Fault,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
        ) as e:
            reason = (
                str(e) if isinstance(e, Fault) else "DATA_ERROR：无法解析输入或工程数据"
            )
            if (
                action in ("select", "read", "check") and q.token == cache.get("token")
            ) or reason.startswith(
                ("STALE：工程", "STALE：快照", "STALE：两次", "NOT_READY")
            ):
                cache.clear()
            record["error"] = reason
            response = {"error": reason}
        record.update(
            retries=sum(1 for c in cli.events if c.get("retry")),
            changes=None,
            cost=None,
            tokens=None,
        )
        if record["usage"]:
            record.update(record["usage"])
        record.update(ms=round((time.monotonic() - start) * 1000), calls=cli.events)
        with (runtime / "events.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return {
            **response,
            "log": {k: record[k] for k in ("time", "ms", "calls", "run_id")},
        }


from .providers import router

app.include_router(router)


@app.post("/api/tasks/{action}")
def tasks(action: str, request: Request, v: dict):
    from .providers import nonce

    if request.headers.get("x-session") != nonce:
        return {"error": "请刷新页面"}
    try:
        from .agent import dispatch

        return dispatch(action, v, cache, lock, cli)
    except Fault as exc:
        return {"error": str(exc)}
    except Exception:
        return {"error": "请求未完成，请检查字段、工程和服务版本"}


dist = ROOT / "frontend/dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True))


def main():
    global host
    if not (dist / "index.html").exists():
        raise SystemExit("请先运行 scripts\\install.cmd")
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 8765))
        except OSError:
            # Windows 动态端口可能落在浏览器禁止访问的端口上。
            for port in range(8766, 8866):
                try:
                    sock.bind(("127.0.0.1", port))
                    break
                except OSError:
                    continue
            else:
                raise SystemExit("本机 8765 至 8865 端口均无法绑定")
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        url = "http://" + host
        print("BoardPilot", url, " Ctrl+C 退出", flush=True)
        (runtime / "url.txt").write_text(url)
        if not os.environ.get("BOARDPILOT_NO_BROWSER"):
            threading.Timer(1, webbrowser.open, args=(url,)).start()
        uvicorn.Server(uvicorn.Config(app, access_log=False)).run(sockets=[sock])


if __name__ == "__main__":
    main()
