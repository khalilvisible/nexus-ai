import {
  Bot,
  Command,
  Files,
  LayoutDashboard,
  MessageSquare,
  Search,
  Settings,
  Sparkles,
  TerminalSquare,
  Workflow,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import type { SlashCommand } from "../lib/types";
import { cn } from "../lib/utils";

const destinations = [
  { label: "Open dashboard", hint: "Overview", icon: LayoutDashboard, to: "/" },
  { label: "Open AI workspace", hint: "Chat", icon: MessageSquare, to: "/chat" },
  { label: "Open project explorer", hint: "Files", icon: Files, to: "/files" },
  { label: "Open agent monitor", hint: "Agents", icon: Bot, to: "/agents" },
  { label: "Open workflows", hint: "Automation", icon: Workflow, to: "/workflows" },
  { label: "Open skills", hint: "Extensions", icon: Sparkles, to: "/skills" },
  { label: "Open terminal", hint: "Shell", icon: TerminalSquare, to: "/terminal" },
  { label: "Open settings", hint: "Configuration", icon: Settings, to: "/settings" },
];

export function CommandPalette() {
  const { commandOpen, setCommandOpen } = useApp();
  const [commands, setCommands] = useState<SlashCommand[]>([]);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (!commandOpen) return;
    setQuery("");
    setSelected(0);
    window.setTimeout(() => inputRef.current?.focus(), 30);
    api<SlashCommand[]>("/api/commands")
      .then(setCommands)
      .catch(() => setCommands([]));
  }, [commandOpen]);

  const items = useMemo(() => {
    const normalized = query.toLowerCase().trim();
    const nav = destinations.map((item) => ({ ...item, kind: "nav" as const }));
    const slash = commands.map((command) => ({
      label: command.name,
      hint: command.description,
      command,
      kind: "command" as const,
      icon: Command,
    }));
    const combined = [...nav, ...slash];
    if (!normalized) return combined;
    return combined.filter((item) =>
      `${item.label} ${item.hint}`.toLowerCase().includes(normalized)
    );
  }, [commands, query]);

  useEffect(() => setSelected(0), [query]);

  if (!commandOpen) return null;

  const run = (item: (typeof items)[number]) => {
    setCommandOpen(false);
    if (item.kind === "nav") navigate(item.to);
    else navigate(`/chat?command=${encodeURIComponent(item.command.name)}`);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/55 px-4 pt-[12vh] backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) setCommandOpen(false);
      }}
    >
      <div className="panel w-full max-w-[620px] overflow-hidden animate-slide-up">
        <div className="flex items-center gap-3 border-b border-[var(--border)] px-4 py-3">
          <Search size={16} className="text-[var(--text-faint)]" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                setSelected((value) => Math.min(value + 1, items.length - 1));
              }
              if (event.key === "ArrowUp") {
                event.preventDefault();
                setSelected((value) => Math.max(value - 1, 0));
              }
              if (event.key === "Enter" && items[selected]) {
                event.preventDefault();
                run(items[selected]);
              }
              if (event.key === "Escape") setCommandOpen(false);
            }}
            placeholder="Search commands, destinations, and actions…"
            className="flex-1 border-0 bg-transparent text-[13.5px] text-[var(--text)] outline-none placeholder:text-[var(--text-faint)]"
          />
          <span className="kbd">Esc</span>
        </div>
        <div className="max-h-[420px] overflow-y-auto p-2">
          {items.length === 0 && (
            <div className="px-3 py-10 text-center text-[12px] text-[var(--text-faint)]">
              No matching commands.
            </div>
          )}
          {items.map((item, index) => {
            const Icon = item.icon;
            return (
              <button
                key={`${item.kind}-${item.label}`}
                type="button"
                onMouseEnter={() => setSelected(index)}
                onClick={() => run(item)}
                className={cn(
                  "flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left transition",
                  selected === index ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--panel-strong)]"
                )}
              >
                <div
                  className={cn(
                    "flex h-7 w-7 items-center justify-center rounded-lg border border-[var(--border)] bg-[var(--panel-soft)]",
                    selected === index ? "text-[var(--accent)]" : "text-[var(--text-faint)]"
                  )}
                >
                  <Icon size={14} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-[12.5px] font-medium text-[var(--text)]">
                    {item.label}
                    {item.kind === "command" && item.command.agent_mode && (
                      <span className="rounded bg-[var(--accent-soft)] px-1.5 py-0.5 text-[9px] font-semibold text-[var(--accent)]">
                        AGENT
                      </span>
                    )}
                  </div>
                  <div className="truncate text-[10.5px] text-[var(--text-faint)]">{item.hint}</div>
                </div>
                {item.kind === "command" && (
                  <span className="font-mono text-[9px] uppercase tracking-wider text-[var(--text-faint)]">
                    {item.command.category}
                  </span>
                )}
              </button>
            );
          })}
        </div>
        <div className="flex items-center justify-between border-t border-[var(--border)] px-4 py-2">
          <span className="text-[10px] text-[var(--text-faint)]">NEXUS command system</span>
          <div className="flex items-center gap-3 text-[10px] text-[var(--text-faint)]">
            <span className="flex items-center gap-1"><span className="kbd">↑↓</span> navigate</span>
            <span className="flex items-center gap-1"><span className="kbd">↵</span> run</span>
          </div>
        </div>
      </div>
    </div>
  );
}
