import { describe, expect, it } from "vitest";
import { cleanCrop, cleanTable, evenTable, NO_CROP, TABLE_LIMITS } from "./slide-table";

describe("cleanTable", () => {
  it("bounds rows, columns and cell length", () => {
    const t = cleanTable({ rows: Array.from({ length: 10_000 }, () => Array.from({ length: 100 }, () => "x".repeat(5000))) })!;
    expect(t.rows).toHaveLength(TABLE_LIMITS.rows);
    expect(t.rows[0]).toHaveLength(TABLE_LIMITS.cols);
    expect(t.rows[0][0]).toHaveLength(TABLE_LIMITS.cell);
    expect(t.colW).toHaveLength(TABLE_LIMITS.cols);
  });
  it("turns non-string cells into empty text and pads ragged rows", () => {
    const t = cleanTable({ rows: [["a", 1, { x: 1 }], ["b"]] })!;
    expect(t.rows).toEqual([["a", "", ""], ["b", "", ""]]);
  });
  it("makes column widths positive fractions that sum to 1", () => {
    expect(cleanTable({ rows: [["a", "b", "c"]], colW: [Number.NaN, -1, 3] })!.colW).toEqual([1 / 3, 1 / 3, 1 / 3]);
    expect(cleanTable({ rows: [["a", "b"]], colW: [1, 3] })!.colW).toEqual([0.25, 0.75]);
    expect(cleanTable({ rows: [["a", "b"]], colW: [1] })!.colW).toEqual([0.5, 0.5]);
  });
  it("uses even widths when the widths cannot be added up", () => {
    expect(cleanTable({ rows: [["a", "b"]], colW: [1e308, 1e308] })!.colW).toEqual([0.5, 0.5]);
  });
  it("keeps markup as plain text and reads the header flag", () => {
    const t = cleanTable({ rows: [["<img onerror=x>"]], header: true })!;
    expect(t.rows[0][0]).toBe("<img onerror=x>");
    expect(t.header).toBe(true);
    expect(cleanTable({ rows: [["a"]] })!.header).toBe(false);
  });
  it("is null for anything that is not a table", () => {
    for (const bad of [null, undefined, 3, "x", {}, { rows: [] }, { rows: "no" }, { rows: [[]] }]) expect(cleanTable(bad)).toBeNull();
  });
  it("evenTable builds a blank table", () => {
    const t = evenTable(2, 3);
    expect(t.rows).toEqual([["", "", ""], ["", "", ""]]);
    expect(t.header).toBe(true);
    expect(t.colW.reduce((a, b) => a + b, 0)).toBeCloseTo(1);
  });
});

describe("cleanCrop", () => {
  it("clamps each side and each pair", () => {
    expect(cleanCrop({ l: 5 }).l).toBe(0.95);
    const c = cleanCrop({ l: 0.6, r: 0.6, t: 0.9, b: 0.9 });
    expect(c.l + c.r).toBeLessThanOrEqual(0.95 + 1e-9);
    expect(c.t + c.b).toBeLessThanOrEqual(0.95 + 1e-9);
  });
  it("treats junk as no crop", () => {
    expect(cleanCrop({ l: Number.NaN, t: "x", r: -1 })).toEqual(NO_CROP);
    expect(cleanCrop(undefined)).toEqual(NO_CROP);
    expect(cleanCrop(7)).toEqual(NO_CROP);
  });
});
