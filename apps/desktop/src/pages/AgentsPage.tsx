import {
  Activity,
  Bot,
  Check,
  CircleDot,
  Clock,
  Cpu,
  RefreshCw,
  Sparkles,
  Square,
  Wrench,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { StatusBadge } from "../components/StatusBadge";
import { useApp } from "../context/AppContext";
import { useApi, usePolling } from "../hooks/useApi";
import { api } from "../lib/api";
import type { Agent, AgentRun, Approval } from "../lib/types";
import { cn, relativeTime, shortId } from "../lib/utils";

export function AgentsPage() {
  const { models, agents, refreshAgents, toast } = useApp();
  const { data: runs } = usePolling<AgentRun[]>(
    "/api/agents/runs?limit=50&include_events=false",
    3000
  );
  const { data: approvals, reload: reloadApprovals } = useApi<Approval[]>("/api/agents/approvals");
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [tab, setTab] = useState<"roster" | "activity">("activity");
  const [assigning, setAssigning] = useState<string | null>(null);
  const pendingApprovals = approvals ?? [];
  const selectedRun = useMemo(
    () => runs?.find((run) => run.id === selectedRunId) ?? runs?.[0] ?? null,
    [runs, selectedRunId]
  );
  const { data: selectedRunDetail } = usePolling<AgentRun>(
    selectedRunId ? `/api/agents/runs/${selectedRunId}` : null,
    3000
  );
  const eventRun = selectedRunDetail ?? selectedRun;

  useEffect(() => {
    if (!selectedRunId && runs?.length) setSelectedRunId(runs[0].id);
  }, [runs, selectedRunId]);

  const cancel = async (run: AgentRun) => {
    try {
      await api(`/api/agents/runs/${run.id}/cancel`, { method: "POST" });
      toast("Cancellation requested", "info");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not cancel run", "error");
    }
  };

  const decide = async (approval: Approval, approved: boolean) => {
    try {
      await api(`/api/agents/approvals/${approval.id}/decision`, {
        method: "POST",
        body: JSON.stringify({ approved, reason: approved ? "Approved from agent monitor" : "Denied from agent monitor" }),
      });
      await reloadApprovals();
      toast(approved ? "Command approved" : "Command denied", approved ? "success" : "info");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not record decision", "error");
    }
  };

  const assignModel = async (agent: Agent, modelId: string) => {
    setAssigning(agent.id);
    try {
      await api(`/api/agents/${agent.id}`, {
        method: "PATCH",
        body: JSON.stringify({ model_id: modelId || null }),
      });
      await refreshAgents();
      toast("Agent model assignment updated", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not update agent", "error");
    } finally {
      setAssigning(null);
    }
  };

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        eyebrow="Orchestration"
        title="Agent Monitor"
        description="Inspect assignments, tool calls, approvals, and verified execution state."
        actions={
          <button type="button" onClick={() => { void refreshAgents(); }} className="btn">
            <RefreshCw size={13} /> Refresh
          </button>
        }
      />
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[330px] shrink-0 flex-col border-r border-[var(--border)] bg-[var(--bg-elevated)]">
          <div className="flex items-center gap-1 border-b border-[var(--border)] p-2">
            {(["roster", "activity"] as const).map((item) => (
              <button
                key={item}
                type="button"
                onClick={() => setTab(item)}
                className={cn("flex flex-1 items-center justify-center gap-1.5 rounded-md py-1.5 text-[10.5px] font-medium capitalize transition", tab === item ? "bg-[var(--panel-strong)] text-[var(--text)]" : "text-[var(--text-faint)] hover:text-[var(--text-soft)]")}
              >
                {item === "roster" ? <Bot size={11} /> : <Activity size={11} />} {item}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-2">
            {tab === "roster" ? (
              <div className="space-y-2">
                {agents.map((agent) => (
                  <div key={agent.id} className="rounded-xl border border-[var(--border)] bg-[var(--panel)] p-3">
                    <div className="flex items-start gap-2.5">
                      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]">
                        <Bot size={14} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[11.5px] font-semibold text-[var(--text)]">{agent.name}</div>
                        <div className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">{agent.role}</div>
                      </div>
                      <span className={cn("h-1.5 w-1.5 rounded-full", agent.enabled ? "bg-emerald-400" : "bg-slate-500")} />
                    </div>
                    <p className="mt-2 line-clamp-2 text-[10px] leading-relaxed text-[var(--text-soft)]">{agent.description}</p>
                    <div className="mt-2 flex flex-wrap gap-1">
                      <span className="chip"><Wrench size={9} /> {agent.tools.length} tools</span>
                      <span className="chip"><Sparkles size={9} /> {agent.skills.length} skills</span>
                    </div>
                    <div className="mt-2.5">
                      <select
                        value={agent.model_id ?? ""}
                        disabled={assigning === agent.id}
                        onChange={(event) => assignModel(agent, event.target.value)}
                        className="input h-7 py-0 text-[9.5px]"
                      >
                        <option value="">Auto route</option>
                        {models.filter((model) => model.available).map((model) => (
                          <option key={model.id} value={model.id}>{model.display_name}</option>
                        ))}
                      </select>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="space-y-1">
                {(runs ?? []).map((run) => (
                  <button
                    key={run.id}
                    type="button"
                    onClick={() => setSelectedRunId(run.id)}
                    className={cn(
                      "w-full rounded-lg border px-2.5 py-2 text-left transition",
                      selectedRun?.id === run.id ? "border-[var(--accent)]/30 bg-[var(--accent-soft)]" : "border-transparent hover:bg-[var(--panel-strong)]"
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-[10.5px] font-medium text-[var(--text-soft)]">{run.goal}</span>
                      <StatusBadge status={run.status} />
                    </div>
                    <div className="mt-1 flex items-center gap-2 font-mono text-[8.5px] text-[var(--text-faint)]">
                      <span>{shortId(run.id)}</span>
                      <span>·</span>
                      <span>{run.agent_id}</span>
                      <span>·</span>
                      <span>{relativeTime(run.created_at)}</span>
                    </div>
                  </button>
                ))}
                {(runs ?? []).length === 0 && (
                  <p className="px-2 py-8 text-center text-[10px] text-[var(--text-faint)]">No agent runs yet.</p>
                )}
              </div>
            )}
          </div>
        </aside>

        <div className="min-w-0 flex-1 overflow-y-auto p-5">
          {pendingApprovals.length > 0 && (
            <section className="mb-4 rounded-xl border border-amber-500/25 bg-amber-500/[0.05] p-3.5">
              <div className="mb-2 flex items-center gap-2 text-[11.5px] font-semibold text-amber-300">
                <CircleDot size={13} /> {pendingApprovals.length} approval{pendingApprovals.length > 1 ? "s" : ""} waiting
              </div>
              <div className="space-y-2">
                {pendingApprovals.map((approval) => (
                  <div key={approval.id} className="flex flex-wrap items-center gap-2 rounded-lg bg-black/15 px-3 py-2">
                    <code className="min-w-0 flex-1 truncate font-mono text-[10px] text-amber-100">
                      {String(approval.arguments.command ?? JSON.stringify(approval.arguments))}
                    </code>
                    <button type="button" onClick={() => decide(approval, true)} className="btn btn-primary h-7 py-0 text-[10px]"><Check size={11} /> Approve</button>
                    <button type="button" onClick={() => decide(approval, false)} className="btn h-7 py-0 text-[10px]"><X size={11} /> Deny</button>
                  </div>
                ))}
              </div>
            </section>
          )}

          {selectedRun ? (
            <div className="space-y-4">
              <section className="panel p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <StatusBadge status={selectedRun.status} />
                      <span className="font-mono text-[9px] text-[var(--text-faint)]">{shortId(selectedRun.id)}</span>
                    </div>
                    <h2 className="mt-2 text-[16px] font-semibold leading-snug text-[var(--text)]">{selectedRun.goal}</h2>
                    <div className="mt-2 flex flex-wrap items-center gap-3 text-[10px] text-[var(--text-faint)]">
                      <span className="flex items-center gap-1"><Bot size={11} /> {selectedRun.agent_id}</span>
                      <span className="flex items-center gap-1"><Cpu size={11} /> {selectedRun.model_id?.split("::").pop() ?? "auto"}</span>
                      <span className="flex items-center gap-1"><Clock size={11} /> {relativeTime(selectedRun.created_at)}</span>
                    </div>
                  </div>
                  {["queued", "running", "waiting_approval"].includes(selectedRun.status) && (
                    <button type="button" onClick={() => cancel(selectedRun)} className="btn btn-danger">
                      <Square size={11} /> Cancel run
                    </button>
                  )}
                </div>
                <div className="mt-4">
                  <div className="mb-1.5 flex items-center justify-between text-[10px] text-[var(--text-faint)]">
                    <span>{selectedRun.current_task || "Waiting to start"}</span>
                    <span className="font-mono">{selectedRun.progress}%</span>
                  </div>
                  <div className="h-1.5 overflow-hidden rounded-full bg-[var(--panel-strong)]">
                    <div className="h-full rounded-full bg-[var(--accent)] transition-all duration-500" style={{ width: `${selectedRun.progress}%` }} />
                  </div>
                </div>
                {selectedRun.error && (
                  <pre className="mt-3 overflow-auto rounded-lg border border-rose-500/20 bg-rose-500/[0.06] p-3 font-mono text-[10px] text-rose-300">{selectedRun.error}</pre>
                )}
              </section>

              <div className="grid gap-4 xl:grid-cols-[1fr_1.4fr]">
                <section className="panel p-4">
                  <div className="label mb-3">Execution metrics</div>
                  <div className="grid grid-cols-2 gap-2">
                    {[
                      ["Iterations", selectedRun.metrics.iterations ?? 0],
                      ["Tool calls", selectedRun.metrics.tool_calls ?? 0],
                      ["Prompt tokens", selectedRun.metrics.prompt_tokens ?? 0],
                      ["Completion", selectedRun.metrics.completion_tokens ?? 0],
                      ["Elapsed", `${Math.round((selectedRun.metrics.elapsed_ms ?? 0) / 1000)}s`],
                      ["Plan steps", selectedRun.plan.length],
                    ].map(([label, value]) => (
                      <div key={String(label)} className="rounded-lg bg-[var(--panel-soft)] p-2.5">
                        <div className="text-[8.5px] uppercase tracking-wider text-[var(--text-faint)]">{label}</div>
                        <div className="mt-1 font-mono text-[13px] text-[var(--text)]">{value}</div>
                      </div>
                    ))}
                  </div>
                </section>
                <section className="panel p-4">
                  <div className="label mb-3">Plan</div>
                  {(selectedRun.plan ?? []).length === 0 ? (
                    <p className="text-[10.5px] text-[var(--text-faint)]">No structured plan was produced for this run.</p>
                  ) : (
                    <div className="space-y-1.5">
                      {selectedRun.plan.map((item, index) => (
                        <div key={`${item.title}-${index}`} className="flex gap-2 text-[10.5px] text-[var(--text-soft)]">
                          <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[var(--accent-soft)] font-mono text-[8px] text-[var(--accent)]">{index + 1}</span>
                          {item.title}
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              </div>

              <section className="panel overflow-hidden">
                <div className="border-b border-[var(--border)] px-4 py-3">
                  <div className="text-[11.5px] font-semibold text-[var(--text)]">Event stream</div>
                  <p className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">Persisted tool calls, messages, and state transitions</p>
                </div>
                <div className="max-h-[340px] overflow-y-auto p-2">
                  {[...(eventRun?.events ?? [])].reverse().map((event) => (
                    <div key={event.id} className="flex gap-2.5 rounded-lg px-2 py-1.5 hover:bg-[var(--panel-soft)]">
                      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--accent)]" />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between">
                          <span className="font-mono text-[9.5px] text-[var(--text-soft)]">{event.type}</span>
                          <span className="text-[8.5px] text-[var(--text-faint)]">{relativeTime(event.created_at)}</span>
                        </div>
                        <pre className="mt-0.5 overflow-hidden text-ellipsis whitespace-nowrap font-mono text-[9px] text-[var(--text-faint)]">
                          {JSON.stringify(event.payload).slice(0, 180)}
                        </pre>
                      </div>
                    </div>
                  ))}
                  {(eventRun?.events ?? []).length === 0 && <p className="py-8 text-center text-[10px] text-[var(--text-faint)]">No events yet.</p>}
                </div>
              </section>
            </div>
          ) : (
            <div className="panel">
              <EmptyState
                icon={Activity}
                title="No agent activity yet"
                description="Start a task in the AI workspace. Every model call, tool execution, and approval will be recorded here."
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
