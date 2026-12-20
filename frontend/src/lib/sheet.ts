import * as Y from "yjs";
import { parseRange, type ChartKind } from "./chart";
import type { SheetEngine } from "./formula";

/** Transaction origin of this client's own edits. Only this origin is undoable. */
export const LOCAL_EDIT = Symbol("sheet-local-edit");

/** Run `fn` as one local, undoable change. Inside an outer transaction (such as the import) the outer origin wins. */
export function editSheet(doc: Y.Doc, fn: () => void): void {
  doc.transact(fn, LOCAL_EDIT);
}

/** Undo and redo for this client's edits to the cells and column types; collaborators' changes are never touched. */
export function createSheetHistory(cells: Y.Map<string>, types: Y.Map<string>, charts?: Y.Array<unknown>): Y.UndoManager {
  return new Y.UndoManager(charts ? [cells, types, charts] : [cells, types], { trackedOrigins: new Set([LOCAL_EDIT]), captureTimeout: 0 });
}

/** Write one cell's raw input to the shared map; empty input removes the key. */
export function writeCell(cells: Y.Map<string>, key: string, raw: string): void {
  const apply = () => {
    if (raw.trim() === "") {
      if (cells.has(key)) cells.delete(key);
    } else if (cells.get(key) !== raw) {
      cells.set(key, raw);
    }
  };
  if (cells.doc) editSheet(cells.doc, apply);
  else apply();
}

/** Write and clear many cells as one undoable step (an empty input clears the cell). */
export function applyCells(doc: Y.Doc, cells: Y.Map<string>, writes: readonly (readonly [string, string])[], clears: readonly string[] = []): void {
  editSheet(doc, () => {
    for (const [key, raw] of writes) {
      if (raw.trim() === "") {
        if (cells.has(key)) cells.delete(key);
      } else if (cells.get(key) !== raw) {
        cells.set(key, raw);
      }
    }
    for (const key of clears) if (cells.has(key)) cells.delete(key);
  });
}

/**
 * Keep a formula engine in step with the shared `cells` map: load what is there, then apply
 * every local or remote change. `onChange` fires after each batch. Returns an unbind function.
 */
export function bindSheet(cells: Y.Map<string>, engine: SheetEngine, onChange: () => void): () => void {
  engine.load(cells.entries());
  const observer = (event: Y.YMapEvent<string>) => {
    engine.load([...event.keysChanged].map((key) => [key, cells.get(key)] as const));
    onChange();
  };
  cells.observe(observer);
  return () => cells.unobserve(observer);
}

// ---- charts ----

/** A chart drawn live from a block of this sheet's cells. `range` is typed text like "A1:D6" (26 columns by 200 rows). */
export interface SheetChart { id: string; kind: ChartKind; stacked: boolean; title: string; legend: boolean; range: string; header: boolean; seriesIn: "cols" | "rows" }

export const MAX_SHEET_CHARTS = 20;
const KINDS: readonly string[] = ["bar", "line", "area", "pie"];
const chartsOf = (doc: Y.Doc) => doc.getArray<unknown>("charts");

function readChart(m: Y.Map<unknown>): SheetChart | null {
  const id = m.get("id"), kind = m.get("kind"), range = m.get("range"), seriesIn = m.get("seriesIn");
  if (typeof id !== "string" || !id || id.length > 64 || typeof kind !== "string" || !KINDS.includes(kind)) return null;
  if (typeof range !== "string" || !parseRange(range) || (seriesIn !== "cols" && seriesIn !== "rows")) return null;
  const title = m.get("title");
  return {
    id, kind: kind as ChartKind, stacked: m.get("stacked") === true, title: typeof title === "string" ? title.slice(0, 100) : "",
    legend: m.get("legend") === true, range: range.trim().toUpperCase(), header: m.get("header") === true, seriesIn,
  };
}

/** The charts in this sheet, each read through an allowlist: an entry that is not a valid chart is skipped. */
export function readCharts(doc: Y.Doc): SheetChart[] {
  const out: SheetChart[] = [];
  for (const m of chartsOf(doc).toArray()) {
    if (out.length >= MAX_SHEET_CHARTS) break;
    const c = m instanceof Y.Map ? readChart(m) : null; if (c) out.push(c);
  }
  return out;
}

const uid = () => crypto.randomUUID();

/** Add a chart as one undoable edit; null when the range is not valid or the sheet has 20 charts. */
export function addSheetChart(doc: Y.Doc, c: Omit<SheetChart, "id">): string | null {
  if (readCharts(doc).length >= MAX_SHEET_CHARTS || !parseRange(c.range)) return null;
  const id = uid();
  editSheet(doc, () => {
    const m = new Y.Map<unknown>();
    chartsOf(doc).push([m]);
    m.set("id", id);
    for (const [k, v] of Object.entries(c)) m.set(k, k === "range" ? c.range.trim().toUpperCase() : v);
  });
  return id;
}

/** Change some of a chart's settings; values that are not valid are left as they were. */
export function updateSheetChart(doc: Y.Doc, id: string, patch: Partial<Omit<SheetChart, "id">>): void {
  const m = chartsOf(doc).toArray().find((x): x is Y.Map<unknown> => x instanceof Y.Map && x.get("id") === id);
  if (!m) return;
  editSheet(doc, () => {
    if (typeof patch.kind === "string" && KINDS.includes(patch.kind)) m.set("kind", patch.kind);
    if (typeof patch.stacked === "boolean") m.set("stacked", patch.stacked);
    if (typeof patch.title === "string") m.set("title", patch.title.slice(0, 100));
    if (typeof patch.legend === "boolean") m.set("legend", patch.legend);
    if (typeof patch.range === "string" && parseRange(patch.range)) m.set("range", patch.range.trim().toUpperCase());
    if (typeof patch.header === "boolean") m.set("header", patch.header);
    if (patch.seriesIn === "cols" || patch.seriesIn === "rows") m.set("seriesIn", patch.seriesIn);
  });
}

export function deleteSheetChart(doc: Y.Doc, id: string): void {
  const arr = chartsOf(doc);
  const i = arr.toArray().findIndex((x) => x instanceof Y.Map && x.get("id") === id);
  if (i >= 0) editSheet(doc, () => arr.delete(i, 1));
}
