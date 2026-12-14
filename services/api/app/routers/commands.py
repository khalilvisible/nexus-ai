from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import (
    AgentDefinition,
    AgentRun,
    ApprovalRequest,
    AppSetting,
    AuditEvent,
    MemoryEntry,
    ModelRecord,
    Project,
    ProviderConfig,
)
from ..models import Session as ChatSession
from ..schemas import CommandExecuteRequest, CommandOut
from ..services.agent_definitions import seed_agents
from ..services.audit import record_audit
from ..services.compaction import (
    compact_session,
    estimate_history_tokens,
    history_token_budget,
    session_messages,
)
from ..services.discovery import discover_models, resolve_model, route_model
from ..services.path_guard import PathGuard, PathGuardError
from ..services.permissions import load_permissions
from ..services.providers import get_adapter
from ..services.screenshots import ScreenshotError, capture_screen
from ..services.skills import scan_skills
from ..services.tools import TOOL_SCHEMAS

router = APIRouter(prefix="/api/commands", tags=["commands"])


BUILTIN_COMMANDS: list[CommandOut] = [
    CommandOut(
        name="/help",
        description="Show available commands and keyboard shortcuts",
        category="Project",
    ),
    CommandOut(
        name="/init",
        description="Create project instructions in .nexus/NEXUS.md",
        category="Project",
    ),
    CommandOut(
        name="/project", description="Show the active project and its settings", category="Project"
    ),
    CommandOut(
        name="/plan",
        description="Create an implementation plan without editing files",
        category="Development",
        agent_mode=True,
    ),
    CommandOut(
        name="/goal", description="Record a durable project goal", category="Project", args="<goal>"
    ),
    CommandOut(
        name="/status",
        description="Show live workspace, provider and agent status",
        category="Project",
    ),
    CommandOut(name="/resume", description="List sessions that can be resumed", category="Project"),
    CommandOut(name="/sessions", description="Open session history", category="Project"),
    CommandOut(
        name="/code",
        description="Ask the coding agent to implement a change",
        category="Development",
        args="<instruction>",
        agent_mode=True,
    ),
    CommandOut(
        name="/review",
        description="Review the current changes for bugs and security issues",
        category="Development",
        agent_mode=True,
    ),
    CommandOut(
        name="/debug",
        description="Investigate an error or failing behavior",
        category="Development",
        args="<problem>",
        agent_mode=True,
    ),
    CommandOut(
        name="/test",
        description="Run tests and analyze failures",
        category="Development",
        agent_mode=True,
    ),
    CommandOut(
        name="/build",
        description="Build the project and fix build failures",
        category="Development",
        agent_mode=True,
    ),
    CommandOut(
        name="/refactor",
        description="Refactor a scoped area without changing behavior",
        category="Development",
        args="<target>",
        agent_mode=True,
    ),
    CommandOut(
        name="/optimize",
        description="Profile and optimize a scoped target",
        category="Development",
        args="<target>",
        agent_mode=True,
    ),
    CommandOut(
        name="/docs",
        description="Generate or update project documentation",
        category="Development",
        agent_mode=True,
    ),
    CommandOut(name="/agents", description="Open the agent roster", category="Agents"),
    CommandOut(
        name="/agent",
        description="Start a task with a specialized agent",
        category="Agents",
        args="<agent> <task>",
        agent_mode=True,
    ),
    CommandOut(
        name="/delegate",
        description="Delegate a task to a specialist agent",
        category="Agents",
        args="<task>",
        agent_mode=True,
    ),
    CommandOut(
        name="/parallel",
        description="Plan independent tasks for parallel execution",
        category="Agents",
        args="<goal>",
        agent_mode=True,
    ),
    CommandOut(name="/tasks", description="Show active and recent agent runs", category="Agents"),
    CommandOut(
        name="/models", description="List models discovered from real endpoints", category="Models"
    ),
    CommandOut(
        name="/model",
        description="Select a model for this session",
        category="Models",
        args="<model-id>",
    ),
    CommandOut(
        name="/providers",
        description="Open provider settings and connection status",
        category="Models",
    ),
    CommandOut(
        name="/discover", description="Refresh models from configured endpoints", category="Models"
    ),
    CommandOut(
        name="/router",
        description="Explain the smart model routing decision",
        category="Models",
        args="<task>",
    ),
    CommandOut(
        name="/route",
        description="Show the Smart Router's ranked models for a task",
        category="Models",
        args="<task>",
    ),
    CommandOut(
        name="/fallback",
        description="Show provider circuit-breaker / fallback health",
        category="Models",
    ),
    CommandOut(
        name="/compare",
        description="Open Model Hub comparison (Council)",
        category="Models",
    ),
    CommandOut(
        name="/ensemble",
        description="Run a multi-model pipeline (plan → implement → review) on a task",
        category="Models",
        args="<task>",
    ),
    CommandOut(
        name="/council",
        description="Ask several models one question and synthesize a consensus",
        category="Models",
        args="<question>",
    ),
    CommandOut(
        name="/benchmark",
        description="Benchmark a model (measured latency/success)",
        category="Models",
        args="<model-id> [profile]",
    ),
    CommandOut(
        name="/usage", description="Show model usage ledger summary", category="Models"
    ),
    CommandOut(
        name="/cost", description="Show estimated model spend", category="Models"
    ),
    CommandOut(
        name="/budget",
        description="Show or set daily/monthly USD budgets",
        category="Models",
        args="[daily_usd monthly_usd]",
    ),
    CommandOut(name="/quota", description="Show quota/budget status", category="Models"),
    CommandOut(
        name="/integrations",
        description="Show provider and Google account integration status",
        category="Models",
    ),
    CommandOut(
        name="/privacy",
        description="Show routing privacy policies",
        category="Security",
    ),
    CommandOut(name="/skills", description="Browse installed skills", category="Extensions"),
    CommandOut(name="/mcp", description="Open MCP server management", category="Extensions"),
    CommandOut(name="/tools", description="List tools available to agents", category="Extensions"),
    CommandOut(name="/plugins", description="Open plugin management", category="Extensions"),
    CommandOut(
        name="/marketplace", description="Open the extension marketplace", category="Extensions"
    ),
    CommandOut(name="/browser", description="Open browser automation", category="Computer"),
    CommandOut(name="/computer", description="Open Computer Use controls", category="Computer"),
    CommandOut(name="/terminal", description="Open the integrated terminal", category="Computer"),
    CommandOut(name="/files", description="Open the project explorer", category="Computer"),
    CommandOut(
        name="/screenshot",
        description="Capture a desktop screenshot for vision analysis",
        category="Computer",
    ),
    CommandOut(
        name="/memory",
        description="Search persistent project memory",
        category="Memory",
        args="<query>",
    ),
    CommandOut(
        name="/compact", description="Summarize older conversation context", category="Memory"
    ),
    CommandOut(
        name="/context", description="Show context usage for this session", category="Memory"
    ),
    CommandOut(
        name="/checkpoint", description="Save a durable project checkpoint", category="Memory"
    ),
    CommandOut(name="/undo", description="Open Git recovery options", category="Memory"),
    CommandOut(name="/history", description="Show recent conversation history", category="Memory"),
    CommandOut(name="/workflow", description="Open the workflow editor", category="Workflow"),
    CommandOut(
        name="/automate",
        description="Create a workflow from a goal",
        category="Workflow",
        args="<goal>",
        agent_mode=True,
    ),
    CommandOut(name="/schedule", description="Open scheduled workflows", category="Workflow"),
    CommandOut(
        name="/permissions", description="Show current permission policy", category="Security"
    ),
    CommandOut(name="/approve", description="Show pending command approvals", category="Security"),
    CommandOut(name="/audit", description="Open the audit log", category="Security"),
]


