import { FolderOpen, Loader2, Puzzle, Search, ShieldCheck, Sparkles, Upload } from "lucide-react";
import { useMemo, useState } from "react";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../context/AppContext";
import { useApi } from "../hooks/useApi";
import { api } from "../lib/api";
import type { Skill } from "../lib/types";
import { cn } from "../lib/utils";

export function SkillsPage() {
  const { activeProject, toast } = useApp();
  const path = activeProject
    ? `/api/skills?project_id=${encodeURIComponent(activeProject.id)}`
    : "/api/skills";
  const { data: skills, loading, reload } = useApi<Skill[]>(path);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [importPath, setImportPath] = useState("");
  const [importing, setImporting] = useState(false);

  const categories = useMemo(
    () => ["all", ...Array.from(new Set((skills ?? []).map((skill) => skill.category)))],
    [skills]
  );
  const filtered = (skills ?? []).filter(
    (skill) =>
      (category === "all" || skill.category === category) &&
      (!search || `${skill.name} ${skill.description}`.toLowerCase().includes(search.toLowerCase()))
  );

  const toggle = async (skill: Skill) => {
    try {
      await api(`/api/skills/${encodeURIComponent(skill.id)}/enable?enabled=${!skill.enabled}`, {
        method: "POST",
      });
      await reload();
      toast(`${skill.name} ${skill.enabled ? "disabled" : "enabled"}`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not update skill", "error");
    }
  };

  const importSkill = async () => {
    if (!importPath.trim()) return;
    setImporting(true);
    try {
      await api("/api/skills/import", {
        method: "POST",
        body: JSON.stringify({ path: importPath.trim() }),
      });
      setImportPath("");
      await reload();
      toast("Skill imported", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not import skill", "error");
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="h-full overflow-y-auto">
      <PageHeader
        eyebrow="Extensions"
        title="Skills"
        description="Reusable instruction packages that teach agents specialized workflows."
        actions={
          <div className="flex items-center gap-2">
            <input
              value={importPath}
              onChange={(event) => setImportPath(event.target.value)}
              placeholder="/path/to/skill-folder"
              className="input h-8 w-64 text-[10.5px]"
            />
            <button type="button" onClick={importSkill} disabled={importing || !importPath} className="btn">
              {importing ? <Loader2 size={13} className="animate-spin" /> : <Upload size={13} />} Import
            </button>
          </div>
        }
      />
      <div className="p-6">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--text-faint)]" />
            <input value={search} onChange={(event) => setSearch(event.target.value)} className="input w-56 pl-7 text-[10.5px]" placeholder="Search skills…" />
          </div>
          <div className="flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-0.5">
            {categories.map((item) => (
              <button
                key={item}
                type="button"
                onClick={() => setCategory(item)}
                className={cn("rounded-md px-2.5 py-1 text-[10px] font-medium capitalize transition", category === item ? "bg-[var(--panel-strong)] text-[var(--text)]" : "text-[var(--text-faint)] hover:text-[var(--text-soft)]")}
              >
                {item}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 py-10 text-[10.5px] text-[var(--text-faint)]"><Loader2 size={13} className="animate-spin" /> Loading skills</div>
        ) : filtered.length === 0 ? (
          <div className="panel">
            <EmptyState
              icon={Puzzle}
              title="No skills found"
              description="Import a folder containing SKILL.md to add a reusable agent skill."
              action={
                <button type="button" onClick={() => document.querySelector<HTMLInputElement>("input[placeholder='/path/to/skill-folder']")?.focus()} className="btn">
                  <FolderOpen size={13} /> Import a skill
                </button>
              }
            />
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {filtered.map((skill) => (
              <article key={skill.id} className="panel flex flex-col p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)]">
                    <Sparkles size={16} />
                  </div>
                  <button
                    type="button"
                    onClick={() => toggle(skill)}
                    className={cn(
                      "relative h-5 w-9 rounded-full border transition",
                      skill.enabled ? "border-emerald-500/30 bg-emerald-500/20" : "border-[var(--border)] bg-[var(--panel-strong)]"
                    )}
                    title={skill.enabled ? "Disable skill" : "Enable skill"}
                  >
                    <span className={cn("absolute top-0.5 h-3.5 w-3.5 rounded-full transition", skill.enabled ? "left-[18px] bg-emerald-400" : "left-0.5 bg-[var(--text-faint)]")} />
                  </button>
                </div>
                <h3 className="mt-3 text-[13px] font-semibold text-[var(--text)]">{skill.name}</h3>
                <p className="mt-1 line-clamp-3 min-h-[48px] text-[10.5px] leading-relaxed text-[var(--text-soft)]">{skill.description}</p>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  <span className="chip">{skill.category}</span>
                  <span className="chip font-mono">v{skill.version}</span>
                  <span className="chip">{skill.source}</span>
                </div>
                {skill.permissions.length > 0 && (
                  <div className="mt-2.5 flex items-start gap-1.5 rounded-lg bg-[var(--panel-soft)] px-2.5 py-2">
                    <ShieldCheck size={11} className="mt-0.5 shrink-0 text-[var(--text-faint)]" />
                    <span className="text-[9px] leading-relaxed text-[var(--text-faint)]">
                      Permissions: {skill.permissions.join(", ")}
                    </span>
                  </div>
                )}
                <div className="mt-auto flex items-center justify-between border-t border-[var(--border)] pt-3 text-[9px] text-[var(--text-faint)]">
                  <span className="truncate font-mono" title={skill.path}>{skill.path.split(/[\\/]/).slice(-2, -1)[0] ?? "skill"}</span>
                  <span>{skill.enabled ? "Active" : "Disabled"}</span>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
