import {
  ChevronDown,
  ChevronRight,
  File,
  FileCode2,
  FileJson,
  FileText,
  Folder,
  FolderOpen,
  GitBranch,
  Loader2,
  Plus,
  RefreshCw,
  Save,
  Search,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../context/AppContext";
import { useApi } from "../hooks/useApi";
import { api } from "../lib/api";
import type { FileNode, FileRead } from "../lib/types";
import { cn, formatBytes, relativeTime } from "../lib/utils";

function fileIcon(name: string) {
  if (/\.(json|ya?ml|toml)$/.test(name)) return FileJson;
  if (/\.(ts|tsx|js|jsx|py|rs|go|c|cpp|cs|ps1|sh)$/.test(name)) return FileCode2;
  if (/\.(md|txt|log)$/.test(name)) return FileText;
  return File;
}

function TreeNode({
  node,
  depth,
  expanded,
  toggle,
  selected,
  onSelect,
}: {
  node: FileNode;
  depth: number;
  expanded: Set<string>;
  toggle: (path: string) => void;
  selected: string | null;
  onSelect: (path: string) => void;
}) {
  const isDir = node.type === "directory";
  const isOpen = expanded.has(node.path);
  const Icon = isDir ? (isOpen ? FolderOpen : Folder) : fileIcon(node.name);
  return (
    <div>
      <button
        type="button"
        onClick={() => (isDir ? toggle(node.path) : onSelect(node.path))}
        className={cn(
          "flex w-full items-center gap-1.5 rounded-md py-1 pr-2 text-left transition",
          selected === node.path ? "bg-[var(--accent-soft)] text-[var(--accent)]" : "text-[var(--text-soft)] hover:bg-[var(--panel-strong)] hover:text-[var(--text)]"
        )}
        style={{ paddingLeft: 8 + depth * 13 }}
      >
        {isDir ? (
          isOpen ? <ChevronDown size={11} className="shrink-0 text-[var(--text-faint)]" /> : <ChevronRight size={11} className="shrink-0 text-[var(--text-faint)]" />
        ) : (
          <span className="w-[11px]" />
        )}
        <Icon size={13} className={cn("shrink-0", isDir ? "text-amber-400/70" : "text-[var(--text-faint)]")} />
        <span className="truncate text-[11px]">{node.name}</span>
      </button>
      {isDir && isOpen && node.children?.map((child) => (
        <TreeNode
          key={child.path}
          node={child}
          depth={depth + 1}
          expanded={expanded}
          toggle={toggle}
          selected={selected}
          onSelect={onSelect}
        />
      ))}
    </div>
  );
}

export function FilesPage() {
  const { activeProject, toast } = useApp();
  const treePath = activeProject ? `/api/projects/${activeProject.id}/files` : null;
  const { data: tree, loading, reload: reloadTree } = useApi<FileNode>(treePath);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string | null>(null);
  const [file, setFile] = useState<FileRead | null>(null);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [tab, setTab] = useState<"files" | "git">("files");
  const [search, setSearch] = useState("");
  const [newPath, setNewPath] = useState("");
  const [creating, setCreating] = useState(false);
  const gitPath = activeProject ? `/api/projects/${activeProject.id}/git` : null;
  const { data: git, reload: reloadGit } = useApi<{ initialized: boolean; branch: string; status: string; diff: string; log: string[] }>(gitPath);

  useEffect(() => {
    if (!tree) return;
    setExpanded((current) => new Set([...current, ""]));
  }, [tree]);

  const toggle = useCallback((path: string) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  }, []);

  const openFile = useCallback(async (path: string) => {
    if (!activeProject) return;
    try {
      const data = await api<FileRead>(
        `/api/projects/${activeProject.id}/files/read?path=${encodeURIComponent(path)}`
      );
      setFile(data);
      setDraft(data.content);
      setSelected(path);
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not open file", "error");
    }
  }, [activeProject, toast]);

  const save = useCallback(async () => {
    if (!activeProject || !file) return;
    setSaving(true);
    try {
      await api(`/api/projects/${activeProject.id}/files/write`, {
        method: "PUT",
        body: JSON.stringify({ path: file.path, content: draft, create_backup: true }),
      });
      setFile({ ...file, content: draft });
      reloadTree();
      reloadGit();
      toast("File saved with a backup", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not save file", "error");
    } finally {
      setSaving(false);
    }
  }, [activeProject, draft, file, reloadGit, reloadTree, toast]);

  const create = async () => {
    if (!activeProject || !newPath.trim()) return;
    setCreating(true);
    try {
      if (newPath.endsWith("/")) {
        await api(`/api/projects/${activeProject.id}/files/mkdir`, {
          method: "POST",
          body: JSON.stringify({ path: newPath }),
        });
      } else {
        await api(`/api/projects/${activeProject.id}/files/write`, {
          method: "PUT",
          body: JSON.stringify({ path: newPath, content: "", create_backup: false }),
        });
      }
      setNewPath("");
      await reloadTree();
      toast("Created", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not create path", "error");
    } finally {
      setCreating(false);
    }
  };

  const remove = async () => {
    if (!activeProject || !file) return;
    if (!window.confirm(`Delete "${file.path}"? This cannot be undone.`)) return;
    try {
      await api(
        `/api/projects/${activeProject.id}/files?path=${encodeURIComponent(file.path)}&confirm=true`,
        { method: "DELETE" }
      );
      setFile(null);
      setSelected(null);
      await reloadTree();
      toast("File deleted", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not delete file", "error");
    }
  };

  const filteredTree = useMemo(() => {
    if (!tree || !search.trim()) return tree;
    const query = search.toLowerCase();
    const filter = (node: FileNode): FileNode | null => {
      const children = node.children
        ?.map(filter)
        .filter((child): child is FileNode => Boolean(child));
      if (node.name.toLowerCase().includes(query) || children?.length) {
        return { ...node, children: children ?? null };
      }
      return null;
    };
    return filter(tree);
  }, [tree, search]);

  if (!activeProject) {
    return (
      <div className="h-full overflow-y-auto">
        <PageHeader eyebrow="Workspace" title="Project Explorer" description="Browse, edit, and safely save project files." />
        <div className="p-6">
          <div className="panel">
            <EmptyState icon={FolderOpen} title="No project selected" description="Add and select a project to browse its files." />
          </div>
        </div>
      </div>
    );
  }

  const dirty = file !== null && draft !== file.content;

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        eyebrow="Workspace"
        title="Project Explorer"
        description={activeProject.path}
        actions={
          <>
            <button type="button" onClick={() => { void reloadTree(); void reloadGit(); }} className="btn">
              <RefreshCw size={13} /> Refresh
            </button>
            <button type="button" onClick={() => save()} disabled={!dirty || saving} className="btn btn-primary">
              {saving ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />} Save
            </button>
          </>
        }
      />
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[292px] shrink-0 flex-col border-r border-[var(--border)] bg-[var(--bg-elevated)]">
          <div className="flex items-center gap-1 border-b border-[var(--border)] p-2">
            {(["files", "git"] as const).map((item) => (
              <button
                key={item}
                type="button"
                onClick={() => setTab(item)}
                className={cn("flex flex-1 items-center justify-center gap-1.5 rounded-md py-1.5 text-[10.5px] font-medium capitalize transition", tab === item ? "bg-[var(--panel-strong)] text-[var(--text)]" : "text-[var(--text-faint)] hover:text-[var(--text-soft)]")}
              >
                {item === "git" ? <GitBranch size={11} /> : <Folder size={11} />} {item}
              </button>
            ))}
          </div>
          {tab === "files" ? (
            <>
              <div className="border-b border-[var(--border)] p-2">
                <div className="relative">
                  <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--text-faint)]" />
                  <input value={search} onChange={(event) => setSearch(event.target.value)} className="input pl-7 text-[10.5px]" placeholder="Filter files…" />
                </div>
              </div>
              <div className="flex-1 overflow-y-auto p-2">
                {loading ? (
                  <div className="flex items-center gap-2 px-2 py-4 text-[10px] text-[var(--text-faint)]"><Loader2 size={12} className="animate-spin" /> Loading files</div>
                ) : filteredTree?.children?.length ? (
                  <>
                    <TreeNode node={{ ...filteredTree, name: activeProject.name, path: "" }} depth={0} expanded={expanded} toggle={toggle} selected={selected} onSelect={openFile} />
                  </>
                ) : (
                  <p className="px-2 py-6 text-center text-[10px] text-[var(--text-faint)]">No files found.</p>
                )}
              </div>
              <div className="border-t border-[var(--border)] p-2">
                <div className="flex gap-1.5">
                  <input value={newPath} onChange={(event) => setNewPath(event.target.value)} onKeyDown={(event) => event.key === "Enter" && create()} className="input text-[10px]" placeholder="src/new-file.ts or folder/" />
                  <button type="button" onClick={create} disabled={creating || !newPath} className="btn h-8 w-8 shrink-0 p-0" title="Create file or folder">
                    {creating ? <Loader2 size={12} className="animate-spin" /> : <Plus size={13} />}
                  </button>
                </div>
              </div>
            </>
          ) : (
            <div className="flex-1 overflow-y-auto p-3">
              {git?.initialized ? (
                <div className="space-y-3">
                  <div className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-2.5">
                    <GitBranch size={13} className="text-[var(--accent)]" />
                    <span className="font-mono text-[10.5px] text-[var(--text-soft)]">{git.branch}</span>
                  </div>
                  <div>
                    <div className="label mb-1.5">Status</div>
                    <pre className="max-h-52 overflow-auto rounded-lg bg-black/20 p-2.5 font-mono text-[9.5px] leading-relaxed text-[var(--text-soft)]">{git.status || "Working tree clean"}</pre>
                  </div>
                  <div>
                    <div className="label mb-1.5">Diff</div>
                    <pre className="max-h-52 overflow-auto rounded-lg bg-black/20 p-2.5 font-mono text-[9.5px] leading-relaxed text-[var(--text-soft)]">{git.diff || "No unstaged changes"}</pre>
                  </div>
                  <div>
                    <div className="label mb-1.5">Recent commits</div>
                    <div className="space-y-1">
                      {git.log.map((line) => {
                        const [hash, author, date, subject] = line.split("\x1f");
                        return (
                          <div key={line} className="rounded-md bg-[var(--panel-soft)] px-2.5 py-2">
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-[9px] text-[var(--accent)]">{hash}</span>
                              <span className="truncate text-[10px] text-[var(--text-soft)]">{subject}</span>
                            </div>
                            <div className="mt-0.5 text-[8.5px] text-[var(--text-faint)]">{author} · {date}</div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>
              ) : (
                <p className="px-2 py-8 text-center text-[10.5px] leading-relaxed text-[var(--text-faint)]">This folder is not a Git repository. NEXUS can still work with the files.</p>
              )}
            </div>
          )}
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          {file ? (
            <>
              <div className="flex h-[38px] shrink-0 items-center justify-between border-b border-[var(--border)] bg-[var(--bg-elevated)] px-3">
                <div className="flex min-w-0 items-center gap-2">
                  {(() => { const Icon = fileIcon(file.path); return <Icon size={13} className="text-[var(--text-faint)]" />; })()}
                  <span className="truncate font-mono text-[10.5px] text-[var(--text-soft)]">{file.path}</span>
                  {dirty && <span className="rounded bg-amber-500/10 px-1.5 py-0.5 text-[8.5px] font-semibold text-amber-400">UNSAVED</span>}
                </div>
                <div className="flex items-center gap-3 text-[9px] text-[var(--text-faint)]">
                  <span>{formatBytes(file.size)}</span>
                  <span>Modified {relativeTime(new Date(file.modified_at * 1000).toISOString())}</span>
                  <button type="button" onClick={remove} className="rounded p-1 transition hover:bg-rose-500/10 hover:text-rose-400" title="Delete file">
                    <Trash2 size={12} />
                  </button>
                </div>
              </div>
              <div className="flex min-h-0 flex-1 bg-[#080b0a] font-mono text-[11.5px] leading-[1.65]">
                <div className="w-[52px] shrink-0 select-none overflow-hidden border-r border-white/5 bg-white/[0.02] py-3 text-right text-[10px] leading-[1.65] text-white/20">
                  {draft.split("\n").map((_, index) => (
                    <div key={index} className="pr-3">{index + 1}</div>
                  ))}
                </div>
                <textarea
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
                      event.preventDefault();
                      void save();
                    }
                    if (event.key === "Tab") {
                      event.preventDefault();
                      const target = event.currentTarget;
                      const start = target.selectionStart;
                      const end = target.selectionEnd;
                      setDraft(`${draft.slice(0, start)}  ${draft.slice(end)}`);
                      requestAnimationFrame(() => {
                        target.selectionStart = target.selectionEnd = start + 2;
                      });
                    }
                  }}
                  spellCheck={false}
                  className="min-h-0 flex-1 resize-none overflow-auto whitespace-pre bg-transparent p-3 text-[var(--text)] outline-none"
                />
              </div>
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center">
              <EmptyState icon={FileCode2} title="Select a file" description="Choose a file from the explorer to inspect or edit it. Saves create a backup before writing." />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
