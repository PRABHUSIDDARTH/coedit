import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { expandGroups } from "./slide-arrange";
import { groupElements, moveElements, setElementRects, ungroupElements, deleteElements, addElement, addSlide, CASCADE_STEP, createDeckHistory, DEFAULTS, freeSpot, loadDeck, normaliseRotation, readTheme, setDeckTheme, TEXT_PLACEHOLDER, deleteSlide, duplicateSlide, ensureDeck, moveSlide, readDeck, readSlide, setElementText, setText, slideIds, updateElements } from "./slides";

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
