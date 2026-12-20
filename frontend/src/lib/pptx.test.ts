// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import JSZip from "jszip";
import { exportPptx, parsePptx } from "./pptx";
import { getTheme } from "./slide-themes";
import { flattenRich, plainOf, sanitiseRich, type RichDoc, type RichNode } from "./slide-rich";
import { DEFAULTS, type SlideSnapshot } from "./slides";
import { DEFAULT_CHART, type ChartSpec } from "./chart";

const el = (o: Partial<SlideSnapshot["elements"][number]> & { id: string; type: SlideSnapshot["elements"][number]["type"] }) =>
  ({ x: 160, y: 120, w: 400, h: 120, z: 0, fill: "", stroke: "", color: "#0f172a", fontSize: 32, bold: false, italic: false, align: "left" as const, text: "", blobId: "", rot: 0, opacity: 1, role: "" as const, font: "", groupId: "", shape: "" as const, arrowStart: false, arrowEnd: false, dash: false, strokeWidth: 0, crop: { l: 0, t: 0, r: 0, b: 0 }, anim: null, chart: null, source: null, ...o });

const deck: SlideSnapshot[] = [
  { id: "a", bg: "#ffeedd", notes: "Say hello", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [el({ id: "1", type: "text", text: "Title\nSecond line", fontSize: 40, bold: true, align: "center", color: "#ff0000", x: 100, y: 50, w: 800, h: 100 }), el({ id: "2", type: "rect", fill: "#00ff00", x: 640, y: 360, w: 320, h: 180 })] },
  { id: "b", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [el({ id: "3", type: "ellipse", fill: "#0000ff" }), el({ id: "4", type: "line", stroke: "#111111", h: 0, w: 300 })] },
];

