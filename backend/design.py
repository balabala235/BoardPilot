"""候选与现状分离。工具仅查询绑定的读回数据，不执行工程写入。"""

import re
from typing import Literal
from .model import Strict, bus_pair
from .cli import Fault
from pydantic import Field


class Plan(Strict):
    calculation: dict = {}
    title: str = Field(min_length=1)
    scope: list[
        Literal["不修改", "接线", "固件", "原理图", "PCB", "换件", "补证", "无解"]
    ] = Field(min_length=1)
    evidence: list[str]
    rationale: str
    modules: list[str] = []
    bom: list[str] = []
    connections: list[str] = []
    existing_refs: list[str] = []
    address: int | None = Field(default=None, ge=8, le=119)
    pins: dict[str, str] = {}
    power: str = ""
    risks: list[str] = []
    acceptance: list[str] = []
    changes: list[str] = []


class ReadOp(Strict):
    action: str
    query: str = Field(default="", max_length=128)
    offset: int = Field(default=0, ge=0)
    params: dict = {}


class Step(Strict):
    requests: list[ReadOp] = Field(default=[], max_length=6)
    params: dict = {}
    action: str
    query: str = Field(default="", max_length=128)
    offset: int = Field(default=0, ge=0)
    questions: list[str] = Field(default=[], max_length=3)
    plans: list[Plan] = Field(default=[], max_length=4)
    constraints: list[str] = []
    preferences: list[str] = []
    summary: str = ""


TOOLS = dict(
    catalog="query 仅选已授权公开词，查询官方器件候选，不证明可采购",
    calculate="直流稳态，params: v电源、vf压降、i目标、r单颗阻值带单位，n串联数量，tol_pct电阻误差%，band_pct目标允许偏差%，rated额定功率、max_i允许电流、available供电余量、source依据",
    list_components="器件目录",
    components="多个位号以逗号分隔，含规格和连接",
    connectivity="全网端点或网络名",
    subcircuit="局部电路，输入网络或位号",
    details="官方检查项目",
    context="初始证据",
    category="器件位号前缀",
    batch="requests内至多6个独立只读查询",
    summary="文档统计",
    component="位号查型号封装",
    pins="位号查引脚和网",
    net="网络名查端点",
    resources="按位号查接口线索",
    firmware="用户固件资料",
    module="用户模块规格",
    search="工程内检索型号位号",
    checks="实际检查",
    validate="检查 plans 中的候选",
    compare="比较 plans",
    ask="追问最多三项",
    finish="提交 plans",
)


def audit(p):
    if not p:
        return {"工程": "UNKNOWN"}
    out = {
        "读回身份与快照": "PASS",
        "官方 ERC": "UNKNOWN",
        "官方 DRC": "UNKNOWN",
        "机械与丝印": "UNKNOWN",
    }
    for label, docs in [("原理图", p.schematics), ("PCB", p.pcbs)]:
        out[label] = "PASS" if docs and not p.blocked else "UNKNOWN"
    if p.blocked:
        out["文档覆盖与端点唯一性"] = "FAIL" if p.state == "CONFLICT" else "UNKNOWN"
    parts = [c for d in p.schematics for c in d.parts]
    out["封装字段齐全"] = (
        ("PASS" if all(c.footprint for c in parts) else "FAIL") if parts else "UNKNOWN"
    )
    out["跨层同名网络端点"] = "UNKNOWN"
    if not p.blocked and len(p.schematics) == len(p.pcbs) == 1:

        def endpoints(d):
            return {(n.name, e.ref, e.pin) for n in d.nets for e in n.endpoints}

        a, b = endpoints(p.schematics[0]), endpoints(p.pcbs[0])
        if a and b:
            out["跨层同名网络端点"] = "PASS" if a == b else "FAIL"
    return out


