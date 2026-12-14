"""QA regression tests (2026 senior QA pass).

Each test pins a bug found by live probing: safe-mode git writes slipping
through the permission classifier, Windows trailing dot/space protected-name
bypasses, custom-command substitution/casing bugs, /budget wiping the
monthly budget, malformed stored settings returning 500, stale /init goal
selection, and cookie/Bearer precedence + scheme casing in auth.
"""

from __future__ import annotations

import os

import pytest

from app.services.path_guard import PathGuard, PathGuardError
from app.services.permissions import classify_command


@pytest.mark.parametrize(
    "command",
    [
        "git branch -D feature",
        "git branch -d old",
        "git branch new-feature",
        "git branch --delete feature",
        "git diff --output=C:/tmp/out.txt",
        "git log --output=C:/tmp/out.txt",
        "git show --output=C:/tmp/out.txt",
        "git diff --no-index /etc/hosts /etc/passwd",
        "git log --ext-diff",
    ],
)
def test_git_write_capable_commands_require_approval_in_safe_mode(command):
    decision = classify_command(command, "safe")
    assert not decision.allowed, command
    assert decision.requires_approval, command


@pytest.mark.parametrize(
    "command",
    ["git status", "git status --porcelain", "git branch", "git branch -a", "git diff", "git log -n 5"],
)
def test_git_read_only_commands_stay_allowed_in_safe_mode(command):
    decision = classify_command(command, "safe")
    assert decision.allowed, command
    assert not decision.requires_approval, command


@pytest.mark.parametrize("rel", [".env.", ".env ", ".ENV.", ".git.", ".nexus.", "sub/.env."])
def test_windows_trailing_dot_space_protected_bypass_blocked(tmp_path, rel):
    guard = PathGuard(tmp_path)
    with pytest.raises(PathGuardError):
        guard.validate(rel, write=True)


def test_trailing_dot_normal_file_still_writable(tmp_path):
    guard = PathGuard(tmp_path)
    assert guard.validate("notes.txt.", write=True) == tmp_path / "notes.txt."


@pytest.mark.skipif(os.name != "nt", reason="NTFS ADS only applies on Windows")
def test_windows_ads_write_blocked(tmp_path):
    guard = PathGuard(tmp_path)
    with pytest.raises(PathGuardError):
        guard.validate("notes.txt:hidden", write=True)


def test_custom_command_tenth_positional_argument(client):
    name = "/qatenth"
    try:
        created = client.post(
            "/api/commands/custom",
            json={"name": name, "template": "tenth=$10 first=$1 all=$ARGUMENTS"},
        )
        assert created.status_code == 201
        executed = client.post(
            "/api/commands/execute",
            json={"command": f"{name} a b c d e f g h i j"},
        )
        assert executed.status_code == 200
        message = executed.json()["message"]
        assert "tenth=j" in message
        assert "first=a" in message
        assert "all=a b c d e f g h i j" in message
    finally:
        client.delete(f"/api/commands/custom{name}")


def test_custom_command_names_are_case_insensitive(client):
    try:
        assert client.post(
            "/api/commands/custom", json={"name": "/QACase", "template": "x"}
        ).status_code == 201
        duplicate = client.post(
            "/api/commands/custom", json={"name": "/qacase", "template": "y"}
        )
        assert duplicate.status_code == 409
    finally:
        deleted = client.delete("/api/commands/custom/QACASE")
        assert deleted.status_code == 204


def test_malformed_stored_settings_do_not_500(client, db):
    from app.models import AppSetting

    originals: dict[str, object] = {}
    for key, value in (
        ("custom_commands", {"commands": [{"template": "no-name"}, "junk"]}),
        ("mcp_servers", {"servers": [{"args": "notalist"}, 42]}),
    ):
        row = db.get(AppSetting, key)
        originals[key] = row.value if row is not None else None
        if row is not None:
            row.value = value
        else:
            db.add(AppSetting(key=key, value=value))
    db.commit()
    try:
        assert client.get("/api/commands").status_code == 200
        executed = client.post("/api/commands/execute", json={"command": "/mcp"})
        assert executed.status_code == 200
    finally:
        for key, value in originals.items():
            row = db.get(AppSetting, key)
            if value is None:
                if row is not None:
                    db.delete(row)
            elif row is not None:
                row.value = value
        db.commit()


def test_budget_single_argument_preserves_monthly(client, db):
    from app.services.router import load_router_prefs, save_router_prefs

    original = load_router_prefs(db)
    try:
        assert client.post(
            "/api/commands/execute", json={"command": "/budget 5 50"}
        ).status_code == 200
        updated = client.post(
            "/api/commands/execute", json={"command": "/budget 7"}
        )
        assert updated.status_code == 200
        prefs = load_router_prefs(db)
        assert prefs["daily_budget_usd"] == 7
        assert prefs["monthly_budget_usd"] == 50
    finally:
        save_router_prefs(db, original)


def test_init_uses_latest_goal(client, tmp_path):
    created = client.post("/api/projects", json={"name": "qa-init", "path": str(tmp_path)})
    assert created.status_code == 201
    project_id = created.json()["id"]
    client.post(
        "/api/commands/execute",
        json={"command": "/goal FIRST-OLD-GOAL", "project_id": project_id},
    )
    client.post(
        "/api/commands/execute",
        json={"command": "/goal SECOND-NEW-GOAL", "project_id": project_id},
    )
    executed = client.post(
        "/api/commands/execute", json={"command": "/init", "project_id": project_id}
    )
    assert executed.status_code == 200
    content = (tmp_path / ".nexus" / "NEXUS.md").read_text(encoding="utf-8")
    assert "SECOND-NEW-GOAL" in content
    assert "FIRST-OLD-GOAL" not in content


