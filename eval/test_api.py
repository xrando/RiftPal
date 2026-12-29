"""Local endpoint checks without provider calls."""

import json
import threading
import unittest
import urllib.error
import urllib.request
from collections import defaultdict, deque
from http.server import ThreadingHTTPServer
from threading import Lock
from unittest.mock import patch

from langchain_core.documents import Document

from api import RulesHandler, configured_tokens, listen_address


class ApiTests(unittest.TestCase):
    def test_token_configuration_rejects_short_and_duplicate_secrets(self):
        with patch.dict("os.environ", {"RIFTPAL_API_TOKENS": '{"alice":"short"}'}):
            with self.assertRaises(ValueError):
                configured_tokens()
        shared = "x" * 24
        with patch.dict(
            "os.environ", {"RIFTPAL_API_TOKENS": json.dumps({"alice": shared, "bob": shared})}
        ):
            with self.assertRaises(ValueError):
                configured_tokens()

    def test_default_bind_is_loopback(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(listen_address(), ("127.0.0.1", 8787))
        with patch.dict("os.environ", {"RIFTPAL_API_HOST": "0.0.0.0", "RIFTPAL_API_PORT": "9000"}):
            self.assertEqual(listen_address(), ("0.0.0.0", 9000))

    def test_loopback_query_and_rate_limit(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), RulesHandler)
        server.query = lambda question, history: {
            "answer": "Two cards (Rule 117.1).",
            "sources": [
                Document(
                    page_content="117.1. Up to two cards.",
                    metadata={"source": "core_rules", "rule_number": "117."},
                )
            ],
        }
        server.rate_lock = Lock()
        server.recent = deque()
        server.recent_by_user = defaultdict(deque)
        server.tokens = {}
        server.readiness = lambda: None
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/ask"
        try:
            with urllib.request.urlopen(url.removesuffix("/ask") + "/ready", timeout=5) as response:
                self.assertEqual(json.load(response)["status"], "ready")
            server.readiness = lambda: (_ for _ in ()).throw(ValueError("stale index"))
            with self.assertRaises(urllib.error.HTTPError) as unavailable:
                urllib.request.urlopen(url.removesuffix("/ask") + "/ready", timeout=5)
            self.assertEqual(unavailable.exception.code, 503)
            unavailable.exception.close()
            for _ in range(3):
                body = json.dumps({"question": "What about two cards?"}).encode()
                request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=5) as response:
                    result = json.load(response)
                self.assertIn("Rule 117.1", result["answer"])
                self.assertEqual(result["sources"][0]["metadata"]["source"], "core_rules")
            with self.assertRaises(urllib.error.HTTPError) as limit:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(limit.exception.code, 429)
            limit.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_authenticated_users_have_separate_limits(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), RulesHandler)
        server.query = lambda question, history: {"answer": "OK", "sources": []}
        server.rate_lock = Lock()
        server.recent = deque()
        server.recent_by_user = defaultdict(deque)
        server.tokens = {"a" * 24: "alice", "b" * 24: "bob"}
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/ask"
        body = json.dumps({"question": "What is the Golden Rule?"}).encode()

        def request(token=None):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            return urllib.request.Request(url, body, headers)

        try:
            with self.assertRaises(urllib.error.HTTPError) as missing:
                urllib.request.urlopen(request(), timeout=5)
            self.assertEqual(missing.exception.code, 401)
            missing.exception.close()
            for _ in range(3):
                with urllib.request.urlopen(request("a" * 24), timeout=5) as response:
                    self.assertEqual(response.status, 200)
            with self.assertRaises(urllib.error.HTTPError) as limited:
                urllib.request.urlopen(request("a" * 24), timeout=5)
            self.assertEqual(limited.exception.code, 429)
            limited.exception.close()
            with urllib.request.urlopen(request("b" * 24), timeout=5) as response:
                self.assertEqual(response.status, 200)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_provider_outage_returns_bounded_error(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), RulesHandler)
        server.query = lambda question, history: (_ for _ in ()).throw(
            RuntimeError("secret detail")
        )
        server.rate_lock = Lock()
        server.recent = deque()
        server.recent_by_user = defaultdict(deque)
        server.tokens = {}
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            body = json.dumps({"question": "What is the Golden Rule?"}).encode()
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}/ask",
                body,
                {"Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(failure.exception.code, 503)
            self.assertNotIn("secret detail", failure.exception.read().decode())
            failure.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
