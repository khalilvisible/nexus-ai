// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api", () => ({ api: vi.fn(async () => ({ ok: true })) }));

import { api } from "../lib/api";
import { usePolling } from "./useApi";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function Probe({ path, intervalMs }: { path: string | null; intervalMs: number }) {
  usePolling(path, intervalMs, Boolean(path));
  return null;
}

describe("usePolling", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(api).mockClear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    vi.useRealTimers();
  });

  it("polls on a single chain and does not multiply loops on visibilitychange", async () => {
    await act(async () => {
      root.render(<Probe path="/api/agents/runs/1" intervalMs={1000} />);
    });
    expect(vi.mocked(api)).toHaveBeenCalledTimes(1);

    // Simulate the tab being hidden/shown repeatedly. A resume may reload
    // immediately, but it must not spawn an additional polling chain: the
    // previous code scheduled a new timer without clearing the pending
    // one, so after N resumes each tick fired N loads.
    for (let i = 0; i < 3; i += 1) {
      await act(async () => {
        document.dispatchEvent(new Event("visibilitychange"));
      });
    }
    const afterResumes = vi.mocked(api).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    // Steady state: one call per 1000ms interval (allow one boundary
    // firing), regardless of how many times visibility resumed.
    const gained = vi.mocked(api).mock.calls.length - afterResumes;
    expect(gained).toBeGreaterThanOrEqual(2);
    expect(gained).toBeLessThanOrEqual(4);
  });

  it("stops polling after unmount", async () => {
    await act(async () => {
      root.render(<Probe path="/api/agents/runs/1" intervalMs={1000} />);
    });
    await act(async () => root.unmount());
    const calls = vi.mocked(api).mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(vi.mocked(api).mock.calls.length).toBe(calls);
  });
});
