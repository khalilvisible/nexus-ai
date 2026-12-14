import {
  Bot,
  Files,
  LayoutDashboard,
  MessageSquare,
  Network,
  Settings,
  Sparkles,
  TerminalSquare,
  Workflow,
} from "lucide-react";
import { NavLink } from "react-router-dom";
import { cn } from "../lib/utils";
import { Logo } from "./Logo";

const items = [
  { to: "/", icon: LayoutDashboard, label: "Dashboard", end: true },
  { to: "/chat", icon: MessageSquare, label: "AI Workspace" },
  { to: "/files", icon: Files, label: "Project Explorer" },
  { to: "/agents", icon: Bot, label: "Agent Monitor" },
  { to: "/workflows", icon: Workflow, label: "Workflows" },
  { to: "/hub", icon: Network, label: "Model Hub" },
  { to: "/skills", icon: Sparkles, label: "Skills" },
  { to: "/terminal", icon: TerminalSquare, label: "Terminal" },
];

export function ActivityRail() {
  return (
    <div className="flex w-[54px] shrink-0 flex-col items-center border-r border-[var(--border)] bg-[var(--bg-elevated)] py-3">
      <Logo size={26} />
      <nav className="mt-5 flex flex-1 flex-col items-center gap-1">
        {items.map(({ to, icon: Icon, label, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            title={label}
            className={({ isActive }) => cn("activity-item", isActive && "activity-item-active")}
          >
            <Icon size={17} strokeWidth={1.8} />
          </NavLink>
        ))}
      </nav>
      <NavLink
        to="/settings"
        title="Settings"
        className={({ isActive }) => cn("activity-item", isActive && "activity-item-active")}
      >
        <Settings size={16} strokeWidth={1.8} />
      </NavLink>
    </div>
  );
}