describe("pptx round trip", () => {
  it("keeps slide count, text, notes, colours and positions", async () => {
    const blob = await exportPptx(deck, "Deck");
    const { content, dropped } = await parsePptx(new File([blob], "d.pptx"));
    expect(dropped).toEqual([]);
    expect(content.slides).toHaveLength(2);
    const s1 = content.slides[0];
    expect(s1.bg).toBe("#ffeedd");
    expect(s1.notes).toBe("Say hello");
    const t = s1.elements.find((e) => e.type === "text")!;
    expect(t.text).toBe("Title\nSecond line");
    expect(t).toMatchObject({ bold: true, align: "center", color: "#ff0000" });
    expect(Math.abs(t.x! - 100)).toBeLessThan(2); expect(Math.abs(t.w! - 800)).toBeLessThan(2);
    expect(Math.abs(t.fontSize! - 40)).toBeLessThanOrEqual(1);
    const r = s1.elements.find((e) => e.type === "rect")!;
    expect(r.fill).toBe("#00ff00"); expect(Math.abs(r.y! - 360)).toBeLessThan(2);
    expect(content.slides[1].elements.map((e) => e.type).sort()).toEqual(["ellipse", "line"]);
  });
  it("rejects files that are not presentations", async () => {
    await expect(parsePptx(new File(["nope"], "x.pptx"))).rejects.toThrow(/not a valid/);
    const zip = new JSZip(); zip.file("hello.txt", "x");
    await expect(parsePptx(new File([await zip.generateAsync({ type: "blob" })], "x.pptx"))).rejects.toThrow(/not a PowerPoint/);
  });

  it("writes theme references as the theme's literal colours and fonts", async () => {
    const sunrise = getTheme("sunrise");
    const themed: SlideSnapshot[] = [{ id: "t", bg: "theme:bg", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [
      el({ id: "r", type: "rect", fill: "theme:accent2", x: 100, y: 100, w: 200, h: 100 }),
      el({ id: "x", type: "text", text: "Hello", color: "theme:text", font: "theme:title", x: 100, y: 300, w: 600, h: 100 }),
    ] }];
    const blob = await exportPptx(themed, "Deck", undefined, "sunrise");
    const { content } = await parsePptx(new File([blob], "d.pptx"));
    expect(content.slides[0].bg).toBe(sunrise.colors.bg);
    expect(content.slides[0].elements.find((e) => e.type === "rect")!.fill).toBe(sunrise.colors.accent2);
    expect(content.slides[0].elements.find((e) => e.type === "text")!.color).toBe(sunrise.colors.text);
    const xml = await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
    expect(xml).toContain('typeface="Playfair Display"');
  });

  it("round-trips rotation", async () => {
    const blob = await exportPptx([{ id: "s", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [el({ id: "r", type: "rect", fill: "#00ff00", rot: 30 })] }], "Deck");
    const { content } = await parsePptx(new File([blob], "d.pptx"));
    expect(Math.abs(content.slides[0].elements[0].rot! - 30)).toBeLessThan(0.5);
  });

  it("writes opacity as fill alpha", async () => {
    const blob = await exportPptx([{ id: "s", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [el({ id: "r", type: "rect", fill: "#00ff00", opacity: 0.4 })] }], "Deck");
    const xml = await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
    expect(xml).toContain('<a:alpha val="40000"/>');
  });

  it("skips empty placeholders", async () => {
    const blob = await exportPptx([{ id: "s", bg: "#ffffff", notes: "", layout: "title", transition: { kind: "none" as const, ms: 400 }, elements: [el({ id: "p", type: "text", text: "", role: "title" })] }], "Deck");
    const { content } = await parsePptx(new File([blob], "d.pptx"));
    expect(content.slides[0].elements).toEqual([]);
  });

  it("exports a deck whose colours or font name an inherited property", async () => {
    const odd: SlideSnapshot[] = [{ id: "s", bg: "theme:__proto__", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [
      el({ id: "r", type: "rect", fill: "theme:constructor" }), el({ id: "t", type: "text", text: "x", font: "constructor" }),
    ] }];
    await expect(exportPptx(odd, "Deck")).resolves.toBeInstanceOf(Blob);
  });

  describe("phase 2: shapes, arrows, dashes and widths", () => {
    const one = (elements: SlideSnapshot["elements"]): SlideSnapshot[] => [{ id: "s", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements }];
    const roundTrip = async (elements: SlideSnapshot["elements"]) => parsePptx(new File([await exportPptx(one(elements), "Deck")], "d.pptx"));
    const near = (a: number | undefined, b: number, tol = 1) => expect(Math.abs((a ?? NaN) - b)).toBeLessThanOrEqual(tol);

    it.each(["roundRect", "triangle", "diamond", "rightArrow", "chevron", "star", "speech"] as const)("round-trips the %s shape", async (kind) => {
      const { content, dropped } = await roundTrip([el({ id: "s", type: "shape", shape: kind, fill: "#336699", x: 200, y: 150, w: 300, h: 200 })]);
      expect(dropped).toEqual([]);
      const e = content.slides[0].elements[0];
      expect(e).toMatchObject({ type: "shape", shape: kind, fill: "#336699" });
      near(e.x, 200); near(e.w, 300);
    });

    it("round-trips a dashed double-arrow line of width 10", async () => {
      const { content } = await roundTrip([el({ id: "l", type: "line", h: 0, w: 300, stroke: "#111111", dash: true, arrowStart: true, arrowEnd: true, strokeWidth: 10 })]);
      const e = content.slides[0].elements[0];
      expect(e).toMatchObject({ type: "line", dash: true, arrowStart: true, arrowEnd: true });
      near(e.strokeWidth, 10);
    });

    it("round-trips a shape outline width", async () => {
      const { content } = await roundTrip([el({ id: "r", type: "rect", fill: "#00ff00", stroke: "#000000", strokeWidth: 12 })]);
      near(content.slides[0].elements[0].strokeWidth, 12);
    });

    it("exports grouped elements flat, and imports them ungrouped", async () => {
      const { content } = await roundTrip([el({ id: "a", type: "rect", fill: "#00ff00", groupId: "g" }), el({ id: "b", type: "ellipse", fill: "#0000ff", groupId: "g" })]);
      expect(content.slides[0].elements).toHaveLength(2);
      expect(content.slides[0].elements.every((e) => !e.groupId)).toBe(true);
    });

    it("still reports a preset it cannot map and draws it as a rectangle", async () => {
      const blob = await exportPptx(one([el({ id: "p", type: "rect", fill: "#00ff00" })]), "Deck");
      const zip = await JSZip.loadAsync(blob);
      const xml = (await zip.file("ppt/slides/slide1.xml")!.async("string")).replace('prst="rect"', 'prst="pentagon"');
      zip.file("ppt/slides/slide1.xml", xml);
      const { content, dropped } = await parsePptx(new File([await zip.generateAsync({ type: "blob" })], "d.pptx"));
      expect(content.slides[0].elements[0].type).toBe("rect");
      expect(dropped.join()).toContain("pentagon");
    });

    it("writes a v1 line as before: 3 pt, no arrowheads", async () => {
      const blob = await exportPptx(one([el({ id: "l", type: "line", h: 0, stroke: "#111111" })]), "Deck");
      const xml = await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
      expect(xml).toContain('w="38100"');
      expect(xml).not.toContain('type="triangle"');
      expect(xml).not.toContain('prstDash val="dash"');
    });
  });
});

