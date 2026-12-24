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
    def __init__(self, path=None, timeout=50):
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
        event = dict(time=now(), operation=args[0], args=list(args), status="ERROR")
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
        state = self._call("doctor")
        if not state.get("connected"):
            raise Fault("OFFLINE：桥接未连接，请启动 EDA 专业版")
        if state.get("versionMatch") is False:
            raise Fault("VERSION：客户端与桥接版本不符")
        return {"version": version, "bridge": state.get("bridgeVersion")}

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
            "invoke", "--session", sid, "--code-file", f"backend/{file}.js"
        )

    def inspect(self, sid, expected):
        if self.identity(sid) != expected:
            raise Fault("检查前工程已切换")
        result = self._invoke(sid, "inspect")
        if not result or result.get("identity") != expected:
            raise Fault("检查工程不符")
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

        data = snapshot()
        if not data or data.get("identity") != expected:
            raise Fault("STALE：读取期间工程改变，请刷新")
        # Identity cannot detect edits inside an open document.
        confirm = snapshot()
        if confirm != data or self.identity(sid) != expected:
            raise Fault("STALE：两次读回不一致，请在工程稳定后重试")
        return data


if __name__ == "__main__":
    cli = CLI()
    try:
        print(cli.doctor(), "可用窗口", len(cli.sessions()))
    except Fault as error:
        raise SystemExit(str(error))
