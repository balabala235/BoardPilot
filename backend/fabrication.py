"""Compile a checked branch into supported official actions and independently inspect its output."""

import base64
import itertools
import time
from types import SimpleNamespace
from uuid import uuid4

from .acceptance import (
    branch_delta,
    canonical,
    frozen,
    project_index,
    protected,
    records,
)
from .branch import board_load, check_plan
from .changes import manifest
from .cli import Fault
from .facts import build, parse
from .native import session
from .requirements import check_readback, parse_requirements, requirements_for


def inspect_base(job):
    t = job.tx
    with session(t.cli, t.path) as ed:
        t.identity = t.cli.identity(ed.sid, 5)
        t.before = ed.measure(t.identity)
        t.baseline = frozen(t.before, t.path.parent)
        t.objects = records(t.path.parent)
        t.log("before", t.before)
        ends = sorted(
            [e.ref, e.pin, e.net]
            for e in t.baseline.ends
            if e.doc == t.baseline.schematic
        )
        if ends != job.existing["电气端点"]:
            raise Fault("原板端点与既有交付不符")
        job.existing["电气端点"] = ends
    t.verify_path()


def symbols(p, parts, index):
    row = -240 - (index - 1) * 200
    order = p["order"].split("-")
    placement = [("J1", p["port"], 260, -340, 0)] if index == 1 else []
    for i, kind in enumerate(order):
        code = p["led" if kind == "D" else "resistor"]
        placement.append(
            (kind + str(index), code, 480 + 220 * i, row, 180 if kind == "D" else 0)
        )
    return [
        {
            "designator": ref,
            "libraryUuid": parts[code]["library"],
            "name": parts[code]["name"],
            "x": x,
            "y": y,
            "rotation": turn,
        }
        for ref, code, x, y, turn in placement
    ]


def wiring(plan, components, index):
    def pair(ref):
        pins = components[ref]["pins"]
        if {p["pinNumber"] for p in pins} != {"1", "2"}:
            raise Fault("非标准双引脚，停止")
        if ref.startswith("D"):
            names = {p["pinName"].upper(): p for p in pins}
            if set(names) == {"+", "-"}:
                return names["+"], names["-"]
            if not {"A", "K"} <= names.keys():
                raise Fault("LED 正负极定义未确认")
            return names["A"], names["K"]
        if ref == "J1":
            return sorted(pins, key=lambda p: p["pinNumber"] != plan["positive"])
        return sorted(pins, key=lambda p: p["x"])

    left, right = [k + str(index) for k in plan["order"].split("-")]
    vin, gnd = pair("J1")
    a, b = pair(left)
    c, d = pair(right)
    if not (
        a["x"] < b["x"] < c["x"] < d["x"]
        and vin["x"] == gnd["x"]
        and vin["y"] != gnd["y"]
    ):
        raise Fault("符号朝向与引脚几何不适合水平布置")
    intermediate = "MID" + str(index)
    netlist = [
        ("J1", vin, "VCC"),
        ("J1", gnd, "GND"),
        (left, a, "VCC"),
        (left, b, intermediate),
        (right, c, intermediate),
        (right, d, "GND"),
    ]
    ends = sorted([r, pin["pinNumber"], net] for r, pin, net in netlist)

    def wire(net, points):
        pts = [v for i, v in enumerate(points) if i == 0 or points[i - 1] != v]
        return {"net": net, "line": [z for pt in pts for z in pt]}

    def xy(p):
        return p["x"], p["y"]

    mid = (b["x"] + c["x"]) / 2
    cut = vin["x"] - 65
    start = [xy(vin), (cut, vin["y"]), (cut, a["y"])]
    end = [(cut, -570), (cut, gnd["y"]), xy(gnd)]
    wires = [
        wire("VCC", start + [xy(a)]),
        wire(intermediate, [xy(b), (mid, b["y"]), (mid, c["y"]), xy(c)]),
        wire("GND", [xy(d), (d["x"] + 70, d["y"]), (d["x"] + 70, end[0][1])] + end),
    ]
    if index > 1:
        outer = sorted([*pair("R1"), *pair("D1")], key=lambda p: p["x"])
        for n, src, dst in [(0, outer[0], a), (2, outer[-1], d)]:
            halfway = 5 * round((src["y"] + dst["y"]) / 10)
            wires[n] = wire(
                wires[n]["net"],
                [xy(src), (src["x"], halfway), (dst["x"], halfway), xy(dst)],
            )
    return ends, wires