def _custom_commands(db: Session) -> list[dict[str, Any]]:
    stored = db.get(AppSetting, "custom_commands")
    if not stored or not isinstance(stored.value, dict):
        return []
    raw = stored.value.get("commands", [])
    if not isinstance(raw, list):
        return []
    # Tolerate malformed/legacy entries instead of 500ing every command.
    return [
        item
        for item in raw
        if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]
    ]


def _render_custom_template(template: str, args: str) -> str:
    # Single-pass substitution so "$10" means the tenth argument, not
    # "$1" followed by a literal "0" (the old sequential replace bug).
    values = args.split()

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in {"ARGUMENTS", "ARGS"}:
            return args
        index = int(key)
        return values[index - 1] if 1 <= index <= len(values) else match.group(0)

    return re.sub(r"\$(ARGUMENTS|ARGS|\d+)", replace, template)


def _save_custom(db: Session, commands: list[dict[str, Any]]) -> None:
    stored = db.get(AppSetting, "custom_commands")
    if stored:
        stored.value = {"commands": commands}
    else:
        db.add(AppSetting(key="custom_commands", value={"commands": commands}))
    db.commit()


def _result(message: str, **extra: Any) -> dict[str, Any]:
    return {"message": message, **extra}


def _project(db: Session, project_id: str | None) -> Project | None:
    return db.get(Project, project_id) if project_id else None


