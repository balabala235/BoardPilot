"""从已验证的快照选取可复核字段。模型不接收原文件、路径以及内部标识。"""

import json, re, math
from collections import Counter
from .cli import Fault, now


def pack(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def estimate(s):
    # 启发式，中文和混合 JSON 远比 UTF-8 字节数短；不作计费依据
    ascii_count = sum(ord(c) < 128 for c in s)
    return math.ceil(ascii_count / 2.4 + (len(s) - ascii_count) * 1.5) + 32


def summary(rows):
    return [
        dict(rule=k[0], severity=k[1], count=n)
        for k, n in Counter(
            (r.get("rule"), r.get("type"))
            for x in rows
            for r in (x.get("issues") or [])
            if isinstance(r, dict)
        ).items()
    ]


def documents(p):
    for kind, docs in (("SCH", p.schematics), ("PCB", p.pcbs)):
        for i, d in enumerate(docs, 1):
            yield kind + str(i), d


def components(p):
    for doc, d in documents(p):
        for c in d.parts:
            yield dict(
                doc=doc,
                ref=c.ref,
                model=c.model,
                footprint=c.footprint,
                pins=[[i.number, i.name, i.nets] for i in c.pins],
                xy=[c.x, c.y],
                layer=c.layer,
                attributes=c.specs,
            )


def connectivity(p):
    for doc, d in documents(p):
        for n in d.nets:
            yield dict(doc=doc, name=n.name, ends=[[e.ref, e.pin] for e in n.endpoints])


def prepare(p, t, rows):
    checks = dict(checks=t["audit"], issues=summary(rows))
    if not p:
        return checks
    cap = min(6500, max(300, t["budget"] // 5))
    base = dict(
        checks=checks,
        documents={key: [len(d.parts), len(d.nets)] for key, d in documents(p)},
        modules=dict(Counter(x["kind"] for x in p.resources)),
    )
    parts = list(components(p))
    nets = list(connectivity(p))
    full = dict(base, level="完整端点", matches=parts, nets=nets)
    if estimate(pack(full)) <= cap:
        return full
    q = " ".join(t["turns"]).casefold()
    related = [x for x in parts if x["ref"] and x["ref"].casefold() in q]
    index = dict(
        base,
        level="索引",
        matches=[
            {k: r[k] for k in ("ref", "doc", "model", "footprint")} for r in parts
        ],
        nets=[[x["doc"], x["name"]] for x in nets],
    )
    if estimate(pack(index)) > cap:
        index = dict(
            base,
            level="分页",
            matches=[],
            pages="list_components / connectivity，offset 从0递增",
        )
    for item in related:
        if estimate(pack(index)) + estimate(pack(item)) > cap:
            break
        index.setdefault("related", []).append(item)
    return index


def record(t, tool, q, data):
    return dict(
        project=t.get("project_id"),
        revision=t.get("revision"),
        tool=tool,
        query=q,
        time=now(),
        data=data,
    )


def lookup(op, p, t):
    k = op.action
    q = op.query.strip()
    if (
        k
        in (
            "component",
            "pins",
            "search",
            "net",
            "components",
            "subcircuit",
            "category",
        )
        and not q
    ):
        raise Fault("参数为空，请用 list_components 读取目录")
    if k == "checks":
        return t["audit"]
    if k in ("summary", "context"):
        return t["evidence"]["E0"]["data"]
    if k == "details":
        rows = [
            dict(
                rule=x.get("rule"),
                severity=x.get("type"),
                refs=[
                    a.get("name") or a.get("designator")
                    for a in x.get("primitives", [])
                ],
            )
            for b in t["evidence"].get("official", {}).get("data", [])
            for x in (b.get("issues") or [])
        ]
    elif k in ("firmware", "module"):
        return t[k]
    elif not p:
        raise Fault("未绑定工程")
    elif k == "resources":
        rows = [r for r in p.resources if not q or r["ref"] == q]
    elif k in ("connectivity", "net"):
        rows = [r for r in connectivity(p) if not q or r["name"] == q]
    elif k in (
        "component",
        "components",
        "pins",
        "list_components",
        "search",
        "category",
        "subcircuit",
    ):
        refs = {r.strip().casefold() for r in q.split(",") if r.strip()}
        if k == "subcircuit":
            for net in connectivity(p):
                if net["name"] == q or any(
                    e[0].casefold() == q.casefold() for e in net["ends"]
                ):
                    refs.update(e[0].casefold() for e in net["ends"])
        rows = []
        for r in components(p):
            if k == "list_components":
                match = True
            elif k == "category":
                match = re.sub(r"\d+$", "", r["ref"]).casefold() == q.casefold()
            elif k == "search":
                match = (
                    q.casefold()
                    in pack(
                        [
                            r[x]
                            for x in ("model", "footprint", "pins", "attributes", "ref")
                        ]
                    ).casefold()
                )
            else:
                match = r["ref"].casefold() in refs
            if match:
                rows.append(r)
    else:
        raise Fault("未注册只读工具")
    out = dict(matches=rows[op.offset : op.offset + 10], total=len(rows))
    if not rows and p:
        out.update(
            hint="可查位号、型号、封装、脚名和网络；用 list_components 分页",
            refs=list(dict.fromkeys(r["ref"] for r in components(p)))[:12],
        )
    return out


def batch(step, p, t, cache, external=None):
    ops = step.requests if step.action == "batch" else [step]
    if not ops:
        raise Fault("空批量请求")
    results = []
    hits = 0
    for op in ops:
        key = pack([op.action, op.query.strip().casefold(), op.offset, op.params])
        if key in cache:
            hits += 1
        else:
            if op.action in ("catalog", "calculate") and external:
                cache[key] = external(op)
            else:
                cache[key] = lookup(op, p, t)
        results.append(cache[key])
    if len(results) == 1:
        return results[0], hits
    return dict(
        results=results,
        matches=[
            r
            for obj in results
            if isinstance(obj, dict)
            for r in obj.get("matches", [])
            if isinstance(r, dict) and "ref" in r
        ],
    ), hits


def budget_state(t, messages, left, seconds):
    predicted = estimate(pack(messages)) + 2400
    reserve = predicted + 1200
    final = (
        t["calls"] + 1 >= t["limit"]
        or left < predicted + reserve
        or seconds < 2 * t["model"]["timeout"]
        or t.get("summarize", False)
    )
    return dict(
        user=t["budget"],
        remaining=left,
        estimated_next=predicted,
        reserved=0 if final else reserve,
        final=final,
    )


def incomplete(t, reason):
    t["status"] = reason
    if t.get("mode") != "工程审查":
        return
    t["partial"] = dict(
        title="部分审查 · 未完成，不能放行",
        reason=reason,
        checks=t.get("audit", {}),
        evidence=list(t.get("evidence", {})),
        unknown=[k for k, v in t.get("audit", {}).items() if v == "UNKNOWN"],
        pending="未完成全部需求与最终复核。证据仅限历史快照。",
        resume="重新核验原工程、模型及权限后继续",
    )
