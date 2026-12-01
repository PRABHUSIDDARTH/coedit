/** The product vignettes are sample content: nothing in them may read as Coedit's price list. */
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CanvasDemo, CouncilDemo, DocDemo, SheetDemo } from "./demos";

const DEMOS = { DocDemo, SheetDemo, CanvasDemo, CouncilDemo };
const text = (html: string) => html.replace(/<[^>]*>/g, " ");

describe("marketing demos", () => {
  for (const [name, Demo] of Object.entries(DEMOS)) {
    it(`${name} shows no price, plan name or sales wording`, () => {
      const shown = text(renderToStaticMarkup(createElement(Demo)));
      expect(shown).not.toContain("$");
      // capitalised, as plan names are: "Invite team" on the canvas is fine
      expect(shown).not.toMatch(/\b(Free|Team|Business|Enterprise)\b/);
      expect(shown).not.toMatch(/pric(e|es|ing)\b|trial|\bMRR\b|revenue|\bplan\b|billing/i);
    });
  }

  it("keeps the sample sheet's sums right", () => {
    const html = renderToStaticMarkup(createElement(SheetDemo));
    const rows = [...html.matchAll(/<tr[^>]*>(.*?)<\/tr>/g)].map((row) =>
      [...row[1].matchAll(/<t[dh][^>]*>(.*?)<\/t[dh]>/g)].map((cell) => text(cell[1]).trim().split(/\s+/)[0]),
    );
    const [, ...body] = rows;
    const total = body.pop()!;
    expect(body).toHaveLength(3);
    // the formula bar says D = B × C
    expect(html).toContain("=B2*C2");
    for (const [, b, c, d] of body) expect(Number(d)).toBe(Number(b) * Number(c));
    const sum = (column: number) => body.reduce((so, row) => so + Number(row[column]), 0);
    expect([total[0], Number(total[1]), Number(total[3])]).toEqual(["Total", sum(1), sum(3)]);
  });
});
