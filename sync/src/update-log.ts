import type {
  Extension,
  beforeUnloadDocumentPayload,
  onChangePayload,
  onLoadDocumentPayload,
  onStoreDocumentPayload,
} from "@hocuspocus/server";
import type pg from "pg";
import * as Y from "yjs";
import type { LogHooks } from "./metrics.ts";

const FOREIGN_KEY_VIOLATION = "23503";

export interface CompactionOptions {
  /** Fold the log into a snapshot once it holds this many bytes more than `minBytes` and half the snapshot. */
  minBytes?: number;
  /** ...or this many rows. */
  maxRows?: number;
}

interface Tracked {
  /** Yjs updates seen since the last flush, merged into one row at the next store. */
  pending: Uint8Array[];
  /** Highest doc_updates.id this process has seen for the file (loaded or appended). */
  lastId: number;
  rows: number;
  loggedBytes: number;
  snapshotBytes: number;
  hasSnapshot: boolean;
}

/**
 * Persistence for Hocuspocus documents without rewriting the whole state on every flush
 * (docs/SCALE_AUDIT.md, G1). The state of a file is its snapshot in `doc_states` plus its rows in
 * `doc_updates`, in id order.
 *
 * - load: snapshot, then each update.
 * - store (Hocuspocus calls it ~2 s after the last change, at most every 10 s, and when the document
 *   unloads or the server stops): the changes since the last store go into ONE appended row, whatever
 *   their number. Writes grow with the edit, not with the document.
 * - compaction: when the log has outgrown max(minBytes, half the snapshot) or maxRows, when the file has
 *   no snapshot yet, or when the last editor has left, the whole state is written to `doc_states` and the
 *   rows it covers are deleted, in one transaction. A compaction costs one snapshot write per
 *   (half a snapshot of edits), so write volume stays within a small multiple of the edit volume.
 *
 * One sync process must own a document at a time (docs/SCALE_AUDIT.md, G2): two would each append.
 * Yjs updates are idempotent, so duplicates are harmless, but the compaction deletes only rows up to the
 * id THIS process has seen, so another process's later rows are never lost.
 */
export class UpdateLog implements Extension {
  private tracked = new Map<string, Tracked>();
  private minBytes: number;
  private maxRows: number;

  constructor(
    private pool: pg.Pool,
    options: CompactionOptions = {},
    private hooks?: LogHooks,
  ) {
    this.minBytes = options.minBytes ?? 64 * 1024;
    this.maxRows = options.maxRows ?? 200;
  }

  async onLoadDocument({ documentName, document }: onLoadDocumentPayload) {
    const snap = await this.pool.query<{ state: Buffer }>("select state from doc_states where file_id = $1", [documentName]);
    const log = await this.pool.query<{ id: string; update: Buffer }>(
      "select id, update from doc_updates where file_id = $1 order by id",
      [documentName],
    );
    const t: Tracked = {
      pending: [],
      lastId: 0,
      rows: log.rows.length,
      loggedBytes: 0,
      snapshotBytes: snap.rows[0]?.state.length ?? 0,
      hasSnapshot: snap.rows.length > 0,
    };
    // 'load' marks these as already stored: onChange must not queue them again
    document.transact(() => {
      if (snap.rows[0]) Y.applyUpdate(document, snap.rows[0].state, "load");
      for (const row of log.rows) {
        Y.applyUpdate(document, row.update, "load");
        t.lastId = Math.max(t.lastId, Number(row.id));
        t.loggedBytes += row.update.length;
      }
    }, "load");
    this.tracked.set(documentName, t);
    return document;
  }

  async onChange({ documentName, update, transactionOrigin }: onChangePayload) {
    if (transactionOrigin === "load") return;
    this.tracked.get(documentName)?.pending.push(update);
  }

  async onStoreDocument({ documentName, document }: onStoreDocumentPayload) {
    await this.flush(documentName, document, document.getConnectionsCount() === 0);
  }

  /** The last editor left and the document is about to be dropped from memory: leave a snapshot. */
  async beforeUnloadDocument({ documentName, document }: beforeUnloadDocumentPayload) {
    await this.flush(documentName, document, true);
  }

  private async flush(documentName: string, document: Y.Doc, closing: boolean) {
    const started = performance.now();
    let ok = false;
    try {
      await this.flushInner(documentName, document, closing);
      ok = true;
    } finally {
      this.hooks?.flush((performance.now() - started) / 1000, ok);
    }
  }

  private async flushInner(documentName: string, document: Y.Doc, closing: boolean) {
    const t = this.tracked.get(documentName);
    if (!t) return;
    const pending = t.pending;
    t.pending = [];
    try {
      if (pending.length > 0) {
        const merged = pending.length === 1 ? pending[0] : Y.mergeUpdates(pending);
        const res = await this.pool.query<{ id: string }>(
          "insert into doc_updates (file_id, update) values ($1, $2) returning id",
          [documentName, Buffer.from(merged)],
        );
        t.lastId = Math.max(t.lastId, Number(res.rows[0].id));
        t.rows += 1;
        t.loggedBytes += merged.length;
      }
      const grown = t.loggedBytes > Math.max(this.minBytes, t.snapshotBytes / 2) || t.rows > this.maxRows;
      if ((t.rows > 0 && (grown || closing)) || !t.hasSnapshot) await this.compact(documentName, document, t);
    } catch (err) {
      // The files row is gone (hard-deleted workspace): nothing to attach the state to.
      if ((err as { code?: string }).code === FOREIGN_KEY_VIOLATION) return;
      t.pending = pending.concat(t.pending); // keep them for the next store
      throw err;
    }
  }

  private async compact(documentName: string, document: Y.Doc, t: Tracked) {
    const state = Y.encodeStateAsUpdate(document);
    const client = await this.pool.connect();
    try {
      await client.query("begin");
      await client.query(
        `insert into doc_states (file_id, state, updated_at) values ($1, $2, now())
         on conflict (file_id) do update set state = excluded.state, updated_at = now()`,
        [documentName, Buffer.from(state)],
      );
      await client.query("delete from doc_updates where file_id = $1 and id <= $2", [documentName, t.lastId]);
      await client.query("commit");
    } catch (err) {
      await client.query("rollback").catch(() => undefined);
      throw err;
    } finally {
      client.release();
    }
    t.rows = 0;
    t.loggedBytes = 0;
    t.snapshotBytes = state.length;
    t.hasSnapshot = true;
    this.hooks?.compaction();
  }

  async afterUnloadDocument({ documentName }: { documentName: string }) {
    this.tracked.delete(documentName);
  }
}
