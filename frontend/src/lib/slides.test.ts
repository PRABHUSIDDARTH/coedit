import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { addElement, addSlide, createDeckHistory, deleteSlide, duplicateSlide, ensureDeck, moveSlide, readDeck, readSlide, setElementText, setText, slideIds, updateElements } from "./slides";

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
  it("setText on a bare Y.Text works", () => {
    const d = new Y.Doc(); const t = d.getText("x"); t.insert(0, "abc"); setText(t, "abXc"); expect(t.toString()).toBe("abXc");
  });
});
