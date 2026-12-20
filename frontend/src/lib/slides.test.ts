import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { DEFAULT_CHART, type ChartSource, type ChartSpec } from "./chart";
import { animSteps, NO_TRANSITION } from "./slide-motion";
import { expandGroups } from "./slide-arrange";
import { plainOf, readRich, richFromText, writeRich, type RichDoc } from "./slide-rich";
import { groupElements, moveElements, setElementRects, ungroupElements, deleteElements, addElement, addSlide, CASCADE_STEP, createDeckHistory, richFragment, addTable, setTransition, setAnim, moveAnim, setCellText, insertTableRow, removeTableRow, insertTableCol, removeTableCol, setTableHeader, setColWidths, setCrop, DEFAULTS, freeSpot, loadDeck, normaliseRotation, readTheme, setDeckTheme, TEXT_PLACEHOLDER, deleteSlide, duplicateSlide, ensureDeck, moveSlide, readDeck, readSlide, setElementText, setText, ensureRich, slideIds, updateElements } from "./slides";

import { addChart as addChart, setChart, setChartData } from "./slides";

const sync = (a: Y.Doc, b: Y.Doc) => { Y.applyUpdate(b, Y.encodeStateAsUpdate(a)); Y.applyUpdate(a, Y.encodeStateAsUpdate(b)); };

describe("slides model", () => {
  it("starts a new deck with one slide", () => {
    const d = new Y.Doc(); ensureDeck(d); ensureDeck(d);
    expect(slideIds(d)).toHaveLength(1);
  });
  it("adds, moves, duplicates and deletes slides but keeps one", () => {
    const d = new Y.Doc(); ensureDeck(d);
    const a = slideIds(d)[0]; const b = addSlide(d)!; const c = addSlide(d, 0)!;
    expect(slideIds(d)).toEqual([a, c, b]);
    moveSlide(d, 2, 0); expect(slideIds(d)).toEqual([b, a, c]);
    addElement(d, a, "text", { text: "Hi" });
    const copy = duplicateSlide(d, a)!;
    expect(slideIds(d)).toEqual([b, a, copy, c]);
    expect(readSlide(d, copy)!.elements[0].text).toBe("Hi");
    [b, a, copy].forEach((id) => deleteSlide(d, id)); deleteSlide(d, c);
    expect(slideIds(d)).toEqual([c]);
  });
  it("stacks new elements on top and applies patches", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    const r = addElement(d, s, "rect")!; const e = addElement(d, s, "ellipse")!;
    updateElements(d, s, [r], { x: 10, fill: "#ff0000" });
    const els = readSlide(d, s)!.elements;
    expect(els.map((x) => x.id)).toEqual([r, e]);
    expect(els[0]).toMatchObject({ x: 10, fill: "#ff0000" });
  });
  it("setText changes only the edited middle so concurrent typing merges", () => {
    const a = new Y.Doc(); const b = new Y.Doc(); ensureDeck(a); sync(a, b);
    const s = slideIds(a)[0]; const id = addElement(a, s, "text", { text: "hello world" })!; sync(a, b);
    setElementText(a, s, id, "hello big world");
    setElementText(b, s, id, "oh hello world");
    sync(a, b);
    expect(readSlide(a, s)!.elements[0].text).toBe("oh hello big world");
    expect(readSlide(b, s)!.elements[0].text).toBe("oh hello big world");
  });
  it("concurrent edits to different properties of one element both survive", () => {
    const a = new Y.Doc(); const b = new Y.Doc(); ensureDeck(a); sync(a, b);
    const s = slideIds(a)[0]; const id = addElement(a, s, "rect")!; sync(a, b);
    updateElements(a, s, [id], { x: 50 }); updateElements(b, s, [id], { fill: "#00ff00" }); sync(a, b);
    expect(readSlide(b, s)!.elements[0]).toMatchObject({ x: 50, fill: "#00ff00" });
  });
  it("undo reverses only this client's edits", () => {
    const a = new Y.Doc(); const b = new Y.Doc(); ensureDeck(a); sync(a, b);
    const s = slideIds(a)[0]; const h = createDeckHistory(a);
    const mine = addElement(a, s, "rect")!; sync(a, b);
    const theirs = addElement(b, s, "ellipse")!; sync(a, b);
    h.undo();
    expect(readSlide(a, s)!.elements.map((e) => e.id)).toEqual([theirs]);
    expect(mine).not.toBe(theirs);
    h.undo(); // nothing of mine left; the first slide (init) is never undone
    expect(readDeck(a)).toHaveLength(1);
  });
  it("cascades new toolbar elements so none lands exactly on another", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    const t = addElement(d, s, "text")!; const r = addElement(d, s, "rect")!; const e = addElement(d, s, "ellipse")!;
    const at = (id: string) => { const el = readSlide(d, s)!.elements.find((x) => x.id === id)!; return [el.x, el.y]; };
    expect(at(t)).toEqual([DEFAULTS.x, DEFAULTS.y]);
    expect(at(r)).toEqual([DEFAULTS.x + CASCADE_STEP, DEFAULTS.y + CASCADE_STEP]);
    expect(at(e)).toEqual([DEFAULTS.x + 2 * CASCADE_STEP, DEFAULTS.y + 2 * CASCADE_STEP]);
    // a freed spot is reused; a caller that places the element is obeyed even on top of another
    updateElements(d, s, [t], { x: 600 });
    expect(at(addElement(d, s, "line")!)).toEqual([DEFAULTS.x, DEFAULTS.y]);
    expect(at(addElement(d, s, "image", { x: DEFAULTS.x, y: DEFAULTS.y })!)).toEqual([DEFAULTS.x, DEFAULTS.y]);
  });
  it("freeSpot gives up gracefully when every cascade spot is taken", () => {
    const taken = Array.from({ length: 40 }, (_, i) => ({ x: 10 + (i % 20) * CASCADE_STEP + Math.floor(i / 20) * 8, y: 10 + (i % 20) * CASCADE_STEP }));
    expect(freeSpot(taken, 10, 10)).toEqual({ x: 10, y: 10 });
    expect(freeSpot(taken.slice(0, 39), 10, 10)).toEqual(taken[39]);
  });
  it("new text boxes start with the placeholder", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    addElement(d, s, "text");
    expect(readSlide(d, s)!.elements[0].text).toBe(TEXT_PLACEHOLDER);
  });
  it("setText on a bare Y.Text works", () => {
    const d = new Y.Doc(); const t = d.getText("x"); t.insert(0, "abc"); setText(t, "abXc"); expect(t.toString()).toBe("abXc");
  });
});

