"""Optional per-workspace HTTP budget. Reserve durably before transport, even on retries."""

import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT

from .cli import Fault, now
from .runtime import DATA


def workspace():
    file = DATA / "workspace.txt"
    name = os.getenv("BOARDPILOT_WORKSPACE") or (
        file.read_text("utf8").strip() if file.exists() else ""
    )
    if not name:
        return None
    root = Path(name)
    safe_path(root)
    if not root.is_dir() or not root.name:
        raise Fault("执行目录失效")
    return root


def safe_path(path):
    if not path.is_absolute() or ".." in path.parts:
        raise Fault("实验目录不合法")
    for x in (*reversed(path.parents), path):
        if x.is_symlink() or (
            x.exists()
            and getattr(x.lstat(), "st_file_attributes", 0)
            & FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise Fault("实验目录不允许链接或重解析点")
        if x.exists() and x.is_file() and x.stat().st_nlink != 1:
            raise Fault("不允许共享文件")


def policy(root):
    file = root / "limits.json"
    safe_path(file)
    cfg = json.loads(file.read_text("utf8"))
    phase = cfg["phase"]
    if cfg["confirmed"] is not True or phase not in cfg["limits"]:
        raise Fault("平台消费硬限制尚未确认，模型请求已暂停")
    return phase, cfg["limits"][phase], cfg["total"]


@contextmanager
def attempt_record():
    root = workspace()
    row = {"ok": False, "tokens": None}
    if root is None:
        yield row
        return
    file = root / "requests.sqlite"
    safe_path(file)
    start = time.monotonic()
    with closing(sqlite3.connect(file)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS calls(id INTEGER PRIMARY KEY, phase TEXT, sent TEXT, outcome TEXT, tokens INTEGER, ms INTEGER)"
        )
        with db:
            db.execute("BEGIN IMMEDIATE")
            phase, limit, total = policy(root)
            n, k = db.execute(
                "SELECT count(*),count(CASE WHEN phase=? THEN 1 END) FROM calls",
                (phase,),
            ).fetchone()
            if type(limit) != int or type(total) != int or n >= total or k >= limit:
                raise Fault("本阶段或累计模型请求已达限额")
            ticket = db.execute(
                "INSERT INTO calls(phase,sent,outcome) VALUES(?,?,'unknown')",
                (phase, now()),
            ).lastrowid
        try:
            yield row
        finally:
            with db:
                db.execute(
                    "UPDATE calls SET outcome=?,tokens=?,ms=? WHERE id=?",
                    (
                        "ok" if row["ok"] else "failed",
                        row["tokens"],
                        round(1000 * (time.monotonic() - start)),
                        ticket,
                    ),
                )
