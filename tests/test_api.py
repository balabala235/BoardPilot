import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import server


class Boundary(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server.app)
        self.host = patch.object(server, "host", "testserver")
        self.host.start()
        self.addCleanup(self.host.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        runtime = patch.object(server, "runtime", Path(folder.name))
        runtime.start()
        self.addCleanup(runtime.stop)

    def test_foreign_origin(self):
        r = self.client.post(
            "/api/status",
            json={},
            headers={"origin": "https://example.org", "x-boardpilot": "local"},
        )
        self.assertEqual(r.status_code, 403)

    def test_no_header(self):
        self.assertEqual(self.client.post("/api/status", json={}).status_code, 403)

    def test_no_execution(self):
        r = self.client.post("/api/invoke", json={}, headers={"x-boardpilot": "local"})
        self.assertEqual(r.status_code, 404)

    def test_model_and_execution_routes_cannot_bypass_task_consent(self):
        from backend.providers import nonce

        headers = {"x-boardpilot": "local"}
        self.assertEqual(
            self.client.post("/api/analyse", json={}, headers=headers).status_code, 410
        )
        with (
            patch("backend.workshop.workspace", return_value=server.runtime),
            patch("backend.workshop.Job") as create,
        ):
            for route in ("tasks", "execution"):
                path = f"/api/{route}/start"
                body = {
                    "kind": "native",
                    "mode": "从零设计",
                    "text": "测试",
                    "library": "old-window",
                    "consent": True,
                }
                denied = self.client.post(path, json=body, headers=headers)
                self.assertIn("刷新", denied.json()["error"])
                result = self.client.post(
                    path, json=body, headers={**headers, "X-Session": nonce}
                )
                self.assertIn("检索", result.json()["error"])
            create.assert_not_called()

    def test_stale(self):
        r = self.client.post(
            "/api/read",
            json={"sid": "changed", "token": "expired"},
            headers={"x-boardpilot": "local"},
        )
        self.assertIn("STALE", r.json()["error"])
