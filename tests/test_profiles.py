import unittest, tempfile
from pathlib import Path
from backend.providers import Registry, validate


class Profiles(unittest.TestCase):
    def test_stale_profile_and_failed_write_do_not_publish(self):
        from unittest.mock import patch
        from backend.cli import Fault

        other = Registry(self.r.path)
        self.r.update("save", self.v)
        with self.assertRaises(Fault):
            other.update("save", dict(self.v, name="other"))
        old = self.r.current()
        with (
            patch.object(Path, "replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.r.update("clear", dict(id=self.r.state["default"]))
        self.assertEqual(self.r.current(), old)
        self.assertNotIn(self.v["key"], self.r.path.read_text())

    def test_display_does_not_decrypt(self):
        from unittest.mock import patch

        with patch("backend.providers.protect", return_value=b"dummy") as dpapi:
            self.r.update("save", dict(self.v, remember=True))
            dpapi.reset_mock()
            restored = Registry(self.r.path)
            self.assertTrue(restored.public()["items"][0]["hasKey"])
            dpapi.assert_not_called()

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.r = Registry(Path(d.name) / "p")
        self.v = dict(
            provider="OpenAI",
            base="https://example.org",
            model="demo",
            name="demo",
            key="fake-test-value",
        )

    def test_memory(self):
        self.r.update("save", self.v)
        self.assertNotIn(self.v["key"], str(self.r.public()) + self.r.path.read_text())
        self.assertFalse(Registry(self.r.path).current()[1])

    def test_switch(self):
        self.r.update("save", self.v)
        i = self.r.state["default"]
        self.r.update("save", dict(self.v, id=i, key="", base="https://example.com"))
        self.assertFalse(self.r.current()[1])
        self.r.update("delete", dict(id=i))
        self.assertFalse(self.r.state["items"])

    def test_url(self):
        for url in ["http://example.org", "https://a@b", "https://a?key=a"]:
            with self.assertRaises(ValueError):
                validate(url)

    def test_remember(self):
        self.r.update("save", dict(self.v, remember=True))
        self.assertNotIn(self.v["key"], self.r.path.read_text())
        if self.r.public()["items"][0]["remember"]:
            self.assertEqual(Registry(self.r.path).current()[1], self.v["key"])

    def test_protocol_errors(self):
        import httpx
        from unittest.mock import patch
        from backend.cli import Fault
        from backend.providers import call

        self.r.update("save", self.v)
        cfg, key = self.r.current()
        with (
            patch("backend.providers.registry", self.r),
            patch("backend.providers.httpx.Client.post") as send,
        ):
            for code in [401, 404, 429, 500]:
                send.return_value = httpx.Response(code, text=key)
                with self.assertRaisesRegex(Fault, f"^HTTP {code}$"):
                    call(cfg, key, [dict(role="user", content="test")])
            send.return_value = httpx.Response(200, text=key)
            with self.assertRaisesRegex(Fault, "敏感"):
                call(cfg, key, [dict(role="user", content="test")])
            send.side_effect = httpx.ReadTimeout("mock")
            with self.assertRaisesRegex(Fault, "超时"):
                call(cfg, key, [dict(role="user", content="test")])

    def test_storage_failure(self):
        from unittest.mock import patch

        with patch("backend.providers.protect", side_effect=OSError):
            self.r.update("save", dict(self.v, remember=True))
        self.assertTrue(self.r.public()["items"][0]["fallback"])
        self.assertNotIn(self.v["key"], self.r.path.read_text())
        self.r.update("clear", dict(id=self.r.state["default"]))
        self.assertFalse(self.r.current()[1])
