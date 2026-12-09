import { describe, expect, it, vi } from "vitest";
import { streamSabha } from "../api";

function ndjson(chunks: string[]): Response {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      for (const ch of chunks) c.enqueue(enc.encode(ch));
      c.close();
    },
  });
  return new Response(body, { status: 200, headers: { "content-type": "application/x-ndjson" } });
}

describe("streamSabha (NDJSON council stream)", () => {
  it("reassembles lines split across chunks and skips malformed ones", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ndjson(['{"type":"session_start"}\n{"type":"spe', 'ech","n":1}\nnot json\n', '{"type":"vote"}'])));
    const seen: unknown[] = [];
    await streamSabha("TCS", false, (e) => seen.push(e));
    expect(seen).toEqual([{ type: "session_start" }, { type: "speech", n: 1 }, { type: "vote" }]);
  });

  it("encodes the company code in the URL", async () => {
    const f = vi.fn(async (_url: string) => ndjson([]));
    vi.stubGlobal("fetch", f);
    await streamSabha("M&M", true, () => undefined);
    expect(f.mock.calls[0][0]).toContain("/sabha/M%26M/stream?live=true");
  });

  it("raises a readable error on HTTP failure", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 429 })));
    await expect(streamSabha("TCS", false, () => undefined)).rejects.toThrow(/429/);
  });
});
