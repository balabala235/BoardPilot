"""模拟模型和小型工程夹具，不计入真实模型验收。"""

import unittest, time, tempfile, threading
from pathlib import Path
from unittest.mock import patch, Mock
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
            locks_for("PCB及原理图禁止改动，不能换件"), ["PCB", "原理图", "换件"]
        )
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
        mixed = agent.inspection(
            [dict(type="pcb", passed=False), dict(type="pcb", passed=True)]
        )
        self.assertEqual(mixed["官方 DRC"], "FAIL")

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

    def sync(self, v, cache=None, cli=None):
        with patch.object(threading.Thread, "start", lambda thread: thread.run()):
            i = agent.dispatch("start", v, cache or {}, threading.Lock(), cli)
        return agent.dispatch("get", i, {}, None, None)

    def test_fresh_review_and_session_revocation(self):
        raw = fixture()
        raw["pages"][0].update(page_ids=["P"])
        raw["pages"][0]["parts"][0].update(page="P")
        raw["identity"] = dict(raw["identity"], documents=["doc", "P"])
        cache = dict(project=build(raw), identity=raw["identity"], sid="s", token="a")
        cli = Mock()
        cli.read.return_value = raw
        cli.identity.return_value = raw["identity"]
        cli.inspect.side_effect = [
            [dict(type="sch", id="P", issues=x)] for x in ([], [{"type": "warn"}])
        ]
        v = dict(mode="工程审查", text="检查", sid="s", token="a")
        a = self.sync(v, cache, cli)
        b = self.sync(dict(v, id=a["id"]), cache, cli)
        self.assertEqual(cli.inspect.call_count, 2)
        self.assertEqual(b["audit"]["原理图无报告项"], "FAIL")

        def switch(*args, **kwargs):
            cache["token"] = "other"
            return '{"action":"summary"}', 123

        with patch.object(agent, "call", side_effect=switch) as call:
            t = self.sync(
                dict(v, mode="智能改版", consent=True, active=self.cfg), cache, cli
            )
        self.assertIn("切换", t["status"])
        self.assertEqual(call.call_count, 1)
        self.assertEqual(t["usage"][0]["tokens"], 123)
        self.assertFalse(t["reports"])
        cache["token"] = "a"
        cli.identity.return_value = dict(raw["identity"], uuid="other")
        with patch.object(agent, "call") as send:
            refused = self.sync(
                dict(v, mode="智能改版", consent=True, active=self.cfg), cache, cli
            )
            send.assert_not_called()
        self.assertIn("身份改变", refused["status"])
        self.assertEqual(refused["calls"], 0)

    def test_interruption_never_delivers_candidates(self):
        plan = Plan(title="草案", scope=["固件"], evidence=[], rationale="测试")
        first = Step(action="compare", plans=[plan]).model_dump_json()
        v = dict(mode="从零设计", text="检查", consent=True, active=self.cfg)
        with patch.object(agent, "call", side_effect=[(first, 10), Fault("断流")]):
            task = self.sync(v)
        self.assertEqual(task["delivery"], "partial")
        self.assertTrue(task["rounds"])
        self.assertEqual(task["reports"], [])
        self.assertEqual(len(task["usage"]), 2)
        self.assertIsNone(task["usage"][1]["tokens"])
        self.assertGreater(task["allocation"]["spent"], 10)
        with patch.object(agent, "call") as send:
            nxt = self.sync(dict(v, budget=50, id=task["id"]))
            send.assert_not_called()
            self.assertEqual(nxt["prior_spent"], task["allocation"]["spent"])

    def test_budget_and_withdrawn_permission(self):
        v = dict(mode="从零设计", text="检查", consent=True, active=self.cfg)
        with patch.object(
            agent, "call", return_value=('{"action":"summary"}', 41080)
        ) as send:
            t = self.sync(v)
            send.assert_called_once()
            self.assertTrue(t["allocation"]["exceeded"])
            self.assertEqual(t["allocation"]["remaining"], -1080)
        with patch.object(agent, "call") as send, self.assertRaises(Fault):
            self.sync(dict(v, active={"timeout": 17}))
        send.assert_not_called()

    def test_broken_history_is_isolated(self):
        from uuid import uuid4

        (agent.directory / (uuid4().hex + ".json")).write_text("{")
        task = self.task([], consent=False)
        task.update(running=True, status="执行中")
        agent.persist(task)
        history = agent.dispatch("history", {}, {}, None, None)
        self.assertEqual(
            {row["status"] for row in history}, {"进程中断", "已保留原文件"}
        )
        self.assertEqual(
            agent.saved_task(agent.directory / (task["id"] + ".json"))["delivery"],
            "partial",
        )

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

    def test_cancel_in_flight_drops_finish_and_forbids_retry(self):
        def receive(*args, **kw):
            agent.dispatch("cancel", {"id": next(iter(agent.running))}, {}, None, None)
            with self.assertRaisesRegex(Fault, "用户取消"):
                kw["retry"]()
            return '{"action":"finish","plans":[]}', 91

        v = dict(mode="从零设计", text="检查", consent=True, active=self.cfg)
        with patch.object(agent, "call", side_effect=receive) as model:
            result = self.sync(v)
        model.assert_called_once()
        self.assertEqual(result["status"], "用户取消")
        self.assertEqual(result["usage"][0]["tokens"], 91)
        self.assertFalse(result["reports"])
