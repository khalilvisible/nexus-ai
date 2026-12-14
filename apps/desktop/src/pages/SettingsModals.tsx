import { Loader2, Plus, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import type { McpPreset } from "../lib/types";

export function AddProviderModal({ onClose }: { onClose: () => void }) {
  const { refreshModels, toast } = useApp();
  const [form, setForm] = useState({
    name: "",
    kind: "openai_compatible",
    base_url: "",
    api_key: "",
    is_local: false,
  });
  const [saving, setSaving] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    try {
      await api("/api/providers", { method: "POST", body: JSON.stringify(form) });
      await refreshModels();
      toast("Provider added", "success");
      onClose();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not add provider", "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm"
      onMouseDown={(event) => event.target === event.currentTarget && onClose()}
    >
      <form onSubmit={submit} className="panel w-full max-w-md p-5 animate-slide-up">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-[16px] font-semibold text-[var(--text)]">Add provider</h2>
          <button type="button" onClick={onClose} className="rounded p-1.5 text-[var(--text-faint)] hover:bg-[var(--panel-strong)]">
            <X size={15} />
          </button>
        </div>
        <div className="space-y-3">
          <label className="block">
            <span className="label mb-1.5 block">Name</span>
            <input className="input" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="My OpenAI endpoint" required />
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Adapter</span>
            <select className="input" value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value })}>
              <option value="openai_compatible">OpenAI compatible</option>
              <option value="ollama">Ollama</option>
              <option value="gemini">Google Gemini</option>
              <option value="anthropic">Anthropic (native)</option>
            </select>
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Base URL</span>
            <input className="input font-mono text-[11px]" value={form.base_url} onChange={(event) => setForm({ ...form, base_url: event.target.value })} placeholder="http://127.0.0.1:1234" required />
          </label>
          <label className="block">
            <span className="label mb-1.5 block">API key <span className="normal-case text-[var(--text-faint)]">(stored encrypted)</span></span>
            <input type="password" className="input" value={form.api_key} onChange={(event) => setForm({ ...form, api_key: event.target.value })} placeholder="Optional for local endpoints" />
          </label>
          <label className="flex items-center gap-2 text-[11px] text-[var(--text-soft)]">
            <input type="checkbox" checked={form.is_local} onChange={(event) => setForm({ ...form, is_local: event.target.checked })} className="accent-emerald-500" />
            Local endpoint
          </label>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="btn">Cancel</button>
          <button type="submit" disabled={saving} className="btn btn-primary">
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Plus size={13} />} Add provider
          </button>
        </div>
      </form>
    </div>
  );
}

export function AddMcpModal({ onClose }: { onClose: () => void }) {
  const { toast } = useApp();
  const [form, setForm] = useState({ name: "", command: "", args: "", env: "" });
  const [saving, setSaving] = useState(false);
  const [presets, setPresets] = useState<McpPreset[]>([]);
  const [presetId, setPresetId] = useState("");
  const activePreset = presets.find((preset) => preset.id === presetId);

  useEffect(() => {
    api<McpPreset[]>("/api/mcp/presets")
      .then(setPresets)
      .catch(() => setPresets([]));
  }, []);

  const applyPreset = (id: string) => {
    setPresetId(id);
    const preset = presets.find((item) => item.id === id);
    if (!preset) return;
    setForm({
      name: preset.name,
      command: preset.command,
      args: preset.args.join(" "),
      env: Object.entries(preset.env)
        .map(([key, value]) => `${key}=${value}`)
        .join("\n"),
    });
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    try {
      const env: Record<string, string> = {};
      for (const line of form.env.split("\n")) {
        const [key, ...rest] = line.split("=");
        if (key?.trim() && rest.length) env[key.trim()] = rest.join("=");
      }
      await api("/api/mcp", {
        method: "POST",
        body: JSON.stringify({
          name: form.name,
          command: form.command,
          args: form.args.split(/\s+/).filter(Boolean),
          env,
          permissions: activePreset?.permissions ?? [],
        }),
      });
      toast("MCP server configured", "success");
      onClose();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not add MCP server", "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm"
      onMouseDown={(event) => event.target === event.currentTarget && onClose()}
    >
      <form onSubmit={submit} className="panel w-full max-w-md p-5 animate-slide-up">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-[16px] font-semibold text-[var(--text)]">Configure MCP server</h2>
            <p className="mt-0.5 text-[10px] text-[var(--text-faint)]">Servers only start when you explicitly connect them.</p>
          </div>
          <button type="button" onClick={onClose} className="rounded p-1.5 text-[var(--text-faint)] hover:bg-[var(--panel-strong)]">
            <X size={15} />
          </button>
        </div>
        <div className="space-y-3">
          <label className="block">
            <span className="label mb-1.5 block">Game-engine preset</span>
            <select className="input" value={presetId} onChange={(event) => applyPreset(event.target.value)}>
              <option value="">Manual configuration</option>
              {presets.map((preset) => (
                <option key={preset.id} value={preset.id}>{preset.name}</option>
              ))}
            </select>
          </label>
          {activePreset && (
            <p className="rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] px-2.5 py-2 text-[9.5px] leading-relaxed text-[var(--text-faint)]">
              {activePreset.setup}
            </p>
          )}
          <label className="block">
            <span className="label mb-1.5 block">Name</span>
            <input className="input" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} required />
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Command</span>
            <input className="input font-mono text-[11px]" value={form.command} onChange={(event) => setForm({ ...form, command: event.target.value })} placeholder="npx" required />
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Arguments</span>
            <input className="input font-mono text-[11px]" value={form.args} onChange={(event) => setForm({ ...form, args: event.target.value })} placeholder="-y @modelcontextprotocol/server-filesystem" />
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Environment <span className="normal-case text-[var(--text-faint)]">(one KEY=VALUE per line)</span></span>
            <textarea className="input min-h-[72px] font-mono text-[10px]" value={form.env} onChange={(event) => setForm({ ...form, env: event.target.value })} />
          </label>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="btn">Cancel</button>
          <button type="submit" disabled={saving} className="btn btn-primary">
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Plus size={13} />} Save server
          </button>
        </div>
      </form>
    </div>
  );
}
