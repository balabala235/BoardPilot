"""数据目录与代码分离。实例锁由操作系统在进程退出时释放。"""

import os
import json
import http.client
from contextlib import contextmanager
from pathlib import Path


def data_directory():
    custom = os.getenv("BOARDPILOT_DATA_DIR")
    if custom:
        root = Path(custom).expanduser()
        if not root.is_absolute():
            raise ValueError("BOARDPILOT_DATA_DIR 需要绝对路径")
    else:
        base = os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share"
        root = Path(base) / "BoardPilot" / "stable"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root.resolve()


DATA = data_directory()


@contextmanager
def exclusive(root):
    with (root / "instance.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True


def instance_url(root):
    """只复用经当前数据目录校验的本机端口，不打开文件中的任意 URL。"""
    connection = None
    try:
        info = json.loads((root / "instance.json").read_text("utf8"))
        port = info["port"]
        if type(port) != int or not 8765 <= port <= 8865 or not info["instance"]:
            return None
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        connection.request("GET", "/api/instance", headers={"X-BoardPilot": "local"})
        response = connection.getresponse()
        if response.status == 200 and json.loads(response.read(1024)) == info:
            return f"http://127.0.0.1:{port}"
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        return None
    finally:
        if connection:
            connection.close()