def check_schematic(result, ends, bom):
    props, groups = parse(result["netlist"])
    measured = sorted([e.ref, e.pin, n] for n, g in groups.items() for e in g)
    if measured != ends or set(props) != set(bom):
        raise Fault("实际原理图端点或器件集合错误")
    for ref, code in bom.items():
        if props[ref].get("Supplier Part") != code:
            raise Fault("落图器件与选型编号不符：" + ref)
    if not isinstance(result.get("issues"), list) or any(
        x["type"] != "warn" for x in result["issues"]
    ):
        raise Fault("原理图检查异常")


def mil(x):
    return round(x / 0.0254)


def board(p, index):
    w, h = mil(p["width"]), mil(p["height"])
    layout = []
    if index == 1:
        layout.append({"ref": "J1", "x": 185, "y": -round(h / 2), "rotation": 0})
    first = round(350 + (w - 445) * 0.35)
    for i, k in enumerate(p["order"].split("-")):
        layout.append(
            {
                "ref": k + str(index),
                "x": first if i == 0 else w - 95,
                "y": -mil(p["row"]),
                "rotation": 180 if k == "D" else 0,
            }
        )
    return layout, [0, -h, "L", w, -h, w, 0, 0, 0, 0, -h]


def verify_sync(sync, expected):
    endpoints = sorted(
        [link["ref"], str(pin.get("number") or n), pin["net"]]
        for link in sync["links"]
        for n, pin in link["pins"].items()
    )
    if endpoints != expected or sorted(sync["refs"]) != sorted(
        {x[0] for x in expected}
    ):
        raise Fault("同步后 PCB 焊盘与实际网表不符")


def conflict(job, reason, **details):
    job.state["failure"] = {
        "reason": reason,
        "facts": details,
        "plan": job.state["plan"],
    }
    raise Fault("工程验收未通过：" + reason)


def validate_placement(job, layout, pads, index, ends):
    plan = job.state["plan"]
    w, h = mil(plan["width"]), mil(plan["height"])
    marks = []
    allpads = []
    if job.existing:
        allpads.extend(job.state["oldPads"])
    for part in layout:
        ref = part["ref"]
        pair = pads[ref]
        if len(pair) != 2 or any(
            [ref, str(p["n"]), p.get("net")] not in ends for p in pair
        ):
            raise Fault("实体焊盘映射与计划不符：" + ref)
        for p in pair:
            pos = {"ref": ref, **p}
            if min(p["x"], w - p["x"], -p["y"], h + p["y"]) < 35:
                conflict(job, "焊盘接近或超出板边", pad=pos, unit="mil")
            for q in allpads:
                if (
                    q["ref"] != ref
                    and abs(p["x"] - q["x"]) < 90
                    and abs(p["y"] - q["y"]) < 110
                ):
                    conflict(job, "实际焊盘之间缺少安装间距", pads=[pos, q], unit="mil")
            allpads.append(pos)
        if ref == "J1":
            if (
                abs(pair[0]["y"] - pair[1]["y"]) > 5
                or abs(pair[0]["x"] - pair[1]["x"]) < 70
            ):
                conflict(job, "供电接口引脚方向与丝印空间不符", pads=pair)
            for p in pair:
                text = "+" if str(p["n"]) == plan["positive"] else "-"
                marks.append(
                    {
                        "x": round(p["x"] - 17),
                        "y": round(p["y"] - 185),
                        "text": text,
                        "size": 45,
                    }
                )
    job.state["pads"] = allpads
    return marks


def rectangle(path):
    if len(path) != 11 or path[2] != "L" or path[:2] != path[-2:]:
        raise Fault("非闭合矩形")
    v = path[:2] + path[3:]
    pts = list(zip(v[::2], v[1::2], strict=True))
    return sorted(tuple(sorted([a, b])) for a, b in itertools.pairwise(pts))


