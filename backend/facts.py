"""事实与证据。单板数据以文档为作用域，原理图与 PCB 分开保存。"""

import json
import re
from collections import defaultdict
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel

from .cli import Fault, now

State = Literal["KNOWN", "UNKNOWN", "CONFLICT"]


class Evidence(BaseModel):
    source: str
    time: str
    revision: str
    freshness: str = "MATCH_AT_READ"


class Diagnostic(BaseModel):
    code: str
    target: str
    message: str
    state: State


class Pin(BaseModel):
    number: str
    name: str | None = None
    nets: list[str] = []


class Component(BaseModel):
    id: str
    ref: str
    page: str | None = None
    x: float | None = None
    y: float | None = None
    layer: int | None = None
    rotation: float | None = None
    model: str | None = None
    footprint: str | None = None
    pins: list[Pin] = []
    specs: dict[str, str] = {}


class Connection(BaseModel):
    ref: str
    pin: str


class Net(BaseModel):
    name: str
    endpoints: list[Connection]
    hint: str | None = None


class Schematic(BaseModel):
    id: str
    name: str
    page_ids: list[str] = []
    parts: list[Component]
    nets: list[Net]
    source: str = "原理图图元 + Protel2"


class PCB(Schematic):
    source: str = "PCB 图元 + pcb_Net.getNetlist"


class Project(BaseModel):
    uuid: str
    name: str
    documents: list[str]
    evidence: Evidence
    schematics: list[Schematic] = []
    pcbs: list[PCB] = []
    diagnostics: list[Diagnostic] = []
    resources: list[dict] = []
    state: State = "KNOWN"

    @property
    def blocked(self):
        """缺封装/型号不抹掉可信端点。缺文档、空读、歧义和冲突禁止聚合。"""
        return (
            self.state == "CONFLICT"
            or any(
                d.code not in {"MODEL", "PACKAGE", "PCB_ABSENT", "SCH_ABSENT"}
                for d in self.diagnostics
            )
            or not (self.schematics or self.pcbs)
        )


def parse(text):
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "PROTEL NETLIST 2.0":
        raise Fault("NETLIST：不支持的网表")
    props, groups = {}, defaultdict(list)
    pos = 1
    while pos < len(lines):
        token = lines[pos].strip()
        pos += 1
        if not token:
            continue
        if token not in ("[", "("):
            raise Fault("NETLIST：未知数据段")
        try:
            end = lines.index("]" if token == "[" else ")", pos)
        except ValueError:
            raise Fault("NETLIST：网表截断") from None
        body = [s.strip() for s in lines[pos:end]]
        pos = end + 1
        if not body:
            raise Fault("NETLIST：空数据段")
        if token == "[":
            attrs = dict(zip(body[::2], body[1::2]))
            ref = attrs.get("DESIGNATOR")
            if not ref or ref in props:
                raise Fault("NETLIST：位号缺失或重复")
            props[ref] = attrs
        else:
            if not body[0] or body[0] in groups:
                raise Fault("NETLIST：网络重名或未命名")
            for item in body[1:]:
                key = item.split(" ", 1)[0]
                ref, sep, pin = key.rpartition("-")
                if not sep or not ref or not pin:
                    raise Fault("NETLIST：无法解析端点")
                groups[body[0]].append(Connection(ref=ref, pin=pin))
    return props, groups


def hint(name):
    for label, pattern in (
        ("电源", r"GND|VCC|VDD|VSS|VBUS|VBAT|BAT|[+]?\d+V\d*|.*_\d+V"),
        ("I²C", r"(?:I2C\d*_)?S(?:DA|CL)\d*"),
        ("UART", r"(?:UART\d*_)?[RT]XD?\d*"),
        ("SPI", r"(?:SPI\d*_)?(?:MISO|MOSI|SCK|SCLK|CS)\d*"),
    ):
        if re.fullmatch(pattern, name, re.IGNORECASE):
            return label
    return None


