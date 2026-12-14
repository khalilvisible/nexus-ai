import { Loader2, RotateCw, TerminalSquare } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import "@xterm/xterm/css/xterm.css";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { PageHeader } from "../components/PageHeader";
import { useApp } from "../context/AppContext";

export function TerminalPage() {
  const { activeProject, settings } = useApp();
  const containerRef = useRef<HTMLDivElement>(null);
  const terminalRef = useRef<Terminal | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [session, setSession] = useState(0);

  useEffect(() => {
    if (!containerRef.current) return;
    const dark = settings.appearance.theme === "dark";
    const terminal = new Terminal({
      cursorBlink: true,
      cursorStyle: "bar",
      fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, monospace',
      fontSize: 12,
      lineHeight: 1.35,
      theme: {
        background: dark ? "#080b0a" : "#ffffff",
        foreground: dark ? "#d7e4dc" : "#17211c",
        cursor: dark ? "#34d399" : "#059669",
        selectionBackground: dark ? "rgba(52,211,153,0.22)" : "rgba(5,150,105,0.18)",
        black: "#1b241f",
        green: "#34d399",
        yellow: "#fbbf24",
        blue: "#60a5fa",
        magenta: "#c084fc",
        cyan: "#22d3ee",
        white: "#e8efeb",
      },
    });
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(containerRef.current);
    fit.fit();
    terminal.writeln("\x1b[38;5;78mNEXUS AI terminal\x1b[0m");
    terminal.writeln(`Workspace: ${activeProject?.path ?? "NEXUS data directory"}\r\n`);
    terminalRef.current = terminal;

    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const url = activeProject
      ? `${protocol}//${location.host}/ws/terminal?project_id=${encodeURIComponent(activeProject.id)}`
      : `${protocol}//${location.host}/ws/terminal`;
    const socket = new WebSocket(url);
    socketRef.current = socket;
    socket.onopen = () => {
      setConnected(true);
      setError(null);
      terminal.focus();
    };
    socket.onmessage = (message) => {
      terminal.write(String(message.data));
    };
    socket.onerror = () => {
      setError("Terminal socket failed. Check that the local API is running.");
      setConnected(false);
    };
    socket.onclose = () => setConnected(false);
    const dataDisposable = terminal.onData((data) => {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "input", data }));
      }
    });
    const resizeDisposable = terminal.onResize(({ cols, rows }) => {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "resize", cols, rows }));
      }
    });
    const observer = new ResizeObserver(() => fit.fit());
    observer.observe(containerRef.current);
    return () => {
      observer.disconnect();
      dataDisposable.dispose();
      resizeDisposable.dispose();
      socket.close();
      terminal.dispose();
      terminalRef.current = null;
    };
  }, [activeProject?.id, settings.appearance.theme, session]);

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        eyebrow="Workspace"
        title="Terminal"
        description={activeProject?.path ?? "Runs in the NEXUS data directory"}
        actions={
          <>
            <span className="flex items-center gap-1.5 text-[10px] text-[var(--text-faint)]">
              <span className={`h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-400" : "bg-rose-400"}`} />
              {connected ? "Connected" : "Disconnected"}
            </span>
            <button
              type="button"
              onClick={() => {
                socketRef.current?.close();
                setSession((value) => value + 1);
              }}
              className="btn"
            >
              <RotateCw size={13} /> Restart
            </button>
          </>
        }
      />
      <div className="relative min-h-0 flex-1 bg-[#080b0a] p-2">
        {error && (
          <div className="absolute right-4 top-4 z-10 rounded-lg border border-rose-500/25 bg-rose-500/10 px-3 py-2 text-[10.5px] text-rose-300">
            {error}
          </div>
        )}
        {!connected && !error && (
          <div className="absolute inset-0 flex items-center justify-center gap-2 text-[11px] text-white/35">
            <Loader2 size={13} className="animate-spin" /> Connecting shell…
          </div>
        )}
        <div ref={containerRef} className="terminal h-full w-full" />
      </div>
      <div className="flex items-center justify-between border-t border-[var(--border)] bg-[var(--bg-elevated)] px-4 py-1.5">
        <span className="flex items-center gap-1.5 text-[9.5px] text-[var(--text-faint)]">
          <TerminalSquare size={11} /> PowerShell / bash sessions run locally with your user permissions.
        </span>
        <span className="font-mono text-[9px] text-[var(--text-faint)]">NEXUS TERMINAL</span>
      </div>
    </div>
  );
}
