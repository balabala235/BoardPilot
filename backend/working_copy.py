"""Open only local working copies. Neither files nor CLI arguments come from the model."""

import json
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from .acceptance import canonical
from .changes import manifest
from .cli import CLI, Fault
from .meter import safe_path
from .native import clone, project_file, session


def editable(root, key, source, files):
    # One durable copy per delivery. A missing marker means an interrupted copy
    # or an unknown directory. Never "repair" it by overwriting the user's edits.
    parent = root / "edits" / key
    target = parent / "Board"
    marker = parent / "origin.json"
    safe_path(marker)
    safe_path(target)
    if canonical(manifest(source)) != canonical(files):
        raise Fault("来源工程已变化，请重新核对")
    origin = canonical({"id": key, "files": files})
    if not parent.exists():
        parent.mkdir(parents=True, exist_ok=False)
        path = clone(source, target, tuple(map(tuple, files)))
        with marker.open("x", encoding="utf8") as f:
            f.write(origin)
        return path
    if not marker.is_file() or marker.read_text("utf8") != origin:
        raise Fault("工作副本来源无法确认，已保留目录，未覆盖文件")
    path = project_file(target)
    if path.name != project_file(source).name:
        raise Fault("工作副本入口已变化，请手动核对")
    return path


def open_visible(path):
    safe_path(path)
    cli = CLI()
    sessions = cli._call("session", "list")
    matches = [
        x
        for x in sessions
        if x.get("status") == "alive" and Path(x.get("path") or "") == path
    ]
    if len(matches) > 1:
        raise Fault("存在多个相同工程窗口，请在顶部手动选择")
    opened = (
        matches[0]
        if matches
        else cli._call("open", "--path", path.as_posix(), "--no-headless")
    )
    if (
        not opened
        or opened.get("headless") is not False
        or not opened.get("sessionId")
        or Path(opened.get("path") or "") != path
    ):
        raise Fault("未确认可见副本窗口，请先刷新窗口并核对路径，勿重复打开")
    return {
        "ok": True,
        "session": opened["sessionId"],
        "path": str(path),
        "reused": bool(matches),
    }


class ImportedWindow:
    """One owned, background copy per local service. Never adopt a listed window."""

    def __init__(self):
        self.stack = ExitStack()
        self.current = None

    def open(self, path):
        with ExitStack() as pending:
            ed = pending.enter_context(session(CLI(), path))
            ed.cli.identity(ed.sid, 5)
            ed.owned()
            if self.current:
                self.close(self.current["session"])
            self.stack = pending.pop_all()
            self.current = {"session": ed.sid, "path": str(path)}
            return self.current

    def close(self, sid):
        if not self.current or sid != self.current["session"]:
            raise Fault("后台副本已切换，未关闭其他窗口")
        self.current = None
        self.stack.close()  # session() checks CLI origin, headless flag and exact path.


background = ImportedWindow()


def choose_project():
    # Keep the native desktop dialog on its own main thread. No web-provided
    # path and no general shell or editor script interface.
    script = Path(__file__).with_name("choose_project.py")
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(script)],
            capture_output=True,
            check=True,
            timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        value = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise Fault("未能使用本机文件选择器，可在专业版打开后连接已有窗口") from None
    return Path(value) if value else None


def import_project(root, project):
    """Only copy a self-contained folder project; reject mixed user directories."""
    folder = project.parent
    if (
        project.suffix.lower() != ".eprj3"
        or not folder.name
        or project.as_posix().startswith("//")
        or root.is_relative_to(folder)
    ):
        raise Fault("请选择独立目录中的本机 .eprj3 工程")
    safe_path(project)
    if not project.is_file():
        raise Fault("所选工程文件已不存在")

    def check_directory(directory):
        for path in directory.iterdir():
            safe_path(path)
            if path.is_dir():
                if directory == folder and path.name.lower() not in ("sch", "pcb"):
                    raise Fault("工程目录含其他文件夹，请改用已有 EDA 窗口")
                check_directory(path)
            elif not (
                path == project
                or path == folder / "eprj3-intro.md"
                or path.suffix.lower() in (".esch2", ".epcb2", ".ecfg")
            ):
                raise Fault("工程目录含其他文件，未导入。可连接已有 EDA 窗口")

    check_directory(folder)
    files = manifest(folder)
    if not any(k.endswith((".esch2", ".epcb2")) for k, _ in files):
        raise Fault("没有找到配套原理图或 PCB 文件")
    destination = root / "imports" / uuid4().hex / folder.name
    safe_path(destination)
    return clone(folder, destination, files)
