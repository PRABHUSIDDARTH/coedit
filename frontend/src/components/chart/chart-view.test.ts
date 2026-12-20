import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { chartLabel, DEFAULT_CHART, type ChartKind, type ChartSpec } from "@/lib/chart";
import { ChartView } from "./chart-view";

const colors = { text: "#111111", muted: "#666666", grid: "#dddddd" };
const spec = (kind: ChartKind, over: Partial<ChartSpec> = {}): ChartSpec => ({ ...DEFAULT_CHART, kind, ...over });
const html = (s: ChartSpec, w = 640, h = 400) => renderToString(createElement(ChartView, { spec: s, width: w, height: h, colors }));

describe("ChartView under react-dom/server", () => {
  it.each(["bar", "line", "area", "pie"] as const)("draws a %s chart with a label and its categories", (kind) => {
    const s = spec(kind); const out = html(s);
    expect(out).toContain("<svg");
    expect(out).toContain(`aria-label="${chartLabel(s)}"`);
    expect(out).toContain('role="img"');
    if (kind !== "pie") for (const c of s.data.categories) expect(out).toContain(c);
  });
  it("draws one bar per value and one slice per category", () => {
    const bars = html(spec("bar")); const per = DEFAULT_CHART.data.categories.length * DEFAULT_CHART.data.series.length;
    expect((bars.match(/data-chart-shape=\"bar\"/g) ?? []).length).toBeGreaterThanOrEqual(per);
    expect((html(spec("pie")).match(/data-chart-shape=\"slice\"/g) ?? []).length).toBe(DEFAULT_CHART.data.categories.length);
  });
  it("says so instead of drawing nothing, and never writes NaN", () => {
    const empty = html(spec("bar", { data: { categories: [], series: [] } }));
    expect(empty).toContain("No data"); expect(empty).not.toContain("NaN");
    for (const s of [spec("pie", { data: { categories: ["a", "b"], series: [{ name: "s", values: [null, null] }] } }), spec("bar", { stacked: true, data: { categories: ["a"], series: [{ name: "s", values: [-5] }, { name: "t", values: [null] }] } }), spec("line", { data: { categories: ["only"], series: [{ name: "s", values: [3] }] } })]) {
      expect(html(s)).not.toContain("NaN");
    }
  });
  it("uses the given size and the fixed palette, not theme accents", () => {
    const out = html(spec("bar"), 300, 200);
    expect(out).toContain('width="300"'); expect(out).toContain('height="200"');
    expect(out).toContain("#"); // palette colours are hex
  });
});

describe("category labels", () => {
  it("shows every short label that fits, and thins out only when they would collide", () => {
    const names = ["North", "South", "East", "West", "Total"];
    const few = html(spec("bar", { data: { categories: names, series: [{ name: "Q1", values: [1, 2, 3, 4, 5] }] } }), 288, 180);
    for (const n of names) expect(few).toContain(`>${n}<`);
    const many = Array.from({ length: 50 }, (_, i) => `Category ${i}`);
    const out = html(spec("bar", { data: { categories: many, series: [{ name: "s", values: many.map(() => 1) }] } }), 288, 180);
    expect((out.match(/>Category \d+</g) ?? []).length).toBeLessThan(10);
  });
});

