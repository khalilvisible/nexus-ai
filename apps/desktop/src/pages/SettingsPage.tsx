import {
  Activity,
  AlertTriangle,
  Check,
  Cpu,
  Database,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Network,
  Palette,
  Plug,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../context/AppContext";
import { useApi } from "../hooks/useApi";
import { api } from "../lib/api";
import type { MCPConfig, MemoryEntry, Model, Provider } from "../lib/types";
import { cn, relativeTime } from "../lib/utils";
import { AddMcpModal, AddProviderModal } from "./SettingsModals";

type BackendDiagnostics = {
  backend: {
    origin: string;
    healthy: boolean;
    running: boolean;
    pid: number | null;
    logPath: string;
    logTail: string;
  };
  packaged?: boolean;
  dataDir?: string;
};

type Tab =
  | "providers"
  | "models"
  | "permissions"
  | "appearance"
  | "memory"
  | "mcp"
  | "data"
  | "diagnostics";

const tabs: Array<{ id: Tab; label: string; icon: typeof Cpu }> = [
  { id: "providers", label: "Providers", icon: Plug },
  { id: "models", label: "Models", icon: Sparkles },
  { id: "permissions", label: "Permissions", icon: ShieldCheck },
  { id: "appearance", label: "Appearance", icon: Palette },
  { id: "memory", label: "Memory", icon: Database },
  { id: "mcp", label: "MCP", icon: Network },
  { id: "data", label: "Data & logs", icon: Database },
  { id: "diagnostics", label: "Diagnostics", icon: Activity },
];

function Toggle({
  checked,
  onChange,
  label,
  description,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  description: string;
}) {
  return (
    <div className="flex items-start justify-between gap-4 rounded-xl border border-[var(--border)] bg-[var(--panel-soft)] p-3">
      <span>
        <span className="block text-[11.5px] font-medium text-[var(--text)]">{label}</span>
        <span className="mt-0.5 block text-[10px] leading-relaxed text-[var(--text-faint)]">{description}</span>
      </span>
      <button
        type="button"
        aria-label={label}
        aria-pressed={checked}
        onClick={() => onChange(!checked)}
        className={cn(
          "relative mt-0.5 h-5 w-9 shrink-0 rounded-full border transition",
          checked ? "border-emerald-500/30 bg-emerald-500/20" : "border-[var(--border)] bg-[var(--panel-strong)]"
        )}
      >
        <span className={cn("absolute top-0.5 h-3.5 w-3.5 rounded-full transition", checked ? "left-[18px] bg-emerald-400" : "left-0.5 bg-[var(--text-faint)]")} />
      </button>
    </div>
  );
}

export function SettingsPage() {
  const { settings, updateSettings, models, refreshModels, toast, activeProject } = useApp();
  const [tab, setTab] = useState<Tab>("providers");
  const [addingProvider, setAddingProvider] = useState(false);
  const [addingMcp, setAddingMcp] = useState(false);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [showKeys, setShowKeys] = useState<Record<string, boolean>>({});
  const [testing, setTesting] = useState<string | null>(null);
  const [discovering, setDiscovering] = useState(false);
  const [discoveryErrors, setDiscoveryErrors] = useState<Record<string, string>>({});
  const [connectingMcp, setConnectingMcp] = useState<string | null>(null);
  const [memoryKey, setMemoryKey] = useState("");
  const [memoryContent, setMemoryContent] = useState("");
  const [savingMemory, setSavingMemory] = useState(false);
  const [diagnostics, setDiagnostics] = useState<BackendDiagnostics | null>(null);
  const [diagnosticsLoading, setDiagnosticsLoading] = useState(false);
  const { data: providers, reload: reloadProviders } = useApi<Provider[]>("/api/providers");
  const { data: mcp, reload: reloadMcp } = useApi<MCPConfig[]>("/api/mcp");
  const { data: audit } = useApi<Array<{ id: string; action: string; resource: string; created_at: string }>>("/api/audit");
  const { data: memory, reload: reloadMemory } = useApi<MemoryEntry[]>("/api/memory");

  const availableModels = models.filter((model) => model.available);

  const loadDiagnostics = async () => {
    setDiagnosticsLoading(true);
    try {
      if (window.nexus?.diagnostics) {
        setDiagnostics(await window.nexus.diagnostics());
      } else {
        const health = await api<{ status: string; version: string; data_dir: string }>("/api/health");
        setDiagnostics({
          backend: {
            origin: window.location.origin,
            healthy: health.status === "ok",
            running: true,
            pid: null,
            logPath: "",
            logTail: `Web development mode\nData directory: ${health.data_dir}\nVersion: ${health.version}`,
          },
          packaged: false,
          dataDir: health.data_dir,
        });
      }
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not load diagnostics", "error");
    } finally {
      setDiagnosticsLoading(false);
    }
  };

  useEffect(() => {
    if (tab === "diagnostics" && !diagnostics) {
      void loadDiagnostics();
    }
  }, [tab, diagnostics]);
  const groupedModels = useMemo(() => {
    const groups = new Map<string, Model[]>();
    for (const model of availableModels) {
      const key = model.provider_name ?? model.provider_id;
      groups.set(key, [...(groups.get(key) ?? []), model]);
    }
    return Array.from(groups.entries());
  }, [availableModels]);

  const discover = async () => {
    setDiscovering(true);
    try {
      const result = await api<{
        models: unknown[];
        providers: Array<{ provider_id: string; ok: boolean; error?: string }>;
      }>("/api/providers/discover", { method: "POST" });
      await refreshModels();
      await reloadProviders();
      setDiscoveryErrors(
        Object.fromEntries(
          result.providers
            .filter((provider) => !provider.ok && provider.error)
            .map((provider) => [provider.provider_id, provider.error as string]),
        ),
      );
      const connected = result.providers.filter((provider) => provider.ok).length;
      toast(`Discovery complete: ${connected} provider(s) responded, ${result.models.length} model(s) live`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Discovery failed", "error");
    } finally {
      setDiscovering(false);
    }
  };

  const saveMemory = async () => {
    if (!memoryKey.trim() || !memoryContent.trim()) {
      toast("A memory key and content are required", "error");
      return;
    }
    setSavingMemory(true);
    try {
      await api("/api/memory", {
        method: "POST",
        body: JSON.stringify({
          project_id: activeProject?.id ?? null,
          scope: activeProject ? "project" : "global",
          key: memoryKey.trim(),
          content: memoryContent.trim(),
          metadata: { source: "settings" },
        }),
      });
      setMemoryKey("");
      setMemoryContent("");
      await reloadMemory();
      toast("Memory entry saved", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not save memory", "error");
    } finally {
      setSavingMemory(false);
    }
  };

  const deleteMemory = async (id: string) => {
    try {
      await api(`/api/memory/${id}`, { method: "DELETE" });
      await reloadMemory();
      toast("Memory entry deleted", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not delete memory", "error");
    }
  };

  const testProvider = async (provider: Provider) => {
    setTesting(provider.id);
    try {
      const result = await api<{ ok: boolean; models?: number; error?: string; latency_ms?: number }>(`/api/providers/${provider.id}/test`, { method: "POST" });
      setDiscoveryErrors((current) => {
        if (result.ok) {
          const next = { ...current };
          delete next[provider.id];
          return next;
        }
        return { ...current, [provider.id]: result.error ?? "connection failed" };
      });
      toast(result.ok ? `${provider.name} responded with ${result.models ?? 0} models in ${result.latency_ms ?? 0}ms` : `${provider.name}: ${result.error ?? "connection failed"}`, result.ok ? "success" : "error");
      await refreshModels();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Connection test failed", "error");
    } finally {
      setTesting(null);
    }
  };

  const saveProvider = async (provider: Provider, patch: Record<string, unknown>) => {
    try {
      await api(`/api/providers/${provider.id}`, { method: "PATCH", body: JSON.stringify(patch) });
      await reloadProviders();
      await refreshModels();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not update provider", "error");
    }
  };

  const saveKey = async (provider: Provider) => {
    const value = keys[provider.id];
    if (!value) return;
    await saveProvider(provider, { api_key: value });
    setKeys((current) => ({ ...current, [provider.id]: "" }));
    toast("Credential stored encrypted", "success");
  };

  const connectMcp = async (server: MCPConfig) => {
    setConnectingMcp(server.id);
    try {
      await api(`/api/mcp/${server.id}/connect`, { method: "POST" });
      await reloadMcp();
      toast(`${server.name} connected`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "MCP connection failed", "error");
    } finally {
      setConnectingMcp(null);
    }
  };

  const updatePermissions = (patch: Record<string, unknown>) => {
    void updateSettings({ permissions: { ...settings.permissions, ...patch } });
  };

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        eyebrow="Configuration"
        title="Settings"
        description="Providers, permissions, appearance, and local integrations."
        actions={
          <button type="button" onClick={discover} disabled={discovering} className="btn btn-primary">
            {discovering ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} Discover models
          </button>
        }
      />
      <div className="flex min-h-0 flex-1">
        <aside className="w-[210px] shrink-0 border-r border-[var(--border)] bg-[var(--bg-elevated)] p-2">
          {tabs.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" onClick={() => setTab(id)} className={cn("sidebar-item mb-0.5 w-full", tab === id && "sidebar-item-active")}>
              <Icon size={14} /> {label}
            </button>
          ))}
          <div className="mt-6 rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-3">
            <div className="label mb-1">Runtime</div>
            <div className="text-[9.5px] leading-relaxed text-[var(--text-faint)]">NEXUS AI {settings.version}<br />Local-first · SQLite</div>
          </div>
        </aside>

        <div className="min-w-0 flex-1 overflow-y-auto p-5">
          {tab === "providers" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-[14px] font-semibold text-[var(--text)]">AI providers</h2>
                  <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Only models returned by a real endpoint become available.</p>
                </div>
                <button type="button" onClick={() => setAddingProvider(true)} className="btn"><Plus size={13} /> Add provider</button>
              </div>
              <div className="grid gap-3 xl:grid-cols-2">
                {(providers ?? []).map((provider) => (
                  <div key={provider.id} className="panel p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)]">
                          {provider.is_local ? <Cpu size={15} /> : <Network size={15} />}
                        </div>
                        <div>
                          <div className="text-[12px] font-semibold text-[var(--text)]">{provider.name}</div>
                          <div className="font-mono text-[9px] text-[var(--text-faint)]">{provider.kind}</div>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => saveProvider(provider, { enabled: !provider.enabled })}
                        className={cn("relative h-5 w-9 rounded-full border transition", provider.enabled ? "border-emerald-500/30 bg-emerald-500/20" : "border-[var(--border)] bg-[var(--panel-strong)]")}
                      >
                        <span className={cn("absolute top-0.5 h-3.5 w-3.5 rounded-full transition", provider.enabled ? "left-[18px] bg-emerald-400" : "left-0.5 bg-[var(--text-faint)]")} />
                      </button>
                    </div>
                    <div className="mt-3 truncate rounded-lg bg-[var(--panel-soft)] px-2.5 py-2 font-mono text-[9px] text-[var(--text-faint)]">{provider.base_url}</div>
                    {discoveryErrors[provider.id] && (
                      <div className="mt-2 rounded-lg border border-red-500/20 bg-red-500/10 px-2.5 py-1.5 text-[9.5px] text-red-300">
                        {discoveryErrors[provider.id]}
                      </div>
                    )}
                    {!provider.is_local && (
                      <div className="mt-2 flex gap-1.5">
                        <div className="relative flex-1">
                          <input
                            type={showKeys[provider.id] ? "text" : "password"}
                            value={keys[provider.id] ?? ""}
                            onChange={(event) => setKeys((current) => ({ ...current, [provider.id]: event.target.value }))}
                            placeholder={provider.has_api_key ? "API key stored" : "API key"}
                            className="input pr-8 text-[10px]"
                          />
                          <button type="button" onClick={() => setShowKeys((current) => ({ ...current, [provider.id]: !current[provider.id] }))} className="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--text-faint)]">
                            {showKeys[provider.id] ? <EyeOff size={12} /> : <Eye size={12} />}
                          </button>
                        </div>
                        <button type="button" disabled={!keys[provider.id]} onClick={() => saveKey(provider)} className="btn"><KeyRound size={12} /></button>
                      </div>
                    )}
                    <div className="mt-3 flex items-center justify-between">
                      <span className={cn("flex items-center gap-1.5 text-[9.5px]", provider.enabled ? "text-emerald-400" : "text-[var(--text-faint)]")}>
                        <span className={cn("h-1.5 w-1.5 rounded-full", provider.enabled ? "bg-emerald-400" : "bg-slate-500")} />
                        {provider.enabled ? "enabled" : "disabled"}
                      </span>
                      <button type="button" onClick={() => testProvider(provider)} disabled={testing === provider.id} className="btn h-7 py-0 text-[10px]">
                        {testing === provider.id ? <Loader2 size={11} className="animate-spin" /> : <Activity size={11} />} Test
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "models" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-[14px] font-semibold text-[var(--text)]">Model registry</h2>
                  <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">{availableModels.length} live models · capability-aware routing</p>
                </div>
                <button type="button" onClick={discover} disabled={discovering} className="btn"><RefreshCw size={12} /> Refresh</button>
              </div>
              {groupedModels.length === 0 ? (
                <div className="panel-soft p-8 text-center">
                  <Sparkles size={22} className="mx-auto mb-3 text-[var(--text-faint)]" />
                  <p className="text-[11px] text-[var(--text-faint)]">No live models. Start Ollama or add a provider, then run discovery.</p>
                </div>
              ) : (
                groupedModels.map(([providerName, items]) => (
                  <div key={providerName} className="panel overflow-hidden">
                    <div className="border-b border-[var(--border)] bg-[var(--panel-soft)] px-4 py-2.5">
                      <span className="text-[10.5px] font-semibold text-[var(--text-soft)]">{providerName}</span>
                      <span className="ml-2 text-[9px] text-[var(--text-faint)]">{items.length} models</span>
                    </div>
                    <div className="divide-y divide-[var(--border)]">
                      {items.map((model) => (
                        <div key={model.id} className="flex items-center gap-3 px-4 py-2.5">
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[11px] font-medium text-[var(--text)]">{model.display_name}</div>
                            <div className="truncate font-mono text-[9px] text-[var(--text-faint)]">{model.id}</div>
                          </div>
                          <div className="flex shrink-0 gap-1">
                            {model.capabilities.tools && <span className="chip">tools</span>}
                            {model.capabilities.vision && <span className="chip">vision</span>}
                            {model.capabilities.reasoning && <span className="chip">reasoning</span>}
                            {model.context_length && <span className="chip font-mono">{Math.round(model.context_length / 1024)}K</span>}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "permissions" && (
            <div className="space-y-4">
              <div>
                <h2 className="text-[14px] font-semibold text-[var(--text)]">Permission policy</h2>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Least privilege is the default. Changes apply to the next agent action.</p>
              </div>
              <div className="panel p-4">
                <div className="label mb-2">Command execution</div>
                <div className="grid gap-2 sm:grid-cols-3">
                  {[
                    { id: "safe", title: "Safe list", detail: "Tests, builds, Git read commands" },
                    { id: "workspace", title: "Ask for others", detail: "Unlisted commands pause for approval" },
                    { id: "full", title: "Full shell", detail: "Allow any non-blocked command" },
                  ].map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => updatePermissions({ command_mode: item.id })}
                      className={cn("rounded-xl border p-3 text-left transition", settings.permissions.command_mode === item.id ? "border-[var(--accent)]/30 bg-[var(--accent-soft)]" : "border-[var(--border)] bg-[var(--panel-soft)] hover:border-[var(--border-strong)]")}
                    >
                      <div className="text-[11px] font-medium text-[var(--text)]">{item.title}</div>
                      <div className="mt-1 text-[9.5px] leading-relaxed text-[var(--text-faint)]">{item.detail}</div>
                    </button>
                  ))}
                </div>
              </div>
              <div className="panel space-y-2 p-3">
                <Toggle checked={settings.permissions.allow_file_writes} onChange={(value) => updatePermissions({ allow_file_writes: value })} label="Project file edits" description="Allow agents to create and update files inside the selected project." />
                <Toggle checked={settings.permissions.allow_network} onChange={(value) => updatePermissions({ allow_network: value })} label="Network access" description="Required for cloud providers and web research." />
                <Toggle checked={settings.permissions.allow_browser} onChange={(value) => updatePermissions({ allow_browser: value })} label="Browser automation" description="Not connected in this build. Stored for the Phase 6 service." />
                <Toggle checked={settings.permissions.allow_computer_use} onChange={(value) => updatePermissions({ allow_computer_use: value })} label="Windows Computer Use" description="Not connected in this build. No desktop input is captured." />
                <Toggle checked={settings.permissions.allow_screenshots} onChange={(value) => updatePermissions({ allow_screenshots: value })} label="Screenshot verification" description="Capture the desktop and analyze it with a vision model to detect errors. Images are sent to the selected vision provider." />
              </div>
              <div className="flex items-start gap-2 rounded-xl border border-amber-500/20 bg-amber-500/[0.05] p-3 text-[10px] leading-relaxed text-amber-200/70">
                <AlertTriangle size={14} className="mt-0.5 shrink-0" />
                Commands outside the safe list pause for explicit approval. Blocked system commands are never run by the agent.
              </div>
            </div>
          )}

          {tab === "appearance" && (
            <div className="space-y-4">
              <div>
                <h2 className="text-[14px] font-semibold text-[var(--text)]">Appearance</h2>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">A focused interface that stays responsive during long-running work.</p>
              </div>
              <div className="panel p-4">
                <div className="label mb-3">Theme</div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {[
                    { id: "dark", label: "NEXUS Dark", detail: "Deep graphite with emerald accents" },
                    { id: "light", label: "Studio Light", detail: "Warm neutral workspace" },
                  ].map((theme) => (
                    <button
                      key={theme.id}
                      type="button"
                      onClick={() => void updateSettings({ appearance: { ...settings.appearance, theme: theme.id as "dark" | "light" } })}
                      className={cn("rounded-xl border p-3 text-left transition", settings.appearance.theme === theme.id ? "border-[var(--accent)]/30 bg-[var(--accent-soft)]" : "border-[var(--border)] bg-[var(--panel-soft)]")}
                    >
                      <div className="mb-2 h-10 rounded-lg border border-[var(--border)]" style={{ background: theme.id === "dark" ? "linear-gradient(120deg,#101513,#1a221e)" : "linear-gradient(120deg,#fff,#eef4f0)" }} />
                      <div className="text-[11px] font-medium text-[var(--text)]">{theme.label}</div>
                      <div className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">{theme.detail}</div>
                    </button>
                  ))}
                </div>
              </div>
              <div className="panel p-3">
                <Toggle checked={settings.appearance.reduce_motion} onChange={(value) => void updateSettings({ appearance: { ...settings.appearance, reduce_motion: value } })} label="Reduce motion" description="Minimize transitions and animations." />
              </div>
              <div className="panel p-4">
                <div className="label mb-2">Keyboard shortcuts</div>
                <div className="grid gap-2 text-[10.5px] text-[var(--text-soft)] sm:grid-cols-2">
                  {[
                    ["Ctrl+K", "Command palette"],
                    ["Enter", "Send message"],
                    ["Shift+Enter", "New line"],
                    ["Esc", "Stop stream or close palette"],
                    ["Ctrl+S", "Save open file"],
                    ["/", "Slash command autocomplete"],
                  ].map(([key, action]) => (
                    <div key={key} className="flex items-center justify-between rounded-lg bg-[var(--panel-soft)] px-2.5 py-2">
                      <span>{action}</span><span className="kbd">{key}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {tab === "memory" && (
            <div className="space-y-4">
              <div>
                <h2 className="text-[14px] font-semibold text-[var(--text)]">Project memory</h2>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">
                  Durable notes and decisions available to agents. Never store passwords or API keys here.
                </p>
              </div>
              <div className="panel space-y-2 p-4">
                <div className="label">Add memory</div>
                <input
                  value={memoryKey}
                  onChange={(event) => setMemoryKey(event.target.value)}
                  className="input"
                  placeholder="Key, e.g. architecture-decision"
                />
                <textarea
                  value={memoryContent}
                  onChange={(event) => setMemoryContent(event.target.value)}
                  className="input h-20 resize-none"
                  placeholder="What should NEXUS remember about this project?"
                />
                <div className="flex items-center justify-between">
                  <span className="text-[9.5px] text-[var(--text-faint)]">
                    {activeProject ? `Scope: project (${activeProject.name})` : "Scope: global"}
                  </span>
                  <button type="button" onClick={() => void saveMemory()} disabled={savingMemory} className="btn btn-primary">
                    {savingMemory ? <Loader2 size={12} className="animate-spin" /> : <Plus size={12} />} Save memory
                  </button>
                </div>
              </div>
              <div className="panel overflow-hidden">
                <div className="border-b border-[var(--border)] px-4 py-3">
                  <div className="text-[11.5px] font-semibold text-[var(--text)]">Stored entries</div>
                  <div className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">
                    {(memory ?? []).length} record{(memory ?? []).length === 1 ? "" : "s"}
                  </div>
                </div>
                <div className="max-h-80 space-y-1 overflow-y-auto p-2">
                  {(memory ?? []).map((entry) => (
                    <div key={entry.id} className="group rounded-lg border border-transparent px-3 py-2 transition hover:border-[var(--border)] hover:bg-[var(--panel-soft)]">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[10px] text-[var(--accent)]">{entry.key}</span>
                        <span className="rounded bg-[var(--panel-strong)] px-1.5 py-0.5 text-[8.5px] uppercase tracking-wider text-[var(--text-faint)]">
                          {entry.scope}
                        </span>
                        <span className="ml-auto text-[9px] text-[var(--text-faint)]">{relativeTime(entry.updated_at)}</span>
                        <button
                          type="button"
                          onClick={() => void deleteMemory(entry.id)}
                          className="text-[var(--text-faint)] opacity-0 transition hover:text-rose-400 group-hover:opacity-100"
                          aria-label="Delete memory entry"
                        >
                          <Trash2 size={11} />
                        </button>
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-[10.5px] leading-relaxed text-[var(--text-soft)]">{entry.content}</p>
                    </div>
                  ))}
                  {(memory ?? []).length === 0 && (
                    <p className="py-8 text-center text-[10px] text-[var(--text-faint)]">No memory entries yet.</p>
                  )}
                </div>
              </div>
            </div>
          )}

          {tab === "mcp" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-[14px] font-semibold text-[var(--text)]">MCP servers</h2>
                  <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Model Context Protocol servers start only on explicit connection.</p>
                </div>
                <button type="button" onClick={() => setAddingMcp(true)} className="btn"><Plus size={13} /> Add server</button>
              </div>
              {(mcp ?? []).length === 0 ? (
                <div className="panel-soft p-8 text-center">
                  <Network size={22} className="mx-auto mb-3 text-[var(--text-faint)]" />
                  <p className="text-[11px] text-[var(--text-faint)]">No MCP servers configured.</p>
                </div>
              ) : (
                (mcp ?? []).map((server) => (
                  <div key={server.id} className="panel p-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-[12px] font-semibold text-[var(--text)]">{server.name}</span>
                          <span className={cn("rounded-full px-2 py-0.5 text-[8.5px] font-semibold", server.status === "connected" ? "bg-emerald-500/10 text-emerald-400" : "bg-slate-500/10 text-slate-400")}>{server.status}</span>
                        </div>
                        <div className="mt-1 truncate font-mono text-[9px] text-[var(--text-faint)]">{server.command} {server.args.join(" ")}</div>
                        {server.tools.length > 0 && <div className="mt-2 text-[9.5px] text-[var(--text-faint)]">{server.tools.length} tools discovered</div>}
                        {server.last_error && <div className="mt-2 rounded bg-rose-500/5 px-2 py-1.5 text-[9px] text-rose-400">{server.last_error}</div>}
                      </div>
                      <button type="button" onClick={() => connectMcp(server)} disabled={connectingMcp === server.id} className="btn">
                        {connectingMcp === server.id ? <Loader2 size={12} className="animate-spin" /> : <Plug size={12} />} Connect
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {tab === "data" && (
            <div className="space-y-4">
              <div>
                <h2 className="text-[14px] font-semibold text-[var(--text)]">Data and audit</h2>
                <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Application data lives outside the installation directory.</p>
              </div>
              <div className="panel p-4">
                <div className="label mb-2">Data directory</div>
                <div className="rounded-lg bg-[var(--panel-soft)] px-3 py-2.5 font-mono text-[10px] text-[var(--text-soft)]">{settings.data_dir || "Detecting…"}</div>
                <div className="mt-3 grid gap-2 sm:grid-cols-3">
                  {[
                    ["Database", "SQLite · WAL"],
                    ["Secrets", "Encrypted at rest"],
                    ["Backups", "Before file edits"],
                  ].map(([label, value]) => (
                    <div key={label} className="rounded-lg bg-[var(--panel-soft)] p-2.5">
                      <div className="text-[8.5px] uppercase tracking-wider text-[var(--text-faint)]">{label}</div>
                      <div className="mt-1 text-[10.5px] text-[var(--text-soft)]">{value}</div>
                    </div>
                  ))}
                </div>
              </div>
              <div className="panel overflow-hidden">
                <div className="border-b border-[var(--border)] px-4 py-3">
                  <div className="text-[11.5px] font-semibold text-[var(--text)]">Audit log</div>
                  <div className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">Recent security-relevant actions</div>
                </div>
                <div className="max-h-72 overflow-y-auto p-2">
                  {(audit ?? []).slice(0, 40).map((event) => (
                    <div key={event.id} className="flex items-center justify-between gap-3 rounded-lg px-2 py-1.5 hover:bg-[var(--panel-soft)]">
                      <div className="flex min-w-0 items-center gap-2">
                        <ShieldCheck size={11} className="shrink-0 text-[var(--text-faint)]" />
                        <span className="font-mono text-[9.5px] text-[var(--text-soft)]">{event.action}</span>
                        <span className="truncate text-[9px] text-[var(--text-faint)]">{event.resource}</span>
                      </div>
                      <span className="shrink-0 text-[8.5px] text-[var(--text-faint)]">{relativeTime(event.created_at)}</span>
                    </div>
                  ))}
                  {(audit ?? []).length === 0 && <p className="py-6 text-center text-[10px] text-[var(--text-faint)]">No audit events yet.</p>}
                </div>
              </div>
              <div className="panel p-4">
                <div className="label mb-2">Integration status</div>
                <div className="space-y-2 text-[10.5px]">
                  {[
                    ["Providers", "Real endpoint discovery and encrypted credentials", true],
                    ["Skills", "Local SKILL.md discovery and import", true],
                    ["MCP", "Explicit stdio server connections", true],
                    ["Browser automation", "Scheduled for Phase 6", false],
                    ["Windows Computer Use", "Scheduled for Phase 6", false],
                    ["Marketplace", "Foundation only; no fake listings", false],
                  ].map(([name, detail, ready]) => (
                    <div key={String(name)} className="flex items-center justify-between rounded-lg bg-[var(--panel-soft)] px-3 py-2">
                      <span className="text-[var(--text-soft)]">{name}</span>
                      <span className="flex items-center gap-1.5 text-[9px] text-[var(--text-faint)]">
                        {ready ? <Check size={10} className="text-emerald-400" /> : <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />}
                        {detail}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
          {tab === "diagnostics" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-[14px] font-semibold text-[var(--text)]">Diagnostics</h2>
                  <p className="mt-0.5 text-[10.5px] text-[var(--text-faint)]">Backend status, runtime paths, and recent service logs.</p>
                </div>
                <button type="button" onClick={() => void loadDiagnostics()} disabled={diagnosticsLoading} className="btn">
                  {diagnosticsLoading ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />} Refresh
                </button>
              </div>
              {!diagnostics ? (
                <div className="panel-soft p-8 text-center">
                  <Activity size={22} className="mx-auto mb-3 text-[var(--text-faint)]" />
                  <p className="text-[11px] text-[var(--text-faint)]">Run a diagnostic check to inspect the local runtime.</p>
                </div>
              ) : (
                <>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="panel p-3.5">
                      <div className="label mb-1">Backend</div>
                      <div className={cn("flex items-center gap-1.5 text-[11px] font-medium", diagnostics.backend.healthy ? "text-emerald-400" : "text-rose-400")}>
                        <span className={cn("h-1.5 w-1.5 rounded-full", diagnostics.backend.healthy ? "bg-emerald-400" : "bg-rose-400")} />
                        {diagnostics.backend.healthy ? "Healthy" : "Unreachable"}
                      </div>
                      <div className="mt-1 truncate font-mono text-[9px] text-[var(--text-faint)]">{diagnostics.backend.origin || "not started"}</div>
                    </div>
                    <div className="panel p-3.5">
                      <div className="label mb-1">Runtime</div>
                      <div className="text-[11px] font-medium text-[var(--text-soft)]">{diagnostics.packaged ? "Packaged" : "Development"}</div>
                      <div className="mt-1 text-[9px] text-[var(--text-faint)]">
                        {diagnostics.backend.running ? `process ${diagnostics.backend.pid ?? "running"}` : "no backend process"}
                      </div>
                    </div>
                    <div className="panel p-3.5">
                      <div className="label mb-1">Models</div>
                      <div className="text-[11px] font-medium text-[var(--text-soft)]">{availableModels.length} available</div>
                      <div className="mt-1 text-[9px] text-[var(--text-faint)]">{(providers ?? []).filter((provider) => provider.enabled).length} providers enabled</div>
                    </div>
                  </div>
                  <div className="panel p-4">
                    <div className="label mb-2">Paths</div>
                    <div className="space-y-1.5 font-mono text-[9.5px] text-[var(--text-faint)]">
                      <div className="break-all">Data: {diagnostics.dataDir || "unknown"}</div>
                      <div className="break-all">Backend log: {diagnostics.backend.logPath || "unavailable"}</div>
                    </div>
                  </div>
                  <div className="panel overflow-hidden">
                    <div className="border-b border-[var(--border)] px-4 py-3">
                      <div className="text-[11.5px] font-semibold text-[var(--text)]">Backend log</div>
                      <div className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">Last 4 KB captured by the desktop shell</div>
                    </div>
                    <pre className="max-h-72 overflow-auto bg-[#050706] p-3 font-mono text-[9px] leading-relaxed text-[var(--text-faint)]">
                      {diagnostics.backend.logTail || "(empty)"}
                    </pre>
                  </div>
                </>
              )}
              <div className="panel-soft p-3.5 text-[10px] leading-relaxed text-[var(--text-faint)]">
                <div className="mb-1 font-medium text-[var(--text-soft)]">How to read this panel</div>
                A provider is unavailable when its endpoint cannot be reached or its models are not installed.
                A model cannot be loaded when discovery did not mark it available. A tool pauses when the command
                permission mode requires approval. Backend errors are preserved in the log above.
              </div>
            </div>
          )}
        </div>
      </div>
      {addingProvider && <AddProviderModal onClose={() => setAddingProvider(false)} />}
      {addingMcp && <AddMcpModal onClose={() => setAddingMcp(false)} />}
    </div>
  );
}
