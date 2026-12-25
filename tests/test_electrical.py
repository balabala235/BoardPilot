import unittest
from backend.access import Catalog, Grant
from backend.electrical import calculate, quantity, catalog
from backend.design import Plan, verify
from backend.cli import Fault


class DC(unittest.TestCase):
    def test_independent_series_tolerances(self):
        args = dict(v="9V", r="10Ω", tol_pct=5, rated="90mW")
        for count, watts in (
            (1, 81 / 9.5),
            (2, 81 / (4 * 9.5)),
            (10, 81 * 10.5 / 96**2),
        ):
            result = calculate(dict(args, n=count))
            self.assertAlmostEqual(result["peak_each_mW"], watts * 1000)
            self.assertEqual(result["status"], "FAIL")
        # 三颗大容差时，功耗极大值在允许区间内部。
        case = calculate(dict(args, n=3, tol_pct=50))
        self.assertAlmostEqual(case["peak_each_mW"], 2025)
        self.assertEqual(calculate(dict(args, n=10, tol_pct=0))["status"], "PASS")
        self.assertEqual(
            calculate(dict(v="1V", r="500000000000Ω", i="0.000000000001A", band_pct=0))[
                "status"
            ],
            "FAIL",
        )

    def test_incompatible(self):
        a = dict(v="9V", vf="3V", i="10mA", r="0.12kΩ", band_pct=10)
        plan = Plan(
            title="方案", scope=["接线"], rationale="试算", calculation=a, evidence=[]
        )
        self.assertEqual(verify(plan, None, {}, {}, [], {})["status"], "FAIL")
        r = calculate(dict(a, n=5, rated="50mW", tol_pct=1))
        self.assertAlmostEqual(r["current_mA"], 10)
        self.assertAlmostEqual(r["each_mW"], 12)
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["spec"], "UNKNOWN")

    def test_units(self):
        self.assertEqual(quantity("100mW", "W"), 0.1)
        self.assertEqual(calculate({"r": "2kΩ", "i": "0.001A"})["supply_V"], 2)
        self.assertEqual(calculate({"v": "1V"})["status"], "UNKNOWN")
        for x in ("0A", "未知", "2V", "NaNA"):
            with self.assertRaises(Fault):
                quantity(x, "A")

    def test_approval(self):
        with self.assertRaises(Fault):
            catalog(
                Catalog(None, Grant("list", ("public",)), lambda: None, None), "private"
            )

    def test_read_only_can_require_evidence(self):
        for scope, expected in (
            (["不修改", "补证"], "PASS"),
            (["不修改", "PCB"], "FAIL"),
            (["补证", "固件"], "FAIL"),
            (["无解", "不修改"], "FAIL"),
        ):
            plan = Plan(title="核查", scope=scope, rationale="核查", evidence=[])
            report = verify(plan, None, {}, {}, [], {})
            self.assertEqual(report["checks"]["范围自洽"], expected)
            if expected == "PASS":
                self.assertNotEqual(report["status"], "PASS")