def verify(job, raw, ends, bom, layout, outline, marks, route):
    t = job.tx
    sample = frozen(raw, t.path.parent)
    design = records(t.path.parent)
    pcb = raw["checks"][1]
    live = sorted(
        [e.ref, e.pin, e.net] for e in sample.ends if e.doc == sample.schematic
    )
    if live != ends:
        raise Fault("最终端点差分不符")
    check_schematic(
        {"netlist": raw["pages"][0]["netlist"], "issues": raw["checks"][0]["issues"]},
        ends,
        bom,
    )
    if any(i["rule"] == "OBJECTOUTSIDESHEET" for i in raw["checks"][0]["issues"]):
        raise Fault("原理图器件超出图框")
    for item in raw["pcbs"][0]["parts"]:
        ref = item["ref"]
        loc = next(x for x in layout if x["ref"] == ref)
        if (
            item.get("footprint") != job.parts[bom[ref]]["footprint"]
            or item["layer"] != 1
            or item["x"] != loc["x"]
            or item["y"] != loc["y"]
            or item["rotation"] % 360 != loc["rotation"]
        ):
            raise Fault("封装或放置偏差：" + ref)
    for m in marks:
        if not any(
            all(item[k] == m[k] for k in ("text", "x", "y")) and item["layer"] == 3
            for item in pcb["texts"]
        ):
            raise Fault("电源标识缺失")
    outlines = [
        v
        for k, v in design.items()
        if v and k[1] == "PCB" and k[3] == "POLY" and v.get("layerId") == 11
    ]
    if (
        len(outlines) != 1
        or outlines[0]["width"] != 10
        or rectangle(outlines[0]["path"]) != rectangle(outline)
    ):
        raise Fault("板框与授权不符")
    if job.state.get("requirements"):
        check_readback(job.state["requirements"], outlines[0]["path"], live)
    lines = [
        v
        for k, v in design.items()
        if v and k[1] == "PCB" and k[3] == "LINE" and v["layerId"] in (1, 2)
    ]
    if (
        not lines
        or {v["netName"] for v in lines} != {e[2] for e in ends}
        or pcb["traces"] < len(lines)
    ):
        raise Fault("存在无实际走线的网络")
    copper(lines, job.state["pads"])
    if route["state"] != "completed" or route.get("partial"):
        raise Fault("布线作业未完整提交")
    if t.source:
        # PCB appends a default rule association for a freshly introduced net only.
        import json
        from dataclasses import replace

        rules = json.loads(sample.rules)
        old = json.loads(t.baseline.rules)
        new_rules = rules[0].get("netRule", {})
        for net in set(new_rules) - set(old[0].get("netRule", {})):
            if net != "MID2" or new_rules[net] != {
                "net": net,
                "ruleMap": {"TrackPhysics": ""},
            }:
                raise Fault("新增网络规则不符")
            new_rules.pop(net)
        delta = protected(t.baseline, replace(sample, rules=canonical(rules)))
        targets = list(
            zip(
                ("schematics", "sheets", "pcbs"),
                raw["identity"]["documents"],
                strict=True,
            )
        )
        if (
            set(dict(t.baseline.files)) != set(dict(sample.files))
            or not all(
                f.endswith((".eprj3", ".esch2", ".epcb2")) for f in delta["files"]
            )
            or project_index(t.backup, targets) != project_index(t.path.parent, targets)
        ):
            raise Fault("工程索引或非目标文件发生变化")
        if len(delta["added"]) != 8:
            raise Fault("增量端点差分不符")
        additions, splits = branch_delta(t.objects, design, {"VCC", "GND"})
        job.state["splits"] = splits
        permitted = {
            "PCB": {"COMPONENT", "LINE", "PAD_NET", "NET", "ATTR", "VIA"},
            "SCH_PAGE": {"COMPONENT", "WIRE", "LINE", "ATTR", "JUNCTION"},
        }
        for k, v in additions.items():
            if k[1] in permitted and k[3] not in permitted[k[1]]:
                raise Fault("非授权新增图元 " + k[3])
            if (
                k[1] == "PCB"
                and k[3] in ("LINE", "VIA")
                and v
                and v["netName"] not in {"VCC", "GND", "MID2"}
            ):
                raise Fault("非授权网络新增铜线")
    job.state.update(
        traces=len(lines),
        schIssues=raw["checks"][0]["issues"],
        pcbPassed=pcb["passed"],
        routed=route["state"],
        ends=ends,
        bom=bom,
        layout=layout,
    )
    return sample


def preview(job, ed, raw):
    t = job.tx
    p = build(raw)
    for kind, d in [("sch", p.schematics[0]), ("pcb", p.pcbs[0])]:
        q = SimpleNamespace(
            view="fit",
            part="",
            net="",
            doc=d.id,
            page=d.page_ids[0] if kind == "sch" else "",
            revision=p.evidence.revision,
        )
        try:
            data = t.cli.preview(ed.sid, p, q)
            with (t.folder / (kind + ".png")).open("xb") as f:
                f.write(base64.b64decode(data["png"].split(",")[1], validate=True))
            job.state.setdefault("previews", []).append(kind)
        except Exception:
            job.report("未取得 " + kind + " 画布，请在专业版查看")
    try:
        q.view = "assembly"
        data = t.cli.preview(ed.sid, p, q)
        with (t.folder / "assembly.png").open("xb") as f:
            f.write(base64.b64decode(data["png"].split(",")[1], validate=True))
        job.state["threeD"] = True
        job.state.setdefault("previews", []).append("assembly")
    except Exception:
        job.report("三维视图未确认")


