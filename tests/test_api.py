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

    def test_stale(self):
        r = self.client.post(
            "/api/read",
            json={"sid": "changed", "token": "expired"},
            headers={"x-boardpilot": "local"},
        )
        self.assertIn("STALE", r.json()["error"])