def query(step, p, f, m):
    k = step.action
    q = step.query
    docs = p.schematics + p.pcbs if p else []
    if k == "summary":
        return [
            dict(source=d.source, parts=len(d.parts), nets=len(d.nets)) for d in docs
        ]
    if k == "checks":
        return audit(p)
    if k in ("firmware", "module"):
        return f if k == "firmware" else m
    if k == "resources":
        rows = [r for r in (p.resources if p else []) if not q or r["ref"] == q]
    elif k == "net":
        rows = [
            dict(doc=d.name, net=q, **e.model_dump())
            for d in docs
            for n in d.nets
            if n.name == q
            for e in n.endpoints
        ]
    elif k in ("component", "pins", "search"):
        rows = []
        for d in docs:
            for c in d.parts:
                if (
                    (q.casefold() in (c.ref + " " + (c.model or "")).casefold())
                    if k == "search"
                    else c.ref == q
                ):
                    if k == "pins":
                        rows.extend(
                            dict(ref=c.ref, doc=d.name, **i.model_dump())
                            for i in c.pins
                        )
                    else:
                        rows.append(
                            dict(
                                ref=c.ref,
                                model=c.model,
                                footprint=c.footprint,
                                doc=d.name,
                            )
                        )
    else:
        raise Fault("未注册工具")
    return dict(matches=rows[step.offset : step.offset + 10], total=len(rows))


def cited_rows(plan, proof):
    for key in plan.evidence:
        item = proof.get(key)
        if isinstance(item, dict):
            for row in item.get("matches", []) + item.get("related", []):
                if isinstance(row, dict):
                    yield row