def execute(job):
    t = job.tx
    op = t.scope["operation"]
    p, parts = op["plan"], op["parts"]
    rules = requirements_for(job.text, job.existing)
    if rules != op["requirements"] or rules != job.state["requirements"]:
        raise Fault("用户约束与授权记录不符")
    if check_plan(p, parts, job.existing, job.text) != op["calculation"]:
        raise Fault("电气检查结果已变")
    if t.source and board_load(op["calculation"], job.original, rules) != op.get(
        "board_load"
    ):
        raise Fault("原支路或合计供电计算已变化")
    index = 2 if t.source else 1
    refs = ["D1", "J1", "R1"] if t.source else []
    job.report("验证最新文档、操作范围与电气计算")
    with session(t.cli, t.path) as ed:
        if t.source:
            t.preflight(ed)
        elif t.cli.identity(ed.sid, 5) != t.identity:
            raise Fault("空白工程身份变化")
        t.verify_path()
        files = t.files

        def guard():
            t.guard()
            if manifest(t.path.parent) != files:
                raise Fault("上次操作后工程文件发生变化")

        def act(action, **data):
            nonlocal files
            t.log("request-" + action, data)
            value = ed.operate(t.identity, action, guard, **data)
            t.log("result-" + action, value)
            files = manifest(t.path.parent)
            return value

        try:
            job.report("放置选定器件，读取实际引脚几何及极性")
            placed = act("parts", old=refs, parts=symbols(p, parts, index))[
                "components"
            ]
            old = job.state.get("oldPins", {})
            components = {**old, **placed}
            job.state["pins"] = components
            ends, wires = wiring(p, components, index)
            ends = (
                sorted(ends + [x for x in job.existing["电气端点"] if x[0] != "J1"])
                if t.source
                else ends
            )
            bom = {
                **job.state.get("oldBom", {}),
                "J1": p["port"],
                "D" + str(index): p["led"],
                "R" + str(index): p["resistor"],
            }
            job.report("建立电气连接，校验原理图网表和检查明细")
            sch = act("wire", wires=wires)
            check_schematic(sch, ends, bom)
            if not t.source:
                pcb = act("createPcb")["id"]
                current = t.cli.identity(ed.sid, 5)
                if current != {
                    **t.identity,
                    "documents": [*t.identity["documents"], pcb],
                }:
                    raise Fault("新 PCB 身份未验证")
                t.identity = current
            job.report("同步 PCB 并逐焊盘对照")
            sync = act("sync")
            verify_sync(sync, ends)
            layout, outline = board(p, index)
            job.report("放置器件并测量实际焊盘位置")
            pads = act("layout", layout=layout, outline=None if t.source else outline)[
                "pins"
            ]
            marks = validate_placement(job, layout, pads, index, ends)
            if marks:
                act("silk", items=marks)
            job.report("官方自动布线 · 保留既有走线和过孔")
            route = act("route", nets=sorted({e[2] for e in ends if e[0] not in refs}))
            for _ in range(18):
                t.guard()
                status = ed.operate(
                    t.identity, "routeStatus", t.guard, jobId=route["jobId"]
                )["job"]
                if status["state"] not in ("running", "queued"):
                    break
                time.sleep(1)
            t.log("routing", status)
            if status["state"] != "completed" or status.get("partial"):
                raise Fault("官方布线状态未确认")
            files = manifest(t.path.parent)
            act("save")
        finally:
            job.report("独立回读原理图、PCB 和官方检查明细")
            try:
                raw = t.readback(ed, "saved")
            except Exception:
                job.report("读取结果不完整，隔离当前副本")
                raw = None
        if raw is None:
            raise Fault("回读未完成，禁止重复写入")
        full_layout = job.state.get("oldLayout", []) + layout
        if not raw["checks"][1]["passed"]:
            conflict(job, "官方 PCB 检查未通过", traces=raw["checks"][1]["traces"])
        sample = verify(job, raw, ends, bom, full_layout, outline, marks, status)
    job.report("关闭并重开原生工程，比较落盘文件、网络及图元")
    with session(t.cli, t.path) as ed:
        raw = t.readback(ed, "reopened")
        if verify(job, raw, ends, bom, full_layout, outline, marks, status) != sample:
            raise Fault("保存与重开不一致")
        job.report("获取真实原理图、PCB 预览与原生三维视图")
        preview(job, ed, raw)
    if manifest(t.path.parent) != sample.files:
        raise Fault("重开后文件变更")
    job.report("持久化核验完成，制造与实物功能仍待确认")


