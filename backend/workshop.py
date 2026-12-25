"""Private workbench jobs: model proposes, human releases one digest, EDA executes."""

import copy
import json
import re
import threading
import time
from uuid import uuid4

from .acceptance import canonical
from .branch import design
from .changes import manifest
from .cli import Fault, now
from .execution import Transaction
from .meter import policy, safe_path, workspace
from .native import project_file, session
from .providers import registry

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


class Job:
    def __init__(self, root, text, profile, source="", prior=None):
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
            "round": len(self.history),
            "prior": prior.key if prior else None,
        }
        folder = root / "runs" / self.key
        origin = None
        if source:
            origin, old = product(root, source)
            if old["source"]:
                raise Fault("当前版本只支持从单支路板增补一条支路")
            self.existing = {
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
        if self.source and not hasattr(t, "baseline"):
            self.report("只读提取原理图和 PCB，锁定原有图元")
            from .fabrication import inspect_base

            inspect_base(self)
        if hasattr(self, "reuse"):
            from .branch import check_plan, lookup, resolve

            self.report("按既有模型提案重新核对商品资料，新建隔离副本")
            proposal = self.reuse["plan"]
            with session(t.cli) as ed:
                codes = [proposal[k] for k in ("led", "resistor", "port")]
                queries = [self.reuse["parts"][code]["model"] for code in codes]
                lookup(ed, queries + codes, self.parts)
                if not set(codes) <= self.parts.keys():
                    raise Fault("目录未能再次核实所选料号")
                bom = resolve(ed, codes, self.parts)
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
        self.state.update(**selected)
        if self.source:
            self.state["parts"] = {**self.parts, **selected["parts"]}
        if self.signature() in self.history:
            raise Fault("与失败计划重复，终止纠错")
        op = {"type": "append" if self.source else "create", **selected}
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
            self.state.update(
                status="已取消" if self.cancel.is_set() else "停止", reason=message
            )
            self.report(message)
            if self.tx.used and self.source:
                try:
                    self.state.update(recovery=self.tx.restore())
                except Exception:
                    self.report("自动恢复未核实，保留独立恢复点和原工程")
        finally:
            with lock:
                if self.cancel.is_set():
                    self.state.update(status="已取消")
                self.save()
                active = None

    def start(self, status, fn, *args):
        global active
        if active:
            raise Fault("请等待当前工程任务完成")
        active = self.key
        self.state.update(status=status)
        self.save()
        threading.Thread(target=self.work, args=(fn, *args), daemon=True).start()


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


def dispatch(action, v):
    with lock:
        root = workspace()
        if not root:
            if action == "history":
                return {"enabled": False, "items": []}
            raise Fault("尚未配置隔离目录")
        if action == "history":
            safe_path(root / "runs")
            items = []
            for path in (root / "runs").glob("*/job.json"):
                a = persisted(root, path.parent.name)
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
                        )
                    }
                )
            return {
                "enabled": True,
                "items": sorted(items, key=lambda a: a["time"], reverse=True),
                "current": active,
            }
        key = v.get("id", "")
        j = jobs.get(key)
        if action in ("image", "open"):
            source, _ = product(root, key)
            if action == "open":
                from .cli import CLI

                CLI()._call("open", "--path", project_file(source).as_posix())
                return {"ok": True}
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
            return state
        if action == "retry":
            if active:
                raise Fault("已有任务正在运行")
            old = persisted(root, key)
            if (
                old["status"] != "停止"
                or not old.get("plan")
                or old.get("failure")
                or v.get("confirm") is not True
            ):
                raise Fault("不能复用此提案")
            j = Job(
                root,
                request_text(old["request"]),
                registry.current(resolve=False)[0],
                old["source"],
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
            profile = registry.current(resolve=False)[0]
            if v.get("active") != profile or v.get("consent") is not True:
                raise Fault("请确认当前模型与数据范围")
            if action == "start":
                j = Job(root, request_text(v["text"]), profile, v.get("source", ""))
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
                j = Job(root, j.text, profile, j.source, j)
                j.state.update(round=prior.state["round"] + 1, previousPlans=j.history)
                prior.state["correction"] = j.key
                prior.save()
            else:
                if j.state["status"] != "待补充":
                    raise Fault("没有待补证任务")
                j.text = request_text(j.text + "\n补充：" + request_text(v["text"]))
                j.state.update(request=j.text, question=None)
            jobs[j.key] = j
            j.start("规划中", j.plan)
        elif not j:
            raise Fault("任务已过期")
        elif action == "approve":
            if (
                j.state["status"] != "待授权"
                or v["digest"] != j.tx.digest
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
        return copy.deepcopy(j.state)