def verify(plan, p, f, m, locks, proof):
    result = {}

    def check(label, ok=None):
        result[label] = "UNKNOWN" if ok is None else ("PASS" if ok else "FAIL")

    usable = p is not None and not p.blocked
    cited = list(cited_rows(plan, proof))
    refs = {c.ref for d in (p.schematics + p.pcbs if usable else []) for c in d.parts}
    if plan.existing_refs:
        check("既有位号存在", set(plan.existing_refs) <= refs if refs else None)
        check(
            "引用覆盖位号",
            all(
                any(r.get("ref") == ref and r.get("doc") for r in cited)
                for ref in plan.existing_refs
            )
            if usable
            else None,
        )
    check(
        "范围自洽",
        len(plan.scope) == 1
        or set(plan.scope) == {"不修改", "补证"}
        or not set(plan.scope).intersection({"无解", "不修改", "补证"}),
    )
    check("声明范围未触碰锁定类别", not set(locks).intersection(plan.scope))
    # 模型声明与引用编号均不授予操作权限。本产品没有写入口。
    check("实际改动范围与授权")
    check(
        "方案完整",
        True
        if plan.rationale and plan.acceptance and (plan.connections or plan.changes)
        else None,
    )
    check("引用存在", all(k in proof for k in plan.evidence) if plan.evidence else None)
    check("引用支持完整结论")
    if p is None:
        for field, label in (
            ("bom", "候选物料清单"),
            ("connections", "连接计划"),
            ("power", "供电说明"),
        ):
            check(label + "已填写", True if getattr(plan, field) else None)
        check("实际器件规格与计算依据")
    else:
        check("工程读回", True if usable else False if p.state == "CONFLICT" else None)
    index = {
        (c.ref, i.number): i.nets
        for d in (p.schematics if usable else [])
        for c in d.parts
        for i in c.pins
    }
    check(
        "位号引脚存在",
        all(tuple(pin.rsplit("-", 1)) in index for pin in plan.pins)
        if index and plan.pins
        else None,
    )
    check(
        "引脚网络对应",
        all(
            name in index.get(tuple(pin.rsplit("-", 1)), [])
            for pin, name in plan.pins.items()
        )
        if index and plan.pins and "原理图" not in plan.scope
        else None,
    )
    mapping = f.get("pins")
    check(
        "固件引脚一致",
        all(
            net in index.get(tuple(pin.rsplit("-", 1)), [])
            for pin, net in mapping.items()
        )
        if index and isinstance(mapping, dict) and mapping
        else None,
    )
    gpio = f.get("gpio")
    check(
        "GPIO独占",
        len(set(map(str, gpio.values()))) == len(gpio)
        if isinstance(gpio, dict)
        and gpio
        and all(type(x) == int and x >= 0 for x in gpio.values())
        else None,
    )

    def num(x):
        return type(x) in (int, float) and 0 < x < 1e7

    for title, a, b in [
        ("供电余量", f.get("available_ma"), m.get("load_ma")),
        ("电平标称匹配", f.get("logic_v"), m.get("logic_v")),
    ]:
        check(
            title,
            (a >= b if title == "供电余量" else a == b) if num(a) and num(b) else None,
        )
    ref = m.get("connector")
    pair = next(
        (
            r
            for r in (p.resources if usable else [])
            if r["ref"] == ref and r["kind"] == "I²C" and bus_pair(r["nets"])
        ),
        None,
    )
    check("I²C同位号成对命名", True if pair else None)
    bus = f.get("bus")
    same = bool(
        pair
        and isinstance(bus, str)
        and bus == m.get("bus")
        and bus.strip().lower()
        not in (
            "",
            "未知",
            "待定",
            "不确定",
            "unknown",
            "tbd",
            "待确认",
            "n/a",
            "待核实",
        )
        and f.get("connector") == ref
    )
    check("总线资料同段", True if same else None)
    check(
        "接口空闲",
        not f["occupied"] if same and type(f.get("occupied")) == bool else None,
    )
    check("上拉资料", True if same and num(f.get("pullup_ohm")) else None)

    def valid(x):
        return type(x) == int and 8 <= x <= 119

    def address(v):
        return (
            int(v, 16)
            if isinstance(v, str) and re.fullmatch(r"0[xX][a-fA-F0-9]{1,2}", v)
            else v
        )

    addr = address(m.get("address"))
    used = f.get("occupied_addresses")
    if isinstance(used, list):
        used = list(map(address, used))
    choices = m.get("selectable_addresses")
    if isinstance(choices, list):
        choices = list(map(address, choices))
    if plan.address is not None and plan.address != addr:
        check(
            "地址调整有依据",
            plan.address in choices
            if isinstance(choices, list) and all(map(valid, choices))
            else None,
        )
        addr = plan.address
    known = same and valid(addr) and isinstance(used, list) and all(map(valid, used))
    check(
        "地址可用",
        addr not in used
        if known and result.get("地址调整有依据", "PASS") == "PASS"
        else None,
    )
    alternatives = (
        [x for x in choices if valid(x) and x not in used]
        if known and addr in used and isinstance(choices, list)
        else []
    )
    if pair:
        check(
            "引用含目标接口",
            any(
                row.get("ref") == ref
                and row.get("doc") == pair.get("doc")
                and (
                    row.get("nets") == pair["nets"]
                    or set(pair["nets"])
                    <= {net for _, _, names in row.get("pins", []) for net in names}
                )
                for row in cited
            ),
        )
    if p is None and not f and not m:
        # 无现有工程与附件时只报告适用的规划检查。
        for label in (
            "固件引脚一致",
            "GPIO独占",
            "供电余量",
            "电平标称匹配",
            "I²C同位号成对命名",
            "总线资料同段",
            "接口空闲",
            "上拉资料",
            "地址可用",
            "位号引脚存在",
            "引脚网络对应",
        ):
            if result.get(label) == "UNKNOWN":
                result.pop(label)
    calc = None
    if plan.calculation:
        from .electrical import calculate

        try:
            calc = calculate(plan.calculation)
            result["指定电气条件"] = calc["status"]
            result["规格实证"] = "UNKNOWN"
        except Fault as exc:
            calc = {"error": str(exc)}
            result["电气参数合法"] = "FAIL"
    return dict(
        calculation=calc,
        plan=plan.model_dump(),
        checks=result,
        alternatives=alternatives,
        status="FAIL"
        if "FAIL" in result.values()
        else "UNKNOWN"
        if "UNKNOWN" in result.values()
        else "PASS",
        executed=False,
        write_authorized=False,
    )


def locks_for(text):
    # 只抽取明确禁止的类别，偏好仍交给用户核对。
    categories = ("PCB", "固件", "原理图", "接线", "换件")
    target = "(?:" + "|".join(categories) + ")"
    group = target + r"(?:\s*(?:、|和|与|及|或|/)\s*" + target + ")*"
    ban = r"(?:禁止|不得|不能|不允许|严禁)\s*(?:修改|改动|改|调整|移动|更改)?\s*"
    matches = re.finditer(ban + group + "|" + group + r"\s*" + ban, text, re.I)
    found = {x.upper() for m in matches for x in re.findall(target, m[0], re.I)}
    return [k for k in categories if k in found]
