"""嘉立创本地适配器。所有参数由后端构造。"""

import hashlib
import json
import os
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parent.parent


class Fault(Exception):
    pass


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class CLI:
    def __init__(self, path=None, timeout=125):
        self.exe = (
            path
            or os.getenv("BOARDPILOT_CLI")
            or shutil.which("lceda-pro")
            or shutil.which("easyeda-pro")
        )
        self.timeout = timeout
        self.events = []

    def _call(self, *args, plain=False):
        start = time.monotonic()
        event = dict(time=now(), operation=args[0], status="ERROR")
        if "--code-file" in args:
            event["script"] = args[args.index("--code-file") + 1]
        try:
            if not self.exe or not Path(self.exe).is_file():
                raise Fault("CLI_MISSING：未发现专业版，请检查 BOARDPILOT_CLI")
            env = {
                k: v for k, v in os.environ.items() if not k.startswith("BOARDPILOT_")
            }
            proc = subprocess.run(
                [self.exe, *args],
                cwd=ROOT,
                capture_output=True,
                timeout=self.timeout,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            event.update(
                exit=proc.returncode, sha256=hashlib.sha256(proc.stdout).hexdigest()
            )
            raw = proc.stdout.decode("utf-8-sig").strip()
            if plain and not proc.returncode:
                result = raw.splitlines()[0]
            else:
                doc = json.loads(raw)
                if proc.returncode or doc.get("ok") is not True:
                    raise Fault(
                        "CLI_ERROR："
                        + str((doc.get("error") or {}).get("code", "ERROR"))
                        + "，请检查 EDA 窗口或重新检测"
                    )
                result = doc["value"]
            event["status"] = "OK"
            return result
        except subprocess.TimeoutExpired:
            raise Fault("TIMEOUT：CLI 等待超时，请检查编辑器状态") from None
        except (ValueError, KeyError, AttributeError, IndexError, OSError):
            raise Fault("CLI_ERROR：启动失败或返回格式不兼容") from None
        finally:
            event["ms"] = round((time.monotonic() - start) * 1000)
            self.events.append(event)

    def doctor(self):
        version = self._call("--help", plain=True)
        return {"version": version, "bridge": self.check_bridge()}

    def check_bridge(self):
        state = self._call("doctor")
        if not state.get("connected"):
            raise Fault("OFFLINE：桥接未连接，请启动 EDA 专业版")
        if state.get("versionMatch") is False:
            raise Fault("VERSION：客户端与桥接版本不符")
        return state.get("bridgeVersion")

    def sessions(self):
        return [
            {
                "id": x["sessionId"],
                "label": x.get("title") or Path(x.get("path") or "未绑定").stem,
                "headless": x.get("headless"),
            }
            for x in self._call("session", "list")
            if x["status"] == "alive"
        ]

    def _invoke(self, sid, file):
        if str(UUID(sid)) != sid or file not in (
            "identity",
            "snapshot",
            "measured",
            "inspect",
        ):
            raise Fault("INVALID_SESSION")
        return self._call(
            "invoke",
            "--session",
            sid,
            "--code-file",
            f"backend/{file}.js",
            "--timeout",
            str(min(110000, max(1, int(self.timeout * 1000) - 5000))),
        )

    def preview(self, sid, p, q):
        if str(UUID(sid)) != sid or q.view not in ("image", "open", "3d", "fit", "assembly"):
            raise Fault("预览参数无效")
        sch = next((d for d in p.schematics if d.id == q.doc), None)
        doc = sch or next((d for d in p.pcbs if d.id == q.doc), None)
        if not doc or p.evidence.revision != q.revision:
            raise Fault("STALE：快照或文档不符")
        if sch and (
            q.view in ("3d","assembly") or q.net or q.page not in {c.page for c in sch.parts}
        ):
            raise Fault("图页或视图不支持")
        parts = [c for c in doc.parts if not sch or c.page == q.page]
        if q.part and q.part not in {c.id for c in parts}:
            raise Fault("未知器件")
        if q.net and q.net not in {n.name for n in doc.nets}:
            raise Fault("未知网络")
        args = dict(
            project=p.uuid,
            doc=doc.id,
            page=q.page if sch else None,
            view=q.view,
            part=q.part,
            net=q.net,
        )
        if (
            sch
            and q.view == "fit"
            and parts
            and all(c.x != None and c.y != None for c in parts)
        ):
            args["bounds"] = [
                min(c.x for c in parts) - 90,
                max(c.x for c in parts) + 90,
                max(c.y for c in parts) + 90,
                min(c.y for c in parts) - 90,
            ]
        result = self._call(
            "invoke",
            "--session",
            sid,
            "--code-file",
            "backend/preview.js",
            "--args",
            json.dumps(args),
        )
        if (
            not result
            or result.get("project") != p.uuid
            or result.get("doc") != doc.id
            or result.get("target") != (q.page if sch else doc.id)
        ):
            raise Fault("STALE：预览身份不符")
        if q.view in ("image", "fit", "assembly") and not result.get("png", "").startswith(
            "data:image/png;base64,iVBOR"
        ):
            raise Fault("未获得 PNG")
        return result

    def inspect(self, sid, expected):
        if self.identity(sid) != expected:
            raise Fault("检查前工程已切换")
        result = self._invoke(sid, "inspect")
        if not result or result.get("identity") != expected:
            raise Fault("检查工程不符")
        if result.get("error") in ("SYNC", "INACTIVE"):
            raise Fault(
                result["error"] + "：原理图检查未就绪，请确认图页激活和同步状态"
            )
        return result["checks"]

    def identity(self, sid, attempts=1):
        for i in range(attempts):
            if i:
                time.sleep(1.5)
            result = self._invoke(sid, "identity")
            if i and self.events:
                self.events[-1]["retry"] = True
            if result and result.get("uuid") and result.get("documents"):
                return result
        raise Fault("NOT_READY：当前没有已就绪的工程，请等待绑定或打开工程")

    def read(self, sid, expected):
        if self.identity(sid, 4) != expected:
            raise Fault("STALE：工程已切换")

        def snapshot():
            a = self._invoke(sid, "measured")
            if a and "timings" in a:
                timing = a.pop("timings")
                if self.events:
                    self.events[-1]["editor_ms"] = timing
            return a

        good = None
        for attempt in range(2):
            pair = []
            transient = set()
            for _ in range(2):
                data = snapshot()
                if not data or data.get("identity") != expected:
                    raise Fault("STALE：读取期间工程或文档身份改变，请刷新")
                pair.append(data)
                for err in data.get("errors", []):
                    reason = str(err.get("reason", ""))
                    if reason in (
                        "Error: SYNC",
                        "Error: DOCUMENT",
                        "Error: INACTIVE",
                        "SYNC",
                        "DOCUMENT",
                        "INACTIVE",
                    ):
                        transient.add((err["scope"], reason.split()[-1]))
                        if self.events:
                            self.events[-1]["read_error"] = reason.split()[-1]
                    elif "STALE" in reason or "PCB_ID" in reason:
                        raise Fault("STALE：文档身份不符，请重新绑定")
                if not data.get("errors"):
                    if good is not None and good != data:
                        raise Fault("STALE：两次读回内容不一致，请在工程稳定后重试")
                    good = data
            if self.identity(sid) != expected:
                raise Fault("STALE：工程身份改变，请重新绑定")
            if not transient:
                if pair[0] != pair[1]:
                    raise Fault("STALE：两次读回覆盖不一致，请重新读取")
                return pair[0]
            if attempt:
                scopes = "、".join(sorted({kind for kind, _ in transient}))
                if any(reason == "INACTIVE" for _, reason in transient):
                    raise Fault(
                        f"INACTIVE：{scopes} 编辑器暂不可用，请激活原理图后重新读取"
                    )
                if any(reason == "SYNC" for _, reason in transient):
                    raise Fault(
                        f"SYNC：{scopes} 同步未完成，已重试一次，请等待编辑器同步后重新读取"
                    )
                raise Fault(f"NOT_READY：{scopes} 文档未就绪，请确认图页可以正常打开")
            if self.events:
                self.events[-1]["retry"] = True
            time.sleep(1)
            if self.identity(sid) != expected:
                raise Fault("STALE：等待期间工程改变，已停止重试")


if __name__ == "__main__":
    cli = CLI()
    try:
        print(cli.doctor(), "可用窗口", len(cli.sessions()))
    except Fault as error:
        raise SystemExit(str(error))
