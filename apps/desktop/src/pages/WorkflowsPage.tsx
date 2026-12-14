import {
  GitBranch,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  Workflow as WorkflowIcon,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { StatusBadge } from "../components/StatusBadge";
import { useApp } from "../context/AppContext";
import { useApi, usePolling } from "../hooks/useApi";
import { api } from "../lib/api";
import type { Workflow, WorkflowEdge, WorkflowNode, WorkflowRun } from "../lib/types";
import { cn, relativeTime, shortId } from "../lib/utils";

interface WorkflowTemplate {
  name: string;
  description: string;
  definition: { nodes: WorkflowNode[]; edges: WorkflowEdge[] };
}

const NODE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "agent", label: "Agent" },
  { value: "command", label: "Terminal" },
  { value: "filesystem", label: "Filesystem" },
  { value: "condition", label: "Condition" },
  { value: "parallel", label: "Parallel" },
  { value: "approval", label: "Human approval" },
  { value: "end", label: "End" },
];

const NODE_LABELS: Record<string, string> = {
  start: "Start",
  end: "End",
  agent: "Agent",
  command: "Terminal",
  filesystem: "Filesystem",
  condition: "Condition",
  parallel: "Parallel",
  approval: "Human approval",
};

function nodeLabel(node: WorkflowNode) {
  return node.name || NODE_LABELS[node.type] || node.type;
}

function layoutGraph(nodes: WorkflowNode[], edges: WorkflowEdge[]) {
  const depth = new Map<string, number>();
  const queue: string[] = [];
  const roots = nodes.filter((node) => !edges.some((edge) => edge.to === node.id));
  (roots.length ? roots : nodes).forEach((node) => {
    depth.set(node.id, 0);
    queue.push(node.id);
  });
  while (queue.length) {
    const id = queue.shift()!;
    const current = depth.get(id) ?? 0;
    for (const edge of edges.filter((item) => item.from === id)) {
      if (!depth.has(edge.to)) {
        depth.set(edge.to, current + 1);
        queue.push(edge.to);
      }
    }
  }
  nodes.forEach((node, index) => {
    if (!depth.has(node.id)) depth.set(node.id, index % 3);
  });
  const rows = new Map<number, number>();
  return nodes.map((node) => {
    const column = depth.get(node.id) ?? 0;
    const row = rows.get(column) ?? 0;
    rows.set(column, row + 1);
    const stored = node.position;
    return {
      node,
      x: stored?.x ?? 32 + column * 236,
      y: stored?.y ?? 32 + row * 108,
      width: 196,
      height: 76,
    };
  });
}

