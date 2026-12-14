"""Workspace Universal Tool Registry (§12).

Aggregates every tool surface NEXUS already has -- core workspace tools,
connected MCP servers, installed skills, slash commands -- into one
normalized internal schema. The internal schema *is* the OpenAI-style
function schema the codebase already uses everywhere: model-specific
formats are converted to/from it at the adapter boundary, and a model
without native tool calling is never handed tools it cannot call
(``convert_for_model`` returns ``[]``).

Trust model: core tools are first-party (``trusted``), MCP tools are
``connected`` (the server is running user-configured code), skills are
``local`` (installed on disk, executed only when an agent invokes them
through the existing skill machinery). Nothing imported is marked
trusted automatically.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from . import mcp_manager as mcp_module
from .skills import scan_skills
from .tools import TOOL_SCHEMAS

_CATEGORY_RULES: list[tuple[tuple[str, ...], str]] = [
    (("browser_",), "browser"),
    (("github_",), "github"),
    (("computer_",), "computer_use"),
    (("screenshot", "analyze_screenshot"), "vision"),
    (("git_",), "git"),
    (("delegate", "run_batch"), "orchestration"),
]


def _category_for(name: str) -> str:
    for prefixes, category in _CATEGORY_RULES:
        if name.startswith(prefixes) or name in prefixes:
            return category
    return "filesystem"


def _permissions_for(category: str) -> list[str]:
    return {
        "filesystem": ["workspace_read", "workspace_write"],
        "browser": ["browser_network"],
        "github": ["github_api"],
        "computer_use": ["desktop_input"],
        "vision": ["screen_capture"],
        "git": ["git_read"],
        "orchestration": ["subagent_delegation"],
        "mcp": ["mcp_server"],
        "skill": ["skill_execution"],
        "command": [],
    }.get(category, [])


def core_tool_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for name, schema in TOOL_SCHEMAS.items():
        function = schema.get("function", {}) if isinstance(schema, dict) else {}
        category = _category_for(name)
        entries.append(
            {
                "id": f"core:{name}",
                "name": name,
                "description": function.get("description") or name,
                "category": category,
                "version": "1",
                "source": "core",
                "input_schema": function.get("parameters") or {},
                "output_schema": None,
                "required_permissions": _permissions_for(category),
                "authentication": None,
                "environments": ["backend"],
                "available": True,
                "trust_status": "trusted",
            }
        )
    return entries


async def mcp_tool_entries(db: Session) -> list[dict[str, Any]]:
    try:
        schemas = await mcp_module.mcp_manager.tool_schemas(db)
    except Exception:  # noqa: BLE001 - registry must survive a dead MCP server
        return []
    entries: list[dict[str, Any]] = []
    for schema in schemas:
        function = schema.get("function", {}) if isinstance(schema, dict) else {}
        name = function.get("name") or ""
        entries.append(
            {
                "id": f"mcp:{name}",
                "name": name,
                "description": function.get("description") or name,
                "category": "mcp",
                "version": "1",
                "source": "mcp",
                "input_schema": function.get("parameters") or {},
                "output_schema": None,
                "required_permissions": _permissions_for("mcp"),
                "authentication": None,
                "environments": ["backend"],
                "available": True,
                "trust_status": "connected",
            }
        )
    return entries


def skill_entries(project_id: str | None, db: Session) -> list[dict[str, Any]]:
    try:
        skills = scan_skills(project_id, db)
    except Exception:  # noqa: BLE001 - registry must not fail on skill scan errors
        return []
    entries: list[dict[str, Any]] = []
    for skill in skills:
        data = skill.model_dump() if hasattr(skill, "model_dump") else dict(skill)
        entries.append(
            {
                "id": f"skill:{data.get('id') or data.get('name')}",
                "name": data.get("name") or "skill",
                "description": data.get("description") or "",
                "category": "skill",
                "version": str(data.get("version") or "1"),
                "source": "skill",
                "input_schema": {},
                "output_schema": None,
                "required_permissions": _permissions_for("skill"),
                "authentication": None,
                "environments": ["backend"],
                "available": bool(data.get("enabled", True)),
                "trust_status": "local",
            }
        )
    return entries


async def build_registry(db: Session, project_id: str | None = None) -> list[dict[str, Any]]:
    entries = core_tool_entries()
    entries.extend(await mcp_tool_entries(db))
    entries.extend(skill_entries(project_id, db))
    return entries


def convert_for_model(
    entries: list[dict[str, Any]], capabilities: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Convert registry entries to wire function schemas for a model.

    Returns ``[]`` when the model does not declare tool calling: the
    orchestrator must not pretend a text-only model can call tools.
    Only executable sources (core, connected MCP) are converted; skills
    and commands are guidance surfaces, not callable functions.
    """
    if not (capabilities or {}).get("tools"):
        return []
    schemas: list[dict[str, Any]] = []
    for entry in entries:
        if entry.get("source") not in ("core", "mcp") or not entry.get("available"):
            continue
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": entry["name"],
                    "description": entry.get("description") or entry["name"],
                    "parameters": entry.get("input_schema") or {
                        "type": "object",
                        "properties": {},
                    },
                },
            }
        )
    return schemas