def build(data):
    digest = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    project = Project(
        **data["identity"],
        evidence=Evidence(source="EDA CLI", time=now(), revision=digest),
    )

    def note(code, target, msg, state="UNKNOWN"):
        project.diagnostics.append(
            Diagnostic(code=code, target=target, message=msg, state=state)
        )
        if project.state != "CONFLICT":
            project.state = state

    for err in data["errors"]:
        note(err["scope"] + "_ERROR", err["id"], "文档读取失败，请检查同步状态")
    if (
        data.get("board_count", 1) != 1
        or max(len(data["pages"]), len(data["pcbs"])) > 1
    ):
        note("MULTIBOARD", project.name, "仅支持单板核验，多板或多文档请分别读取")
    observed = []
    for section, kind in [("pages", Schematic), ("pcbs", PCB)]:
        for raw in data[section]:
            observed.append(raw["id"])
            pages = raw.get("page_ids", [])
            observed.extend(pages)
            if kind is Schematic and (
                len(pages) > 1 or len({c.get("page") for c in raw["parts"]}) > 1
            ):
                note("MULTIPAGE", raw["id"], "多页原理图仅可浏览，不合并判断")
            if "page_ids" in raw and (
                not pages or any(c.get("page") not in pages for c in raw["parts"])
            ):
                note("PAGE_ID", raw["id"], "图页身份不符", "CONFLICT")
            props, groups = {}, defaultdict(list)
            if kind is Schematic:
                props, groups = parse(raw["netlist"])
            else:
                for item in raw["links"]:
                    for key, pin in (item["pins"] or {}).items():
                        if pin.get("net"):
                            groups[pin["net"]].append(
                                Connection(
                                    ref=item["ref"], pin=str(pin.get("number") or key)
                                )
                            )
            parts = [Component(**c) for c in raw["parts"]]
            if not parts or not groups:
                note("EMPTY", raw["id"], "器件或网络为空，无法确认覆盖范围")
            refs = {c.ref: c for c in parts}
            if len({c.id for c in parts}) != len(parts) or any(
                not c.id.strip() or not c.ref.strip() for c in parts
            ):
                note("OBJECT", raw["id"], "图元身份缺失或重复", "CONFLICT")
            if len(refs) != len(parts):
                raise Fault("重复位号或多单元器件，暂不合并")
            for ref in props.keys() - refs.keys():
                note("REF", ref, "网表位号无对应图元", "CONFLICT")
            if kind is PCB:
                linked = [item["ref"] for item in raw["links"]]
                if len(linked) != len(set(linked)) or set(linked) != refs.keys():
                    note(
                        "LINKS", raw["id"], "PCB 网表与图元位号无法逐一对应", "CONFLICT"
                    )
                for item in raw["links"]:
                    if item["ref"] in refs:
                        refs[item["ref"]].pins = [
                            Pin(
                                number=str(pin.get("number") or key),
                                name=pin.get("name"),
                            )
                            for key, pin in (item["pins"] or {}).items()
                        ]
            index = defaultdict(list)
            nets = []
            for name, ends in groups.items():
                nets.append(Net(name=name, endpoints=ends, hint=hint(name)))
                for e in ends:
                    index[e.ref, e.pin].append(name)
            seen = set()
            for c in parts:
                if kind is Schematic:
                    attr = props.get(c.ref, {})
                    c.footprint = attr.get("FOOTPRINT") or None
                    c.model = attr.get("PARTTYPE") or None
                    c.specs = {
                        k: attr[k]
                        for k in (
                            "Value",
                            "Power(Watts)",
                            "Tolerance",
                            "Voltage - Forward(Vf)",
                            "Forward Current",
                            "Supplier Part",
                            "Color",
                        )
                        if attr.get(k)
                        and len(attr[k]) < 65
                        and not re.search(r"[\\/:@]", attr[k])
                    }
                    if not c.model:
                        note("MODEL", c.ref, "缺少型号")
                if not c.footprint:
                    note("PACKAGE", c.ref, "未获取封装")
                if not c.pins:
                    note("PINS", c.ref, "未获取引脚")
                for pin in c.pins:
                    key = (c.ref, pin.number)
                    if (
                        key in seen
                        or not pin.number.strip()
                        or len(index[key]) != len(set(index[key]))
                    ):
                        note(
                            "PIN_ID",
                            "-".join(key),
                            "引脚缺失、重复或端点重复",
                            "CONFLICT",
                        )
                    seen.add(key)
                    pin.nets = sorted(set(index.get(key, [])))
                    if len(pin.nets) > 1:
                        note(
                            "MULTINET",
                            "-".join(key),
                            "同一端点属于多个网络",
                            "CONFLICT",
                        )
                if kind is Schematic:
                    for label in ("I²C", "UART", "SPI", "电源"):
                        matches = [
                            n.name
                            for n in nets
                            if n.hint == label
                            and any(e.ref == c.ref for e in n.endpoints)
                        ]
                        if matches:
                            project.resources.append(
                                dict(
                                    doc="SCH" + str(len(project.schematics) + 1),
                                    ref=c.ref,
                                    kind=label,
                                    nets=matches,
                                    state="UNKNOWN",
                                    source="网名推测，功能及空闲状态未确认",
                                )
                            )
            for key in index.keys() - seen:
                note("ENDPOINT", "-".join(key), "网表端点未在图元中找到", "CONFLICT")
            doc = kind(
                id=raw["id"], name=raw["name"], page_ids=pages, parts=parts, nets=nets
            )
            (project.pcbs if kind is PCB else project.schematics).append(doc)
    if not data["errors"] and (
        sorted(observed) != sorted(project.documents)
        or len(set(observed)) != len(observed)
    ):
        note("DOCUMENTS", project.name, "文档清单不匹配或身份重复", "CONFLICT")
    for docs, code in [(project.pcbs, "PCB"), (project.schematics, "SCH")]:
        if not docs and not any(d.code == code + "_ERROR" for d in project.diagnostics):
            note(code + "_ABSENT", project.name, "工程未包含此类文档")
    return project


def anonymous(project):
    """仅导出匿名连接图，丢弃名称、位号、坐标、料号及路径。"""
    docs = []
    for doc in project.schematics + project.pcbs:
        refs = {c.ref: i for i, c in enumerate(doc.parts)}
        pins = {}
        for c in doc.parts:
            for p in c.pins:
                pins[c.ref, p.number] = len(pins)
        docs.append(
            dict(
                source=doc.source,
                count=len(refs),
                nets=[
                    [[refs.get(e.ref), pins.get((e.ref, e.pin))] for e in n.endpoints]
                    for n in doc.nets
                ],
            )
        )
    return dict(
        time=project.evidence.time,
        revision=project.evidence.revision,
        freshness=project.evidence.freshness,
        state=project.state,
        documents=docs,
    )
