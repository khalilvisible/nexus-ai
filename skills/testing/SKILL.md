---
name: Testing
description: Design and run unit, integration, API, and end-to-end tests, then analyze failures.
category: testing
version: 0.1.0
permissions:
  - filesystem.read
  - terminal.execute
---

# Testing

## When to use

Use this skill when adding tests, diagnosing failures, or establishing verification for a change.

## Workflow

1. Identify the existing test framework and commands.
2. Write the smallest failing test that reproduces the issue when possible.
3. Run focused tests first, then the full relevant suite.
4. Distinguish product defects from flaky or environment-dependent tests.
5. Record exact commands and results in the task report.

## Rules

- Mocks are acceptable for isolation but are not proof that a real integration works.
- Never delete or skip a failing test to make a suite pass without approval.
- Include negative and boundary cases for security-sensitive logic.
