import os
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from backend.cli import CLI, Fault
from backend.facts import anonymous, build, parse
from backend.model import Chat, Task, analyse, settings

SID = str(uuid4())
IDENT = dict(name="Example", uuid="secret-id", documents=["doc"])


def fixture():
    parts = [dict(ref="X7", id="part", pins=[dict(number="2")])]
    text = "PROTEL NETLIST 2.0\n[\nDESIGNATOR\nX7\nFOOTPRINT\n\nPARTTYPE\nsensor\n]\n(\nSDA\nX7-2 Signal\n)\n"
    return dict(
        identity=IDENT,
        pages=[dict(id="doc", name="sheet", parts=parts, netlist=text)],
        pcbs=[],
        errors=[],
    )


class Adapter(unittest.TestCase):
    def test_missing(self):
        with self.assertRaisesRegex(Fault, "CLI_MISSING"):
            CLI("not-installed.exe").doctor()

    @patch(
        "backend.cli.subprocess.run", side_effect=subprocess.TimeoutExpired("cli", 1)
    )
    def test_timeout(self, run):
        with self.assertRaisesRegex(Fault, "TIMEOUT"):
            CLI(sys.executable).sessions()

    def test_disconnected(self):
        with patch.object(CLI, "_call", side_effect=["editor", dict(connected=False)]):
            with self.assertRaisesRegex(Fault, "OFFLINE"):
                CLI().doctor()

    def test_no_project(self):
        with patch.object(CLI, "_invoke", return_value=None):
            with self.assertRaisesRegex(Fault, "NOT_READY"):
                CLI().identity(SID)

    @patch("backend.cli.time.sleep")
    def test_delayed(self, sleep):
        with patch.object(CLI, "_invoke", side_effect=[None, {"uuid": "a"}, IDENT]):
            self.assertEqual(CLI().identity(SID, 3), IDENT)

    def test_switched(self):
        with patch.object(
            CLI, "_invoke", side_effect=[IDENT, fixture(), dict(IDENT, uuid="b")]
        ):
            with self.assertRaisesRegex(Fault, "STALE"):
                CLI().read(SID, IDENT)

    @patch("backend.cli.time.sleep")
    def test_sync_retry_requires_new_equal_pair(self, sleep):
        partial = dict(
            fixture(),
            pages=[],
            errors=[dict(scope="SCH", id="doc", reason="Error: SYNC")],
        )
        stable = fixture()
        with (
            patch.object(CLI, "identity", return_value=IDENT),
            patch.object(CLI, "_invoke") as invoke,
        ):
            invoke.side_effect = [stable, partial, stable, stable]
            self.assertEqual(CLI().read(SID, IDENT), stable)
            self.assertEqual(invoke.call_count, 4)
            invoke.side_effect = [partial] * 4
            with self.assertRaisesRegex(Fault, "SYNC"):
                CLI().read(SID, IDENT)
            changed = dict(stable, board_count=2)
            invoke.side_effect = [stable, partial, changed, changed]
            with self.assertRaisesRegex(Fault, "STALE"):
                CLI().read(SID, IDENT)


class Facts(unittest.TestCase):
    def test_missing_pcb(self):
        p = build(fixture())
        self.assertEqual({d.code for d in p.diagnostics}, {"PACKAGE", "PCB_ABSENT"})
        self.assertEqual(p.resources[0]["state"], "UNKNOWN")
        self.assertEqual(p.schematics[0].parts[0].pins[0].nets, ["SDA"])
        self.assertEqual(p.schematics[0].nets[0].endpoints[0].ref, "X7")

    def test_failed_pcb(self):
        f = fixture()
        f["errors"] = [dict(scope="PCB", id="d")]
        self.assertIn("PCB_ERROR", [d.code for d in build(f).diagnostics])

    def test_no_sheet(self):
        f = fixture()
        f["pages"] = []
        self.assertIn("SCH_ABSENT", [d.code for d in build(f).diagnostics])

    def test_conflict(self):
        f = fixture()
        f["pages"][0]["netlist"] += "(\nBUS\nX7-2 Signal\n)\n"
        self.assertEqual(build(f).state, "CONFLICT")

    def test_redaction(self):
        text = str(anonymous(build(fixture())))
        for secret in ["X7", "secret-id", "SDA", "sensor"]:
            self.assertNotIn(secret, text)

    def test_truncated(self):
        with self.assertRaises(Fault):
            parse("PROTEL NETLIST 2.0\n(\nx")


@patch.dict(os.environ, {}, clear=True)
class Models(unittest.TestCase):
    def test_disabled(self):
        self.assertFalse(settings()["enabled"])
        with self.assertRaisesRegex(Fault, "MODEL_DISABLED"):
            Chat().complete({})

    def test_remote_denied(self):
        os.environ.update(
            BOARDPILOT_MODEL="example", BOARDPILOT_URL="http://example.org"
        )
        self.assertFalse(settings()["enabled"])

    def test_consent(self):
        with self.assertRaisesRegex(Fault, "CONSENT"):
            analyse(build(fixture()), Task(question="read"), Chat())

    @patch("backend.providers.httpx.Client")
    def test_invalid(self, client):
        os.environ.update(BOARDPILOT_MODEL="test")
        client.return_value.__enter__.return_value.post.return_value.status_code = 200
        client.return_value.__enter__.return_value.post.return_value.json.return_value = {
            "done": True,
            "message": {"content": "bad"},
        }
        with self.assertRaisesRegex(Fault, "MODEL_FORMAT"):
            Chat().complete({})

    @patch("backend.providers.httpx.Client")
    def test_readonly(self, client):
        os.environ.update(BOARDPILOT_MODEL="test")
        post = client.return_value.__enter__.return_value.post
        content = '{"goal":"x","constraints":[],"missing":[],"options":[{"plan":"a","scope":["PCB"],"risks":[],"evidence":["R0"]}],"recommendation":0,"reason":"a"}'
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "done": True,
            "message": {"content": content},
        }
        result = analyse(
            build(fixture()), Task(question="扩展", locks=["PCB"], consent=True), Chat()
        )
        self.assertFalse(result["can_modify"])
        self.assertEqual(result["rejected"], [0])
        self.assertIn("上拉条件", result["missing"])
        self.assertNotIn("secret-id", str(post.call_args))