def test_auth_accepts_any_valid_credential_and_any_bearer_casing(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "api_token", "qa-test-token")
    try:
        assert client.get("/api/projects").status_code == 401
        assert (
            client.get(
                "/api/projects", headers={"Authorization": "bearer qa-test-token"}
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/api/projects", headers={"Authorization": "BEARER qa-test-token"}
            ).status_code
            == 200
        )
        client.cookies.set("nexus_session", "stale-invalid")
        assert (
            client.get(
                "/api/projects", headers={"Authorization": "Bearer qa-test-token"}
            ).status_code
            == 200
        )
        client.cookies.set("nexus_session", "qa-test-token")
        assert (
            client.get(
                "/api/projects", headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 200
        )
    finally:
        client.cookies.clear()


def test_anthropic_provider_kind_accepted_by_api(client):
    # Regression: native Anthropic adapter + preset existed, but the
    # ProviderCreate kind Literal excluded "anthropic" (422 on create).
    try:
        created = client.post(
            "/api/providers",
            json={
                "id": "qa-anthropic",
                "name": "QA Anthropic",
                "kind": "anthropic",
                "base_url": "https://api.anthropic.com",
            },
        )
        assert created.status_code == 201
        assert created.json()["kind"] == "anthropic"
    finally:
        client.delete("/api/providers/qa-anthropic")


def test_discover_unknown_provider_is_honest_404(client):
    response = client.post(
        "/api/commands/execute", json={"command": "/discover no-such-provider-qa"}
    )
    assert response.status_code == 404


def test_context_accepts_session_id_argument(client):
    created = client.post("/api/sessions", json={"title": "qa-context", "mode": "chat"})
    assert created.status_code == 201
    session_id = created.json()["id"]
    try:
        response = client.post(
            "/api/commands/execute", json={"command": f"/context {session_id}"}
        )
        assert response.status_code == 200
        assert "Context" in response.json()["message"]
        missing = client.post(
            "/api/commands/execute", json={"command": "/context no-such-session-qa"}
        )
        assert missing.status_code == 400
    finally:
        client.delete(f"/api/sessions/{session_id}")


def test_malformed_mcp_servers_setting_does_not_500(client, db):
    from app.models import AppSetting

    row = db.get(AppSetting, "mcp_servers")
    original = row.value if row is not None else None
    malformed = {"servers": [{"args": []}, "junk", {"id": "x1", "name": "Echo", "command": "echo"}]}
    if row is not None:
        row.value = malformed
    else:
        db.add(AppSetting(key="mcp_servers", value=malformed))
    db.commit()
    try:
        listed = client.get("/api/mcp")
        assert listed.status_code == 200
        assert [server["id"] for server in listed.json()] == ["x1"]
        assert client.delete("/api/mcp/x1").status_code == 204
    finally:
        row = db.get(AppSetting, "mcp_servers")
        if original is None:
            if row is not None:
                db.delete(row)
        elif row is not None:
            row.value = original
        db.commit()


def test_api_root_returns_json_404_not_spa_html(client):
    # Regression: GET /api fell through to the SPA fallback and returned
    # index.html with 200, misleading API clients.
    from app.main import app

    if not any(getattr(r, "path", "") == "/{full_path:path}" for r in app.routes):
        pytest.skip("SPA fallback not registered (no frontend dist built)")
    response = client.get("/api")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


def test_gemini_contents_preserve_tool_calls_and_responses():
    # Regression: Gemini _contents dropped assistant functionCall parts and
    # sent empty `parts: []` contents, breaking multi-turn tool calling.
    from app.services.providers.gemini import GeminiAdapter

    messages = [
        {"role": "system", "content": "You are helpful"},
        {"role": "user", "content": "Write the file"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_0", "name": "write_file", "arguments": {"path": "a.txt"}}
            ],
        },
        {"role": "tool", "content": "ok written", "tool_call_id": "call_0"},
        {"role": "assistant", "content": "Done"},
    ]
    contents = object.__new__(GeminiAdapter)._contents(messages)
    assert [c["role"] for c in contents] == ["user", "model", "user", "model"]
    assert all(c["parts"] for c in contents)
    assert {"text": "You are helpful"} in contents[0]["parts"]
    assert {"text": "Write the file"} in contents[0]["parts"]
    assert contents[1]["parts"] == [
        {"functionCall": {"name": "write_file", "args": {"path": "a.txt"}}}
    ]
    assert contents[2]["parts"] == [
        {"functionResponse": {"name": "write_file", "response": {"result": "ok written"}}}
    ]


def test_credential_store_caches_fernet_and_detects_key_rotation(tmp_path):
    from cryptography.fernet import Fernet

    from app.services.credentials import CredentialStore

    store = CredentialStore(tmp_path)
    ciphertext = store.encrypt("top-secret")
    assert store.decrypt(ciphertext) == "top-secret"
    assert store._fernet() is store._fernet()

    new_key = Fernet.generate_key()
    (tmp_path / "master.key").write_bytes(new_key)
    with pytest.raises(ValueError):
        store.decrypt(ciphertext)
    rotated = store.encrypt("after-rotation")
    assert Fernet(new_key).decrypt(rotated.encode()).decode() == "after-rotation"
