import {
  Activity,
  Coins,
  Cpu,
  Gauge,
  Loader2,
  Network,
  Plug,
  RefreshCw,
  Scale,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { useMemo, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { useApi } from "../hooks/useApi";
import { api } from "../lib/api";

interface PricingInfo {
  category: string;
  price_per_input_token: number | null;
  price_per_output_token: number | null;
  currency: string;
  source: string;
  notes: string;
}

interface CatalogEntry {
  id: string;
  name: string;
  display_name: string;
  provider_id: string;
  provider_name: string;
  provider_kind: string;
  is_local: boolean;
  context_length: number | null;
  capabilities: Record<string, boolean>;
  pricing: PricingInfo;
  source: string;
}

interface Overview {
  providers_total: number;
  providers_enabled: number;
  models_available: number;
  models_local_free: number;
  models_paid: number;
  models_unknown_pricing: number;
  models_free_hosted: number;
  tool_capable_models: number;
  vision_models: number;
  ledger_entries: number;
  estimated_spend_usd: number;
  circuits: Record<string, { open: boolean; failures: number; cooldown_remaining_s: number }>;
  prefs: RouterPrefs;
  gmail_state: string;
}

interface RouterPrefs {
  provider_priority: string[];
  daily_budget_usd: number | null;
  monthly_budget_usd: number | null;
  privacy: string;
  allow_ambiguous_retry: boolean;
}

interface RouteEntry {
  model_id: string;
  display_name: string;
  provider_id: string;
  provider_name: string;
  score: number;
  pricing: PricingInfo;
  is_local: boolean;
  reasons: string[];
}

interface UsageEntry {
  id: string;
  provider_id: string;
  model_id: string | null;
  feature: string;
  status: string;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number | null;
  cost_status: string;
  latency_ms: number | null;
  created_at: string;
}

interface UsageSummary {
  summary: {
    entries: number;
    input_tokens: number;
    output_tokens: number;
    estimated_spend_usd: number;
    unknown_cost_calls: number;
  };
  by_status: Record<string, number>;
  recent: UsageEntry[];
}

interface ToolEntry {
  id: string;
  name: string;
  description: string;
  source: string;
  kind: string;
  capability: string;
}

interface BenchmarkEntry {
  id: string;
  model_id: string;
  profile: string;
  task: string;
  passed: boolean;
  latency_ms: number | null;
  score: number | null;
}

interface LocalEngine {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  detected: boolean;
  models: string[];
  detail: string | null;
}

interface CouncilAnswer {
  model_id: string;
  content: string | null;
  error: string | null;
  latency_ms: number | null;
}

interface CouncilResult {
  question: string;
  models_used: string[];
  answers: CouncilAnswer[];
  synthesis: {
    final?: string;
    consensus?: string[];
    disagreements?: string[];
    limitations?: string[];
    unavailable_reason?: string;
  };
}

const TABS = [
  { id: "overview", label: "Overview", icon: Gauge },
  { id: "catalog", label: "Catalog", icon: Cpu },
  { id: "router", label: "Smart Router", icon: Network },
  { id: "council", label: "Council & Pipeline", icon: Scale },
  { id: "benchmarks", label: "Benchmarks", icon: Activity },
  { id: "usage", label: "Usage & Cost", icon: Coins },
  { id: "tools", label: "Tool Registry", icon: Wrench },
  { id: "integrations", label: "Integrations", icon: Plug },
] as const;

type TabId = (typeof TABS)[number]["id"];

const PROFILES = [
  "auto", "best_quality", "fastest", "free_only", "local_only", "cloud_allowed",
  "local_first", "selected_providers", "no_external", "coding", "reasoning",
  "long_context", "vision", "budget",
];

function Card({ title, children }: { title?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-4">
      {title && <h3 className="label mb-3">{title}</h3>}
      {children}
    </section>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-4">
      <div className="label">{label}</div>
      <div className="mt-1 text-[20px] font-semibold tracking-tight text-[var(--text)]">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-[var(--text-faint)]">{hint}</div>}
    </div>
  );
}

export function ModelHubPage() {
  const [tab, setTab] = useState<TabId>("overview");
  const [reloadKey, setReloadKey] = useState(0);
  const catalogPath = useMemo(() => `/api/hub/catalog?refresh=${reloadKey === 0}`, [reloadKey]);
  const { data: overview } = useApi<Overview>(`/api/hub/overview?r=${reloadKey}`);
  const { data: catalog } = useApi<CatalogEntry[]>(catalogPath);
  const { data: usage } = useApi<UsageSummary>(`/api/hub/usage?limit=50&r=${reloadKey}`);
  const { data: tools } = useApi<ToolEntry[]>(`/api/hub/tools?r=${reloadKey}`);
  const { data: engines } = useApi<LocalEngine[]>(`/api/hub/local-engines?r=${reloadKey}`);
  const { data: gmail } = useApi<{ state: string; gmail_access: boolean; detail: string }>(
    `/api/hub/gmail/status?r=${reloadKey}`,
  );

  return (
    <div className="mx-auto w-full max-w-6xl">
      <PageHeader
        eyebrow="Universal Model Hub"
        title="Model Hub"
        description="One gateway for every provider: honest pricing, Smart Router routing, safe fallback, usage ledger and multi-model orchestration. Missing prices are never shown as free."
        actions={
          <button
            type="button"
            className="btn"
            onClick={() => setReloadKey((key) => key + 1)}
          >
            <RefreshCw size={13} /> Refresh
          </button>
        }
      />
      <div className="flex flex-wrap gap-1 border-b border-[var(--border)] px-6 py-2">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[12px] ${
              tab === id
                ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                : "text-[var(--text-soft)] hover:bg-[var(--panel-soft)]"
            }`}
          >
            <Icon size={13} /> {label}
          </button>
        ))}
      </div>
      <div className="space-y-4 px-6 py-5">
        {tab === "overview" && (
          <OverviewTab overview={overview} gmailState={gmail?.state ?? overview?.gmail_state} />
        )}
        {tab === "catalog" && <CatalogTab catalog={catalog} />}
        {tab === "router" && <RouterTab catalog={catalog} />}
        {tab === "council" && <CouncilTab catalog={catalog} />}
        {tab === "benchmarks" && <BenchmarksTab catalog={catalog} />}
        {tab === "usage" && <UsageTab usage={usage} />}
        {tab === "tools" && <ToolsTab tools={tools} catalog={catalog} />}
        {tab === "integrations" && <IntegrationsTab engines={engines} gmail={gmail} onProbed={() => setReloadKey((k) => k + 1)} />}
      </div>
    </div>
  );
}

function OverviewTab({ overview, gmailState }: { overview: Overview | null; gmailState?: string }) {
  const [daily, setDaily] = useState("");
  const [monthly, setMonthly] = useState("");
  const [privacy, setPrivacy] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  async function savePrefs() {
    if (!overview) return;
    setBusy(true);
    try {
      await api("/api/hub/prefs", {
        method: "PUT",
        body: JSON.stringify({
          provider_priority: overview.prefs.provider_priority,
          daily_budget_usd: daily.trim() === "" ? null : Number(daily),
          monthly_budget_usd: monthly.trim() === "" ? null : Number(monthly),
          privacy: privacy || overview.prefs.privacy,
          allow_ambiguous_retry: overview.prefs.allow_ambiguous_retry,
        }),
      });
      setSaved(true);
    } finally {
      setBusy(false);
    }
  }

  if (!overview) {
    return <p className="text-[12px] text-[var(--text-faint)]">Loading hub overview…</p>;
  }
  const circuits = Object.entries(overview.circuits);
  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Providers" value={`${overview.providers_enabled}/${overview.providers_total}`} hint="enabled / configured" />
        <Stat label="Models available" value={String(overview.models_available)} hint={`${overview.tool_capable_models} tool-capable · ${overview.vision_models} vision`} />
        <Stat label="Local (free)" value={String(overview.models_local_free)} hint={`${overview.models_free_hosted} free hosted`} />
        <Stat label="Unknown pricing" value={String(overview.models_unknown_pricing)} hint={`${overview.models_paid} paid · never guessed`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Spend & ledger">
          <p className="text-[12px] text-[var(--text-soft)]">
            Estimated spend <strong className="text-[var(--text)]">${overview.estimated_spend_usd.toFixed(4)}</strong> across{" "}
            {overview.ledger_entries} recorded attempts. Requests rejected before transmission cost nothing and are
            labelled as such; ambiguous failures are flagged individually in Usage.
          </p>
          <p className="mt-2 flex items-center gap-1.5 text-[12px] text-[var(--text-soft)]">
            <ShieldCheck size={13} /> Google account: <strong className="text-[var(--text)]">{gmailState ?? "unknown"}</strong>
            <span className="text-[var(--text-faint)]">— Gmail is never scanned; identity scopes only.</span>
          </p>
        </Card>
        <Card title="Provider fallback health">
          {circuits.length === 0 ? (
            <p className="text-[12px] text-[var(--text-soft)]">No failures recorded; all circuits closed.</p>
          ) : (
            <ul className="space-y-1 text-[12px]">
              {circuits.map(([providerId, state]) => (
                <li key={providerId} className="flex justify-between font-mono text-[11px]">
                  <span>{providerId}</span>
                  <span className={state.open ? "text-[var(--danger)]" : "text-[var(--text-soft)]"}>
                    {state.open ? `OPEN (${Math.ceil(state.cooldown_remaining_s)}s)` : "closed"} · failures {state.failures}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title="Router budgets & privacy">
        <div className="flex flex-wrap items-end gap-3 text-[12px]">
          <label className="space-y-1">
            <span className="label">Daily budget (USD)</span>
            <input className="input h-8 w-36" inputMode="decimal" placeholder={overview.prefs.daily_budget_usd?.toString() ?? "unlimited"}
              value={daily} onChange={(e) => setDaily(e.target.value)} />
          </label>
          <label className="space-y-1">
            <span className="label">Monthly budget (USD)</span>
            <input className="input h-8 w-36" inputMode="decimal" placeholder={overview.prefs.monthly_budget_usd?.toString() ?? "unlimited"}
              value={monthly} onChange={(e) => setMonthly(e.target.value)} />
          </label>
          <label className="space-y-1">
            <span className="label">Default privacy</span>
            <select className="input h-8" value={privacy || overview.prefs.privacy} onChange={(e) => setPrivacy(e.target.value)}>
              {["cloud_allowed", "local_only", "local_first", "selected_providers", "no_external"].map((option) => (
                <option key={option} value={option}>{option}</option>
              ))}
            </select>
          </label>
          <button type="button" className="btn" disabled={busy} onClick={() => void savePrefs()}>
            {busy ? <Loader2 size={13} className="animate-spin" /> : null} Save
          </button>
          {saved && <span className="text-[11px] text-[var(--text-faint)]">Saved. Budgets are enforced before any request is sent.</span>}
        </div>
      </Card>
    </>
  );
}

function CatalogTab({ catalog }: { catalog: CatalogEntry[] | null }) {
  const [query, setQuery] = useState("");
  const rows = useMemo(() => {
    const term = query.trim().toLowerCase();
    return (catalog ?? []).filter(
      (entry) =>
        !term ||
        entry.name.toLowerCase().includes(term) ||
        entry.provider_name.toLowerCase().includes(term) ||
        entry.display_name?.toLowerCase().includes(term),
    );
  }, [catalog, query]);

  return (
    <Card title={`Model catalog (${rows.length})`}>
      <input className="input mb-3 h-8 w-72" placeholder="Filter by model or provider…"
        value={query} onChange={(e) => setQuery(e.target.value)} />
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[12px]">
          <thead className="text-[var(--text-faint)]">
            <tr>
              <th className="py-1 pr-3 font-medium">Model</th>
              <th className="py-1 pr-3 font-medium">Provider</th>
              <th className="py-1 pr-3 font-medium">Pricing</th>
              <th className="py-1 pr-3 font-medium">Context</th>
              <th className="py-1 pr-3 font-medium">Capabilities</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((entry) => (
              <tr key={entry.id} className="border-t border-[var(--border)]">
                <td className="py-1.5 pr-3 font-mono text-[11px] text-[var(--text)]">{entry.name}</td>
                <td className="py-1.5 pr-3">{entry.provider_name} <span className="text-[var(--text-faint)]">({entry.provider_kind})</span></td>
                <td className="py-1.5 pr-3">
                  <span className="rounded bg-[var(--panel)] px-1.5 py-0.5 font-mono text-[10px]">{entry.pricing.category}</span>
                  {entry.pricing.price_per_input_token != null && (
                    <span className="ml-1.5 text-[var(--text-faint)]">
                      ${entry.pricing.price_per_input_token}/1K in
                    </span>
                  )}
                </td>
                <td className="py-1.5 pr-3">{entry.context_length ? `${Math.round(entry.context_length / 1000)}k` : "—"}</td>
                <td className="py-1.5 pr-3 text-[var(--text-soft)]">
                  {Object.entries(entry.capabilities).filter(([, on]) => on).map(([key]) => key).join(", ") || "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="py-3 text-[12px] text-[var(--text-faint)]">No models match. Run discovery for a provider first.</p>}
      </div>
    </Card>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center gap-1.5 text-[12px] text-[var(--text-soft)]">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> {label}
    </label>
  );
}

function RouterTab({ catalog }: { catalog: CatalogEntry[] | null }) {
  const [profile, setProfile] = useState("auto");
  const [privacy, setPrivacy] = useState("cloud_allowed");
  const [prompt, setPrompt] = useState("");
  const [needTools, setNeedTools] = useState(true);
  const [needVision, setNeedVision] = useState(false);
  const [needCode, setNeedCode] = useState(false);
  const [needReasoning, setNeedReasoning] = useState(false);
  const [needLongContext, setNeedLongContext] = useState(false);
  const [results, setResults] = useState<RouteEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function runPreview() {
    setBusy(true);
    setError(null);
    try {
      const ranked = await api<RouteEntry[]>("/api/hub/route", {
        method: "POST",
        body: JSON.stringify({
          profile,
          privacy,
          prompt_hint: prompt || null,
          need_tools: needTools,
          need_vision: needVision,
          need_code: needCode,
          need_reasoning: needReasoning,
          need_long_context: needLongContext,
          selected_providers: [],
        }),
      });
      setResults(ranked);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Smart Router preview — what would be selected, and why">
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1">
          <span className="label">Profile</span>
          <select className="input h-8" value={profile} onChange={(e) => setProfile(e.target.value)}>
            {PROFILES.map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
        </label>
        <label className="space-y-1">
          <span className="label">Privacy</span>
          <select className="input h-8" value={privacy} onChange={(e) => setPrivacy(e.target.value)}>
            {["cloud_allowed", "local_only", "local_first", "selected_providers", "no_external"].map((option) => (
              <option key={option} value={option}>{option}</option>
            ))}
          </select>
        </label>
        <input className="input h-8 w-80" placeholder="Task preview (e.g. refactor this module)…"
          value={prompt} onChange={(e) => setPrompt(e.target.value)} />
        <button type="button" className="btn" disabled={busy} onClick={() => void runPreview()}>
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Network size={13} />} Rank models
        </button>
      </div>
      <div className="mt-3 flex flex-wrap gap-4">
        <Toggle label="Requires tools" checked={needTools} onChange={setNeedTools} />
        <Toggle label="Vision" checked={needVision} onChange={setNeedVision} />
        <Toggle label="Coding" checked={needCode} onChange={setNeedCode} />
        <Toggle label="Reasoning" checked={needReasoning} onChange={setNeedReasoning} />
        <Toggle label="Long context" checked={needLongContext} onChange={setNeedLongContext} />
      </div>
      <p className="mt-2 text-[11px] text-[var(--text-faint)]">
        {catalog?.length ?? 0} models known. Ranking uses capability filters, honest pricing, measured latency and benchmark success — never invented quality scores.
      </p>
      {error && <p className="mt-3 text-[12px] text-[var(--danger)]">{error}</p>}
      {results && (
        <ol className="mt-3 space-y-1.5">
          {results.slice(0, 8).map((entry, index) => (
            <li key={entry.model_id} className="flex items-baseline gap-2 text-[12px]">
              <span className="font-mono text-[var(--text-faint)]">{index + 1}.</span>
              <span className="text-[var(--text)]">{entry.display_name}</span>
              <span className="text-[var(--text-faint)]">{entry.provider_name} · {entry.pricing.category} · score {entry.score}</span>
              <span className="text-[var(--text-soft)]">{entry.reasons.join("; ")}</span>
            </li>
          ))}
          {results.length === 0 && <li className="text-[12px] text-[var(--text-soft)]">No model satisfies these requirements.</li>}
        </ol>
      )}
    </Card>
  );
}

function CouncilTab({ catalog }: { catalog: CatalogEntry[] | null }) {
  const [question, setQuestion] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [judge, setJudge] = useState("");
  const [budget, setBudget] = useState("");
  const [result, setResult] = useState<CouncilResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pipelineInput, setPipelineInput] = useState("");
  const [pipelineSteps, setPipelineSteps] = useState([
    { role: "plan", instruction: "Plan the task step by step." },
    { role: "implement", instruction: "Implement the plan from the previous step." },
    { role: "review", instruction: "Review and give the final corrected version." },
  ]);
  const [pipelineResult, setPipelineResult] = useState<{ final: string } | null>(null);

  function toggleModel(id: string) {
    setSelected((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current.slice(-4), id],
    );
  }

  async function runCouncil() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const outcome = await api<CouncilResult>("/api/hub/council", {
        method: "POST",
        body: JSON.stringify({
          question,
          model_ids: selected,
          judge_model_id: judge || null,
          budget_usd: budget.trim() === "" ? null : Number(budget),
        }),
      });
      setResult(outcome);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function runPipeline() {
    setBusy(true);
    setError(null);
    setPipelineResult(null);
    try {
      const outcome = await api<{ final: string }>("/api/hub/pipeline", {
        method: "POST",
        body: JSON.stringify({ steps: pipelineSteps, input: pipelineInput }),
      });
      setPipelineResult(outcome);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const synthesis = result?.synthesis;
  return (
    <>
      <Card title="Model Council — several models answer, a judge synthesizes (disagreement is kept visible)">
        <textarea className="input w-full" rows={3} placeholder="Question for the council…"
          value={question} onChange={(e) => setQuestion(e.target.value)} />
        <div className="mt-3 grid max-h-44 grid-cols-2 gap-1 overflow-auto lg:grid-cols-3">
          {(catalog ?? []).slice(0, 60).map((entry) => (
            <label key={entry.id} className="flex cursor-pointer items-center gap-1.5 text-[11.5px] text-[var(--text-soft)]">
              <input type="checkbox" checked={selected.includes(entry.id)} onChange={() => toggleModel(entry.id)} />
              <span className="truncate">{entry.display_name} <span className="text-[var(--text-faint)]">({entry.pricing.category})</span></span>
            </label>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-3 text-[12px]">
          <label className="space-y-1">
            <span className="label">Judge model (optional)</span>
            <select className="input h-8 max-w-56" value={judge} onChange={(e) => setJudge(e.target.value)}>
              <option value="">First model</option>
              {(catalog ?? []).map((entry) => <option key={entry.id} value={entry.id}>{entry.display_name}</option>)}
            </select>
          </label>
          <label className="space-y-1">
            <span className="label">Max budget USD</span>
            <input className="input h-8 w-32" inputMode="decimal" placeholder="hard cap" value={budget} onChange={(e) => setBudget(e.target.value)} />
          </label>
          <button type="button" className="btn" disabled={busy || !question.trim() || selected.length === 0} onClick={() => void runCouncil()}>
            {busy ? <Loader2 size={13} className="animate-spin" /> : <Scale size={13} />} Convene council
          </button>
        </div>
        {error && <p className="mt-3 text-[12px] text-[var(--danger)]">{error}</p>}
        {result && (
          <div className="mt-4 space-y-3">
            <div className="grid gap-3 lg:grid-cols-2">
              {result.answers.map((answer) => (
                <div key={answer.model_id} className="rounded-md border border-[var(--border)] p-3 text-[12px]">
                  <div className="mb-1 font-mono text-[11px] text-[var(--text)]">{answer.model_id}</div>
                  {answer.content ? (
                    <p className="whitespace-pre-wrap text-[var(--text-soft)]">{answer.content}</p>
                  ) : (
                    <p className="text-[var(--danger)]">{answer.error ?? "No answer."}</p>
                  )}
                </div>
              ))}
            </div>
            {synthesis?.final ? (
              <div className="rounded-md border border-[var(--border)] p-3 text-[12.5px]">
                <div className="label mb-1">Synthesis</div>
                <p className="whitespace-pre-wrap text-[var(--text-soft)]">{synthesis.final}</p>
                {synthesis.consensus && synthesis.consensus.length > 0 && (
                  <p className="mt-2 text-[var(--text-soft)]"><strong className="text-[var(--text)]">Consensus:</strong> {synthesis.consensus.join("; ")}</p>
                )}
                {synthesis.disagreements && synthesis.disagreements.length > 0 && (
                  <p className="mt-1 text-[var(--text-soft)]"><strong className="text-[var(--text)]">Disagreements:</strong> {synthesis.disagreements.join("; ")}</p>
                )}
                {synthesis.limitations && synthesis.limitations.length > 0 && (
                  <p className="mt-1 text-[var(--text-faint)]"><strong>Limitations:</strong> {synthesis.limitations.join("; ")}</p>
                )}
              </div>
            ) : (
              <p className="text-[12px] text-[var(--text-soft)]">{synthesis?.unavailable_reason ?? "No synthesis produced."}</p>
            )}
          </div>
        )}
      </Card>
      <Card title="Pipeline — plan → implement → review across steps">
        <textarea className="input w-full" rows={2} placeholder="Task input for the pipeline…"
          value={pipelineInput} onChange={(e) => setPipelineInput(e.target.value)} />
        <div className="mt-3 space-y-2">
          {pipelineSteps.map((step, index) => (
            <div key={index} className="flex items-center gap-2">
              <select className="input h-8 w-32" value={step.role} onChange={(e) =>
                setPipelineSteps((steps) => steps.map((item, i) => i === index ? { ...item, role: e.target.value } : item))}>
                {["plan", "implement", "review", "test", "summarize"].map((role) => <option key={role} value={role}>{role}</option>)}
              </select>
              <input className="input h-8 flex-1" value={step.instruction} onChange={(e) =>
                setPipelineSteps((steps) => steps.map((item, i) => i === index ? { ...item, instruction: e.target.value } : item))} />
            </div>
          ))}
        </div>
        <button type="button" className="btn mt-3" disabled={busy || !pipelineInput.trim()} onClick={() => void runPipeline()}>
          {busy ? <Loader2 size={13} className="animate-spin" /> : null} Run pipeline
        </button>
        {pipelineResult && (
          <p className="mt-3 whitespace-pre-wrap rounded-md border border-[var(--border)] p-3 text-[12.5px] text-[var(--text-soft)]">{pipelineResult.final}</p>
        )}
      </Card>
    </>
  );
}

function BenchmarksTab({ catalog }: { catalog: CatalogEntry[] | null }) {
  const [modelId, setModelId] = useState("");
  const [profile, setProfile] = useState("quick");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<{
    model_id: string; profile: string; attempted: number; passed: number; score: number;
    tasks: { task: string; passed: boolean; latency_ms: number | null; error: string | null }[];
  } | null>(null);
  const { data: recent, reload } = useApi<BenchmarkEntry[]>(
    modelId ? `/api/hub/benchmarks?model_id=${encodeURIComponent(modelId)}&limit=30` : null,
  );

  async function runBenchmark() {
    setBusy(true);
    setError(null);
    setReport(null);
    try {
      const outcome = await api<typeof report>("/api/hub/benchmark", {
        method: "POST",
        body: JSON.stringify({ model_id: modelId, profile }),
      });
      setReport(outcome);
      void reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Local benchmark harness — measured latency & success only">
      <div className="flex flex-wrap items-end gap-3 text-[12px]">
        <label className="space-y-1">
          <span className="label">Model</span>
          <select className="input h-8 max-w-72" value={modelId} onChange={(e) => setModelId(e.target.value)}>
            <option value="">Select a model…</option>
            {(catalog ?? []).map((entry) => <option key={entry.id} value={entry.id}>{entry.display_name}</option>)}
          </select>
        </label>
        <label className="space-y-1">
          <span className="label">Profile</span>
          <select className="input h-8" value={profile} onChange={(e) => setProfile(e.target.value)}>
            {["quick", "coding", "reasoning", "full"].map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
        </label>
        <button type="button" className="btn" disabled={busy || !modelId} onClick={() => void runBenchmark()}>
          {busy ? <Loader2 size={13} className="animate-spin" /> : <Gauge size={13} />} Run benchmark
        </button>
      </div>
      {error && <p className="mt-3 text-[12px] text-[var(--danger)]">{error}</p>}
      {report && (
        <div className="mt-3 text-[12px]">
          <p className="text-[var(--text)]">
            Score {Math.round(report.score * 100)}% — {report.passed}/{report.attempted} tasks passed
          </p>
          <ul className="mt-2 space-y-1">
            {report.tasks.map((task) => (
              <li key={task.task} className="flex justify-between font-mono text-[11px]">
                <span>{task.task}</span>
                <span className={task.passed ? "text-[var(--text-soft)]" : "text-[var(--danger)]"}>
                  {task.passed ? "pass" : `fail${task.error ? `: ${task.error}` : ""}`} · {task.latency_ms ?? "—"} ms
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {recent && recent.length > 0 && (
        <div className="mt-4">
          <div className="label mb-1">Stored results</div>
          <ul className="space-y-0.5 font-mono text-[11px] text-[var(--text-soft)]">
            {recent.slice(0, 10).map((entry) => (
              <li key={entry.id} className="flex justify-between">
                <span>{entry.profile} · {entry.task}</span>
                <span>{entry.passed ? "pass" : "fail"} · {entry.latency_ms ?? "—"} ms</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

function UsageTab({ usage }: { usage: UsageSummary | null }) {
  if (!usage) return <p className="text-[12px] text-[var(--text-faint)]">Loading usage ledger…</p>;
  const { summary, by_status: byStatus, recent } = usage;
  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Attempts" value={String(summary.entries)} hint="every gateway call, incl. failures" />
        <Stat label="Estimated spend" value={`$${summary.estimated_spend_usd.toFixed(4)}`} hint={`${summary.unknown_cost_calls} calls with unknown cost`} />
        <Stat label="Tokens in" value={summary.input_tokens.toLocaleString()} />
        <Stat label="Tokens out" value={summary.output_tokens.toLocaleString()} />
      </div>
      <Card title="Attempt outcomes">
        <ul className="space-y-1 text-[12px]">
          {Object.entries(byStatus).map(([status, count]) => (
            <li key={status} className="flex justify-between">
              <span className="font-mono text-[11px]">{status}</span>
              <span>{count}</span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-[11px] text-[var(--text-faint)]">
          <span className="font-mono">not_transmitted</span> = rejected before sending (free, retryable elsewhere) ·{" "}
          <span className="font-mono">failed_possible_billing</span> = may have been billed; never auto-retried on paid cloud models.
        </p>
      </Card>
      <Card title="Recent usage ledger entries">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[12px]">
            <thead className="text-[var(--text-faint)]">
              <tr>
                <th className="py-1 pr-3 font-medium">Model</th>
                <th className="py-1 pr-3 font-medium">Status</th>
                <th className="py-1 pr-3 font-medium">Tokens</th>
                <th className="py-1 pr-3 font-medium">Est. cost</th>
                <th className="py-1 pr-3 font-medium">Latency</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((entry) => (
                <tr key={entry.id} className="border-t border-[var(--border)]">
                  <td className="py-1.5 pr-3 font-mono text-[11px]">{entry.model_id ?? "—"}</td>
                  <td className="py-1.5 pr-3">
                    <span className="font-mono text-[10.5px]">{entry.status}</span>
                    <span className="ml-1 text-[var(--text-faint)]">({entry.cost_status})</span>
                  </td>
                  <td className="py-1.5 pr-3">{entry.input_tokens} → {entry.output_tokens}</td>
                  <td className="py-1.5 pr-3">{entry.estimated_cost_usd != null ? `$${entry.estimated_cost_usd.toFixed(6)}` : "unknown"}</td>
                  <td className="py-1.5 pr-3">{entry.latency_ms ?? "—"} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
          {recent.length === 0 && <p className="py-3 text-[12px] text-[var(--text-faint)]">No gateway calls recorded yet.</p>}
        </div>
      </Card>
    </>
  );
}

function ToolsTab({ tools, catalog }: { tools: ToolEntry[] | null; catalog: CatalogEntry[] | null }) {
  const [query, setQuery] = useState("");
  const [modelId, setModelId] = useState("");
  const [converted, setConverted] = useState<number | null>(null);
  const rows = useMemo(() => {
    const term = query.trim().toLowerCase();
    return (tools ?? []).filter(
      (entry) => !term || entry.name.toLowerCase().includes(term) || entry.source.toLowerCase().includes(term),
    );
  }, [tools, query]);

  async function checkConversion() {
    try {
      const outcome = await api<{ schemas: unknown[] }>("/api/hub/tools/convert", {
        method: "POST",
        body: JSON.stringify({ model_id: modelId }),
      });
      setConverted(outcome.schemas.length);
    } catch {
      setConverted(-1);
    }
  }

  return (
    <Card title={`Tool registry (${rows.length} entries)`}>
      <div className="flex flex-wrap items-end gap-3">
        <input className="input h-8 w-64" placeholder="Filter tools…" value={query} onChange={(e) => setQuery(e.target.value)} />
        <label className="space-y-1 text-[12px]">
          <span className="label">Check conversion for model</span>
          <select className="input h-8 max-w-64" value={modelId} onChange={(e) => setModelId(e.target.value)}>
            <option value="">Select model…</option>
            {(catalog ?? []).map((entry) => <option key={entry.id} value={entry.id}>{entry.display_name}</option>)}
          </select>
        </label>
        <button type="button" className="btn" disabled={!modelId} onClick={() => void checkConversion()}>Convert</button>
        {converted != null && (
          <span className="text-[12px] text-[var(--text-soft)]">
            {converted >= 0 ? `${converted} schemas visible to this model` : "Conversion unavailable for this model."}
          </span>
        )}
      </div>
      <ul className="mt-3 grid gap-1.5 lg:grid-cols-2">
        {rows.map((entry) => (
          <li key={entry.id} className="flex items-baseline justify-between gap-2 rounded-md border border-[var(--border)] px-2.5 py-1.5 text-[12px]">
            <span className="font-mono text-[11px] text-[var(--text)]">{entry.name}</span>
            <span className="text-[var(--text-faint)]">{entry.source} · {entry.kind} · {entry.capability}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function IntegrationsTab({
  engines,
  gmail,
  onProbed,
}: {
  engines: LocalEngine[] | null;
  gmail: { state: string; gmail_access: boolean; detail: string } | null;
  onProbed: () => void;
}) {
  const [busy, setBusy] = useState(false);
  async function probeLocal() {
    setBusy(true);
    try {
      await api("/api/hub/discover/local", { method: "POST", body: JSON.stringify({}) });
    } finally {
      setBusy(false);
      onProbed();
    }
  }

  return (
    <>
      <Card title="Google account (identity only — no mailbox access)">
        {gmail ? (
          <div className="text-[12px] text-[var(--text-soft)]">
            <p>Status: <strong className="text-[var(--text)]">{gmail.state}</strong></p>
            <p className="mt-1">{gmail.detail}</p>
            <p className="mt-1 text-[var(--text-faint)]">
              Gmail access: {gmail.gmail_access ? "enabled" : "disabled"}. NEXUS never scans mail, extracts keys,
              searches passwords or harvests tokens; each provider connects only through its own API with credentials
              stored in the backend vault.
            </p>
          </div>
        ) : (
          <p className="text-[12px] text-[var(--text-faint)]">Loading integration status…</p>
        )}
      </Card>
      <Card title="Local engines">
        <button type="button" className="btn mb-3" disabled={busy} onClick={() => void probeLocal()}>
          {busy ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} Probe local engines
        </button>
        <ul className="space-y-1.5 text-[12px]">
          {(engines ?? []).map((engine) => (
            <li key={engine.id} className="flex items-baseline justify-between gap-2">
              <span className="text-[var(--text)]">{engine.name} <span className="text-[var(--text-faint)]">({engine.base_url})</span></span>
              <span className={engine.detected ? "text-[var(--text-soft)]" : "text-[var(--text-faint)]"}>
                {engine.detected ? `${engine.models.length} model(s) detected` : "not detected"}
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-[11px] text-[var(--text-faint)]">
          Undetected engines are reported honestly — nothing is invented. Start Ollama, LM Studio, LocalAI, vLLM or Jan and probe again.
        </p>
      </Card>
    </>
  );
}

