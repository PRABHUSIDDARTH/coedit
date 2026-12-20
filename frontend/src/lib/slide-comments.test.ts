import * as Y from "yjs";
import { describe, expect, it } from "vitest";
import { addComment, addReply, COMMENT_ORIGIN, deleteComment, deleteReply, MAX_COMMENT_TEXT, MAX_COMMENTS, MAX_REPLIES, openCounts, readComments, setResolved, visibleComments } from "./slide-comments";
import { addElement, addSlide, createDeckHistory, deleteSlide, ensureDeck, readDeck, slideIds, updateElements } from "./slides";

const ada = { id: "u1", name: "Ada" };
const bob = { id: "u2", name: "Bob" };
function deck() {
  const doc = new Y.Doc(); ensureDeck(doc);
  const s = slideIds(doc)[0];
  const el = addElement(doc, s, "rect", {})!;
  return { doc, s, el };
}
const arr = (doc: Y.Doc) => doc.getArray<unknown>("comments");
function sync(a: Y.Doc, b: Y.Doc) { Y.applyUpdate(b, Y.encodeStateAsUpdate(a)); Y.applyUpdate(a, Y.encodeStateAsUpdate(b)); }

describe("slide comments", () => {
  it("adds a slide comment and reads it back", () => {
    const { doc, s, el } = deck();
    const id = addComment(doc, ada, { slideId: s }, "Hi")!;
    expect(readComments(doc)).toEqual([{ id, slideId: s, author: "Ada", authorId: "u1", text: "Hi", at: expect.stringMatching(/^\d{4}-/), resolved: false, replies: [] }]);
    expect("elementId" in readComments(doc)[0]).toBe(false);
    addComment(doc, ada, { slideId: s, elementId: el }, "On the box");
    expect(readComments(doc)[1].elementId).toBe(el);
  });
  it("refuses blank text, a missing slide, an element not on that slide", () => {
    const { doc, s } = deck();
    const other = addSlide(doc)!; const elOther = addElement(doc, other, "rect", {})!;
    expect(addComment(doc, ada, { slideId: s }, "   ")).toBeNull();
    expect(addComment(doc, ada, { slideId: "nope" }, "x")).toBeNull();
    expect(addComment(doc, ada, { slideId: s, elementId: elOther }, "x")).toBeNull();
    expect(readComments(doc)).toEqual([]);
    addComment(doc, ada, { slideId: s }, "  " + "a".repeat(MAX_COMMENT_TEXT + 50) + "  ");
    expect(readComments(doc)[0].text).toHaveLength(MAX_COMMENT_TEXT);
  });
  it("replies keep order and refuse past MAX_REPLIES or on a missing comment", () => {
    const { doc, s } = deck();
    const c = addComment(doc, ada, { slideId: s }, "q")!;
    addReply(doc, bob, c, "one"); addReply(doc, ada, c, "two");
    expect(readComments(doc)[0].replies.map((r) => r.text)).toEqual(["one", "two"]);
    expect(addReply(doc, bob, "missing", "x")).toBeNull();
    expect(addReply(doc, bob, c, " ")).toBeNull();
    for (let i = 0; i < MAX_REPLIES; i++) addReply(doc, bob, c, "r");
    expect(addReply(doc, bob, c, "over")).toBeNull();
    expect(readComments(doc)[0].replies).toHaveLength(MAX_REPLIES);
  });
  it("resolve, reopen and delete are no-ops on a missing id; deleteReply removes only that reply", () => {
    const { doc, s } = deck();
    const c = addComment(doc, ada, { slideId: s }, "q")!;
    const r1 = addReply(doc, bob, c, "one")!; addReply(doc, bob, c, "two");
    expect(() => { setResolved(doc, "x", true); deleteComment(doc, "x"); deleteReply(doc, "x", "y"); deleteReply(doc, c, "y"); }).not.toThrow();
    setResolved(doc, c, true); expect(readComments(doc)[0].resolved).toBe(true);
    setResolved(doc, c, false); expect(readComments(doc)[0].resolved).toBe(false);
    deleteReply(doc, c, r1); expect(readComments(doc)[0].replies.map((r) => r.text)).toEqual(["two"]);
    deleteComment(doc, c); expect(readComments(doc)).toEqual([]);
  });
  it("two peers replying at once keep both; resolve and reply together keep both", () => {
    const { doc: a, s } = deck(); const b = new Y.Doc(); sync(a, b);
    const c = addComment(a, ada, { slideId: s }, "q")!; sync(a, b);
    addReply(a, ada, c, "from a"); addReply(b, bob, c, "from b"); setResolved(b, c, true);
    sync(a, b);
    for (const d of [a, b]) {
      const [x] = readComments(d);
      expect(x.replies.map((r) => r.text).sort()).toEqual(["from a", "from b"]);
      expect(x.resolved).toBe(true);
    }
  });
  it("comments are not in the undo history", () => {
    const { doc, s, el } = deck(); const history = createDeckHistory(doc);
    addComment(doc, ada, { slideId: s }, "keep me");
    updateElements(doc, s, [el], { x: 500 });
    history.undo();
    expect(readDeck(doc)[0].elements[0].x).not.toBe(500);
    expect(readComments(doc)).toHaveLength(1);
    history.redo(); expect(readComments(doc)).toHaveLength(1);
    expect(typeof COMMENT_ORIGIN).toBe("symbol");
  });
  it("addComment refuses at MAX_COMMENTS", () => {
    const { doc, s } = deck();
    arr(doc).push(Array.from({ length: MAX_COMMENTS }, (_, i) => ({ id: `c${i}`, slideId: s, author: "A", authorId: "u", text: "t", at: "", resolved: false, replies: [] })));
    expect(addComment(doc, ada, { slideId: s }, "one more")).toBeNull();
  });
  it("hostile entries never break the reader", () => {
    const { doc, s } = deck();
    const good = { id: "g", slideId: s, author: "A", authorId: "u", text: "ok", at: "2026-01-01T00:00:00Z", resolved: false, replies: [] };
    const evil = JSON.parse(`{"id":"e","slideId":"${s}","author":"A","authorId":"u","text":"${"x".repeat(10000)}","at":"${"9".repeat(200)}","resolved":"yes","replies":${JSON.stringify(Array.from({ length: 300 }, (_, i) => ({ id: `r${i}`, author: "A", authorId: "u", text: "t", at: "" })))},"__proto__":{"polluted":1},"extra":"no"}`);
    arr(doc).push([7, null, "str", { id: "o", slideId: s, author: "A", authorId: "u", text: "t", at: "", resolved: false, replies: "x" }, good, { ...good }, evil]);
    arr(doc).push(Array.from({ length: 600 }, (_, i) => ({ ...good, id: `m${i}` })));
    const out = readComments(doc);
    expect(out.length).toBeLessThanOrEqual(MAX_COMMENTS);
    expect(out.filter((c) => c.id === "g")).toHaveLength(1);
    const e = out.find((c) => c.id === "e")!;
    expect(e.text).toHaveLength(MAX_COMMENT_TEXT); expect(e.at).toBe(""); expect(e.resolved).toBe(false);
    expect(e.replies).toHaveLength(MAX_REPLIES);
    expect(Object.keys(e).sort()).toEqual(["at", "author", "authorId", "id", "replies", "resolved", "slideId", "text"]);
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
    expect(out.find((c) => c.id === "o")!.replies).toEqual([]);
  });
  it("visibleComments and openCounts ignore comments on deleted slides, count only unresolved, and count again after the slide is back", () => {
    const { doc, s } = deck(); const history = createDeckHistory(doc);
    const t = addSlide(doc)!; history.stopCapturing();
    const a = addComment(doc, ada, { slideId: s }, "a")!; addComment(doc, ada, { slideId: t }, "b"); addComment(doc, ada, { slideId: t }, "c");
    setResolved(doc, a, true);
    expect(openCounts(readComments(doc), slideIds(doc))).toEqual(new Map([[t, 2]]));
    history.stopCapturing(); deleteSlide(doc, t);
    expect(visibleComments(readComments(doc), slideIds(doc))).toHaveLength(1);
    expect(openCounts(readComments(doc), slideIds(doc)).size).toBe(0);
    history.undo();
    expect(openCounts(readComments(doc), slideIds(doc)).get(t)).toBe(2);
  });
});
