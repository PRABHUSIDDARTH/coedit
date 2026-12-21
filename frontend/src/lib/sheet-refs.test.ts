import { HyperFormula } from "hyperformula";
import { describe, expect, it } from "vitest";
import { rewriteReferences, shiftFormula, type RefUnit } from "./sheet-refs";

const f = (raw: string, dRow: number, dCol: number) => shiftFormula(raw, dRow, dCol);

describe("shiftFormula when moving a block (cut and paste)", () => {
  const src = { c0: 0, r0: 0, c1: 1, r1: 1 }; // A1:B2, moved 3 down and 3 right
  const mv = (raw: string) => shiftFormula(raw, 3, 3, src);
  it("moves references to cells inside the block with it, and leaves the rest pointing where they pointed", () => {
    expect(mv("=A1*2").text).toBe("=D4*2");
    expect(mv("=$A$1+B2").text).toBe("=$D$4+E5");
    expect(mv("=C5*2").text).toBe("=C5*2");
    expect(mv("=A1+C5").text).toBe("=D4+C5");
    expect(mv("=B$1").text).toBe("=E$4");
  });
  it("moves a range only when both ends are inside the block", () => {
    expect(mv("=SUM(A1:B2)").text).toBe("=SUM(D4:E5)");
    expect(mv("=SUM(A1:C3)").text).toBe("=SUM(A1:C3)");
    expect(mv("=SUM(C1:C3)").text).toBe("=SUM(C1:C3)");
  });
  it("leaves whole-column and whole-row ranges alone", () => {
    expect(mv("=SUM(A:B)").text).toBe("=SUM(A:B)");
    expect(mv("=SUM(1:2)").text).toBe("=SUM(1:2)");
  });
  it("still leaves strings and text alone, and counts a moved reference that lands off the grid", () => {
    expect(mv('="A1"&A1').text).toBe('="A1"&D4');
    expect(mv("A1")).toEqual({ text: "A1", offGrid: 0 });
    expect(shiftFormula("=A1", 200, 0, src)).toEqual({ text: "=#REF!", offGrid: 1 });
    expect(shiftFormula("=A1", 0, 0, src).text).toBe("=A1");
  });
});

