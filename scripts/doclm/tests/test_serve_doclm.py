"""serve_doclm: routing, locking and the HTTP surface, with a fake model. No torch, no GPU."""

import contextlib
import http.client
import json
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import serve_doclm as S
from scoring import SYSTEM_PROMPTS


def messages(task="suggest_edits", system=None):
    return [
        {"role": "system", "content": SYSTEM_PROMPTS[task] if system is None else system},
        {"role": "user", "content": "Zebra private text"},
    ]


class FakeModel:
    def __init__(self):
        self.adapter_on = True

    @contextlib.contextmanager
    def disable_adapter(self):
        self.adapter_on = False
        try:
            yield
        finally:
            self.adapter_on = True


class FakeEngine(S.Engine):
    """Real locking and adapter switching; only the torch call is replaced."""

    def __init__(self):
        super().__init__(FakeModel(), tok=None)
        self.calls = []
        self.fail = False

    def _run(self, msgs, max_new, gen, seed):
        if self.fail:
            raise RuntimeError("Zebra private text in an error")
        before = self.model.adapter_on
        time.sleep(0.002)
        if self.model.adapter_on != before:
            raise AssertionError("another request switched the adapter during generation")
        self.calls.append((before, max_new, gen))
        return ("adapter says" if before else "base says"), 7, 3, 100


class Routing(unittest.TestCase):
    def test_only_the_exact_suggest_edits_prompt_or_task_uses_the_adapter(self):
        self.assertTrue(S.use_adapter({"messages": messages()}))
        for task in SYSTEM_PROMPTS:
            if task != "suggest_edits":
                self.assertFalse(S.use_adapter({"messages": messages(task)}), task)
        for system in ("TASK: suggest_edits", SYSTEM_PROMPTS["suggest_edits"] + " "):
            self.assertFalse(S.use_adapter({"messages": messages(system=system)}))
        self.assertFalse(S.use_adapter({"messages": [{"role": "user", "content": "hi"}]}))

    def test_a_user_message_cannot_switch_the_adapter_on(self):
        fake = [{"role": "user", "content": SYSTEM_PROMPTS["suggest_edits"]}]
        self.assertFalse(S.use_adapter({"messages": fake}))

    def test_an_explicit_task_field_decides(self):
        self.assertTrue(S.use_adapter({"task": "suggest_edits", "messages": []}))
        self.assertFalse(S.use_adapter({"task": "summarize", "messages": messages()}))


class Locking(unittest.TestCase):
    def test_parallel_requests_never_see_each_others_adapter_setting(self):
        engine, wrong = FakeEngine(), []

        def ask(on):
            text = engine.generate(messages(), 5, {"do_sample": False}, on, None)[0]
            if text != ("adapter says" if on else "base says"):
                wrong.append(on)

        threads = [threading.Thread(target=ask, args=(i % 2 == 0,)) for i in range(24)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((wrong, len(engine.calls)), ([], 24))


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = FakeEngine()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(cls.engine))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        conn.request(method, path, body=body)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res.status, data

    def chat(self, payload):
        status, data = self.call("POST", "/v1/chat/completions", json.dumps(payload))
        return status, json.loads(data)

    def test_default_port(self):
        self.assertEqual(S.DEFAULT_PORT, 8009)

    def test_health(self):
        status, data = self.call("GET", "/health")
        body = json.loads(data)
        self.assertEqual((status, body["status"]), (200, "ok"))
        self.assertEqual(body["adapter_tasks"], ["suggest_edits"])

    def test_response_matches_serve_hf_and_names_the_path(self):
        status, body = self.chat({"messages": messages(), "max_tokens": 512, "temperature": 0})
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"model", "choices", "usage"})
        self.assertEqual(body["model"], S.ADAPTER_NAME)
        self.assertEqual(
            body["choices"][0],
            {
                "index": 0,
                "message": {"role": "assistant", "content": "adapter says"},
                "finish_reason": "stop",
            },
        )
        self.assertEqual(
            body["usage"], {"prompt_tokens": 7, "completion_tokens": 3, "peak_vram_mib": 100}
        )
        self.assertEqual(self.engine.calls[-1][1:], (512, {"do_sample": False}))

    def test_another_task_runs_on_the_base_with_serve_hf_defaults(self):
        status, body = self.chat({"messages": messages("summarize")})
        self.assertEqual((status, body["model"]), (200, S.BASE_NAME))
        self.assertEqual(body["choices"][0]["message"]["content"], "base says")
        self.assertEqual(self.engine.calls[-1][:2], (False, 1024))

    def test_bad_requests_get_400_without_echoing_them(self):
        for body in ("Zebra{", "[]", '{"messages": "Zebra"}', '{"messages": []}',
                     '{"messages": [{"role": "user"}], "max_tokens": "Zebra"}'):  # fmt: skip
            status, data = self.call("POST", "/v1/chat/completions", body)
            self.assertEqual(status, 400, body)
            self.assertNotIn(b"Zebra", data)

    def test_a_generation_error_is_a_500_without_the_message(self):
        self.engine.fail = True
        try:
            status, data = self.call(
                "POST", "/v1/chat/completions", json.dumps({"messages": messages()})
            )
        finally:
            self.engine.fail = False
        self.assertEqual(status, 500)
        self.assertNotIn(b"Zebra", data)

    def test_unknown_paths_are_404(self):
        self.assertEqual(self.call("GET", "/other")[0], 404)
        self.assertEqual(self.call("POST", "/other", "{}")[0], 404)


if __name__ == "__main__":
    unittest.main()
