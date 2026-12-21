import { COLS, ROWS } from "./grid";
import type { Range } from "./sheet-range";

interface Ref { col: number; row: number; absCol: boolean; absRow: boolean; lower: boolean; start: number; end: number }
interface ColEnd { col: number; abs: boolean; lower: boolean }
interface RowEnd { row: number; abs: boolean }
type Unit =
  | { kind: "cell"; a: Ref }
  | { kind: "range"; a: Ref; b: Ref }
  | { kind: "cols"; a: ColEnd; b: ColEnd }
  | { kind: "rows"; a: RowEnd; b: RowEnd };

const colOk = (c: number) => Number.isInteger(c) && c >= 0 && c < COLS;
/** A row a reference may move to: on the grid, or anywhere below it if it already pointed past the grid (`A1:A500` is a way to say "the whole column"). */
const rowFits = (row: number, from: number) => Number.isInteger(row) && row >= 0 && (row < ROWS || from >= ROWS);
const colText = (col: number, abs: boolean, lower: boolean) => {
  const c = String.fromCharCode(65 + col);
  return (abs ? "$" : "") + (lower ? c.toLowerCase() : c);
};
const cellOut = (col: number, row: number, r: { row: number; absCol: boolean; absRow: boolean; lower: boolean }): string | null =>
  colOk(col) && rowFits(row, r.row) ? `${colText(col, r.absCol, r.lower)}${r.absRow ? "$" : ""}${row + 1}` : null;

/**
 * The scanner both formula rewriters share. Walks a formula and hands each reference (a cell, `A1:B2`,
 * whole columns `A:B`, whole rows `1:3`) to `handle`, which returns its new text, `null` for `#REF!`
 * (counted in `offGrid`), or `undefined` to leave it as written. Strings and function names are never
 * touched, and text that is not a formula comes back unchanged. A scanner, not one big regex, so a
 * long formula stays linear. With `skipQualified`, a reference to another sheet (`Sheet2!A1`) is left
 * alone; `Sheet1!` is this sheet (the engine's name for it) and is handled like any other.
 */
