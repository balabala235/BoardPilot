"""Only private, application-owned headless sessions may edit disposable copies."""

import json
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from .changes import manifest
from .cli import CLI, Fault


def project_file(folder: Path):
    files = [folder / k for k, _ in manifest(folder) if k.endswith(".eprj3")]
    if len(files) != 1 or files[0].parent != folder:
        raise Fault("副本必须仅含一个顶层 eprj3")
    return files[0]


def clone(source: Path, destination: Path, files):
    if manifest(source) != files or destination.exists():
        raise Fault("来源已变化或目标已存在")
    shutil.copytree(source, destination, symlinks=True)
    if manifest(destination) != files or manifest(source) != files:
        raise Fault("副本文件与来源不符")
    return project_file(destination)


class Editor:
    def __init__(self, cli: CLI, sid, path):
        if str(UUID(sid)) != sid:
            raise Fault("窗口标识异常")
        self.cli, self.sid, self.path = cli, sid, path

    def owned(self):
        info = next(
            (
                x
                for x in self.cli._call("session", "list")
                if x["sessionId"] == self.sid and x["status"] == "alive"
            ),
            None,
        )
        if not info or info.get("origin") != "cli" or info.get("headless") is not True:
            raise Fault("实验窗口已切换或不再归此任务所有")
        if self.path and Path(info.get("path") or "") != self.path:
            raise Fault("实验窗口路径变化")
        return info

    def invoke(self, script, **args):
        if script not in ("measured", "operate", "catalog", "blank", "library"):
            raise Fault("不支持的操作")
        return self.cli._call(
            "invoke",
            "--session",
            self.sid,
            "--code-file",
            f"backend/{script}.js",
            "--args",
            json.dumps(args, ensure_ascii=False, separators=(",", ":")),
            "--timeout",
            "110000",
        )

    def measure(self, identity):
        for attempt in range(2):
            data = self.invoke("measured", verify=True, project=identity["uuid"])
            if (
                data is None
                and attempt == 0
                and self.cli.identity(self.sid, 5) == identity
            ):
                continue
            if not data or data["identity"] != identity:
                raise Fault("工程身份或目标文档已变化")
            if not data.get("errors"):
                data.pop("timings", None)
                return data
            if attempt or not all(
                e["reason"].split()[-1] in ("SYNC", "DOCUMENT", "INACTIVE")
                for e in data["errors"]
            ):
                raise Fault("读取未完成，请检查原理图同步和 PCB 文档状态")
            time.sleep(1)

    def operate(self, identity, action, guard, **kw):
        self.owned()
        guard()
        value = self.invoke("operate", identity=identity, action=action, **kw)
        if not value or not value.get("ok"):
            raise Fault(
                "EDA 操作未确认：" + str((value or {}).get("error", action))[:120]
            )
        return value


@contextmanager
def session(cli, path=None):
    existing = {v["id"] for v in cli.sessions()}
    result = cli._call(
        "open", *(("--path", path.as_posix()) if path else ()), "--headless"
    )
    if result["sessionId"] in existing:
        raise Fault("官方接口复用了现有窗口，停止操作")
    ed = Editor(cli, result["sessionId"], path)
    ed.owned()
    try:
        if path:
            time.sleep(5)  # the bridge reports alive before the offline window is ready
        yield ed
    finally:
        ed.owned()
        cli._call("session", "close", "--session", ed.sid, "--destroy")
