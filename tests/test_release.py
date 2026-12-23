import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
from backend import server
from backend.cli import CLI, Fault
from backend.facts import build
from backend.model import Answer, Task, analyse
from test_workbench import fixture, IDENT, SID


class EvidenceTests(unittest.TestCase):
    def review(self, **fields):
        provider = Mock()
        provider.complete.return_value = (
            Answer(
                goal="分析",
                constraints=[],
                missing=[],
                recommendation=0,
                reason="引用接口",
                options=[
                    dict(plan="可直接接入", scope=["接线"], risks=[], evidence=["R0"])
                ],
            ),
            {},
        )
        spec = dict(
            interface="I2C",
            address=31,
            voltage="3.3 V",
            current="4 mA",
            pullup="4.7 kΩ",
        )
        spec.update(fields)
        return analyse(
            build(fixture()),
            Task(
                question="能否接入？",
                consent=True,
                firmware={"occupied_addresses": []},
                module=spec,
            ),
            provider,
        )

    def test_sda_only(self):
        result = self.review()
        self.assertIn(0, result["rejected"])
        self.assertIn("SDA/SCL", " ".join(result["missing"]))
        self.assertEqual(result["status"], "需补证或重选")

    def test_unknown_fields(self):
        result = self.review(voltage="未知", current="N/A", pullup="待核实")
        self.assertTrue({"工作电压", "电流预算", "上拉条件"} <= set(result["missing"]))
        self.assertEqual(result["materials"]["voltage"], "UNKNOWN")

    def test_evidence_states(self):
        result = self.review(voltage=None, current="0 mA", pullup="冲突")
        self.assertEqual(result["materials"]["voltage"], "MISSING")
        self.assertEqual(result["materials"]["current"], "UNKNOWN")
        self.assertEqual(result["materials"]["pullup"], "CONFLICT")

    def test_mismatched_bus(self):
        from backend.model import bus_pair

        self.assertFalse(bus_pair(["SDA1", "SCL2"]))
        self.assertFalse(bus_pair(["SDA", "SCL", "SCL2"]))
        self.assertTrue(bus_pair(["I2C0_SDA", "I2C0_SCL"]))


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.q = server.Query(sid=SID, token="sample")
        self.project = build(fixture())
        server.cache.update(
            sid=SID, token=self.q.token, identity=IDENT, project=self.project
        )
        self.addCleanup(server.cache.clear)

    def test_identity_only(self):
        with patch.object(server.cli, "identity", return_value=IDENT):
            result = server.run("check", self.q, {})
        self.assertTrue(result["identity_valid"])
        self.assertEqual(result["freshness"], "UNKNOWN")
        self.assertNotIn("valid", result)

    def test_same_uuid_edit(self):
        changed = fixture()
        changed["pages"][0]["parts"][0]["x"] = 10
        with (
            patch.object(server.cli, "identity", return_value=IDENT),
            patch.object(server.cli, "read", return_value=changed),
        ):
            with self.assertRaisesRegex(Fault, "STALE"):
                server.run("export", self.q, {})

    def test_export_evidence(self):
        with (
            patch.object(server.cli, "identity", return_value=IDENT),
            patch.object(server.cli, "read", return_value=fixture()),
        ):
            result = server.run("export", self.q, {})
        self.assertEqual(result["revision"], self.project.evidence.revision)
        self.assertEqual(result["freshness"], "MATCH_AT_READ")

    def test_same_name_different_uuid(self):
        with patch.object(
            server.cli, "identity", return_value=dict(IDENT, uuid="other")
        ):
            with self.assertRaisesRegex(Fault, "STALE"):
                server.run("export", self.q, {})

    def test_edit_during_read(self):
        changed = fixture()
        changed["pages"][0]["parts"][0]["x"] = 22
        with (
            patch.object(CLI, "identity", return_value=IDENT),
            patch.object(CLI, "_invoke", side_effect=[fixture(), changed]),
        ):
            with self.assertRaisesRegex(Fault, "STALE"):
                CLI().read(SID, IDENT)

    def test_plain_log(self):
        import tempfile
        from pathlib import Path

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(server, "runtime", Path(tmp)),
            patch.object(server.cli, "identity", return_value=IDENT),
        ):
            server.api("check", self.q)
            rec = json.loads((Path(tmp) / "events.jsonl").read_text("utf8"))
        self.assertEqual(rec["action_type"], "check")
        self.assertIsNone(rec["experiment_group"])
        self.assertIsNone(rec["case_id"])
        self.assertTrue(rec["run_id"])
        self.assertNotIn("group", rec)