describe("slides v2 model: theme, rotation, opacity, roles", () => {
  /** An element written with only v1's keys, as a v1 client would have. */
  function v1Element(d: Y.Doc, slideId: string, fields: Record<string, unknown>): string {
    const id = "v1-" + Math.random().toString(36).slice(2);
    d.transact(() => {
      const e = new Y.Map<unknown>();
      for (const [k, v] of Object.entries({ x: 1, y: 2, w: 3, h: 4, z: 0, stroke: "", color: "#0f172a", fontSize: 32, bold: false, italic: false, align: "left", blobId: "", ...fields })) e.set(k, v);
      const t = new Y.Text(); t.insert(0, String(fields.text ?? "")); e.set("text", t);
      ((d.getMap("slides").get(slideId) as Y.Map<unknown>).get("elements") as Y.Map<unknown>).set(id, e);
    });
    return id;
  }
  const el = (d: Y.Doc, s: string, id: string) => readSlide(d, s)!.elements.find((e) => e.id === id)!;

  it("reads v1 elements with the new defaults", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    const id = v1Element(d, s, { type: "rect", fill: "#e2e8f0" });
    expect(el(d, s, id)).toMatchObject({ rot: 0, opacity: 1, role: "", font: "" });
    expect(readSlide(d, s)!.layout).toBe("blank");
    expect(readTheme(d)).toBe("classic");
  });

  it("normalises rotation and clamps opacity", () => {
    expect([-90, 720, 45.5, NaN, "x", undefined].map(normaliseRotation)).toEqual([270, 0, 45.5, 0, 0, 0]);
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    const a = addElement(d, s, "rect", { opacity: 1.5 })!; const b = addElement(d, s, "rect", { opacity: -1 })!;
    const c = addElement(d, s, "rect", { rot: -30 })!;
    expect([el(d, s, a).opacity, el(d, s, b).opacity, el(d, s, c).rot]).toEqual([1, 0, 330]);
  });

  it("gives new toolbar elements and slides theme references, unless told otherwise", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    expect(readSlide(d, s)!.bg).toBe("theme:bg");
    expect(el(d, s, addElement(d, s, "text")!).color).toBe("theme:text");
    expect(el(d, s, addElement(d, s, "rect")!).fill).toBe("theme:accent1");
    expect(el(d, s, addElement(d, s, "ellipse")!).fill).toBe("theme:accent1");
    expect(el(d, s, addElement(d, s, "line")!).stroke).toBe("theme:text");
    expect(el(d, s, addElement(d, s, "rect", { fill: "#ff0000" })!).fill).toBe("#ff0000");
    expect(readSlide(d, addSlide(d)!)!.bg).toBe("theme:bg");
  });

  it("setDeckTheme converts only v1's default colours, once, as one undo step", () => {
    const d = new Y.Doc();
    // a v1 deck: literal white slide, no meta.theme
    d.transact(() => { d.getMap("meta").set("version", 1); }, "slides-init");
    const s = addSlide(d)!;
    d.transact(() => (d.getMap("slides").get(s) as Y.Map<unknown>).set("bg", "#ffffff"), "slides-init");
    const text = v1Element(d, s, { type: "text", fill: "", text: "hi" });
    const shape = v1Element(d, s, { type: "rect", fill: "#e2e8f0" });
    const line = v1Element(d, s, { type: "line", fill: "", stroke: "#0f172a" });
    const red = v1Element(d, s, { type: "rect", fill: "#ff0000" });
    const h = createDeckHistory(d);
    setDeckTheme(d, "midnight"); h.stopCapturing();
    expect(readTheme(d)).toBe("midnight");
    expect(readSlide(d, s)!.bg).toBe("theme:bg");
    expect(el(d, s, text).color).toBe("theme:text");
    expect(el(d, s, shape).fill).toBe("theme:accent1");
    expect(el(d, s, line).stroke).toBe("theme:text");
    expect(el(d, s, red).fill).toBe("#ff0000");
    // a hand-set literal equal to a default, set after the deck has a theme, is left alone
    updateElements(d, s, [red], { fill: "#e2e8f0" }); h.stopCapturing();
    setDeckTheme(d, "forest");
    expect(el(d, s, red).fill).toBe("#e2e8f0");
    expect(readTheme(d)).toBe("forest");
    h.undo(); h.undo();
    expect(readTheme(d)).toBe("midnight");
    h.undo();
    expect(readTheme(d)).toBe("classic");
    expect(el(d, s, shape).fill).toBe("#e2e8f0");
  });

  it("merges a theme switch with a concurrent move", () => {
    const a = new Y.Doc(); const b = new Y.Doc(); ensureDeck(a); sync(a, b);
    const s = slideIds(a)[0]; const r = addElement(a, s, "rect")!; sync(a, b);
    setDeckTheme(a, "midnight");
    updateElements(b, s, [r], { x: 500 });
    sync(a, b);
    for (const d of [a, b]) {
      expect(readTheme(d)).toBe("midnight");
      expect(readSlide(d, s)!.elements[0]).toMatchObject({ x: 500, fill: "theme:accent1" });
    }
  });

  it("loadDeck keeps the theme and each slide's layout", () => {
    const d = new Y.Doc();
    loadDeck(d, { theme: "forest", slides: [{ bg: "theme:bg", notes: "", layout: "title", elements: [] }] });
    expect(readTheme(d)).toBe("forest");
    expect(readDeck(d)[0].layout).toBe("title");
    const e = new Y.Doc();
    loadDeck(e, { slides: [{ bg: "#ffffff", notes: "", elements: [] }] });
    expect(readTheme(e)).toBe("classic");
    expect(readDeck(e)[0].layout).toBe("blank");
  });
});

