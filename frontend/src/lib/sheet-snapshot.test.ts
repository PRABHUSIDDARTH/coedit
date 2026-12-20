import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";
import { ApiError } from "@/api/client";
import type { ChartSource } from "./chart";
import { readSheetRange, SnapshotError } from "./sheet-snapshot";

const ticket = vi.hoisted(() => ({ fetchTicket: vi.fn(), resolveSyncUrl: (u: string) => u }));
vi.mock("./collab/session", () => ticket);

const src = (over: Partial<ChartSource> = {}): ChartSource => ({ fileId: "f1", range: "A1:B3", header: true, seriesIn: "cols", at: "", ...over });
const opener = (rows: Record<string, string>) => {
  const close = vi.fn(); const cells = new Y.Doc().getMap<string>("cells");
  for (const [k, v] of Object.entries(rows)) cells.set(k, v);
  return { open: vi.fn(async () => ({ cells, close })), close };
};
const reason = async (p: Promise<unknown>) => { try { await p; return "none"; } catch (e) { return e instanceof SnapshotError ? e.reason : `other:${String(e)}`; } };

beforeEach(() => ticket.fetchTicket.mockReset());
afterEach(() => vi.useRealTimers());

describe("readSheetRange", () => {
  it("reads the stored range, header and orientation, computing formulas, and closes the session", async () => {
    const o = opener({ A1: "Region", B1: "Sales", A2: "North", B2: "10", A3: "South", B3: "=5+7", C1: "ignored" });
    const data = await readSheetRange(src(), o.open);
    expect(data).toEqual({ categories: ["North", "South"], series: [{ name: "Sales", values: [10, 12] }] });
    expect(o.open).toHaveBeenCalledWith("f1"); expect(o.close).toHaveBeenCalledTimes(1);
    const rows = await readSheetRange(src({ range: "A1:C2", seriesIn: "rows", header: false }), opener({ A1: "1", B1: "2", C1: "3", A2: "4", B2: "5", C2: "6" }).open);
    expect(rows.series.map((s) => s.values)).toEqual([[1, 2, 3], [4, 5, 6]]);
  });
  it("gives 'range' for an unusable range, 'empty' when there are no numbers, and closes every time", async () => {
    const o = opener({ A1: "a", B1: "b", A2: "x", B2: "y" });
    expect(await reason(readSheetRange(src({ range: "A1:AA9" }), o.open))).toBe("range");
    expect(await reason(readSheetRange(src(), o.open))).toBe("empty"); expect(o.close).toHaveBeenCalledTimes(1);
    expect(await reason(readSheetRange(src(), opener({}).open))).toBe("empty");
  });
  it("closes the session when reading throws", async () => {
    const close = vi.fn(); const cells = { entries: () => { throw new Error("boom"); } } as unknown as Y.Map<string>;
    await expect(readSheetRange(src(), async () => ({ cells, close }))).rejects.toThrow();
    expect(close).toHaveBeenCalledTimes(1);
  });
  it("gives 'timeout' after 10 s and closes a session that opens late", async () => {
    vi.useFakeTimers();
    let resolve!: (v: { cells: Y.Map<string>; close(): void }) => void; const close = vi.fn();
    const p = reason(readSheetRange(src(), () => new Promise((r) => { resolve = r; })));
    await vi.advanceTimersByTimeAsync(10_000);
    expect(await p).toBe("timeout");
    resolve({ cells: new Y.Doc().getMap<string>("cells"), close }); await vi.advanceTimersByTimeAsync(0);
    expect(close).toHaveBeenCalledTimes(1);
  });
  it("maps a refused ticket to 'no-access' and a missing file to 'gone'", async () => {
    ticket.fetchTicket.mockRejectedValueOnce(new ApiError(403, "no"));
    expect(await reason(readSheetRange(src()))).toBe("no-access");
    ticket.fetchTicket.mockRejectedValueOnce(new ApiError(404, "no"));
    expect(await reason(readSheetRange(src()))).toBe("gone");
  });
});
