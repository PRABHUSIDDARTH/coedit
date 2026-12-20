/** Plain table and crop values, and the allowlists that bound anything arriving from a peer, the clipboard or a file. */

export interface TableData { rows: string[][]; colW: number[]; header: boolean }
export const TABLE_LIMITS = { rows: 20, cols: 12, cell: 2000 };

const fin = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** A bounded, rectangular table, or null when `raw` is not a table. `cols` forces the column count (rows are cut or padded to it). */
export function cleanTable(raw: unknown, cols?: number): TableData | null {
  if (typeof raw !== "object" || raw === null) return null;
  const o = raw as { rows?: unknown; colW?: unknown; header?: unknown };
  if (!Array.isArray(o.rows) || o.rows.length === 0) return null;
  const rows = o.rows.slice(0, TABLE_LIMITS.rows).map((r) =>
    (Array.isArray(r) ? r : []).slice(0, TABLE_LIMITS.cols).map((c) => (typeof c === "string" ? c.slice(0, TABLE_LIMITS.cell) : "")));
  const n = Math.min(TABLE_LIMITS.cols, cols ?? Math.max(...rows.map((r) => r.length)));
  if (n < 1) return null;
  const square = rows.map((r) => Array.from({ length: n }, (_, i) => r[i] ?? ""));
  let w = Array.isArray(o.colW) && o.colW.length === n && o.colW.every((x) => fin(x) && x > 0) ? (o.colW as number[]) : null;
  const sum = w ? w.reduce((a, b) => a + b, 0) : 0;
  if (!Number.isFinite(sum)) w = null; // widths too large to add up
  return { rows: square, colW: w ? w.map((x) => x / sum) : Array.from({ length: n }, () => 1 / n), header: o.header === true };
}

export function evenTable(rows: number, cols: number, header = true): TableData {
  const r = Math.min(TABLE_LIMITS.rows, Math.max(1, rows)), c = Math.min(TABLE_LIMITS.cols, Math.max(1, cols));
  return { rows: Array.from({ length: r }, () => Array.from({ length: c }, () => "")), colW: Array.from({ length: c }, () => 1 / c), header };
}

/** Fractions of an image hidden on each side. */
export interface Crop { l: number; t: number; r: number; b: number }
export const NO_CROP: Crop = { l: 0, t: 0, r: 0, b: 0 };
export const CROP_MAX = 0.95;

export function cleanCrop(raw: unknown): Crop {
  if (typeof raw !== "object" || raw === null) return { ...NO_CROP };
  const o = raw as Record<string, unknown>;
  const side = (v: unknown) => (fin(v) ? Math.min(CROP_MAX, Math.max(0, v)) : 0);
  const l = side(o.l), t = side(o.t);
  let r = side(o.r), b = side(o.b);
  if (l + r > CROP_MAX) r = CROP_MAX - l;
  if (t + b > CROP_MAX) b = CROP_MAX - t;
  return { l, t, r, b };
}