describe("addSlide with a layout", () => {
  it("creates the layout's placeholders in one undoable step", () => {
    const d = new Y.Doc(); ensureDeck(d); const h = createDeckHistory(d);
    const id = addSlide(d, 0, "two-columns")!;
    const s = readSlide(d, id)!;
    expect(s.layout).toBe("two-columns");
    expect(s.elements.map((e) => e.role)).toEqual(["title", "body", "body"]);
    expect(s.elements.map((e) => e.z)).toEqual([0, 1, 2]);
    h.undo();
    expect(slideIds(d)).toHaveLength(1);
  });
});

describe("phase 2 fields", () => {
  const v1 = (d: Y.Doc, s: string, fields: Record<string, unknown>) => {
    const els = d.getMap<Y.Map<Y.Map<unknown>>>("slides").get(s)!.get("elements") as unknown as Y.Map<Y.Map<unknown>>;
    const e = new Y.Map<unknown>(); for (const [k, v] of Object.entries(fields)) e.set(k, v);
    e.set("text", new Y.Text()); els.set("e1", e);
  };
  it("reads a v1 element with the new defaults", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    v1(d, s, { type: "line", x: 1, y: 2, w: 3, h: 0 });
    expect(readSlide(d, s)!.elements[0]).toMatchObject({ groupId: "", shape: "", arrowStart: false, arrowEnd: false, dash: false, strokeWidth: 0 });
  });
  it("adds a themed shape", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    addElement(d, s, "shape", { shape: "star" });
    expect(readSlide(d, s)!.elements[0]).toMatchObject({ type: "shape", shape: "star", fill: "theme:accent1" });
  });
  it("reads an unknown shape as empty and clamps the stroke width to 0..40", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    v1(d, s, { type: "shape", shape: "blob", strokeWidth: -3 });
    expect(readSlide(d, s)!.elements[0]).toMatchObject({ shape: "", strokeWidth: 0 });
    const els = d.getMap<Y.Map<Y.Map<unknown>>>("slides").get(s)!.get("elements") as unknown as Y.Map<Y.Map<unknown>>;
    els.get("e1")!.set("strokeWidth", 999);
    expect(readSlide(d, s)!.elements[0].strokeWidth).toBe(40);
  });
  it("keeps groupId and shape when a slide is duplicated", () => {
    const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0];
    const id = addElement(d, s, "shape", { shape: "diamond", groupId: "g1" })!;
    const copy = duplicateSlide(d, s)!;
    expect(readSlide(d, copy)!.elements[0]).toMatchObject({ shape: "diamond", groupId: "g1" });
    expect(id).toBeTruthy();
  });
});

