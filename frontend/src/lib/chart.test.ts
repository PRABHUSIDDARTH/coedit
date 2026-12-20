import { describe, expect, it } from "vitest";
import { CHART_COLORS, CHART_LIMITS, chartFromRange, chartLabel, cleanChartSource, cleanChartSpec, DEFAULT_CHART, parseRange, type ChartSpec } from "./chart";

const good = (): ChartSpec => ({ kind: "bar", stacked: false, title: "T", legend: true, data: { categories: ["a", "b"], series: [{ name: "s", values: [1, 2] }] } });

describe("cleanChartSpec", () => {
  it("accepts a good spec and gives back only the allowed keys", () => {
    expect(cleanChartSpec({ ...good(), extra: 1 })).toEqual(good());
    expect(Object.keys(cleanChartSpec(DEFAULT_CHART)!).sort()).toEqual(["data", "kind", "legend", "stacked", "title"]);
  });
  it("drops what is not a spec", () => {
    for (const v of [null, undefined, 3, "x", [], { ...good(), kind: "radar" }, { ...good(), kind: "toString" }, { ...good(), data: null }, { ...good(), data: { categories: "a", series: [] } }]) expect(cleanChartSpec(v)).toBeNull();
  });
  it("bounds hostile numbers, names and sizes", () => {
    const evil = { ...good(), title: "x".repeat(500), data: { categories: Array.from({ length: 90 }, (_, i) => `c${i}`), series: Array.from({ length: 40 }, (_, i) => ({ name: "n".repeat(200) + i, values: [NaN, Infinity, -Infinity, 1e308, "5", null, 7] })) } };
    const c = cleanChartSpec(evil)!;
    expect(c.title).toHaveLength(CHART_LIMITS.title);
    expect(c.data.categories).toHaveLength(CHART_LIMITS.categories);
    expect(c.data.series).toHaveLength(CHART_LIMITS.series);
    for (const s of c.data.series) {
      expect(s.name.length).toBeLessThanOrEqual(CHART_LIMITS.name);
      expect(s.values).toHaveLength(CHART_LIMITS.categories); // padded to the category count
      expect(s.values.slice(0, 7)).toEqual([null, null, null, null, null, null, 7]);
    }
  });
  it("pads short series and cuts long ones to the category count", () => {
    const c = cleanChartSpec({ ...good(), data: { categories: ["a", "b", "c"], series: [{ name: "s", values: [1] }, { name: "t", values: [1, 2, 3, 4, 5] }] } })!;
    expect(c.data.series.map((s) => s.values)).toEqual([[1, null, null], [1, 2, 3]]);
  });
  it("ignores __proto__ and non-string names", () => {
    const c = cleanChartSpec(JSON.parse('{"kind":"line","stacked":true,"title":5,"legend":"yes","__proto__":{"x":1},"data":{"categories":["a",2],"series":[{"name":7,"values":[1,2]},{"name":"ok","values":[1,2]}]}}'))!;
    expect(c.title).toBe(""); expect(c.legend).toBe(false); expect(c.stacked).toBe(true);
    expect(c.data.categories).toEqual(["a", "2"]);
    expect(c.data.series.map((s) => s.name)).toEqual(["ok"]);
    expect(({} as Record<string, unknown>).x).toBeUndefined();
  });
});

describe("cleanChartSource", () => {
  const src = { fileId: "f1", range: "A1:D6", header: true, seriesIn: "cols", at: "2026-12-20T10:00:00.000Z" };
  it("accepts a good source and rejects a bad range or seriesIn", () => {
    expect(cleanChartSource({ ...src, extra: 1 })).toEqual(src);
    for (const v of [null, 4, { ...src, range: "A1:AA1" }, { ...src, seriesIn: "diag" }, { ...src, fileId: "" }, { ...src, header: "y" }]) expect(cleanChartSource(v)).toBeNull();
    expect(cleanChartSource({ ...src, at: "junk" })!.at).toBe("");
  });
});

