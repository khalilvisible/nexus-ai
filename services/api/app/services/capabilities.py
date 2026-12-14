"""Agent Capability Registry (Milestone 0.4.0 Phase B).

A centralized catalogue describing what agents can actually do, computed
live from the current database state: agent definitions (tools/skills),
`TOOL_SCHEMAS`, scanned skills, configured MCP servers, available models
and their traits, and permission settings. Because every snapshot is
computed on demand, capability availability updates immediately when a
model, tool, skill, MCP server or permission changes — there is no cache
to invalidate.

The multi-agent orchestrator consults this registry before accepting a run:
a task that declares `requires_capabilities` is rejected up front when the
assigned agent does not own a required capability or that capability is
currently unavailable.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..models import AgentDefinition, ModelRecord
from .permissions import load_permissions
from .tools import TOOL_SCHEMAS


class CapabilityError(RuntimeError):
    """Raised when an agent cannot be assigned a required capability."""


CAPABILITIES: list[dict[str, Any]] = [
    {
        "id": "code.reading",
        "description": "Read and search workspace files to understand code.",
        "required_tools": ["read_file", "search_files"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Workspace-bound; protected secret files are not readable"],
    },
    {
        "id": "code.editing",
        "description": "Create and modify workspace files (backups are taken before overwrites).",
        "required_tools": ["write_file"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Project-root confined; protected paths (.git, .env, keys) are rejected"],
    },
    {
        "id": "code.execution",
        "description": "Run shell commands subject to the command permission policy.",
        "required_tools": ["run_command"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Safe-listed or approval-gated depending on command_mode"],
    },
    {
        "id": "code.reviewing",
        "description": "Review diffs and repository state for correctness and risk.",
        "required_tools": ["read_file", "search_files", "git_overview"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Deterministic GitHub review heuristics complement human-style review"],
    },
    {
        "id": "git.intelligence",
        "description": "Inspect branches, status, commits, remotes and worktrees of the project repository.",
        "required_tools": ["git_overview"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Requires the git CLI and a git repository"],
    },
    {
        "id": "git.pull_request_review",
        "description": "Fetch a GitHub PR and run deterministic review analysis over its diff.",
        "required_tools": ["github_pr_review"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {"allow_network": True},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Read-only; needs a GitHub origin remote; token needed for private repos"],
    },
    {
        "id": "git.writes",
        "description": "Create GitHub issues/PRs and comments through the authorized operation flow.",
        "required_tools": ["github_write"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {"allow_network": True, "allow_github_writes": True},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Requires prepare/execute authorization and a token with repo scope"],
    },
    {
        "id": "browser.fetch",
        "description": "Fetch and parse web pages without executing JavaScript (SSRF-guarded).",
        "required_tools": ["browser_fetch"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {"allow_network": True},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["No JavaScript execution; loopback targets need the allow_browser permission"],
    },
    {
        "id": "browser.automation",
        "description": "Drive headless Chromium (navigate, click, fill, assert, screenshot).",
        "required_tools": ["browser_run"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {"allow_browser": True},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Requires Node + playwright-core + Chromium; reported unavailable otherwise"],
    },
    {
        "id": "vision.analysis",
        "description": "Capture the desktop screen and analyze it with a vision model.",
        "required_tools": ["screenshot", "analyze_screenshot"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {"allow_screenshots": True},
        "model_traits": ["tools", "vision"],
        "version": "1.0.0",
        "limitations": ["Needs a display server and an available vision-capable model"],
    },
    {
        "id": "computer_use.control",
        "description": "Operate the Windows desktop (windows, UIA elements, keyboard, mouse, app launch).",
        "required_tools": ["computer_use"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {"allow_computer_use": True},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Windows only; allowlisted apps; emergency stop halts all actions"],
    },
    {
        "id": "delegation.parallel",
        "description": "Delegate sub-tasks to specialist sub-agents and collect their results.",
        "required_tools": ["delegate_task"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Sub-agent runs are synchronous within the parent run"],
    },
    {
        "id": "game.development",
        "description": "Build and scaffold games (Godot/Unity) with the game-development skill.",
        "required_tools": ["run_command"],
        "required_skills": ["game-development"],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Engine validation depends on locally installed engines/MCP servers"],
    },
    {
        "id": "mcp.tools",
        "description": "Call tools provided by configured MCP stdio servers.",
        "required_tools": ["run_command"],
        "required_skills": [],
        "required_mcp_servers": [],
        "required_permissions": {},
        "model_traits": ["tools"],
        "version": "1.0.0",
        "limitations": ["Only servers configured in Settings are available; sessions start on demand"],
    },
]

CAPABILITY_IDS = {capability["id"] for capability in CAPABILITIES}


def _agent_catalog(db: Session) -> list[dict[str, Any]]:
    rows = db.query(AgentDefinition).all()
    if rows:
        return [
            {
                "id": row.id,
                "name": row.name,
                "role": row.role,
                "tools": list(row.tools or []),
                "skills": list(row.skills or []),
            }
            for row in rows
        ]
    # Unseeded database (early boot/tests): fall back to the builtin definitions.
    from .agent_definitions import AGENTS

    return [
        {"id": item["id"], "name": item["name"], "role": item["role"],
         "tools": list(item.get("tools") or []), "skills": list(item.get("skills") or [])}
        for item in AGENTS
    ]


def _owning_agents(capability: dict[str, Any], agents: list[dict[str, Any]]) -> list[str]:
    required_tools = set(capability["required_tools"])
    required_skills = set(capability["required_skills"])
    return sorted(
        agent["id"]
        for agent in agents
        if required_tools <= set(agent["tools"]) and required_skills <= set(agent["skills"])
    )


def _available_skill_ids(db: Session) -> set[str]:
    try:
        from .skills import scan_skills

        return {skill.id for skill in scan_skills(db=db)}
    except Exception:
        return set()


def _configured_mcp_ids(db: Session) -> set[str]:
    try:
        from .mcp_manager import mcp_manager

        configs = mcp_manager._configs(db)  # noqa: SLF001 - registry introspection
        return {str(config.get("id")) for config in configs if config.get("id")}
    except Exception:
        return set()


def _model_traits_available(db: Session) -> dict[str, bool]:
    available: dict[str, bool] = {}
    rows = db.query(ModelRecord).filter(ModelRecord.available.is_(True)).all()
    for row in rows:
        for trait, value in (row.capabilities or {}).items():
            if value:
                available[str(trait)] = True
    return available


def describe_capability(db: Session, capability: dict[str, Any]) -> dict[str, Any]:
    agents = _agent_catalog(db)
    owners = _owning_agents(capability, agents)
    missing: dict[str, list[str]] = {
        "tools": [tool for tool in capability["required_tools"] if tool not in TOOL_SCHEMAS],
        "skills": [],
        "mcp_servers": [],
        "permissions": [],
        "model_traits": [],
        "owning_agents": [] if owners else ["no agent owns this capability"],
    }
    if capability["required_skills"]:
        present = _available_skill_ids(db)
        missing["skills"] = [skill for skill in capability["required_skills"] if skill not in present]
    if capability["required_mcp_servers"]:
        configured = _configured_mcp_ids(db)
        missing["mcp_servers"] = [
            server for server in capability["required_mcp_servers"] if server not in configured
        ]
    permissions = load_permissions(db)
    missing["permissions"] = [
        key for key, expected in capability["required_permissions"].items()
        if permissions.get(key) != expected
    ]
    traits = _model_traits_available(db)
    missing["model_traits"] = [trait for trait in capability["model_traits"] if not traits.get(trait)]
    available = not any(missing.values())
    return {
        "id": capability["id"],
        "description": capability["description"],
        "owning_agents": owners,
        "compatible_models": list(capability["model_traits"]),
        "required_tools": list(capability["required_tools"]),
        "required_skills": list(capability["required_skills"]),
        "required_mcp_servers": list(capability["required_mcp_servers"]),
        "required_permissions": dict(capability["required_permissions"]),
        "availability": {
            "available": available,
            "missing": {key: value for key, value in missing.items() if value},
        },
        "version": capability["version"],
        "limitations": list(capability["limitations"]),
    }


def list_capabilities(db: Session) -> list[dict[str, Any]]:
    return [describe_capability(db, capability) for capability in sorted(CAPABILITIES, key=lambda item: item["id"])]


def capabilities_for_agent(db: Session, agent_id: str) -> list[dict[str, Any]]:
    return [entry for entry in list_capabilities(db) if agent_id in entry["owning_agents"]]


def check_assignable(db: Session, agent_id: str, capability_ids: list[str]) -> list[str]:
    """Return human-readable problems; empty list means assignment is allowed."""
    problems: list[str] = []
    by_id = {capability["id"]: capability for capability in CAPABILITIES}
    for capability_id in capability_ids:
        capability = by_id.get(capability_id)
        if not capability:
            problems.append(f"unknown capability '{capability_id}'")
            continue
        described = describe_capability(db, capability)
        if agent_id not in described["owning_agents"]:
            problems.append(
                f"agent '{agent_id}' does not own capability '{capability_id}' "
                f"(owners: {', '.join(described['owning_agents']) or 'none'})"
            )
            continue
        if not described["availability"]["available"]:
            missing = described["availability"]["missing"]
            detail = "; ".join(
                f"{category}: {', '.join(values)}" for category, values in missing.items()
            )
            problems.append(f"capability '{capability_id}' is unavailable ({detail})")
    return problems


def assert_assignable(db: Session, agent_id: str, capability_ids: list[str]) -> None:
    problems = check_assignable(db, agent_id, capability_ids)
    if problems:
        raise CapabilityError("; ".join(problems))