describe("phase 2 operations", () => {
  const deck = () => { const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0]; return { d, s }; };
  const pos = (d: Y.Doc, s: string) => Object.fromEntries(readSlide(d, s)!.elements.map((e) => [e.id, [e.x, e.y]]));
  it("moves several elements as one undo step and skips a deleted id", () => {
    const { d, s } = deck(); const h = createDeckHistory(d);
    const a = addElement(d, s, "rect", { x: 0, y: 0 })!, b = addElement(d, s, "rect", { x: 10, y: 10 })!; h.stopCapturing();
    moveElements(d, s, [a, b, "gone"], 5, 7);
    expect(pos(d, s)).toEqual({ [a]: [5, 7], [b]: [15, 17] });
    h.undo(); expect(pos(d, s)).toEqual({ [a]: [0, 0], [b]: [10, 10] });
  });
  it("writes only x/y/w/h in setElementRects", () => {
    const { d, s } = deck();
    const a = addElement(d, s, "rect", { x: 0, y: 0, fill: "#123456" })!;
    setElementRects(d, s, { [a]: { x: 1, y: 2, w: 30, h: 40 }, nope: { x: 9, y: 9, w: 9, h: 9 } });
    expect(readSlide(d, s)!.elements[0]).toMatchObject({ x: 1, y: 2, w: 30, h: 40, fill: "#123456" });
  });
  it("groups, regroups and ungroups", () => {
    const { d, s } = deck();
    const [a, b, c] = [1, 2, 3].map(() => addElement(d, s, "rect")!);
    expect(groupElements(d, s, [a])).toBeNull();
    expect(groupElements(d, s, [a, "gone"])).toBeNull();
    const g1 = groupElements(d, s, [a, b])!; expect(g1).toBeTruthy();
    const els = () => readSlide(d, s)!.elements;
    expect(new Set(els().filter((e) => e.id !== c).map((e) => e.groupId))).toEqual(new Set([g1]));
    const g2 = groupElements(d, s, [b, c])!; expect(g2).not.toBe(g1);
    // a is alone in g1 now: reads as ungrouped through expandGroups
    expect(expandGroups(els(), [a])).toEqual([a]);
    expect(expandGroups(els(), [c]).sort()).toEqual([b, c].sort());
    ungroupElements(d, s, [b]);
    expect(els().filter((e) => e.id === b || e.id === c).map((e) => e.groupId)).toEqual(["", ""]);
  });
  it("converges when clients move different elements, or one moves what the other deletes", () => {
    const { d: a, s } = deck(); const b = new Y.Doc(); Y.applyUpdate(b, Y.encodeStateAsUpdate(a));
    const x = addElement(a, s, "rect", { x: 0, y: 0 })!, y = addElement(a, s, "rect", { x: 50, y: 50 })!; sync(a, b);
    moveElements(a, s, [x], 10, 10); moveElements(b, s, [y], -5, -5); deleteElements(b, s, [x]);
    sync(a, b);
    expect(pos(a, s)).toEqual(pos(b, s));
    expect(pos(a, s)[y]).toEqual([45, 45]);
  });
});

describe("rich text in a box", () => {
  const first = (d: Y.Doc) => { const sid = slideIds(d)[0]; return { sid, el: () => readSlide(d, sid)!.elements[0] }; };
  const withText = (text: string) => { const d = new Y.Doc(); ensureDeck(d); const { sid, el } = first(d); const id = addElement(d, sid, "text", { text })!; return { d, sid, id, el }; };

  it("upgrades a v1 box once, keeping its text, and the upgrade is not an undo step", async () => {
    const { d, sid, id, el } = withText("Hello\nWorld");
    expect(el().rich).toBeNull();
    const h = createDeckHistory(d);
    await new Promise((r) => setTimeout(r, 450));
    const frag = ensureRich(d, sid, id)!;
    expect(plainOf(readRich(frag))).toBe("Hello\nWorld");
    expect(ensureRich(d, sid, id)).toBe(frag);
    expect(el().rich).not.toBeNull();
    expect(el().text).toBe("Hello\nWorld");
    h.undo();
    expect(el().rich).not.toBeNull();
    expect(el().text).toBe("Hello\nWorld");
  });
  it("undoing outside edit mode never removes a rich fragment that someone else has typed into", async () => {
    const a = withText("Old"); const b = new Y.Doc();
    const h = createDeckHistory(a.d);
    await new Promise((r) => setTimeout(r, 450));
    ensureRich(a.d, a.sid, a.id);
    Y.applyUpdate(b, Y.encodeStateAsUpdate(a.d));
    const f = richFragment(b, a.sid, a.id)!;
    b.transact(() => writeRich(f, { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: "B wrote a lot" }] }] }), "tiptap");
    sync(a.d, b);
    h.undo();
    sync(a.d, b);
    expect(readSlide(b, a.sid)!.elements[0].text).toBe("B wrote a lot");
  });
  it("converges when two clients upgrade the same box at once", () => {
    const a = withText("Same"); const b = new Y.Doc();
    Y.applyUpdate(b, Y.encodeStateAsUpdate(a.d));
    ensureRich(a.d, a.sid, a.id); ensureRich(b, a.sid, a.id);
    sync(a.d, b); sync(a.d, b);
    const read = (d: Y.Doc) => readSlide(d, a.sid)!.elements[0];
    expect(read(a.d).text).toBe("Same");
    expect(read(b).text).toBe("Same");
    expect(plainOf(read(a.d).rich!)).toBe("Same");
  });
  it("ensureRich is null for a missing or non-text element", () => {
    const { d, sid } = withText("x");
    const r = addElement(d, sid, "rect")!;
    expect(ensureRich(d, sid, r)).toBeNull();
    expect(ensureRich(d, sid, "nope")).toBeNull();
  });
  it("duplicating a slide copies rich text into a separate fragment", () => {
    const { d, sid, id } = withText("Copy me");
    ensureRich(d, sid, id);
    const copy = duplicateSlide(d, sid)!;
    const src = readSlide(d, sid)!.elements[0]; const dup = readSlide(d, copy)!.elements[0];
    expect(dup.rich).toEqual(src.rich);
    const dupFrag = ensureRich(d, copy, dup.id)!;
    dupFrag.delete(0, dupFrag.length);
    expect(readSlide(d, sid)!.elements[0].text).toBe("Copy me");
    expect(readSlide(d, copy)!.elements[0].text).not.toBe("Copy me");
    expect(plainOf(dup.rich!)).toBe("Copy me");
  });
  it("loadDeck writes a rich box from imported content", () => {
    const d = new Y.Doc(); ensureDeck(d);
    const rich: RichDoc = { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: "Bold", marks: [{ type: "bold" }] }] }] };
    loadDeck(d, { slides: [{ bg: "#fff", notes: "", elements: [{ type: "text", rich, text: "Bold" }] }] });
    const e = readDeck(d)[0].elements[0];
    expect(e.rich?.content[0].content?.[0].marks).toEqual([{ type: "bold" }]);
    expect(e.text).toBe("Bold");
  });
  it("addElement with rich keeps it and a v1 element reads null", () => {
    const d = new Y.Doc(); ensureDeck(d); const sid = slideIds(d)[0];
    addElement(d, sid, "text", { rich: richFromText("a\nb") });
    addElement(d, sid, "rect");
    const els = readSlide(d, sid)!.elements;
    expect(els[0].text).toBe("a\nb");
    expect(els[1].rich).toBeNull();
  });
});

