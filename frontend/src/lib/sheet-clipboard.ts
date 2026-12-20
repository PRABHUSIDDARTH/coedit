import Papa from "papaparse";
import { cellKey, COLS, ROWS } from "./formula";
import type { Range } from "./sheet-range";
import { shiftFormula } from "./sheet-refs";

/** The custom clipboard type: a block with its raw inputs, readable only inside a real copy event. */
export const SHEET_MIME = "application/x-coedit-sheet+json";
export const MAX_CELL_TEXT = 10_000;
const MAX_INPUT = 2_000_000;
const MAX_PAYLOAD = 5_000_000;

/** Raw cell inputs and where the top-left cell was copied from (column and row indexes). */
export interface Block { origin: { c0: number; r0: number }; rows: string[][] }

export function copyPayload(fileId: string, block: Block): string {
  return JSON.stringify({ version: 1, fileId, origin: block.origin, rows: block.rows });
}

const int = (v: unknown, max: number): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0 && v < max;

/** Strict reader for our own clipboard type; null for anything else. Never throws. */
export function parseSheetPayload(raw: string): { fileId: string; block: Block } | null {
  if (typeof raw !== "string" || raw.length === 0 || raw.length > MAX_PAYLOAD) return null;
  try {
    const o: unknown = JSON.parse(raw);
    if (typeof o !== "object" || o === null || Array.isArray(o)) return null;
    const p = o as Record<string, unknown>;
    if (p.version !== 1 || typeof p.fileId !== "string" || !/^[A-Za-z0-9-]{1,64}$/.test(p.fileId)) return null;
    const origin = p.origin as Record<string, unknown> | null;
    if (typeof origin !== "object" || origin === null || !int(origin.c0, COLS) || !int(origin.r0, ROWS)) return null;
    const rows = p.rows;
    if (!Array.isArray(rows) || rows.length < 1 || rows.length > ROWS) return null;
    let width = -1;
    const clean: string[][] = [];
    for (const r of rows) {
      if (!Array.isArray(r) || r.length < 1 || r.length > COLS) return null;
      if (width === -1) width = r.length;
      else if (r.length !== width) return null;
      if (!r.every((c) => typeof c === "string")) return null;
      clean.push(r.map((c: string) => c.slice(0, MAX_CELL_TEXT)));
    }
    return { fileId: p.fileId, block: { origin: { c0: origin.c0, r0: origin.r0 }, rows: clean } };
  } catch {
    return null;
  }
}

/** Tab-separated text as Excel and Google Sheets write it: cells with a tab, newline or quote are quoted. */
export function toTsv(rows: string[][]): string {
  const cell = (c: string) => (/[\t\n\r"]/.test(c) ? `"${c.replace(/"/g, '""')}"` : c);
  return rows.map((r) => r.map(cell).join("\t")).join("\n");
}

/** Parse pasted tab-separated text, cut to 100 rows x 26 columns and 10,000 characters a cell. */
export function parseTsv(text: string): string[][] {
  if (typeof text !== "string" || text === "") return [];
  const { data } = Papa.parse<string[]>(text.slice(0, MAX_INPUT), { delimiter: "\t", skipEmptyLines: false });
  if (data.length > 0 && data[data.length - 1].length === 1 && data[data.length - 1][0] === "") data.pop();
  return data.slice(0, ROWS).map((r) => r.slice(0, COLS).map((c) => c.slice(0, MAX_CELL_TEXT)));
}

/**
 * What a paste writes: `[cell key, raw input]` pairs (an empty input clears the cell). A block copied
 * inside Coedit has its formulas shifted by how far it moved; a block that exactly divides the
 * selection repeats to fill it. Cells past column Z or row 100 are dropped and counted. With `move`
 * (the range a cut came from) formulas keep their targets instead of shifting (see `shiftFormula`)
 * and the block is not tiled.
 */
export function planPaste(
  block: Block | null,
  rows: string[][],
  at: { row: number; col: number },
  selection: Range,
  move?: Range,
): { writes: [string, string][]; dropped: number; offGrid: number } {
  const src = block ? block.rows : rows;
  const h = src.length;
  const w = src.reduce((m, r) => Math.max(m, r.length), 0);
  const out = { writes: [] as [string, string][], dropped: 0, offGrid: 0 };
  if (h === 0 || w === 0) return out;
  const selH = selection.r1 - selection.r0 + 1;
  const selW = selection.c1 - selection.c0 + 1;
  const tilesR = !move && selH > h && selH % h === 0 ? selH / h : 1;
  const tilesC = !move && selW > w && selW % w === 0 ? selW / w : 1;
  for (let i = 0; i < h * tilesR; i++) {
    for (let j = 0; j < w * tilesC; j++) {
      const row = at.row + i;
      const col = at.col + j;
      if (row >= ROWS || col >= COLS) { out.dropped++; continue; }
      const sr = i % h;
      const sc = j % w;
      let text = (src[sr][sc] ?? "").slice(0, MAX_CELL_TEXT);
      if (block) {
        const s = shiftFormula(text, row - (block.origin.r0 + sr), col - (block.origin.c0 + sc), move);
        text = s.text;
        out.offGrid += s.offGrid;
      }
      out.writes.push([cellKey(col, row), text]);
    }
  }
  return out;
}
