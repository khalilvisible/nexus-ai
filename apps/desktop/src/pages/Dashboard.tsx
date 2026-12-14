import {
  Activity,
  ArrowRight,
  Bot,
  Boxes,
  Cpu,
  FolderGit2,
  FolderPlus,
  Gauge,
  HardDrive,
  MemoryStick,
  MessageSquare,
  Plus,
  RefreshCw,
  Sparkles,
  TerminalSquare,
  Zap,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useApp } from "../context/AppContext";
import { usePolling } from "../hooks/useApi";
import type { DashboardData, SystemInfo } from "../lib/types";
import { cn, relativeTime } from "../lib/utils";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { StatusBadge } from "../components/StatusBadge";

function ResourceBar({
  label,
  value,
  detail,
  icon: Icon,
  tone = "accent",
}: {
  label: string;
  value: number;
  detail: string;
  icon: typeof Cpu;
  tone?: "accent" | "amber" | "sky";
}) {
  return (
    <div>
      <div className="mb-2 flex items-center justify-between">
        <span className="flex items-center gap-2 text-[11px] text-[var(--text-soft)]">
          <Icon size={13} className="text-[var(--text-faint)]" />
          {label}
        </span>
        <span className="font-mono text-[10.5px] text-[var(--text-faint)]">{detail}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-[var(--panel-strong)]">
        <div
          className={cn(
            "h-full rounded-full transition-all duration-700",
            tone === "accent" && "bg-[var(--accent)]",
            tone === "amber" && "bg-amber-400",
            tone === "sky" && "bg-sky-400"
          )}
          style={{ width: `${Math.min(100, Math.max(2, value))}%` }}
        />
      </div>
    </div>
  );
}

