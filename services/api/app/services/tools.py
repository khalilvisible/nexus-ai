from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import settings
from ..models import AgentRun, ApprovalRequest
from .browser import BrowserError, fetch_page, run_browser_steps
from .github import GitHubError, perform_authorized_write, repo_overview, review_pull_request
from .path_guard import PathGuard, detect_language, safe_relative_path
from .permissions import classify_command
from .screenshots import ScreenshotError, capture_screen
from .vision import VisionError, analyze_image


@dataclass
class ToolResult:
    ok: bool
    output: str
    data: dict[str, Any] = field(default_factory=dict)
    requires_approval: bool = False
    approval_id: str | None = None
    tool_call_id: str | None = None


TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "list_directory": {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "List files and directories in the project. Paths are relative to the project root.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative directory path",
                        "default": ".",
                    }
                },
            },
        },
    },
    "read_file": {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file from the project.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    "search_files": {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search project file contents with a regular expression.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer", "default": 50},
                },
                "required": ["query"],
            },
        },
    },
    "write_file": {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or update a UTF-8 text file. Existing files receive a backup.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    "run_command": {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command in the project directory. Unsafe commands require approval.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "timeout": {"type": "integer", "default": 120},
                },
                "required": ["command"],
            },
        },
    },
    "delegate_task": {
        "type": "function",
        "function": {
            "name": "delegate_task",
            "description": (
                "Delegate a self-contained task to a specialist sub-agent and wait for its "
                "result. Use for specialized or parallelizable work while you keep the plan."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_id": {
                        "type": "string",
                        "description": "Specialist id such as coding, research, testing, or reviewer",
                    },
                    "task": {"type": "string", "description": "Complete, self-contained task"},
                },
                "required": ["agent_id", "task"],
            },
        },
    },
    "run_batch": {
        "type": "function",
        "function": {
            "name": "run_batch",
            "description": (
                "Programmatic Tool Calling (PTC): run one TypeScript script that performs "
                "many file and command actions in a single pass. Use the global `nexus` "
                "object with async readFile, writeFile, listDirectory, searchFiles, and "
                "runCommand. Direct filesystem and process access is blocked; every action "
                "is guarded by NEXUS."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "script": {
                        "type": "string",
                        "description": "TypeScript module body that uses globalThis.nexus",
                    },
                    "timeout": {"type": "integer", "default": 120},
                },
                "required": ["script"],
            },
        },
    },
    "git_overview": {
        "type": "function",
        "function": {
            "name": "git_overview",
            "description": (
                "Inspect the project repository: current branch, changed files, branch list, "
                "recent commits, remotes and detected GitHub owner/repo. Read-only."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    "github_pr_review": {
        "type": "function",
        "function": {
            "name": "github_pr_review",
            "description": (
                "Fetch a GitHub pull request by number for this project's origin remote and run a "
                "deterministic code-review analysis (secret patterns in added lines, large changes, "
                "missing test changes). Requires the repo to have a GitHub origin remote; token from "
                "NEXUS_GITHUB_TOKEN/GITHUB_TOKEN when needed."
            ),
            "parameters": {
                "type": "object",
                "properties": {"number": {"type": "integer", "description": "Pull request number"}},
                "required": ["number"],
            },
        },
    },
    "browser_fetch": {
        "type": "function",
        "function": {
            "name": "browser_fetch",
            "description": (
                "Fetch a web page and return its title, readable text and links (no JavaScript "
                "execution). Private/loopback targets are blocked unless allow_local is true and "
                "browser automation is enabled in Settings → Permissions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "http(s) URL to fetch"},
                    "allow_local": {"type": "boolean", "default": False},
                },
                "required": ["url"],
            },
        },
    },
    "browser_run": {
        "type": "function",
        "function": {
            "name": "browser_run",
            "description": (
                "Run autonomous browser steps in headless Chromium: goto, snapshot, click, fill, "
                "press, wait, wait_selector, assert_text, assert_selector, screenshot. Requires "
                "browser automation enabled in Settings → Permissions and Playwright available."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": "Ordered steps, e.g. [{\"action\":\"goto\",\"url\":\"https://example.com\"},{\"action\":\"assert_text\",\"text\":\"Example\"}]",
                    },
                    "allow_local": {"type": "boolean", "default": False},
                },
                "required": ["steps"],
            },
        },
    },
    "github_write": {
        "type": "function",
        "function": {
            "name": "github_write",
            "description": (
                "Perform an authorized GitHub write on this project's origin remote: create_issue, "
                "create_pull_request, or add_comment. Requires 'Allow GitHub writes' in Settings → "
                "Permissions and a token with repo scope; the token is never exposed to the agent."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "operation": {"type": "string", "enum": ["create_issue", "create_pull_request", "add_comment"]},
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                    "head": {"type": "string"},
                    "base": {"type": "string"},
                    "issue_number": {"type": "integer"},
                },
                "required": ["operation"],
            },
        },
    },
    "computer_use": {
        "type": "function",
        "function": {
            "name": "computer_use",
            "description": (
                "Operate the Windows desktop: list_windows, inspect_ui (UI Automation elements), "
                "activate_window, capture, click, move, key_press, hotkey, type_text, launch_app "
                "(allowlisted apps only, and launch_app requires confirmed=true from the user). "
                "Requires computer use enabled in Settings → Permissions and the emergency stop clear."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list_windows", "inspect_ui", "activate_window", "capture", "click", "double_click", "move", "key_press", "hotkey", "type_text", "launch_app"],
                    },
                    "params": {"type": "object", "description": "Action parameters, e.g. {\"title_contains\": \"Notepad\"}, {\"x\": 100, \"y\": 200}, {\"keys\": [\"ctrl\", \"s\"]}"},
                },
                "required": ["action"],
            },
        },
    },
    "screenshot": {
        "type": "function",
        "function": {
            "name": "screenshot",
            "description": (
                "Capture the current desktop screen to a PNG file in the NEXUS screenshots "
                "directory. Use it to verify visual output, error dialogs, or whether a task "
                "actually completed, then inspect the image with analyze_screenshot."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    "analyze_screenshot": {
        "type": "function",
        "function": {
            "name": "analyze_screenshot",
            "description": (
                "Analyze a screenshot from the NEXUS screenshots directory with a "
                "vision-capable model. Ask a precise question, for example: 'Is an error "
                "dialog visible? What text does it contain?' or 'Did the application render "
                "the expected screen?'. The screen image is sent to the configured vision model."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute path returned by the screenshot tool",
                    },
                    "question": {
                        "type": "string",
                        "description": "What to verify or extract from the screenshot",
                    },
                    "model_id": {
                        "type": "string",
                        "description": "Optional vision model id from the model registry",
                    },
                },
                "required": ["path", "question"],
            },
        },
    },
}


