import { parseRange } from "./chart";
import { cellKey, columnName, parseKey } from "./formula";
import { COLS, ROWS } from "./grid";
import { rewriteReferences, type RefUnit } from "./sheet-refs";

/** One structural change. `at` is a 0-based row or column index: an insert puts `count` blank rows or columns in front of it. */
export interface StructureOp { axis: "row" | "col"; kind: "insert" | "delete"; at: number; count: number }

/** Everything a structural change reads, as plain maps (no Yjs). Row-height keys are 1-based row numbers; width and type keys are column letters. */
export interface StructureInput {
  cells: ReadonlyMap<string, string>;
  types: ReadonlyMap<string, string>;
  widths: ReadonlyMap<string, number>;
  heights: ReadonlyMap<string, number>;
  charts: readonly { id: string; range: string }[];
}

interface Edits<V> { writes: [string, V][]; deletes: string[] }
/** What to change, and nothing else; apply it in one transaction. */
export interface StructurePlan {
  cells: Edits<string>;
  types: Edits<string>;
  widths: Edits<number>;
  heights: Edits<number>;
  charts: { updates: { id: string; range: string }[]; removed: string[] };
  /** References that became #REF!. */
  offGrid: number;
}

/** The place a structure change is kept: the sheet is addressed by position here and nowhere else, so a later move to stable ids replaces this module. */
export function planStructure(input: StructureInput, op: StructureOp): StructurePlan | { refused: string } {
  const size = op.axis === "row" ? ROWS : COLS;
  if (![op.at, op.count].every(Number.isInteger) || op.count < 1 || op.at < 0 || op.at >= size) return { refused: "That change is not possible here." };
  const count = Math.min(op.count, op.kind === "delete" ? size - op.at : size);
  const insert = op.kind === "insert";
  const d1 = op.at + count - 1; // last index of a deleted band

  /** New index of one row or column; null when it is deleted or pushed off the grid. An index already past the grid (only a reference can have one) just moves. */
  const mapIndex = (i: number): number | null => {
    if (insert) { const j = i >= op.at ? i + count : i; return j < size || i >= size ? j : null; }
    return i < op.at ? i : i <= d1 ? null : i - count;
  };
  /** New ends of a span (lo <= hi). Null when it is gone: wholly deleted, or pushed wholly off the grid. */
  const mapSpan = (lo: number, hi: number): [number, number] | null => {
    if (insert) {
      const [nl, nh] = hi < op.at ? [lo, hi] : lo >= op.at ? [lo + count, hi + count] : [lo, hi + count];
      return nl >= size && lo < size ? null : [nl, hi < size ? Math.min(nh, size - 1) : nh];
    }
    if (hi < op.at) return [lo, hi];
    if (lo > d1) return [lo - count, hi - count];
    if (lo >= op.at && hi <= d1) return null;
    return [lo < op.at ? lo : op.at, hi > d1 ? hi - count : op.at - 1];
  };
  /** The same, for two ends in the order they were written (a reversed range keeps its order). */
  const mapEnds = (a: number, b: number): [number, number] | null => {
    const m = mapSpan(Math.min(a, b), Math.max(a, b));
    return m ? (a <= b ? m : [m[1], m[0]]) : null;
  };
  const isRow = op.axis === "row";

  // Cells: work out where each lands, and refuse an insert that would push content off the grid.
  const final = new Map<string, string>();
  let lost = 0;
  let offGrid = 0;
  for (const [key, raw] of input.cells) {
    const p = parseKey(key);
    if (!p) continue;
    const j = mapIndex(isRow ? p.row : p.col);
    if (j === null) { if (insert && raw !== "") lost++; continue; }
    const text = rewriteReferences(raw, (ref) => visit(ref));
    offGrid += text.offGrid;
    final.set(isRow ? cellKey(p.col, j) : cellKey(j, p.row), text.text);
  }
  if (lost > 0) {
    return { refused: `Can't insert: ${lost} cell${lost === 1 ? "" : "s"} with content would be pushed off the ${isRow ? "bottom" : "right edge"} of the sheet.` };
  }

  function visit(ref: RefUnit): RefUnit | null | undefined {
    if (ref.kind === "cell") {
      const j = mapIndex(isRow ? ref.row : ref.col);
      if (j === null) return null;
      return isRow ? { ...ref, row: j } : { ...ref, col: j };
    }
    if (ref.kind === "range") {
      const m = isRow ? mapEnds(ref.r0, ref.r1) : mapEnds(ref.c0, ref.c1);
      if (!m) return null;
      return isRow ? { ...ref, r0: m[0], r1: m[1] } : { ...ref, c0: m[0], c1: m[1] };
    }
    if (ref.kind === "cols") {
      if (isRow) return undefined;
      const m = mapEnds(ref.c0, ref.c1);
      return m ? { kind: "cols", c0: m[0], c1: m[1] } : null;
    }
    if (!isRow) return undefined;
    const m = mapEnds(ref.r0, ref.r1);
    return m ? { kind: "rows", r0: m[0], r1: m[1] } : null;
  }

  /** Move a keyed map along the axis and list what changed. */
  function keyed<V>(old: ReadonlyMap<string, V>, onAxis: boolean, indexOf: (k: string) => number | null, keyOf: (i: number) => string): Edits<V> {
    if (!onAxis) return { writes: [], deletes: [] };
    const next = new Map<string, V>();
    for (const [k, v] of old) {
      const i = indexOf(k);
      if (i === null) continue;
      const j = mapIndex(i);
      if (j !== null) next.set(keyOf(j), v);
    }
    return diff(old, next);
  }
  const letter = (k: string) => (/^[A-Z]$/.test(k) ? k.charCodeAt(0) - 65 : null);
  const rowNo = (k: string) => (/^[1-9]\d{0,2}$/.test(k) && Number(k) <= ROWS ? Number(k) - 1 : null);

  const charts: StructurePlan["charts"] = { updates: [], removed: [] };
  for (const c of input.charts) {
    const r = parseRange(c.range);
    if (!r) continue;
    const m = isRow ? mapSpan(r.r0, r.r1) : mapSpan(r.c0, r.c1);
    if (!m) { charts.removed.push(c.id); continue; }
    const range = isRow ? `${columnName(r.c0)}${m[0] + 1}:${columnName(r.c1)}${m[1] + 1}` : `${columnName(m[0])}${r.r0 + 1}:${columnName(m[1])}${r.r1 + 1}`;
    if (range !== c.range) charts.updates.push({ id: c.id, range });
  }

  return {
    cells: diff(input.cells, final),
    types: keyed(input.types, !isRow, letter, columnName),
    widths: keyed(input.widths, !isRow, letter, columnName),
    heights: keyed(input.heights, isRow, rowNo, (i) => String(i + 1)),
    charts,
    offGrid,
  };
}

/** What a map needs to become `next`: keys whose value differs, and keys that are gone. */
function diff<V>(old: ReadonlyMap<string, V>, next: ReadonlyMap<string, V>): Edits<V> {
  const writes: [string, V][] = [];
  for (const [k, v] of next) if (old.get(k) !== v) writes.push([k, v]);
  const deletes: string[] = [];
  for (const k of old.keys()) if (!next.has(k)) deletes.push(k);
  return { writes, deletes };
}

const plural = (n: number, one: string) => (n === 1 ? one : `${one}s`);

/** The change in words, for the note other editors see: "inserted 2 rows above row 7", "deleted columns C-D". */
export function describeOp(op: StructureOp): string {
  const name = (i: number) => (op.axis === "row" ? String(i + 1) : columnName(i));
  const unit = op.axis === "row" ? "row" : "column";
  if (op.kind === "insert") return `inserted ${op.count} ${plural(op.count, unit)} ${op.axis === "row" ? "above row" : "left of"} ${name(op.at)}`;
  return op.count === 1 ? `deleted ${unit} ${name(op.at)}` : `deleted ${unit}s ${name(op.at)}-${name(op.at + op.count - 1)}`;
}
