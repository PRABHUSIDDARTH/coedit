import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { getTheme } from "@/lib/slide-themes";
import { DEFAULTS, type SlideElement } from "@/lib/slides";
import type { TableData } from "@/lib/slide-table";
import { ElementView } from "./slide-view";

const table = (t: TableData, o: Partial<SlideElement> = {}): SlideElement => ({ ...DEFAULTS, id: "t", type: "table", text: "", fill: "", fontSize: 24, w: 600, h: 120, table: t, ...o });
const image = (o: Partial<SlideElement>): SlideElement => ({ ...DEFAULTS, id: "i", type: "image", text: "", blobId: "b", w: 200, h: 100, ...o });
const render = (e: SlideElement) => renderToStaticMarkup(createElement(ElementView, { e, theme: getTheme("classic"), imageUrl: () => "/img" }));

describe("table drawing", () => {
  const t: TableData = { rows: [["H1", "H2", "H3"], ["a", "b", "c"]], colW: [0.5, 0.25, 0.25], header: true };
  it("draws every cell in order, header cells as th", () => {
    const html = render(table(t));
    expect((html.match(/<tr/g) ?? []).length).toBe(2);
    expect((html.match(/<th/g) ?? []).length).toBe(3);
    expect((html.match(/<td/g) ?? []).length).toBe(3);
    expect(html.indexOf("H1")).toBeLessThan(html.indexOf(">a<"));
    expect(render(table({ ...t, header: false }))).not.toContain("<th");
  });
  it("sizes columns from colW and rows evenly", () => {
    const html = render(table(t));
    expect(html).toContain("width:50%");
    expect(html).toContain("height:60px");
  });
  it("draws cell text as text, never markup", () => {
    const html = render(table({ rows: [["<b>x</b>"]], colW: [1], header: false }));
    expect(html).toContain("&lt;b&gt;x&lt;/b&gt;");
    expect(html).not.toContain("<b>");
  });
  it("survives a table with no rows or a missing table", () => {
    expect(() => render(table({ rows: [], colW: [], header: true }))).not.toThrow();
    expect(() => render(table(t, { table: null }))).not.toThrow();
  });
});

describe("cropped image drawing", () => {
  it("draws the picture larger and offset so only the cropped part shows", () => {
    const html = render(image({ crop: { l: 0.25, r: 0.25, t: 0, b: 0 } }));
    expect(html).toContain("overflow:hidden");
    expect(html).toContain("width:400px");
    expect(html).toContain("left:-100px");
  });
  it("leaves an uncropped image as it was", () => {
    const html = render(image({}));
    expect(html).toContain("object-fit:contain");
    expect(html).not.toContain("overflow:hidden");
  });
  it("never writes NaN or Infinity, even for an impossible crop", () => {
    const html = render(image({ crop: { l: 0.5, r: 0.5, t: 1, b: 1 } }));
    expect(html).not.toMatch(/NaN|Infinity/);
  });
});