describe("tables", () => {
  const first = (d: Y.Doc) => slideIds(d)[0];
  const mk = (rows = 2, cols = 3) => { const d = new Y.Doc(); ensureDeck(d); const sid = first(d); const id = addTable(d, sid, rows, cols)!; return { d, sid, id, t: () => readSlide(d, sid)!.elements.find((e) => e.id === id)!.table! }; };
  const clone = (a: Y.Doc) => { const b = new Y.Doc(); Y.applyUpdate(b, Y.encodeStateAsUpdate(a)); return b; };

  it("adds a blank table with a header and edits a cell", () => {
    const { d, sid, id, t } = mk();
    expect(t().rows).toEqual([["", "", ""], ["", "", ""]]);
    expect(t().header).toBe(true);
    setCellText(d, sid, id, 1, 2, "hi");
    expect(t().rows[1][2]).toBe("hi");
    expect(readSlide(d, sid)!.elements[0].type).toBe("table");
  });
  it("a second table does not land exactly on top of the first", () => {
    const { d, sid } = mk();
    const second = addTable(d, sid, 3, 3)!;
    const [a, b] = readSlide(d, sid)!.elements;
    expect([a.x, a.y]).not.toEqual([b.x, b.y]);
    expect(b.id === second || a.id === second).toBe(true);
  });
  it("inserts and removes rows and columns anywhere, but never the last one", () => {
    const { d, sid, id, t } = mk(2, 2);
    setCellText(d, sid, id, 0, 0, "a"); setCellText(d, sid, id, 1, 1, "d");
    insertTableRow(d, sid, id, 1); expect(t().rows.map((r) => r[0])).toEqual(["a", "", ""].slice(0, 1).concat(["", ""]));
    expect(t().rows).toHaveLength(3);
    insertTableCol(d, sid, id, 0); expect(t().rows[0]).toEqual(["", "a", ""]);
    expect(t().colW).toHaveLength(3);
    removeTableCol(d, sid, id, 0); removeTableRow(d, sid, id, 1);
    expect(t().rows).toEqual([["a", ""], ["", "d"]]);
    removeTableRow(d, sid, id, 0); removeTableRow(d, sid, id, 0);
    expect(t().rows).toHaveLength(1);
    removeTableCol(d, sid, id, 0); removeTableCol(d, sid, id, 0);
    expect(t().rows[0]).toHaveLength(1);
    insertTableRow(d, sid, id, 99); expect(t().rows).toHaveLength(2);
  });
  it("keeps the header flag and column widths", () => {
    const { d, sid, id, t } = mk(1, 2);
    setTableHeader(d, sid, id, false); expect(t().header).toBe(false);
    setColWidths(d, sid, id, [1, 3]); expect(t().colW).toEqual([0.25, 0.75]);
  });
  it("undoes one row insert as one step", async () => {
    const { d, sid, id, t } = mk(2, 2);
    const h = createDeckHistory(d);
    await new Promise((r) => setTimeout(r, 450));
    insertTableRow(d, sid, id, 1);
    expect(t().rows).toHaveLength(3);
    h.undo();
    expect(t().rows).toHaveLength(2);
  });
  it("converges when two clients add a column at once, keeping every row the same width", () => {
    const a = mk(2, 2); const b = clone(a.d);
    setCellText(a.d, a.sid, a.id, 0, 0, "keep");
    sync(a.d, b);
    insertTableCol(a.d, a.sid, a.id, 1); insertTableCol(b, a.sid, a.id, 1);
    sync(a.d, b); sync(a.d, b);
    const read = (d: Y.Doc) => readSlide(d, a.sid)!.elements[0].table!;
    expect(read(a.d)).toEqual(read(b));
    expect(read(a.d).rows.every((r) => r.length === 4)).toBe(true);
    expect(read(a.d).rows[0][0]).toBe("keep");
  });
  it("converges when two clients add a row, and when both delete the same row", () => {
    const a = mk(2, 2); const b = clone(a.d);
    insertTableRow(a.d, a.sid, a.id, 1); insertTableRow(b, a.sid, a.id, 1);
    sync(a.d, b); sync(a.d, b);
    expect(readSlide(a.d, a.sid)!.elements[0].table!.rows).toHaveLength(4);
    const c = clone(a.d);
    removeTableRow(a.d, a.sid, a.id, 0); removeTableRow(c, a.sid, a.id, 0);
    sync(a.d, c); sync(a.d, c);
    expect(readSlide(a.d, a.sid)!.elements[0].table!.rows).toHaveLength(3);
    expect(readSlide(c, a.sid)!.elements[0].table!.rows).toHaveLength(3);
  });
  it("pads a row that was added while a column was inserted", () => {
    const a = mk(2, 2); const b = clone(a.d);
    insertTableCol(a.d, a.sid, a.id, 0); insertTableRow(b, a.sid, a.id, 2);
    sync(a.d, b); sync(a.d, b);
    const t = readSlide(a.d, a.sid)!.elements[0].table!;
    expect(t.rows).toHaveLength(3);
    expect(t.rows.every((r) => r.length === t.colW.length)).toBe(true);
    expect(t.colW).toHaveLength(3);
  });
  it("repairs a row left short by a concurrent column insert, so its padded cell can be typed in", () => {
    const a = mk(2, 2); const b = clone(a.d);
    insertTableRow(a.d, a.sid, a.id, 2); insertTableCol(b, a.sid, a.id, 2);
    sync(a.d, b); sync(a.d, b);
    setCellText(a.d, a.sid, a.id, 2, 2, "kept");
    expect(readSlide(a.d, a.sid)!.elements[0].table!.rows[2][2]).toBe("kept");
    sync(a.d, b);
    expect(readSlide(b, a.sid)!.elements[0].table!.rows[2][2]).toBe("kept");
  });
  it("trims a cell that a concurrent column delete left behind, so text does not sit under the wrong column", () => {
    const a = mk(2, 2); const b = clone(a.d);
    removeTableCol(b, a.sid, a.id, 0); insertTableRow(a.d, a.sid, a.id, 2);
    sync(a.d, b); sync(a.d, b);
    setCellText(a.d, a.sid, a.id, 2, 0, "x");
    const t = readSlide(a.d, a.sid)!.elements[0].table!;
    expect(t.rows.every((r) => r.length === 1)).toBe(true);
    const raw = (((a.d.getMap("slides").get(a.sid) as Y.Map<unknown>).get("elements") as Y.Map<Y.Map<unknown>>).get(a.id)!.get("rows") as Y.Array<Y.Array<Y.Text>>);
    expect(raw.toArray().every((r) => r.length === 1)).toBe(true);
  });
  it("huge column widths fall back to even widths", () => {
    const { d, sid, id } = mk(1, 2);
    setColWidths(d, sid, id, [1e308, 1e308]);
    expect(readSlide(d, sid)!.elements[0].table!.colW).toEqual([0.5, 0.5]);
  });
  it("duplicating the slide copies the table with its own types", () => {
    const { d, sid, id } = mk(2, 2);
    setCellText(d, sid, id, 0, 1, "x");
    const copy = duplicateSlide(d, sid)!;
    const cp = readSlide(d, copy)!.elements[0];
    expect(cp.table!.rows[0][1]).toBe("x");
    setCellText(d, copy, cp.id, 0, 1, "changed");
    expect(readSlide(d, sid)!.elements[0].table!.rows[0][1]).toBe("x");
  });
  it("loadDeck builds a table from content", () => {
    const d = new Y.Doc();
    loadDeck(d, { slides: [{ bg: "#ffffff", notes: "", elements: [{ type: "table", table: { rows: [["a", "b"]], colW: [0.5, 0.5], header: false } }] }] });
    expect(readDeck(d)[0].elements[0].table).toEqual({ rows: [["a", "b"]], colW: [0.5, 0.5], header: false });
  });
});

