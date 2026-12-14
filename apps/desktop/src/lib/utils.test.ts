import { describe, expect, it } from "vitest";
import { cn, formatBytes, relativeTime, shortId, statusTone } from "./utils";

describe("ui utilities", () => {
  it("merges class names", () => {
    expect(cn("a", false && "b", "c")).toBe("a c");
  });

  it("formats byte values", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3.0 MB");
  });

  it("formats relative times and short ids", () => {
    expect(relativeTime(null)).toBe("never");
    expect(relativeTime(new Date().toISOString())).toBe("just now");
    expect(shortId("abcdefghijklmnop")).toBe("abcdefgh");
  });

  it("maps run statuses to tones", () => {
    expect(statusTone("completed")).toContain("emerald");
    expect(statusTone("running")).toContain("amber");
    expect(statusTone("failed")).toContain("rose");
    expect(statusTone("unknown")).toContain("slate");
  });
});