function scanFormula(raw: string, handle: (u: Unit) => string | null | undefined, skipQualified: boolean): { text: string; offGrid: number } {
  const lead = raw.length - raw.trimStart().length;
  if (!raw.startsWith("=", lead)) return { text: raw, offGrid: 0 };
  const s = raw;
  const n = s.length;
  const out: string[] = [s.slice(0, lead)];
  let offGrid = 0;
  let i = lead;

  const isWord = (ch: string | undefined) => ch !== undefined && /[A-Za-z0-9_]/.test(ch);
  const isLetter = (ch: string | undefined) => ch !== undefined && /[A-Za-z]/.test(ch);
  const isDigit = (ch: string | undefined) => ch !== undefined && ch >= "0" && ch <= "9";
  const after = (j: number) => !(isWord(s[j]) || s[j] === "(");

  /** Row digits [1-9]\d{0,6} at j; returns [row index, end] or null. */
  const rowAt = (j: number): [number, number] | null => {
    if (!isDigit(s[j]) || s[j] === "0") return null;
    let k = j + 1;
    while (k < j + 7 && isDigit(s[k])) k++;
    if (isDigit(s[k])) return null;
    return [Number(s.slice(j, k)) - 1, k];
  };
  const cellAt = (j0: number): Ref | null => {
    let j = j0;
    const absCol = s[j] === "$";
    if (absCol) j++;
    if (!isLetter(s[j])) return null;
    const lower = s[j] !== s[j].toUpperCase();
    const col = s[j].toUpperCase().charCodeAt(0) - 65;
    j++;
    const absRow = s[j] === "$";
    if (absRow) j++;
    const r = rowAt(j);
    if (!r || !after(r[1])) return null;
    return { col, row: r[0], absCol, absRow, lower, start: j0, end: r[1] };
  };
  const emit = (text: string | null | undefined, from: number, end: number) => {
    if (text === undefined) out.push(s.slice(from, end));
    else if (text === null) { out.push("#REF!"); offGrid++; } else out.push(text);
    i = end;
  };

  while (i < n) {
    const ch = s[i];
    if (ch === '"') {
      let j = i + 1;
      while (j < n) {
        if (s[j] === '"') { if (s[j + 1] === '"') j += 2; else break; } else j++;
      }
      j = Math.min(j + 1, n);
      out.push(s.slice(i, j));
      i = j;
      continue;
    }
    const prev = s[i - 1];
    if (skipQualified && prev === "!" && (ch === "$" || isLetter(ch)) && !/(^|[^A-Za-z0-9_.])'?sheet1'?!$/i.test(s.slice(Math.max(0, i - 12), i))) {
      const q1 = cellAt(i);
      if (q1) {
        const q2 = s[q1.end] === ":" ? cellAt(q1.end + 1) : null;
        const end = q2 ? q2.end : q1.end;
        out.push(s.slice(i, end));
        i = end;
        continue;
      }
    }
    const fresh = !(isWord(prev) || prev === "." || prev === "$");
    if (fresh && (ch === "$" || isLetter(ch) || isDigit(ch))) {
      const c1 = cellAt(i);
      if (c1) {
        if (s[c1.end] === ":") {
          const c2 = cellAt(c1.end + 1);
          if (c2) { emit(handle({ kind: "range", a: c1, b: c2 }), i, c2.end); continue; }
        }
        emit(handle({ kind: "cell", a: c1 }), i, c1.end);
        continue;
      }
      // Whole columns: A:B, $A:$B
      let j = i;
      const a1 = s[j] === "$";
      if (a1) j++;
      if (isLetter(s[j]) && s[j + 1] === ":") {
        const k = j + 2;
        const a2 = s[k] === "$";
        const l = a2 ? k + 1 : k;
        if (isLetter(s[l]) && after(l + 1)) {
          const a: ColEnd = { col: s[j].toUpperCase().charCodeAt(0) - 65, abs: a1, lower: s[j] !== s[j].toUpperCase() };
          const b: ColEnd = { col: s[l].toUpperCase().charCodeAt(0) - 65, abs: a2, lower: s[l] !== s[l].toUpperCase() };
          emit(handle({ kind: "cols", a, b }), i, l + 1);
          continue;
        }
      }
      // Whole rows: 1:3, $1:$3
      j = i;
      const r1abs = s[j] === "$";
      if (r1abs) j++;
      const r1 = rowAt(j);
      if (r1 && s[r1[1]] === ":") {
        let k = r1[1] + 1;
        const r2abs = s[k] === "$";
        if (r2abs) k++;
        const r2 = rowAt(k);
        if (r2 && after(r2[1])) {
          emit(handle({ kind: "rows", a: { row: r1[0], abs: r1abs }, b: { row: r2[0], abs: r2abs } }), i, r2[1]);
          continue;
        }
      }
    }
    out.push(ch);
    i++;
  }
  return { text: out.join(""), offGrid };
}

/**
 * Move the A1-style references in a formula by (dRow, dCol), the way copy and paste does:
 * `$` parts stay put, a reference pushed off the 26 x 200 grid becomes `#REF!` (a range
 * with either end off the grid becomes one `#REF!`). Text that is not a formula comes back
 * unchanged.
 *
 * With `move` (the range a cut came from) it is a move, not a copy: only references to cells
 * inside that range follow the block (a range only when both ends are inside, `$` included);
 * every other reference keeps pointing where it pointed.
 */
