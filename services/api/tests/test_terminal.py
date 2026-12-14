from __future__ import annotations

import time


def test_terminal_streams_shell_output(client):
    with client.websocket_connect("/ws/terminal") as socket:
        socket.send_json({"type": "input", "data": "echo nexus-terminal-ok\n"})
        output = ""
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and "nexus-terminal-ok" not in output:
            output += socket.receive_text()
        assert "nexus-terminal-ok" in output
        socket.send_json({"type": "close"})


def test_terminal_close_does_not_block_the_api(client):
    for _ in range(3):
        with client.websocket_connect("/ws/terminal") as socket:
            socket.send_json({"type": "input", "data": "echo nexus-close-ok\n"})
            output = ""
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and "nexus-close-ok" not in output:
                output += socket.receive_text()
            assert "nexus-close-ok" in output
            socket.send_json({"type": "close"})

    assert client.get("/api/health").status_code == 200
