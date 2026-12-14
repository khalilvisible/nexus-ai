import { cn } from "../lib/utils";

const tones: Record<string, string> = {
  completed: "bg-emerald-500/10 text-emerald-400 border-emerald-500/20",
  connected: "bg-emerald-500/10 text-emerald-400 border-emerald-500/20",
  idle: "bg-slate-500/10 text-slate-300 border-slate-500/20",
  running: "bg-amber-500/10 text-amber-400 border-amber-500/20",
  queued: "bg-amber-500/10 text-amber-400 border-amber-500/20",
  waiting_approval: "bg-orange-500/10 text-orange-400 border-orange-500/20",
  failed: "bg-rose-500/10 text-rose-400 border-rose-500/20",
  error: "bg-rose-500/10 text-rose-400 border-rose-500/20",
  cancelled: "bg-slate-500/10 text-slate-400 border-slate-500/20",
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold tracking-wide",
        tones[status] ?? "bg-slate-500/10 text-slate-300 border-slate-500/20",
        className
      )}
    >
      <span
        className={cn(
          "h-1.5 w-1.5 rounded-full bg-current",
          ["running", "queued", "waiting_approval"].includes(status) && "animate-pulse-soft"
        )}
      />
      {status.replaceAll("_", " ")}
    </span>
  );
}
