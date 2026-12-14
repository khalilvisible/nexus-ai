---
name: Documentation
description: Write accurate README, architecture, API, and changelog documentation from the real implementation.
category: documentation
version: 0.1.0
permissions:
  - filesystem.read
  - filesystem.write
---

# Documentation

## When to use

Use this skill when creating or updating project documentation.

## Workflow

1. Read the code and configuration the documentation must describe.
2. Verify commands actually exist in package manifests or scripts.
3. Document setup, usage, architecture, and known limitations.
4. Mark unimplemented or planned features explicitly.

## Rules

- Never document a feature as complete when it is mocked, partial, or untested.
- Keep README quick-start instructions copy-pasteable.
