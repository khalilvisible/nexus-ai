---
name: Windows Automation
description: Guidance for safe PowerShell, process, and desktop automation on Windows with explicit permissions.
category: windows-automation
version: 0.1.0
permissions:
  - terminal.execute
  - computer.use
---

# Windows Automation

## When to use

Use this skill for PowerShell tasks, installed-tool detection, and permitted desktop interactions.

## Workflow

1. Detect available shells and tools before invoking them.
2. Prefer non-interactive commands with explicit working directories.
3. Capture exit codes and output; verify the expected result after each action.
4. Request confirmation before launching GUI applications or sending input.

## Rules

- Never bypass UAC, authentication, licensing, or security controls.
- Do not store credentials in scripts, logs, or memory records.
- Stop immediately if an action affects unrelated applications or protected data.
