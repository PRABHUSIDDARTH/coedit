/** Charts shared by Sheets, Slides and the .pptx export: the spec, allowlist readers, palette and range-to-data. Pure, no React. */

import { ROWS } from "./grid";

export type ChartKind = "bar" | "line" | "area" | "pie";
const KINDS: readonly ChartKind[] = ["bar", "line", "area", "pie"];

export const CHART_LIMITS = { categories: 50, series: 10, title: 100, name: 60, value: 1e15 } as const;

/** Fixed data colours (not theme accents: most themes' accent1 is a pale surface colour). Readable on light and dark. */
export const CHART_COLORS: readonly string[] = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#9c755f"];

export interface ChartData { categories: string[]; series: { name: string; values: (number | null)[] }[] }
export interface ChartSpec { kind: ChartKind; stacked: boolean; title: string; legend: boolean; data: ChartData }
export interface ChartSource { fileId: string; range: string; header: boolean; seriesIn: "cols" | "rows"; at: string }

export const DEFAULT_CHART: ChartSpec = {
  kind: "bar", stacked: false, title: "", legend: true,
  data: { categories: ["Q1", "Q2", "Q3"], series: [{ name: "Series 1", values: [4, 6, 5] }, { name: "Series 2", values: [3, 5, 7] }] },
};

const plain = (v: unknown): Record<string, unknown> | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null);
const own = (o: Record<string, unknown>, k: string): unknown => (Object.hasOwn(o, k) ? o[k] : undefined);
/** Control characters XML 1.0 cannot hold (a vertical tab pasted into a cell would make an unopenable .pptx). */
const xmlSafe = (s: string) => s.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, "");
const text = (v: unknown, max: number): string => (typeof v === "string" ? xmlSafe(v).slice(0, max) : "");
const when = (v: unknown): string => (typeof v === "string" && v.length <= 40 && !Number.isNaN(Date.parse(v)) ? v : "");
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) && Math.abs(v) <= CHART_LIMITS.value ? v : null);

export function cleanChartSpec(v: unknown): ChartSpec | null {
  const o = plain(v); if (!o) return null;
  const kind = own(o, "kind");
  if (typeof kind !== "string" || !KINDS.includes(kind as ChartKind)) return null;
  const d = plain(own(o, "data")); if (!d) return null;
  const cats = own(d, "categories"), sers = own(d, "series");
  if (!Array.isArray(cats) || !Array.isArray(sers)) return null;
  const categories = cats.slice(0, CHART_LIMITS.categories).map((c) => (typeof c === "string" || typeof c === "number" ? xmlSafe(String(c)).slice(0, CHART_LIMITS.name) : ""));
  const series: ChartData["series"] = [];
  for (const s of sers) {
    if (series.length >= CHART_LIMITS.series) break;
    const so = plain(s); const name = so && own(so, "name"); const vals = so && own(so, "values");
    if (typeof name !== "string" || !Array.isArray(vals)) continue;
    series.push({ name: xmlSafe(name).slice(0, CHART_LIMITS.name), values: categories.map((_, i) => num(vals[i])) });
  }
  return { kind: kind as ChartKind, stacked: own(o, "stacked") === true, title: text(own(o, "title"), CHART_LIMITS.title), legend: own(o, "legend") === true, data: { categories, series } };
}

export function cleanChartSource(v: unknown): ChartSource | null {
  const o = plain(v); if (!o) return null;
  const fileId = own(o, "fileId"), range = own(o, "range"), header = own(o, "header"), seriesIn = own(o, "seriesIn");
  if (typeof fileId !== "string" || !/^[A-Za-z0-9-]{1,64}$/.test(fileId) || typeof range !== "string" || !parseRange(range) || typeof header !== "boolean") return null;
  if (seriesIn !== "cols" && seriesIn !== "rows") return null;
  return { fileId, range: range.trim().toUpperCase(), header, seriesIn, at: when(own(o, "at")) };
}

/** "A1:D6" on the 26-column by 200-row grid, 0-based with the corners put in order; anything else is null. */
export function parseRange(input: string): { c0: number; r0: number; c1: number; r1: number } | null {
  const m = /^([A-Z])(\d{1,3}):([A-Z])(\d{1,3})$/.exec(input.trim().toUpperCase());
  if (!m) return null;
  const [c0, c1] = [m[1], m[3]].map((c) => c.charCodeAt(0) - 65);
  const [r0, r1] = [m[2], m[4]].map((r) => Number(r) - 1);
  if ([r0, r1].some((r) => r < 0 || r >= ROWS)) return null;
  return { c0: Math.min(c0, c1), r0: Math.min(r0, r1), c1: Math.max(c0, c1), r1: Math.max(r0, r1) };
}

const parseCell = (s: string): number | null => {
  const t = s.replace(/[$,%\s]/g, "");
  if (t === "") return null;
  return num(Number(t));
};

/** A rectangular block of computed cell text as chart data: first row names the series, first column the categories. */
export function chartFromRange(values: string[][], opts: { header: boolean; seriesIn: "cols" | "rows" }): ChartData {
  let g = values.map((r) => [...r]);
  if (opts.seriesIn === "rows") g = g.length ? g[0].map((_, c) => g.map((r) => r[c] ?? "")) : [];
  if (g.length === 0 || g[0].length === 0 || g.every((r) => r.every((c) => c.trim() === ""))) return { categories: [], series: [] };
  const body = opts.header ? g.slice(1) : g;
  const first = opts.header ? 1 : 0;
  const categories = body.slice(0, CHART_LIMITS.categories).map((r, i) => xmlSafe(opts.header ? String(r[0] ?? "") : String(i + 1)).slice(0, CHART_LIMITS.name));
  const width = g[0].length - first;
  const series: ChartData["series"] = [];
  for (let j = 0; j < width && series.length < CHART_LIMITS.series; j++) {
    const col = first + j;
    const head = opts.header ? xmlSafe(String(g[0][col] ?? "")).trim() : "";
    series.push({ name: (head || `Series ${j + 1}`).slice(0, CHART_LIMITS.name), values: body.slice(0, CHART_LIMITS.categories).map((r) => parseCell(String(r[col] ?? ""))) });
  }
  return { categories, series };
}

/** What a screen reader hears for a chart. */
export function chartLabel(spec: ChartSpec): string {
  const names = spec.data.series.map((s) => s.name);
  const body = names.length === 0 || spec.data.categories.length === 0 ? "no data" : `${names.length} series: ${names.join(", ")}`;
  const s = [spec.title, `${spec.kind} chart`, body].filter(Boolean).join(", ");
  return spec.title ? s : s[0].toUpperCase() + s.slice(1);
}
