"""Private workbench jobs: model proposes, human releases one digest, EDA executes."""

import copy
import json
import re
import threading
import time
from uuid import uuid4

from .acceptance import canonical
from .access import Catalog, Grant, authorized_model
from .branch import board_load, design
from .changes import manifest
from .cli import Fault, now
from .design import locks_for
from .execution import Transaction
from .meter import policy, safe_path, workspace
from .native import project_file, session
from .providers import registry
from .requirements import requirements_for
from .working_copy import editable, open_visible

lock = threading.RLock()
jobs = {}
active = None


def persisted(root, key):
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise Fault("未知工程任务")
    path = root / "runs" / key / "job.json"
    safe_path(path)
    if path.with_name("delivery.json").exists():
        path = path.with_name("delivery.json")
        safe_path(path)
    state = json.loads(path.read_text("utf8"))
    if state["id"] != key:
        raise Fault("记录身份不符")
    return state


def product(root, key):
    old = persisted(root, key)
    if old["status"] != "交付" or not old.get("files"):
        raise Fault("仅支持已独立验收的产物")
    source = root / "runs" / key / "work" / "Board"
    safe_path(source)
    if canonical(manifest(source)) != canonical(old["files"]):
        raise Fault("工程已被外部更改，请重新审查")
    return source, old


def planning_usage(root, state):
    """Only explicit native correction/retry links, never unrelated task totals."""
    row = state
    seen = set()
    calls = 0
    while True:
        if (
            row["id"] in seen
            or row.get("source") != state.get("source")
            or type(row.get("calls")) is not int
            or row["calls"] < 0
        ):
            return None
        seen.add(row["id"])
        calls += row["calls"]
        if not row.get("prior"):
            return {"attempts": len(seen), "calls": calls}
        if len(seen) >= 100:
            return None
        try:
            row = persisted(root, row["prior"])
        except (Fault, OSError, ValueError, TypeError, KeyError):
            return None


def review_delivery(root, state):
    """Enrich the response, never the recorded approval or an old delivery."""
    try:
        product(root, state["id"])
    except (Fault, OSError, ValueError, TypeError, KeyError) as exc:
        state["archive_warning"] = (
            str(exc) if isinstance(exc, Fault) else "交付原件无法核对"
        )
        return
    if not state.get("source") or "board_load" in state:
        return
    from .branch import check_plan

    try:
        _, old = product(root, state["source"])
        if old["bom"] != state["oldBom"] or old["ends"] != state["oldEnds"]:
            raise Fault("原板记录不匹配")
        rules = requirements_for(state["request"], old["plan"])
        current = check_plan(
            state["plan"], state["parts"], old["plan"], state["request"]
        )
        if current != state["calculation"]:
            raise Fault("归档计算条件不同")
        state["board_load"] = board_load(current, old, rules)
        state["recalculated"] = True
    except (Fault, OSError, TypeError, ValueError, KeyError):
        state["load_warning"] = "无法复核原板或合计电流，保留历史支路结果。"


