"""仅验证读回数据。没有执行器、文件写入、模型工具或工程写权限。"""

from collections import Counter
from dataclasses import dataclass, replace
from hashlib import file_digest, sha256
import json
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT

from .cli import Fault
from .facts import Project


def manifest(root: Path):
    """只读、闭合的独立副本目录。发现链接、共享文件或不稳定读回即拒绝。"""

    def check(path):
        s = path.lstat()
        if (
            path.is_symlink()
            or getattr(s, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise Fault("恢复点含链接或重解析路径")
        return s

    if not root.is_absolute() or not root.is_dir() or ".." in root.parts:
        raise Fault("需要独立副本的绝对目录")
    for parent in (root, *root.parents):
        check(parent)
    files = []

    def visit(folder):
        for path in folder.iterdir():
            before = check(path)
            if path.is_dir():
                visit(path)
                continue
            if not path.is_file() or before.st_nlink != 1:
                raise Fault("仅接受独立普通文件")
            with path.open("rb") as stream:
                digest = file_digest(stream, "sha256").hexdigest()
            after = check(path)
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
            ):
                raise Fault("采集期间文件发生变化")
            files.append((path.relative_to(root).as_posix(), digest))

    visit(root)
    if not files:
        raise Fault("副本为空")
    return tuple(sorted(files))


@dataclass(frozen=True, order=True)
class Endpoint:
    doc: str
    ref: str
    pin: str
    net: str


@dataclass(frozen=True)
class Snapshot:
    root: Path
    files: tuple[tuple[str, str], ...]
    identity: tuple[str, ...]
    revision: str
    schematic: str
    ends: frozenset[Endpoint]
    objects: tuple[str, ...]
    rules: str
    violations: tuple[str, ...] | None

    @classmethod
    def capture(cls, project: Project, root: Path, *, rules="", violations=None):
        if (
            project.blocked
            or len(project.schematics) != 1
            or len(project.schematics[0].page_ids) != 1
            or len(project.pcbs) > 1
        ):
            raise Fault("仅支持身份完整的单板单页读回")
        ends = []
        objects = []
        for d in project.schematics + project.pcbs:
            for c in d.parts:
                # 端点单独比较，其余已采集图元属性全部保持。
                attrs = c.model_dump(exclude={"pins": {"__all__": {"nets"}}})
                objects.append(json.dumps([d.id, d.name, attrs], sort_keys=True))
            for net in d.nets:
                ends.extend(
                    Endpoint(d.id, e.ref, e.pin, net.name) for e in net.endpoints
                )
        if not ends or len({(x.doc, x.ref, x.pin) for x in ends}) != len(ends):
            raise Fault("端点为空或不唯一")
        return cls(
            root.resolve(),
            manifest(root),
            (project.uuid, project.name, *project.documents),
            project.evidence.revision,
            project.schematics[0].id,
            frozenset(ends),
            tuple(sorted(objects)),
            rules,
            None if violations is None else tuple(sorted(violations)),
        )


def difference(before: Snapshot, after: Snapshot):
    if before.identity != after.identity or before.schematic != after.schematic:
        raise Fault("工程或文档身份变化")
    old, new = dict(before.files), dict(after.files)
    return dict(
        added=after.ends - before.ends,
        removed=before.ends - after.ends,
        files=frozenset(k for k in old.keys() | new.keys() if old.get(k) != new.get(k)),
        objects_changed=before.objects != after.objects,
    )


def check_violations(previous_issues, issues):
    if previous_issues is None or issues is None:
        raise Fault("违规明细缺失")
    if Counter(issues) - Counter(previous_issues):
        raise Fault("新增违规")


def check_endpoints(added, removed, expected_new, expected_old):
    if added != {expected_new} or removed != {expected_old}:
        raise Fault("端点差分与预期不符")


@dataclass(frozen=True)
class ChangeSet:
    """只允许演练一个既有原理图引脚换网。模型的文字声明不能构成本对象。"""

    baseline: Snapshot
    old: Endpoint
    new: Endpoint
    allowed_files: frozenset[str]
    locked_nets: frozenset[str] = frozenset()
    locked_refs: frozenset[str] = frozenset()

    def __post_init__(self):
        b, x, y = self.baseline, self.old, self.new
        for field in ("allowed_files", "locked_nets", "locked_refs"):
            object.__setattr__(self, field, frozenset(getattr(self, field)))
        if (
            x not in b.ends
            or x.doc != b.schematic
            or x.net == y.net
            or (x.doc, x.ref, x.pin) != (y.doc, y.ref, y.pin)
            or not any(e.doc == y.doc and e.net == y.net for e in b.ends)
        ):
            raise Fault("必须指明同一既有引脚的旧值和不同的既有目标网")
        if not self.allowed_files or not self.allowed_files <= dict(b.files).keys():
            raise Fault("文件范围为空或超出基线")
        nets = {e.net for e in b.ends}
        refs = {e.ref for e in b.ends}
        if not self.locked_nets <= nets or not self.locked_refs <= refs:
            raise Fault("锁定资源未能定位")
        protected = self.locked_nets | {
            e.net for e in b.ends if e.ref in self.locked_refs
        }
        if {x.net, y.net} & protected:
            raise Fault("直接或间接影响锁定网络或器件")

    def digest(self):
        b = self.baseline
        fields = [
            str(b.root),
            b.files,
            b.identity,
            b.revision,
            b.rules,
            b.violations,
            sorted(b.ends),
            b.objects,
            self.old,
            self.new,
            sorted(self.allowed_files),
            sorted(self.locked_refs),
            sorted(self.locked_nets),
        ]
        return sha256(
            json.dumps(fields, default=vars, sort_keys=True).encode()
        ).hexdigest()

    def preflight(self, current: Snapshot, expected_digest: str):
        if self.digest() != expected_digest or current != self.baseline:
            raise Fault("计划、目录或修改前快照已失效")
        if not current.rules or current.violations is None:
            raise Fault("缺少规则版本或原始违规明细")

    def compare(self, saved: Snapshot, reopened: Snapshot):
        """只返回已采集范围的差分。调用方必须独立取得两份读回。"""
        b = self.baseline
        if not b.rules or b.violations is None:
            raise Fault("缺少原始规则或违规明细")
        for phase, sample in (("保存", saved), ("重开", reopened)):
            delta = difference(b, sample)
            if sample.root != b.root or delta["objects_changed"]:
                raise Fault(phase + "后副本路径或非目标图元改变")
            try:
                check_endpoints(delta["added"], delta["removed"], self.new, self.old)
                check_violations(b.violations, sample.violations)
            except Fault as e:
                raise Fault(phase + "后" + str(e)) from None
            if not delta["files"] or not delta["files"] <= self.allowed_files:
                raise Fault(phase + "后未落盘或文件变化超出范围")
            if sample.rules != b.rules:
                raise Fault(phase + "后规则改变")
        if saved != reopened:
            raise Fault("保存与重开结果不一致")
        return difference(b, reopened)


def verify_recovery(baseline: Snapshot, restored: Snapshot):
    if (
        baseline.root == restored.root
        or baseline.root in restored.root.parents
        or restored.root in baseline.root.parents
    ):
        raise Fault("恢复必须使用独立新目录")
    if not baseline.rules or baseline.violations is None:
        raise Fault("恢复点未验证")
    if replace(restored, root=baseline.root) != baseline:
        raise Fault("恢复后的文件、身份、端点、图元或规则检查不符")