const v1Slide = readFileSync(join(process.cwd(), "src/lib/fixtures/pptx-v1-text-slide.xml"), "utf8");

describe("rich text export", () => {
  const p = (text: string, marks?: RichNode["marks"], attrs?: Record<string, unknown>): RichNode =>
    ({ type: "paragraph", ...(attrs ? { attrs } : {}), content: text ? [{ type: "text", text, ...(marks ? { marks } : {}) }] : [] });
  const rich = (...content: RichNode[]) => ({ type: "doc", content }) as RichDoc;
  const xmlOf = async (r: RichDoc | null, o: Partial<SlideSnapshot["elements"][number]> = {}) => {
    const e = { ...DEFAULTS, id: "1", type: "text" as const, text: "", rich: r, ...o };
    const blob = await exportPptx([{ id: "a", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [e] }], "Deck");
    const zip = await JSZip.loadAsync(blob);
    return { slide: await zip.file("ppt/slides/slide1.xml")!.async("string"), rels: await zip.file("ppt/slides/_rels/slide1.xml.rels")!.async("string") };
  };

  it("writes character marks as run properties", async () => {
    const { slide } = await xmlOf(rich(p("Hi", [{ type: "bold" }, { type: "underline" }, { type: "strike" }, { type: "textStyle", attrs: { color: "#ff0000", fontSize: "40px" } }, { type: "highlight", attrs: { color: "#ffff00" } }])));
    expect(slide).toContain('b="1"');
    expect(slide).toContain('u="sng"');
    expect(slide).toContain('strike="sngStrike"');
    expect(slide).toContain('sz="3000"');
    expect(slide).toContain('<a:srgbClr val="FF0000"/>');
    expect(slide).toContain("<a:highlight>");
  });
  it("one a:p per paragraph, bullets and numbers for lists", async () => {
    const { slide } = await xmlOf(rich(
      p("first"), p("second", undefined, { textAlign: "center" }),
      { type: "bulletList", content: [{ type: "listItem", content: [p("dot")] }] },
      { type: "orderedList", content: [{ type: "listItem", content: [p("one")] }, { type: "listItem", content: [p("two")] }] },
    ));
    expect(slide.match(/<a:p>/g)).toHaveLength(5);
    expect(slide).toContain('algn="ctr"');
    expect(slide).toContain("<a:buChar");
    expect(slide).toContain("<a:buAutoNum");
  });
  it("writes a link as a hyperlink with a relationship, and refuses javascript:", async () => {
    const ok = await xmlOf(rich(p("go", [{ type: "link", attrs: { href: "https://a.b/c" } }])));
    expect(ok.slide).toContain("hlinkClick");
    expect(ok.rels).toContain("https://a.b/c");
    const bad = await xmlOf({ type: "doc", content: [p("go", [{ type: "link", attrs: { href: "javascript:alert(1)" } }])] });
    expect(bad.slide).not.toContain("hlinkClick");
    expect(bad.rels).not.toContain("javascript:");
  });
  it("resolves a palette colour through the deck theme", async () => {
    const blob = await exportPptx([{ id: "a", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [{ ...DEFAULTS, id: "1", type: "text", text: "", rich: rich(p("x", [{ type: "textStyle", attrs: { color: "theme:accent2" } }])) }] }], "Deck", undefined, "sunrise");
    const xml = await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
    expect(xml).toContain(`<a:srgbClr val="${getTheme("sunrise").colors.accent2.replace("#", "").toUpperCase()}"/>`);
  });
  it("exports a very large rich box, and leaves an empty placeholder out like a v1 one", async () => {
    const big = sanitiseRich(rich(...Array.from({ length: 3000 }, () => p("line"))))!;
    expect((await xmlOf(big)).slide.match(/<a:p>/g)!.length).toBeGreaterThan(2000);
    expect((await xmlOf(rich(p("")), { role: "title" })).slide).not.toContain("<p:txBody>");
  });
  it("a v1 box exports exactly as before", async () => {
    const e = { ...DEFAULTS, id: "1", type: "text" as const, text: "Hello\nWorld", bold: true, align: "center" as const, fontSize: 40, x: 100, y: 50, w: 800, h: 100 };
    const blob = await exportPptx([{ id: "a", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [e] }], "Deck");
    expect(await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string")).toBe(v1Slide);
  });
});

describe("final review fixes", () => {
  const run = (text: string, marks?: RichNode["marks"]): RichNode => ({ type: "text", text, ...(marks ? { marks } : {}) });
  const doc = (...c: RichNode[]) => ({ type: "doc", content: [{ type: "paragraph", content: c }] }) as RichDoc;
  const trip = async (r: RichDoc) => {
    const e = { ...DEFAULTS, id: "1", type: "text" as const, text: "", rich: r };
    const blob = await exportPptx([{ id: "a", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [e] }], "Deck");
    return { blob, ...(await parsePptx(new File([blob], "d.pptx"))) };
  };
  it("exports a three-digit hex colour as the colour it names, not black", async () => {
    const { blob } = await trip(doc(run("x", [{ type: "textStyle", attrs: { color: "#f00" } }])));
    const slide = await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
    expect(slide).toContain('srgbClr val="FF0000"');
  });
  it("does not make a whole imported box bold because its first run is", async () => {
    const { content } = await trip(doc(run("A", [{ type: "bold" }]), run(" b")));
    const el = content.slides[0].elements.find((e) => e.type === "text")!;
    expect(el.bold).toBeFalsy();
    expect(flattenRich(el.rich!)[0].runs.map((r) => r.bold)).toEqual([true, false]);
  });
});

describe("rich text import", () => {
  const p = (text: string, marks?: RichNode["marks"], attrs?: Record<string, unknown>): RichNode =>
    ({ type: "paragraph", ...(attrs ? { attrs } : {}), content: text ? [{ type: "text", text, ...(marks ? { marks } : {}) }] : [] });
  const rich = (...content: RichNode[]) => ({ type: "doc", content }) as RichDoc;
  const deckOf = (r: RichDoc | null, text = "x"): SlideSnapshot[] => [{ id: "a", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: [{ ...DEFAULTS, id: "1", type: "text", text, rich: r, w: 800, h: 300 }] }];
  /** Export, let `edit` rewrite slide1.xml, then import. */
  const roundTrip = async (decks: SlideSnapshot[], edit?: (xml: string) => string) => {
    const zip = await JSZip.loadAsync(await exportPptx(decks, "Deck"));
    if (edit) zip.file("ppt/slides/slide1.xml", edit(await zip.file("ppt/slides/slide1.xml")!.async("string")));
    return parsePptx(new File([await zip.generateAsync({ type: "blob" })], "d.pptx"));
  };
  const imported = (r: Awaited<ReturnType<typeof parsePptx>>) => r.content.slides[0].elements.find((e) => e.type === "text")!;

  it("keeps marks, alignment, a nested numbered list and indent through export and import", async () => {
    const original = rich(
      p("Bold red", [{ type: "bold" }, { type: "underline" }, { type: "textStyle", attrs: { color: "#ff0000", fontSize: "40px" } }], { textAlign: "center" }),
      { type: "orderedList", content: [{ type: "listItem", content: [p("one"), { type: "orderedList", content: [{ type: "listItem", content: [p("inner")] }] }] }, { type: "listItem", content: [p("two")] }] },
      p("moved", undefined, { indent: 2 }),
    );
    const got = imported(await roundTrip(deckOf(original)));
    const strip = (d: RichDoc) => flattenRich(d).map((q) => ({ t: q.runs.map((r) => r.text).join(""), align: q.align, list: q.list, level: q.level, indent: q.indent, bold: q.runs[0]?.bold, u: q.runs[0]?.underline, color: q.runs[0]?.color, size: q.runs[0]?.size }));
    const a = strip(original), b = strip(got.rich!);
    expect(b.map((x) => [x.t, x.list, x.level, x.indent])).toEqual(a.map((x) => [x.t, x.list, x.level, x.indent]));
    expect(b[0]).toMatchObject({ align: "center", bold: true, u: true, color: "#ff0000" });
    expect(Math.abs(b[0].size - 40)).toBeLessThanOrEqual(1);
    expect(got.text).toBe(plainOf(original));
  });
  it("reads run properties from hand-written XML", async () => {
    const r = await roundTrip(deckOf(null, "abc"), (xml) => xml.replace(/<a:rPr[^>]*>/, '<a:rPr lang="en-US" sz="2400" b="1" u="sng" strike="sngStrike">'));
    const run = flattenRich(imported(r).rich!)[0].runs[0];
    expect(run).toMatchObject({ bold: true, underline: true, strike: true });
    expect(run.size).toBe(32);
  });
  it("keeps a hyperlink's text and says the link was dropped", async () => {
    const r = await roundTrip(deckOf(rich(p("click me", [{ type: "link", attrs: { href: "https://a.b" } }])), "click me"), (xml) => xml.replace("</a:rPr>", '<a:hlinkClick r:id="rId99"/></a:rPr>'));
    expect(imported(r).text).toBe("click me");
    expect(r.dropped.some((d) => /hyperlink/.test(d))).toBe(true);
  });
  it("bounds and sanitises hostile values", async () => {
    const many = Array.from({ length: 5000 }, () => "<a:p><a:r><a:t>a</a:t></a:r></a:p>").join("");
    const r = await roundTrip(deckOf(null, "abc"), (xml) => xml.replace(/<a:rPr[^>]*>/, '<a:rPr sz="99999999">').replace(/<a:srgbClr val="[0-9A-F]{6}"\/>(?=<\/a:solidFill><a:latin)/, '<a:srgbClr val="url(x)"/>').replace("</a:p>", `</a:p>${many}`));
    const flat = flattenRich(imported(r).rich!);
    expect(flat.length).toBeLessThanOrEqual(5000);
    expect(flat[0].runs[0].size).toBeLessThanOrEqual(400);
  });
  it("a plain text shape still imports its text and box defaults", async () => {
    const r = await roundTrip(deckOf(null, "Hello\nWorld"));
    const t = imported(r);
    expect(t.text).toBe("Hello\nWorld");
    expect(plainOf(t.rich!)).toBe("Hello\nWorld");
  });
});

describe("tables and crop in .pptx", () => {
  const PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
  const tableEl = (table: { rows: string[][]; colW: number[]; header: boolean }, o: Partial<SlideSnapshot["elements"][number]> = {}) =>
    el({ id: "t", type: "table", table, x: 100, y: 100, w: 800, h: 240, fontSize: 24, ...o });
  const one = (e: SlideSnapshot["elements"][number][]) => [{ id: "a", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: e }];
  const slideXml = async (blob: Blob) => (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
  const T = { rows: [["Name", "Qty"], ["Apples", "3"], ["Pears", "5"]], colW: [0.75, 0.25], header: true };
  const roundTrip = async (e: SlideSnapshot["elements"][number], edit?: (xml: string) => string) => {
    const zip = await JSZip.loadAsync(await exportPptx(one([e]), "Deck"));
    if (edit) zip.file("ppt/slides/slide1.xml", edit(await zip.file("ppt/slides/slide1.xml")!.async("string")));
    return parsePptx(new File([await zip.generateAsync({ type: "blob" })], "d.pptx"));
  };
  const tableOf = (r: Awaited<ReturnType<typeof parsePptx>>) => r.content.slides[0].elements.find((x) => x.type === "table");

  it("exports a table as a:tbl with a row per row, a cell per cell and the header flag", async () => {
    const xml = await slideXml(await exportPptx(one([tableEl(T)]), "Deck"));
    expect(xml).toContain("<a:tbl>");
    expect((xml.match(/<a:tr /g) ?? []).length).toBe(3);
    expect((xml.match(/<a:tc>/g) ?? []).length).toBe(6);
    for (const t of ["Name", "Apples", "Pears"]) expect(xml).toContain(t);
    expect(xml).toMatch(/<a:tblPr[^>]*firstRow="1"/);
    expect(await slideXml(await exportPptx(one([tableEl({ ...T, header: false })]), "Deck"))).not.toMatch(/<a:tblPr[^>]*firstRow="1"/);
  });
  it("round-trips rows, header flag, widths and position", async () => {
    const got = tableOf(await roundTrip(tableEl(T)))!;
    expect(got.table!.rows).toEqual(T.rows);
    expect(got.table!.header).toBe(true);
    expect(got.table!.colW[0]).toBeCloseTo(0.75, 1);
    expect(got.w!).toBeGreaterThan(790); expect(got.w!).toBeLessThan(810);
    expect(got.h!).toBeGreaterThan(230); expect(got.h!).toBeLessThan(250);
  });
  it("round-trips markup, ampersands, newlines and empty cells as plain text", async () => {
    const rows = [["<b>x</b> & y", "line1\nline2"], ["", "ok"]];
    expect(tableOf(await roundTrip(tableEl({ rows, colW: [0.5, 0.5], header: false })))!.table!.rows).toEqual(rows);
  });
  it("writes a crop as a source rectangle so PowerPoint shows the same part", async () => {
    const e = el({ id: "i", type: "image", blobId: "b", x: 100, y: 100, w: 200, h: 100, crop: { l: 0.25, r: 0.25, t: 0.1, b: 0 } });
    const xml = await slideXml(await exportPptx(one([e]), "Deck", async () => PNG));
    const m = xml.match(/<a:srcRect l="(-?\d+)" r="(-?\d+)" t="(-?\d+)" b="(-?\d+)"\/>/)!;
    expect(m.slice(1).map(Number)).toEqual([25000, 25000, 10000, 0]);
    const ext = xml.match(/<a:ext cx="(\d+)" cy="(\d+)"\/>/g)!.map((x) => x.match(/\d+/g)!.map(Number)).find(([cx]) => cx > 0)!;
    expect(Math.abs(ext[0] - 1905000)).toBeLessThan(200); expect(Math.abs(ext[1] - 952500)).toBeLessThan(200); // the box is the visible part: 200 x 100 px
  });
  it("leaves an uncropped image without a source rectangle", async () => {
    const xml = await slideXml(await exportPptx(one([el({ id: "i", type: "image", blobId: "b", w: 200, h: 100 })]), "Deck", async () => PNG));
    expect(xml).not.toMatch(/<a:srcRect l="[^0]/);
  });
  it("reports merged cells and keeps them as separate cells", async () => {
    const r = await roundTrip(tableEl(T), (xml) => xml.replace("<a:tc>", '<a:tc gridSpan="2">'));
    expect(r.dropped.join("|")).toContain("a table with merged cells (cells kept separate)");
    expect(tableOf(r)!.table!.rows).toHaveLength(3);
  });
  it("cuts a table of 500 rows to the limit and says so", async () => {
    const r = await roundTrip(tableEl(T), (xml) => xml.replace(/(<a:tr [\s\S]*?<\/a:tr>)/, (row) => row.repeat(500)));
    expect(tableOf(r)!.table!.rows).toHaveLength(20);
    expect(r.dropped.join("|")).toContain("a table cut to 20 rows × 12 columns");
  });
  it("still drops a chart or diagram graphic frame and lists it", async () => {
    const r = await roundTrip(tableEl(T), (xml) => xml.replace("<a:tbl>", "<a:other>").replace("</a:tbl>", "</a:other>"));
    expect(tableOf(r)).toBeUndefined();
    expect(r.dropped.join("|")).toContain("a chart or diagram");
  });
});

describe("chart export", () => {
  const snap = (...els: ReturnType<typeof el>[]): SlideSnapshot[] => [{ id: "c", bg: "#ffffff", notes: "", layout: "blank", transition: { kind: "none" as const, ms: 400 }, elements: els }];
  const data = { categories: ["North", "South"], series: [{ name: "Revenue", values: [10, null] as (number | null)[] }, { name: "Cost", values: [4, 7] as (number | null)[] }] };
  const chartEl = (id: string, over: Partial<ChartSpec> = {}, box = {}) =>
    el({ id, type: "chart", x: 96, y: 48, w: 640, h: 400, chart: { ...DEFAULT_CHART, data, title: "", legend: false, ...over }, ...box });
  const parts = async (blob: Blob) => {
    const zip = await JSZip.loadAsync(blob);
    const names = Object.keys(zip.files).filter((n) => /^ppt\/charts\/chart\d+\.xml$/.test(n)).sort();
    return { zip, names, xml: await Promise.all(names.map((n) => zip.file(n)!.async("string"))) };
  };

  it("writes one native chart part per chart, with names, categories and values (null as 0)", async () => {
    const blob = await exportPptx(snap(chartEl("a", { kind: "bar" }), chartEl("b", { kind: "line" }), chartEl("c", { kind: "area" }), chartEl("d", { kind: "pie" })), "Deck");
    const { names, xml } = await parts(blob);
    expect(names).toHaveLength(4);
    expect(xml[0]).toContain("<c:barChart>"); expect(xml[1]).toContain("<c:lineChart>"); expect(xml[2]).toContain("<c:areaChart>"); expect(xml[3]).toContain("<c:pieChart>");
    for (const x of xml) { expect(x).toContain("North"); expect(x).toContain("South"); expect(x).toContain("Revenue"); }
    expect(xml[0]).toContain("Cost");
    expect(xml[3]).not.toContain("Cost"); // a pie draws the first series only
    expect(xml[1]).toContain("<c:dispBlanksAs val=\"gap\"/>"); // a blank cell is a gap, not a zero
  });
  it("writes a blank cell as blank and drops negative pie values", async () => {
    const d = { categories: ["a", "b", "c"], series: [{ name: "s", values: [5, null, -3] as (number | null)[] }] };
    const { xml } = await parts(await exportPptx(snap(chartEl("l", { kind: "line", data: d }), chartEl("p", { kind: "pie", data: d })), "Deck"));
    expect(xml[0]).not.toMatch(/<c:v>0<\/c:v>/); expect(xml[0]).not.toContain("<c:v>-3</c:v>".replace("-3", "NaN"));
    expect(xml[1]).not.toContain("<c:v>-3</c:v>");
  });
  it("stacks only when asked, and shows the title and legend only when set", async () => {
    const { xml } = await parts(await exportPptx(snap(chartEl("a", { stacked: true, title: "Sales", legend: true }), chartEl("b", { stacked: false })), "Deck"));
    expect(xml[0]).toContain('<c:grouping val="stacked"/>'); expect(xml[1]).not.toContain('val="stacked"');
    expect(xml[0]).toContain("Sales"); expect(xml[0]).toContain("<c:legend>");
    expect(xml[1]).not.toContain("<c:legend>"); expect(xml[1]).not.toContain("<c:title>");
  });
  it("places the chart in the element's box on the slide", async () => {
    const { zip } = await parts(await exportPptx(snap(chartEl("a", {}, { x: 96, y: 48, w: 640, h: 400 })), "Deck"));
    const slide = await zip.file("ppt/slides/slide1.xml")!.async("string");
    expect(slide).toContain("graphicFrame");
    const frame = slide.slice(slide.indexOf("<p:xfrm>"));
    const n = (re: RegExp) => Number(re.exec(frame)![1]);
    const near = (got: number, want: number) => expect(Math.abs(got - want)).toBeLessThan(500); // EMU (1 px is 9525): the slide is 1280 px for 13.333 in, so inches round a little
    near(n(/<a:off x="(\d+)"/), 914400); near(n(/<a:off x="\d+" y="(\d+)"/), 457200); near(n(/<a:ext cx="(\d+)"/), 6096000); near(n(/<a:ext cx="\d+" cy="(\d+)"/), 3810000);
  });
  it("exports degenerate charts without throwing", async () => {
    const empty = { categories: [], series: [] };
    const nulls = { categories: ["a", "b"], series: [{ name: "s", values: [null, null] as (number | null)[] }] };
    const big = { categories: Array.from({ length: 50 }, (_, i) => `c${i}`), series: Array.from({ length: 10 }, (_, i) => ({ name: `s${i}`, values: Array<number | null>(50).fill(i) })) };
    for (const kind of ["bar", "line", "area", "pie"] as const) {
      for (const d of [empty, nulls, big]) await expect(exportPptx(snap(chartEl("x", { kind, data: d })), "Deck")).resolves.toBeInstanceOf(Blob);
    }
  });
  it("leaves a deck without charts with no chart parts, and import still drops a chart", async () => {
    const plain = await parts(await exportPptx(deck, "Deck")); expect(plain.names).toEqual([]);
    const { content } = await parsePptx(new File([await exportPptx(snap(chartEl("a")), "Deck")], "d.pptx"));
    expect(content.slides[0].elements.filter((e) => e.type === "chart")).toEqual([]);
  });
});
