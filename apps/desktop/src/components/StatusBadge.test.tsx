import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Bot } from "lucide-react";
import { EmptyState } from "./EmptyState";
import { StatusBadge } from "./StatusBadge";

// First component-level tests (audit P2): server-render the pure presentational
// components — no DOM/Testing Library needed for these stateless components.
describe("StatusBadge", () => {
  it("humanizes snake_case statuses", () => {
    const html = renderToString(<StatusBadge status="waiting_approval" />);
    expect(html).toContain("waiting approval");
  });

  it("pulses the dot only for in-flight statuses", () => {
    expect(renderToString(<StatusBadge status="running" />)).toContain("animate-pulse-soft");
    expect(renderToString(<StatusBadge status="completed" />)).not.toContain("animate-pulse-soft");
  });

  it("uses the failure tone for failed/error and a neutral tone otherwise", () => {
    expect(renderToString(<StatusBadge status="failed" />)).toContain("text-rose-400");
    expect(renderToString(<StatusBadge status="something_new" />)).toContain("text-slate-300");
  });
});

describe("EmptyState", () => {
  it("renders title, description, icon and optional action", () => {
    const html = renderToString(
      <EmptyState icon={Bot} title="No runs yet" description="Create one." action={<button>New run</button>} />,
    );
    expect(html).toContain("No runs yet");
    expect(html).toContain("Create one.");
    expect(html).toContain("New run");
  });

  it("omits the action block when no action is given", () => {
    const html = renderToString(<EmptyState icon={Bot} title="T" description="D" />);
    expect(html).not.toContain("<button");
  });
});
