"""JSON endpoint for the manual-query overlay; loopback by default."""

import json
import os
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from hmac import compare_digest
from threading import Lock

from chromadb import HttpClient

from rag_chain import CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL, build_chain, validate_question
from readiness import assert_ready, assert_ready_client

MAX_BODY_BYTES = 4096
MAX_REQUESTS_PER_MINUTE = 3
MAX_TOTAL_REQUESTS_PER_MINUTE = 12


def listen_address() -> tuple[str, int]:
    """Bind to loopback unless a container explicitly configures its interface."""
    return (
        os.environ.get("RIFTPAL_API_HOST", "127.0.0.1"),
        int(os.environ.get("RIFTPAL_API_PORT", "8787")),
    )


def configured_tokens() -> dict[str, str]:
    """Map configured bearer secrets to user IDs for local multi-user access."""
    raw = os.environ.get("RIFTPAL_API_TOKENS")
    if not raw:
        return {}
    users = json.loads(raw)
    if (
        not isinstance(users, dict)
        or not users
        or any(
            not isinstance(user, str) or not user or not isinstance(token, str) or len(token) < 24
            for user, token in users.items()
        )
        or len(set(users.values())) != len(users)
    ):
        raise ValueError(
            "RIFTPAL_API_TOKENS must map user IDs to unique secrets of at least 24 characters"
        )
    return {token: user for user, token in users.items()}


def check_readiness() -> None:
    """Verify the currently mounted source snapshot and shared index."""
    host = os.environ.get("RIFTPAL_CHROMA_HOST")
    if host:
        client = HttpClient(host=host, port=int(os.environ.get("RIFTPAL_CHROMA_PORT", "8000")))
        assert_ready_client(client, COLLECTION_NAME, EMBEDDING_MODEL)
    else:
        assert_ready(CHROMA_DIR, COLLECTION_NAME, EMBEDDING_MODEL)


def answer_payload(result: dict) -> dict:
    """Return only answer text and short cited excerpts to the desktop client."""
    return {
        "answer": result["answer"],
        "sources": [
            {"metadata": doc.metadata, "text": doc.page_content[:500]} for doc in result["sources"]
        ],
    }


class RulesHandler(BaseHTTPRequestHandler):
    """Validate one manual question and call the verified RAG chain."""

    def log_message(self, _format: str, *args) -> None:
        pass

    def send_json(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
        elif self.path == "/ready":
            try:
                self.server.readiness()
            except Exception:
                self.send_json(503, {"status": "unavailable"})
            else:
                self.send_json(200, {"status": "ready"})
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/ask":
            self.send_json(404, {"error": "not found"})
            return
        tokens = getattr(self.server, "tokens", {})
        if tokens:
            authorization = self.headers.get("Authorization", "")
            bearer = (
                authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
            )
            user = next(
                (user for token, user in tokens.items() if compare_digest(bearer, token)), None
            )
            if user is None:
                self.send_json(401, {"error": "authentication required"})
                return
        else:
            user = "local"
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "JSON body required"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 1 or length > MAX_BODY_BYTES:
            self.send_json(413, {"error": "request too large or empty"})
            return
        try:
            request = json.loads(self.rfile.read(length))
            question = validate_question(request["question"])
            history = request.get("history", [])
            if not isinstance(history, list):
                raise ValueError("history must be a list")
            history = [
                {"role": item["role"], "content": item["content"][:500]}
                for item in history[-6:]
                if isinstance(item, dict)
                and item.get("role") in ("user", "assistant")
                and isinstance(item.get("content"), str)
            ]
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "invalid question or history"})
            return
        with self.server.rate_lock:
            now = time.monotonic()
            while self.server.recent and now - self.server.recent[0] >= 60:
                self.server.recent.popleft()
            bucket = self.server.recent_by_user[user]
            while bucket and now - bucket[0] >= 60:
                bucket.popleft()
            total_limit = MAX_TOTAL_REQUESTS_PER_MINUTE if tokens else MAX_REQUESTS_PER_MINUTE
            if len(self.server.recent) >= total_limit or len(bucket) >= MAX_REQUESTS_PER_MINUTE:
                self.send_json(429, {"error": "please wait before asking another question"})
                return
            self.server.recent.append(now)
            bucket.append(now)
        try:
            result = self.server.query(question, history=history)
        except Exception as exc:
            self.send_json(503, {"error": f"rules service failed: {type(exc).__name__}"})
            return
        self.send_json(200, answer_payload(result))


def main() -> None:
    server = ThreadingHTTPServer(listen_address(), RulesHandler)
    server.query = build_chain()
    server.readiness = check_readiness
    server.rate_lock = Lock()
    server.recent = deque()
    server.recent_by_user = defaultdict(deque)
    server.tokens = configured_tokens()
    server.serve_forever()


if __name__ == "__main__":
    main()
