"""Compare native records (read-only), separately from the editor's live netlists."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from .changes import Snapshot, check_violations, difference, manifest
from .cli import Fault
from .facts import build, parse


def canonical(x):
    return json.dumps(
        x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def records(folder: Path):
    result = {}
    for name, _ in manifest(folder):
        if not name.endswith((".esch2", ".epcb2")):
            continue
        section = None
        for line in (folder / name).read_text("utf-8-sig").split("\n"):
            if not line:
                continue
            header, offset = json.JSONDecoder().raw_decode(line)
            if line[offset : offset + 2] != "||":
                raise Fault("未知原生格式")
            value = json.loads(line[offset + 2 :].removesuffix("|") or "null")
            kind = header["type"]
            if kind == "DOCHEAD":
                section = (name, value["docType"], value["uuid"])
                continue
            if not section:
                raise Fault("原生文档缺少身份")
            if kind in ("CANVAS", "ACTIVE_LAYER"):
                continue
            key = (*section, kind, header.get("id", ""))
            if key in result:
                raise Fault("原生记录身份重复")
            result[key] = value
    if not result:
        raise Fault("未读到原生设计记录")
    return result


def frozen(raw, folder):
    if (
        len(raw.get("checks", [])) != 2
        or raw.get("errors")
        or raw.get("board_count") != 1
    ):
        raise Fault("文档或检查覆盖不足")
    sch, pcb = raw["checks"]
    p = build(
        {k: raw[k] for k in ("identity", "pages", "pcbs", "board_count", "errors")}
    )
    if (
        sch.get("type") != "sch"
        or pcb.get("type") != "pcb"
        or [sch["id"]] != p.schematics[0].page_ids
        or pcb["id"] != p.pcbs[0].id
        or not isinstance(sch["issues"], list)
        or not pcb["rules"][0]
        or pcb.get("passed") is not True
        or pcb["issues"] != []
    ):
        raise Fault("PCB 检查未通过或检查明细不完整")
    # Protel2 reorders attributes on reopening. Compare keyed values and preserve
    # multiplicity, while keeping the independent file digest and all endpoints.
    text = raw["pages"][0]["netlist"]
    attrs, _ = parse(text)
    stable = [p.model_dump(exclude={"evidence"}), attrs, Counter(text.splitlines())]
    p.evidence.revision = sha256(canonical(stable).encode()).hexdigest()
    sample = Snapshot.capture(
        p,
        folder,
        rules=canonical(pcb["rules"]),
        violations=[canonical(x) for x in sch["issues"]],
    )
    sch_ends = {(e.ref, e.pin, e.net) for e in sample.ends if e.doc == sample.schematic}
    if not sch_ends or sch_ends != {
        (e.ref, e.pin, e.net) for e in sample.ends if e.doc == pcb["id"]
    }:
        raise Fault("两侧端点不一致")
    return sample


def protected(base, after):
    d = difference(base, after)
    check_violations(base.violations, after.violations)
    if (
        d["removed"]
        or base.rules != after.rules
        or Counter(base.objects) - Counter(after.objects)
    ):
        raise Fault("受保护的端点、规则或器件被修改")
    return d


def record_delta(before, after):
    changed = [k for k, v in before.items() if k not in after or v != after[k]]
    if changed:
        raise Fault("原有记录改变：" + str(dict(Counter(k[3] for k in changed))))
    return {k: v for k, v in after.items() if k not in before}


def project_index(folder, targets):
    (file,) = [folder / k for k, _ in manifest(folder) if k.endswith(".eprj3")]
    info = json.loads(file.read_text("utf-8-sig"))
    for group, doc in targets:
        entry = info["profile"][group][doc]
        for k in ("updateTime", "version"):
            entry.pop(k, None)
    return info


def verify_mark(before, after, baseline, raw, folder, mark, uid, backup):
    saved = frozen(raw, folder)
    delta = protected(baseline, saved)
    target = raw["checks"][1]
    targets = [("pcbs", target["id"])]
    allowed = {k for k, _ in baseline.files if k.endswith((".eprj3", ".epcb2"))}
    if (
        delta["added"]
        or delta["objects_changed"]
        or not delta["files"]
        or not delta["files"] <= allowed
        or project_index(backup, targets) != project_index(folder, targets)
    ):
        raise Fault("丝印操作超出文件或电气范围")
    added = record_delta(before, after)
    target = raw["checks"][1]
    if len(added) != 1 or next(iter(added))[1:] != ("PCB", target["id"], "STRING", uid):
        raise Fault("非授权的 PCB 图元变化")
    if [t for t in target["texts"] if t["id"] == uid] != [
        {"id": uid, "text": mark["text"], "x": mark["x"], "y": mark["y"], "layer": 3}
    ]:
        raise Fault("新丝印位置或内容与授权不符")
    return saved


def branch_delta(before, after, rails):
    """Prove exact old copper coverage if a supply trace is split at a new junction.

    Only unlocked straight shared-rail traces qualify. Coordinates use decimal
    input values to reject even sub-grid deviations. All other records stay exact.
    """
    from decimal import Decimal

    def point(line, p):
        return tuple(Decimal(str(line[p + k])) for k in ("X", "Y"))

    def props(line):
        return {
            k: v
            for k, v in line.items()
            if k not in ("startX", "startY", "endX", "endY")
        }

    original = dict(before)
    new = {
        k: v
        for k, v in after.items()
        if k not in before and k[1] == "PCB" and k[3] == "LINE" and v
    }
    used = set()
    splits = []
    for k, old in before.items():
        if (
            k[1] != "PCB"
            or k[3] != "LINE"
            or not old
            or old.get("locked") is not False
            or old.get("netName") not in rails
            or after.get(k) is not None
        ):
            continue
        x, y = point(old, "start")
        u, v = point(old, "end")
        dx, dy = u - x, v - y
        if dx == dy == 0:
            continue

        def distance(p):
            i, j = p
            return (i - x) * dx + (j - y) * dy

        def on(p):
            i, j = p
            return (i - x) * dy == (j - y) * dx and 0 <= distance(
                p
            ) <= dx * dx + dy * dy

        pieces = []
        taps = set()
        for key, item in new.items():
            if (
                key[:3] != k[:3]
                or key in used
                or item["netName"] != old["netName"]
                or item["layerId"] != old["layerId"]
            ):
                continue
            a, b = point(item, "start"), point(item, "end")
            if on(a) and on(b) and a != b and props(item) == props(old):
                lo, hi = sorted([a, b], key=distance)
                pieces.append((distance(lo), lo, hi, key))
            elif on(a) != on(b):
                taps.add(a if on(a) else b)
        cursor = (x, y)
        for i, (_, a, b, key) in enumerate(sorted(pieces)):
            if a != cursor or (i and a not in taps):
                raise Fault("既有铜线存在间隙、重复或非接入点拆分")
            cursor = b
        if len(pieces) < 2 or cursor != (u, v):
            raise Fault("原有供电铜线未能证明完整保留")
        used.update(z[3] for z in pieces)
        del original[k]
        splits.append(
            {"net": old["netName"], "old": k[4], "pieces": [z[3][4] for z in pieces]}
        )
    record_delta(original, after)
    return {k: v for k, v in after.items() if k not in before}, splits