class Job:
    def __init__(
        self, root, text, profile, source="", prior=None, *, grant, parent=None
    ):
        self.grant = grant
        previous = prior.state if prior else {}
        self.handoff = parent["summary"] if parent else previous.get("handoff")
        self.active = profile
        self.root = root
        self.key = uuid4().hex
        self.started = time.monotonic()
        self.calls = self.tokens = 0
        self.text = text
        self.parts = {}
        self.existing = None
        self.question = None
        self.cancel = threading.Event()
        self.source = source
        self.history = []
        self.feedback = None
        if prior:
            self.parts = prior.parts.copy()
            self.history = prior.history + [prior.signature()]
            self.feedback = prior.state["failure"]
        self.state = {
            "id": self.key,
            "time": now(),
            "status": "准备",
            "events": [],
            "source": source,
            "request": text,
            "parent": parent["id"] if parent else previous.get("parent"),
            "parent_run": parent["run_id"] if parent else previous.get("parent_run"),
            "handoff": self.handoff,
            "catalog": grant.mode,
            "public_keywords": list(grant.words),
            "round": len(self.history),
            "clarifications": list(previous.get("clarifications", [])),
            "prior": prior.key if prior else None,
        }
        folder = root / "runs" / self.key
        origin = None
        if source:
            origin, old = product(root, source)
            if old["source"]:
                raise Fault("当前版本只支持从单支路板增补一条支路")
            self.original = old
            self.existing = {
                "supply_pct": (old.get("requirements") or {}).get("supply_pct"),
                **{
                    k: old["plan"][k]
                    for k in (
                        "led",
                        "resistor",
                        "port",
                        "order",
                        "v",
                        "ma",
                        "positive",
                        "width",
                        "height",
                        "row",
                        "color",
                    )
                },
                "电气端点": old["ends"],
                "布局mil": old["layout"],
            }
            self.parts.update(old["parts"])
            self.state.update(
                oldPins=old["pins"],
                oldLayout=old["layout"],
                oldBom=old["bom"],
                oldPads=old["pads"],
                oldEnds=old["ends"],
            )
        self.tx = Transaction(folder, origin, self.report, self.cancel.is_set)
        self.file = folder / "job.json"
        self.save()

    def save(self):
        with lock:
            self.state.update(
                elapsed=round(time.monotonic() - self.started), calls=self.calls
            )
            tmp = self.file.with_suffix(".tmp")
            safe_path(tmp)
            tmp.write_text(canonical(self.state), "utf8")
            tmp.replace(self.file)

    def report(self, msg):
        with lock:
            self.state["events"].append({"time": now(), "message": msg})
            self.save()

    def signature(self):
        return canonical(
            [
                self.state["plan"][k]
                for k in (
                    "led",
                    "resistor",
                    "port",
                    "order",
                    "positive",
                    "v",
                    "ma",
                    "width",
                    "height",
                    "row",
                )
            ]
        )

    def plan(self):
        t = self.tx
        rules = requirements_for(self.text, self.existing)
        self.state["requirements"] = rules
        if self.source and not hasattr(t, "baseline"):
            self.report("只读提取原理图和 PCB，锁定原有图元")
            from .fabrication import inspect_base

            inspect_base(self)
        if hasattr(self, "reuse"):
            from .branch import check_plan, lookup, resolve

            self.report("按既有模型提案重新核对商品资料，新建隔离副本")
            proposal = self.reuse["plan"]
            with Catalog(t.cli, self.grant, t.guard, self.report) as ed:
                codes = [proposal[k] for k in ("led", "resistor", "port")]
                models = [self.reuse["parts"][code]["model"] for code in codes]
                queries = models + codes if ed.automatic else list(self.grant.words)
                fresh = {}
                lookup(ed, queries, fresh)
                if not set(codes) <= fresh.keys():
                    raise Fault("目录未能再次核实所选料号，请核对授权词或重新规划")
                bom = resolve(ed, codes, fresh)
                self.parts.update(fresh)
            calc = check_plan(proposal, bom, self.existing, self.text)
            if calc != self.reuse["calculation"]:
                raise Fault("选型参数已改变，需重新规划")
            selected = {"plan": proposal, "parts": bom, "calculation": calc}
        else:
            selected = design(self, self.feedback)
        self.state["candidates"] = [
            {k: p.get(k) for k in ("code", "model", "footprint", "brand")}
            for p in self.parts.values()
        ]
        if not selected:
            self.state.update(status="待补充", question=self.question)
            return
        if self.source:
            selected["board_load"] = board_load(
                selected["calculation"], self.original, rules
            )
        self.state.update(**selected)
        if self.source:
            self.state["parts"] = {**self.parts, **selected["parts"]}
        if self.signature() in self.history:
            raise Fault("与失败计划重复，终止纠错")
        op = {
            "type": "append" if self.source else "create",
            "requirements": rules,
            **selected,
        }
        if self.source:
            t.verify_path()
        else:
            self.report("在隔离目录导入空白图页，绑定全新原生工程")
            t.guard()
            work = t.folder / "work"
            work.mkdir()
            with session(t.cli) as ed:
                t.guard()
                ed.invoke(
                    "blank",
                    folder=work.as_posix() + "/",
                    name="Board",
                    uuid=str(uuid4()),
                )
            t.path = project_file(work / "Board")
            t.files = manifest(t.path.parent)
            with session(t.cli, t.path) as ed:
                t.identity = t.cli.identity(ed.sid, 5)
                if len(t.identity["documents"]) != 2:
                    raise Fault("新工程必须仅含一张空白原理图")
            t.verify_path()
        t.guard()
        digest = t.offer(
            {
                "target": str(t.path),
                "identity": t.identity,
                "operation": op,
                "revision": t.baseline.revision if self.source else None,
                "sourceEnds": self.state.get("oldEnds", []),
                "scope": "append-only" if self.source else "new",
            }
        )
        self.state.update(status="待授权", digest=digest, project=t.identity["name"])

    def execute(self, digest):
        from .fabrication import execute

        self.tx.consume(digest)
        execute(self)
        self.tx.guard()
        self.state.update(
            status="交付", path=str(self.tx.path), files=manifest(self.tx.path.parent)
        )

    def work(self, fn, *args):
        global active
        try:
            fn(*args)
        except Exception as exc:
            message = (
                str(exc)[:180]
                if isinstance(exc, Fault)
                else "数据或接口异常：" + type(exc).__name__
            )
            recovering = self.tx.used and self.source
            self.state.update(
                status="正在恢复" if recovering else "停止", reason=message
            )
            self.report(message)
            if recovering:
                try:
                    self.state.update(recovery=self.tx.restore())
                except Exception:
                    self.report("自动恢复未核实，保留独立恢复点和原工程")
                self.state.update(status="停止")
        finally:
            with lock:
                if self.cancel.is_set():
                    self.state.update(status="已取消")
                try:
                    self.save()
                finally:
                    active = None

    def start(self, status, fn, *args):
        global active
        if active:
            raise Fault("请等待当前工程任务完成")
        active = self.key
        self.state.update(status=status)
        try:
            self.save()
            threading.Thread(target=self.work, args=(fn, *args), daemon=True).start()
        except Exception:
            active = None
            self.state.update(status="停止", reason="无法启动任务，请检查本机运行环境")
            raise


