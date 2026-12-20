import { describe, expect, it } from "vitest";
import { alignsRight } from "./format";

describe("alignsRight", () => {
  it("right-aligns every cell of a numeric column", () => {
    expect(alignsRight("number", "abc")).toBe(true);
    expect(alignsRight("currency", "$1.00")).toBe(true);
  });

  it("right-aligns numbers in an untyped column", () => {
    for (const v of ["10", "-3.5", "264", "1,234,567", "12%", "1e6", ".5", "+7"]) expect(alignsRight("text", v)).toBe(true);
  });

  it("keeps text, blanks, errors and mixed values left-aligned", () => {
    for (const v of ["", "abc", "#DIV/0!", "12 apples", "1,23", "-", "%", "2026-12-20"]) expect(alignsRight("text", v)).toBe(false);
  });

  it("leaves dates and statuses alone", () => {
    expect(alignsRight("date", "20")).toBe(false);
    expect(alignsRight("status", "1")).toBe(false);
  });
});
