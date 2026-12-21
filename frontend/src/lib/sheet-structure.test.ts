import { describe, expect, it } from "vitest";
import { describeOp, planStructure, type StructureInput, type StructureOp, type StructurePlan } from "./sheet-structure";

const input = (p: { cells?: Record<string, string>; types?: Record<string, string>; widths?: Record<string, number>; heights?: Record<string, number>; charts?: { id: string; range: string }[] } = {}): StructureInput => ({
  cells: new Map(Object.entries(p.cells ?? {})),
  types: new Map(Object.entries(p.types ?? {})),
  widths: new Map(Object.entries(p.widths ?? {})),
  heights: new Map(Object.entries(p.heights ?? {})),
  charts: p.charts ?? [],
});
const rowOp = (kind: "insert" | "delete", at: number, count = 1): StructureOp => ({ axis: "row", kind, at, count });
const colOp = (kind: "insert" | "delete", at: number, count = 1): StructureOp => ({ axis: "col", kind, at, count });
const ok = (i: StructureInput, op: StructureOp): StructurePlan => {
  const p = planStructure(i, op);
  if ("refused" in p) throw new Error(`refused: ${p.refused}`);
  return p;
};
/** The sheet's cells after applying a plan. */
const after = (i: StructureInput, p: StructurePlan) => {
  const m = new Map(i.cells);
  for (const k of p.cells.deletes) m.delete(k);
  for (const [k, v] of p.cells.writes) m.set(k, v);
  return Object.fromEntries([...m].sort());
};
const run = (cells: Record<string, string>, op: StructureOp) => { const i = input({ cells }); return after(i, ok(i, op)); };

describe("moving cells", () => {
  it("insert shifts cells at or beyond the insert point and leaves the ones before it", () => {
    expect(run({ A1: "a", A2: "b", A3: "c", B3: "d" }, rowOp("insert", 2))).toEqual({ A1: "a", A2: "b", A4: "c", B4: "d" });
    expect(run({ A1: "a", B1: "b", C1: "c" }, colOp("insert", 1, 2))).toEqual({ A1: "a", D1: "b", E1: "c" });
  });
  it("delete removes the band and moves later cells back", () => {
    expect(run({ A1: "a", A2: "b", A3: "c", A4: "d" }, rowOp("delete", 1, 2))).toEqual({ A1: "a", A2: "d" });
    expect(run({ A1: "a", B1: "b", C1: "c" }, colOp("delete", 1))).toEqual({ A1: "a", B1: "c" });
  });
  it("lists only what changes", () => {
    const i = input({ cells: { A1: "a", A3: "c" } });
    const p = ok(i, rowOp("insert", 2));
    expect(p.cells).toEqual({ writes: [["A4", "c"]], deletes: ["A3"] });
  });
  it("a delete larger than what exists is clamped to the grid", () => {
    expect(run({ A1: "a", A2: "b" }, rowOp("delete", 0, 5000))).toEqual({});
    expect(run({ A1: "a", A2: "b", A3: "c" }, rowOp("delete", 1, 5000))).toEqual({ A1: "a" });
  });
});

