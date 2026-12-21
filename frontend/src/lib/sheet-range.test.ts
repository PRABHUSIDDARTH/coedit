import { describe, expect, it } from "vitest";
import { clampRange, inRange, rangeLabel, rangeOf, sizeOf } from "./sheet-range";

describe("sheet-range", () => {
  it("rangeOf normalises the corners", () => {
    expect(rangeOf({ row: 5, col: 3 }, { row: 1, col: 0 })).toEqual({ c0: 0, r0: 1, c1: 3, r1: 5 });
    expect(rangeOf({ row: 2, col: 2 }, { row: 2, col: 2 })).toEqual({ c0: 2, r0: 2, c1: 2, r1: 2 });
  });
  it("rangeLabel names one cell or a block, including the widest", () => {
    expect(rangeLabel({ c0: 1, r0: 1, c1: 1, r1: 1 })).toBe("B2");
    expect(rangeLabel({ c0: 1, r0: 1, c1: 3, r1: 5 })).toBe("B2:D6");
    expect(rangeLabel({ c0: 0, r0: 99, c1: 25, r1: 99 })).toBe("A100:Z100");
  });
  it("inRange and sizeOf", () => {
    const r = { c0: 1, r0: 1, c1: 2, r1: 3 };
    expect(inRange(r, 1, 1)).toBe(true);
    expect(inRange(r, 3, 2)).toBe(true);
    expect(inRange(r, 4, 2)).toBe(false);
    expect(inRange(r, 2, 3)).toBe(false);
    expect(sizeOf(r)).toEqual({ rows: 3, cols: 2 });
  });
  it("clampRange keeps a range inside the 26 x 200 grid", () => {
    expect(clampRange({ c0: -2, r0: -1, c1: 40, r1: 300 })).toEqual({ c0: 0, r0: 0, c1: 25, r1: 199 });
    expect(clampRange({ c0: 1, r0: 2, c1: 3, r1: 4 })).toEqual({ c0: 1, r0: 2, c1: 3, r1: 4 });
  });
});