export function shiftFormula(raw: string, dRow: number, dCol: number, move?: Range): { text: string; offGrid: number } {
  if (dRow === 0 && dCol === 0) return { text: raw, offGrid: 0 };
  const inside = (r: Ref) => move !== undefined && r.col >= move.c0 && r.col <= move.c1 && r.row >= move.r0 && r.row <= move.r1;
  const copied = (r: Ref) => cellOut(r.absCol ? r.col : r.col + dCol, r.absRow ? r.row : r.row + dRow, r);
  const moved = (r: Ref) => cellOut(r.col + dCol, r.row + dRow, r);
  return scanFormula(raw, (u) => {
    if (u.kind === "cell") return move ? (inside(u.a) ? moved(u.a) : undefined) : copied(u.a);
    if (u.kind === "range") {
      if (move && !(inside(u.a) && inside(u.b))) return undefined;
      const a = move ? moved(u.a) : copied(u.a);
      const b = move ? moved(u.b) : copied(u.b);
      return a !== null && b !== null ? `${a}:${b}` : null;
    }
    if (move) return undefined;
    if (u.kind === "cols") {
      const ca = u.a.abs ? u.a.col : u.a.col + dCol;
      const cb = u.b.abs ? u.b.col : u.b.col + dCol;
      return colOk(ca) && colOk(cb) ? `${colText(ca, u.a.abs, u.a.lower)}:${colText(cb, u.b.abs, u.b.lower)}` : null;
    }
    const ra = u.a.abs ? u.a.row : u.a.row + dRow;
    const rb = u.b.abs ? u.b.row : u.b.row + dRow;
    return rowFits(ra, u.a.row) && rowFits(rb, u.b.row) ? `${u.a.abs ? "$" : ""}${ra + 1}:${u.b.abs ? "$" : ""}${rb + 1}` : null;
  }, false);
}

/** One reference as `rewriteReferences` shows it to a visitor: 0-based, ends as written (a range may be reversed). */
export type RefUnit =
  | { kind: "cell"; col: number; row: number }
  | { kind: "range"; c0: number; r0: number; c1: number; r1: number }
  | { kind: "cols"; c0: number; c1: number }
  | { kind: "rows"; r0: number; r1: number };

/**
 * Rewrite the references in a formula with a visitor that sees whole references (a range at once, not
 * each end alone): it returns a unit of the same kind with the new numbers, `null` for `#REF!`, or
 * `undefined` to keep the reference as written. `$` flags and letter case stay with their position; a
 * result off the grid (column outside A-Z, a row pushed past 200) becomes `#REF!`. References to other
 * sheets are left alone.
 */
export function rewriteReferences(raw: string, visit: (ref: RefUnit) => RefUnit | null | undefined): { text: string; offGrid: number } {
  return scanFormula(raw, (u) => {
    if (u.kind === "cell") {
      const r = visit({ kind: "cell", col: u.a.col, row: u.a.row });
      if (r === undefined) return undefined;
      return r && r.kind === "cell" ? cellOut(r.col, r.row, u.a) : null;
    }
    if (u.kind === "range") {
      const r = visit({ kind: "range", c0: u.a.col, r0: u.a.row, c1: u.b.col, r1: u.b.row });
      if (r === undefined) return undefined;
      if (!r || r.kind !== "range") return null;
      const a = cellOut(r.c0, r.r0, u.a);
      const b = cellOut(r.c1, r.r1, u.b);
      return a !== null && b !== null ? `${a}:${b}` : null;
    }
    if (u.kind === "cols") {
      const r = visit({ kind: "cols", c0: u.a.col, c1: u.b.col });
      if (r === undefined) return undefined;
      return r && r.kind === "cols" && colOk(r.c0) && colOk(r.c1) ? `${colText(r.c0, u.a.abs, u.a.lower)}:${colText(r.c1, u.b.abs, u.b.lower)}` : null;
    }
    const r = visit({ kind: "rows", r0: u.a.row, r1: u.b.row });
    if (r === undefined) return undefined;
    return r && r.kind === "rows" && rowFits(r.r0, u.a.row) && rowFits(r.r1, u.b.row) ? `${u.a.abs ? "$" : ""}${r.r0 + 1}:${u.b.abs ? "$" : ""}${r.r1 + 1}` : null;
  }, true);
}
