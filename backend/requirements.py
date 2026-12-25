"""Bounded, independently checked user requirements for two-pin indicator boards.

Only supported quantities are promoted to checked requirements. Do not infer
authorization from a model's restatement of the request.
"""

import math
import re
from unicodedata import normalize

from .cli import Fault

NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
VALUE = re.compile(rf"({NUMBER})(mV|V|伏特?|mA|毫安|A)(?:DC)?(?![a-z])", re.IGNORECASE)
BAN = re.compile(
    r"(?:禁止|严禁|不得|不允许|不要|不能|不使用|不用|排除|避免使用|不可|不是)[^,;。、\n\d]{0,12}$"
)
PIN = re.compile(
    r"(?:J1\s*[.\-:]\s*|(?:引脚|针脚|PIN)\s*|第?)([12])\s*(?:号)?(?:引脚|脚|针|端)?"
    r"(?:必须|应当|应|要求)?(?:接到|连接|接|作为|为|是|连|=|:)?(?:电源)?(正极?|负极?|地|GND|VCC|\+|-)"
    r"(?!\d)",
    re.IGNORECASE,
)
DIM = re.compile(
    rf"(?:PCB|板框|板子|电路板|板)?(宽|高|长)(?:度)?(?:必须|应|要求|为|控制在|限制在|:)?"
    rf"(不超过|不得超过|不能超过|不大于|最多|最大|上限|至少|不小于|不少于|不低于|最小|小于|大于|<=|>=|≤|≥|<|>|=)?"
    rf"({NUMBER})(mm|毫米|cm|厘米)(以内|以下|以上)?",
    re.IGNORECASE,
)
SIZE = re.compile(
    rf"(不超过|不得超过|不能超过|不大于|最多|最大|<=|≤)?({NUMBER})(mm|毫米|cm|厘米)?"
    rf"[x×*]({NUMBER})(mm|毫米|cm|厘米)(以内|以下)?",
    re.IGNORECASE,
)


def _single(values, label):
    if len(values) > 1:
        raise Fault(f"{label}有多个取值，请明确唯一目标，禁止使用的数值请单独说明")
    return next(iter(values), None)


def _mm(n, unit):
    return float(n) * (10 if unit.lower() in ("cm", "厘米") else 1)


def _dimensions(text):
    rules = []
    for m in SIZE.finditer(text):
        op, w, wu, h, hu, suffix = m.groups()
        op = "≤" if op or suffix else "="
        rules.extend([("宽", op, _mm(w, wu or hu)), ("高", op, _mm(h, hu))])
    for m in DIM.finditer(text):
        axis, op, value, unit, suffix = m.groups()
        if axis == "长":
            raise Fault("请用板宽和板高分别描述板框横向与纵向尺寸")
        if (
            op in ("至少", "不小于", "不少于", "不低于", "最小", ">=", "≥")
            or suffix == "以上"
        ):
            sign = "≥"
        elif op in ("小于", "<", "大于", ">"):
            sign = "<" if op in ("小于", "<") else ">"
        else:
            sign = "≤" if (op and op != "=") or suffix else "="
        rules.append((axis, sign, _mm(value, unit)))
    # Never silently discard unsupported numeric board restrictions.
    rest = DIM.sub("", SIZE.sub("", text))
    if re.search(
        r"(?:板框|板宽|板高|板长|尺寸|PCB宽|PCB高)[^,。;\n]{0,14}\d",
        rest,
        re.IGNORECASE,
    ):
        raise Fault("板框要求不明确，请写成“板宽≤20mm，板高≤12mm”")
    if any(not math.isfinite(v) or v <= 0 for _, _, v in rules):
        raise Fault("板框尺寸必须为有限正数")
    return [list(row) for row in dict.fromkeys(rules)]


def _deviations(text):
    values = {"v": set(), "ma": set()}
    for m in re.finditer(
        rf"(±|\+/-|偏差|误差|波动|容差)(?:不超过|不得超过|仅|为|≤|:)?({NUMBER})%", text
    ):
        context = re.split(r"[。;\n]", text[: m.start()])[-1]
        subjects = re.findall(
            r"电压|供电|电源|电流|电阻|阻值|mA|毫安|伏|(?<=\d)[VA]",
            context,
            re.IGNORECASE,
        )
        if not subjects or subjects[-1] in ("电阻", "阻值"):
            raise Fault("请明确百分比对应的参数，例如“电流5mA±5%”或“供电5V±2%”")
        field = "ma" if subjects[-1].lower() in ("电流", "ma", "毫安", "a") else "v"
        pct = float(m[2])
        if not 0 <= pct < 100:
            raise Fault("电气偏差范围无效")
        values[field].add(pct)
    return _single(values["v"], "供电偏差"), _single(values["ma"], "电流偏差")


