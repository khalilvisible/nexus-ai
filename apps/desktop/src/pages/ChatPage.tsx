import {
  Activity,
  ArrowUp,
  Bot,
  Check,
  ChevronDown,
  CircleDot,
  CornerDownLeft,
  Files,
  ListChecks,
  Loader2,
  MessageSquare,
  Paperclip,
  Plus,
  RefreshCw,
  Sparkles,
  Square,
  Trash2,
  Wand2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Markdown } from "../components/Markdown";
import { StatusBadge } from "../components/StatusBadge";
import { useApp } from "../context/AppContext";
import { useApi, usePolling } from "../hooks/useApi";
import { api, streamChat } from "../lib/api";
import type {
  AgentRun,
  CommandResult,
  Message,
  Session,
  SlashCommand,
} from "../lib/types";
import { cn, relativeTime, shortId } from "../lib/utils";

type Mode = "chat" | "agent" | "plan";

interface LocalMessage {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
  ephemeral?: boolean;
}

function ModeIcon({ mode }: { mode: Mode }) {
  if (mode === "chat") return <MessageSquare size={12} />;
  if (mode === "plan") return <ListChecks size={12} />;
  return <Bot size={12} />;
}

function MessageBubble({
  message,
  onRetry,
}: {
  message: Message | LocalMessage;
  onRetry?: (content: string) => void;
}) {
  const isUser = message.role === "user";
  const isError = message.role === "error";
  return (
    <div className={cn("group flex w-full gap-3", isUser ? "justify-end" : "justify-start")}>
      {!isUser && (
        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] text-[var(--accent)]">
          {isError ? <X size={13} /> : <Sparkles size={13} />}
        </div>
      )}
      <div className={cn("min-w-0 max-w-[86%]", isUser && "max-w-[76%]")}>
        {isUser ? (
          <div className="rounded-2xl rounded-br-md border border-[color-mix(in_srgb,var(--accent)_22%,var(--border))] bg-[var(--accent-soft)] px-4 py-2.5">
            <p className="whitespace-pre-wrap text-[12.5px] leading-relaxed text-[var(--text)]">{message.content}</p>
          </div>
        ) : (
          <div
            className={cn(
              "rounded-2xl border px-4 py-3",
              isError
                ? "border-rose-500/20 bg-rose-500/[0.06]"
                : "border-[var(--border)] bg-[var(--panel)]"
            )}
          >
            <Markdown content={message.content} />
          </div>
        )}
        <div className={cn("mt-1 flex items-center gap-2 px-1", isUser ? "justify-end" : "justify-start")}>
          <span className="text-[9px] text-[var(--text-faint)]">
            {"created_at" in message ? relativeTime(message.created_at) : "just now"}
          </span>
          {isUser && onRetry && (
            <button
              type="button"
              onClick={() => onRetry(message.content)}
              className="text-[9px] text-[var(--text-faint)] opacity-0 transition hover:text-[var(--accent)] group-hover:opacity-100"
            >
              Edit & retry
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function ToolEvent({ event }: { event: AgentRun["events"][number] }) {
  const payload = event.payload;
  const tool = String(payload.tool ?? "");
  const ok = payload.ok;
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 font-mono text-[10px] text-[var(--text-soft)]">
          <CircleDot size={10} className="text-[var(--accent)]" />
          {tool || event.type}
        </span>
        {typeof ok === "boolean" && (
          <span className={cn("text-[9px]", ok ? "text-emerald-400" : "text-rose-400")}>
            {ok ? "ok" : "failed"}
          </span>
        )}
      </div>
      {typeof payload.output === "string" && payload.output && (
        <pre className="mt-1.5 max-h-24 overflow-auto whitespace-pre-wrap font-mono text-[9.5px] leading-relaxed text-[var(--text-faint)]">
          {payload.output.slice(0, 800)}
        </pre>
      )}
      {typeof payload.reason === "string" && (
        <p className="mt-1 text-[10px] text-amber-400">{payload.reason}</p>
      )}
    </div>
  );
}

function ApprovalCard({
  run,
  onDecided,
}: {
  run: AgentRun;
  onDecided: () => void;
}) {
  const { toast } = useApp();
  const approvalEvent = [...run.events].reverse().find((event) => event.type === "approval_required");
  const approvalId = approvalEvent?.payload.approval_id as string | undefined;
  const args = (approvalEvent?.payload.arguments ?? {}) as Record<string, unknown>;
  const [busy, setBusy] = useState(false);

  const decide = async (approved: boolean) => {
    if (!approvalId) return;
    setBusy(true);
    try {
      await api(`/api/agents/approvals/${approvalId}/decision`, {
        method: "POST",
        body: JSON.stringify({ approved, reason: approved ? "Approved by user" : "Denied by user" }),
      });
      toast(approved ? "Command approved" : "Command denied", approved ? "success" : "info");
      onDecided();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not record decision", "error");
    } finally {
      setBusy(false);
    }
  };

  if (!approvalId) return null;
  return (
    <div className="mb-3 rounded-xl border border-amber-500/25 bg-amber-500/[0.06] p-3.5">
      <div className="flex items-start gap-2.5">
        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-500/10 text-amber-400">
          <Sparkles size={13} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[11.5px] font-semibold text-[var(--text)]">Command approval required</div>
          <p className="mt-0.5 text-[10.5px] text-[var(--text-soft)]">
            NEXUS paused before running a command outside the safe list.
          </p>
          <pre className="mt-2 overflow-x-auto rounded-lg bg-black/25 p-2.5 font-mono text-[10.5px] text-amber-200">
            {String(args.command ?? JSON.stringify(args, null, 2))}
          </pre>
          <div className="mt-2.5 flex gap-2">
            <button type="button" disabled={busy} onClick={() => decide(true)} className="btn btn-primary">
              <Check size={12} /> Approve once
            </button>
            <button type="button" disabled={busy} onClick={() => decide(false)} className="btn">
              <X size={12} /> Deny
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ChatPage() {
  const {
    activeProject,
    agents,
    models,
    refreshAgents,
    toast,
    pendingPrompt,
    setPendingPrompt,
  } = useApp();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const [activeSessionId, setActiveSessionId] = useState<string | null>(() => localStorage.getItem("nexus.activeSession"));
  const [mode, setMode] = useState<Mode>("agent");
  const [agentId, setAgentId] = useState("orchestrator");
  const [modelId, setModelId] = useState("");
  const [value, setValue] = useState("");
  const [sending, setSending] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [liveAssistant, setLiveAssistant] = useState("");
  const [pendingUser, setPendingUser] = useState<LocalMessage | null>(null);
  const [localMessages, setLocalMessages] = useState<LocalMessage[]>([]);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [rightTab, setRightTab] = useState<"run" | "plan" | "events">("run");
  const [slashIndex, setSlashIndex] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const completedRunRef = useRef<string | null>(null);

  const sessionsParams = new URLSearchParams({ include_messages: "false" });
  if (activeProject) sessionsParams.set("project_id", activeProject.id);
  const sessionsPath = `/api/sessions?${sessionsParams.toString()}`;
  const {
    data: sessions,
    loading: sessionsLoading,
    reload: reloadSessions,
  } = useApi<Session[]>(sessionsPath);
  const sessionPath = activeSessionId ? `/api/sessions/${activeSessionId}` : null;
  const { data: session, reload: reloadSession } = useApi<Session>(sessionPath);
  const { data: commands } = useApi<SlashCommand[]>("/api/commands");
  const runPath = activeRunId ? `/api/agents/runs/${activeRunId}` : null;
  const { data: activeRun } = usePolling<AgentRun>(runPath, 1500, Boolean(activeRunId));

  const selectedModel = models.find((model) => model.id === modelId) ?? null;
  const slashQuery = value.startsWith("/") && !value.slice(1).includes(" ") ? value.slice(1).toLowerCase() : "";
  const slashMatches = useMemo(
    () =>
      value.startsWith("/")
        ? (commands ?? []).filter((command) => command.name.toLowerCase().includes(slashQuery)).slice(0, 6)
        : [],
    [commands, slashQuery, value]
  );

  useEffect(() => {
    localStorage.setItem("nexus.activeSession", activeSessionId ?? "");
  }, [activeSessionId]);

  useEffect(() => {
    if (!sessions || activeSessionId) return;
    setActiveSessionId(sessions[0]?.id ?? null);
  }, [sessions, activeSessionId]);

  useEffect(() => {
    if (session?.model_id) setModelId(session.model_id);
  }, [session?.model_id]);

  useEffect(() => {
    if (!activeRun) return;
    if (activeRun.status === "waiting_approval" && rightTab !== "run") setRightTab("run");
    if (["completed", "failed", "cancelled"].includes(activeRun.status) && completedRunRef.current !== activeRun.id) {
      completedRunRef.current = activeRun.id;
      setPendingUser(null);
      reloadSession();
      reloadSessions();
      refreshAgents();
    }
  }, [activeRun, reloadSession, reloadSessions, refreshAgents, rightTab]);

  const executeCommand = useCallback(
    async (raw: string) => {
      const [name, ...rest] = raw.trim().split(/\s+/);
      const args = rest.join(" ");
      setSending(true);
      try {
        const result = await api<CommandResult>("/api/commands/execute", {
          method: "POST",
          body: JSON.stringify({
            command: name,
            args,
            project_id: activeProject?.id,
            session_id: activeSessionId,
          }),
        });
        if (result.agent_prompt) {
          const run = await api<AgentRun>("/api/agents/runs", {
            method: "POST",
            body: JSON.stringify({
              project_id: activeProject?.id,
              session_id: activeSessionId,
              agent_id: agentId,
              goal: result.agent_prompt,
              model_id: modelId || null,
            }),
          });
          setActiveSessionId(run.session_id);
          setActiveRunId(run.id);
          setPendingUser({ id: crypto.randomUUID(), role: "user", content: result.agent_prompt });
          setRightTab("run");
          reloadSessions();
          return;
        }
        setLocalMessages((current) => [
          ...current,
          { id: crypto.randomUUID(), role: "assistant", content: result.message, ephemeral: true },
        ]);
        if (result.open === "files") navigate("/files");
        if (result.open === "agents") navigate("/agents");
        if (result.open === "settings") navigate("/settings");
        if (result.open === "workflows") navigate("/workflows");
        if (result.open === "hub") navigate("/hub");
      } catch (err) {
        toast(err instanceof Error ? err.message : "Command failed", "error");
      } finally {
        setSending(false);
      }
    },
    [activeProject?.id, activeSessionId, agentId, modelId, reloadSessions, toast]
  );

  useEffect(() => {
    const command = searchParams.get("command");
    if (command) {
      setSearchParams({}, { replace: true });
      void executeCommand(command);
    }
  }, [searchParams, setSearchParams, executeCommand]);

  useEffect(() => {
    const prompt = searchParams.get("prompt") ?? pendingPrompt;
    if (prompt) {
      setSearchParams({}, { replace: true });
      setPendingPrompt(null);
      setValue(prompt);
      setMode("agent");
      window.setTimeout(() => textareaRef.current?.focus(), 50);
    }
  }, [searchParams, pendingPrompt, setSearchParams, setPendingPrompt]);

  const startAgent = useCallback(
    async (goal: string, runMode: Mode = mode) => {
      if (!goal.trim()) return;
      setSending(true);
      setPendingUser({ id: crypto.randomUUID(), role: "user", content: goal });
      try {
        const prefixed =
          runMode === "plan"
            ? `Create a detailed implementation plan only. Do not edit files or run commands. Goal: ${goal}`
            : goal;
        const run = await api<AgentRun>("/api/agents/runs", {
          method: "POST",
          body: JSON.stringify({
            project_id: activeProject?.id,
            session_id: activeSessionId,
            agent_id: agentId,
            goal: prefixed,
            model_id: modelId || null,
          }),
        });
        setActiveSessionId(run.session_id);
        setActiveRunId(run.id);
        setRightTab("run");
        setValue("");
        reloadSessions();
      } catch (err) {
        setPendingUser(null);
        toast(err instanceof Error ? err.message : "Could not start agent", "error");
      } finally {
        setSending(false);
      }
    },
    [activeProject?.id, activeSessionId, agentId, mode, modelId, reloadSessions, toast]
  );

  const sendChat = useCallback(
    async (text: string) => {
      if (!text.trim()) return;
      setStreaming(true);
      setPendingUser({ id: crypto.randomUUID(), role: "user", content: text });
      setLiveAssistant("");
      abortRef.current = new AbortController();
      const history = (session?.messages ?? [])
        .filter((message) => message.role === "user" || message.role === "assistant")
        .slice(-20)
        .map((message) => ({ role: message.role, content: message.content }));
      try {
        await streamChat(
          {
            session_id: activeSessionId,
            project_id: activeProject?.id,
            model_id: modelId || null,
            messages: [...history, { role: "user", content: text }],
          },
          (event) => {
            if (event.type === "delta") setLiveAssistant((current) => current + String(event.content ?? ""));
            if (event.type === "done" && event.session_id) setActiveSessionId(String(event.session_id));
            if (event.type === "error") throw new Error(String(event.message ?? "Stream failed"));
          },
          abortRef.current.signal
        );
        setPendingUser(null);
        setLiveAssistant("");
        setValue("");
        await reloadSession();
        reloadSessions();
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setLocalMessages((current) => [
            ...current,
            { id: crypto.randomUUID(), role: "error", content: err instanceof Error ? err.message : "Request failed" },
          ]);
        }
        setPendingUser(null);
        setLiveAssistant("");
      } finally {
        setStreaming(false);
      }
    },
    [activeProject?.id, activeSessionId, modelId, reloadSession, reloadSessions, session?.messages]
  );

  const runActive = Boolean(activeRun && ["queued", "running", "waiting_approval"].includes(activeRun.status));

  const submit = async () => {
    const text = value.trim();
    if (!text || sending || streaming) return;
    const exactCommand = (commands ?? []).some((command) => command.name === text);
    if (slashMatches.length && !exactCommand) {
      setValue(`${slashMatches[slashIndex]?.name ?? slashMatches[0].name} `);
      return;
    }
    if (runActive) {
      toast("Stop the current agent run before starting another", "info");
      return;
    }
    if (text.startsWith("/")) {
      setValue("");
      await executeCommand(text);
      return;
    }
    setValue("");
    if (mode === "chat") await sendChat(text);
    else await startAgent(text);
  };

  const stop = async () => {
    if (streaming) {
      abortRef.current?.abort();
      setStreaming(false);
      setLiveAssistant("");
      setPendingUser(null);
      return;
    }
    if (activeRunId) {
      try {
        await api(`/api/agents/runs/${activeRunId}/cancel`, { method: "POST" });
        toast("Agent cancellation requested", "info");
      } catch (err) {
        toast(err instanceof Error ? err.message : "Could not cancel agent", "error");
      }
    }
  };

  const deleteSession = async (id: string) => {
    if (!window.confirm("Delete this session and its conversation history?")) return;
    try {
      await api(`/api/sessions/${id}`, { method: "DELETE" });
      if (activeSessionId === id) setActiveSessionId(null);
      reloadSessions();
      toast("Session deleted", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not delete session", "error");
    }
  };

  const displayedMessages = useMemo(() => {
    const base: Array<Message | LocalMessage> = session?.messages ?? [];
    const extra: Array<Message | LocalMessage> = [...localMessages];
    if (pendingUser) extra.push(pendingUser);
    return [...base, ...extra];
  }, [session?.messages, localMessages, pendingUser]);

  const contextTokens = Math.max(1, Math.floor(displayedMessages.reduce((sum, item) => sum + item.content.length, 0) / 4));

  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-[238px] shrink-0 flex-col border-r border-[var(--border)] bg-[var(--bg-elevated)]">
        <div className="flex items-center justify-between border-b border-[var(--border)] px-3 py-3">
          <div>
            <div className="text-[11.5px] font-semibold text-[var(--text)]">Sessions</div>
            <div className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">{activeProject?.name ?? "No project"}</div>
          </div>
          <button
            type="button"
            onClick={() => {
              setActiveSessionId(null);
              setActiveRunId(null);
              setLocalMessages([]);
              setPendingUser(null);
              setValue("");
              textareaRef.current?.focus();
            }}
            className="flex h-7 w-7 items-center justify-center rounded-lg border border-[var(--border)] text-[var(--text-faint)] transition hover:border-[var(--border-strong)] hover:text-[var(--text)]"
            title="New session"
          >
            <Plus size={14} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-2">
          {sessionsLoading && (
            <div className="flex items-center gap-2 px-2 py-4 text-[10px] text-[var(--text-faint)]">
              <Loader2 size={12} className="animate-spin" /> Loading sessions
            </div>
          )}
          {(sessions ?? []).map((item) => (
            <div
              key={item.id}
              className={cn(
                "group mb-0.5 flex items-center gap-2 rounded-lg px-2.5 py-2 text-left transition",
                item.id === activeSessionId ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--panel-strong)]"
              )}
            >
              <button type="button" onClick={() => { setActiveSessionId(item.id); setActiveRunId(null); setLocalMessages([]); }} className="min-w-0 flex-1 text-left">
                <div className={cn("truncate text-[11px] font-medium", item.id === activeSessionId ? "text-[var(--accent)]" : "text-[var(--text-soft)]")}>
                  {item.title}
                </div>
                <div className="mt-0.5 text-[9px] text-[var(--text-faint)]">{relativeTime(item.updated_at)} · {item.mode}</div>
              </button>
              <button
                type="button"
                onClick={() => deleteSession(item.id)}
                className="rounded p-1 text-[var(--text-faint)] opacity-0 transition hover:text-rose-400 group-hover:opacity-100"
                title="Delete session"
              >
                <Trash2 size={11} />
              </button>
            </div>
          ))}
          {!sessionsLoading && (sessions ?? []).length === 0 && (
            <div className="px-2 py-8 text-center text-[10px] leading-relaxed text-[var(--text-faint)]">
              Sessions appear here after your first message.
            </div>
          )}
        </div>
        <div className="border-t border-[var(--border)] p-3">
          <button type="button" onClick={() => void executeCommand("/discover")} className="btn w-full justify-start text-[10.5px]">
            <RefreshCw size={12} /> Refresh models
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-[52px] shrink-0 items-center justify-between border-b border-[var(--border)] px-4">
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex items-center rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] p-0.5">
              {(["chat", "agent", "plan"] as Mode[]).map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setMode(item)}
                  className={cn(
                    "flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[10.5px] font-medium capitalize transition",
                    mode === item ? "bg-[var(--panel-strong)] text-[var(--text)]" : "text-[var(--text-faint)] hover:text-[var(--text-soft)]"
                  )}
                >
                  <ModeIcon mode={item} /> {item}
                </button>
              ))}
            </div>
            {session && (
              <span className="hidden items-center gap-1.5 text-[9.5px] text-[var(--text-faint)] sm:flex">
                <CircleDot size={9} className={session.status === "running" ? "animate-pulse-soft text-amber-400" : "text-emerald-400"} />
                {session.status} · {contextTokens.toLocaleString()} ctx tokens
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {mode !== "chat" && (
              <div className="relative hidden items-center md:flex">
                <select
                  value={agentId}
                  onChange={(event) => setAgentId(event.target.value)}
                  className="h-7 appearance-none rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] pl-2.5 pr-7 text-[10.5px] text-[var(--text-soft)] outline-none"
                >
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>{agent.name}</option>
                  ))}
                </select>
                <ChevronDown size={11} className="pointer-events-none absolute right-2 text-[var(--text-faint)]" />
              </div>
            )}
            <div className="relative hidden items-center lg:flex">
              <select
                value={modelId}
                onChange={(event) => setModelId(event.target.value)}
                className="h-7 max-w-[190px] appearance-none rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] pl-2.5 pr-7 text-[10.5px] text-[var(--text-soft)] outline-none"
              >
                <option value="">Auto route</option>
                {models.filter((model) => model.available).map((model) => (
                  <option key={model.id} value={model.id}>{model.display_name}</option>
                ))}
              </select>
              <ChevronDown size={11} className="pointer-events-none absolute right-2 text-[var(--text-faint)]" />
            </div>
            <button type="button" onClick={() => { reloadSession(); reloadSessions(); }} className="btn btn-ghost h-7 w-7 p-0" title="Refresh session">
              <RefreshCw size={12} />
            </button>
          </div>
        </div>

        <div className="relative min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col justify-end gap-4 px-5 py-6">
            {!session && displayedMessages.length === 0 && (
              <div className="flex flex-1 flex-col items-center justify-center py-16 text-center">
                <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-[var(--border)] bg-[var(--panel-soft)] text-[var(--accent)] shadow-glow">
                  <Wand2 size={24} strokeWidth={1.6} />
                </div>
                <h2 className="text-[20px] font-semibold tracking-[-0.025em] text-[var(--text)]">
                  What should NEXUS build?
                </h2>
                <p className="mt-2 max-w-md text-[12px] leading-relaxed text-[var(--text-soft)]">
                  Describe an outcome. NEXUS inspects the workspace, plans, edits real files, runs commands, and verifies the result.
                </p>
                <div className="mt-5 grid gap-2 sm:grid-cols-2">
                  {[
                    "Audit this project and create an implementation plan",
                    "Find and fix the highest-impact bug in the codebase",
                    "Add tests for the current API and run them",
                    "Document the architecture and setup steps",
                  ].map((suggestion) => (
                    <button
                      key={suggestion}
                      type="button"
                      onClick={() => { setValue(suggestion); setMode("agent"); textareaRef.current?.focus(); }}
                      className="rounded-xl border border-[var(--border)] bg-[var(--panel)] px-3 py-2.5 text-left text-[10.5px] leading-relaxed text-[var(--text-soft)] transition hover:border-[var(--border-strong)] hover:text-[var(--text)]"
                    >
                      {suggestion}
                    </button>
                  ))}
                </div>
                {models.filter((model) => model.available).length === 0 && (
                  <div className="mt-5 max-w-md rounded-xl border border-amber-500/20 bg-amber-500/[0.06] px-3.5 py-2.5 text-left text-[10.5px] leading-relaxed text-amber-200/80">
                    No live models yet. Open <span className="font-semibold">Settings → Providers</span>, connect Ollama or a cloud provider, then refresh models.
                  </div>
                )}
              </div>
            )}
            {session?.summary && (
              <details className="rounded-xl border border-[var(--border)] bg-[var(--panel-soft)] px-3.5 py-2.5 text-[10.5px]">
                <summary className="cursor-pointer select-none font-medium text-[var(--text-soft)]">
                  Earlier context summarized ({session.summary.length.toLocaleString()} characters)
                </summary>
                <div className="mt-2 whitespace-pre-wrap leading-relaxed text-[var(--text-faint)]">
                  {session.summary}
                </div>
              </details>
            )}
            {displayedMessages.map((message) => (
              <MessageBubble key={message.id} message={message} onRetry={(content) => { setValue(content); setMode("agent"); textareaRef.current?.focus(); }} />
            ))}
            {streaming && (
              <div className="flex w-full gap-3">
                <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[var(--border)] bg-[var(--panel-soft)] text-[var(--accent)]">
                  <Sparkles size={13} className="animate-pulse" />
                </div>
                <div className="min-w-0 flex-1 rounded-2xl border border-[var(--border)] bg-[var(--panel)] px-4 py-3">
                  {liveAssistant ? <Markdown content={liveAssistant} /> : (
                    <div className="flex items-center gap-2 text-[10.5px] text-[var(--text-faint)]">
                      <Loader2 size={12} className="animate-spin" /> NEXUS is thinking
                    </div>
                  )}
                </div>
              </div>
            )}
            {activeRun && runActive && (
              <div className="panel p-3.5">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]">
                      <Bot size={13} />
                    </div>
                    <div className="min-w-0">
                      <div className="truncate text-[11px] font-medium text-[var(--text)]">{activeRun.current_task || activeRun.goal}</div>
                      <div className="mt-0.5 text-[9.5px] text-[var(--text-faint)]">
                        {activeRun.model_id ?? "auto-routed"} · iteration {activeRun.metrics.iterations ?? 0}
                      </div>
                    </div>
                  </div>
                  <StatusBadge status={activeRun.status} />
                </div>
                <div className="mt-3 h-1 overflow-hidden rounded-full bg-[var(--panel-strong)]">
                  <div className="h-full rounded-full bg-[var(--accent)] transition-all duration-500" style={{ width: `${activeRun.progress}%` }} />
                </div>
                {activeRun.status === "waiting_approval" && <div className="mt-3"><ApprovalCard run={activeRun} onDecided={() => setActiveRunId(activeRun.id)} /></div>}
              </div>
            )}
          </div>
        </div>

        <div className="shrink-0 border-t border-[var(--border)] bg-[var(--bg-elevated)] px-4 pb-4 pt-3">
          <div className="mx-auto max-w-3xl">
            {slashMatches.length > 0 && (
              <div className="panel-soft absolute bottom-[148px] left-1/2 z-20 w-[min(620px,90vw)] -translate-x-1/2 overflow-hidden">
                {slashMatches.map((command, index) => (
                  <button
                    key={command.name}
                    type="button"
                    onMouseEnter={() => setSlashIndex(index)}
                    onClick={() => { setValue(`${command.name} `); setSlashIndex(0); textareaRef.current?.focus(); }}
                    className={cn("flex w-full items-center justify-between gap-3 px-3 py-2 text-left", index === slashIndex ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--panel-strong)]")}
                  >
                    <span className="font-mono text-[11px] text-[var(--text)]">{command.name}</span>
                    <span className="truncate text-[9.5px] text-[var(--text-faint)]">{command.description}</span>
                  </button>
                ))}
              </div>
            )}
            <div className="rounded-2xl border border-[var(--border)] bg-[var(--panel)] p-2 shadow-panel transition focus-within:border-[var(--border-strong)]">
              <textarea
                ref={textareaRef}
                value={value}
                onChange={(event) => {
                  setValue(event.target.value);
                  setSlashIndex(0);
                  event.target.style.height = "0px";
                  event.target.style.height = `${Math.min(180, event.target.scrollHeight)}px`;
                }}
                onKeyDown={(event) => {
                  if (event.key === "ArrowDown" && slashMatches.length) {
                    event.preventDefault();
                    setSlashIndex((index) => Math.min(index + 1, slashMatches.length - 1));
                  }
                  if (event.key === "ArrowUp" && slashMatches.length) {
                    event.preventDefault();
                    setSlashIndex((index) => Math.max(index - 1, 0));
                  }
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void submit();
                  }
                  if (event.key === "Escape") void stop();
                }}
                placeholder={mode === "chat" ? "Ask anything…" : "Describe the outcome. Use / for commands…"}
                rows={2}
                className="max-h-[180px] min-h-[44px] w-full resize-none border-0 bg-transparent px-3 py-2 text-[12.5px] leading-relaxed text-[var(--text)] outline-none placeholder:text-[var(--text-faint)]"
              />
              <div className="flex items-center justify-between gap-2 px-1 pb-0.5">
                <div className="flex items-center gap-1">
                  <label className="flex h-7 w-7 cursor-pointer items-center justify-center rounded-lg text-[var(--text-faint)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text)]" title="Attach a text file">
                    <Paperclip size={13} />
                    <input
                      type="file"
                      accept=".txt,.md,.json,.ts,.tsx,.js,.jsx,.py,.css,.html,.yml,.yaml"
                      className="hidden"
                      onChange={async (event) => {
                        const file = event.target.files?.[0];
                        if (!file) return;
                        if (file.size > 80_000) {
                          toast("Attachment is larger than 80 KB", "error");
                          return;
                        }
                        const text = await file.text();
                        setValue((current) => `${current}\n\nAttached file: ${file.name}\n\`\`\`\n${text}\n\`\`\``);
                        event.target.value = "";
                      }}
                    />
                  </label>
                  <button type="button" onClick={() => setMode(mode === "agent" ? "chat" : "agent")} className="flex h-7 items-center gap-1.5 rounded-lg px-2 text-[10px] text-[var(--text-faint)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text-soft)]">
                    <ModeIcon mode={mode} /> {mode}
                  </button>
                  <span className="hidden text-[9.5px] text-[var(--text-faint)] sm:inline">
                    {selectedModel ? selectedModel.display_name : "Auto route"}
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="hidden items-center gap-1 text-[9px] text-[var(--text-faint)] md:flex">
                    <CornerDownLeft size={10} /> send · shift+enter newline
                  </span>
                  {(streaming || runActive) ? (
                    <button type="button" onClick={() => void stop()} className="flex h-8 w-8 items-center justify-center rounded-lg bg-rose-500/10 text-rose-400 transition hover:bg-rose-500/20" title="Stop">
                      <Square size={12} fill="currentColor" />
                    </button>
                  ) : (
                    <button type="button" disabled={!value.trim() || sending} onClick={() => void submit()} className="btn btn-primary h-8 w-8 rounded-lg p-0" title="Send">
                      {sending ? <Loader2 size={13} className="animate-spin" /> : <ArrowUp size={14} />}
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <aside className="hidden w-[312px] shrink-0 flex-col border-l border-[var(--border)] bg-[var(--bg-elevated)] xl:flex">
        <div className="flex items-center gap-1 border-b border-[var(--border)] p-2">
          {[
            { id: "run" as const, label: "Run", icon: Activity },
            { id: "plan" as const, label: "Plan", icon: ListChecks },
            { id: "events" as const, label: "Events", icon: Files },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setRightTab(id)}
              className={cn("flex flex-1 items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-[10px] font-medium transition", rightTab === id ? "bg-[var(--panel-strong)] text-[var(--text)]" : "text-[var(--text-faint)] hover:text-[var(--text-soft)]")}
            >
              <Icon size={11} /> {label}
            </button>
          ))}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-3">
          {rightTab === "run" && (
            <div className="space-y-3">
              {activeRun ? (
                <>
                  <div className="panel-soft p-3">
                    <div className="flex items-center justify-between">
                      <span className="label">Run</span>
                      <StatusBadge status={activeRun.status} />
                    </div>
                    <div className="mt-2 font-mono text-[10px] text-[var(--text-faint)]">{shortId(activeRun.id)}</div>
                    <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-soft)]">{activeRun.goal}</p>
                  </div>
                  <div className="panel-soft p-3">
                    <div className="label mb-2">Metrics</div>
                    <div className="grid grid-cols-2 gap-2 text-[10px]">
                      {[
                        ["Model", activeRun.model_id?.split("::").pop() ?? "auto"],
                        ["Agent", activeRun.agent_id],
                        ["Iterations", String(activeRun.metrics.iterations ?? 0)],
                        ["Tool calls", String(activeRun.metrics.tool_calls ?? 0)],
                        ["Prompt tokens", String(activeRun.metrics.prompt_tokens ?? 0)],
                        ["Completion", String(activeRun.metrics.completion_tokens ?? 0)],
                      ].map(([label, value]) => (
                        <div key={label} className="rounded bg-[var(--panel)] p-2">
                          <div className="text-[8.5px] uppercase tracking-wider text-[var(--text-faint)]">{label}</div>
                          <div className="mt-0.5 truncate font-mono text-[9.5px] text-[var(--text-soft)]">{value}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                  {activeRun.error && (
                    <div className="rounded-lg border border-rose-500/20 bg-rose-500/[0.06] p-3 text-[10.5px] text-rose-300">{activeRun.error}</div>
                  )}
                </>
              ) : (
                <div className="px-2 py-10 text-center">
                  <Activity size={20} className="mx-auto mb-3 text-[var(--text-faint)]" />
                  <p className="text-[10.5px] leading-relaxed text-[var(--text-faint)]">Run telemetry appears here when an agent starts.</p>
                </div>
              )}
            </div>
          )}
          {rightTab === "plan" && (
            <div className="space-y-2">
              {(activeRun?.plan ?? []).length === 0 ? (
                <div className="px-2 py-10 text-center">
                  <ListChecks size={20} className="mx-auto mb-3 text-[var(--text-faint)]" />
                  <p className="text-[10.5px] text-[var(--text-faint)]">The plan will appear after the agent inspects the workspace.</p>
                </div>
              ) : (
                activeRun?.plan.map((item, index) => (
                  <div key={`${item.title}-${index}`} className="flex gap-2.5 rounded-lg border border-[var(--border)] bg-[var(--panel)] p-2.5">
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[var(--accent-soft)] font-mono text-[9px] text-[var(--accent)]">{index + 1}</span>
                    <p className="text-[10.5px] leading-relaxed text-[var(--text-soft)]">{item.title}</p>
                  </div>
                ))
              )}
            </div>
          )}
          {rightTab === "events" && (
            <div className="space-y-2">
              {(activeRun?.events ?? []).length === 0 ? (
                <div className="px-2 py-10 text-center">
                  <Files size={20} className="mx-auto mb-3 text-[var(--text-faint)]" />
                  <p className="text-[10.5px] text-[var(--text-faint)]">Tool calls and execution events stream here.</p>
                </div>
              ) : (
                [...(activeRun?.events ?? [])].reverse().map((event) => <ToolEvent key={event.id} event={event} />)
              )}
            </div>
          )}
        </div>
        <div className="border-t border-[var(--border)] p-3">
          <div className="flex items-center justify-between text-[9.5px] text-[var(--text-faint)]">
            <span>Project context</span>
            <span className="font-mono">{contextTokens.toLocaleString()} tok</span>
          </div>
          <p className="mt-1.5 truncate font-mono text-[9px] text-[var(--text-faint)]" title={activeProject?.path}>{activeProject?.path ?? "No project selected"}</p>
        </div>
      </aside>
    </div>
  );
}
