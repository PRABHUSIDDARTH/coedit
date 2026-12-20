import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { chartClipboardPayload, CLIPBOARD_MIME, parseClipboard, pasteElements, serializeElements } from "./slide-clipboard";
import { DEFAULT_CHART } from "./chart";
import { animSteps } from "./slide-motion";
import { plainOf } from "./slide-rich";
import { addElement, setAnim, addTable, setCellText, CASCADE_STEP, createDeckHistory, ensureDeck, groupElements, MAX_ELEMENTS, readSlide, slideIds } from "./slides";

const deck = () => { const d = new Y.Doc(); ensureDeck(d); return { d, s: slideIds(d)[0] }; };

describe("slide clipboard", () => {
  it("uses its own MIME type", () => expect(CLIPBOARD_MIME).toBe("application/x-coedit-slides+json"));

  it("round-trips grouped elements and text between decks", () => {
    const a = deck();
    const r1 = addElement(a.d, a.s, "rect", { x: 100, y: 100, w: 50, h: 60, fill: "#123456" })!;
    const r2 = addElement(a.d, a.s, "shape", { x: 200, y: 100, shape: "star" })!;
    addElement(a.d, a.s, "text", { x: 10, y: 10, text: "Hello" });
    groupElements(a.d, a.s, [r1, r2]);
    const src = readSlide(a.d, a.s)!.elements;
    const { json, text } = serializeElements(src);
    expect(text).toBe("Hello");
    const payload = parseClipboard(json)!;
    expect(payload.elements).toHaveLength(3);

    const b = deck();
    addElement(b.d, b.s, "rect"); // something already there: pasted elements go above it
    const { ids, dropped } = pasteElements(b.d, b.s, payload);
    expect(dropped).toBe(0); expect(ids).toHaveLength(3);
    const pasted = readSlide(b.d, b.s)!.elements.filter((e) => ids.includes(e.id));
    const orig = Object.fromEntries(src.map((e) => [e.type + e.text, e]));
    const rect = pasted.find((e) => e.type === "rect")!;
    expect(rect).toMatchObject({ fill: "#123456", w: 50, h: 60, x: 100 + CASCADE_STEP, y: 100 + CASCADE_STEP });
    expect(pasted.find((e) => e.type === "text")!.text).toBe("Hello");
    expect(pasted.find((e) => e.type === "shape")!.shape).toBe("star");
    const gids = pasted.filter((e) => e.type !== "text").map((e) => e.groupId);
    expect(gids[0]).not.toBe(""); expect(gids[0]).toBe(gids[1]);
    expect(gids[0]).not.toBe(orig["rect"].groupId);
    expect(pasted.find((e) => e.type === "text")!.groupId).toBe("");
    const existing = readSlide(b.d, b.s)!.elements.find((e) => !ids.includes(e.id))!;
    expect(Math.min(...pasted.map((e) => e.z))).toBeGreaterThan(existing.z);
  });

  it("pastes a one-member group label as ungrouped", () => {
    const a = deck(); addElement(a.d, a.s, "rect", { groupId: "lonely" });
    const b = deck();
    const { ids } = pasteElements(b.d, b.s, parseClipboard(serializeElements(readSlide(a.d, a.s)!.elements).json)!);
    expect(readSlide(b.d, b.s)!.elements.find((e) => e.id === ids[0])!.groupId).toBe("");
  });

  it("never throws on hostile or stale input", () => {
    const bad = ["", "nope", "[]", "null", '{"version":2,"elements":[{"type":"rect"}]}', '{"version":1,"elements":"x"}', '{"version":1,"elements":[]}',
      JSON.stringify({ version: 1, elements: Array.from({ length: 501 }, () => ({ type: "rect" })) })];
    for (const raw of bad) expect(parseClipboard(raw)).toBeNull();
    const huge = JSON.stringify({ version: 1, elements: [{ type: "rect", x: 1e999, y: "NaN", w: 1e12, h: -5, rot: "x", opacity: 7, strokeWidth: 1e9, shape: "blob", role: "evil", align: "evil", fontSize: 1e9 }, { type: "bogus" }, 5, null] });
    const p = parseClipboard(huge)!;
    expect(p.elements).toHaveLength(1);
    for (const [k, v] of Object.entries(p.elements[0])) if (typeof v === "number") expect(Number.isFinite(v), k).toBe(true);
    expect(p.elements[0].w!).toBeLessThanOrEqual(2560);
    expect(p.elements[0].opacity).toBe(1);
    expect(p.elements[0].strokeWidth).toBe(40);
    expect(p.elements[0].shape).toBe("");
  });

  it("keeps markup in text as plain text", () => {
    const raw = JSON.stringify({ version: 1, elements: [{ type: "text", text: "<script>alert(1)</script>" }] });
    expect(parseClipboard(raw)!.elements[0].text).toBe("<script>alert(1)</script>");
    expect(parseClipboard(JSON.stringify({ version: 1, elements: [{ type: "text", text: "x".repeat(30000) }] }))!.elements[0].text).toHaveLength(20000);
  });

  it("pastes what fits at the element limit as one undo step", () => {
    const { d, s } = deck(); const h = createDeckHistory(d);
    for (let i = 0; i < MAX_ELEMENTS - 1; i++) addElement(d, s, "rect", { x: i, y: i });
    h.stopCapturing();
    const payload = parseClipboard(JSON.stringify({ version: 1, elements: [{ type: "rect" }, { type: "rect" }, { type: "rect" }] }))!;
    const r = pasteElements(d, s, payload);
    expect(r.ids).toHaveLength(1); expect(r.dropped).toBe(2);
    expect(readSlide(d, s)!.elements).toHaveLength(MAX_ELEMENTS);
    h.undo();
    expect(readSlide(d, s)!.elements).toHaveLength(MAX_ELEMENTS - 1);
  });

  it("keeps only colours the inspector could have produced, so a paste cannot plant a URL in the shared deck", () => {
    const p = parseClipboard(JSON.stringify({ version: 1, elements: [
      { type: "rect", fill: "url(https://tracker.example/x)", stroke: "#ABC", color: "theme:accent2", font: "Inter" },
      { type: "text", fill: "theme:evil", stroke: "red", color: "#12345678", font: "x;background:url(//t)" },
    ] }))!;
    expect(p.elements[0]).toMatchObject({ fill: "", stroke: "#ABC", color: "theme:accent2", font: "Inter" });
    expect(p.elements[1]).toMatchObject({ fill: "", stroke: "", font: "" });
    expect(p.elements[1].color).toBe("#0f172a"); // an invalid text colour falls back to the default
  });

  it("carries rich text between decks, sanitised", () => {
    const a = deck(); const b = deck();
    const id = addElement(a.d, a.s, "text", { rich: { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: "Hi", marks: [{ type: "bold" }] }] }] } })!;
    const { json, text } = serializeElements(readSlide(a.d, a.s)!.elements.filter((e) => e.id === id));
    expect(text).toBe("Hi");
    const payload = parseClipboard(json)!;
    const { ids } = pasteElements(b.d, b.s, payload);
    const pasted = readSlide(b.d, b.s)!.elements.find((e) => e.id === ids[0])!;
    expect(plainOf(pasted.rich!)).toBe("Hi");
    expect(pasted.rich!.content[0].content![0].marks).toEqual([{ type: "bold" }]);
  });
  it("strips a javascript: link from pasted rich text", () => {
    const raw = JSON.stringify({ version: 1, elements: [{ type: "text", text: "x", rich: { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: "x", marks: [{ type: "link", attrs: { href: "javascript:alert(1)" } }] }] }] } }] });
    expect(parseClipboard(raw)!.elements[0].rich!.content[0].content![0].marks).toBeUndefined();
  });
});