def request_text(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= 1800
        or re.search(
            r"(?i)(?:api[-_ ]?key|sk-[a-z0-9]{8}|bearer |://|[a-z]:[\\/]|[a-z0-9_-]{48})",
            value,
        )
    ):
        raise Fault("仅允许简短普通需求，请移除凭据、路径和链接")
    return value.strip()


def dispatch(action, v, *, parent=None):
    with lock:
        root = workspace()
        if not root:
            if action == "history":
                return {"enabled": False, "items": []}
            raise Fault("尚未配置隔离目录")
        if action == "history":
            safe_path(root / "runs")
            items = []
            damaged = 0
            for path in (root / "runs").glob("*/job.json"):
                try:
                    a = persisted(root, path.parent.name)
                    if not all(
                        isinstance(a.get(k), str)
                        for k in ("time", "status", "request", "source")
                    ):
                        raise Fault("记录字段不全")
                except (
                    Fault,
                    ValueError,
                    OSError,
                    KeyError,
                    TypeError,
                    AttributeError,
                ):
                    damaged += 1
                    continue
                if a["id"] not in jobs and a["status"] not in (
                    "停止",
                    "交付",
                    "已取消",
                ):
                    a["status"] = "会话中止，需重新规划"
                items.append(
                    {
                        k: a.get(k)
                        for k in (
                            "id",
                            "time",
                            "status",
                            "source",
                            "summary",
                            "request",
                            "parent",
                            "prior",
                        )
                    }
                )
            return {
                "enabled": True,
                "warning": f"{damaged} 条工程记录不可用，已保留原文件"
                if damaged
                else None,
                "items": sorted(items, key=lambda a: a["time"], reverse=True),
                "current": active,
            }
        key = v.get("id", "")
        j = jobs.get(key)
        if j and j.root != root:
            raise Fault("隔离目录已切换，请重新规划")
        if action in ("image", "open"):
            source, old = product(root, key)
            if action == "open":
                return open_visible(editable(root, key, source, old["files"]))
            from base64 import b64encode

            if v.get("view") not in ("pcb", "sch", "assembly"):
                raise Fault("视图不可用")
            image = root / "runs" / key / (v["view"] + ".png")
            safe_path(image)
            data = image.read_bytes()
            if not data.startswith(b"\x89PNG"):
                raise Fault("预览文件无效")
            return {"src": "data:image/png;base64," + b64encode(data).decode("ascii")}
        if action == "get":
            state = copy.deepcopy(j.state) if j else persisted(root, key)
            if (
                state.get("threeD")
                and (root / "runs" / key / "assembly.png").is_file()
                and "assembly" not in state.get("previews", [])
            ):
                state.setdefault("previews", []).append("assembly")
            if j is None and state["status"] not in ("停止", "交付", "已取消"):
                state["status"] = "会话中止，需重新规划"
                state.pop("digest", None)
            state["resumable"] = j is not None
            state["planning_usage"] = planning_usage(root, state)
            if state["status"] == "交付":
                review_delivery(root, state)
            return state
        if action in ("start", "retry", "answer", "correct"):
            grant = Grant.read(v, required=True)
            if v.get("locks") or v.get("firmware") or v.get("module"):
                raise Fault(
                    "当前原生执行器不能保障额外锁定项或附件约束，请仅运行只读分析"
                )
        if action == "retry":
            if active:
                raise Fault("已有任务正在运行")
            old = persisted(root, key)
            if (
                old["status"] != "停止"
                or not old.get("plan")
                or old.get("failure")
                or locks_for(old["request"])
                or v.get("confirm") is not True
            ):
                raise Fault("不能复用此提案")
            j = Job(
                root,
                request_text(old["request"]),
                registry.current(resolve=False)[0],
                old["source"],
                grant=grant,
            )
            j.reuse = old
            j.history = old.get("previousPlans", [])
            j.state.update(prior=key, round=old["round"], previousPlans=j.history)
            jobs[j.key] = j
            j.start("规划中", j.plan)
        elif action in ("start", "correct", "answer"):
            if active:
                raise Fault("已有任务正在运行")
            policy(root)
            profile = authorized_model(v)
            if action == "start":
                text = request_text(v["text"])
                if locks_for(text):
                    raise Fault("需求含禁止修改项，请先用只读分析核对范围")
                j = Job(
                    root, text, profile, v.get("source", ""), grant=grant, parent=parent
                )
            elif not j or profile != j.active:
                raise Fault("会话或配置已失效")
            elif action == "correct":
                if (
                    not j.state.get("failure")
                    or j.state["status"] != "停止"
                    or (j.source and not j.state.get("recovery"))
                    or j.state["round"] >= 3
                    or j.state.get("correction")
                ):
                    raise Fault("无法继续纠错")
                prior = j
                j = Job(root, j.text, profile, j.source, j, grant=grant)
                j.state.update(round=prior.state["round"] + 1, previousPlans=j.history)
                prior.state["correction"] = j.key
                prior.save()
            else:
                if j.state["status"] != "待补充":
                    raise Fault("没有待补证任务")
                answer = request_text(v["text"])
                if locks_for(answer):
                    raise Fault("新增禁止修改项，请停止后重新核对范围")
                j.text = request_text(j.text + "\n补充：" + answer)
                j.state["clarifications"].append(
                    dict(question=j.question, answer=answer)
                )
                j.grant = grant
                j.state.update(
                    request=j.text,
                    question=None,
                    catalog=grant.mode,
                    public_keywords=list(grant.words),
                )
            jobs[j.key] = j
            j.start("规划中", j.plan)
        elif not j:
            raise Fault("任务已过期")
        elif action == "approve":
            if (
                j.state["status"] != "待授权"
                or active
                or j.cancel.is_set()
                or v.get("digest") != j.tx.digest
                or j.active != registry.current(resolve=False)[0]
            ):
                raise Fault("授权已失效")
            j.start("执行中", j.execute, v["digest"])
        elif action == "cancel":
            if j.state["status"] in ("停止", "交付", "已取消"):
                raise Fault("任务已结束")
            j.cancel.set()
            j.state.update(status="正在停止" if active == j.key else "已取消")
            j.save()
        else:
            raise Fault("不支持的工程操作")
        return dict(copy.deepcopy(j.state), resumable=True)
