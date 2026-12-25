"""直流稳态计算，所有数值只对输入条件负责。"""

import math, re, json
from uuid import UUID
from .cli import Fault, now

UNITS = {
    "V": ("V", 1),
    "mV": ("V", 0.001),
    "A": ("A", 1),
    "mA": ("A", 0.001),
    "W": ("W", 1),
    "mW": ("W", 0.001),
    "Ω": ("Ω", 1),
    "kΩ": ("Ω", 1000),
    "ohm": ("Ω", 1),
    "kohm": ("Ω", 1000),
}
E24 = (
    10,
    11,
    12,
    13,
    15,
    16,
    18,
    20,
    22,
    24,
    27,
    30,
    33,
    36,
    39,
    43,
    47,
    51,
    56,
    62,
    68,
    75,
    82,
    91,
)


def quantity(v, unit):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(\w+)", str(v).strip())
    if not m or m[2] not in UNITS or UNITS[m[2]][0] != unit:
        raise Fault("请按量纲填写数值与单位 " + unit)
    x = float(m[1]) * UNITS[m[2]][1]
    if not 1e-12 <= x <= 1e12:
        raise Fault("参数须为有效正数")
    return x


def calculate(a):
    if set(a) - set("v vf i r n tol_pct band_pct rated max_i available source".split()):
        raise Fault("未知计算字段")
    res = dict(
        inputs=a,
        source=a.get("source") or "模型假设",
        scope="直流恒压；Vf 固定，仅电阻容差；不含热降额",
        spec="UNKNOWN",
        status="UNKNOWN",
    )
    if sum(k in a for k in ("v", "r", "i")) < 2:
        return dict(res, missing="v / r / i 至少两项")
    v = quantity(a["v"], "V") if "v" in a else None
    vf = quantity(a["vf"], "V") if "vf" in a else 0
    target = quantity(a["i"], "A") if "i" in a else None
    r = quantity(a["r"], "Ω") if "r" in a else None
    n = a.get("n", 1)
    tol = a.get("tol_pct", 0)
    band = a.get("band_pct")
    if type(n) != int or not 1 <= n <= 1000 or (n != 1 and r is None):
        raise Fault("串联数量或单颗阻值无效")
    for x in (tol, band if band is not None else 0):
        if type(x) not in (int, float) or not 0 <= x < 100:
            raise Fault("容差应在 0 至 100% 之间")
    if v is None:
        v = vf + target * r * n
    if v <= vf:
        raise Fault("电源电压必须高于串联正向压降")
    drop = v - vf
    if target:
        ideal = drop / target
        e = math.floor(math.log10(ideal))
        series = sorted(m * 10.0**j for m in E24 for j in (e - 2, e - 1, e))
        res.update(
            ideal_ohm=ideal, E24_ohm=sorted(series, key=lambda x: abs(x - ideal))[:3]
        )
    actual = r * n if r else ideal
    current = drop / actual
    peak = current / (1 - tol / 100)
    low = current / (1 + tol / 100)
    # 单颗功耗 U²x/(x+s)² 对其余串联电阻之和 s 单调递减，
    # 固定 s 时峰值在 x=s 或离它最近的容差边界。各颗容差独立。
    minimum = actual / n * (1 - tol / 100)
    maximum = actual / n * (1 + tol / 100)
    others = (n - 1) * minimum
    worst = min(maximum, max(minimum, others))
    peak_power = drop**2 * worst / (worst + others) ** 2
    limits = {}
    if target and band is not None:
        lower, upper = target * (1 - band / 100), target * (1 + band / 100)
        limits["目标电流窗口"] = (
            low >= lower or math.isclose(low, lower, rel_tol=1e-14)
        ) and (peak <= upper or math.isclose(peak, upper, rel_tol=1e-14))
    if "rated" in a:
        limits["单颗额定功率"] = peak_power <= quantity(a["rated"], "W")
    for k in ("max_i", "available"):
        if k in a:
            limits[k] = peak <= quantity(a[k], "A")
    return dict(
        res,
        formula="R=(V−Vf)/I；I=(V−Vf)/(nR)；P=I²R",
        supply_V=v,
        total_ohm=actual,
        current_mA=current * 1000,
        range_mA=[low * 1000, peak * 1000],
        each_mW=drop * current * 1000 / n,
        peak_each_mW=peak_power * 1000,
        worst_each_ohm=worst,
        other_series_min_ohm=others,
        limits=limits,
        math="PASS",
        status=("PASS" if all(limits.values()) else "FAIL") if limits else "UNKNOWN",
    )


def catalog(cli, sid, q, allowed):
    if (
        q not in allowed
        or not re.fullmatch(r"[\w .Ω%+Ω-]{2,48}", q)
        or str(UUID(sid)) != sid
    ):
        raise Fault("仅允许在已授权的公开检索词中选择")
    rows = cli._call(
        "invoke",
        "--session",
        sid,
        "--code-file",
        "backend/catalog.js",
        "--args",
        json.dumps(dict(keyword=q)),
    )
    retain = [
        r
        for r in rows
        if r.get("code")
        and not str(r["code"]).startswith("C99")
        and r.get("footprint")
        and r.get("description")
    ]
    retain.sort(key=lambda r: r["model"] != q)
    return dict(
        keyword=q,
        source="嘉立创 lib_Device.batchSearchDevices · lcsc 模糊候选",
        time=now(),
        procurement="UNKNOWN",
        matches=retain[:3],
        total=len(rows),
        filtered=len(retain),
    )
