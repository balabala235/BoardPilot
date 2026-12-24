import unittest
from backend.context import prepare, batch, budget_state, incomplete, estimate
from backend.design import Step, ReadOp
from backend.cli import Fault
from backend.facts import build
from test_workbench import fixture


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

    def test_reserve(self):
        self.assertTrue(budget_state(self.t, [], 40000, 650)["final"])
        self.t["calls"] = 0
        self.assertTrue(budget_state(self.t, [], 2400, 650)["final"])
        self.assertFalse(budget_state(self.t, [], 40000, 650)["final"])
        incomplete(self.t, "取消")
        self.assertEqual(self.t["partial"]["reason"], "取消")
