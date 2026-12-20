import { HocuspocusProvider } from "@hocuspocus/provider";
import * as Y from "yjs";
import { ApiError } from "@/api/client";
import { chartFromRange, parseRange, type ChartData, type ChartSource } from "./chart";
import { fetchTicket, resolveSyncUrl } from "./collab/session";
import { cellKey, SheetEngine } from "./formula";

/** Why a chart could not be refreshed from its sheet. */
export type SnapshotReason = "no-access" | "gone" | "timeout" | "empty" | "range";
export class SnapshotError extends Error {
  readonly reason: SnapshotReason;
  constructor(reason: SnapshotReason) { super(reason); this.name = "SnapshotError"; this.reason = reason; }
}

export interface OpenedSheet { cells: Y.Map<string>; close(): void }
export type OpenSession = (fileId: string) => Promise<OpenedSheet>;

const TIMEOUT_MS = 10_000;

/**
 * A one-shot, read-only look at a sheet: a sync session with awareness off (nobody sees us), resolved at first sync, never written to.
 * The server hands sheet editors writable tickets, so read-only here is this code's discipline: nothing below touches the doc but `getMap` and `entries`.
 */
const openSheet: OpenSession = async (fileId) => {
  let first;
  try { first = await fetchTicket(fileId); } catch (e) {
    if (e instanceof ApiError && e.status === 404) throw new SnapshotError("gone");
    if (e instanceof ApiError && (e.status === 403 || e.status === 401)) throw new SnapshotError("no-access");
    throw e;
  }
  const doc = new Y.Doc();
  return new Promise<OpenedSheet>((resolve, reject) => {
    let unused: typeof first | null = first; let done = false;
    const close = () => { provider.destroy(); doc.destroy(); };
    const provider = new HocuspocusProvider({
      url: resolveSyncUrl(first.url), name: fileId, document: doc, awareness: null,
      token: async () => { const t = unused ?? (await fetchTicket(fileId)); unused = null; return t.ticket; },
      onSynced: () => { if (done) return; done = true; clearTimeout(giveUp); resolve({ cells: doc.getMap<string>("cells"), close }); },
      onAuthenticationFailed: () => { if (done) return; done = true; clearTimeout(giveUp); close(); reject(new SnapshotError("no-access")); },
    });
    // Never leave a provider reconnecting after the caller has given up.
    const giveUp = setTimeout(() => { if (done) return; done = true; close(); reject(new SnapshotError("timeout")); }, TIMEOUT_MS + 500);
  });
};

/** The chart data for `source`'s range, as the sheet computes it now. Throws SnapshotError; always closes what it opened. */
export async function readSheetRange(source: ChartSource, open: OpenSession = openSheet): Promise<ChartData> {
  const r = parseRange(source.range);
  if (!r) throw new SnapshotError("range");
  let timedOut = false; let timer: ReturnType<typeof setTimeout> | undefined; let session: OpenedSheet | null = null;
  const opened = open(source.fileId).then((s) => { if (timedOut) { s.close(); return s; } session = s; return s; });
  opened.catch(() => {}); // a late failure after the timeout has no one to tell
  const timeout = new Promise<never>((_, reject) => { timer = setTimeout(() => { timedOut = true; reject(new SnapshotError("timeout")); }, TIMEOUT_MS); });
  try {
    const s = await Promise.race([opened, timeout]);
    const engine = new SheetEngine();
    engine.load(s.cells.entries());
    const grid = Array.from({ length: r.r1 - r.r0 + 1 }, (_, i) => Array.from({ length: r.c1 - r.c0 + 1 }, (_, j) => engine.display(cellKey(r.c0 + j, r.r0 + i))));
    const data = chartFromRange(grid, { header: source.header, seriesIn: source.seriesIn });
    if (!data.series.some((x) => x.values.some((v) => v !== null))) throw new SnapshotError("empty");
    return data;
  } finally {
    clearTimeout(timer);
    (session as OpenedSheet | null)?.close();
  }
}
