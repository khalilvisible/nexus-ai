# Contributing to NEXUS AI

Thank you for helping build NEXUS AI. The project values working, verified functionality over broad but unfinished features.

## Development setup

```bash
python -m pip install -e "services/api[dev]"
npm install
npm run dev:web
```

Use Node.js 20.19+ (the repository pins 22 in `.nvmrc`) and Python 3.11+.

## Before submitting

1. Run `npm run typecheck`.
2. Run `npm run test:ui`.
3. Run `cd services/api && ruff check app tests && python -m pytest -q` (use `python` on Windows too — `python3` is not created by the Windows installer).
4. Run `npm run build` if you changed renderer code.
5. Update the relevant documentation:
   - `IMPLEMENTATION_STATUS.md` for feature status
   - `TASKS.md` for work items
   - `CHANGELOG.md` for user-visible changes
   - `TEST_REPORT.md` when verification results change

## Code style

- TypeScript: strict mode, no unused locals or parameters, functional React components, Tailwind utility classes with CSS variables.
- Python: Ruff with `E`, `F`, `I`, `B`, `UP` rules, 100-character lines, type hints on public functions.
- Keep modules independent: provider adapters implement the shared interface; tools live behind `ToolExecutor`; workflow nodes live in `WorkflowManager`.
- Do not add placeholder features that appear functional. Mark unfinished work as pending in `TASKS.md`.

## Security rules

- Never log or return API keys, session tokens, or environment secrets.
- Validate every renderer-to-main IPC message and every file path.
- Require approval for commands outside the safe list.
- Do not weaken Electron security settings (`contextIsolation`, `sandbox`, `nodeIntegration`).
- Add tests for permission, path, or credential changes.

## Commit and pull request guidance

- Keep commits focused and describe the user-visible outcome.
- Include the exact verification commands and results in the pull request.
- Do not commit `node_modules`, build output, databases, logs, or secrets.
- Open an issue first for large architectural changes.

## License

By contributing, you agree that your contributions are licensed under the Apache-2.0 License.