export function WorkflowsPage() {
  const { toast } = useApp();
  const { data: workflows, loading, reload } = useApi<Workflow[]>("/api/workflows");
  const { data: templates } = useApi<WorkflowTemplate[]>("/api/workflows/templates");
  const { data: runs } = usePolling<WorkflowRun[]>("/api/workflows/runs", 3000, true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState<Workflow | null>(null);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [configText, setConfigText] = useState("{}");
  const [busy, setBusy] = useState(false);
  const [newNodeType, setNewNodeType] = useState("agent");
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const workflow = workflows?.find((item) => item.id === selectedId) ?? workflows?.[0] ?? null;
  const workflowId = workflow?.id ?? null;

  useEffect(() => {
    if (!workflow) {
      setDraft(null);
      return;
    }
    setDraft((current) =>
      current && current.id === workflow.id && current.version >= workflow.version
        ? current
        : structuredClone(workflow)
    );
  }, [workflow]);

  useEffect(() => {
    if (!draft) return;
    const node = draft.definition.nodes.find((item) => item.id === selectedNode);
    if (node) setConfigText(JSON.stringify(node.config ?? {}, null, 2));
    else setSelectedNode(null);
  }, [draft, selectedNode]);

  const positions = useMemo(
    () => (draft ? layoutGraph(draft.definition.nodes, draft.definition.edges) : []),
    [draft]
  );

  const updateDraft = (mutate: (value: Workflow) => void) => {
    setDraft((current) => {
      if (!current) return current;
      const next = structuredClone(current);
      mutate(next);
      return next;
    });
  };

  const createFromTemplate = async (template: WorkflowTemplate) => {
    setBusy(true);
    try {
      const created = await api<Workflow>("/api/workflows", {
        method: "POST",
        body: JSON.stringify({
          name: template.name,
          description: template.description,
          definition: template.definition,
        }),
      });
      setSelectedId(created.id);
      await reload();
      toast(`Workflow "${created.name}" created`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not create workflow", "error");
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    if (!draft) return;
    let parsedConfig: Record<string, unknown>;
    try {
      parsedConfig = JSON.parse(configText) as Record<string, unknown>;
    } catch {
      toast("Node config must be valid JSON", "error");
      return;
    }
    const nextDraft = structuredClone(draft);
    if (selectedNode) {
      const node = nextDraft.definition.nodes.find((item) => item.id === selectedNode);
      if (node) node.config = parsedConfig;
    }
    setDraft(nextDraft);
    setBusy(true);
    try {
      const payload = {
        name: nextDraft.name,
        description: nextDraft.description,
        definition: nextDraft.definition,
        enabled: nextDraft.enabled,
      };
      await api(`/api/workflows/${nextDraft.id}`, { method: "PATCH", body: JSON.stringify(payload) });
      await reload();
      toast("Workflow saved", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not save workflow", "error");
    } finally {
      setBusy(false);
    }
  };

  const addNode = () => {
    if (!draft) return;
    const id = `${newNodeType}-${crypto.randomUUID().slice(0, 8)}`;
    const fromId =
      selectedNode ?? draft.definition.nodes.filter((node) => node.type !== "end").at(-1)?.id ?? null;
    updateDraft((value) => {
      const column = value.definition.nodes.length;
      value.definition.nodes.push({
        id,
        type: newNodeType,
        config: {},
        position: { x: 32 + (column % 4) * 236, y: 32 + Math.floor(column / 4) * 108 },
      });
      if (fromId) value.definition.edges.push({ from: fromId, to: id });
    });
    setSelectedNode(id);
    setConfigText("{}");
  };

  const removeNode = (id: string) => {
    updateDraft((value) => {
      value.definition.nodes = value.definition.nodes.filter((node) => node.id !== id);
      value.definition.edges = value.definition.edges.filter(
        (edge) => edge.from !== id && edge.to !== id
      );
    });
    if (selectedNode === id) setSelectedNode(null);
  };

  const runWorkflow = async () => {
    if (!workflowId) return;
    setBusy(true);
    try {
      const run = await api<WorkflowRun>(`/api/workflows/${workflowId}/run`, { method: "POST" });
      setSelectedRunId(run.id);
      toast("Workflow queued", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not start workflow", "error");
    } finally {
      setBusy(false);
    }
  };

  const removeWorkflow = async () => {
    if (!workflowId) return;
    if (!window.confirm("Delete this workflow? Existing runs are kept for audit.")) return;
    setBusy(true);
    try {
      await api(`/api/workflows/${workflowId}`, { method: "DELETE" });
      setSelectedId(null);
      await reload();
      toast("Workflow deleted", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not delete workflow", "error");
    } finally {
      setBusy(false);
    }
  };

  const workflowRuns = useMemo(
    () => (runs ?? []).filter((run) => !workflowId || run.workflow_id === workflowId).slice(0, 12),
    [runs, workflowId]
  );
  const selectedRun = (runs ?? []).find((run) => run.id === selectedRunId) ?? workflowRuns[0] ?? null;

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center text-[12px] text-[var(--text-faint)]">
        <Loader2 size={15} className="mr-2 animate-spin" /> Loading workflows…
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        eyebrow="Automation"
        title="Workflows"
        description="Compose agents, terminal commands, file operations and approvals into resumable, auditable automation."
        actions={
          <>
            <button type="button" onClick={() => void reload()} className="btn">
              <RefreshCw size={13} /> Refresh
            </button>
            <button
              type="button"
              onClick={() => void runWorkflow()}
              disabled={!workflowId || busy}
              className="btn btn-primary"
            >
              <Play size={13} /> Run workflow
            </button>
          </>
        }
      />

      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[252px] shrink-0 flex-col border-r border-[var(--border)] bg-[var(--bg-elevated)]">
          <div className="border-b border-[var(--border)] px-4 py-3">
            <div className="label">Saved workflows</div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-2">
            {(workflows ?? []).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setSelectedId(item.id)}
                className={cn(
                  "mb-1 w-full rounded-lg border border-transparent px-3 py-2.5 text-left transition",
                  item.id === workflowId
                    ? "border-[var(--border)] bg-[var(--panel-soft)]"
                    : "hover:bg-[var(--panel-soft)]"
                )}
              >
                <div className="truncate text-[12px] font-semibold text-[var(--text)]">{item.name}</div>
                <div className="mt-0.5 flex items-center gap-2 text-[10px] text-[var(--text-faint)]">
                  <GitBranch size={10} />
                  {item.definition.nodes.length} nodes · v{item.version}
                </div>
              </button>
            ))}
            {!workflows?.length && (
              <p className="px-2 py-6 text-center text-[11px] leading-relaxed text-[var(--text-faint)]">
                No workflows yet. Create one from a template below.
              </p>
            )}
          </div>
          <div className="border-t border-[var(--border)] p-3">
            <div className="label mb-2 px-1">Templates</div>
            {(templates ?? []).map((template) => (
              <button
                key={template.name}
                type="button"
                disabled={busy}
                onClick={() => void createFromTemplate(template)}
                className="mb-1 flex w-full items-start gap-2 rounded-lg px-2 py-2 text-left transition hover:bg-[var(--panel-soft)]"
              >
                <Plus size={12} className="mt-0.5 shrink-0 text-[var(--accent)]" />
                <span className="min-w-0">
                  <span className="block truncate text-[11.5px] font-medium text-[var(--text-soft)]">
                    {template.name}
                  </span>
                  <span className="mt-0.5 line-clamp-2 block text-[10px] leading-snug text-[var(--text-faint)]">
                    {template.description}
                  </span>
                </span>
              </button>
            ))}
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          {draft ? (
            <>
              <div className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-2.5">
                <input
                  value={draft.name}
                  onChange={(event) =>
                    updateDraft((value) => {
                      value.name = event.target.value;
                    })
                  }
                  className="min-w-0 flex-1 bg-transparent text-[13px] font-semibold text-[var(--text)] outline-none"
                  aria-label="Workflow name"
                />
                <StatusBadge status={draft.enabled ? "idle" : "cancelled"} />
                <button type="button" onClick={() => void save()} disabled={busy} className="btn btn-primary">
                  <Save size={12} /> Save
                </button>
                <button
                  type="button"
                  onClick={() => void removeWorkflow()}
                  disabled={busy}
                  className="btn text-rose-400"
                  aria-label="Delete workflow"
                >
                  <Trash2 size={12} />
                </button>
              </div>

              <div className="flex min-h-0 flex-1">
                <div className="relative min-w-0 flex-1 overflow-auto bg-[var(--bg)] p-2">
                  <div className="relative" style={{ width: 1200, height: 760 }}>
                    <svg className="pointer-events-none absolute inset-0 h-full w-full">
                      {draft.definition.edges.map((edge, index) => {
                        const from = positions.find((item) => item.node.id === edge.from);
                        const to = positions.find((item) => item.node.id === edge.to);
                        if (!from || !to) return null;
                        const x1 = from.x + from.width;
                        const y1 = from.y + from.height / 2;
                        const x2 = to.x;
                        const y2 = to.y + to.height / 2;
                        const mid = (x1 + x2) / 2;
                        return (
                          <g key={`${edge.from}-${edge.to}-${index}`}>
                            <path
                              d={`M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`}
                              fill="none"
                              stroke="var(--border-strong)"
                              strokeWidth={1.5}
                            />
                            <circle cx={x2} cy={y2} r={2.5} fill="var(--accent)" />
                          </g>
                        );
                      })}
                    </svg>
                    {positions.map(({ node, x, y, width, height }) => (
                      <button
                        key={node.id}
                        type="button"
                        onClick={() => setSelectedNode(node.id)}
                        style={{ left: x, top: y, width, height }}
                        className={cn(
                          "absolute flex flex-col justify-center rounded-xl border bg-[var(--panel)] px-3 py-2 text-left shadow-sm transition",
                          selectedNode === node.id
                            ? "border-[var(--accent)] ring-1 ring-[var(--accent)]"
                            : "border-[var(--border)] hover:border-[var(--border-strong)]"
                        )}
                      >
                        <span className="text-[9px] font-semibold uppercase tracking-[0.1em] text-[var(--text-faint)]">
                          {NODE_LABELS[node.type] ?? node.type}
                        </span>
                        <span className="mt-0.5 truncate text-[11.5px] font-medium text-[var(--text)]">
                          {nodeLabel(node)}
                        </span>
                      </button>
                    ))}
                    {!draft.definition.nodes.length && (
                      <div className="flex h-full items-center justify-center">
                        <p className="text-[12px] text-[var(--text-faint)]">
                          Add a node to start building this workflow.
                        </p>
                      </div>
                    )}
                  </div>
                </div>

                <aside className="flex w-[304px] shrink-0 flex-col border-l border-[var(--border)] bg-[var(--bg-elevated)]">
                  <div className="border-b border-[var(--border)] px-4 py-3">
                    <div className="label">Node inspector</div>
                  </div>
                  {selectedNode &&
                  draft.definition.nodes.some((node) => node.id === selectedNode) ? (
                    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
                      <div>
                        <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-faint)]">
                          Type
                        </div>
                        <select
                          value={draft.definition.nodes.find((node) => node.id === selectedNode)?.type}
                          onChange={(event) =>
                            updateDraft((value) => {
                              const node = value.definition.nodes.find((item) => item.id === selectedNode);
                              if (node) node.type = event.target.value;
                            })
                          }
                          className="input"
                        >
                          {Object.entries(NODE_LABELS).map(([value, label]) => (
                            <option key={value} value={value}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-faint)]">
                          Label
                        </div>
                        <input
                          value={draft.definition.nodes.find((node) => node.id === selectedNode)?.name ?? ""}
                          onChange={(event) =>
                            updateDraft((value) => {
                              const node = value.definition.nodes.find((item) => item.id === selectedNode);
                              if (node) node.name = event.target.value;
                            })
                          }
                          className="input"
                          placeholder="Node label"
                        />
                      </div>
                      <div>
                        <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-faint)]">
                          Config (JSON)
                        </div>
                        <textarea
                          value={configText}
                          onChange={(event) => setConfigText(event.target.value)}
                          spellCheck={false}
                          className="input h-40 resize-none font-mono text-[10.5px] leading-relaxed"
                        />
                        <p className="mt-1.5 text-[9.5px] leading-relaxed text-[var(--text-faint)]">
                          Agent nodes use <code>agent_id</code> and <code>prompt</code>. Terminal nodes use{" "}
                          <code>command</code>. Conditions use <code>expression</code>,{" "}
                          <code>true_next</code> and <code>false_next</code>.
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => removeNode(selectedNode)}
                        className="btn w-full text-rose-400"
                      >
                        <Trash2 size={12} /> Remove node
                      </button>
                    </div>
                  ) : (
                    <div className="p-4">
                      <p className="text-[11.5px] leading-relaxed text-[var(--text-faint)]">
                        Select a node to inspect or edit it, then save the workflow definition.
                      </p>
                      <div className="mt-4">
                        <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-faint)]">
                          Add node
                        </div>
                        <div className="flex gap-2">
                          <select
                            value={newNodeType}
                            onChange={(event) => setNewNodeType(event.target.value)}
                            className="input min-w-0 flex-1"
                          >
                            {NODE_OPTIONS.map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                          <button type="button" onClick={addNode} className="btn btn-primary">
                            <Plus size={12} />
                          </button>
                        </div>
                      </div>
                    </div>
                  )}

                  <div className="border-t border-[var(--border)] p-4">
                    <div className="mb-2 flex items-center justify-between">
                      <div className="label">Connections</div>
                      {selectedNode && (
                        <button type="button" onClick={addNode} className="text-[10px] text-[var(--accent)]">
                          + connect
                        </button>
                      )}
                    </div>
                    <div className="max-h-32 space-y-1 overflow-y-auto">
                      {draft.definition.edges.map((edge, index) => (
                        <div
                          key={`${edge.from}-${edge.to}-${index}`}
                          className="flex items-center gap-2 rounded-md bg-[var(--panel-soft)] px-2 py-1.5 font-mono text-[9.5px] text-[var(--text-soft)]"
                        >
                          <span className="truncate">{edge.from}</span>
                          <span className="text-[var(--text-faint)]">→</span>
                          <span className="truncate">{edge.to}</span>
                          <button
                            type="button"
                            onClick={() =>
                              updateDraft((value) => {
                                value.definition.edges.splice(index, 1);
                              })
                            }
                            className="ml-auto shrink-0 text-[var(--text-faint)] hover:text-rose-400"
                            aria-label="Remove connection"
                          >
                            <X size={10} />
                          </button>
                        </div>
                      ))}
                      {!draft.definition.edges.length && (
                        <p className="text-[10px] text-[var(--text-faint)]">No connections yet.</p>
                      )}
                    </div>
                  </div>
                </aside>
              </div>
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center p-6">
              <EmptyState
                icon={WorkflowIcon}
                title="No workflow selected"
                description="Create a workflow from a template, then edit its nodes and run it against the active project."
                action={
                  templates?.[0] ? (
                    <button
                      type="button"
                      onClick={() => void createFromTemplate(templates[0])}
                      className="btn btn-primary"
                    >
                      <Plus size={13} /> Create from template
                    </button>
                  ) : undefined
                }
              />
            </div>
          )}

          <div className="max-h-[220px] shrink-0 overflow-y-auto border-t border-[var(--border)] bg-[var(--bg-elevated)]">
            <div className="flex items-center justify-between px-4 py-2.5">
              <div className="label">Execution history</div>
              <span className="text-[9.5px] text-[var(--text-faint)]">
                {workflow?.name ?? "All workflows"} · auto-refresh
              </span>
            </div>
            <div className="px-2 pb-2">
              {workflowRuns.map((run) => (
                <button
                  key={run.id}
                  type="button"
                  onClick={() => setSelectedRunId(run.id)}
                  className={cn(
                    "mb-0.5 flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-left transition hover:bg-[var(--panel-soft)]",
                    selectedRun?.id === run.id && "bg-[var(--panel-soft)]"
                  )}
                >
                  <StatusBadge status={run.status} />
                  <span className="font-mono text-[10px] text-[var(--text-faint)]">{shortId(run.id)}</span>
                  <span className="truncate text-[11px] text-[var(--text-soft)]">
                    {Object.keys(run.node_states ?? {}).length} nodes
                  </span>
                  <span className="ml-auto text-[10px] text-[var(--text-faint)]">
                    {relativeTime(run.created_at)}
                  </span>
                  {run.error && (
                    <span className="max-w-[240px] truncate text-[10px] text-rose-400">{run.error}</span>
                  )}
                </button>
              ))}
              {!workflowRuns.length && (
                <p className="px-3 py-4 text-[11px] text-[var(--text-faint)]">
                  No executions recorded yet. Run a workflow to see live node states here.
                </p>
              )}
            </div>
            {selectedRun && (
              <div className="border-t border-[var(--border)] px-4 py-3">
                <div className="mb-2 flex items-center gap-2">
                  <span className="font-mono text-[10px] text-[var(--text-faint)]">
                    run {shortId(selectedRun.id)}
                  </span>
                  <StatusBadge status={selectedRun.status} />
                  {selectedRun.error && (
                    <span className="truncate text-[10.5px] text-rose-400">{selectedRun.error}</span>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(selectedRun.node_states ?? {}).map(([nodeId, state]) => (
                    <span
                      key={nodeId}
                      title={state.error ?? ""}
                      className={cn(
                        "rounded-md border px-2 py-1 font-mono text-[9.5px]",
                        state.status === "completed"
                          ? "border-emerald-500/20 bg-emerald-500/10 text-emerald-400"
                          : state.status === "failed"
                            ? "border-rose-500/20 bg-rose-500/10 text-rose-400"
                            : "border-amber-500/20 bg-amber-500/10 text-amber-400"
                      )}
                    >
                      {nodeId}: {state.status}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