describe("rewriting references (rows)", () => {
  const at2 = (raw: string, op: StructureOp = rowOp("insert", 2)) => Object.values(run({ A9: raw }, op))[0];
  it("insert: references at or after the point shift, absolute ones too, earlier ones stay", () => {
    expect(at2("=A3")).toBe("=A4");
    expect(at2("=$A$3")).toBe("=$A$4");
    expect(at2("=a3+B2")).toBe("=a4+B2");
    expect(at2("=A1")).toBe("=A1");
  });
  it("insert: a range grows only when the point is inside it", () => {
    expect(at2("=SUM(A1:A5)")).toBe("=SUM(A1:A6)");
    expect(at2("=SUM(A1:A5)", rowOp("insert", 5))).toBe("=SUM(A1:A5)");
    expect(at2("=SUM(A1:A5)", rowOp("insert", 4))).toBe("=SUM(A1:A6)");
    expect(at2("=SUM(A3:A5)")).toBe("=SUM(A4:A6)");
    expect(at2("=SUM(A1:A2)")).toBe("=SUM(A1:A2)");
  });
  it("delete: a reference in the band is #REF!, later ones move back, earlier ones stay", () => {
    const op = rowOp("delete", 1, 2); // rows 2-3
    expect(at2("=A2", op)).toBe("=#REF!");
    expect(at2("=A3+1", op)).toBe("=#REF!+1");
    expect(at2("=A4", op)).toBe("=A2");
    expect(at2("=A1", op)).toBe("=A1");
  });
  it("delete: a range shrinks by the part removed, and is one #REF! when wholly inside", () => {
    const op = rowOp("delete", 1, 2);
    expect(at2("=SUM(A1:A5)", op)).toBe("=SUM(A1:A3)");
    expect(at2("=SUM(A1:A2)", op)).toBe("=SUM(A1:A1)");
    expect(at2("=SUM(A3:A6)", op)).toBe("=SUM(A2:A4)");
    expect(at2("=SUM(A2:A3)", op)).toBe("=SUM(#REF!)");
    expect(at2("=SUM(A5:A6)", op)).toBe("=SUM(A3:A4)");
  });
  it("a reversed range keeps its written order", () => {
    expect(at2("=SUM(A5:A1)")).toBe("=SUM(A6:A1)");
    expect(at2("=SUM($A$5:A$1)", rowOp("insert", 0))).toBe("=SUM($A$6:A$2)");
  });
  it("a row operation leaves whole-column ranges alone and moves whole-row ranges", () => {
    expect(at2("=SUM(A:B)")).toBe("=SUM(A:B)");
    expect(at2("=SUM(1:3)")).toBe("=SUM(1:4)");
    expect(at2("=SUM(4:6)")).toBe("=SUM(5:7)");
    expect(at2("=SUM(2:3)", rowOp("delete", 1, 2))).toBe("=SUM(#REF!)");
    expect(at2("=SUM(1:6)", rowOp("delete", 1, 2))).toBe("=SUM(1:4)");
  });
  it("strings, sheet-qualified references and plain text are untouched", () => {
    expect(at2('="A3"&A3')).toBe('="A3"&A4');
    expect(at2("=Sheet1!A3+A3")).toBe("=Sheet1!A4+A4");
    expect(at2("=Sheet2!A3+A3")).toBe("=Sheet2!A3+A4");
    expect(at2("A3 is here")).toBe("A3 is here");
    expect(at2("=#REF!+A3")).toBe("=#REF!+A4");
  });
  it("a reference pushed past the last row becomes #REF!, a range is clamped to it", () => {
    expect(at2("=A200")).toBe("=#REF!");
    expect(at2("=SUM(A1:A200)")).toBe("=SUM(A1:A200)");
    expect(at2("=SUM(A1:A200)", rowOp("insert", 0))).toBe("=SUM(A2:A200)");
  });
});

describe("rewriting references (columns)", () => {
  const c = (raw: string, op: StructureOp) => Object.values(run({ A9: raw }, op))[0];
  it("the same rules apply along columns", () => {
    expect(c("=C1", colOp("insert", 1))).toBe("=D1");
    expect(c("=SUM(A1:C1)", colOp("insert", 1))).toBe("=SUM(A1:D1)");
    expect(c("=SUM(A:C)", colOp("insert", 1))).toBe("=SUM(A:D)");
    expect(c("=SUM(1:3)", colOp("insert", 1))).toBe("=SUM(1:3)");
    expect(c("=B1", colOp("delete", 1))).toBe("=#REF!");
    expect(c("=SUM(A:C)", colOp("delete", 1))).toBe("=SUM(A:B)");
    expect(c("=SUM(B:B)", colOp("delete", 1))).toBe("=SUM(#REF!)");
    expect(c("=SUM(C1:D1)", colOp("delete", 1))).toBe("=SUM(B1:C1)");
  });
  it("a column pushed past Z is #REF!; a formula in the moved cell itself follows", () => {
    expect(c("=Z1", colOp("insert", 0))).toBe("=#REF!");
    expect(run({ B1: "=C1" }, colOp("insert", 0))).toEqual({ C1: "=D1" });
  });
  it("the formula in a moved cell is rewritten, and the one in a deleted cell is gone", () => {
    expect(run({ A3: "=A4+A1", A4: "7" }, rowOp("insert", 1))).toEqual({ A4: "=A5+A1", A5: "7" });
    expect(run({ A2: "=A3", A3: "7" }, rowOp("delete", 1))).toEqual({ A2: "7" });
  });
});