def audit_closed(folder):
    """Recheck an interrupted new build from the authorized records; no edits or retries."""
    import json

    from .cli import CLI, now
    from .meter import safe_path
    from .native import project_file

    def load(name):
        path = folder / (name + ".json")
        safe_path(path)
        return json.loads(path.read_text("utf8"))

    state = load("job")
    if state["source"] or state["status"] != "停止" or state.get("failure"):
        raise Fault("仅能复验已关闭的新建工程")
    scope = load("scope")
    op = scope["scope"]["operation"]
    if (
        scope["digest"] != state["digest"]
        or (folder / "consumed").read_text() != scope["digest"]
    ):
        raise Fault("授权记录不符")
    p = state["plan"]
    if (
        p != op["plan"]
        or state.get("requirements") != op.get("requirements")
        or (
            "requirements" in op
            and parse_requirements(state["request"]) != op["requirements"]
        )
        or op["parts"] != state["parts"]
        or check_plan(p, state["parts"], None, state["request"]) != op["calculation"]
    ):
        raise Fault("计划与选型记录不符")
    folder_path = folder / "work" / "Board"
    t = SimpleNamespace(
        folder=folder, source=None, cli=CLI(), path=project_file(folder_path)
    )
    if str(t.path) != scope["scope"]["target"]:
        raise Fault("交付路径变化")
    job = SimpleNamespace(
        tx=t, existing=None, parts=state["parts"], state=state, report=print
    )
    raw = load("saved")
    identity = scope["scope"]["identity"]
    if raw["identity"] != {
        **identity,
        "documents": [*identity["documents"], load("result-createPcb")["id"]],
    }:
        raise Fault("交付身份不符")
    layout, outline = board(p, 1)
    ends, _wires = wiring(p, state["pins"], 1)
    bom = {"J1": p["port"], "D1": p["led"], "R1": p["resistor"]}
    marks = validate_placement(job, layout, load("result-layout")["pins"], 1, ends)
    params = (ends, bom, layout, outline, marks, load("routing"))
    baseline = verify(job, raw, *params)
    with session(t.cli, t.path) as ed:
        if t.cli.identity(ed.sid, 5) != raw["identity"]:
            raise Fault("重开身份不符")
        opened = ed.measure(raw["identity"])
        (folder / ("recheck-" + uuid4().hex + ".json")).write_text(
            canonical(opened), "utf8"
        )
        if verify(job, opened, *params) != baseline:
            raise Fault("重开内容不一致")
        preview(job, ed, opened)
    if manifest(folder_path) != baseline.files:
        raise Fault("关闭后落盘不稳定")
    state.update(status="交付", path=str(t.path), files=baseline.files)
    state["events"].append(
        {
            "time": now(),
            "message": "修复验收器后只读复验通过 · " + state.pop("reason", ""),
        }
    )
    with (folder / "delivery.json").open("x", encoding="utf8") as f:
        f.write(canonical(state))
    return state["path"]


def copper(lines, pads):
    """Conservative connectivity for top-layer straight runs. Never infer from net names alone."""
    for net in {pad["net"] for pad in pads}:
        runs = [
            ((l["startX"], l["startY"]), (l["endX"], l["endY"]))
            for l in lines
            if l["netName"] == net and l["layerId"] == 1 and l["width"] > 0
        ]

        def touches(pt, seg):
            (x, y), (u, v) = seg
            dx, dy = u - x, v - y
            if not (dx or dy):
                return False
            t = min(
                1, max(0, ((pt[0] - x) * dx + (pt[1] - y) * dy) / (dx * dx + dy * dy))
            )
            return (pt[0] - x - dx * t) ** 2 + (pt[1] - y - dy * t) ** 2 < 1

        if not runs:
            raise Fault("未找到可核验的顶层走线：" + net)
        connected = [runs.pop()]
        while runs:
            join = next(
                (
                    seg
                    for seg in runs
                    if any(
                        any(touches(p, a) for p in seg)
                        or any(touches(p, seg) for p in a)
                        for a in connected
                    )
                ),
                None,
            )
            if not join:
                raise Fault("走线连续性无法确认：" + net)
            runs.remove(join)
            connected.append(join)
        for pad in pads:
            if pad["net"] == net and not any(
                touches((pad["x"], pad["y"]), s) for s in connected
            ):
                raise Fault("走线未触达焊盘中心：" + pad["ref"] + "." + str(pad["n"]))
