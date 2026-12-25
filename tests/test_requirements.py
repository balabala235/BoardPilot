"""Counterexamples at the native proposal, authorization and readback boundaries."""

import unittest
from types import SimpleNamespace
from typing import ClassVar

from backend.branch import check_plan
from backend.cli import Fault
from backend.fabrication import execute
from backend.requirements import check_readback, parse_requirements


class Requirements(unittest.TestCase):
    plan: ClassVar[dict] = {
        "tool": "plan",
        "v": 5,
        "ma": 5,
        "port": "J",
        "led": "D",
        "resistor": "R",
        "positive": "1",
        "summary": "指示支路",
        "comparison": "两端器件",
        "risks": "模拟参数",
        "color": "红",
        "order": "R-D",
        "width": 20,
        "height": 12,
        "row": 6,
    }
    parts: ClassVar[dict] = {
        "D": {
            "code": "D",
            "footprint": "LED0603",
            "description": "发光颜色:红色;正向压降(Vf):2V;正向电流:20mA;",
        },
        "R": {
            "code": "R",
            "footprint": "R0603",
            "description": "精度:±1%;阻值:620Ω;功率:100mW;",
        },
        "J": {"code": "J", "footprint": "HDR", "description": "总PIN位数:2;"},
    }

    def verify(self, text, **changes):
        return check_plan({**self.plan, **changes}, self.parts, None, text)

    def test_do_not_accept_conflicting_proposal(self):
        for text, cause in (
            ("必须使用12V供电，禁止使用5V供电，红色LED，目标5mA", "供电"),
            ("红色LED，5V或12V", "多个"),
            ("5V供电，板宽不得超过18mm", "板宽"),
            ("5V供电，板框不超过2cm×1cm", "板高"),
            ("5V供电，目标5mA，允许偏差仅±1%", "计算电流"),
            ("目标 0.005 A ±4%", "计算电流"),  # nominal fits, tolerance does not
            ("5V供电，电源接口1脚必须接负极", "正极脚号"),
            ("J1.2 接 VCC", "正极脚号"),
            ("J1.1 接地，J1.2 接地", "多个"),
            ("5V±10%，5mA", "计算电流"),
            ("5V 供电，禁止红色LED", "颜色"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(Fault, cause):
                self.verify(text)

    def test_valid_polarity_dimensions_and_supply_extrema(self):
        text = "供电5000mV±2%，禁止12V，目标5mA±10%，J1.2接地，板框20×12mm"
        r = self.verify(text)
        self.assertEqual(r["status"], "PASS")
        self.assertAlmostEqual(r["range_mA"][0], 2900 / (620 * 1.01))
        self.assertAlmostEqual(r["range_mA"][1], 3100 / (620 * 0.99))
        self.assertAlmostEqual(r["peak_each_mW"], 1000 * 3.1**2 / (620 * 0.99))
        self.assertEqual(self.verify("J1.1接地", positive="2")["status"], "PASS")
        self.assertEqual(
            parse_requirements("保留原有红色 LED，加入绿色LED", "红")["color"], "绿"
        )

    def test_strict_physical_bound_and_measured_pin(self):
        # 18 mm rounds to 709 mil (18.0086 mm). A maximum is not a nominal target.
        with self.assertRaisesRegex(Fault, "板宽"):
            self.verify("板宽≤18mm", width=18)
        rule = parse_requirements("板宽≤20mm，板高≤12mm，J1.1接正极")
        path = [0, 0, "L", 787, 0, 787, -472, 0, -472, 0, 0]
        pins = [["J1", "1", "VCC"], ["J1", "2", "GND"]]
        check_readback(rule, path, pins)
        with self.assertRaisesRegex(Fault, "极性"):
            check_readback(rule, path, pins[:-1])
        path[3] = path[5] = 788
        with self.assertRaisesRegex(Fault, "板宽"):
            check_readback(rule, path, pins)

    def test_changed_requirements_stop_before_editor(self):
        rules = parse_requirements("5V，J1.1接正极")
        op = {"plan": self.plan, "parts": self.parts, "requirements": rules}
        job = SimpleNamespace(
            tx=SimpleNamespace(scope={"operation": op}),
            existing=None,
            text="5V，J1.1接负极",
            state={"requirements": rules},
        )
        with self.assertRaisesRegex(Fault, "授权"):
            execute(job)
