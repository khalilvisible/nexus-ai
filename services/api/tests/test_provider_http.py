from __future__ import annotations

import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MockOllamaHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/api/version"):
            self._json({"version": "0.1.0"})
        elif self.path.endswith("/api/tags"):
            self._json(
                {
                    "models": [
                        {
                            "name": "llama3.1:8b",
                            "details": {"family": "llama"},
                            "size": 4_000_000_000,
                        }
                    ]
                }
            )
        else:
            self._json({"error": "not found"}, status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if not self.path.endswith("/api/chat"):
            self._json({"error": "not found"}, status=404)
            return
        if payload.get("stream"):
            body = (
                json.dumps({"message": {"content": "Ollama "}, "done": False})
                + "\n"
                + json.dumps({"message": {"content": "hello"}, "done": False})
                + "\n"
                + json.dumps({"done": True})
                + "\n"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._json({"message": {"content": "ollama completion"}, "done": True})


class MockOpenAIHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def _json(self, payload, status=200, content_type="application/json"):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._json(
                {
                    "data": [
                        {
                            "id": "mock-model",
                            "owned_by": "nexus-test",
                            "context_length": 8192,
                            "capabilities": {"tools": True, "vision": False},
                        }
                    ]
                }
            )
            return
        self._json({"error": "not found"}, status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if not self.path.endswith("/chat/completions"):
            self._json({"error": "not found"}, status=404)
            return
        if payload.get("stream"):
            chunks = [
                'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"from mock"}}]}\n\n',
                "data: [DONE]\n\n",
            ]
            body = "".join(chunks).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._json(
            {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "mock completion"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2},
            }
        )


def _start_mock_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def test_openai_compatible_provider_end_to_end(client):
    server, port = _start_mock_server()
    try:
        provider = client.post(
            "/api/providers",
            json={
                "name": f"Mock OpenAI {uuid.uuid4().hex[:6]}",
                "kind": "openai_compatible",
                "base_url": f"http://127.0.0.1:{port}",
                "is_local": True,
                "enabled": True,
            },
        )
        assert provider.status_code == 201
        provider_id = provider.json()["id"]

        connection = client.post(f"/api/providers/{provider_id}/test")
        assert connection.status_code == 200
        assert connection.json()["ok"] is True

        discovered = client.post(f"/api/providers/{provider_id}/discover")
        assert discovered.status_code == 200
        assert discovered.json()["models"], discovered.json()

        registry = client.get("/api/providers/models/registry").json()
        model = next(item for item in registry if item["provider_id"] == provider_id)
        assert model["name"] == "mock-model"
        assert model["available"] is True

        stream = client.post(
            "/api/chat/stream",
            json={
                "model_id": model["id"],
                "messages": [{"role": "user", "content": "Say hello"}],
            },
        )
        assert stream.status_code == 200
        events = [json.loads(line) for line in stream.text.splitlines() if line.strip()]
        assert any(event["type"] == "delta" for event in events)
        done = next(event for event in events if event["type"] == "done")
        assert done["content"] == "Hello from mock"
        assert done["session_id"]
    finally:
        server.shutdown()
        server.server_close()


def test_agent_runs_through_http_provider(client):
    server, port = _start_mock_server()
    try:
        provider = client.post(
            "/api/providers",
            json={
                "name": f"Agent Mock {uuid.uuid4().hex[:6]}",
                "kind": "openai_compatible",
                "base_url": f"http://127.0.0.1:{port}",
                "is_local": True,
            },
        ).json()
        client.post(f"/api/providers/{provider['id']}/discover")
        model = next(
            item
            for item in client.get("/api/providers/models/registry").json()
            if item["provider_id"] == provider["id"]
        )

        import tempfile
        from pathlib import Path

        project = client.post(
            "/api/projects",
            json={"name": "HTTP Agent Project", "path": str(Path(tempfile.mkdtemp()))},
        ).json()
        run = client.post(
            "/api/agents/runs",
            json={
                "project_id": project["id"],
                "agent_id": "coding",
                "goal": "Use the provider and finish",
                "model_id": model["id"],
            },
        ).json()

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            current = client.get(f"/api/agents/runs/{run['id']}").json()
            if current["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.05)
        assert current["status"] == "completed", current
        assert any(
            "mock completion" in (message.get("content") or "")
            for message in client.get(f"/api/sessions/{current['session_id']}").json()["messages"]
        )
    finally:
        server.shutdown()
        server.server_close()


def test_ollama_provider_discovery_and_stream(client):
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockOllamaHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        provider = client.post(
            "/api/providers",
            json={
                "name": f"Mock Ollama {uuid.uuid4().hex[:6]}",
                "kind": "ollama",
                "base_url": f"http://127.0.0.1:{port}",
                "is_local": True,
            },
        ).json()
        assert client.post(f"/api/providers/{provider['id']}/test").json()["ok"] is True

        discovered = client.post(f"/api/providers/{provider['id']}/discover").json()
        assert discovered["ok"] is True

        model = next(
            item
            for item in client.get("/api/providers/models/registry").json()
            if item["provider_id"] == provider["id"]
        )
        assert model["name"] == "llama3.1:8b"

        stream = client.post(
            "/api/chat/stream",
            json={
                "model_id": model["id"],
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
        events = [json.loads(line) for line in stream.text.splitlines() if line.strip()]
        done = next(event for event in events if event["type"] == "done")
        assert done["content"] == "Ollama hello"
    finally:
        server.shutdown()
        server.server_close()
