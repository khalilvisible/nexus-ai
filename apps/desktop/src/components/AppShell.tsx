import { useEffect } from "react";
import { Outlet } from "react-router-dom";
import { useApp } from "../context/AppContext";
import { ActivityRail } from "./ActivityRail";
import { CommandPalette } from "./CommandPalette";
import { Sidebar } from "./Sidebar";
import { TitleBar } from "./TitleBar";
import { Toasts } from "./Toasts";

export function AppShell() {
  const { setCommandOpen, loading } = useApp();

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setCommandOpen(true);
      }
      if (event.key === "Escape") setCommandOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setCommandOpen]);

  return (
    <div className="flex h-full min-w-0 flex-col overflow-hidden bg-[var(--bg)]">
      <TitleBar />
      <div className="flex min-h-0 flex-1">
        <ActivityRail />
        <Sidebar />
        <main className="relative min-w-0 flex-1 overflow-hidden">
          {loading ? (
            <div className="flex h-full items-center justify-center">
              <div className="flex items-center gap-3 text-[12px] text-[var(--text-faint)]">
                <span className="h-2 w-2 animate-ping rounded-full bg-[var(--accent)]" />
                Initializing local runtime…
              </div>
            </div>
          ) : (
            <Outlet />
          )}
        </main>
      </div>
      <CommandPalette />
      <Toasts />
    </div>
  );
}