describe("shiftFormula", () => {
  it("moves relative references and keeps absolute parts", () => {
    expect(f("=B2+C2", 1, 0).text).toBe("=B3+C3");
    expect(f("=B2+C2", 0, 1).text).toBe("=C2+D2");
    expect(f("=$B$2+B$2+$B2", 2, 2).text).toBe("=$B$2+D$2+$B4");
    expect(f("=SUM(B2:B5)", 1, 1).text).toBe("=SUM(C3:C6)");
    expect(f("=a1", 1, 0).text).toBe("=a2");
  });
  it("moves whole-column and whole-row ranges", () => {
    expect(f("=A:B", 0, 1).text).toBe("=B:C");
    expect(f("=1:3", 2, 0).text).toBe("=3:5");
  });
  it("leaves function names, strings, errors, two-letter names and plain text alone", () => {
    expect(f("=LOG10(A1)", 1, 0).text).toBe("=LOG10(A2)");
    expect(f('="A1"&A1', 1, 0).text).toBe('="A1"&A2');
    expect(f('="say ""A1"""&A1', 1, 0).text).toBe('="say ""A1"""&A2');
    expect(f("=#REF!+A1", 1, 0).text).toBe("=#REF!+A2");
    expect(f("=AA1+A1", 1, 0).text).toBe("=AA1+A2");
    expect(f("=1E5+A1", 1, 0).text).toBe("=1E5+A2");
    for (const t of ["A1", "Q1", ""]) expect(f(t, 3, 3)).toEqual({ text: t, offGrid: 0 });
    // the engine trims input, so a formula with leading spaces is still a formula
    expect(f("  =A1", 3, 3).text).toBe("  =D4");
  });
  it("turns a reference pushed off the grid into #REF! and counts it, one per range", () => {
    expect(f("=A1", -1, 0)).toEqual({ text: "=#REF!", offGrid: 1 });
    expect(f("=B1", 0, -2).text).toBe("=#REF!");
    expect(f("=Z1", 0, 1).text).toBe("=#REF!");
    expect(f("=A200", 1, 0).text).toBe("=#REF!");
    expect(f("=A199", 1, 0).text).toBe("=A200");
    expect(f("=SUM(A1:B2)", -1, 0)).toEqual({ text: "=SUM(#REF!)", offGrid: 1 });
    expect(f("=SUM(A1:B2)", 1, 0)).toEqual({ text: "=SUM(A2:B3)", offGrid: 0 });
    expect(f("=A1+B1", -1, 0)).toEqual({ text: "=#REF!+#REF!", offGrid: 2 });
    expect(f("=A:B", 0, -1).text).toBe("=#REF!");
    expect(f("=$A$1+A1", -1, 0)).toEqual({ text: "=$A$1+#REF!", offGrid: 1 });
  });
  it("handles a very long formula quickly", () => {
    const long = "=" + "A1+".repeat(3300) + "B2";
    const t = performance.now(); const r = f(long, 1, 1);
    expect(performance.now() - t).toBeLessThan(100); expect(r.text.endsWith("B2")).toBe(false); expect(r.text.endsWith("C3")).toBe(true);
  });
  it("agrees with HyperFormula's own paste for in-grid cases", () => {
    const cases: [string, number, number][] = [
      ["=B2+C2", 1, 0], ["=B2+C2", 0, 3], ["=$B$2+B$2+$B2", 2, 2], ["=SUM(B2:B5)", 3, 1], ["=SUM($B2:B$5)", 1, 1], ["=B2*2+C3/D4", 5, 2],
      ["=IF(B2>0,C2,D2)", 1, 1], ["=SUM(B2:C3)+MAX(D4:E5)", 2, 2], ["=B2", 90, 20], ["=$B2+C$3", 10, 10], ["=ABS(B2-C2)", 0, 1], ["=B2&C2", 4, 0],
    ];
    for (const [formula, dRow, dCol] of cases) {
      const hf = HyperFormula.buildEmpty({ licenseKey: "gpl-v3" });
      const sheet = hf.getSheetId(hf.addSheet("S")) as number;
      hf.setCellContents({ sheet, row: 1, col: 1 }, [[formula]]);
      hf.copy({ start: { sheet, row: 1, col: 1 }, end: { sheet, row: 1, col: 1 } });
      hf.paste({ sheet, row: 1 + dRow, col: 1 + dCol });
      const want = hf.getCellFormula({ sheet, row: 1 + dRow, col: 1 + dCol });
      expect(f(formula, dRow, dCol).text.toUpperCase(), `${formula} by ${dRow},${dCol}`).toBe(String(want).toUpperCase());
      hf.destroy();
    }
  });
});