describe("image crop", () => {
  it("reads no crop by default, round-trips and clamps one, and ignores non-images", () => {
    const d = new Y.Doc(); ensureDeck(d); const sid = slideIds(d)[0];
    const img = addElement(d, sid, "image", { blobId: "b" })!; const txt = addElement(d, sid, "text")!;
    const read = (id: string) => readSlide(d, sid)!.elements.find((e) => e.id === id)!;
    expect(read(img).crop).toEqual({ l: 0, t: 0, r: 0, b: 0 });
    setCrop(d, sid, [img, txt], { l: 0.2, t: 0, r: 0.1, b: 9 });
    expect(read(img).crop).toEqual({ l: 0.2, t: 0, r: 0.1, b: 0.95 });
    expect(read(txt).crop).toEqual({ l: 0, t: 0, r: 0, b: 0 });
  });
});

describe("motion", () => {
  const deckWith = (n: number) => {
    const d = new Y.Doc(); ensureDeck(d); const sid = slideIds(d)[0];
    const ids = Array.from({ length: n }, () => addElement(d, sid, "rect")!);
    return { d, sid, ids };
  };
  const orders = (d: Y.Doc, sid: string) => Object.fromEntries(readSlide(d, sid)!.elements.map((e) => [e.id, e.anim?.order ?? null]));
  it("a slide with no transition reads as none", () => {
    const { d, sid } = deckWith(0);
    expect(readSlide(d, sid)!.transition).toEqual(NO_TRANSITION);
  });
  it("sets a transition on several slides in one undo step, and none removes it", () => {
    const d = new Y.Doc(); ensureDeck(d); const a = slideIds(d)[0]; const b = addSlide(d)!;
    const h = createDeckHistory(d);
    setTransition(d, [a, b], { kind: "fade", ms: 500 });
    expect(readSlide(d, a)!.transition).toEqual({ kind: "fade", ms: 500 });
    expect(readSlide(d, b)!.transition).toEqual({ kind: "fade", ms: 500 });
    h.undo();
    expect(readSlide(d, a)!.transition).toEqual(NO_TRANSITION);
    expect(readSlide(d, b)!.transition).toEqual(NO_TRANSITION);
    setTransition(d, [a], { kind: "zoom", ms: 300 }); setTransition(d, [a], { kind: "none", ms: 300 });
    expect((d.getMap("slides").get(a) as Y.Map<unknown>).has("transition")).toBe(false);
  });
  it("reads a hostile stored transition as none", () => {
    const { d, sid } = deckWith(0);
    (d.getMap("slides").get(sid) as Y.Map<unknown>).set("transition", { kind: "spin", ms: 1e9 });
    expect(readSlide(d, sid)!.transition).toEqual(NO_TRANSITION);
  });
  it("numbers animations in the order they are added, and renumbers when one is removed", () => {
    const { d, sid, ids } = deckWith(3);
    setAnim(d, sid, [ids[0]], "fade"); setAnim(d, sid, [ids[1]], "zoom"); setAnim(d, sid, [ids[2]], "fly-up");
    expect(orders(d, sid)).toEqual({ [ids[0]]: 1, [ids[1]]: 2, [ids[2]]: 3 });
    setAnim(d, sid, [ids[1]], null);
    expect(orders(d, sid)).toEqual({ [ids[0]]: 1, [ids[1]]: null, [ids[2]]: 2 });
  });
  it("changing the kind keeps the place in the order", () => {
    const { d, sid, ids } = deckWith(2);
    setAnim(d, sid, ids, "fade"); setAnim(d, sid, [ids[0]], "zoom");
    expect(readSlide(d, sid)!.elements.find((e) => e.id === ids[0])!.anim).toEqual({ kind: "zoom", order: 1 });
  });
  it("skips ids that no longer exist", () => {
    const { d, sid, ids } = deckWith(1);
    expect(() => setAnim(d, sid, ["gone", ids[0]], "fade")).not.toThrow();
    expect(orders(d, sid)).toEqual({ [ids[0]]: 1 });
  });
  it("moves an animation earlier or later as one undo step", () => {
    const { d, sid, ids } = deckWith(3);
    setAnim(d, sid, ids, "fade");
    const h = createDeckHistory(d);
    moveAnim(d, sid, ids[0], 1);
    expect(animSteps(readSlide(d, sid)!.elements)).toEqual([ids[1], ids[0], ids[2]]);
    expect(Object.values(orders(d, sid)).sort()).toEqual([1, 2, 3]);
    h.undo();
    expect(animSteps(readSlide(d, sid)!.elements)).toEqual(ids);
    moveAnim(d, sid, ids[0], -1); moveAnim(d, sid, ids[2], 1); moveAnim(d, sid, "gone", 1);
    expect(animSteps(readSlide(d, sid)!.elements)).toEqual(ids);
  });
  it("two clients animating different elements at once still give a total order", () => {
    const a = new Y.Doc(); ensureDeck(a); const sid = slideIds(a)[0];
    const ids = [addElement(a, sid, "rect")!, addElement(a, sid, "rect")!];
    const b = new Y.Doc(); sync(a, b);
    setAnim(a, sid, [ids[0]], "fade"); setAnim(b, sid, [ids[1]], "zoom");
    sync(a, b);
    for (const doc of [a, b]) expect(animSteps(readSlide(doc, sid)!.elements).sort()).toEqual([...ids].sort());
    expect(animSteps(readSlide(a, sid)!.elements)).toEqual(animSteps(readSlide(b, sid)!.elements));
  });
  it("duplicating a slide copies its transition and animations, not shares them", () => {
    const { d, sid, ids } = deckWith(1);
    setTransition(d, [sid], { kind: "slide", ms: 600 }); setAnim(d, sid, ids, "fly-left");
    const copy = duplicateSlide(d, sid)!;
    expect(readSlide(d, copy)!.transition).toEqual({ kind: "slide", ms: 600 });
    expect(readSlide(d, copy)!.elements[0].anim).toEqual({ kind: "fly-left", order: 1 });
    setTransition(d, [copy], { kind: "none", ms: 400 }); setAnim(d, copy, [readSlide(d, copy)!.elements[0].id], null);
    expect(readSlide(d, sid)!.transition.kind).toBe("slide");
    expect(readSlide(d, sid)!.elements[0].anim).not.toBeNull();
  });
  it("loadDeck keeps a clean transition and animation and drops hostile ones", () => {
    const d = new Y.Doc(); ensureDeck(d);
    loadDeck(d, { slides: [
      { bg: "#fff", notes: "", transition: { kind: "fade", ms: 250 }, elements: [{ type: "rect", anim: { kind: "zoom", order: 2 } }, { type: "rect", anim: { kind: "spin", order: 1 } as never }] },
      { bg: "#fff", notes: "", transition: { kind: "spin", ms: 1 } as never, elements: [] },
    ] });
    const [s1, s2] = slideIds(d).map((id) => readSlide(d, id)!);
    expect(s1.transition).toEqual({ kind: "fade", ms: 250 });
    expect(s1.elements.map((e) => e.anim)).toEqual([{ kind: "zoom", order: 2 }, null]);
    expect(s2.transition).toEqual(NO_TRANSITION);
  });
});

