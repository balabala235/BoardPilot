"""手动运行的只读实机验收。结果仅存本地。"""

import argparse
import json
import subprocess
import time
from uuid import uuid4

from . import VERSION
from .cli import CLI, ROOT, now
from .facts import build


def main():
    parser = argparse.ArgumentParser(description="工程读回基准")
    parser.add_argument("--session", help="不提供时只列出活动会话")
    parser.add_argument("--expect", help="指定预期工程全名")
    parser.add_argument("--parts", type=int)
    parser.add_argument("--nets", type=int)
    parser.add_argument("--pins", type=int)
    parser.add_argument("--pcb", choices=["present", "absent"])
    parser.add_argument("--case-id")
    parser.add_argument("--experiment-group", choices=list("ABCD"))
    opts = parser.parse_args()
    cli = CLI()
    if not opts.session:
        print(cli.doctor())
        for row in cli.sessions():
            print(row["id"], row["label"])
        return
    if not opts.expect:
        parser.error("需要 --expect 防止误读其他窗口")
    folder = ROOT / ".runtime" / uuid4().hex
    folder.mkdir(parents=True)
    start = time.monotonic()
    record = dict(
        run_id=folder.name,
        time=now(),
        version=VERSION,
        action_type="benchmark_read",
        experiment_group=opts.experiment_group,
        case_id=opts.case_id,
        task="读取与独立计数核验",
        constraints=vars(opts),
        result="BLOCKED",
        model=None,
        output=None,
        tokens=None,
        cost=None,
        changes=None,
        commit=None,
        error=None,
    )
    try:
        try:
            record["commit"] = (
                subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=3
                )
                .decode()
                .strip()
            )
        except (OSError, subprocess.SubprocessError):
            pass
        record["eda"] = cli.doctor()
        identity = cli.identity(opts.session, 5)
        if identity["name"] != opts.expect:
            raise ValueError("工程名称与预期不符")
        project = build(cli.read(opts.session, identity))
        record["revision"] = project.evidence.revision
        (folder / "facts.json").write_text(project.model_dump_json(indent=2), "utf8")
        parts = [p for doc in project.schematics for p in doc.parts]
        actual = dict(
            parts=len(parts),
            nets=sum(len(d.nets) for d in project.schematics),
            pins=sum(len(p.pins) for p in parts),
            pcb="present" if project.pcbs else "absent",
        )
        record["observed"] = actual
        checks = [
            actual[k] == v
            for k, v in vars(opts).items()
            if k in actual and v is not None
        ]
        errors = [d.code for d in project.diagnostics if d.code.endswith("_ERROR")]
        if errors or project.blocked:
            record["error"] = errors or [d.code for d in project.diagnostics]
            record["result"] = "UNKNOWN"
        elif checks:
            record["result"] = "PASS" if all(checks) else "FAIL"
        else:
            record["result"] = "OBSERVED"
        print(project.name, actual, record["result"])
    except Exception as exc:
        record["error"] = type(exc).__name__
        raise
    finally:
        record.update(
            calls=cli.events,
            retries=sum(bool(e.get("retry")) for e in cli.events),
            elapsed_ms=round(1000 * (time.monotonic() - start)),
        )
        (folder / "run.json").write_text(
            json.dumps(record, indent=2, ensure_ascii=False), "utf8"
        )
        print("本地记录", folder)
    if record["result"] in ("UNKNOWN", "FAIL"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