describe("tables and crops on the clipboard", () => {
  const withTable = () => {
    const a = deck(); const id = addTable(a.d, a.s, 3, 2)!;
    setCellText(a.d, a.s, id, 0, 0, "H"); setCellText(a.d, a.s, id, 2, 1, "z");
    return { a, id, el: () => readSlide(a.d, a.s)!.elements };
  };
  const tableOf = (d: Y.Doc, s: string) => readSlide(d, s)!.elements.filter((e) => e.type === "table");

  it("keeps a table's text, header flag and widths, and writes it as tab-separated text", () => {
    const { a, el } = withTable();
    const { json, text } = serializeElements(el());
    expect(text).toBe("H\t\n\t\n\tz");
    const b = deck();
    pasteElements(b.d, b.s, parseClipboard(json)!);
    const t = tableOf(b.d, b.s)[0].table!;
    expect(t.rows).toEqual([["H", ""], ["", ""], ["", "z"]]);
    expect(t.header).toBe(true);
    expect(t.colW).toEqual([0.5, 0.5]);
    expect(a.d).not.toBe(b.d);
  });
  it("pastes twice into independent tables and never touches the source", () => {
    const { a, el } = withTable();
    const payload = parseClipboard(serializeElements(el()).json)!;
    pasteElements(a.d, a.s, payload); pasteElements(a.d, a.s, payload);
    const [src, one, two] = tableOf(a.d, a.s);
    setCellText(a.d, a.s, one.id, 0, 0, "changed");
    expect(tableOf(a.d, a.s).map((t) => t.table!.rows[0][0])).toEqual(["H", "changed", "H"]);
    expect(src.id).not.toBe(two.id);
  });
  it("bounds a hostile table and turns non-string cells into empty text", () => {
    const big = { version: 1, elements: [{ type: "table", table: { rows: Array.from({ length: 10_000 }, () => [1, { a: 1 }, "ok"]), header: true } }] };
    const p = parseClipboard(JSON.stringify(big))!;
    expect(p.elements[0].table!.rows).toHaveLength(20);
    expect(p.elements[0].table!.rows[0]).toEqual(["", "", "ok"]);
    expect(parseClipboard(JSON.stringify({ version: 1, elements: [{ type: "table", table: "no" }] }))!.elements[0].table).toBeNull();
  });
  it("clamps a crop and keeps a good one", () => {
    const p = parseClipboard(JSON.stringify({ version: 1, elements: [{ type: "image", crop: { l: 9, t: 0.1 } }, { type: "image", crop: { l: 0.2, r: 0.1, t: 0, b: 0 } }] }))!;
    expect(p.elements[0].crop).toEqual({ l: 0.95, t: 0.1, r: 0, b: 0 });
    expect(p.elements[1].crop).toEqual({ l: 0.2, t: 0, r: 0.1, b: 0 });
    const a = deck(); pasteElements(a.d, a.s, p);
    expect(readSlide(a.d, a.s)!.elements[1].crop.l).toBe(0.2);
  });

  it("keeps an animation on a pasted element and numbers it after the slide's own", () => {
    const a = deck();
    const x = addElement(a.d, a.s, "rect")!; const y = addElement(a.d, a.s, "rect")!;
    setAnim(a.d, a.s, [y], "zoom"); setAnim(a.d, a.s, [x], "fade"); // y is order 1, x is order 2
    const { json } = serializeElements(readSlide(a.d, a.s)!.elements);
    const b = deck();
    const mine = addElement(b.d, b.s, "rect")!; setAnim(b.d, b.s, [mine], "appear");
    pasteElements(b.d, b.s, parseClipboard(json)!);
    const els = readSlide(b.d, b.s)!.elements;
    expect(animSteps(els)[0]).toBe(mine);
    const pasted = animSteps(els).slice(1).map((id) => els.find((e) => e.id === id)!.anim!.kind);
    expect(pasted).toEqual(["zoom", "fade"]);
  });
  it("cleans a hostile animation in a payload", () => {
    const raw = JSON.stringify({ version: 1, elements: [{ type: "rect", anim: { kind: "spin", order: 1 } }, { type: "rect", anim: { kind: "fade", order: 1e12 } }] });
    expect(parseClipboard(raw)!.elements.map((e) => e.anim)).toEqual([null, { kind: "fade", order: 1000 }]);
  });
});

describe("chart payload from a sheet", () => {
  const source = { fileId: "sheet1", range: "A1:C4", header: true, seriesIn: "cols" as const, at: "2026-12-20T10:00:00.000Z" };
  it("parses and pastes as one chart element carrying its source", () => {
    const raw = chartClipboardPayload({ ...DEFAULT_CHART, kind: "area", title: "Sales" }, source);
    const payload = parseClipboard(raw)!; expect(payload.elements).toHaveLength(1);
    const { d, s } = deck();
    expect(pasteElements(d, s, payload).ids).toHaveLength(1);
    expect(readSlide(d, s)!.elements[0]).toMatchObject({ type: "chart", chart: { kind: "area", title: "Sales", data: DEFAULT_CHART.data }, source, w: 640, h: 400 });
  });
  it("is plain bounded JSON even for a hostile spec", () => {
    const raw = chartClipboardPayload({ ...DEFAULT_CHART, title: "x".repeat(5000), data: { categories: ["a"], series: [{ name: "s", values: [NaN] }] } }, source);
    expect(JSON.parse(raw).elements[0].chart.title).toHaveLength(100);
    expect(parseClipboard(raw)!.elements[0].chart!.data.series[0].values).toEqual([null]);
  });
});