def parse_requirements(text, original_color=None):
    text = re.sub(r"[ \t]", "", normalize("NFKC", text))
    if re.search(
        r"\d(?:\.\d+)?(?:V|mA)?(?:~|至|到|—|-)\d+(?:\.\d+)?(?:V|mA)",
        text,
        re.IGNORECASE,
    ):
        raise Fault("请明确标称值和允许偏差，例如供电5V±5%")
    targets = {"v": set(), "ma": set(), "color": set()}
    forbidden = {k: set() for k in targets}
    for m in VALUE.finditer(text):
        unit = m[2].lower()
        field = "ma" if unit in ("ma", "毫安", "a") else "v"
        value = float(m[1]) * {"mv": 0.001, "a": 1000}.get(unit, 1)
        if (
            not math.isfinite(value)
            or value <= 0
            or re.search(
                r"(?:[-−<>≤≥±]|不超[过]?|低于|大于|小于|高于|至少|最多|不大于|等于或超过)$",
                text[: m.start()],
            )
        ):
            raise Fault("请明确标称电压、电流及允许偏差，不要仅给单边限值")
        (forbidden if BAN.search(text[: m.start()]) else targets)[field].add(value)
    for m in re.finditer(
        r"([红绿蓝黄白橙紫])色?(?:贴片)?(?:LED|指示灯|发光二极管)", text, re.IGNORECASE
    ):
        if m[1] == original_color and re.search(
            r"(?:原有|原|已有|现有|保留)[^,;\n]{0,8}$", text[: m.start()]
        ):
            continue
        (forbidden if BAN.search(text[: m.start()]) else targets)["color"].add(m[1])
    polarity = set()
    for m in PIN.finditer(text):
        before = text[: m.start()]
        if not re.match(
            r"J1|引脚|针脚|PIN|第|[12](?:号|脚|针|端)", m[0], re.IGNORECASE
        ):
            continue
        if BAN.search(before):
            raise Fault("请明确电源接口正极脚号，例如 J1.1 接正极")
        positive = m[2].upper() in ("正", "正极", "VCC", "+")
        polarity.add(m[1] if positive else str(3 - int(m[1])))
    if re.search(
        r"(?:J1[.:\-]\d|第?\d+(?:号)?(?:引脚|脚|针))[^,。;\n]{0,10}(?:正极|负极|接地|VCC|GND)",
        PIN.sub("", text),
        re.IGNORECASE,
    ):
        raise Fault("无法核实接口脚号与极性，请写成 J1.1 接正极或 J1.2 接地")
    supply_pct, current_pct = _deviations(text)
    if current_pct is not None and not targets["ma"]:
        raise Fault("请同时明确目标电流及允许偏差")
    if supply_pct is not None and not targets["v"]:
        raise Fault("请同时明确标称电源电压及允许偏差")
    result = {
        "positive": _single(polarity, "电源正极"),
        "dimensions": _dimensions(text),
        "supply_pct": supply_pct,
        "current_pct": current_pct,
    }
    for field, label in (
        ("v", "供电电压"),
        ("ma", "目标电流"),
        ("color", "指示灯颜色"),
    ):
        if targets[field] & forbidden[field]:
            raise Fault(label + "同时被指定和禁止，请澄清")
        result[field] = _single(targets[field], label)
        result["exclude_" + field] = sorted(forbidden[field])
    return result


def requirements_for(text, existing):
    rules = parse_requirements(text, existing and existing["color"])
    if existing and (
        rules["v"] not in (None, existing["v"])
        or existing["v"] in rules["exclude_v"]
        or rules["positive"] not in (None, existing["positive"])
    ):
        raise Fault("电压或正极脚号与原板供电冲突，请先核对原工程")
    if existing and (existing.get("supply_pct") or 0) > (rules["supply_pct"] or 0):
        # A revision cannot silently weaken the original input range.
        rules["supply_pct"] = existing["supply_pct"]
        rules["v"] = existing["v"]
    return rules


def check_dimensions(rules, width, height, *, measured=False):
    for axis, op, bound in rules["dimensions"]:
        value = width if axis == "宽" else height
        # Exact nominal dimensions are rounded to the editor's integral mil grid.
        # Never widen a hard upper or lower bound during this conversion.
        ok = {
            "=": abs(value - bound) <= (0.012700001 if measured else 1e-9),
            "≤": value <= bound,
            "≥": value >= bound,
            "<": value < bound,
            ">": value > bound,
        }
        if not ok[op]:
            raise Fault(f"板{axis}需{op}{bound:g} mm，当前为 {value:g} mm")


def check_targets(rules, plan):
    for field, label in (
        ("v", "供电电压"),
        ("ma", "目标电流"),
        ("color", "指示灯颜色"),
        ("positive", "电源正极脚号"),
    ):
        actual = getattr(plan, field)
        if (rules[field] is not None and actual != rules[field]) or actual in rules.get(
            "exclude_" + field, []
        ):
            raise Fault(label + "与用户约束不符")
    check_dimensions(rules, plan.width, plan.height)
    check_dimensions(
        rules,
        *[round(round(n / 0.0254) * 0.0254, 8) for n in (plan.width, plan.height)],
        measured=True,
    )


def check_readback(rules, outline, ends):
    points = [x for x in outline if x != "L"]
    axes = (points[::2], points[1::2])
    check_dimensions(
        rules, *[round((max(a) - min(a)) * 0.0254, 8) for a in axes], measured=True
    )
    pos = rules["positive"]
    if pos and sorted((pin, net) for ref, pin, net in ends if ref == "J1") != sorted(
        [(pos, "VCC"), (str(3 - int(pos)), "GND")]
    ):
        raise Fault("回读电源极性与用户约束不符")
