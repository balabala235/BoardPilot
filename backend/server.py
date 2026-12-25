import json
import os
import secrets
import shutil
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
from .model import settings
from .runtime import DATA, exclusive, instance_url

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
lock = threading.Lock()
cli = CLI()
host = ""
cache = {}
runtime = DATA
instance = {}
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
    doc: str = ""
    revision: str = ""
    view: str = "image"
    page: str = ""
    part: str = ""
    net: str = ""


@app.get("/api/instance")
def instance_status():
    return instance


def run(action, q, record):
    if action == "status":
        from .working_copy import background

        return dict(
            **cli.doctor(),
            sessions=cli.sessions(),
            model=settings(),
            app=VERSION,
            imported=background.current,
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
    raise Fault("UNKNOWN_ACTION")


@app.post("/api/{action}")
def api(action: str, q: Query):
    if action == "analyse":
        return JSONResponse(
            {"error": "单次分析入口已停用，请通过工作台 /api/tasks/start 授权任务"}, 410
        )
    if action not in {
        "status",
        "select",
        "read",
        "export",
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
        from .workbench import dispatch

        if (
            action == "start"
            and v.get("kind") != "native"
            and (v.get("mode") == "从零设计" or v.get("source"))
        ):
            # No dependency on the user's editor or its discovery lock.
            return dispatch(action, v, {}, threading.Lock(), CLI())
        if action == "start" and v.get("kind") != "native":
            with lock:
                return dispatch(action, v, cache, lock, cli)
        return dispatch(action, v, cache, lock, cli)
    except Fault as exc:
        return {"error": str(exc)}
    except Exception:
        return {"error": "请求未完成，请检查字段、工程和服务版本"}


@app.post("/api/execution/{action}")
def execution(action: str, request: Request, v: dict):
    # Preserve historical URLs without an independent grant path.
    return tasks(action, request, dict(v, kind="native"))


dist = ROOT / "frontend/dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True))


def main():
    with exclusive(runtime) as owner:
        if owner:
            serve()
            return
        for _ in range(8):
            url = instance_url(runtime)
            if url:
                print("BoardPilot 已在运行", url, "更新版本请先退出原服务")
                if not os.environ.get("BOARDPILOT_NO_BROWSER"):
                    webbrowser.open(url)
                return
            time.sleep(0.25)
        raise SystemExit("用户数据目录已被占用，无法核实实例，请等待原服务启动或退出")


def serve():
    global host
    index = dist / "index.html"
    if not index.exists():
        raise SystemExit("请先运行 scripts\\install.cmd")
    sources = [
        f
        for f in dist.parent.iterdir()
        if f.suffix in {".tsx", ".ts", ".html", ".css", ".json"}
    ]
    if any(f.stat().st_mtime_ns > index.stat().st_mtime_ns for f in sources):
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm or not (dist.parent / "node_modules").exists():
            raise SystemExit(
                "前端已更新，请先在 frontend 中准备依赖并运行 npm run build"
            )
        print("前端已更新，使用本机依赖构建…", flush=True)
        subprocess.run([npm, "run", "build"], cwd=dist.parent, check=True)
    with socket.socket() as sock:
        try:
            preferred = json.loads((runtime / "instance.json").read_text("utf8"))[
                "port"
            ]
        except (OSError, ValueError, TypeError, KeyError):
            preferred = 8765
        ports = list(range(8765, 8866))
        if type(preferred) is int and preferred in ports:
            ports.remove(preferred)
            ports.insert(0, preferred)
        for port in ports:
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
        instance.update(instance=uuid4().hex, port=port, commit=commit, app=VERSION)
        tmp = runtime / "instance.tmp"
        tmp.write_text(json.dumps(instance), "utf8")
        tmp.replace(runtime / "instance.json")
        if not os.environ.get("BOARDPILOT_NO_BROWSER"):
            threading.Timer(1, webbrowser.open, args=(url,)).start()
        try:
            uvicorn.Server(uvicorn.Config(app, access_log=False)).run(sockets=[sock])
        finally:
            from .working_copy import background

            if background.current:
                background.close(background.current["session"])


if __name__ == "__main__":
    main()
