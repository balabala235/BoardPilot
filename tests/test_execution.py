import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.acceptance import record_delta
from backend.cli import Fault
from backend.execution import Transaction
from backend.meter import attempt_record


class Protection(unittest.TestCase):
    def test_consent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source"
            source.mkdir()
            (source / "example.eprj3").write_bytes(b"base")
            t = Transaction(root / "job", source)
            scope = {"action": "add"}
            ticket = t.offer(scope)
            scope["action"] = "edit"
            with self.assertRaises(Fault):
                t.consume(ticket)
            scope["action"] = "add"
            t.consume(ticket)
            with self.assertRaises(Fault):
                t.consume(ticket)
            t.path.write_bytes(b"changed")
            with self.assertRaises(Fault):
                t.verify_path()
            self.assertEqual((source / "example.eprj3").read_bytes(), b"base")
            self.assertEqual((t.backup / "example.eprj3").read_bytes(), b"base")
            t.cancelled = lambda: True
            with self.assertRaises(Fault):
                t.guard()

    def test_locked_geometry(self):
        key = ("example.epcb2", "PCB", "doc", "POLY", "border")
        with self.assertRaises(Fault):
            record_delta({key: [1, 2]}, {key: [1, 3]})
        with self.assertRaises(Fault):
            record_delta({key: None}, {})

    def test_budget(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(os.environ, BOARDPILOT_WORKSPACE=temp),
        ):
            policy = Path(temp) / "limits.json"

            def setup(phase, confirmed=True):
                policy.write_text(
                    json.dumps(
                        {
                            "confirmed": confirmed,
                            "phase": phase,
                            "limits": {"a": 1, "b": 2},
                            "total": 2,
                        }
                    )
                )

            setup("a", False)
            with self.assertRaises(Fault), attempt_record():
                pass
            setup("a")
            with self.assertRaises(ValueError), attempt_record():
                raise ValueError()
            with self.assertRaises(Fault), attempt_record():
                pass
            setup("b")
            with attempt_record() as row:
                row.update(ok=True, tokens=100)
            with self.assertRaises(Fault), attempt_record():
                pass
            db = sqlite3.connect(Path(temp) / "requests.sqlite")
            try:
                self.assertEqual(
                    db.execute(
                        "select outcome,tokens from calls order by id"
                    ).fetchall(),
                    [("failed", None), ("ok", 100)],
                )
            finally:
                db.close()
