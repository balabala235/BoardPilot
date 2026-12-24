import unittest
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock
from backend.cli import CLI, Fault
from backend.facts import build
from test_workbench import fixture


class Preview(unittest.TestCase):
    def test_wrong_revision_and_tab(self):
        cli = CLI()
        p = build(fixture())
        sid = str(uuid4())
        q = SimpleNamespace(
            view="image", doc="doc", page=None, revision="stale", net="", part=""
        )
        cli._call = Mock(return_value={"project": "wrong"})
        with self.assertRaisesRegex(Fault, "快照"):
            cli.preview(sid, p, q)
        cli._call.assert_not_called()
        q.revision = p.evidence.revision
        with self.assertRaisesRegex(Fault, "身份"):
            cli.preview(sid, p, q)
        cli._call.assert_called_once()
