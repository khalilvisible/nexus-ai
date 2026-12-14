import { cn } from "../lib/utils";

export function Logo({ size = 30, className }: { size?: number; className?: string }) {
  return (
    <div
      className={cn(
        "relative flex items-center justify-center overflow-hidden rounded-[10px]",
        "bg-[linear-gradient(145deg,#111c17,#07100b)] text-emerald-300",
        "shadow-[inset_0_1px_0_rgba(255,255,255,0.09),0_8px_24px_rgba(0,0,0,0.35)]",
        className
      )}
      style={{ width: size, height: size }}
    >
      <svg width={size * 0.62} height={size * 0.62} viewBox="0 0 24 24" fill="none">
        <path d="M4 19V5l8 8 8-8v14" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M4 5l8 4 8-4" stroke="currentColor" strokeWidth="1.1" opacity="0.45" />
      </svg>
    </div>
  );
}
