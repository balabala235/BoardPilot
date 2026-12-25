import unittest
from backend.context import prepare, batch, budget_state, incomplete, predict
from backend.design import Step, ReadOp
from backend.cli import Fault
from backend.facts import build
from test_workbench import fixture
from backend.design import Plan, verify, audit
from copy import deepcopy


class Context(unittest.TestCase):
    def setUp(self):
        self.p = build(fixture())
        self.t = dict(
            audit={},
            budget=40000,
            turns=["核对"],
            limit=3,
            calls=2,
            mode="工程审查",
            model={"timeout": 300},
        )

    def test_auto(self):
        v = prepare(self.p, self.t, [])
        self.assertEqual(v["matches"][0]["ref"], "X7")
        self.assertEqual(v["nets"][0]["name"], "SDA")
        self.p.schematics[0].parts *= 300
        self.assertEqual(prepare(self.p, self.t, [])["level"], "分页")

    def test_batch(self):
        step = Step(
            action="batch",
            requests=[
                ReadOp(action="components", query="X7,X8"),
                ReadOp(action="connectivity"),
            ],
        )
        c = {}
        r, h = batch(step, self.p, self.t, c)
        self.assertEqual(len(r["results"]), 2)
        self.assertEqual(batch(step, self.p, self.t, c)[1], 2)
        for k in ["shell", "component", "pins", "search", "net"]:
            with self.assertRaises(Fault):
                batch(Step(action=k), self.p, self.t, c)

    def test_exact_nets_and_empty_batch(self):
        cache = {}
        result, _ = batch(
            Step(
                action="batch",
                requests=[ReadOp(action="net", query=q) for q in ("sda", "VCC")],
            ),
            self.p,
            self.t,
            cache,
        )
        self.assertEqual(result["total"], 0)
        self.assertEqual(
            batch(Step(action="net", query="SDA"), self.p, self.t, cache)[0]["total"], 1
        )

    def test_empty_and_ambiguous_documents(self):
        raw = fixture()
        raw["pages"][0].update(parts=[], netlist="PROTEL NETLIST 2.0\n")
        p = build(raw)
        self.assertEqual(p.state, "UNKNOWN")
        self.assertEqual(audit(p)["原理图"], "UNKNOWN")
        raw = fixture()
        second = deepcopy(raw["pages"][0])
        second.update(id="other", netlist=second["netlist"].replace("SDA", "BUS"))
        raw["pages"].append(second)
        plan = Plan(
            title="检查",
            scope=["固件"],
            rationale="核对",
            evidence=[],
            pins={"X7-2": "SDA"},
        )
        for _ in range(2):
            p = build(raw)
            self.assertNotEqual(
                verify(plan, p, {}, {}, [], {})["checks"]["引脚网络对应"], "PASS"
            )
            raw["pages"].reverse()

    def test_pair_from_e0_and_conflict(self):
        raw = fixture()
        page = raw["pages"][0]
        page["parts"][0]["pins"].append(dict(number="3"))
        page["netlist"] += "(\nSCL\nX7-3 Signal\n)\n"
        plan = Plan(title="核查", scope=["不修改"], rationale="核对", evidence=["E0"])
        info = dict(connector="X7", bus="b", occupied=False)
        for conflict in [False, True]:
            if conflict:
                page["netlist"] += "(\nVCC\nX7-2 Signal\n)\n"
            p = build(raw)
            checks = verify(plan, p, info, info, [], {"E0": prepare(p, self.t, [])})[
                "checks"
            ]
            if conflict:
                self.assertNotEqual(checks["接口空闲"], "PASS")
                self.assertEqual(checks["工程读回"], "FAIL")
            else:
                self.assertEqual(checks["引用含目标接口"], "PASS")
                self.assertEqual(checks["接口空闲"], "PASS")

    def test_reserve(self):
        self.assertTrue(budget_state(self.t, [], 40000, 650)["final"])
        self.t["calls"] = 0
        self.assertTrue(budget_state(self.t, [], 2400, 650)["final"])
        self.assertFalse(budget_state(self.t, [], 40000, 650)["final"])
        incomplete(self.t, "取消")
        self.assertEqual(self.t["partial"]["reason"], "取消")

    def test_usage_error_carries_to_followup(self):
        plain = predict({}, [])
        self.assertEqual(
            predict(
                {"previous": [{"usage": [{"tokens": 2000, "estimated": 1000}]}]}, []
            ),
            2 * plain,
        )
