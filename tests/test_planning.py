"""模拟模型和小型工程夹具，不计入真实模型验收。"""

import unittest, time, tempfile, threading
from pathlib import Path
from unittest.mock import patch
from test_workbench import fixture
from backend import agent
from backend.facts import build
from backend.design import Plan, Step, verify, query, locks_for, audit
from backend.cli import Fault


class Rules(unittest.TestCase):
    def setUp(self):
        self.p = build(fixture())
        self.plan = Plan(title="候选", scope=["PCB"], evidence=["E1"], rationale="验证")

    def check(self, f={}, m={}):
        return verify(self.plan, self.p, f, m, [], {"E1": {}})["checks"]

    def test_lock(self):
        self.assertEqual(locks_for("尽量不修改PCB"), [])
        self.assertEqual(
            verify(self.plan, self.p, {}, {}, locks_for("禁止修改 PCB"), {})["status"],
            "FAIL",
        )

    def test_unknown(self):
        self.assertEqual(
            self.check({"logic_v": "未知"}, {"logic_v": "未知"})["电平标称匹配"],
            "UNKNOWN",
        )
        self.assertEqual(self.check()["接口空闲"], "UNKNOWN")

    def test_power_gpio(self):
        a = self.check({"available_ma": 10, "gpio": {"a": 1, "b": 1}}, {"load_ma": 20})
        self.assertEqual([a["供电余量"], a["GPIO独占"]], ["FAIL", "FAIL"])

    def test_pin(self):
        self.plan.pins = {"X7-9": "SDA"}
        self.assertEqual(self.check()["位号引脚存在"], "FAIL")

    def test_bus(self):
        self.p.resources = [dict(ref="X7", kind="I²C", nets=["SDA", "SCL"])]
        info = dict(bus="a", connector="X7")
        a = verify(
            self.plan,
            self.p,
            dict(info, occupied_addresses=[22]),
            dict(info, address=22, selectable_addresses=[23]),
            [],
            {},
        )
        self.assertEqual(a["alternatives"], [23])
        self.assertEqual(a["checks"]["地址可用"], "FAIL")
        self.assertEqual(a["checks"]["引用含目标接口"], "FAIL")

    def test_adjust(self):
        self.p.resources = [dict(ref="X7", kind="I²C", nets=["SDA", "SCL"])]
        f = dict(bus="a", connector="X7", occupied_addresses=["0x16"])
        m = dict(bus="a", connector="X7", address="0x16", selectable_addresses=[23])
        self.assertEqual(self.check(f, m)["地址可用"], "FAIL")
        self.plan.address = 23
        self.assertEqual(self.check(f, m)["地址可用"], "PASS")
        self.plan.address = 24
        self.assertEqual(self.check(f, m)["地址调整有依据"], "FAIL")
        f["bus"] = m["bus"] = " 未知 "
        self.assertEqual(self.check(f, m)["地址可用"], "UNKNOWN")

    def test_false_reference(self):
        self.plan.existing_refs = ["NOT_IN_DOCUMENT"]
        self.assertEqual(self.check()["既有位号存在"], "FAIL")

    def test_official(self):
        self.assertEqual(agent.inspection([dict(type="pcb", passed=None)]), {})
        r = agent.inspection(
            [
                dict(type="sch", issues=[dict(type="warn")]),
                dict(type="pcb", passed=True),
            ]
        )
        self.assertEqual(r["官方 DRC"], "PASS")
        self.assertEqual(r["原理图无报告项"], "FAIL")

    def test_page(self):
        self.p.resources = [dict(ref=str(i)) for i in range(120)]
        self.assertEqual(
            query(Step(action="resources", offset=99), self.p, {}, {})["matches"][0][
                "ref"
            ],
            "99",
        )
        with self.assertRaises(Fault):
            query(Step(action="shell"), None, {}, {})

    def test_audit(self):
        self.assertEqual(audit(self.p)["官方 DRC"], "UNKNOWN")
        self.assertTrue(
            query(Step(action="net", query="SDA"), self.p, {}, {})["matches"]
        )

    def test_stale(self):
        with self.assertRaises(Fault):
            agent.probe(self.p, ({}, threading.Lock(), None, "s", "wrong"))


class Loop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(agent, "directory", Path(tmp.name)))
        self.cfg = {"timeout": 5}
        self.enterContext(
            patch.object(agent.registry, "current", return_value=(self.cfg, ""))
        )

    def task(self, outputs, **kw):
        v = dict(mode="从零设计", text="禁止改PCB", consent=True, active=self.cfg)
        v.update(kw)
        with patch.object(agent, "call", side_effect=[(x, 10) for x in outputs]):
            i = agent.dispatch("start", v, {}, None, None)
            for _ in range(100):
                t = agent.dispatch("get", i, {}, None, None)
                if not t["running"]:
                    return t
                time.sleep(0.02)
            self.fail("超时")

    def test_followup(self):
        a = self.task(["bad", '{"action":"ask","questions":["输入电压？"]}'])
        self.assertEqual(a["status"], "等待补证")
        b = self.task(
            ['{"action":"summary"}', '{"action":"summary"}'], id=a["id"], text="5V"
        )
        self.assertIn("重复", b["status"])
        self.assertEqual(b["locks"], ["PCB"])

    def test_unknown_tool(self):
        self.assertIn("无效", self.task(['{"action":"shell"}', "{}"])["status"])

    def test_limit(self):
        self.assertEqual(self.task([], budget=10)["calls"], 0)

    def test_basic(self):
        self.assertEqual(self.task([], consent=False)["calls"], 0)

    def test_replan(self):
        plan = Plan(title="a", scope=["PCB"], evidence=[], rationale="试验")
        first = Step(action="finish", plans=[plan]).model_dump_json()
        plan.scope = ["固件"]
        t = self.task([first, Step(action="finish", plans=[plan]).model_dump_json()])
        self.assertEqual(t["replans"], 1)
        self.assertEqual(t["status"], "待人工核实")

    def test_cancel(self):
        cancel = threading.Event()
        cancel.set()
        t = dict(id="test", budget=300, events=[])
        agent.run(t, None, None, None, None, cancel)
        self.assertEqual(t["status"], "用户取消")
