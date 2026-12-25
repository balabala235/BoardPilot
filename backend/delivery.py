"""Read an independently accepted delivery without borrowing the live editor binding."""

import json

from .acceptance import canonical, frozen
from .cli import Fault
from .facts import build
from .meter import safe_path, workspace
from .workshop import product


def snapshot(key, *, details=None):
    root = workspace()
    if not root:
        raise Fault("未启用本机工程目录")
    board, job = product(root, key)
    folder = board.parent.parent

    def read(path):
        safe_path(path)
        return json.loads(path.read_text("utf8"))

    scope = read(folder / "scope.json")
    identity = scope["scope"]["identity"]
    if not job["source"]:
        pcb = read(folder / "result-createPcb.json")["id"]
        identity = {**identity, "documents": [*identity["documents"], pcb]}
    saved = read(folder / "saved.json")
    reopened = folder / "reopened.json"
    if not reopened.is_file():
        # Early deliveries could finish via a separate, read-only recheck.
        checks = list(folder.glob("recheck-*.json"))
        if len(checks) != 1:
            raise Fault("没有唯一的交付重开记录")
        reopened = checks[0]
    raw = read(reopened)
    sample = frozen(raw, board)
    if (
        job["digest"] != scope["digest"]
        or canonical(sample.files) != canonical(job["files"])
        or raw["identity"] != identity
        or sample != frozen(saved, board)
        or {tuple(e) for e in job["ends"]}
        != {(e.ref, e.pin, e.net) for e in sample.ends}
        or raw["checks"][0]["issues"] != job["schIssues"]
        or raw["checks"][1]["passed"] != job["pcbPassed"]
    ):
        raise Fault("工程与交付身份、持久化记录或端点不符")
    project = build(raw)
    project.evidence.source = "交付时保存与重开记录"
    project.evidence.freshness = "DELIVERY_SNAPSHOT"
    if details is not None:
        op = scope["scope"]["operation"]
        if op["plan"] != job["plan"] or op["calculation"] != job["calculation"]:
            raise Fault("交付提案或计算记录不一致，请核对归档")
        # Allow only the quantities needed to explain the selected circuit.
        # No free-form prompt, full job logs, vendor replies, file path or grant.
        plan, calc = op["plan"], op["calculation"]
        details.update(
            current_branch=2 if job["source"] else 1,
            nominal={
                k: plan[k]
                for k in ("v", "ma", "width", "height", "row")
                if type(plan.get(k)) in (int, float)
            },
            calculation={
                k: calc[k]
                for k in ("current_mA", "peak_each_mW", "power_margin", "total_ohm")
                if type(calc.get(k)) in (int, float)
            },
            condition="仅为交付时的支路工程计算，尺寸为标称 mm，电流为 mA，未实测",
        )
    return project, raw["checks"]
