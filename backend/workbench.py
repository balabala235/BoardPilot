"""One task API. The only writer remains the scoped native transaction runner."""

from threading import Lock

from . import agent, working_copy, workshop
from .cli import Fault
from .delivery import snapshot

_choosing = Lock()


def native_state(row):
    return dict(
        row,
        kind="native",
        mode="智能改版" if row.get("source") else "从零设计",
        running=row["status"] in ("准备", "规划中", "执行中", "正在停止", "正在恢复"),
    )


def link(request, cache, lock, cli):
    """Transfer a validated reference, never a previous tool result or permission."""
    previous = agent.dispatch("get", {"id": request["parent"]}, cache, lock, cli)
    if (
        previous.get("running")
        or not previous.get("run_id")
        or previous["run_id"] != request.get("parent_run")
        or previous.get("source", "") != request.get("source", "")
        or request.get("id")
        or not (
            previous["mode"] == request["mode"]
            or (previous["mode"], request["mode"]) == ("工程审查", "智能改版")
        )
    ):
        raise Fault("任务、模式或工程已变化，请重新打开原任务")
    origin = previous.get("model") or previous.get("origin_model")
    if origin and request.get("consent"):
        profile = {
            k: v for k, v in (request.get("active") or {}).items() if k != "epoch"
        }
        if origin != profile:
            raise Fault("模型已切换，请新建任务")
    if request.get("kind") == "native":
        if previous.get("locks") or previous.get("module") or previous.get("firmware"):
            raise Fault("不能忽略上轮锁定项或资料，当前仅支持只读分析")
        if previous["mode"] == "工程审查" and not request.get("text", "").strip():
            raise Fault("请补充希望改动的功能")
        if previous.get("project_id"):
            if not previous.get("source"):
                raise Fault("只允许从已验收的独立交付工程改版")
            project, _ = snapshot(previous["source"])
            if (project.uuid, project.evidence.revision) != (
                previous["project_id"],
                previous["revision"],
            ):
                raise Fault("上轮交付工程快照失效")
        # All user turns are visible in the original conversation. Don't import
        # evidence IDs, generated scripts or the approval digest into a new run.
        request["text"] = "\n".join(
            filter(None, [*previous["turns"], request.get("text", "").strip()])
        )
    previous["summary"] = {
        "模式": previous["mode"],
        "上轮结果": previous["status"],
        "待核对": [
            k
            for k, v in (previous.get("audit") or {}).items()
            if v in ("FAIL", "UNKNOWN")
        ],
        "建议": [
            {k: r["plan"].get(k) for k in ("title", "scope", "changes")}
            for r in previous.get("reports", [])
            if r.get("status") != "FAIL"
        ][:3],
    }
    if request.get("kind") == "native":
        # Treat model-generated summary text like any other outbound input.
        for plan in previous["summary"]["建议"]:
            for field in (plan["title"], *plan["changes"]):
                workshop.request_text(field)
    return previous


def dispatch(action, request, cache, lock, cli):
    v = dict(request)
    if action == "disconnect":
        if v.get("kind") != "native" or not v.get("id"):
            raise Fault("未指定后台副本")
        with _choosing:
            working_copy.background.close(v["id"])
        return {"ok": True}
    if action == "import":
        if (
            set(v) != {"kind", "confirm"}
            or v["kind"] != "native"
            or v["confirm"] is not True
        ):
            raise Fault("请选择本机文件并同意打开副本")
        root = workshop.workspace()
        if not root:
            raise Fault("请先配置本机隔离工程目录")
        if not _choosing.acquire(blocking=False):
            raise Fault("请先完成当前文件选择")
        try:
            file = working_copy.choose_project()
            if file is None:
                return {"cancelled": True}
            if workshop.workspace() != root:
                raise Fault("隔离目录已改变，请重新选择")
            return working_copy.background.open(working_copy.import_project(root, file))
        finally:
            _choosing.release()
    kind = v.get("kind", "analysis")
    if action not in ("history", "start") and not v.get("id"):
        raise Fault("请选择要操作的任务")
    if action == "history" and kind == "all":
        rows = [
            dict(x, kind="analysis")
            for x in agent.dispatch(action, {}, cache, lock, cli)
        ]
        try:
            native = workshop.dispatch(action, {})
            rows.extend(native_state(a) for a in native["items"])
        except (Fault, ValueError, OSError, KeyError):
            native = {
                "enabled": False,
                "warning": "工程记录不可用，请检查隔离目录和交付记录。只读分析仍可用。",
            }
        return {
            "enabled": native["enabled"],
            "warning": native.get("warning"),
            "items": sorted(
                rows, key=lambda item: item.get("time") or "", reverse=True
            ),
        }
    if kind not in ("analysis", "native"):
        raise Fault("未知任务类型")
    parent = None
    if action == "start":
        if kind == "native":
            expected = "智能改版" if v.get("source") else "从零设计"
            if (
                v.get("mode", expected) != expected
                or v.get("id")
                or v.get("sid")
                or v.get("token")
            ):
                raise Fault("只支持新建或从已验收的单支路工程改版，不能写入当前窗口")
            v["mode"] = expected
        if v.get("parent"):
            parent = link(v, cache, lock, cli)
    if kind == "native":
        result = workshop.dispatch(action, v, parent=parent)
        return native_state(result) if "status" in result else result
    result = agent.dispatch(action, v, cache, lock, cli, parent=parent)
    if action == "get":
        result["kind"] = "analysis"
    return result
