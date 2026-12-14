import { Boxes, Check, ExternalLink, Gamepad2, Loader2, Play, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../context/AppContext";
import { useApi } from "../hooks/useApi";
import { api } from "../lib/api";
import type { GameEngine, GameScaffoldResult, McpPreset } from "../lib/types";

export function GameStudioPage() {
  const { activeProject, toast } = useApp();
  const { data: engines } = useApi<GameEngine[]>("/api/games/engines");
  const { data: presets } = useApi<McpPreset[]>("/api/mcp/presets");
  const [engineId, setEngineId] = useState("godot");
  const [templateId, setTemplateId] = useState("");
  const [name, setName] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [result, setResult] = useState<GameScaffoldResult | null>(null);

  const engine = engines?.find((item) => item.id === engineId) ?? engines?.[0];
  const templates = useMemo(
    () => Object.entries(engine?.templates ?? {}),
    [engine?.templates]
  );
  const selectedTemplate = templateId || templates[0]?.[0] || "";
  const enginePresets = (presets ?? []).filter((preset) =>
    engine?.mcp_presets.includes(preset.id)
  );

  const generate = async () => {
    if (!activeProject || !engine || !selectedTemplate) return;
    setGenerating(true);
    try {
      const payload = await api<GameScaffoldResult>("/api/games/scaffold", {
        method: "POST",
        body: JSON.stringify({
          project_id: activeProject.id,
          engine: engine.id,
          template: selectedTemplate,
          name,
          overwrite,
        }),
      });
      setResult(payload);
      toast(`Generated ${payload.files.length} files for ${engine.name}`, "success");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not generate the game", "error");
    } finally {
      setGenerating(false);
    }
  };

  const addPreset = async (preset: McpPreset) => {
    try {
      await api("/api/mcp", {
        method: "POST",
        body: JSON.stringify({
          name: preset.name,
          command: preset.command,
          args: preset.args,
          env: preset.env,
          permissions: preset.permissions,
        }),
      });
      toast(`${preset.name} added to MCP servers. Connect it in Settings.`, "success");
    } catch (error) {
      toast(error instanceof Error ? error.message : "Could not add MCP preset", "error");
    }
  };

  if (!activeProject) {
    return (
      <div className="flex h-full flex-col">
        <PageHeader
          eyebrow="Game Studio"
          title="3D Game Creator"
          description="Generate complete 3D projects for Godot, Unity, and Blender, then drive the engine through MCP."
        />
        <EmptyState
          icon={Gamepad2}
          title="Select a project first"
          description="Game Studio writes the project into the active workspace. Add or select a project to continue."
          action={<Link to="/projects" className="btn btn-primary">Open projects</Link>}
        />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        eyebrow="Game Studio"
        title="3D Game Creator"
        description="Generate a playable 3D game or asset pack in the active project, then let the agent customize it through engine MCP servers."
        actions={
          <Link to="/files" className="btn">
            <Boxes size={13} /> Project files
          </Link>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        <div className="grid gap-4 xl:grid-cols-[1.25fr_0.75fr]">
          <div className="space-y-4">
            <section className="panel p-4">
              <h2 className="text-[13px] font-semibold text-[var(--text)]">1. Choose an engine</h2>
              <p className="mt-1 text-[10.5px] text-[var(--text-faint)]">
                Each engine generates a complete project skeleton with gameplay scripts and an MCP integration path.
              </p>
              <div className="mt-3 grid gap-2 sm:grid-cols-3">
                {(engines ?? []).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setEngineId(item.id);
                      setTemplateId("");
                    }}
                    className={`rounded-xl border p-3 text-left transition ${
                      engine?.id === item.id
                        ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                        : "border-[var(--border)] bg-[var(--panel-soft)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <div className="flex items-center gap-2">
                      <Gamepad2 size={15} className="text-[var(--accent)]" />
                      <span className="text-[12px] font-semibold text-[var(--text)]">{item.name}</span>
                    </div>
                    <p className="mt-1.5 line-clamp-2 text-[10px] leading-relaxed text-[var(--text-faint)]">
                      {item.description}
                    </p>
                  </button>
                ))}
              </div>
            </section>

            {engine && (
              <section className="panel p-4">
                <h2 className="text-[13px] font-semibold text-[var(--text)]">2. Configure the project</h2>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <label className="block">
                    <span className="label mb-1.5 block">Template</span>
                    <select
                      className="input"
                      value={selectedTemplate}
                      onChange={(event) => setTemplateId(event.target.value)}
                    >
                      {templates.map(([value, label]) => (
                        <option key={value} value={value}>{label}</option>
                      ))}
                    </select>
                  </label>
                  <label className="block">
                    <span className="label mb-1.5 block">Project name</span>
                    <input
                      className="input"
                      value={name}
                      onChange={(event) => setName(event.target.value)}
                      placeholder="NEXUS Orb Runner"
                    />
                  </label>
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-2 text-[10.5px] text-[var(--text-soft)]">
                    <input
                      type="checkbox"
                      checked={overwrite}
                      onChange={(event) => setOverwrite(event.target.checked)}
                    />
                    Overwrite existing generated files
                  </label>
                  <span className="text-[10px] text-[var(--text-faint)]">
                    Target: <span className="font-mono">{activeProject.path}</span>
                  </span>
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={generate}
                    disabled={generating || !selectedTemplate}
                    className="btn btn-primary"
                  >
                    {generating ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
                    Generate 3D project
                  </button>
                  <span className="self-center text-[10px] text-[var(--text-faint)]">
                    Requirements: {engine.requirements.join(" · ")}
                  </span>
                </div>
              </section>
            )}

            {result && (
              <section className="panel p-4">
                <div className="flex items-center gap-2">
                  <Check size={15} className="text-emerald-400" />
                  <h2 className="text-[13px] font-semibold text-[var(--text)]">{result.name} generated</h2>
                </div>
                <p className="mt-1 text-[10.5px] text-[var(--text-faint)]">
                  {result.files.length} files written into the active project.
                </p>
                <div className="mt-3 rounded-lg bg-[var(--panel-soft)] p-3">
                  <div className="label mb-1.5">Run command</div>
                  <code className="font-mono text-[10px] text-[var(--accent)]">{result.run_command}</code>
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  <div>
                    <div className="label mb-1.5">Generated files</div>
                    <ul className="space-y-1 font-mono text-[9.5px] text-[var(--text-soft)]">
                      {result.files.map((file) => <li key={file}>{file}</li>)}
                    </ul>
                  </div>
                  <div>
                    <div className="label mb-1.5">Next steps</div>
                    <ol className="list-decimal space-y-1 pl-4 text-[10px] text-[var(--text-soft)]">
                      {result.next_steps.map((step) => <li key={step}>{step}</li>)}
                    </ol>
                  </div>
                </div>
                <div className="mt-3 space-y-1">
                  {result.checks.map((check) => (
                    <div key={check} className="flex items-center gap-1.5 text-[10px] text-[var(--text-faint)]">
                      {check.startsWith("WARNING") ? <span className="text-amber-400">!</span> : <Check size={11} className="text-emerald-400" />}
                      {check}
                    </div>
                  ))}
                </div>
              </section>
            )}
          </div>

          <div className="space-y-4">
            <section className="panel p-4">
              <h2 className="text-[13px] font-semibold text-[var(--text)]">Engine MCP</h2>
              <p className="mt-1 text-[10.5px] leading-relaxed text-[var(--text-faint)]">
                Add the matching MCP server, install the engine plugin, then connect it in Settings. The agent can use the
                namespaced tools during runs.
              </p>
              <div className="mt-3 space-y-2">
                {enginePresets.map((preset) => (
                  <div key={preset.id} className="rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-[11px] font-semibold text-[var(--text)]">{preset.name}</div>
                        <p className="mt-1 text-[9.5px] leading-relaxed text-[var(--text-faint)]">{preset.description}</p>
                      </div>
                      <button type="button" onClick={() => addPreset(preset)} className="btn h-7 shrink-0 py-0 text-[10px]">
                        <Play size={11} /> Add
                      </button>
                    </div>
                    <code className="mt-2 block truncate rounded bg-[var(--bg)] px-2 py-1.5 font-mono text-[9px] text-[var(--accent)]">
                      {preset.command} {preset.args.join(" ")}
                    </code>
                    <a
                      href={preset.docs}
                      onClick={(event) => {
                        event.preventDefault();
                        if (window.nexus?.openExternal) window.nexus.openExternal(preset.docs);
                        else window.open(preset.docs, "_blank", "noopener,noreferrer");
                      }}
                      className="mt-2 inline-flex items-center gap-1 text-[9.5px] text-[var(--accent)] hover:underline"
                    >
                      Setup guide <ExternalLink size={10} />
                    </a>
                  </div>
                ))}
                {enginePresets.length === 0 && (
                  <p className="text-[10px] text-[var(--text-faint)]">No MCP preset is registered for this engine.</p>
                )}
              </div>
            </section>

            <section className="panel p-4">
              <h2 className="text-[13px] font-semibold text-[var(--text)]">How generation works</h2>
              <ul className="mt-2 space-y-2 text-[10px] leading-relaxed text-[var(--text-soft)]">
                <li><strong className="text-[var(--text)]">Godot</strong> writes a complete project: scene, scripts, materials, HUD, and camera. Open it and press F5.</li>
                <li><strong className="text-[var(--text)]">Unity</strong> writes gameplay scripts plus an Editor builder that creates the scene through the Unity menu.</li>
                <li><strong className="text-[var(--text)]">Blender</strong> writes a bpy script that builds a lit scene and exports a GLB asset pack.</li>
                <li><strong className="text-[var(--text)]">MCP</strong> tools are exposed to the agent as <code className="font-mono text-[var(--accent)]">mcp:&lt;server&gt;:&lt;tool&gt;</code>.</li>
              </ul>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}
