# NEXUS AI — Development Roadmap

Status legend: ✅ complete and tested · 🟡 partial · ⬜ not started · ⛔ blocked

## Phase 1 — Foundation ✅

- ✅ Electron + React + TypeScript + Tailwind desktop shell
- ✅ FastAPI runtime with SQLite, SQLAlchemy, Pydantic
- ✅ Secure Electron architecture and restricted IPC
- ✅ Settings, navigation, logging, audit events
- ✅ Application data directory outside install path
- ✅ Electron Builder NSIS configuration

**Acceptance:** application builds, API and renderer communicate, foundational modules covered by tests.

## Phase 2 — Multi-LLM ✅ (Ollama verified; cloud pending)

- ✅ Provider adapter interface
- ✅ Ollama adapter
- ✅ OpenAI-compatible adapter (LM Studio, llama.cpp, LocalAI, cloud services)
- ✅ Gemini adapter
- ✅ Live model discovery and registry
- ✅ Streaming chat endpoint
- ✅ Model selector and connection diagnostics
- ✅ Smart model router
- ✅ Live Ollama integration tests (discovery, chat, streaming, agent tool call)
- 🟡 Live cloud provider tests — no credentials available in the build environment

**Acceptance:** provider architecture, discovery, streaming, and routing are implemented and tested with fake adapters plus a real Ollama endpoint. At least one real cloud provider still needs credential-backed validation.

## Phase 3 — Autonomous Coding Agent ✅

- ✅ Persisted agent runs and events
- ✅ Tool-calling loop with iteration/time limits
- ✅ File read/write/search/list tools with backups and path guards
- ✅ Command execution with safe-list and approvals
- ✅ Cancellation and resumable approvals
- ✅ Project explorer and file editing
- ✅ Integrated terminal
- ✅ Session history and context summary
- ✅ Slash command registry and custom commands
- ✅ Long-session automatic compaction — persisted summaries, budget-aware trimming, and manual `/compact`

**Acceptance:** the agent can complete a small real task through tools and verify the result; covered by integration tests.

## Phase 4 — Developer Environment 🟡

- ✅ Local Git status/diff/log
- ✅ File backups and checkpoints
- ✅ Test/build commands through the agent
- 🟡 GitHub API (clone, push/pull, issues, PRs, releases, CI status)
- ⬜ Worktree isolation and automatic rollback

**Acceptance:** local Git recovery works; GitHub integration is not yet available.

## Phase 5 — Skills, MCP and Tools 🟡

- ✅ `SKILL.md` loader, enable/disable, local import
- ✅ Bundled skills (software development, game development, testing, DevOps, documentation, Windows automation)
- ✅ MCP stdio manager with connection testing and discovery
- ✅ Tool registry and permission classification
- ⬜ Marketplace discovery and installation from GitHub
- ⬜ Remote MCP transport

**Acceptance:** real local skills and stdio MCP servers can be used; marketplace remains pending.

## Phase 6 — Computer Use and Browser ⬜

- ⬜ Playwright browser automation
- ⬜ Browser profiles and session isolation
- ⬜ Windows UI Automation / accessibility tree access
- ⬜ Screen observation and action verification
- ⬜ Computer Use allowlists and emergency stop
- ⬜ Screenshot analysis with a vision model

**Acceptance:** a permitted desktop task can be performed and verified. Not started.

## Phase 7 — Multi-Agent System 🟡

- ✅ 12 specialist agent definitions with roles, prompts, tools, skills
- ✅ Agent assignment and delegation commands
- ✅ Agent monitor with run inspection, cancel, and approvals
- 🟡 Dependency-aware task graph and parallel execution
- ⬜ Worktree isolation and conflict resolution
- ⬜ Agent-to-agent messaging with loop limits

**Acceptance:** specialist agents can be selected and run; coordinated parallel development is not yet implemented.

## Phase 8 — Workflow Engine 🟡

- ✅ Persisted workflow CRUD
- ✅ Execution engine with agent, command, filesystem, condition, parallel, and approval nodes
- ✅ Human approval pause/resume
- ✅ Run history and node states
- ✅ Node-based editor (read/edit graph, add/connect nodes, JSON config, save, run)
- ⬜ Drag-and-drop canvas positioning
- ⬜ Scheduled and event-triggered workflows
- ⬜ Loop nodes with bounded iteration

**Acceptance:** a saved workflow executes and resumes; scheduled/event triggers pending.

## Phase 9 — Memory and Intelligence 🟡

- ✅ Project/session/global memory records
- ✅ Session persistence and restoration
- ✅ Manual checkpoints and summaries
- ✅ Project instructions via `/init`
- 🟡 Project Brain semantic indexing
- ⬜ Self-improvement recommendations
- ⬜ Automatic documentation generation
- ✅ Hardware detection and resource display (CPU, RAM, disk, GPU where available)

**Acceptance:** previous projects can be reopened with memory; semantic project brain pending.

## Phase 10 — Finalization ⬜

- ✅ Backend unit/integration tests
- ✅ Frontend typecheck, build, and utility tests
- ✅ Security controls and audit logging
- 🟡 Windows installer (PyInstaller backend bundled; clean-machine execution pending)
- ✅ End-to-end UI tests (9 Playwright tests pass locally, including Game Studio, screenshot permissions, and a console-error audit; CI job added, CI run pending)
- ⬜ Performance profiling on target hardware
- ⬜ Public security review
- ⬜ GitHub release preparation

**Acceptance:** an installable, documented Windows release with bundled runtime and verified end-to-end flows. Not complete.

## Phase 11 — Orchestration, PTC et assistant quotidien 🟡

- ✅ Architecte intégré : l'orchestrateur raisonne, conçoit, débogue et garde la vue d'ensemble
- ✅ Sous-agents : délégation `delegate_task` avec limites de profondeur et de volume
- ✅ Mode PTC : un seul script TypeScript exécute plusieurs actions via un pont d'outils gardé
- ✅ Modèles locaux et cloud sans verrouillage (Ollama, DeepSeek, OpenAI-compatible, Gemini)
- 🟡 Arbres de tâches et rapports de progression en arrière-plan (arbre des runs disponible ; graphe de dépendances à venir)
- ⬜ Aperçus de documents et de tableaux
- ⬜ Pont Telegram pour piloter NEXUS depuis un téléphone
- ⬜ Computer Use natif (souris, fenêtres, vérification visuelle) — voir Phase 6

**Acceptance:** l'orchestrateur décompose une tâche, délègue à des sous-agents, exécute les actions groupées et rapporte une chronologie claire.