describe("rewriteReferences", () => {
  const same = (raw: string) => rewriteReferences(raw, () => undefined).text;
  const down = (raw: string) =>
    rewriteReferences(raw, (u) => {
      if (u.kind === "cell") return { kind: "cell", col: u.col, row: u.row + 1 };
      if (u.kind === "range") return { kind: "range", c0: u.c0, r0: u.r0 + 1, c1: u.c1, r1: u.r1 + 1 };
      return undefined;
    });

  it("leaves every kind of formula unchanged when the visitor does nothing", () => {
    for (const raw of ["=A1+B2", '="A1"&A1', "=LOG10(A1)", "=1E5+$A$1", "=#REF!+1", "=SUM(A:B)", "=SUM(1:3)", "plain A1", "  =a1", "=SUM(B5:A1)"]) expect(same(raw)).toBe(raw);
  });
  it("hands each reference to the visitor and writes what it returns, keeping $ and letter case", () => {
    expect(down("=A1+B2").text).toBe("=A2+B3");
    expect(down("=$A$1+b$2").text).toBe("=$A$2+b$3");
    expect(down("=SUM(A1:B2)").text).toBe("=SUM(A2:B3)");
  });
  it("reports a range as written, even when reversed, and cell ends as numbers", () => {
    const seen: RefUnit[] = [];
    rewriteReferences("=SUM(B5:A1)+C3", (u) => { seen.push(u); return undefined; });
    expect(seen).toEqual([{ kind: "range", c0: 1, r0: 4, c1: 0, r1: 0 }, { kind: "cell", col: 2, row: 2 }]);
  });
  it("reports whole columns and whole rows", () => {
    const seen: RefUnit[] = [];
    rewriteReferences("=SUM(A:B)+SUM(2:4)", (u) => { seen.push(u); return undefined; });
    expect(seen).toEqual([{ kind: "cols", c0: 0, c1: 1 }, { kind: "rows", r0: 1, r1: 3 }]);
  });
  it("writes #REF! for null, once per range, and counts it", () => {
    expect(rewriteReferences("=A1+SUM(B1:C2)", () => null)).toEqual({ text: "=#REF!+SUM(#REF!)", offGrid: 2 });
    expect(rewriteReferences("=SUM(A:B)", () => null)).toEqual({ text: "=SUM(#REF!)", offGrid: 1 });
  });
  it("turns a result off the grid into #REF!", () => {
    expect(rewriteReferences("=A200", (u) => (u.kind === "cell" ? { kind: "cell", col: u.col, row: 200 } : undefined))).toEqual({ text: "=#REF!", offGrid: 1 });
    expect(rewriteReferences("=Z1", (u) => (u.kind === "cell" ? { kind: "cell", col: 26, row: 0 } : undefined)).text).toBe("=#REF!");
    expect(rewriteReferences("=SUM(A1:B2)", (u) => (u.kind === "range" ? { ...u, r1: 200 } : undefined)).text).toBe("=SUM(#REF!)");
    expect(rewriteReferences("=SUM(A:B)", (u) => (u.kind === "cols" ? { kind: "cols", c0: 0, c1: 26 } : undefined)).text).toBe("=SUM(#REF!)");
  });
  it("leaves strings, function names and references to other sheets alone; Sheet1! is this sheet", () => {
    expect(down('="A1"&A1').text).toBe('="A1"&A2');
    expect(down("=Sheet1!A1+A1").text).toBe("=Sheet1!A2+A2");
    expect(down("=sheet1!A1:B2").text).toBe("=sheet1!A2:B3");
    expect(down("='Sheet1'!A1").text).toBe("='Sheet1'!A2");
    expect(down("=Sheet2!A1+A1").text).toBe("=Sheet2!A1+A2");
    expect(down("=MySheet1!A1:B2").text).toBe("=MySheet1!A1:B2");
    expect(down("=LOG10(A1)").text).toBe("=LOG10(A2)");
  });
  it("does not shortcut when the visitor changes nothing, and does not touch non-formulas", () => {
    expect(down("A1")).toEqual({ text: "A1", offGrid: 0 });
    expect(down("=1+2")).toEqual({ text: "=1+2", offGrid: 0 });
  });
  it("stays fast on a very long formula", () => {
    const raw = "=" + Array.from({ length: 1250 }, (_, i) => `A${(i % 199) + 1}`).join("+");
    expect(raw.length).toBeGreaterThan(5000);
    const t = performance.now();
    rewriteReferences(raw, (u) => (u.kind === "cell" ? { ...u, row: u.row } : undefined));
    expect(performance.now() - t).toBeLessThan(100);
  });
});

describe("references that were already past the grid", () => {
  it("are shifted like any other, not turned into #REF!", () => {
    expect(shiftFormula("=SUM(A1:A500)", 0, 1)).toEqual({ text: "=SUM(B1:B500)", offGrid: 0 });
    expect(shiftFormula("=SUM(A1:A1000)", 1, 0)).toEqual({ text: "=SUM(A2:A1001)", offGrid: 0 });
    expect(shiftFormula("=A250", 1, 0).text).toBe("=A251");
    expect(shiftFormula("=SUM(1:500)", 1, 0).text).toBe("=SUM(2:501)");
    expect(shiftFormula("=A200", 1, 0).text).toBe("=#REF!"); // pushed off from inside the grid, as before
  });
});
