"""Single-use operations. A source is never opened in the editor, even for recovery."""

import secrets
import time
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .acceptance import canonical, frozen, records, verify_mark
from .changes import manifest, verify_recovery
from .cli import CLI, Fault
from .meter import safe_path
from .native import clone, session


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    text: str = Field(pattern=r"^[A-Za-z0-9 +._/-]{1,20}$")
    x: int = Field(ge=-10000, le=10000)
    y: int = Field(ge=-10000, le=10000)
    size: int = Field(ge=35, le=80, default=45)


class Transaction:
    def __init__(
        self, folder: Path, source: Path | None, report=print, cancelled=lambda: False
    ):
        safe_path(folder)
        folder.mkdir(parents=True, exist_ok=False)
        self.folder, self.source, self.report, self.cancelled = (
            folder,
            source,
            report,
            cancelled,
        )
        self.cli = CLI()
        self.files = manifest(source) if source else ()
        self.expiry = 0
        self.used = False
        if source:
            self.backup = folder / "restore-point" / source.name
            clone(source, self.backup, self.files)
            self.path = clone(self.backup, folder / "work" / source.name, self.files)

    def log(self, name, value):
        path = self.folder / (name + ".json")
        safe_path(path)
        with path.open("x", encoding="utf8") as f:
            f.write(canonical(value))

    def guard(self):
        if self.cancelled():
            raise Fault("任务已取消，停止写入")
        if self.expiry and self.expiry < time.monotonic():
            raise Fault("授权已过期")
        safe_path(self.folder)
        if self.source and (
            manifest(self.source) != self.files or manifest(self.backup) != self.files
        ):
            raise Fault("来源或恢复点已变化")

    def offer(self, scope):
        self.guard()
        self.scope = scope
        self.expiry = time.monotonic() + 1800
        self.digest = self.fingerprint()
        self.log("scope", {"digest": self.digest, "scope": scope, "files": self.files})
        return self.digest

    def fingerprint(self):
        return sha256(
            canonical(
                [
                    str(self.folder),
                    str(self.source),
                    self.scope,
                    self.files,
                    self.expiry,
                ]
            ).encode()
        ).hexdigest()

    def consume(self, digest):
        self.guard()
        if (
            self.used
            or not secrets.compare_digest(digest, self.digest)
            or self.digest != self.fingerprint()
            or (self.folder / "consumed").exists()
        ):
            raise Fault("操作授权已失效")
        with (self.folder / "consumed").open("x") as f:
            f.write(digest)
        self.used = True

    def prepare_copy(self, operation):
        self.guard()
        self.report("核对副本身份与恢复点")
        with session(self.cli, self.path) as ed:
            self.identity = self.cli.identity(ed.sid, 4)
            self.before = ed.measure(self.identity)
            self.baseline = frozen(self.before, self.path.parent)
            self.objects = records(self.path.parent)
            self.log("before", self.before)
        if self.baseline.files != self.files:
            raise Fault("准备期间副本已变化")
        return self.offer(
            {
                "target": str(self.path),
                "identity": self.identity,
                "revision": self.baseline.revision,
                "operation": operation,
            }
        )

    def preflight(self, ed):
        self.guard()
        if self.cli.identity(ed.sid, 4) != self.identity:
            raise Fault("副本身份变化")
        raw = ed.measure(self.identity)
        if (
            frozen(raw, self.path.parent) != self.baseline
            or records(self.path.parent) != self.objects
        ):
            raise Fault("快照已失效，请重新生成计划")

    def verify_path(self):
        self.guard()
        if manifest(self.path.parent) != self.files:
            raise Fault("写入前文件有变化")

    def readback(self, ed, name):
        if name == "reopened" and self.cli.identity(ed.sid, 5) != self.identity:
            raise Fault("重开后工程或文档身份变化")
        raw = ed.measure(self.identity)
        self.log(name, raw)
        return raw

    def mark(self, digest):
        self.consume(digest)
        m = Mark.model_validate(self.scope["operation"]["mark"]).model_dump()
        with session(self.cli, self.path) as ed:
            self.report("执行前重新核验文档、端点和规则")
            self.preflight(ed)
            self.report("仅新增一处顶层丝印并保存")
            try:
                result = ed.operate(self.identity, "mark", self.verify_path, mark=m)
            finally:
                self.report("独立回读实际写入结果")
                saved = self.readback(ed, "saved")
            self.log("operation", result)
            sample = verify_mark(
                self.objects,
                records(self.path.parent),
                self.baseline,
                saved,
                self.path.parent,
                m,
                result["id"],
                self.backup,
            )
        self.report("关闭并重开，核验持久化")
        with session(self.cli, self.path) as ed:
            opened = self.readback(ed, "reopened")
            second = verify_mark(
                self.objects,
                records(self.path.parent),
                self.baseline,
                opened,
                self.path.parent,
                m,
                result["id"],
                self.backup,
            )
            if sample != second:
                raise Fault("重开后快照不符")
        self.guard()
        return {
            "path": str(self.path),
            "addedText": m["text"],
            "endpoints": len(sample.ends),
            "locked": len(self.objects),
        }

    def restore(self):
        path = clone(
            self.backup, self.folder / "recovered" / self.backup.name, self.files
        )
        self.report("从恢复点重建独立工程并核对")
        with session(self.cli, path) as ed:
            identity = self.cli.identity(ed.sid, 4)
            raw = ed.measure(identity)
            self.log("restored", raw)
            # EDA assigns a fresh project UUID per offline directory. All document IDs must survive.
            sample = frozen(raw, path.parent)
            if (
                sample.identity[1:] != self.baseline.identity[1:]
                or records(path.parent) != self.objects
            ):
                raise Fault("恢复后的文档身份或图元不符")
            rebound = {**raw, "identity": self.identity}
            verify_recovery(self.baseline, frozen(rebound, path.parent))
        if manifest(path.parent) != self.files:
            raise Fault("恢复后文件有变化")
        return str(path)
