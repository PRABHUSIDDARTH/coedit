import { describe, expect, it } from "vitest";
import { copyPayload, parseSheetPayload, parseTsv, planPaste, SHEET_MIME, toTsv, type Block } from "./sheet-clipboard";

const sel = (c0: number, r0: number, c1 = c0, r1 = r0) => ({ c0, r0, c1, r1 });
const writes = (p: { writes: [string, string][] }) => Object.fromEntries(p.writes);

describe("payload", () => {
  const block: Block = { origin: { c0: 1, r0: 1 }, rows: [["=A2+1", "x"], ["", "3"]] };
  it("round-trips", () => {
    expect(SHEET_MIME).toBe("application/x-coedit-sheet+json");
    expect(parseSheetPayload(copyPayload("f-1", block))).toEqual({ fileId: "f-1", block });
  });
  it("rejects anything that is not exactly our shape, without throwing", () => {
    const ok = JSON.parse(copyPayload("f-1", block));
    const bad: unknown[] = [
      "not json", "", "null", "[]", "42", { ...ok, version: 2 }, { ...ok, fileId: 5 }, { ...ok, fileId: "../x" },
      { ...ok, origin: { c0: -1, r0: 0 } }, { ...ok, origin: { c0: 26, r0: 0 } }, { ...ok, origin: { c0: 0, r0: 200 } }, { ...ok, origin: { c0: 1.5, r0: 0 } },
      { ...ok, rows: [] }, { ...ok, rows: [[]] }, { ...ok, rows: [["a", 1]] }, { ...ok, rows: [["a"], ["a", "b"]] },
      { ...ok, rows: Array.from({ length: 201 }, () => ["a"]) }, { ...ok, rows: [Array.from({ length: 27 }, () => "a")] },
    ];
    for (const b of bad) expect(parseSheetPayload(typeof b === "string" ? b : JSON.stringify(b))).toBeNull();
    expect(parseSheetPayload('{"__proto__":{"polluted":1},"version":1}')).toBeNull();
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
  });
  it("cuts a cell to 10,000 characters", () => {
    const long = JSON.parse(copyPayload("f-1", { origin: { c0: 0, r0: 0 }, rows: [["a"]] }));
    long.rows = [["x".repeat(10_001)]];
    expect(parseSheetPayload(JSON.stringify(long))!.block.rows[0][0]).toHaveLength(10_000);
  });
});

describe("tsv", () => {
  it("quotes cells with a tab, newline or quote", () => {
    expect(toTsv([["a", "b"], ["c\td", 'e"f']])).toBe('a\tb\n"c\td"\t"e""f"');
    expect(toTsv([["1,000"]])).toBe("1,000");
  });
  it("parses what Excel sends", () => {
    expect(parseTsv("a\tb\r\nc\td\r\n")).toEqual([["a", "b"], ["c", "d"]]);
    expect(parseTsv("a\tb\nc\td\n")).toEqual([["a", "b"], ["c", "d"]]);
    expect(parseTsv('"x\ty"\t"line1\nline2"\n')).toEqual([["x\ty", "line1\nline2"]]);
    expect(parseTsv("5")).toEqual([["5"]]);
    expect(parseTsv("1,000")).toEqual([["1,000"]]);
    expect(parseTsv("")).toEqual([]);
  });
  it("bounds hostile input", () => {
    expect(parseTsv("x\n".repeat(10_000))).toHaveLength(200);
    expect(parseTsv(Array.from({ length: 60 }, () => "y").join("\t"))[0]).toHaveLength(26);
    expect(parseTsv("z".repeat(100_000))[0][0]).toHaveLength(10_000);
  });
});

describe("planPaste", () => {
  it("shifts the formulas of a block copied inside Coedit", () => {
    const block: Block = { origin: { c0: 1, r0: 1 }, rows: [["=A2+1", "7"]] }; // copied from B2:C2
    const p = planPaste(block, [], { row: 4, col: 3 }, sel(3, 4)); // pasted at D5
    expect(writes(p)).toEqual({ D5: "=C5+1", E5: "7" });
    expect(p.dropped).toBe(0);
  });
  it("writes plain rows as typed, and clears cells for blanks", () => {
    const p = planPaste(null, [["1", "=1+1"], ["", "text"]], { row: 0, col: 0 }, sel(0, 0));
    expect(writes(p)).toEqual({ A1: "1", B1: "=1+1", A2: "", B2: "text" });
  });
  it("repeats a single value into a larger selection", () => {
    const p = planPaste(null, [["9"]], { row: 0, col: 0 }, sel(0, 0, 1, 2));
    expect(Object.keys(writes(p)).sort()).toEqual(["A1", "A2", "A3", "B1", "B2", "B3"]);
  });
  it("tiles a block only when the selection is an exact multiple", () => {
    const two = [["1"], ["2"]];
    expect(Object.keys(writes(planPaste(null, two, { row: 0, col: 0 }, sel(0, 0, 0, 3)))).length).toBe(4);
    expect(Object.keys(writes(planPaste(null, two, { row: 0, col: 0 }, sel(0, 0, 0, 2)))).length).toBe(2);
  });
  it("tiles formulas with the shift each copy needs", () => {
    const block: Block = { origin: { c0: 0, r0: 0 }, rows: [["=B1"]] }; // A1 holds =B1
    expect(writes(planPaste(block, [], { row: 1, col: 0 }, sel(0, 1, 0, 3)))).toEqual({ A2: "=B2", A3: "=B3", A4: "=B4" });
  });
  it("drops cells past the edge of the grid and counts them", () => {
    const p = planPaste(null, [["a", "b", "c"], ["d", "e", "f"]], { row: 199, col: 24 }, sel(24, 199));
    expect(writes(p)).toEqual({ Y200: "a", Z200: "b" });
    expect(p.dropped).toBe(4);
  });
  it("moves a cut block: references to cells that moved with it follow, others stay", () => {
    const block: Block = { origin: { c0: 0, r0: 0 }, rows: [["1", "=A1*2"], ["2", "=B1+C9"]] }; // cut from A1:B2
    const p = planPaste(block, [], { row: 3, col: 3 }, sel(3, 3), sel(0, 0, 1, 1));
    expect(writes(p)).toEqual({ D4: "1", E4: "=D4*2", D5: "2", E5: "=E4+C9" });
  });
  it("does not tile a moved block over a larger selection", () => {
    const block: Block = { origin: { c0: 0, r0: 0 }, rows: [["1"]] };
    expect(Object.keys(writes(planPaste(block, [], { row: 0, col: 2 }, sel(2, 0, 3, 3), sel(0, 0)))).length).toBe(1);
  });
  it("counts references pushed off the grid", () => {
    const block: Block = { origin: { c0: 0, r0: 5 }, rows: [["=A5"]] };
    const p = planPaste(block, [], { row: 0, col: 0 }, sel(0, 0));
    expect(writes(p)).toEqual({ A1: "=#REF!" });
    expect(p.offGrid).toBe(1);
  });
});
