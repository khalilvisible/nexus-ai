import { AlertTriangle, CheckCircle2, Info, X } from "lucide-react";
import { useApp } from "../context/AppContext";
import { cn } from "../lib/utils";

export function Toasts() {
  const { toasts, dismissToast } = useApp();
  return (
    <div className="pointer-events-none fixed bottom-5 right-5 z-[70] flex w-[340px] flex-col gap-2">
      {toasts.map((toast) => {
        const Icon = toast.tone === "success" ? CheckCircle2 : toast.tone === "error" ? AlertTriangle : Info;
        return (
          <div
            key={toast.id}
            className={cn(
              "pointer-events-auto flex items-start gap-2.5 rounded-xl border bg-[var(--panel)] p-3 shadow-2xl animate-slide-up",
              toast.tone === "error" ? "border-rose-500/25" : "border-[var(--border)]"
            )}
          >
            <Icon
              size={15}
              className={cn(
                "mt-0.5 shrink-0",
                toast.tone === "success" && "text-emerald-400",
                toast.tone === "error" && "text-rose-400",
                toast.tone === "info" && "text-[var(--accent)]"
              )}
            />
            <p className="flex-1 text-[11.5px] leading-relaxed text-[var(--text-soft)]">{toast.message}</p>
            <button
              type="button"
              onClick={() => dismissToast(toast.id)}
              className="rounded p-0.5 text-[var(--text-faint)] transition hover:text-[var(--text)]"
              aria-label="Dismiss notification"
            >
              <X size={12} />
            </button>
          </div>
        );
      })}
    </div>
  );
}
