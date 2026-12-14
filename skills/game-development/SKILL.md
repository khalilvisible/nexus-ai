---
name: Game Development
description: Build and debug games with Godot, Unity, or web engines, including scene structure and playable builds.
category: game-development
version: 0.1.0
permissions:
  - filesystem.read
  - filesystem.write
  - terminal.execute
---

# Game Development

## When to use

Use this skill when creating or modifying a game project, gameplay systems, scenes, assets, or export builds.

## Workflow

1. Detect the engine from project files (`project.godot`, `*.unity`, `package.json`).
2. Inspect existing scenes, scripts, and input mappings before adding systems.
3. Keep gameplay logic separate from presentation code where practical.
4. Add or update automated checks for pure game logic.
5. Run the project or an export build to verify it starts and core interactions work.
6. Record known gameplay limitations honestly.

## Godot notes

- Prefer `.tscn` scenes with scripts attached to nodes.
- Use `godot --headless --path . --quit` to validate project loading when available.
- Export templates must be installed before producing release builds.