def _session(db: Session, session_id: str | None) -> ChatSession | None:
    if not session_id:
        return None
    return db.scalar(
        select(ChatSession)
        .options(selectinload(ChatSession.messages))
        .where(ChatSession.id == session_id)
    )


@router.get("")
async def list_commands(db: Session = Depends(get_db)):
    custom = [
        CommandOut(
            name=item["name"],
            description=item.get("description", ""),
            category="Custom",
            args=item.get("args", ""),
            agent_mode=bool(item.get("agent_mode")),
        )
        for item in _custom_commands(db)
    ]
    return BUILTIN_COMMANDS + custom


@router.post("/custom", response_model=CommandOut, status_code=201)
async def create_custom_command(payload: dict[str, Any], db: Session = Depends(get_db)):
    name = str(payload.get("name", "")).strip()
    if not name.startswith("/") or len(name) < 2:
        raise HTTPException(400, "Command name must start with '/'")
    template = str(payload.get("template", "")).strip()
    if not template:
        raise HTTPException(400, "A command template is required")
    commands = _custom_commands(db)
    if any(item["name"].lower() == name.lower() for item in commands):
        raise HTTPException(409, "A command with this name already exists")
    command = {
        "name": name,
        "description": str(payload.get("description", "")),
        "template": template,
        "args": str(payload.get("args", "")),
        "model_id": payload.get("model_id"),
        "agent_mode": bool(payload.get("agent_mode", False)),
    }
    commands.append(command)
    _save_custom(db, commands)
    record_audit(db, "command.create", resource=name)
    return CommandOut(
        name=name,
        description=command["description"],
        category="Custom",
        args=command["args"],
        agent_mode=command["agent_mode"],
    )


@router.delete("/custom/{command_name}", status_code=204)
async def delete_custom_command(command_name: str, db: Session = Depends(get_db)):
    normalized = "/" + command_name.lstrip("/")
    commands = _custom_commands(db)
    remaining = [item for item in commands if item["name"].lower() != normalized.lower()]
    if len(remaining) == len(commands):
        raise HTTPException(404, "Command not found")
    _save_custom(db, remaining)


