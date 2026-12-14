import { Minus, Square, X } from "lucide-react";
import { Logo } from "./Logo";

export function TitleBar() {
  const controls = window.nexus?.windowControls;
  return (
    <header className="drag-region flex h-[38px] shrink-0 items-center justify-between border-b border-[var(--border)] bg-[var(--bg-elevated)] px-3">
      <div className="flex items-center gap-2.5">
        <Logo size={20} />
        <span className="text-[11.5px] font-semibold tracking-[0.16em] text-[var(--text)]">NEXUS AI</span>
        <span className="font-mono text-[9px] text-[var(--text-faint)]">v0.3.0</span>
      </div>
      <div className="no-drag flex items-center gap-1">
        {controls ? (
          <>
            <button
              type="button"
              onClick={controls.minimize}
              className="flex h-7 w-9 items-center justify-center rounded text-[var(--text-faint)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text)]"
              aria-label="Minimize"
            >
              <Minus size={13} />
            </button>
            <button
              type="button"
              onClick={controls.maximize}
              className="flex h-7 w-9 items-center justify-center rounded text-[var(--text-faint)] transition hover:bg-[var(--panel-strong)] hover:text-[var(--text)]"
              aria-label="Maximize"
            >
              <Square size={11} />
            </button>
            <button
              type="button"
              onClick={controls.close}
              className="flex h-7 w-9 items-center justify-center rounded text-[var(--text-faint)] transition hover:bg-rose-500/15 hover:text-rose-400"
              aria-label="Close"
            >
              <X size={14} />
            </button>
          </>
        ) : (
          <span className="mr-1 hidden items-center gap-1.5 text-[10px] text-[var(--text-faint)] sm:flex">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            Local workspace
          </span>
        )}
      </div>
    </header>
  );
}
