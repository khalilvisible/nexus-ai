import {
  Bot,
  ChevronDown,
  ChevronLeft,
  Files,
  FolderGit2,
  Gamepad2,
  LayoutDashboard,
  MessageSquare,
  Network,
  Plus,
  Radar,
  Settings,
  Sparkles,
  TerminalSquare,
  Workflow,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useApp } from "../context/AppContext";
import { cn } from "../lib/utils";

const navigation = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/chat", label: "AI Workspace", icon: MessageSquare },
  { to: "/files", label: "Project Explorer", icon: Files },
  { to: "/games", label: "Game Studio", icon: Gamepad2 },
  { to: "/agents", label: "Agent Monitor", icon: Bot },
  { to: "/workflows", label: "Workflows", icon: Workflow },
  { to: "/intelligence", label: "Intelligence", icon: Radar },
  { to: "/hub", label: "Model Hub", icon: Network },
  { to: "/skills", label: "Skills", icon: Sparkles },
  { to: "/terminal", label: "Terminal", icon: TerminalSquare },
];

function ProjectSwitcher() {
  const { projects, activeProject, setActiveProjectId } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    const close = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-2.5 rounded-xl border border-[var(--border)] bg-[var(--panel-soft)] p-2.5 text-left transition hover:border-[var(--border-strong)]"
      >
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]">
          <FolderGit2 size={15} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-[var(--text-faint)]">Workspace</div>
          <div className="truncate text-[12px] font-semibold text-[var(--text)]">
            {activeProject?.name ?? "No project"}
          </div>
        </div>
        <ChevronDown size={13} className={cn("text-[var(--text-faint)] transition", open && "rotate-180")} />
      </button>
      {open && (
        <div className="absolute left-0 right-0 top-[calc(100%+6px)] z-30 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--panel)] p-1.5 shadow-2xl">
          <div className="max-h-56 overflow-y-auto">
            {projects.length === 0 && (
              <div className="px-2.5 py-3 text-[11px] text-[var(--text-faint)]">No projects yet.</div>
            )}
            {projects.map((project) => (
              <button
                key={project.id}
                type="button"
                onClick={() => {
                  setActiveProjectId(project.id);
                  setOpen(false);
                }}
                className={cn(
                  "flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[12px] text-[var(--text-soft)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text)]",
                  project.id === activeProject?.id && "bg-[var(--accent-soft)] text-[var(--accent)]"
                )}
              >
                <FolderGit2 size={13} />
                <span className="truncate">{project.name}</span>
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              navigate("/projects");
            }}
            className="mt-1 flex w-full items-center gap-2 rounded-lg border-t border-[var(--border)] px-2.5 py-2 text-[11.5px] text-[var(--text-soft)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text)]"
          >
            <Plus size={13} /> Add project
          </button>
        </div>
      )}
    </div>
  );
}

export function Sidebar() {
  const { activeProject, models, agents, toast } = useApp();
  const [collapsed, setCollapsed] = useState(false);
  const navigate = useNavigate();

  if (collapsed) {
    return (
      <button
        type="button"
        onClick={() => setCollapsed(false)}
        className="flex w-9 shrink-0 flex-col items-center border-r border-[var(--border)] bg-[var(--bg-elevated)] py-3 text-[var(--text-faint)] transition hover:text-[var(--text)]"
        aria-label="Open sidebar"
      >
        <ChevronLeft size={14} className="rotate-180" />
      </button>
    );
  }

  return (
    <aside className="flex w-[248px] shrink-0 flex-col border-r border-[var(--border)] bg-[var(--bg-elevated)]">
      <div className="px-3 pb-3 pt-3">
        <ProjectSwitcher />
      </div>

      <div className="px-3">
        <button
          type="button"
          onClick={() => {
            navigate("/chat");
          }}
          className="btn btn-primary w-full justify-start py-2"
        >
          <Plus size={14} /> New session
        </button>
      </div>

      <nav className="mt-5 flex-1 space-y-0.5 px-2.5">
        <div className="label mb-2 px-2">Workspace</div>
        {navigation.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) => cn("sidebar-item", isActive && "sidebar-item-active")}
          >
            <Icon size={15} strokeWidth={1.8} />
            {label}
          </NavLink>
        ))}
        <div className="label mb-2 mt-5 px-2">System</div>
        <NavLink
          to="/settings"
          className={({ isActive }) => cn("sidebar-item", isActive && "sidebar-item-active")}
        >
          <Settings size={15} strokeWidth={1.8} />
          Settings
        </NavLink>
      </nav>

      <div className="border-t border-[var(--border)] p-3">
        <button
            type="button"
            onClick={() =>
              toast(
                `${models.filter((model) => model.available).length} live models · ${agents.length} specialist agents`,
                "info"
              )
            }
            className="mb-2 flex w-full items-center justify-between rounded-lg bg-[var(--panel-soft)] px-2.5 py-2 text-left"
          >
            <span className="flex items-center gap-2 text-[10.5px] text-[var(--text-soft)]">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.5)]" />
              Runtime online
            </span>
            <span className="font-mono text-[9.5px] text-[var(--text-faint)]">
              {models.filter((model) => model.available).length} models
            </span>
          </button>
        <div className="flex items-center justify-between px-1">
          <span className="truncate font-mono text-[9px] text-[var(--text-faint)]" title={activeProject?.path}>
            {activeProject?.path ?? "No workspace selected"}
          </span>
          <button
            type="button"
            onClick={() => setCollapsed(true)}
            className="rounded p-1 text-[var(--text-faint)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text)]"
            aria-label="Collapse sidebar"
          >
            <ChevronLeft size={13} />
          </button>
        </div>
      </div>
    </aside>
  );
}
