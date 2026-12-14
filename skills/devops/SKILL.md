---
name: DevOps
description: Build, package, and operate applications with reproducible commands and safe infrastructure changes.
category: devops
version: 0.1.0
permissions:
  - filesystem.read
  - filesystem.write
  - terminal.execute
---

# DevOps

## When to use

Use this skill for build pipelines, packaging, containerization, dependency updates, and release preparation.

## Workflow

1. Inspect existing build and CI configuration before adding new tooling.
2. Prefer the project's established package manager and lockfiles.
3. Validate builds in a clean environment when possible.
4. Never print or commit credentials, tokens, or environment secrets.
5. Document the exact build and release commands.

## Rules

- Do not push, publish, or deploy without explicit authorization.
- Treat infrastructure changes as high risk and require review.
