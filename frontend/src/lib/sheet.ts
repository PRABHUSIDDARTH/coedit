import * as Y from "yjs";
import { parseRange, type ChartKind } from "./chart";
import type { SheetEngine } from "./formula";
import { COLS, ROWS } from "./grid";
import type { StructureInput, StructurePlan } from "./sheet-structure";

/** Transaction origin of this client's own edits. Only this origin is undoable. */
export const LOCAL_EDIT = Symbol("sheet-local-edit");

/** Run `fn` as one local, undoable change. Inside an outer transaction (such as the import) the outer origin wins. */
export function editSheet(doc: Y.Doc, fn: () => void): void {
  doc.transact(fn, LOCAL_EDIT);
}

/** Undo and redo for this client's edits to the cells and column types; collaborators' changes are never touched. */
export function createSheetHistory(cells: Y.Map<string>, types: Y.Map<string>, charts?: Y.Array<unknown>, sizes: Y.Map<number>[] = []): Y.UndoManager {
  const scope = (charts ? [cells, types, charts, ...sizes] : [cells, types, ...sizes]) as Y.AbstractType<unknown>[];
  return new Y.UndoManager(scope, { trackedOrigins: new Set([LOCAL_EDIT]), captureTimeout: 0 });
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

// ---- sizes and structure ----

export const DEFAULT_COL_WIDTH = 120;
export const DEFAULT_ROW_HEIGHT = 32;
const WIDTH = [40, 600] as const;
const HEIGHT = [24, 400] as const;

/** A stored column width or row height as pixels: a finite number inside the limits, else the default (the shared map is not trusted). */
export function readSize(value: unknown, kind: "col" | "row"): number {
  const [lo, hi] = kind === "col" ? WIDTH : HEIGHT;
  return typeof value === "number" && Number.isFinite(value) && value >= lo && value <= hi ? value : kind === "col" ? DEFAULT_COL_WIDTH : DEFAULT_ROW_HEIGHT;
}

/** The pixel limits of a column width and a row height. */
export const SIZE_LIMITS = { col: WIDTH, row: HEIGHT } as const;

const clampPx = (px: number, [lo, hi]: readonly [number, number]) => Math.min(hi, Math.max(lo, Math.round(px)));
const widthsOf = (doc: Y.Doc) => doc.getMap<number>("colWidths");
const heightsOf = (doc: Y.Doc) => doc.getMap<number>("rowHeights");

/** Set a column's width in pixels as one undoable edit (clamped to 40-600); null puts it back to the default. */
export function setColumnWidth(doc: Y.Doc, letter: string, px: number | null): void {
  if (!/^[A-Z]$/.test(letter) || letter.charCodeAt(0) - 65 >= COLS) return;
  if (px !== null && !Number.isFinite(px)) return;
  editSheet(doc, () => (px === null ? widthsOf(doc).delete(letter) : widthsOf(doc).set(letter, clampPx(px, WIDTH))));
}

/** Set a row's height (0-based row) as one undoable edit (clamped to 24-400); null puts it back to the default. */
export function setRowHeight(doc: Y.Doc, row: number, px: number | null): void {
  if (!Number.isInteger(row) || row < 0 || row >= ROWS) return;
  if (px !== null && !Number.isFinite(px)) return;
  const key = String(row + 1);
  editSheet(doc, () => (px === null ? heightsOf(doc).delete(key) : heightsOf(doc).set(key, clampPx(px, HEIGHT))));
}

/** Everything a structural change reads, copied out of the shared maps (values of the wrong type, which only a broken peer writes, are left out). */
export function readStructureInput(doc: Y.Doc): StructureInput {
  const texts = (m: Y.Map<string>) => new Map([...m].filter(([, v]) => typeof v === "string"));
  const nums = (m: Y.Map<number>) => new Map([...m].filter(([, v]) => typeof v === "number" && Number.isFinite(v)));
  return {
    cells: texts(doc.getMap<string>("cells")),
    types: texts(doc.getMap<string>("columnTypes")),
    widths: nums(widthsOf(doc)),
    heights: nums(heightsOf(doc)),
    charts: readCharts(doc).map((c) => ({ id: c.id, range: c.range })),
  };
}

/** Apply a plan from `planStructure` as one undoable edit: cells, column types, widths, heights, and chart ranges. */
export function applyStructure(doc: Y.Doc, plan: StructurePlan): void {
  editSheet(doc, () => {
    const put = <V>(m: Y.Map<V>, e: { writes: [string, V][]; deletes: string[] }) => {
      for (const k of e.deletes) m.delete(k);
      for (const [k, v] of e.writes) m.set(k, v);
    };
    put(doc.getMap<string>("cells"), plan.cells);
    put(doc.getMap<string>("columnTypes"), plan.types);
    put(widthsOf(doc), plan.widths);
    put(heightsOf(doc), plan.heights);
    const arr = chartsOf(doc);
    const byId = (id: string) => arr.toArray().findIndex((x) => x instanceof Y.Map && x.get("id") === id);
    for (const u of plan.charts.updates) {
      const m = arr.get(byId(u.id));
      if (m instanceof Y.Map && parseRange(u.range)) m.set("range", u.range);
    }
    for (const id of plan.charts.removed) {
      const i = byId(id);
      if (i >= 0) arr.delete(i, 1);
    }
  });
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
