import { afterEach, describe, expect, it, vi } from "vitest";
import { streamChat } from "./api";

function ndjsonResponse(body: string) {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(body));
      controller.close();
    },
  });
  return new Response(stream, { status: 200 });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("streamChat", () => {
  it("surfaces errors raised by the event callback", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(ndjsonResponse('{"type":"error","message":"boom"}\n'))
    );
    await expect(
      streamChat({}, (event) => {
        if (event.type === "error") throw new Error(String(event.message));
      })
    ).rejects.toThrow("boom");
  });

  it("ignores malformed lines but keeps valid events", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(ndjsonResponse('not-json\n{"type":"delta","content":"ok"}\n'))
    );
    const events: Record<string, unknown>[] = [];
    await streamChat({}, (event) => events.push(event));
    expect(events).toEqual([{ type: "delta", content: "ok" }]);
  });
});
