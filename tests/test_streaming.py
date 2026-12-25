"""在回环地址运行协议替身；不接触真实供应商。"""

import json, threading, time, unittest, tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch, Mock
from backend import providers as api
from backend.cli import Fault


def event(delta, finish=None):
    return (
        "data: "
        + json.dumps(
            dict(choices=[dict(delta=delta, finish_reason=finish)]), ensure_ascii=False
        )
        + "\r\n\r\n"
    )


done = "data: [DONE]\n\n"
answer = (
    event(dict(content='{"summary":"中文'))
    + event(dict(content='摘要","action":"summary"}'), "stop")
    + 'data: {"choices":[],"usage":{"total_tokens":39}}\n\n'
    + done
)
required = "This group requires streaming generation. Set stream to true or use streamGenerateContent."


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.reply(200, '{"data":[{"id":"local"}]}')

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.record.append(req["stream"])
        self.reply(*self.server.responses.pop(0))

    def reply(self, code, text):
        self.send_response(code)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for b in text.encode():
                self.wfile.write(bytes([b]))
            if self.server.delay:
                time.sleep(self.server.delay)
        except OSError:
            pass


class Transport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.delay = 0
        self.server.responses = []
        self.server.record = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(
            patch.object(api, "registry", api.Registry(Path(tmp.name) / "models"))
        )
        self.p = dict(
            base=f"http://127.0.0.1:{self.server.server_port}",
            model="local",
            provider="自定义",
            timeout=3,
            output="stream",
        )

    def send(self, *responses, **kw):
        self.server.responses = list(responses)
        return api.call(
            self.p, "placeholder-only", [{"role": "user", "content": "test"}], **kw
        )

    def test_unicode_usage(self):
        previews = []
        raw, n = self.send((200, answer), progress=previews.append)
        self.assertEqual(json.loads(raw)["summary"], "中文摘要")
        self.assertIn("中文", previews)
        self.assertEqual(n, 39)

    def test_retry(self):
        self.p["output"] = "auto"
        retry = Mock()
        self.send(
            (400, json.dumps({"error": {"message": required}})),
            (200, answer),
            retry=retry,
        )
        self.assertEqual(self.server.record, [False, True])
        retry.assert_called_once()

    def test_no_retry(self):
        for mode in ("plain", "auto"):
            self.p["output"] = mode
            api.registry.stats.clear()
            with self.assertRaisesRegex(Fault, "流式"):
                self.send((400, required))
        self.assertEqual(self.server.record, [False, False])

    def test_service_error(self):
        self.p["output"] = "auto"
        with self.assertRaisesRegex(Fault, "JSON 输出") as e:
            self.send(
                (400, "response_format unsupported private-field placeholder-only"),
                retry=Mock(),
            )
        self.assertNotIn("private-field", str(e.exception))
        self.assertEqual(self.server.record, [False])

    def test_max_two(self):
        self.p["output"] = "auto"
        with self.assertRaises(Fault):
            self.send((400, required), (400, required), retry=Mock())
        self.assertEqual(self.server.record, [False, True])

    def test_plain(self):
        self.p["output"] = "plain"
        raw, _ = self.send(
            (200, '{"choices":[{"message":{"content":"{}"},"finish_reason":"stop"}]}')
        )
        self.assertEqual(raw, "{}")

    def test_ambiguous_end(self):
        with self.assertRaises(Fault):
            self.send((200, event(dict(content="{}")) + done))
        self.p["output"] = "plain"
        choice = {"message": {"content": "{}"}}
        for choices in ([choice], [dict(choice, finish_reason="stop")] * 2):
            with self.assertRaises(Fault):
                self.send((200, json.dumps({"choices": choices})))

    def test_ollama(self):
        self.p["provider"] = "Ollama"
        raw, n = self.send(
            (
                200,
                '{"message":{"content":"{"},"done":false}\n{"message":{"content":"}"},"done":true,"prompt_eval_count":8,"eval_count":4}\n',
            )
        )
        self.assertEqual((raw, n), ("{}", 12))

    def test_broken(self):
        for s in (
            answer[: -len(done)],
            "data: {broken\n\n" + done,
            event(dict(content="{}"), "length") + done,
            'event: error\ndata: {"error":"quota"}\n\n',
            event(dict(content="{}")) + 'data: {"error":"server"}\n\n' + done,
        ):
            with self.assertRaises(Fault):
                self.send((200, s))

    def test_tool(self):
        def tc(name, arg, finish=None):
            return event(
                {
                    "tool_calls": [
                        {"index": 0, "function": {"name": name, "arguments": arg}}
                    ]
                },
                finish,
            )

        msg = tc("ne", '{"query":"') + tc("t", '信号"}', "tool_calls")
        raw, _ = self.send((200, msg + done))
        self.assertEqual(json.loads(raw)["query"], "信号")
        for bad in (
            msg,
            tc("shell", "{}", "tool_calls") + done,
            tc("net", "{", "tool_calls") + done,
            tc("net", '{"offset":-1}', "tool_calls") + done,
        ):
            with self.assertRaises(Fault):
                self.send((200, bad))

    def test_cancel(self):
        with self.assertRaisesRegex(Fault, "取消"):
            self.send(
                (200, answer), guard=Mock(side_effect=[None, None, Fault("用户取消")])
            )

    def test_timeout(self):
        self.server.delay = 0.6
        with self.assertRaisesRegex(Fault, "超时"):
            self.send((200, ": waiting\n\n"), timeout=0.25)

    def test_list_only(self):
        api.call(self.p, "placeholder-only")
        self.assertEqual(api.registry.stats[""]["listing"], "成功")
        self.assertNotIn("inference", api.registry.stats[""])

    def test_delayed_first_data(self):
        self.server.delay = 1
        with (
            patch.object(api, "FIRST_DATA_SECONDS", 0.5),
            self.assertRaisesRegex(Fault, "首次响应超时"),
        ):
            self.send((200, ": heartbeat\n\n"))

    def test_idle_after_chunk(self):
        self.server.delay = 1
        metrics = {}
        with (
            patch.object(api, "IDLE_SECONDS", 0.25),
            self.assertRaisesRegex(Fault, "空闲超时"),
        ):
            self.send((200, event(dict(content="{"))), timing=metrics)
        self.assertIn("first_data_ms", metrics)

    def test_stream_timings(self):
        metrics = {}
        self.send((200, answer), timing=metrics)
        self.assertLessEqual(metrics["header_ms"], metrics["first_data_ms"])
        self.assertLessEqual(metrics["last_data_ms"], metrics["total_ms"])
