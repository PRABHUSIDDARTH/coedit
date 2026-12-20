import { COLS, ROWS } from "./formula";
import type { Range } from "./sheet-range";

/**
 * Move the A1-style references in a formula by (dRow, dCol), the way copy and paste does:
 * `$` parts stay put, a reference pushed off the 26 x 200 grid becomes `#REF!` (a range
 * with either end off the grid becomes one `#REF!`). Text that is not a formula comes back
 * unchanged. A scanner, not one big regex, so a long formula stays linear.
 *
 * With `move` (the range a cut came from) it is a move, not a copy: only references to cells
 * inside that range follow the block (a range only when both ends are inside, `$` included);
 * every other reference keeps pointing where it pointed.
 */
export function shiftFormula(raw: string, dRow: number, dCol: number, move?: Range): { text: string; offGrid: number } {
  const lead = raw.length - raw.trimStart().length;
  if (!raw.startsWith("=", lead) || (dRow === 0 && dCol === 0)) return { text: raw, offGrid: 0 };
  const s = raw;
  const n = s.length;
  const out: string[] = [s.slice(0, lead)];
  let offGrid = 0;
  let i = lead;

  const isWord = (ch: string | undefined) => ch !== undefined && /[A-Za-z0-9_]/.test(ch);
  const isLetter = (ch: string | undefined) => ch !== undefined && /[A-Za-z]/.test(ch);
  const isDigit = (ch: string | undefined) => ch !== undefined && ch >= "0" && ch <= "9";
  const after = (j: number) => !(isWord(s[j]) || s[j] === "(");

  /** Row digits [1-9]\d{0,2} at j; returns [row index, end] or null. */
  const rowAt = (j: number): [number, number] | null => {
    if (!isDigit(s[j]) || s[j] === "0") return null;
    let k = j + 1;
    while (k < j + 3 && isDigit(s[k])) k++;
    if (isDigit(s[k])) return null;
    return [Number(s.slice(j, k)) - 1, k];
  };

  interface Ref { col: number; row: number; absCol: boolean; absRow: boolean; lower: boolean; start: number; end: number }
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

  const colText = (col: number, abs: boolean, lower: boolean) => {
    const c = String.fromCharCode(65 + col);
    return (abs ? "$" : "") + (lower ? c.toLowerCase() : c);
  };
  const moveCol = (col: number, abs: boolean) => (abs ? col : col + dCol);
  const moveRow = (row: number, abs: boolean) => (abs ? row : row + dRow);
  const colOk = (c: number) => c >= 0 && c < COLS;
  const rowOk = (r: number) => r >= 0 && r < ROWS;
  const cellText = (r: Ref): string | null => {
    const col = moveCol(r.col, r.absCol);
    const row = moveRow(r.row, r.absRow);
    if (!colOk(col) || !rowOk(row)) return null;
    return `${colText(col, r.absCol, r.lower)}${r.absRow ? "$" : ""}${row + 1}`;
  };
  const inside = (r: Ref) => move !== undefined && r.col >= move.c0 && r.col <= move.c1 && r.row >= move.r0 && r.row <= move.r1;
  const movedText = (r: Ref): string | null => {
    const col = r.col + dCol;
    const row = r.row + dRow;
    if (!colOk(col) || !rowOk(row)) return null;
    return `${colText(col, r.absCol, r.lower)}${r.absRow ? "$" : ""}${row + 1}`;
  };
  /** A single reference's new text (null: off the grid). In a move, references outside the block stay as written. */
  const place = (r: Ref): string | null => (move ? (inside(r) ? movedText(r) : s.slice(r.start, r.end)) : cellText(r));
  const emit = (text: string | null, end: number) => {
    if (text === null) { out.push("#REF!"); offGrid++; } else out.push(text);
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
    const fresh = !(isWord(prev) || prev === "." || prev === "$");
    if (fresh && (ch === "$" || isLetter(ch) || isDigit(ch))) {
      const c1 = cellAt(i);
      if (c1) {
        if (s[c1.end] === ":") {
          const c2 = cellAt(c1.end + 1);
          if (c2) {
            if (move && !(inside(c1) && inside(c2))) { out.push(s.slice(i, c2.end)); i = c2.end; continue; }
            const a = move ? movedText(c1) : cellText(c1);
            const b = move ? movedText(c2) : cellText(c2);
            emit(a !== null && b !== null ? `${a}:${b}` : null, c2.end);
            continue;
          }
        }
        emit(place(c1), c1.end);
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
          if (move) { out.push(s.slice(i, l + 1)); i = l + 1; continue; }
          const lowA = s[j] !== s[j].toUpperCase();
          const lowB = s[l] !== s[l].toUpperCase();
          const ca = moveCol(s[j].toUpperCase().charCodeAt(0) - 65, a1);
          const cb = moveCol(s[l].toUpperCase().charCodeAt(0) - 65, a2);
          emit(colOk(ca) && colOk(cb) ? `${colText(ca, a1, lowA)}:${colText(cb, a2, lowB)}` : null, l + 1);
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
          if (move) { out.push(s.slice(i, r2[1])); i = r2[1]; continue; }
          const ra = moveRow(r1[0], r1abs);
          const rb = moveRow(r2[0], r2abs);
          emit(rowOk(ra) && rowOk(rb) ? `${r1abs ? "$" : ""}${ra + 1}:${r2abs ? "$" : ""}${rb + 1}` : null, r2[1]);
          continue;
        }
      }
    }
    out.push(ch);
    i++;
  }
  return { text: out.join(""), offGrid };
}
