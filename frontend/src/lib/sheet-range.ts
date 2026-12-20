import { columnName, COLS, ROWS } from "./formula";

/** A rectangle of cells, corners inclusive (the same shape `parseRange` in chart.ts returns). */
export interface Range { c0: number; r0: number; c1: number; r1: number }
interface Pos { row: number; col: number }

/** The normalised rectangle between two corners, whichever way round they are. */
export const rangeOf = (a: Pos, b: Pos): Range => ({
  c0: Math.min(a.col, b.col),
  r0: Math.min(a.row, b.row),
  c1: Math.max(a.col, b.col),
  r1: Math.max(a.row, b.row),
});

export const inRange = (r: Range, row: number, col: number): boolean =>
  row >= r.r0 && row <= r.r1 && col >= r.c0 && col <= r.c1;

export const sizeOf = (r: Range): { rows: number; cols: number } => ({ rows: r.r1 - r.r0 + 1, cols: r.c1 - r.c0 + 1 });

export const clampRange = (r: Range): Range => ({
  c0: Math.max(0, Math.min(COLS - 1, r.c0)),
  r0: Math.max(0, Math.min(ROWS - 1, r.r0)),
  c1: Math.max(0, Math.min(COLS - 1, r.c1)),
  r1: Math.max(0, Math.min(ROWS - 1, r.r1)),
});

/** "B2" for one cell, "B2:D6" for a block. */
export function rangeLabel(r: Range): string {
  const a = `${columnName(r.c0)}${r.r0 + 1}`;
  return r.c0 === r.c1 && r.r0 === r.r1 ? a : `${a}:${columnName(r.c1)}${r.r1 + 1}`;
}