export function Dashboard() {
  const navigate = useNavigate();
  const { activeProject, models, agents, events } = useApp();
  const { data: dashboard } = usePolling<DashboardData>("/api/dashboard", 15000);
  const { data: system } = usePolling<SystemInfo>("/api/system", 20000);
  const availableModels = dashboard?.models ?? models.filter((model) => model.available);
  const activeRuns = dashboard?.active_runs ?? [];

  return (
    <div className="h-full overflow-y-auto">
      <PageHeader
        eyebrow="Command center"
        title="Good afternoon. Your workspace is live."
        description="Monitor active work, local compute, and the models available to NEXUS."
        actions={
          <>
            <button type="button" onClick={() => navigate("/projects")} className="btn">
              <FolderPlus size={14} /> Add project
            </button>
            <button type="button" onClick={() => navigate("/chat")} className="btn btn-primary">
              <Plus size={14} /> New session
            </button>
          </>
        }
      />

      <div className="space-y-5 p-6">
        <section className="relative overflow-hidden rounded-2xl border border-[var(--border)] bg-[linear-gradient(120deg,var(--panel),color-mix(in_srgb,var(--accent)_7%,var(--panel)))] p-5 shadow-panel">
          <div className="absolute -right-16 -top-24 h-56 w-56 rounded-full bg-[var(--accent)] opacity-[0.06] blur-3xl" />
          <div className="relative flex flex-wrap items-start justify-between gap-5">
            <div className="min-w-0">
              <div className="label mb-2 text-[var(--accent)]">Active workspace</div>
              {activeProject ? (
                <>
                  <h2 className="text-[20px] font-semibold tracking-[-0.02em] text-[var(--text)]">
                    {activeProject.name}
                  </h2>
                  <p className="mt-1 max-w-xl truncate font-mono text-[10.5px] text-[var(--text-faint)]" title={activeProject.path}>
                    {activeProject.path}
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    <span className="chip">
                      <Boxes size={11} /> {dashboard?.counts.projects ?? 0} projects
                    </span>
                    <span className="chip">
                      <Sparkles size={11} /> {availableModels.length} live models
                    </span>
                    <span className="chip">
                      <Bot size={11} /> {agents.length} agents ready
                    </span>
                  </div>
                </>
              ) : (
                <>
                  <h2 className="text-[20px] font-semibold tracking-[-0.02em] text-[var(--text)]">
                    Add a project to begin
                  </h2>
                  <p className="mt-1 max-w-xl text-[12.5px] leading-relaxed text-[var(--text-soft)]">
                    NEXUS works directly inside your local folders. Add a project to give the agent a guarded workspace.
                  </p>
                  <button type="button" onClick={() => navigate("/projects")} className="btn btn-primary mt-4">
                    <FolderPlus size={14} /> Add project
                  </button>
                </>
              )}
            </div>
            {activeProject && (
              <div className="flex items-center gap-2">
                <button type="button" onClick={() => navigate("/files")} className="btn">
                  <FolderGit2 size={14} /> Open files
                </button>
                <button type="button" onClick={() => navigate("/chat")} className="btn btn-primary">
                  <MessageSquare size={14} /> Continue
                  <ArrowRight size={13} />
                </button>
              </div>
            )}
          </div>
        </section>

        <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[
            { label: "Active agents", value: activeRuns.length, detail: `${dashboard?.counts.sessions ?? 0} sessions`, icon: Bot, action: "/agents" },
            { label: "Live models", value: availableModels.length, detail: `${dashboard?.counts.providers ?? 0} providers`, icon: Sparkles, action: "/settings" },
            { label: "Workflows", value: dashboard?.counts.workflows ?? 0, detail: "automation graph", icon: Activity, action: "/workflows" },
            { label: "Memory entries", value: dashboard?.counts.memories ?? 0, detail: "project context", icon: MemoryStick, action: "/skills" },
          ].map(({ label, value, detail, icon: Icon, action }) => (
            <button
              key={label}
              type="button"
              onClick={() => navigate(action)}
              className="panel group flex items-center gap-3 p-4 text-left transition hover:border-[var(--border-strong)]"
            >
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--panel-soft)] text-[var(--accent)]">
                <Icon size={16} />
              </div>
              <div className="min-w-0">
                <div className="text-[19px] font-semibold leading-none tracking-[-0.02em] text-[var(--text)]">{value}</div>
                <div className="mt-1.5 text-[10.5px] text-[var(--text-faint)]">{label} · {detail}</div>
              </div>
            </button>
          ))}
        </section>

        <div className="grid gap-5 xl:grid-cols-[1.55fr_1fr]">
          <section className="panel overflow-hidden">
            <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
              <div>
                <h3 className="text-[12.5px] font-semibold text-[var(--text)]">Active work</h3>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Live agent execution and approvals</p>
              </div>
              <button type="button" onClick={() => navigate("/agents")} className="btn btn-ghost px-2 py-1 text-[10.5px]">
                View all <ArrowRight size={12} />
              </button>
            </div>
            {activeRuns.length === 0 ? (
              <EmptyState
                icon={Bot}
                title="No agents are running"
                description="Start a session and NEXUS will show each tool call, approval, and verification step here."
                action={<button type="button" onClick={() => navigate("/chat")} className="btn btn-primary"><Plus size={13} /> Start a task</button>}
              />
            ) : (
              <div className="divide-y divide-[var(--border)]">
                {activeRuns.map((run) => (
                  <button
                    key={run.id}
                    type="button"
                    onClick={() => navigate("/agents")}
                    className="flex w-full items-center gap-3 px-4 py-3 text-left transition hover:bg-[var(--panel-soft)]"
                  >
                    <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]">
                      <Bot size={14} />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[11.5px] font-medium text-[var(--text)]">{run.goal}</div>
                      <div className="mt-0.5 truncate text-[10px] text-[var(--text-faint)]">{run.current_task}</div>
                    </div>
                    <StatusBadge status={run.status} />
                  </button>
                ))}
              </div>
            )}
          </section>

          <section className="panel p-4">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h3 className="text-[12.5px] font-semibold text-[var(--text)]">System resources</h3>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">{system?.os ?? "Detecting host"}</p>
              </div>
              <Gauge size={15} className="text-[var(--text-faint)]" />
            </div>
            <div className="space-y-4">
              <ResourceBar label="CPU" value={system?.cpu_percent ?? 0} detail={`${system?.cpu.threads ?? "—"} threads`} icon={Cpu} />
              <ResourceBar label="Memory" value={system?.memory.percent ?? 0} detail={`${system?.memory.available_gb ?? "—"} GB free`} icon={MemoryStick} tone="sky" />
              <ResourceBar
                label="VRAM"
                value={system?.gpu.vram_total_mb ? ((system.gpu.vram_used_mb ?? 0) / system.gpu.vram_total_mb) * 100 : 0}
                detail={system?.gpu.available ? `${system.gpu.vram_used_mb ?? 0} / ${system.gpu.vram_total_mb ?? 0} MB` : "No NVIDIA GPU"}
                icon={Zap}
                tone="amber"
              />
              <ResourceBar label="Disk" value={system?.disk.percent ?? 0} detail={`${system?.disk.free_gb ?? "—"} GB free`} icon={HardDrive} />
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2">
              <div className="rounded-lg bg-[var(--panel-soft)] p-2.5">
                <div className="text-[9px] uppercase tracking-wider text-[var(--text-faint)]">GPU</div>
                <div className="mt-1 truncate text-[10.5px] text-[var(--text-soft)]">
                  {system?.gpu.name ?? "Not detected"}
                </div>
              </div>
              <div className="rounded-lg bg-[var(--panel-soft)] p-2.5">
                <div className="text-[9px] uppercase tracking-wider text-[var(--text-faint)]">Tools</div>
                <div className="mt-1 truncate text-[10.5px] text-[var(--text-soft)]">
                  {system ? Object.values(system.tools).filter(Boolean).length : 0} available
                </div>
              </div>
            </div>
          </section>
        </div>

        <div className="grid gap-5 xl:grid-cols-[1.2fr_1fr]">
          <section className="panel overflow-hidden">
            <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
              <div>
                <h3 className="text-[12.5px] font-semibold text-[var(--text)]">Recent projects</h3>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Local workspaces registered with NEXUS</p>
              </div>
              <FolderGit2 size={15} className="text-[var(--text-faint)]" />
            </div>
            <div className="divide-y divide-[var(--border)]">
              {(dashboard?.projects ?? []).map((project) => (
                <button
                  key={project.id}
                  type="button"
                  onClick={() => navigate("/chat")}
                  className="flex w-full items-center gap-3 px-4 py-3 text-left transition hover:bg-[var(--panel-soft)]"
                >
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--panel-strong)] text-[var(--text-faint)]">
                    <FolderGit2 size={14} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[11.5px] font-medium text-[var(--text)]">{project.name}</div>
                    <div className="truncate font-mono text-[9.5px] text-[var(--text-faint)]">{project.path}</div>
                  </div>
                  <span className="text-[10px] text-[var(--text-faint)]">{relativeTime(project.updated_at)}</span>
                </button>
              ))}
              {(dashboard?.projects.length ?? 0) === 0 && (
                <EmptyState
                  icon={FolderGit2}
                  title="No projects yet"
                  description="Register a local folder to start working with the autonomous coding agent."
                  action={<button type="button" onClick={() => navigate("/projects")} className="btn"><FolderPlus size={13} /> Add project</button>}
                />
              )}
            </div>
          </section>

          <section className="panel overflow-hidden">
            <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
              <div>
                <h3 className="text-[12.5px] font-semibold text-[var(--text)]">Activity</h3>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Actual execution events</p>
              </div>
              <Activity size={15} className="text-[var(--text-faint)]" />
            </div>
            <div className="max-h-[280px] overflow-y-auto p-3">
              {(dashboard?.recent_activity ?? events).slice(0, 12).map((event) => (
                <div key={event.id} className="flex gap-2.5 px-1 py-1.5">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--accent)]" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[9.5px] text-[var(--text-faint)]">{event.type}</span>
                      <span className="text-[9px] text-[var(--text-faint)]">{relativeTime(event.created_at)}</span>
                    </div>
                    <div className="mt-0.5 line-clamp-2 text-[10.5px] leading-relaxed text-[var(--text-soft)]">
                      {String(event.payload.message ?? event.payload.tool ?? event.payload.content ?? event.run_id).slice(0, 180)}
                    </div>
                  </div>
                </div>
              ))}
              {(dashboard?.recent_activity.length ?? 0) === 0 && (
                <p className="px-1 py-8 text-center text-[11px] text-[var(--text-faint)]">No execution events yet.</p>
              )}
            </div>
          </section>
        </div>

        <section className="panel p-4">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h3 className="text-[12.5px] font-semibold text-[var(--text)]">Quick actions</h3>
              <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Jump into the next step</p>
            </div>
            <RefreshCw size={14} className="text-[var(--text-faint)]" />
          </div>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            {[
              { label: "Chat with NEXUS", icon: MessageSquare, to: "/chat" },
              { label: "Open terminal", icon: TerminalSquare, to: "/terminal" },
              { label: "Configure providers", icon: Sparkles, to: "/settings" },
              { label: "Build a workflow", icon: Activity, to: "/workflows" },
            ].map(({ label, icon: Icon, to }) => (
              <button key={label} type="button" onClick={() => navigate(to)} className="flex items-center gap-2.5 rounded-xl border border-[var(--border)] bg-[var(--panel-soft)] p-3 text-left transition hover:border-[var(--border-strong)] hover:bg-[var(--panel-strong)]">
                <Icon size={14} className="text-[var(--accent)]" />
                <span className="text-[11px] font-medium text-[var(--text-soft)]">{label}</span>
              </button>
            ))}
          </div>
          <div className="mt-3 flex items-center gap-2 text-[9.5px] text-[var(--text-faint)]">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            Data directory: <span className="truncate font-mono">{system?.python ? "connected" : "connecting"}</span>
          </div>
        </section>
      </div>
    </div>
  );
}