def _kill_process_tree(process: asyncio.subprocess.Process) -> None:
    """Terminate a timed-out command and its children, not only the shell."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
                check=False,
            )
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        try:
            process.kill()
        except (ProcessLookupError, OSError):
            return


class ToolExecutor:
    def __init__(
        self,
        root: Path,
        *,
        permissions: dict[str, Any],
        db,
        run: AgentRun,
    ) -> None:
        self.root = root
        self.guard = PathGuard(root)
        self.permissions = permissions
        self.db = db
        self.run = run

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        approved: bool = False,
        interactive: bool = True,
    ) -> ToolResult:
        try:
            if name == "list_directory":
                return self._list_directory(arguments.get("path", "."))
            if name == "read_file":
                return self._read_file(arguments.get("path", ""))
            if name == "search_files":
                return await asyncio.to_thread(
                    self._search_files,
                    arguments.get("query", ""),
                    min(int(arguments.get("max_results", 50)), 200),
                )
            if name == "write_file":
                return await asyncio.to_thread(
                    self._write_file,
                    arguments.get("path", ""),
                    arguments.get("content", ""),
                )
            if name == "run_command":
                return await self._run_command(
                    arguments.get("command", ""),
                    min(int(arguments.get("timeout", 120)), settings.max_command_seconds),
                    approved=approved,
                    interactive=interactive,
                )
            if name == "git_overview":
                try:
                    overview = await repo_overview(self.root)
                except GitHubError as exc:
                    return ToolResult(False, str(exc))
                return ToolResult(True, json.dumps(overview, indent=2)[:20000], overview)
            if name == "github_pr_review":
                try:
                    number = int(arguments.get("number") or 0)
                except (TypeError, ValueError):
                    return ToolResult(False, "github_pr_review requires an integer PR number")
                if number <= 0:
                    return ToolResult(False, "github_pr_review requires a positive PR number")
                try:
                    review = await review_pull_request(self.root, number)
                except GitHubError as exc:
                    return ToolResult(False, str(exc))
                return ToolResult(True, json.dumps(review, indent=2)[:20000], review)
            if name == "browser_fetch":
                allow_local = bool(arguments.get("allow_local"))
                if allow_local and not self.permissions.get("allow_browser"):
                    return ToolResult(
                        False,
                        "Fetching loopback/local targets requires browser automation enabled "
                        "in Settings → Permissions.",
                    )
                try:
                    page = await fetch_page(str(arguments.get("url", "")), allow_local=allow_local)
                except BrowserError as exc:
                    return ToolResult(False, str(exc))
                return ToolResult(True, json.dumps(page, indent=2)[:20000], page)
            if name == "browser_run":
                if not self.permissions.get("allow_browser"):
                    return ToolResult(
                        False,
                        "Browser automation is disabled. Enable it in Settings → Permissions.",
                    )
                try:
                    result = await run_browser_steps(
                        arguments.get("steps"),
                        allow_local=bool(arguments.get("allow_local")),
                    )
                except BrowserError as exc:
                    return ToolResult(False, str(exc))
                return ToolResult(
                    bool(result.get("ok")),
                    json.dumps(result, indent=2)[:20000],
                    result,
                )
            if name == "github_write":
                if not self.permissions.get("allow_github_writes"):
                    return ToolResult(
                        False,
                        "GitHub writes are disabled. Enable 'Allow GitHub writes' in Settings → Permissions.",
                    )
                operation = str(arguments.get("operation") or "")
                fields = {key: value for key, value in arguments.items() if key != "operation" and value is not None}
                try:
                    result = await perform_authorized_write(self.root, operation, fields)
                except GitHubError as exc:
                    return ToolResult(False, str(exc))
                return ToolResult(True, json.dumps(result, indent=2)[:20000], result)
            if name == "computer_use":
                if not self.permissions.get("allow_computer_use"):
                    return ToolResult(
                        False,
                        "Computer use is disabled. Enable it in Settings → Permissions.",
                    )
                from .computer_use import ComputerUseError, perform_action

                action = str(arguments.get("action") or "")
                params = arguments.get("params") if isinstance(arguments.get("params"), dict) else {}
                try:
                    result = await perform_action(self.db, action, params)
                except ComputerUseError as exc:
                    return ToolResult(False, str(exc))
                return ToolResult(True, json.dumps(result, indent=2)[:20000], result)
            if name == "screenshot":
                if not self.permissions.get("allow_screenshots"):
                    return ToolResult(
                        False,
                        "Screenshot capture is disabled. Enable it in Settings → Permissions.",
                    )
                capture = await asyncio.to_thread(capture_screen)
                return ToolResult(
                    True,
                    json.dumps(capture, indent=2),
                    {**capture, "screenshot": True},
                )
            if name == "analyze_screenshot":
                if not self.permissions.get("allow_screenshots"):
                    return ToolResult(
                        False,
                        "Screenshot analysis is disabled. Enable it in Settings → Permissions.",
                    )
                analysis = await analyze_image(
                    self.db,
                    str(arguments.get("path", "")),
                    str(arguments.get("question", "")),
                    model_id=(str(arguments.get("model_id", "")) or None),
                )
                return ToolResult(True, analysis["analysis"], analysis)
        except PermissionError as exc:
            return ToolResult(False, f"Permission denied: {exc}")
        except (ScreenshotError, VisionError) as exc:
            return ToolResult(False, str(exc))
        except Exception as exc:
            return ToolResult(False, f"Tool error: {exc}")
        return ToolResult(False, f"Unknown tool: {name}")

    def _list_directory(self, relative: str) -> ToolResult:
        path = self.guard.validate(relative)
        if not path.exists() or not path.is_dir():
            return ToolResult(False, f"Directory not found: {relative}")
        entries = []
        for child in sorted(
            path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())
        ):
            if child.name in {".git", "node_modules", "__pycache__", ".nexus"}:
                continue
            entries.append(
                {
                    "name": child.name,
                    "path": safe_relative_path(self.root, child),
                    "type": "directory" if child.is_dir() else "file",
                }
            )
        return ToolResult(True, json.dumps(entries[:500], indent=2), {"entries": entries[:500]})

    def _read_file(self, relative: str) -> ToolResult:
        if not relative:
            return ToolResult(False, "A file path is required")
        path = self.guard.validate(relative)
        if not path.is_file():
            return ToolResult(False, f"File not found: {relative}")
        if self.guard.is_protected_read(path):
            return ToolResult(
                False, "This file may contain secrets and cannot be read by the agent"
            )
        if path.stat().st_size > 250_000:
            return ToolResult(False, "File is larger than the 250 KB agent read limit")
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return ToolResult(False, "Binary or non-UTF-8 files cannot be read")
        return ToolResult(
            True,
            content,
            {"path": relative, "language": detect_language(path), "size": len(content.encode())},
        )

    def _write_file(self, relative: str, content: str) -> ToolResult:
        if not self.permissions.get("allow_file_writes", True):
            return ToolResult(False, "File writes are disabled in Settings")
        path = self.guard.validate(relative, write=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        backup = self.guard.backup(path)
        path.write_text(content, encoding="utf-8", newline="\n")
        return ToolResult(
            True,
            f"Wrote {len(content)} characters to {relative}",
            {
                "path": relative,
                "bytes": len(content.encode()),
                "backup": str(backup) if backup else None,
            },
        )

    def _search_files(self, query: str, max_results: int) -> ToolResult:
        if not query:
            return ToolResult(False, "A search query is required")
        try:
            pattern = re.compile(query, re.IGNORECASE)
        except re.error as exc:
            return ToolResult(False, f"Invalid regular expression: {exc}")
        ignore = {".git", "node_modules", "__pycache__", ".nexus", "dist", "build", ".venv"}
        results = []
        for path in self.root.rglob("*"):
            if any(part in ignore for part in path.parts):
                continue
            if not path.is_file() or path.stat().st_size > 1_000_000:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                match = pattern.search(line)
                if match:
                    results.append(
                        {
                            "path": safe_relative_path(self.root, path),
                            "line": number,
                            "column": match.start() + 1,
                            "preview": line.strip()[:240],
                        }
                    )
                    if len(results) >= max_results:
                        return ToolResult(True, json.dumps(results, indent=2), {"results": results})
        return ToolResult(True, json.dumps(results, indent=2), {"results": results})

    async def _run_command(
        self,
        command: str,
        timeout: int,
        *,
        approved: bool = False,
        interactive: bool = True,
    ) -> ToolResult:
        decision = classify_command(command, self.permissions.get("command_mode", "safe"))
        if approved and decision.reason != "Command is blocked by NEXUS safety policy":
            decision = type(decision)(True, False, "Approved by user")
        if not decision.allowed and not decision.requires_approval:
            return ToolResult(False, decision.reason)
        if decision.requires_approval:
            if not interactive:
                return ToolResult(
                    False,
                    "Command requires approval and cannot run inside a batch script. "
                    "Run it with run_command instead.",
                )
            approval = ApprovalRequest(
                run_id=self.run.id,
                tool_name="run_command",
                arguments={"command": command},
                reason=decision.reason,
            )
            self.db.add(approval)
            self.db.commit()
            self.db.refresh(approval)
            return ToolResult(
                False,
                decision.reason,
                {"reason": decision.reason, "approval_id": approval.id},
                requires_approval=True,
                approval_id=approval.id,
            )
        env = os.environ.copy()
        env.pop("NEXUS_API_TOKEN", None)
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                cwd=str(self.root),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                start_new_session=os.name != "nt",
            )
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except TimeoutError:
            _kill_process_tree(process)
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except (TimeoutError, OSError):
                pass
            return ToolResult(False, f"Command timed out after {timeout} seconds")
        output = stdout.decode("utf-8", errors="replace")
        if len(output) > 120_000:
            output = output[:120_000] + "\n[output truncated]"
        return ToolResult(
            process.returncode == 0,
            output or "(no output)",
            {"exit_code": process.returncode, "command": command},
        )