describe("room", () => {
  it("an insert is refused when content would be pushed off the grid, naming how much", () => {
    const i = input({ cells: { A200: "x", B200: "y", A5: "z" } });
    const p = planStructure(i, rowOp("insert", 0));
    expect(p).toHaveProperty("refused");
    expect((p as { refused: string }).refused).toMatch(/2 cells/);
    const q = planStructure(input({ cells: { Z1: "x" } }), colOp("insert", 0));
    expect(q).toHaveProperty("refused");
    expect((q as { refused: string }).refused).toMatch(/1 cell\b/);
  });
  it("an insert is allowed when only blank cells would pass the edge", () => {
    const i = input({ cells: { A199: "x", A200: "" } });
    expect(after(i, ok(i, rowOp("insert", 0)))).toEqual({ A200: "x" });
  });
  it("an insert too large for any content to survive is refused only if content would be lost", () => {
    expect("refused" in planStructure(input({ cells: { A1: "x" } }), rowOp("insert", 0, 500))).toBe(true);
    expect("refused" in planStructure(input(), rowOp("insert", 0, 500))).toBe(false);
  });
  it("deleting every row clears all cells", () => {
    const i = input({ cells: { A1: "a", B200: "b" } });
    expect(after(i, ok(i, rowOp("delete", 0, 200)))).toEqual({});
  });
});

describe("bad operations", () => {
  it("are refused without a plan", () => {
    for (const op of [rowOp("insert", 2, 0), rowOp("insert", 2, -1), rowOp("insert", 2, 1.5), rowOp("insert", 2, NaN), rowOp("insert", -1), rowOp("delete", 5000), rowOp("delete", 1.5), colOp("insert", 26), rowOp("delete", NaN)])
      expect(planStructure(input({ cells: { A1: "x" } }), op), JSON.stringify(op)).toHaveProperty("refused");
  });
});

describe("sizes, types and charts move with their axis", () => {
  it("column types and widths follow columns, and the ones in a deleted band go", () => {
    const i = input({ types: { A: "number", C: "date" }, widths: { B: 200, C: 90 } });
    const ins = ok(i, colOp("insert", 1));
    expect(Object.fromEntries(ins.types.writes)).toEqual({ D: "date" });
    expect(ins.types.deletes).toEqual(["C"]);
    expect(Object.fromEntries(ins.widths.writes)).toEqual({ C: 200, D: 90 });
    expect(ins.widths.deletes).toEqual(["B"]);
    const del = ok(i, colOp("delete", 1));
    expect(del.widths.deletes).toEqual(["C"]);
    expect(Object.fromEntries(del.widths.writes)).toEqual({ B: 90 });
    expect(Object.fromEntries(del.types.writes)).toEqual({ B: "date" });
  });
  it("row heights follow rows (keys are 1-based row numbers) and column operations leave them", () => {
    const i = input({ heights: { "3": 60, "5": 80 } });
    const p = ok(i, rowOp("insert", 2));
    expect(Object.fromEntries(p.heights.writes)).toEqual({ "4": 60, "6": 80 });
    expect([...p.heights.deletes].sort()).toEqual(["3", "5"]);
    expect(ok(i, colOp("insert", 0)).heights).toEqual({ writes: [], deletes: [] });
    expect(ok(i, rowOp("delete", 2)).heights.deletes).toContain("3");
  });
  it("a column operation leaves row heights and a row operation leaves widths and types", () => {
    const i = input({ types: { A: "x" }, widths: { A: 100 } });
    const p = ok(i, rowOp("insert", 0));
    expect(p.types).toEqual({ writes: [], deletes: [] });
    expect(p.widths).toEqual({ writes: [], deletes: [] });
  });
  it("a chart range follows, grows, shrinks and is clamped", () => {
    const charts = [{ id: "c1", range: "A1:D6" }, { id: "c2", range: "A8:B9" }];
    const p = ok(input({ charts }), rowOp("insert", 2));
    expect(p.charts.updates).toEqual([{ id: "c1", range: "A1:D7" }, { id: "c2", range: "A9:B10" }]);
    const q = ok(input({ charts }), colOp("delete", 0));
    expect(q.charts.updates).toEqual([{ id: "c1", range: "A1:C6" }, { id: "c2", range: "A8:A9" }]);
    expect(ok(input({ charts: [{ id: "c", range: "A1:Z200" }] }), rowOp("insert", 0)).charts.updates).toEqual([{ id: "c", range: "A2:Z200" }]);
  });
  it("a chart whose whole range is deleted is removed; one that does not change is not listed", () => {
    const charts = [{ id: "c1", range: "B2:C3" }, { id: "c2", range: "A1:A2" }];
    const p = ok(input({ charts }), rowOp("delete", 1, 2));
    expect(p.charts.removed).toEqual(["c1"]);
    expect(p.charts.updates).toEqual([{ id: "c2", range: "A1:A1" }]);
    expect(ok(input({ charts: [{ id: "c", range: "A1:A2" }] }), rowOp("insert", 9)).charts).toEqual({ updates: [], removed: [] });
    expect(ok(input({ charts: [{ id: "bad", range: "oops" }] }), rowOp("insert", 0)).charts).toEqual({ updates: [], removed: [] });
  });
  it("counts the references turned into #REF!", () => {
    const i = input({ cells: { C1: "=A2+A3+SUM(A2:A3)", C2: "=A5" } });
    expect(ok(i, rowOp("delete", 1, 2)).offGrid).toBe(3);
  });
});