describe("chart elements", () => {
  const spec = (over: Partial<ChartSpec> = {}): ChartSpec => ({ ...DEFAULT_CHART, ...over });
  const src: ChartSource = { fileId: "f1", range: "A1:C4", header: true, seriesIn: "cols", at: "2026-12-20T10:00:00.000Z" };
  const setup = () => { const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0]; return { d, s }; };
  const chartOf = (d: Y.Doc, s: string, id: string) => readSlide(d, s)!.elements.find((e) => e.id === id)!;

  it("adds a chart with the sample data, or a given spec and source", () => {
    const { d, s } = setup();
    const a = addChart(d, s)!; const b = addChart(d, s, spec({ kind: "pie", title: "Share" }), src)!;
    expect(chartOf(d, s, a)).toMatchObject({ type: "chart", w: 640, h: 400, chart: DEFAULT_CHART, source: null });
    expect(chartOf(d, s, b)).toMatchObject({ chart: { kind: "pie", title: "Share" }, source: src });
  });
  it("setChart patches only the given keys; setChartData replaces data and source only", () => {
    const { d, s } = setup(); const id = addChart(d, s, spec({ title: "Keep" }))!;
    setChart(d, s, id, { kind: "line", legend: false });
    expect(chartOf(d, s, id).chart).toMatchObject({ kind: "line", legend: false, title: "Keep", stacked: false, data: DEFAULT_CHART.data });
    setChartData(d, s, id, { categories: ["x"], series: [{ name: "n", values: [9] }] }, src);
    expect(chartOf(d, s, id)).toMatchObject({ chart: { kind: "line", title: "Keep", data: { categories: ["x"], series: [{ name: "n", values: [9] }] } }, source: src });
    setChart(d, s, id, { kind: "radar" as never, title: 5 as never });
    expect(chartOf(d, s, id).chart).toMatchObject({ kind: "line", title: "Keep" });
  });
  it("reads a hostile chart as a bounded spec or as no chart, never throwing", () => {
    const { d, s } = setup(); const id = addChart(d, s)!;
    const els = (d.getMap("slides").get(s) as Y.Map<unknown>).get("elements") as Y.Map<Y.Map<unknown>>;
    const e = els.get(id)!; const c = e.get("chart") as Y.Map<unknown>;
    c.set("data", { categories: ["a"], series: [{ name: "s", values: [NaN, 1e308, "x"] }] });
    expect(chartOf(d, s, id).chart!.data.series[0].values).toEqual([null]);
    c.set("data", new Y.Map()); expect(chartOf(d, s, id).chart).toBeNull();
    e.set("chart", "junk"); expect(chartOf(d, s, id).chart).toBeNull();
    e.set("source", { fileId: 4 }); expect(chartOf(d, s, id).source).toBeNull();
  });
  it("two peers, one renaming and one refreshing the data, keep both", () => {
    const { d: a, s } = setup(); const id = addChart(a, s)!; const b = new Y.Doc(); sync(a, b);
    setChart(a, s, id, { title: "Renamed" }); setChartData(b, s, id, { categories: ["z"], series: [{ name: "q", values: [1] }] });
    sync(a, b);
    for (const d of [a, b]) expect(chartOf(d, s, id).chart).toMatchObject({ title: "Renamed", data: { categories: ["z"] } });
  });
  it("each operation is one undo step", () => {
    const { d, s } = setup(); const h = createDeckHistory(d); const id = addChart(d, s)!; h.stopCapturing();
    setChart(d, s, id, { title: "T" }); h.stopCapturing();
    setChartData(d, s, id, { categories: ["z"], series: [] }, src); h.stopCapturing();
    h.undo(); expect(chartOf(d, s, id)).toMatchObject({ chart: { data: DEFAULT_CHART.data, title: "T" }, source: null });
    h.undo(); expect(chartOf(d, s, id).chart!.title).toBe("");
    h.undo(); expect(readSlide(d, s)!.elements).toHaveLength(0);
  });
  it("loadDeck and duplicateSlide carry a chart; other elements read chart null", () => {
    const { d, s } = setup(); const id = addChart(d, s, spec({ kind: "area" }), src)!; addElement(d, s, "rect");
    const copy = duplicateSlide(d, s)!;
    const dup = readSlide(d, copy)!.elements.find((e) => e.type === "chart")!;
    expect(dup).toMatchObject({ chart: { kind: "area" }, source: src });
    const rect = readSlide(d, s)!.elements.find((e) => e.type === "rect")!; expect(rect.chart).toBeNull(); expect(rect.source).toBeNull();
    const e2 = new Y.Doc(); loadDeck(e2, { slides: [{ bg: "#fff", notes: "", elements: [{ type: "chart", chart: spec({ kind: "pie" }), source: src }, { type: "chart", chart: { kind: "bogus" } as never }] }] });
    const els = readDeck(e2)[0].elements;
    expect(els[0]).toMatchObject({ chart: { kind: "pie" }, source: src });
    expect(els[1].chart).toEqual(DEFAULT_CHART); // an unreadable spec falls back to the sample, not to a broken element
    void id;
  });
});
