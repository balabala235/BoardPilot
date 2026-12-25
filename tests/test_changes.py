"""合成夹具与临时文件，验证只读判定，绝不操作 EDA。"""

import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from backend.changes import (
    ChangeSet,
    Endpoint,
    Snapshot,
    difference,
    manifest,
    verify_recovery,
)
from backend.cli import Fault
from backend.facts import build
from test_workbench import fixture


def project(net="A"):
    raw = fixture()
    raw["identity"] = dict(raw["identity"], documents=["doc", "page"])
    page = raw["pages"][0]
    page.update(page_ids=["page"], parts=[], netlist="PROTEL NETLIST 2.0\n")
    for ref in ("R1", "R2", "R3", "R4"):
        page["parts"].append(
            dict(id=ref, page="page", ref=ref, pins=[dict(number="1")])
        )
        page["netlist"] += f"[\nDESIGNATOR\n{ref}\nFOOTPRINT\nf\nPARTTYPE\nr\n]\n"
    for name, ref in zip("ABC", ("R2", "R3", "R4")):
        extra = "R1-1 Signal\n" if name == net else ""
        page["netlist"] += f"(\n{name}\n{ref}-1 Signal\n{extra})\n"
    return build(raw)


class Changes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.copy = Path(tmp.name).resolve() / "candidate"
        self.copy.mkdir()
        self.file = self.copy / "board.txt"
        self.file.write_text("A")
        self.restore = self.copy.parent / "restore"
        shutil.copytree(self.copy, self.restore)
        self.before = self.observe("A")
        self.plan = ChangeSet(
            self.before,
            Endpoint("doc", "R1", "1", "A"),
            Endpoint("doc", "R1", "1", "B"),
            frozenset({"board.txt"}),
        )

    def observe(self, net, root=None):
        return Snapshot.capture(
            project(net), root or self.copy, rules="fixture-v1", violations=["prior"]
        )

    def test_exact_readback_and_reopen(self):
        self.plan.preflight(self.observe("A"), self.plan.digest())
        self.assertFalse(difference(self.before, self.observe("A"))["added"])
        self.file.write_text("B")
        saved = self.observe("B")
        delta = self.plan.compare(saved, self.observe("B"))
        self.assertEqual(delta["removed"], {self.plan.old})
        self.assertEqual(delta["added"], {self.plan.new})
        for wrong in (
            self.observe("A"),
            self.observe("C"),
            replace(saved, objects=("moved",)),
            replace(saved, violations=("prior", "prior")),
            replace(saved, rules="changed"),
            replace(saved, violations=None),
            replace(saved, root=self.restore),
            replace(saved, identity=("other",)),
        ):
            with self.assertRaises(Fault):
                self.plan.compare(saved, wrong)
        (self.copy / "extra").write_text("change")
        with self.assertRaises(Fault):
            self.plan.compare(saved, self.observe("B"))

    def test_protections_and_stale_base(self):
        for locks in (
            dict(locked_nets={"A"}),
            dict(locked_nets={"B"}),
            dict(locked_refs={"R2"}),
            dict(locked_refs={"R3"}),
            dict(locked_refs={"R1"}),
            dict(locked_refs={"missing"}),
        ):
            with self.assertRaises(Fault):
                replace(self.plan, **locks)
        other = replace(self.plan, locked_refs={"R4"})
        with self.assertRaises(Fault):
            other.preflight(self.before, self.plan.digest())
        self.file.write_text("changed outside")
        with self.assertRaises(Fault):
            self.plan.preflight(self.observe("A"), self.plan.digest())
        with self.assertRaises(Fault):
            self.plan.preflight(self.observe("A", self.restore), self.plan.digest())

    def test_recovery_is_external_and_verified(self):
        with self.assertRaises(Fault):
            verify_recovery(self.before, self.before)
        self.file.write_text("failure")
        verify_recovery(self.before, self.observe("A", self.restore))
        with self.assertRaises(Fault):
            verify_recovery(self.before, self.observe("C", self.restore))
        (self.restore / "board.txt").write_text("corrupt")
        with self.assertRaises(Fault):
            verify_recovery(self.before, self.observe("A", self.restore))
        os.link(self.file, self.restore / "shared")
        with self.assertRaises(Fault):
            manifest(self.copy)
