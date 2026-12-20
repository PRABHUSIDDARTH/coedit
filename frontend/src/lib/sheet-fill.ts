import { NUMBER } from "./formula";
import { shiftFormula } from "./sheet-refs";

export type FillDirection = "down" | "up" | "right" | "left";

const isNumber = (v: string) => NUMBER.test(v.trim());
const round = (x: number) => String(Number(x.toPrecision(10)));

/** "Q01" -> {prefix "Q", n 1, width 2}; null for plain text, decimals ("v1.5"), dates ("2026-01-30"), times ("10:30") and huge numbers. */
function textNumber(v: string): { prefix: string; n: number; width: number } | null {
  const m = /^([\s\S]*?)(\d+)$/.exec(v);
  if (!m || m[2].length > 15) return null;
  // The number is the tail of a longer numeric token (a decimal, a date, a time): stepping it makes nonsense.
  if (/\d[-/:.]$/.test(m[1])) return null;
  return { prefix: m[1], n: Number(m[2]), width: m[2].length > 1 && m[2].startsWith("0") ? m[2].length : 0 };
}

/** The new values for one line (a column when filling down/up, a row for right/left), nearest first. */
function fillLine(v: string[], count: number, backward: boolean, vertical: boolean): { out: string[]; offGrid: number } {
  const m = v.length;
  const out: string[] = [];
  let offGrid = 0;

  if (m > 0 && v.every(isNumber)) {
    const n = v.map((x) => Number(x.trim()));
    if (m === 1) return { out: Array.from({ length: count }, () => v[0]), offGrid };
    const step = backward ? n[1] - n[0] : n[m - 1] - n[m - 2];
    const start = backward ? n[0] : n[m - 1];
    for (let t = 1; t <= count; t++) out.push(round(backward ? start - t * step : start + t * step));
    return { out, offGrid };
  }

  // A formula is never a series: it shifts instead.
  const parts = m > 0 && !v.some((x) => x.trimStart().startsWith("=")) ? v.map(textNumber) : [];
  if (parts.length > 0 && parts.every((p) => p !== null) && parts.every((p) => p!.prefix === parts[0]!.prefix)) {
    const ns = parts.map((p) => p!.n);
    const diffs = ns.slice(1).map((x, i) => x - ns[i]);
    if (diffs.every((d) => d === (diffs[0] ?? 0))) {
      const step = m === 1 ? 1 : diffs[0];
      const edge = backward ? parts[0]! : parts[m - 1]!;
      let series = true;
      for (let t = 1; t <= count; t++) {
        const next = backward ? edge.n - t * step : edge.n + t * step;
        if (next < 0 || next > Number.MAX_SAFE_INTEGER) { series = false; break; }
        out.push(`${edge.prefix}${String(next).padStart(edge.width, "0")}`);
      }
      if (series) return { out, offGrid };
      out.length = 0;
    }
  }

  // Anything else cycles; formulas move with the cell they are copied to.
  for (let t = 1; t <= count; t++) {
    const j = backward ? m - 1 - ((t - 1) % m) : (t - 1) % m;
    const delta = backward ? -t - j : m - 1 + t - j;
    const shifted = shiftFormula(v[j], vertical ? delta : 0, vertical ? 0 : delta);
    offGrid += shifted.offGrid;
    out.push(shifted.text);
  }
  return { out, offGrid };
}

/**
 * The raw inputs that extending `source` by `count` cells in `direction` would write, in sheet
 * order (top to bottom, left to right). Only the new cells are returned, not the source.
 */
export function fillRange(source: string[][], count: number, direction: FillDirection): { cells: string[][]; offGrid: number } {
  const rows = source.length;
  const cols = rows > 0 ? source[0].length : 0;
  if (count <= 0 || rows === 0 || cols === 0) return { cells: [], offGrid: 0 };
  const vertical = direction === "down" || direction === "up";
  const backward = direction === "up" || direction === "left";
  const lines = vertical ? Array.from({ length: cols }, (_, c) => source.map((r) => r[c] ?? "")) : source.map((r) => [...r]);
  let offGrid = 0;
  const filled = lines.map((line) => {
    const r = fillLine(line, count, backward, vertical);
    offGrid += r.offGrid;
    return backward ? r.out.reverse() : r.out;
  });
  const cells = vertical
    ? Array.from({ length: count }, (_, k) => filled.map((line) => line[k]))
    : filled;
  return { cells, offGrid };
}
