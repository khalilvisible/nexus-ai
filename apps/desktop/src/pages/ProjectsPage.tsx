import { ArrowRight, FolderGit2, FolderOpen, FolderPlus, Loader2, Trash2, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import type { Project } from "../lib/types";
import { relativeTime } from "../lib/utils";

function AddProjectModal({ onClose }: { onClose: () => void }) {
  const { refreshProjects, toast } = useApp();
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [description, setDescription] = useState("");
  const [create, setCreate] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pick = async () => {
    if (!window.nexus?.selectDirectory) return;
    const selected = await window.nexus.selectDirectory();
    if (selected) setPath(selected);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await api<Project>("/api/projects", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim() || path.split(/[\\/]/).filter(Boolean).pop() || "New project",
          path: path.trim(),
          description: description.trim(),
          create_if_missing: create,
        }),
      });
      await refreshProjects();
      toast("Project added to NEXUS", "success");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add project");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/55 p-4 backdrop-blur-sm" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <form onSubmit={submit} className="panel w-full max-w-lg p-5 animate-slide-up">
        <div className="mb-4 flex items-start justify-between">
          <div>
            <div className="label mb-1 text-[var(--accent)]">Workspace</div>
            <h2 className="text-[17px] font-semibold text-[var(--text)]">Add a project</h2>
            <p className="mt-1 text-[11.5px] text-[var(--text-soft)]">NEXUS will only operate inside this directory.</p>
          </div>
          <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-[var(--text-faint)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text)]">
            <X size={15} />
          </button>
        </div>
        <div className="space-y-3">
          <label className="block">
            <span className="label mb-1.5 block">Display name</span>
            <input className="input" value={name} onChange={(event) => setName(event.target.value)} placeholder="My application" />
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Project directory</span>
            <div className="flex gap-2">
              <input className="input" value={path} onChange={(event) => setPath(event.target.value)} placeholder="C:\Projects\my-app" required />
              {window.nexus?.selectDirectory && (
                <button type="button" onClick={pick} className="btn shrink-0">
                  <FolderOpen size={14} /> Browse
                </button>
              )}
            </div>
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Description <span className="normal-case text-[var(--text-faint)]">(optional)</span></span>
            <textarea className="input min-h-[70px] resize-y" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="What is this project for?" />
          </label>
          <label className="flex items-center gap-2 text-[11.5px] text-[var(--text-soft)]">
            <input type="checkbox" checked={create} onChange={(event) => setCreate(event.target.checked)} className="accent-emerald-500" />
            Create the directory if it does not exist
          </label>
          {error && <div className="rounded-lg border border-rose-500/20 bg-rose-500/10 px-3 py-2 text-[11px] text-rose-400">{error}</div>}
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="btn">Cancel</button>
          <button type="submit" disabled={saving || !path.trim()} className="btn btn-primary">
            {saving ? <Loader2 size={13} className="animate-spin" /> : <FolderPlus size={13} />} Add project
          </button>
        </div>
      </form>
    </div>
  );
}

export function ProjectsPage() {
  const { projects, setActiveProjectId, refreshProjects, toast } = useApp();
  const [adding, setAdding] = useState(false);
  const navigate = useNavigate();

  const remove = async (project: Project) => {
    if (!window.confirm(`Remove "${project.name}" from NEXUS? Files on disk will not be deleted.`)) return;
    try {
      await api(`/api/projects/${project.id}`, { method: "DELETE" });
      await refreshProjects();
      toast("Project removed from NEXUS", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not remove project", "error");
    }
  };

  return (
    <div className="h-full overflow-y-auto">
      <PageHeader
        eyebrow="Workspace"
        title="Projects"
        description="Local directories NEXUS can inspect, edit, test, and build."
        actions={
          <button type="button" onClick={() => setAdding(true)} className="btn btn-primary">
            <FolderPlus size={14} /> Add project
          </button>
        }
      />
      <div className="p-6">
        {projects.length === 0 ? (
          <div className="panel">
            <EmptyState
              icon={FolderGit2}
              title="No projects connected"
              description="Add a local folder to give NEXUS a real workspace. Your files stay on disk and are never uploaded."
              action={<button type="button" onClick={() => setAdding(true)} className="btn btn-primary"><FolderPlus size={14} /> Add your first project</button>}
            />
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {projects.map((project) => (
              <article key={project.id} className="panel group flex flex-col p-4 transition hover:border-[var(--border-strong)]">
                <div className="mb-3 flex items-start justify-between">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)]">
                    <FolderGit2 size={18} />
                  </div>
                  <button
                    type="button"
                    onClick={() => remove(project)}
                    className="rounded-md p-1.5 text-[var(--text-faint)] opacity-0 transition hover:bg-rose-500/10 hover:text-rose-400 group-hover:opacity-100"
                    title="Remove project"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
                <h3 className="truncate text-[14px] font-semibold text-[var(--text)]">{project.name}</h3>
                <p className="mt-1 line-clamp-2 min-h-[32px] text-[11px] leading-relaxed text-[var(--text-soft)]">
                  {project.description || "No description provided."}
                </p>
                <div className="mt-3 truncate rounded-lg bg-[var(--panel-soft)] px-2.5 py-2 font-mono text-[9.5px] text-[var(--text-faint)]" title={project.path}>
                  {project.path}
                </div>
                <div className="mt-3 flex items-center justify-between border-t border-[var(--border)] pt-3">
                  <span className="text-[10px] text-[var(--text-faint)]">Updated {relativeTime(project.updated_at)}</span>
                  <button
                    type="button"
                    onClick={() => {
                      setActiveProjectId(project.id);
                      navigate("/chat");
                    }}
                    className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--accent)] transition hover:gap-2"
                  >
                    Open workspace <ArrowRight size={12} />
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
      {adding && <AddProjectModal onClose={() => setAdding(false)} />}
    </div>
  );
}