@router.post("/execute")
async def execute_command(payload: CommandExecuteRequest, db: Session = Depends(get_db)):
    raw = payload.command.strip()
    if not raw.startswith("/"):
        raise HTTPException(400, "Commands must start with '/'")
    parts = raw.split(maxsplit=1)
    name = parts[0].lower()
    args = parts[1].strip() if len(parts) > 1 else payload.args.strip()
    project = _project(db, payload.project_id)
    session = _session(db, payload.session_id)

    custom = next((item for item in _custom_commands(db) if item["name"].lower() == name), None)
    if custom:
        rendered = _render_custom_template(str(custom.get("template", "")), args)
        if custom.get("agent_mode"):
            return _result(
                "Custom command prepared.",
                agent_prompt=rendered,
                agent_mode="agent",
                model_id=custom.get("model_id"),
                command=name,
            )
        return _result(rendered, command=name)

    if name == "/help":
        lines = [
            "**NEXUS commands**",
            "",
            "Use `/` in the composer to browse commands with descriptions.",
            "",
            "Shortcuts: `Ctrl/Cmd+K` command palette · `Ctrl/Cmd+Shift+P` projects · `Esc` stop stream",
            "",
        ]
        for command in BUILTIN_COMMANDS:
            suffix = f" {command.args}" if command.args else ""
            lines.append(f"- `{command.name}{suffix}` — {command.description}")
        return _result("\n".join(lines))

    if name == "/status":
        active = list(
            db.scalars(
                select(AgentRun)
                .where(AgentRun.status.in_(["queued", "running", "waiting_approval"]))
                .order_by(AgentRun.created_at.desc())
            )
        )
        models = (
            db.scalar(select(func.count(ModelRecord.id)).where(ModelRecord.available.is_(True)))
            or 0
        )
        providers = (
            db.scalar(select(func.count(ProviderConfig.id)).where(ProviderConfig.enabled.is_(True)))
            or 0
        )
        active_lines = "\n".join(
            f"- `{run.id[:8]}` {run.status} — {run.current_task}" for run in active
        )
        return _result(
            "**NEXUS status**\n\n"
            f"- Project: {project.name if project else 'none selected'}\n"
            f"- Available models: {models}\n"
            f"- Enabled providers: {providers}\n"
            f"- Active runs: {len(active)}\n"
            f"- Command mode: {load_permissions(db).get('command_mode')}\n"
            + (f"\n**Active runs**\n{active_lines}" if active else ""),
            open="agents",
        )

    if name == "/models":
        records = list(
            db.scalars(
                select(ModelRecord)
                .where(ModelRecord.available.is_(True))
                .order_by(ModelRecord.display_name)
            )
        )
        if not records:
            return _result(
                "No models are currently available. Open **Settings → Providers**, connect a provider, then run `/discover`.",
                open="settings",
            )
        return _result(
            "**Available models**\n\n"
            + "\n".join(
                f"- `{record.id}` — {record.display_name} ({'tools' if record.capabilities.get('tools') else 'no tools'})"
                for record in records
            )
        )

    if name == "/model":
        if not session:
            raise HTTPException(400, "A session is required to select a model")
        if not args:
            return _result("Usage: `/model <model-id>`. Use `/models` to list available models.")
        record = db.get(ModelRecord, args)
        if not record or not record.available:
            raise HTTPException(404, "Model is not available. Run /discover first.")
        session.model_id = record.id
        db.commit()
        return _result(f"Session model set to **{record.display_name}**.", model_id=record.id)

    if name == "/providers":
        providers = list(
            db.scalars(select(ProviderConfig).order_by(ProviderConfig.is_local.desc()))
        )
        return _result(
            "**Providers**\n\n"
            + "\n".join(
                f"- {provider.name} (`{provider.kind}`) — {'enabled' if provider.enabled else 'disabled'}"
                for provider in providers
            ),
            open="settings",
        )

    if name == "/discover":
        target = args.split()[0] if args.split() else None
        if target and not db.get(ProviderConfig, target):
            raise HTTPException(404, f"Provider not found: {target}")
        result = await discover_models(db, provider_ids={target} if target else None)
        connected = sum(1 for item in result["providers"] if item["ok"])
        return _result(
            f"Model discovery complete. {connected} provider(s) responded and {len(result['models'])} model(s) are available.",
            open="settings",
            metadata=result,
        )

    if name == "/router":
        try:
            decision = route_model(db, {"prompt": args, "task": "code", "prefer_local": True})
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return _result(
            f"**Smart router** selected `{decision['model'].display_name}` with score {decision['score']}.\n\n"
            + "\n".join(f"- {reason}" for reason in decision["rationale"]),
            metadata={"model_id": decision["model"].id, "rationale": decision["rationale"]},
        )

    if name == "/route":
        from ..services.router import TaskSpec, rank_models

        ranked = rank_models(db, "auto", TaskSpec(need_tools=True, prompt_hint=args))
        if not ranked:
            return _result("No model currently satisfies the routing requirements.", open="hub")
        lines = [
            f"{index}. `{entry['model'].display_name}` (score {entry['score']}) — "
            f"{entry['pricing']['category']}"
            for index, entry in enumerate(ranked[:5], start=1)
        ]
        return _result("**Smart Router ranking** (tools required)\n" + "\n".join(lines), open="hub")

    if name == "/fallback":
        from ..services.fallback import circuit_breakers

        snapshot = circuit_breakers.snapshot()
        if not snapshot:
            return _result("No provider has recorded failures yet; all circuits closed.", open="hub")
        lines = [
            f"- `{provider_id}`: {'OPEN (cooling down)' if state['open'] else 'closed'} "
            f"(failures={state['failures']})"
            for provider_id, state in snapshot.items()
        ]
        return _result("**Fallback / circuit health**\n" + "\n".join(lines), open="hub")

    if name in {"/compare", "/ensemble", "/council"}:
        if name == "/compare":
            return _result("Open **Model Hub → Council** to compare models side by side.", open="hub")
        if not args:
            return _result(f"Usage: `{name} <task-or-question>`")
        from ..services.council import run_council, run_pipeline
        from ..services.router import TaskSpec, rank_models

        if name == "/ensemble":
            steps = [
                {"role": "plan", "instruction": "Plan this task concisely, step by step."},
                {"role": "implement", "instruction": "Implement the plan from the previous step."},
                {"role": "review", "instruction": "Review the previous output for correctness and gaps; give the final corrected version."},
            ]
            outcome = await run_pipeline(db, steps=steps, input_text=args, project_id=project.id if project else None)
            return _result(
                f"**Ensemble pipeline result**\n\n{outcome['final'][:6000]}",
                open="hub",
                metadata={"artifacts": outcome["artifacts"]},
            )
        ranked = rank_models(db, "auto", TaskSpec(need_tools=False))
        model_ids = [entry["model"].id for entry in ranked[:3]]
        if not model_ids:
            return _result("No available models for a council. Run /discover first.", open="hub")
        outcome = await run_council(db, question=args, model_ids=model_ids)
        synthesis = outcome["synthesis"]
        body = synthesis.get("final") or synthesis.get("unavailable_reason") or "No synthesis available."
        return _result(
            f"**Model Council** ({len(outcome['models_used'])} answered)\n\n{body[:6000]}",
            open="hub",
            metadata={"answers": outcome["answers"], "synthesis": synthesis},
        )

    if name == "/benchmark":
        from ..services.benchmarks import run_benchmark

        parts = args.split()
        if not parts:
            return _result("Usage: `/benchmark <model-id> [quick|coding|reasoning|full]`")
        try:
            report = await run_benchmark(db, parts[0], parts[1] if len(parts) > 1 else "quick")
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        lines = [
            f"- {task['task']}: {'pass' if task['passed'] else 'fail'} ({task['latency_ms']} ms)"
            for task in report["tasks"]
        ]
        return _result(
            f"**Benchmark** `{parts[0]}` score {report['score']} "
            f"({report['passed']}/{report['attempted']} passed)\n" + "\n".join(lines),
            open="hub",
        )

    if name in {"/usage", "/cost", "/quota"}:
        from ..services.gateway import summarize_usage
        from ..services.router import load_router_prefs

        summary = summarize_usage(db)
        prefs = load_router_prefs(db)
        body = (
            f"**Usage** — {summary['entries']} attempts, "
            f"{summary['input_tokens']} in / {summary['output_tokens']} out tokens\n"
            f"Estimated spend: ${summary['estimated_spend_usd']:.4f} "
            f"(succeeded calls with unknown cost: {summary['unknown_cost_calls']})\n"
            f"Budgets — daily: {prefs['daily_budget_usd']}, monthly: {prefs['monthly_budget_usd']}"
        )
        return _result(body, open="hub")

    if name == "/budget":
        from ..services.router import load_router_prefs, save_router_prefs

        parts = args.split()
        if parts:
            existing = load_router_prefs(db)
            try:
                daily = float(parts[0]) if parts[0] != "-" else None
                if len(parts) > 1:
                    monthly = float(parts[1]) if parts[1] != "-" else None
                else:
                    monthly = existing["monthly_budget_usd"]
            except ValueError:
                return _result("Usage: `/budget [daily_usd monthly_usd]` (use `-` to clear one)")
            prefs = save_router_prefs(
                db,
                {"provider_priority": existing["provider_priority"], "daily_budget_usd": daily, "monthly_budget_usd": monthly},
            )
        else:
            prefs = load_router_prefs(db)
        return _result(
            f"Budgets — daily: {prefs['daily_budget_usd']}, monthly: {prefs['monthly_budget_usd']} USD",
            open="hub",
        )

    if name == "/integrations":
        from ..services.gmail_integration import gmail_status

        status = gmail_status()
        return _result(
            f"**Integrations**\n- Google account: {status['state']} (Gmail is never scanned; "
            "providers connect only via their own APIs)\n- Providers: see Model Hub → Overview",
            open="hub",
        )

    if name == "/privacy":
        return _result(
            "**Routing privacy policies**: `local_only`, `cloud_allowed`, `local_first`, "
            "`selected_providers`, `no_external`. Enforced by the Smart Router before any "
            "transmission; secret redaction is available per request.",
            open="hub",
        )

    if name == "/agents":
        seed_agents(db)
        agents = list(db.scalars(select(AgentDefinition).order_by(AgentDefinition.name)))
        return _result(
            "**Agent roster**\n\n"
            + "\n".join(f"- **{agent.name}** — {agent.role}" for agent in agents),
            open="agents",
        )

    if name == "/skills":
        skills = scan_skills(project.id if project else None, db)
        return _result(
            "**Skills**\n\n"
            + "\n".join(
                f"- {skill.name} (`{skill.category}`) — {'enabled' if skill.enabled else 'disabled'}"
                for skill in skills
            ),
            open="skills",
        )

    if name == "/mcp":
        stored = db.get(AppSetting, "mcp_servers")
        raw_servers = (
            stored.value.get("servers", [])
            if stored and isinstance(stored.value, dict)
            else []
        )
        servers = raw_servers if isinstance(raw_servers, list) else []
        lines = []
        for server in servers:
            if not isinstance(server, dict):
                continue
            server_args = server.get("args", [])
            argv = [str(server.get("command", ""))] + (
                [str(arg) for arg in server_args] if isinstance(server_args, list) else []
            )
            lines.append(f"- {server.get('name', '?')} — `{' '.join(argv).strip()}`")
        return _result(
            "**MCP servers**\n\n" + ("\n".join(lines) or "No servers configured."), open="settings"
        )

    if name == "/tools":
        return _result(
            "**Agent tools**\n\n"
            + "\n".join(
                f"- `{tool_name}` — {schema['function']['description']}"
                for tool_name, schema in TOOL_SCHEMAS.items()
            )
        )

    if name in {"/plugins", "/marketplace"}:
        return _result(
            "Extension marketplace discovery is not connected in this build. Built-in skills and local skill import are available.",
            open="marketplace",
        )

    if name in {"/browser", "/computer"}:
        return _result(
            "Browser automation and Windows Computer Use are not connected in this build. They are implemented as separately permissioned services in a later phase.",
            open="settings",
        )

    if name == "/screenshot":
        try:
            capture = capture_screen()
        except ScreenshotError as exc:
            return _result(f"Screenshot failed: {exc}")
        return _result(
            f"Screenshot captured: `{capture['path']}` "
            f"({capture['width']}x{capture['height']}, {capture['bytes']} bytes). "
            "Ask the agent to analyze it with `analyze_screenshot`.",
            screenshot=capture,
        )

    if name == "/terminal":
        return _result("Opening the integrated terminal.", open="terminal")
    if name == "/files":
        return _result("Opening the project explorer.", open="files")

    if name == "/memory":
        query = args.lower()
        entries = list(
            db.scalars(
                select(MemoryEntry)
                .where(MemoryEntry.project_id == (project.id if project else None))
                .order_by(MemoryEntry.updated_at.desc())
                .limit(50)
            )
        )
        if query:
            entries = [
                entry
                for entry in entries
                if query in entry.key.lower() or query in entry.content.lower()
            ]
        lines = [f"- `{entry.key}` — {entry.content[:400]}" for entry in entries]
        return _result(
            "**Project memory**\n\n" + ("\n".join(lines) or "No matching memories."), open="memory"
        )

    if name == "/goal":
        if not project:
            raise HTTPException(400, "Select a project before setting a goal")
        if not args:
            raise HTTPException(400, "Describe the goal after /goal")
        db.add(
            MemoryEntry(
                project_id=project.id,
                scope="project",
                key="goal",
                content=args,
                metadata_={"source": "slash-command"},
            )
        )
        db.commit()
        return _result("Project goal saved to persistent memory.", open="memory")

    if name == "/checkpoint":
        if not project:
            raise HTTPException(400, "Select a project before creating a checkpoint")
        summary = args or (session.summary if session else "") or "Manual project checkpoint"
        db.add(
            MemoryEntry(
                project_id=project.id,
                scope="project",
                key=f"checkpoint-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}",
                content=summary,
                metadata_={"source": "manual"},
            )
        )
        db.commit()
        return _result(
            "Checkpoint saved to project memory. File-level recovery is available in the Git panel.",
            open="memory",
        )

    if name == "/context":
        if not session and args.split():
            session = _session(db, args.split()[0])
        if not session:
            raise HTTPException(400, "A session is required")
        estimated = estimate_history_tokens(session_messages(db, session.id))
        budget = history_token_budget()
        try:
            _, model = resolve_model(db, session.model_id)
            budget = history_token_budget(model)
        except LookupError:
            pass
        return _result(
            f"**Context**\n\n- Messages: {len(session.messages)}\n"
            f"- Estimated tokens: {estimated}\n- Budget: {budget} tokens\n"
            f"- Stored summary: {len(session.summary)} characters\n"
            f"- Automatic compaction: {'triggered on the next run' if estimated > budget else 'not needed'}",
            open="memory",
        )

    if name == "/history":
        if not session and args.split():
            session = _session(db, args.split()[0])
        if not session:
            raise HTTPException(400, "A session is required")
        recent = session.messages[-10:]
        return _result(
            "**Recent history**\n\n"
            + "\n".join(f"- **{message.role}**: {message.content[:300]}" for message in recent)
        )

    if name == "/compact":
        if not session and args.split():
            session = _session(db, args.split()[0])
        if not session:
            raise HTTPException(400, "A session is required")
        if len(session.messages) < 6:
            return _result("The session is already compact enough; no summary was needed.")
        try:
            provider, model = resolve_model(db, session.model_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        result = await compact_session(
            db, session, get_adapter(provider), model.name, keep=4
        )
        if not result:
            return _result("The session is already compact enough; no summary was needed.")
        record_audit(
            db,
            "session.compact",
            resource=session.id,
            details={
                "source": "slash-command",
                "removed_messages": result["removed_messages"],
                "removed_tokens": result["removed_tokens"],
            },
        )
        return _result(
            f"Compacted {result['removed_messages']} messages into a "
            f"{len(result['summary'])}-character summary.",
            open="memory",
        )

    if name == "/init":
        if not project:
            raise HTTPException(400, "Select a project before running /init")
        guard = PathGuard(project.path)
        try:
            target = guard.resolve(".nexus/NEXUS.md")
            target.parent.mkdir(parents=True, exist_ok=True)
        except PathGuardError as exc:
            raise HTTPException(400, str(exc)) from exc
        force = "--force" in args
        if target.exists() and not force:
            return _result(
                f"`.nexus/NEXUS.md` already exists for **{project.name}**. NEXUS did not overwrite it. "
                "Run `/init --force` to regenerate it; the existing file is backed up first.",
                open="files",
            )
        if target.exists():
            guard.backup(target)
        goals = list(
            db.scalars(
                select(MemoryEntry)
                .where(MemoryEntry.project_id == project.id, MemoryEntry.key == "goal")
                .order_by(MemoryEntry.updated_at.desc())
            )
        )
        goal_text = goals[0].content if goals else "Describe the project goal here."
        content = f"""# NEXUS Project Instructions

Generated by NEXUS AI on {datetime.now(UTC):%Y-%m-%d}.

## Project

- **Name:** {project.name}
- **Path:** `{project.path}`
- **Description:** {project.description or "No description recorded yet."}

## Objective

{goal_text}

## Working agreements

- Inspect the existing structure before changing files.
- Prefer small, reviewable edits over broad rewrites.
- Never commit secrets, credentials, or generated session data.
- Run the relevant tests or build after each meaningful change.
- Report blockers honestly instead of claiming unverified success.

## Useful commands

- `npm run typecheck` / `npm run build` for TypeScript projects.
- `python -m pytest -q` for Python projects (Windows: `python`, not `python3`).
- `git status` and `git diff` before every commit or checkpoint.

## Project notes

Add architecture decisions, conventions, and known issues below. NEXUS reads this
file when the project is selected.
"""
        target.write_text(content, encoding="utf-8")
        record_audit(db, "project.init", resource=project.id)
        db.commit()
        return _result(
            f"Created `.nexus/NEXUS.md` for **{project.name}**. "
            "Edit it to add architecture decisions and project conventions.",
            open="files",
        )

    if name == "/project":
        if not project:
            return _result("No project is selected. Open **Projects** to add one.", open="projects")
        return _result(
            f"**{project.name}**\n\n- Path: `{project.path}`\n- Description: {project.description or 'none'}",
            open="files",
        )

    if name in {"/sessions", "/resume"}:
        sessions = list(
            db.scalars(select(ChatSession).order_by(ChatSession.updated_at.desc()).limit(20))
        )
        return _result(
            "**Sessions**\n\n"
            + "\n".join(f"- `{item.id[:8]}` {item.title} — {item.status}" for item in sessions),
            open="chat",
        )

    if name == "/tasks":
        runs = list(db.scalars(select(AgentRun).order_by(AgentRun.created_at.desc()).limit(20)))
        return _result(
            "**Agent runs**\n\n"
            + (
                "\n".join(f"- `{run.id[:8]}` {run.status} — {run.goal[:120]}" for run in runs)
                or "No runs yet."
            ),
            open="agents",
        )

    if name == "/permissions":
        return _result(
            "**Permission policy**\n\n"
            + "\n".join(f"- `{key}`: `{value}`" for key, value in load_permissions(db).items()),
            open="settings",
        )

    if name == "/approve":
        approvals = list(
            db.scalars(
                select(ApprovalRequest)
                .where(ApprovalRequest.status == "pending")
                .order_by(ApprovalRequest.created_at.desc())
            )
        )
        lines = [
            f"- `{approval.id[:8]}` {approval.tool_name}: {approval.reason}"
            for approval in approvals
        ]
        return _result(
            "**Pending approvals**\n\n" + ("\n".join(lines) or "No pending approvals."),
            open="agents",
        )

    if name == "/audit":
        events = list(
            db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(30))
        )
        return _result(
            "**Audit log**\n\n"
            + "\n".join(
                f"- {event.created_at:%Y-%m-%d %H:%M} `{event.action}` {event.resource}"
                for event in events
            ),
            open="settings",
        )

    if name == "/undo":
        return _result(
            "File-level undo is available from the Git panel by reviewing a checkpoint or diff before reverting. NEXUS never resets repository history automatically.",
            open="git",
        )

    if name == "/workflow":
        return _result("Opening the workflow workspace.", open="workflows")
    if name == "/schedule":
        return _result(
            "Scheduled workflows require a persistent NEXUS background service and are not enabled in this build.",
            open="workflows",
        )
    if name == "/automate":
        if not args:
            raise HTTPException(400, "Describe the workflow to automate")
        return _result(
            "Workflow goal prepared.", agent_prompt=args, agent_mode="agent", open="workflows"
        )

    agent_commands = {
        "/plan": "Create a detailed, actionable implementation plan for: ",
        "/code": "Implement this change in the active project. Inspect existing code first and verify the result: ",
        "/review": "Review the current project changes. Inspect the diff, identify correctness, security, and maintainability issues, and prioritize findings. Do not edit files.",
        "/debug": "Investigate and fix this problem. Reproduce it before changing code when possible: ",
        "/test": "Run the project's tests, analyze any failures, fix the root cause, and rerun the relevant checks.",
        "/build": "Build the project, analyze any failures, apply a minimal fix, and verify the build.",
        "/refactor": "Refactor this scoped target without changing external behavior. Run focused checks afterward: ",
        "/optimize": "Profile and optimize this scoped target. Establish a baseline and verify the improvement: ",
        "/docs": "Update project documentation to accurately reflect the current implementation. Do not document features that are not implemented.",
        "/delegate": "Delegate this task to the most suitable specialist agent and integrate the result: ",
        "/parallel": "Break this goal into independent tasks that can safely run in parallel, then execute them with coordination: ",
    }
    if name in agent_commands:
        return _result(
            "Command prepared for the agent.",
            agent_prompt=agent_commands[name] + args,
            agent_mode="plan" if name == "/plan" else "agent",
            command=name,
        )
    if name == "/agent":
        if not args:
            return _result("Opening the agent roster.", open="agents")
        return _result("Agent task prepared.", agent_prompt=args, agent_mode="agent", command=name)

    raise HTTPException(404, f"Unknown command: {name}")
