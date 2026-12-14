import {
  Activity,
  Bot,
  GitBranch,
  Globe,
  Loader2,
  Maximize2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../context/AppContext";
import { useApi } from "../hooks/useApi";
import { api } from "../lib/api";

interface RepoOverview {
  path: string;
  branch: string | null;
  clean: boolean;
  changed_count: number;
  branches: string[];
  recent_commits: { hash: string; subject: string }[];
  github: { owner: string; repo: string; url: string } | null;
}

interface Worktree {
  path: string;
  branch: string | null;
  head: string | null;
}

interface PullRequest {
  number: number;
  title: string;
  author: string | null;
  draft: boolean | null;
  head_ref: string | null;
  base_ref: string | null;
  url: string | null;
}

interface ReviewFinding {
  severity: string;
  file: string | null;
  message: string;
}

interface PrReview {
  title: string | null;
  state: string | null;
  url: string | null;
  review: {
    files_changed: number;
    additions: number;
    deletions: number;
    findings: ReviewFinding[];
  };
}

interface FetchedPage {
  url: string;
  status: number;
  title: string | null;
  text: string;
  links: { href: string; text: string }[];
}

interface BrowserStepResult {
  step: number;
  action: string;
  ok: boolean;
  error?: string;
  title?: string | null;
  url?: string;
}

interface Mission {
  kind: string;
  id: string;
  name?: string | null;
  status: string;
  current_task: { task_id: string; status: string; agent_id: string | null } | null;
  owner_agent: string | null;
  model_id: string | null;
  progress: { completed: number; total: number | null };
  retries: number;
  errors: { task_id: string | null; error: string | null }[];
  checkpoints: number;
  token_usage: { total_tokens: number; tool_calls: number };
  estimated_cost_usd: number | null;
  created_at: string | null;
}

interface MultiAgentRun {
  id: string;
  status: string;
  levels: string[][];
  tasks: Record<string, { id: string; status: string; error: string | null }>;
  synthesis: unknown;
  error: string | null;
}

const DEFAULT_TASKS = JSON.stringify(
  [
    { id: "research", kind: "agent", agent_id: "research", prompt: "Summarize what this project does and its main entry points.", depends_on: [] },
    { id: "review", kind: "agent", agent_id: "reviewer", prompt: "Review the repository state (git_overview) and list risks.", depends_on: [] },
    { id: "integrate", kind: "agent", agent_id: "orchestrator", prompt: "Combine the research and review results into a short status brief.", depends_on: ["research", "review"] },
  ],
  null,
  2,
);

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

export function IntelligencePage() {
  const { activeProject, toast } = useApp();
  const projectId = activeProject?.id ?? null;

  const overviewPath = projectId ? `/api/github/projects/${projectId}/overview` : null;
  const worktreesPath = projectId ? `/api/github/projects/${projectId}/worktrees` : null;
  const pullsPath = projectId ? `/api/github/projects/${projectId}/pulls?state=open` : null;
  const { data: overview, error: overviewError, reload: reloadOverview } = useApi<RepoOverview>(overviewPath);
  const { data: worktrees, reload: reloadWorktrees } = useApi<{ worktrees: Worktree[] }>(worktreesPath);
  const { data: pulls, reload: reloadPulls } = useApi<{ pull_requests: PullRequest[] }>(pullsPath);

  const [worktreeName, setWorktreeName] = useState("");
  const [busy, setBusy] = useState(false);
  const [prNumber, setPrNumber] = useState("");
  const [review, setReview] = useState<PrReview | null>(null);

  const [url, setUrl] = useState("https://example.com");
  const [allowLocal, setAllowLocal] = useState(false);
  const [fetched, setFetched] = useState<FetchedPage | null>(null);
  const [browserRun, setBrowserRun] = useState<BrowserStepResult[] | null>(null);

  const [missions, setMissions] = useState<Mission[]>([]);

  const reloadMissions = useCallback(async () => {
    try {
      const result = await api<{ missions: Mission[] }>("/api/monitor/missions?limit=20");
      setMissions(result.missions);
    } catch {
      // Monitor polls in the background; failures surface on manual refresh.
    }
  }, []);

  useEffect(() => {
    void reloadMissions();
    const timer = setInterval(() => void reloadMissions(), 5000);
    return () => clearInterval(timer);
  }, [reloadMissions]);

  const missionAction = async (mission: Mission, action: string) => {
    try {
      await api(`/api/multi-agent/runs/${mission.id}/${action}`, { method: "POST" });
      toast(`Mission ${action} requested`, "success");
    } catch (err) {
      toast(errText(err, `Could not ${action} mission`), "error");
    }
    await reloadMissions();
  };

  const [tasksJson, setTasksJson] = useState(DEFAULT_TASKS);
  const [plan, setPlan] = useState<string[][] | null>(null);
  const [run, setRun] = useState<MultiAgentRun | null>(null);

  const reloadGithub = useCallback(async () => {
    await Promise.all([reloadOverview(), reloadWorktrees(), reloadPulls()]);
  }, [reloadOverview, reloadWorktrees, reloadPulls]);

  useEffect(() => {
    if (!run || (run.status !== "running" && run.status !== "queued")) return;
    const timer = setInterval(() => {
      api<MultiAgentRun>(`/api/multi-agent/runs/${run.id}`)
        .then(setRun)
        .catch(() => undefined);
    }, 2000);
    return () => clearInterval(timer);
  }, [run?.id, run?.status]);

  const createWorktree = async () => {
    if (!projectId || !worktreeName.trim()) return;
    setBusy(true);
    try {
      await api(`/api/github/projects/${projectId}/worktrees`, {
        method: "POST",
        body: JSON.stringify({ name: worktreeName.trim() }),
      });
      setWorktreeName("");
      toast("Worktree created", "success");
      await reloadWorktrees();
    } catch (err) {
      toast(errText(err, "Could not create worktree"), "error");
    } finally {
      setBusy(false);
    }
  };

  const loadReview = async (numberValue: string) => {
    const number = Number.parseInt(numberValue, 10);
    if (!projectId || !Number.isFinite(number) || number <= 0) return;
    setBusy(true);
    try {
      const result = await api<PrReview>(`/api/github/projects/${projectId}/pulls/${number}/review`);
      setReview(result);
    } catch (err) {
      setReview(null);
      toast(errText(err, "Could not load PR review"), "error");
    } finally {
      setBusy(false);
    }
  };

  const doFetch = async () => {
    setBusy(true);
    try {
      const page = await api<FetchedPage>("/api/browser/fetch", {
        method: "POST",
        body: JSON.stringify({ url: url.trim(), allow_local: allowLocal }),
      });
      setFetched(page);
    } catch (err) {
      setFetched(null);
      toast(errText(err, "Fetch failed"), "error");
    } finally {
      setBusy(false);
    }
  };

  const doBrowserRun = async () => {
    setBusy(true);
    try {
      const result = await api<{ ok: boolean; results: BrowserStepResult[] }>("/api/browser/run", {
        method: "POST",
        body: JSON.stringify({
          url: url.trim(),
          allow_local: allowLocal,
          steps: [
            { action: "goto", url: url.trim() },
            { action: "snapshot" },
            { action: "screenshot" },
          ],
        }),
      });
      setBrowserRun(result.results);
    } catch (err) {
      setBrowserRun(null);
      toast(errText(err, "Browser run failed"), "error");
    } finally {
      setBusy(false);
    }
  };

  const parseTasks = (): unknown => JSON.parse(tasksJson);

  const doPlan = async () => {
    try {
      const result = await api<{ levels: string[][] }>("/api/multi-agent/plan", {
        method: "POST",
        body: JSON.stringify({ tasks: parseTasks() }),
      });
      setPlan(result.levels);
    } catch (err) {
      setPlan(null);
      toast(errText(err, "Invalid task plan"), "error");
    }
  };

  const doRun = async () => {
    try {
      const state = await api<MultiAgentRun>("/api/multi-agent/runs", {
        method: "POST",
        body: JSON.stringify({
          tasks: parseTasks(),
          project_id: projectId,
          synthesizer_agent_id: "orchestrator",
          on_failure: "fail_fast",
        }),
      });
      setRun(state);
      toast("Multi-agent run started", "success");
    } catch (err) {
      toast(errText(err, "Could not start multi-agent run"), "error");
    }
  };

  return (
    <div className="h-full overflow-y-auto">
      <PageHeader
        eyebrow="0.4.0"
        title="Intelligence"
        description="GitHub Intelligence, Browser Automation and Advanced Multi-Agent orchestration."
        actions={
          projectId ? (
            <button type="button" onClick={reloadGithub} className="btn">
              <RefreshCw size={13} /> Refresh GitHub
            </button>
          ) : undefined
        }
      />
      <div className="space-y-4 p-6">
        {/* GitHub Intelligence */}
        <section className="panel p-4">
          <div className="mb-3 flex items-center gap-2">
            <GitBranch size={15} className="text-[var(--accent)]" />
            <h2 className="text-[13px] font-semibold text-[var(--text)]">GitHub Intelligence</h2>
          </div>
          {!projectId ? (
            <p className="text-[11px] text-[var(--text-faint)]">Select a project to inspect its repository, worktrees and pull requests.</p>
          ) : overviewError ? (
            <p className="text-[11px] text-red-400">{overviewError}</p>
          ) : !overview ? (
            <p className="flex items-center gap-2 text-[11px] text-[var(--text-faint)]">
              <Loader2 size={12} className="animate-spin" /> Loading repository…
            </p>
          ) : (
            <div className="space-y-3 text-[11px] text-[var(--text-soft)]">
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                <span>Branch <strong className="text-[var(--text)]">{overview.branch ?? "detached"}</strong></span>
                <span>{overview.clean ? "Working tree clean" : `${overview.changed_count} changed file(s)`}</span>
                {overview.github && <span>GitHub <strong className="text-[var(--text)]">{overview.github.owner}/{overview.github.repo}</strong></span>}
              </div>
              <div className="flex flex-wrap gap-1">
                {overview.branches.slice(0, 20).map((branch) => (
                  <span key={branch} className="rounded-md border border-[var(--border)] bg-[var(--panel-soft)] px-1.5 py-0.5 font-mono text-[10px]">{branch}</span>
                ))}
              </div>
              {worktrees && (
                <div>
                  <div className="label mb-1">Worktrees</div>
                  <ul className="space-y-0.5 font-mono text-[10.5px]">
                    {worktrees.worktrees.map((item) => (
                      <li key={item.path}>{item.branch ?? "(detached)"} — {item.path}</li>
                    ))}
                  </ul>
                  <div className="mt-2 flex items-center gap-2">
                    <input value={worktreeName} onChange={(e) => setWorktreeName(e.target.value)} placeholder="worktree-name" className="input h-8 w-48 text-[10.5px]" />
                    <button type="button" onClick={createWorktree} disabled={busy || !worktreeName.trim()} className="btn">Create worktree</button>
                  </div>
                </div>
              )}
              {pulls && pulls.pull_requests.length > 0 && (
                <div>
                  <div className="label mb-1">Open pull requests</div>
                  <ul className="space-y-1">
                    {pulls.pull_requests.map((pr) => (
                      <li key={pr.number} className="flex items-center gap-2">
                        <button type="button" className="text-left text-[var(--accent)] hover:underline" onClick={() => void loadReview(String(pr.number))}>
                          #{pr.number} {pr.title}
                        </button>
                        <span className="text-[var(--text-faint)]">{pr.head_ref} → {pr.base_ref}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="flex items-center gap-2">
                <input value={prNumber} onChange={(e) => setPrNumber(e.target.value)} placeholder="PR number" inputMode="numeric" className="input h-8 w-32 text-[10.5px]" />
                <button type="button" onClick={() => void loadReview(prNumber)} disabled={busy || !prNumber} className="btn">Review PR</button>
              </div>
              {review && (
                <div className="rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-3">
                  <div className="mb-1 font-medium text-[var(--text)]">{review.title} ({review.state}) — {review.review.files_changed} file(s), +{review.review.additions}/-{review.review.deletions}</div>
                  {review.review.findings.length === 0 ? (
                    <p className="text-[var(--text-faint)]">No deterministic risk findings.</p>
                  ) : (
                    <ul className="space-y-1">
                      {review.review.findings.map((finding, index) => (
                        <li key={index} className="flex items-start gap-1.5">
                          <ShieldAlert size={12} className={finding.severity === "high" ? "mt-0.5 text-red-400" : "mt-0.5 text-amber-400"} />
                          <span><strong className="capitalize">{finding.severity}</strong>{finding.file ? ` · ${finding.file}` : ""} — {finding.message}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          )}
        </section>

        {/* Browser Automation */}
        <section className="panel p-4">
          <div className="mb-3 flex items-center gap-2">
            <Globe size={15} className="text-[var(--accent)]" />
            <h2 className="text-[13px] font-semibold text-[var(--text)]">Browser Automation</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input value={url} onChange={(e) => setUrl(e.target.value)} className="input h-8 w-72 text-[10.5px]" placeholder="https://…" />
            <label className="flex items-center gap-1.5 text-[11px] text-[var(--text-faint)]">
              <input type="checkbox" checked={allowLocal} onChange={(e) => setAllowLocal(e.target.checked)} /> allow local targets
            </label>
            <button type="button" onClick={doFetch} disabled={busy || !url.trim()} className="btn">Fetch page</button>
            <button type="button" onClick={doBrowserRun} disabled={busy || !url.trim()} className="btn">
              <Maximize2 size={12} /> Run in Chromium
            </button>
          </div>
          {fetched && (
            <div className="mt-3 text-[11px] text-[var(--text-soft)]">
              <div className="font-medium text-[var(--text)]">{fetched.title ?? fetched.url} <span className="text-[var(--text-faint)]">({fetched.status}, {fetched.links.length} links)</span></div>
              <p className="mt-1 line-clamp-3">{fetched.text}</p>
            </div>
          )}
          {browserRun && (
            <ul className="mt-3 space-y-1 text-[11px]">
              {browserRun.map((step) => (
                <li key={step.step} className="flex items-center gap-2">
                  <span className={step.ok ? "text-emerald-400" : "text-red-400"}>{step.ok ? "ok" : "failed"}</span>
                  <span className="font-mono">{step.action}</span>
                  {step.error && <span className="text-red-300">{step.error}</span>}
                  {step.title && <span className="text-[var(--text-faint)]">{step.title}</span>}
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Advanced Multi-Agent */}
        <section className="panel p-4">
          <div className="mb-3 flex items-center gap-2">
            <Bot size={15} className="text-[var(--accent)]" />
            <h2 className="text-[13px] font-semibold text-[var(--text)]">Advanced Multi-Agent System</h2>
          </div>
          <p className="mb-2 text-[11px] text-[var(--text-faint)]">
            Task graph as JSON: each task has id, kind (agent|command), agent_id, prompt/command and depends_on. Independent tasks run in parallel; results feed dependents and the synthesizer.
          </p>
          <textarea value={tasksJson} onChange={(e) => setTasksJson(e.target.value)} rows={10} className="input w-full font-mono text-[10.5px]" spellCheck={false} />
          <div className="mt-2 flex items-center gap-2">
            <button type="button" onClick={doPlan} className="btn">Validate plan</button>
            <button type="button" onClick={doRun} className="btn">Run multi-agent plan</button>
            {plan && <span className="text-[11px] text-[var(--text-faint)]">Levels: {plan.map((level) => level.join(" + ")).join(" → ")}</span>}
          </div>
          {run && (
            <div className="mt-3 text-[11px] text-[var(--text-soft)]">
              <div>Run <span className="font-mono">{run.id.slice(0, 8)}</span> — <strong className="text-[var(--text)]">{run.status}</strong></div>
              <ul className="mt-1 space-y-0.5">
                {Object.values(run.tasks).map((task) => (
                  <li key={task.id} className="flex gap-2">
                    <span className="font-mono text-[var(--text)]">{task.id}</span>
                    <span className={task.status === "completed" ? "text-emerald-400" : task.status === "failed" ? "text-red-400" : "text-[var(--text-faint)]"}>{task.status}</span>
                    {task.error && <span className="text-red-300">{task.error}</span>}
                  </li>
                ))}
              </ul>
              {run.synthesis !== null && run.synthesis !== undefined && (
                <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-3 text-[10.5px]">
                  {typeof run.synthesis === "string" ? run.synthesis : JSON.stringify(run.synthesis, null, 2).slice(0, 4000)}
                </pre>
              )}
            </div>
          )}
        </section>

        {/* Integrated Mission Monitor (Phase G) */}
        <section className="panel p-4">
          <div className="mb-3 flex items-center gap-2">
            <Activity size={15} className="text-[var(--accent)]" />
            <h2 className="text-[13px] font-semibold text-[var(--text)]">Mission Monitor</h2>
            <button type="button" onClick={() => void reloadMissions()} className="btn ml-auto">
              <RefreshCw size={12} /> Refresh
            </button>
          </div>
          <p className="mb-2 text-[11px] text-[var(--text-faint)]">
            Live view across multi-agent runs, workflow runs and agent runs (auto-refreshes every 5s).
            Cost is shown only when recorded — NEXUS does not invent pricing.
          </p>
          {missions.length === 0 ? (
            <p className="text-[11px] text-[var(--text-faint)]">No missions yet.</p>
          ) : (
            <ul className="space-y-2 text-[11px]">
              {missions.map((mission) => (
                <li key={`${mission.kind}:${mission.id}`} className="rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[var(--text-faint)]">{mission.kind}</span>
                    <span className="font-mono text-[var(--text)]">{mission.id.slice(0, 8)}</span>
                    {mission.name && <span className="text-[var(--text-soft)]">{mission.name}</span>}
                    <strong className="text-[var(--text)]">{mission.status}</strong>
                    <span className="text-[var(--text-faint)]">
                      {mission.current_task ? `current: ${mission.current_task.task_id}` : ""}
                      {mission.owner_agent ? ` · ${mission.owner_agent}` : ""}
                      {mission.model_id ? ` · ${mission.model_id}` : ""}
                    </span>
                    {mission.kind === "multi_agent" && (
                      <span className="ml-auto flex gap-1">
                        {(mission.status === "running" || mission.status === "queued") && (
                          <button type="button" className="btn" onClick={() => void missionAction(mission, "pause")}>Pause</button>
                        )}
                        {mission.status === "paused" && (
                          <button type="button" className="btn" onClick={() => void missionAction(mission, "resume")}>Resume</button>
                        )}
                        {(mission.status === "running" || mission.status === "queued" || mission.status === "paused") && (
                          <button type="button" className="btn" onClick={() => void missionAction(mission, "cancel")}>Cancel</button>
                        )}
                      </span>
                    )}
                  </div>
                  <div className="mt-1 text-[var(--text-faint)]">
                    progress {mission.progress.completed}{mission.progress.total !== null ? `/${mission.progress.total}` : ""}
                    {mission.retries > 0 ? ` · retries ${mission.retries}` : ""}
                    {mission.checkpoints > 0 ? ` · checkpoints ${mission.checkpoints}` : ""}
                    {` · tokens ${mission.token_usage.total_tokens} · tool calls ${mission.token_usage.tool_calls}`}
                    {mission.estimated_cost_usd !== null ? ` · cost $${mission.estimated_cost_usd}` : ""}
                  </div>
                  {mission.errors.length > 0 && (
                    <ul className="mt-1 space-y-0.5 text-red-300">
                      {mission.errors.map((err, index) => (
                        <li key={index}>{err.task_id ? `${err.task_id}: ` : ""}{err.error}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