describe("hostile input", () => {
  it("a 10,000-character formula is rewritten quickly and keys outside the grid are ignored", () => {
    const raw = "=" + Array.from({ length: 1800 }, (_, i) => `A${(i % 150) + 1}`).join("+");
    const i = input({ cells: { A1: raw, AA1: "x", A0: "y", A999: "z", "": "w" } });
    const t = performance.now();
    const p = ok(i, rowOp("insert", 0));
    expect(performance.now() - t).toBeLessThan(500);
    expect(p.cells.writes.map(([k]) => k)).toEqual(["A2"]);
  });
});

describe("describeOp", () => {
  it("says what was done in words", () => {
    expect(describeOp(rowOp("insert", 6, 2))).toBe("inserted 2 rows above row 7");
    expect(describeOp(rowOp("insert", 0, 1))).toBe("inserted 1 row above row 1");
    expect(describeOp(colOp("insert", 2, 1))).toBe("inserted 1 column left of C");
    expect(describeOp(colOp("insert", 0, 3))).toBe("inserted 3 columns left of A");
    expect(describeOp(colOp("delete", 2, 1))).toBe("deleted column C");
    expect(describeOp(colOp("delete", 2, 2))).toBe("deleted columns C-D");
    expect(describeOp(rowOp("delete", 2, 3))).toBe("deleted rows 3-5");
    expect(describeOp(rowOp("delete", 4, 1))).toBe("deleted row 5");
  });
});

describe("references past row 200", () => {
  const f = (raw: string, op: StructureOp) => Object.values(run({ A9: raw }, op))[0];
  it("survive structural changes and move only where the change moves them", () => {
    expect(f("=SUM(C1:C500)", colOp("insert", 1))).toBe("=SUM(D1:D500)");
    expect(f("=SUM(C1:C500)", colOp("insert", 5))).toBe("=SUM(C1:C500)");
    expect(f("=SUM(A1:A500)", rowOp("delete", 1))).toBe("=SUM(A1:A499)");
    expect(f("=SUM(A1:A500)", rowOp("insert", 1))).toBe("=SUM(A1:A501)");
    expect(f("=SUM(A1:A1000)", rowOp("delete", 0))).toBe("=SUM(A1:A999)");
    expect(f("=A250", rowOp("insert", 0))).toBe("=A251");
    expect(f("=A250", rowOp("delete", 0))).toBe("=A249");
    expect(f("=SUM(1:500)", rowOp("delete", 1))).toBe("=SUM(1:499)");
    expect(ok(input({ cells: { B1: "=SUM(A1:A500)" } }), colOp("insert", 5)).offGrid).toBe(0);
  });
});
