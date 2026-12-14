"""Run-tree endpoint: descendant-only loading, cycle safety, limit validation."""

from __future__ import annotations

from app.models import AgentRun


def _run(db, run_id: str, parent_id: str | None = None):
    run = AgentRun(
        id=run_id,
        agent_id="coding",
        goal=f"goal {run_id}",
        status="completed",
        context=({"parent_run_id": parent_id} if parent_id else {}),
    )
    db.add(run)
    db.commit()
    return run


def test_run_tree_returns_only_descendants(client, db):
    _run(db, "tree-root")
    _run(db, "tree-child", "tree-root")
    _run(db, "tree-grandchild", "tree-child")
    _run(db, "tree-unrelated")

    response = client.get("/api/agents/runs/tree-root/tree")
    assert response.status_code == 200, response.text
    tree = response.json()
    assert tree["id"] == "tree-root"
    assert [child["id"] for child in tree["children"]] == ["tree-child"]
    assert [g["id"] for g in tree["children"][0]["children"]] == ["tree-grandchild"]


def test_run_tree_survives_parent_cycle(client, db):
    _run(db, "cycle-a", "cycle-b")
    _run(db, "cycle-b", "cycle-a")

    response = client.get("/api/agents/runs/cycle-a/tree")
    assert response.status_code == 200, response.text
    tree = response.json()
    assert tree["id"] == "cycle-a"
    # a -> b rendered once; b's child pointer back to a is not followed.
    assert [child["id"] for child in tree["children"]] == ["cycle-b"]
    assert tree["children"][0]["children"] == []


def test_negative_limits_are_rejected_not_unlimited(client):
    """SQLite treats LIMIT -1 as 'no limit'; Query(ge=1) must 422 instead
    of silently disabling the bound (previous min(limit, cap) behaviour)."""
    assert client.get("/api/agents/runs?limit=-1").status_code == 422
    assert client.get("/api/agents/runs/whatever/events?limit=-5").status_code == 422
    assert client.get("/api/audit?limit=-1").status_code == 422
    assert client.get("/api/activity?limit=0").status_code == 422
    assert client.get("/api/sessions?limit=-1").status_code == 422
