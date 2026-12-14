---
name: Software Development
description: End-to-end guidance for implementing, refactoring, and verifying software changes in an existing repository.
category: software-development
version: 0.1.0
permissions:
  - filesystem.read
  - filesystem.write
  - terminal.execute
---

# Software Development

## When to use

Use this skill for feature work, bug fixes, refactors, and build failures in any software project.

## Workflow

1. Inspect the repository structure, package manifests, and existing documentation.
2. Identify the smallest set of files that must change.
3. Write or update code following the project's existing style.
4. Run focused tests, then the broader test or build command.
5. If a check fails, read the full error, fix the root cause, and rerun it.
6. Summarize changed files, verification performed, and any remaining risks.

## Rules

- Never claim a feature works without running the relevant check.
- Do not reformat unrelated code or rename public APIs without a requirement.
- Preserve user changes and avoid destructive Git operations.
