"""Cross-mode permissions, handoff and polling, with no HTTP or editor writes."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from test_workbench import fixture

from backend import agent, branch, workbench, working_copy, workshop
from backend.access import Catalog, Grant
from backend.changes import manifest
from backend.cli import Fault
from backend.facts import build


class PublicCatalog(unittest.TestCase):
    def test_no_session_before_grant_or_for_invalid_terms(self):
        with patch("backend.access.session") as launch:
            for args in (
                {},
                {"library": "old-sid"},
                {"catalog": "list", "public_keywords": []},
                {"catalog": "list", "public_keywords": ["X1"] * 11},
                {"catalog": "auto", "public_keywords": ["R1"]},
                {"catalog": True},
                {"catalog": "list", "public_keywords": ["not/../public"]},
            ):
                with self.subTest(args=args), self.assertRaises(Fault):
                    Grant.read(args, required=True)
            for grant, word in (
                (Grant(), "LED"),
                (Grant("list", ("LED",)), "led"),
                (Grant("auto"), "https://example.invalid"),
                (Grant("auto"), "C:/private/file"),
            ):
                with (
                    self.assertRaises(Fault),
                    Catalog(None, grant, Mock(), Mock()) as tool,
                ):
                    tool.search([word])
            launch.assert_not_called()

    def test_limited_search_no_series_expansion_and_bound_recheck(self):
        with patch("backend.access.session") as launch:
            editor = launch.return_value.__enter__.return_value
            editor.owned.return_value = {}
            editor.invoke.side_effect = [[[{"code": "C123"}]], [{"code": "C123"}]]
            word = "AB-1234XYZ"
            self.assertEqual(branch.series([word]), ["AB-1234"])
            grant = Grant.read({"catalog": "list", "public_keywords": [word]})
            with Catalog("cli", grant, Mock(), Mock()) as tool:
                with self.assertRaises(Fault):
                    tool.verify(["C123"])
                branch.lookup(tool, [word], {})
                editor.invoke.assert_called_once_with("library", queries=[word])
                with self.assertRaises(Fault):
                    tool.verify(["C123", "C777"])
                with self.assertRaises(Fault):
                    tool.search(["C123"])
                self.assertEqual(tool.verify(["C123"]), [{"code": "C123"}])
            with (
                self.assertRaises(Fault),
                Catalog("cli", grant, Mock(), Mock()) as fresh,
            ):
                fresh.verify(["C123"])
            launch.assert_called_once_with("cli")
            launch.return_value.__exit__.assert_called_once()
            self.assertEqual(editor.invoke.call_count, 2)

    def test_rebound_session_or_cancel_never_queries(self):
        with patch("backend.access.session") as launch:
            editor = launch.return_value.__enter__.return_value
            editor.owned.return_value = {"path": "user-project"}
            with (
                self.assertRaises(Fault),
                Catalog(None, Grant("auto"), Mock(), Mock()) as tool,
            ):
                tool.search(["LED"])
            editor.owned.return_value = {}
            guard = Mock(side_effect=[None, Fault("取消")])
            with (
                self.assertRaisesRegex(Fault, "取消"),
                Catalog(None, Grant("auto"), guard, Mock()) as tool,
            ):
                tool.search(["LED"])
            editor.invoke.assert_not_called()

    def test_session_local_positive_cache_still_rechecks_selected_code(self):
        with patch("backend.access.session") as launch:
            editor = launch.return_value.__enter__.return_value
            editor.owned.return_value = {}
            editor.invoke.side_effect = [
                [[{"code": "C123"}], []],
                [[{"code": "C456"}]],
                [{"code": "C123"}],
                [{"code": "C123"}],
            ]
            with Catalog(None, Grant("auto"), Mock(), Mock()) as tool:
                tool.search(["LED", "LED", "R1"])
                hits = tool.search(["R1", "LED"])
                self.assertEqual([x[0]["code"] for x in hits], ["C456", "C123"])
                tool.verify(["C123"])
                tool.verify(["C123"])
            self.assertEqual(editor.invoke.call_count, 4)
            self.assertEqual(
                editor.invoke.call_args_list[1].kwargs, {"queries": ["R1"]}
            )


class UnifiedTasks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(agent, "directory", self.root))
        self.enterContext(patch.object(workshop, "workspace", return_value=self.root))
        self.enterContext(patch.object(workshop, "jobs", {}))
        self.enterContext(patch.object(workshop, "policy"))
        self.enterContext(
            patch.object(threading.Thread, "start", lambda thread: thread.run())
        )
        self.profile = {"timeout": 15, "epoch": 1}
        self.enterContext(
            patch.object(agent.registry, "current", return_value=(self.profile, ""))
        )
        self.cli = Mock()
        self.enterContext(patch("backend.execution.CLI", return_value=self.cli))
        self.cache = {}
        self.ask = ('{"tool":"ask","question":"供电范围？"}', 12)
        self.model = self.enterContext(
            patch.object(branch, "call", return_value=self.ask)
        )
        self.general = self.enterContext(patch.object(agent, "call"))
        self.launch = self.enterContext(patch("backend.access.session"))
        self.approval = {"consent": True, "active": self.profile}

    def request(self, action, kind="analysis", **v):
        return workbench.dispatch(
            action, dict(v, kind=kind), self.cache, threading.RLock(), self.cli
        )

    def read(self, **v):
        result = self.request(
            "start", **dict({"mode": "从零设计", "text": "考虑直流指示支路"}, **v)
        )
        return self.request("get", id=result["id"])

    def test_read_only_to_native_requires_fresh_grants(self):
        old = self.read()
        args = {"text": "目标 4 mA", "parent": old["id"], "parent_run": old["run_id"]}
        for extra in (
            {},
            self.approval,
            {"catalog": "auto"},
            {"catalog": "auto", "active": {}, "consent": True},
        ):
            with self.assertRaises(Fault):
                self.request("start", "native", **args, **extra)
        self.assertFalse((self.root / "runs").exists())
        self.model.assert_not_called()
        job = self.request("start", "native", catalog="auto", **args, **self.approval)
        self.assertEqual((job["status"], job["parent"]), ("待补充", old["id"]))
        self.assertEqual(job["request"], "考虑直流指示支路\n目标 4 mA")
        self.assertNotIn("digest", job)
        self.launch.assert_not_called()
        for action in ("correct", "retry", "answer"):
            with self.assertRaisesRegex(Fault, "检索"):
                self.request(action, "native", id=job["id"], text="5V", **self.approval)
        self.model.assert_called_once()
        job = self.request(
            "answer",
            "native",
            id=job["id"],
            text="5V",
            catalog="list",
            public_keywords=["LED"],
            **self.approval,
        )
        self.assertEqual(job["catalog"], "list")
        self.assertEqual(
            job["clarifications"], [{"question": "供电范围？", "answer": "5V"}]
        )
        self.assertIn("5V", job["request"])
        with self.assertRaisesRegex(Fault, "授权"):
            self.request("approve", "native", id=job["id"], digest="made-up")
        rows = self.request("history", "all")["items"]
        self.assertEqual({x["kind"] for x in rows}, {"analysis", "native"})
        self.request("cancel", "native", id=job["id"])
        self.assertEqual(
            self.request("get", "native", id=job["id"])["status"], "已取消"
        )

    def test_readonly_batch_and_continuation_do_not_share_grant(self):
        editor = self.launch.return_value.__enter__.return_value
        editor.owned.return_value = {}
        editor.invoke.return_value = [
            [
                {
                    "code": "C123",
                    "model": "part",
                    "description": "part",
                    "footprint": "box",
                }
            ]
        ]
        steps = [
            ('{"action":"catalog","query":"part"}', 20),
            ('{"action":"ask","questions":["供电？"]}', 10),
        ]
        self.general.side_effect = steps * 2
        old = self.read(catalog="auto", **self.approval)
        self.assertEqual(old["evidence"]["E1"]["data"]["matches"][0]["code"], "C123")
        continued = self.read(id=old["id"], text="5V", **self.approval)
        self.assertNotIn("E1", continued["evidence"])
        self.assertEqual(continued["catalog"], "off")
        self.assertTrue(
            any("未授权公开器件" in e["message"] for e in continued["events"])
        )
        editor.invoke.assert_called_once_with("library", queries=["part"])
        self.launch.assert_called_once_with(self.cli)

    def test_disconnected_bridge_stops_before_model_but_offline_checks_still_run(self):
        self.cli.check_bridge.side_effect = Fault("OFFLINE")
        job = self.request(
            "start", "native", text="指示板", catalog="auto", **self.approval
        )
        self.assertIn("OFFLINE", job["reason"])
        self.assertIn("OFFLINE", self.read(catalog="auto", **self.approval)["status"])
        self.assertEqual(self.read()["delivery"], "checks")
        self.assertEqual(self.cli.check_bridge.call_count, 2)
        self.general.assert_not_called()
        self.model.assert_not_called()
        self.launch.assert_not_called()

    def test_open_only_verified_delivery_in_visible_window(self):
        key = uuid4().hex
        directory = self.root / "runs" / key / "work" / "Board"
        directory.mkdir(parents=True)
        project = directory / "Board.eprj3"
        project.write_bytes(b"independent")
        state = {"id": key, "files": manifest(directory), "status": "交付"}
        (directory.parent.parent / "job.json").write_text(json.dumps(state))
        copy_path = self.root / "edits" / key / "Board" / project.name
        session = {
            "headless": False,
            "sessionId": "visible",
            "status": "alive",
            "path": str(copy_path),
        }
        with patch.object(working_copy, "CLI", return_value=self.cli):
            self.cli._call.side_effect = [
                [],
                session,
                [session],
                [],
                {**session, "path": str(project)},
            ]
            result = self.request("open", "native", id=key)
            self.assertEqual(Path(result["path"]), copy_path)
            self.assertEqual(copy_path.read_bytes(), b"independent")
            copy_path.write_bytes(b"manual edits")
            self.assertTrue(self.request("open", "native", id=key)["reused"])
            self.assertEqual(project.read_bytes(), b"independent")
            self.assertEqual(copy_path.read_bytes(), b"manual edits")
            with self.assertRaisesRegex(Fault, "窗口"):
                self.request("open", "native", id=key)
            project.write_bytes(b"modified")
            with self.assertRaisesRegex(Fault, "更改"):
                self.request("open", "native", id=key)
            state = workshop.dispatch("get", {"id": key})
            self.assertIn("更改", state["archive_warning"])
        self.cli._call.assert_called_with(
            "open", "--path", copy_path.as_posix(), "--no-headless"
        )

    def test_desktop_import_only_after_selection_and_no_mixed_directory(self):
        source = self.root / "source"
        (source / "sch").mkdir(parents=True)
        project = source / "电路.eprj3"
        project.write_bytes(b"project")
        (source / "sch" / "example.esch2").write_bytes(b"page")
        with (
            patch.object(working_copy, "choose_project", return_value=None) as choose,
            patch.object(working_copy.background, "open") as show,
        ):
            for args in ({}, {"path": str(project), "confirm": True}):
                with self.assertRaises(Fault):
                    self.request("import", "native", **args)
            choose.assert_not_called()
            self.assertTrue(self.request("import", "native", confirm=True)["cancelled"])
            choose.return_value = project
            (source / "other.txt").write_bytes(b"unrelated")
            with self.assertRaisesRegex(Fault, "其他文件"):
                self.request("import", "native", confirm=True)
            show.assert_not_called()
            (source / "other.txt").unlink()
            self.request("import", "native", confirm=True)
            work = show.call_args.args[0]
            self.assertTrue(work.is_relative_to(self.root / "imports"))
            self.assertEqual(manifest(work.parent), manifest(source))
            self.model.assert_not_called()
            self.general.assert_not_called()

    def test_background_only_closes_its_own_session(self):
        with (
            patch.object(working_copy, "session") as session,
            patch.object(working_copy, "background", working_copy.ImportedWindow()),
        ):
            owned = session.return_value.__enter__.return_value
            owned.sid = "owned"
            working_copy.background.open(self.root / "copy.eprj3")
            with self.assertRaises(Fault):
                self.request("disconnect", "native", id="not-owned")
            session.return_value.__exit__.assert_not_called()
            self.request("disconnect", "native", id="owned")
            session.return_value.__exit__.assert_called_once()

    def test_no_implicit_code_lookups_on_limited_native_grant(self):
        self.model.side_effect = [
            ('{"tool":"calculate","v":5,"ma":4,"led":"C1234","resistor":""}', 23),
            self.ask,
        ]
        job = self.request(
            "start",
            "native",
            text="指示灯",
            catalog="list",
            public_keywords=["LED"],
            **self.approval,
        )
        self.assertEqual(job["status"], "待补充")
        self.assertTrue(any("超出本轮" in e["message"] for e in job["events"]))
        self.launch.assert_not_called()

    def test_no_stale_parent_lock_bypass_or_live_write(self):
        old = self.read(locks=["PCB"])
        for extra in (
            {"parent_run": old["run_id"]},
            {"parent_run": uuid4().hex},
            {"sid": "live"},
            {"mode": "智能改版"},
        ):
            with self.assertRaises(Fault):
                self.request(
                    "start",
                    "native",
                    catalog="auto",
                    text="5V",
                    parent=old["id"],
                    **extra,
                    **self.approval,
                )
        self.model.assert_not_called()
        self.assertFalse((self.root / "runs").exists())

    def test_broken_job_does_not_hide_working_history_or_reactivate_approval(self):
        job = self.request(
            "start", "native", catalog="auto", text="指示板", **self.approval
        )
        path = self.root / "runs" / uuid4().hex / "job.json"
        path.parent.mkdir()
        path.write_text("{")
        workshop.jobs.clear()
        history = self.request("history", "all")
        self.assertTrue(history["enabled"])
        self.assertTrue(history["warning"])
        self.assertEqual([x["id"] for x in history["items"]], [job["id"]])
        state = self.request("get", "native", id=job["id"])
        self.assertFalse(state["resumable"])
        self.assertFalse(state["running"])
        self.assertIn("会话中止", state["status"])
        with self.assertRaises(Fault):
            self.request(
                "answer",
                "native",
                id=job["id"],
                text="5V",
                catalog="auto",
                **self.approval,
            )
        self.model.assert_called_once()

    def test_approval_still_binds_displayed_plan_and_is_single_use(self):
        def prepare(job):
            ticket = job.tx.offer({"target": "isolated", "scope": "new"})
            job.state.update(status="待授权", digest=ticket)

        def apply(job, digest):
            job.tx.consume(digest)
            job.state.update(status="交付")

        with (
            patch.object(workshop.Job, "plan", prepare),
            patch.object(
                workshop.Job, "execute", autospec=True, side_effect=apply
            ) as write,
        ):
            job = self.request(
                "start", "native", catalog="auto", text="指示板", **self.approval
            )
            self.assertEqual(job["status"], "待授权")
            with self.assertRaises(Fault):
                self.request("approve", "native", id=job["id"], digest="wrong")
            write.assert_not_called()
            ticket = {"id": job["id"], "digest": job["digest"]}
            done = self.request("approve", "native", **ticket)
            self.assertEqual(done["status"], "交付")
            with self.assertRaises(Fault):
                self.request("approve", "native", **ticket)
            write.assert_called_once()
            self.launch.assert_not_called()

    def test_review_to_revision_revalidates_snapshot_and_preserves_locks(self):
        raw = fixture()
        raw["pages"][0].update(page_ids=["sheet"])
        raw["pages"][0]["parts"][0].update(page="sheet")
        raw["identity"] = dict(raw["identity"], documents=["doc", "sheet"])
        source = uuid4().hex
        rows = [{"type": "sch", "id": "sheet", "issues": []}]
        with patch(
            "backend.delivery.snapshot", return_value=(build(raw), rows)
        ) as check:
            review = self.read(mode="工程审查", source=source, locks=["固件"])
            self.assertEqual(review["delivery"], "checks")
            self.assertEqual(review["evidence"]["official"]["tool"], "交付快照")
            args = {
                "mode": "智能改版",
                "source": source,
                "parent": review["id"],
                "parent_run": review["run_id"],
                "text": "增加一路",
            }
            new = self.read(**args)
            self.assertEqual(new["locks"], ["固件"])
            self.assertEqual(new["parent"], review["id"])
            self.assertNotIn("official", new["evidence"])
            self.assertEqual(new["turns"], review["turns"] + ["增加一路"])
            raw["pages"][0]["name"] = "changed"
            check.return_value = build(raw), rows
            with self.assertRaises(Fault):
                self.read(**args)
            with self.assertRaises(Fault):
                self.read(**dict(args, source=uuid4().hex))
        self.general.assert_not_called()
        self.cli.read.assert_not_called()
        self.cli.inspect.assert_not_called()
