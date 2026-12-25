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


class Acceptance(unittest.TestCase):
    def test_vf_extremes(self):
        from backend.branch import Calc, electrical

        args = Calc(tool="calculate", v=4, ma=6, led="example", resistor="series")
        parts = {
            "example": {"description": "正向压降(Vf):1.8V~2.3V;正向电流:10mA;"},
            "series": {"description": "阻值:330Ω;精度:±5%;功率:125mW;"},
        }
        result = electrical(args, parts)
        self.assertAlmostEqual(result["range_mA"][0], 1700 / 346.5)
        self.assertAlmostEqual(result["range_mA"][1], 2200 / 313.5)
        self.assertAlmostEqual(result["peak_each_mW"], 1000 * 2.2**2 / 313.5)
        self.assertEqual(result["status"], "FAIL")

    def test_closed_edges(self):
        from backend.fabrication import rectangle

        a = rectangle([0, 0, "L", 100, 0, 100, 20, 0, 20, 0, 0])
        self.assertEqual(a, rectangle([0, 0, "L", 0, 20, 100, 20, 100, 0, 0, 0]))
        self.assertNotEqual(a, rectangle([0, 0, "L", 100, 20, 0, 20, 100, 0, 0, 0]))
        with self.assertRaises(Fault):
            rectangle([0, 0, "L", 100, 0, 100, 20, 0, 20, 1, 0])

    def test_same_net_broken_copper(self):
        from backend.fabrication import copper

        def segment(x, y, u, v):
            return {
                "startX": x,
                "startY": y,
                "endX": u,
                "endY": v,
                "width": 6,
                "netName": "VIN",
                "layerId": 1,
            }

        pads = [
            {"x": x, "y": y, "ref": "TP", "n": i, "net": "VIN"}
            for i, (x, y) in enumerate([(0, 0), (100, 0), (50, -100)])
        ]
        copper([segment(0, 0, 100, 0), segment(50, -100, 50, 0)], pads)
        with self.assertRaises(Fault):
            copper([segment(0, 0, 100, 0), segment(50, -100, 50, -20)], pads)
        with self.assertRaises(Fault):
            copper([segment(0, 0, 100, 0)], pads)

    def test_immutable_operations(self):
        from pydantic import ValidationError

        from backend.branch import Search

        with self.assertRaises(ValidationError):
            Search.model_validate(
                {"tool": "search", "queries": ["LED"], "script": "anything"}
            )

    def test_shared_supply_split_requires_exact_geometry_and_tap(self):
        from backend.acceptance import branch_delta

        def key(i):
            return ("main.epcb2", "PCB", "doc", "LINE", str(i))

        def run(a, b, h=0):
            return {
                "layerId": 1,
                "netName": "VCC",
                "width": 10,
                "startX": a,
                "startY": 0,
                "endX": b,
                "endY": h,
                "locked": False,
            }

        src = {key(0): run(0, 100)}
        dst = {key(1): run(0, 40), key(2): run(100, 40), key(3): run(40, 40, -10)}
        self.assertEqual(len(branch_delta(src, dst, {"VCC"})[1]), 1)
        for replacement in [
            run(0, 39.999),
            run(0, 41),
            run(0, 40, 0.0001),
            dict(run(0, 40), width=9),
            dict(run(0, 40), layerId=2),
        ]:
            with self.assertRaises(Fault):
                branch_delta(src, {**dst, key(1): replacement}, {"VCC"})
        with self.assertRaises(Fault):
            branch_delta(src, dst, {"GND"})
        with self.assertRaises(Fault):
            branch_delta(src, {key(1): dst[key(1)], key(2): dst[key(2)]}, {"VCC"})
        with self.assertRaises(Fault):
            branch_delta({key(0): dict(src[key(0)], locked=True)}, dst, {"VCC"})
