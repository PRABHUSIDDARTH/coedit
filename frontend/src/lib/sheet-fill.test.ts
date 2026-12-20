import { describe, expect, it } from "vitest";
import { fillRange } from "./sheet-fill";

const col = (...v: string[]) => v.map((x) => [x]);
const flat = (cells: string[][]) => cells.map((r) => r.join("|"));

describe("fillRange", () => {
  it("repeats one number and continues two or more numbers as a series", () => {
    expect(flat(fillRange(col("5"), 3, "down").cells)).toEqual(["5", "5", "5"]);
    expect(flat(fillRange(col("1", "2"), 3, "down").cells)).toEqual(["3", "4", "5"]);
    expect(flat(fillRange(col("10", "8"), 3, "down").cells)).toEqual(["6", "4", "2"]);
  });
  it("does not leave float noise in a series", () => {
    expect(flat(fillRange(col("0.1", "0.2"), 2, "down").cells)).toEqual(["0.3", "0.4"]);
  });
  it("steps text that ends in a number, keeping width, and repeats decimals", () => {
    expect(flat(fillRange(col("Q1"), 2, "down").cells)).toEqual(["Q2", "Q3"]);
    expect(flat(fillRange(col("Q01", "Q02"), 1, "down").cells)).toEqual(["Q03"]);
    expect(flat(fillRange(col("A-9"), 1, "down").cells)).toEqual(["A-10"]);
    expect(flat(fillRange(col("v1.5"), 2, "down").cells)).toEqual(["v1.5", "v1.5"]);
    expect(flat(fillRange(col("Item 7", "Item 9"), 2, "down").cells)).toEqual(["Item 11", "Item 13"]);
  });
  it("repeats dates and times instead of stepping their last part into nonsense", () => {
    expect(flat(fillRange(col("2026-01-30"), 3, "down").cells)).toEqual(["2026-01-30", "2026-01-30", "2026-01-30"]);
    expect(flat(fillRange(col("2026-01-30", "2026-01-31"), 2, "down").cells)).toEqual(["2026-01-30", "2026-01-31"]);
    expect(flat(fillRange(col("10:30"), 2, "down").cells)).toEqual(["10:30", "10:30"]);
    expect(flat(fillRange(col("12/05/2026"), 1, "down").cells)).toEqual(["12/05/2026"]);
    expect(flat(fillRange(col("Q1-2"), 1, "down").cells)).toEqual(["Q1-2"]);
  });
  it("cycles anything else, including text with mixed prefixes", () => {
    expect(flat(fillRange(col("a", "b"), 3, "down").cells)).toEqual(["a", "b", "a"]);
    expect(flat(fillRange(col("Q1", "R2"), 3, "down").cells)).toEqual(["Q1", "R2", "Q1"]);
  });
  it("shifts formulas by their distance and counts references pushed off the grid", () => {
    expect(flat(fillRange(col("=B1+1"), 2, "down").cells)).toEqual(["=B2+1", "=B3+1"]);
    expect(flat(fillRange([["=B1+C1"]], 2, "right").cells)).toEqual(["=C1+D1|=D1+E1"]);
    const off = fillRange(col("=A1"), 2, "up");
    expect(off.cells).toEqual([["=#REF!"], ["=#REF!"]]);
    expect(off.offGrid).toBe(2);
  });
  it("continues backwards when filling up or left, returning cells in sheet order", () => {
    expect(flat(fillRange(col("3", "4"), 2, "up").cells)).toEqual(["1", "2"]);
    expect(flat(fillRange([["3", "4"]], 2, "left").cells)).toEqual(["1|2"]);
    expect(flat(fillRange(col("Q3"), 2, "up").cells)).toEqual(["Q1", "Q2"]);
  });
  it("fills each line of a wider block on its own", () => {
    expect(flat(fillRange([["1", "10"], ["2", "20"]], 2, "down").cells)).toEqual(["3|30", "4|40"]);
    expect(flat(fillRange([["1", "2"], ["10", "20"]], 2, "right").cells)).toEqual(["3|4", "30|40"]);
  });
  it("copes with blanks and a source of nothing", () => {
    expect(flat(fillRange(col("", ""), 2, "down").cells)).toEqual(["", ""]);
    expect(fillRange([], 3, "down").cells).toEqual([]);
    expect(fillRange(col("1"), 0, "down").cells).toEqual([]);
  });
});