describe("parseRange", () => {
  it("parses A1 ranges and normalises corners", () => {
    expect(parseRange("a1:d6")).toEqual({ c0: 0, r0: 0, c1: 3, r1: 5 });
    expect(parseRange("D6:A1")).toEqual({ c0: 0, r0: 0, c1: 3, r1: 5 });
    expect(parseRange(" B2:B2 ")).toEqual({ c0: 1, r0: 1, c1: 1, r1: 1 });
  });
  it("accepts ranges down to row 200", () => {
    expect(parseRange("A150:B160")).toEqual({ c0: 0, r0: 149, c1: 1, r1: 159 });
    expect(parseRange("A1:Z200")).not.toBeNull();
  });
  it("rejects anything outside 26 columns by 200 rows or not a range", () => {
    for (const t of ["A1:AA1", "A0:B2", "A1:B201", "x", "", "A1", "A1:B2:C3", "1:2"]) expect(parseRange(t)).toBeNull();
  });
});

describe("chartFromRange", () => {
  const grid = [["", "Q1", "Q2"], ["North", "$1,200", "15%"], ["South", "text", "#ERR"]];
  it("uses the first row and column as names", () => {
    expect(chartFromRange(grid, { header: true, seriesIn: "cols" })).toEqual({ categories: ["North", "South"], series: [{ name: "Q1", values: [1200, null] }, { name: "Q2", values: [15, null] }] });
  });
  it("without a header numbers the series and categories", () => {
    const d = chartFromRange([["1", "2"], ["3", "4"]], { header: false, seriesIn: "cols" });
    expect(d.categories).toEqual(["1", "2"]); expect(d.series.map((s) => s.name)).toEqual(["Series 1", "Series 2"]);
    expect(d.series.map((s) => s.values)).toEqual([[1, 3], [2, 4]]);
  });
  it("can take series from rows", () => {
    const d = chartFromRange([["", "Q1", "Q2"], ["North", "1", "2"], ["South", "3", "4"]], { header: true, seriesIn: "rows" });
    expect(d.categories).toEqual(["Q1", "Q2"]); expect(d.series).toEqual([{ name: "North", values: [1, 2] }, { name: "South", values: [3, 4] }]);
  });
  it("applies the caps and survives an empty block", () => {
    const wide = [Array.from({ length: 30 }, (_, i) => `h${i}`), ...Array.from({ length: 80 }, (_, r) => Array.from({ length: 30 }, (_, c) => String(r + c)))];
    const d = chartFromRange(wide, { header: true, seriesIn: "cols" });
    expect(d.categories).toHaveLength(CHART_LIMITS.categories); expect(d.series).toHaveLength(CHART_LIMITS.series);
    expect(chartFromRange([], { header: true, seriesIn: "cols" })).toEqual({ categories: [], series: [] });
  });
});

describe("palette and label", () => {
  it("has 8 distinct colours and labels a chart for screen readers", () => {
    expect(new Set(CHART_COLORS).size).toBe(8);
    expect(chartLabel(good())).toBe("T, bar chart, 1 series: s");
    expect(chartLabel({ ...good(), title: "", data: { categories: [], series: [] } })).toBe("Bar chart, no data");
  });
});

describe("chartFromRange on blank cells", () => {
  it("treats a block with nothing in it as no data, not as blank categories", () => {
    expect(chartFromRange([["", ""], ["", ""], [" ", ""]], { header: true, seriesIn: "cols" })).toEqual({ categories: [], series: [] });
    expect(chartFromRange([["", ""], ["", "5"]], { header: false, seriesIn: "rows" }).series.length).toBeGreaterThan(0);
  });
});

describe("review fixes", () => {
  it("accepts only plain ids as a source file, so no id can reshape the request URL", () => {
    const ok = { range: "A1:B2", header: true, seriesIn: "cols", at: "" };
    for (const id of ["../auth/logout-all?", "a/b", "%2e%2e", "x#y", "a b", "", "x".repeat(65), "a.b"]) expect(cleanChartSource({ ...ok, fileId: id })).toBeNull();
    expect(cleanChartSource({ ...ok, fileId: "c36e1570-104a-40b5-9a90-b8515e1a479d" })).not.toBeNull();
  });
  it("strips control characters XML cannot hold from every text", () => {
    const c = cleanChartSpec({ kind: "bar", title: "a\u0000b\u000bc", data: { categories: ["x\u0001y"], series: [{ name: "s\u001fn", values: [1] }] } })!;
    expect(c.title).toBe("abc"); expect(c.data.categories).toEqual(["xy"]); expect(c.data.series[0].name).toBe("sn");
    expect(chartFromRange([["h\u0002", "v"], ["c\u0003", "1"]], { header: true, seriesIn: "cols" }).categories).toEqual(["c"]);
  });
});

