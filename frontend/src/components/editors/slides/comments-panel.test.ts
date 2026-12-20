// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import * as Y from "yjs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { addComment, addReply, MAX_COMMENTS, readComments, type DeckComment } from "@/lib/slide-comments";
import { addSlide, ensureDeck, slideIds } from "@/lib/slides";
import { CommentsPanel } from "./comments-panel";
import { useComments } from "./use-comments";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const c = (id: string, slideId: string, over: Partial<DeckComment> = {}): DeckComment => ({ id, slideId, author: "Ada", authorId: "u1", text: `text ${id}`, at: "2026-12-20T10:00:00.000Z", resolved: false, replies: [], ...over });
const cb = () => ({ onAdd: vi.fn(), onReply: vi.fn(), onResolve: vi.fn(), onDelete: vi.fn(), onDeleteReply: vi.fn(), onJump: vi.fn() });
const base = { slideIds: ["s1", "s2"], currentSlideId: "s1", target: { slideId: "s1", label: "slide 1" }, canWrite: true };

let root: Root;
const text = () => document.body.textContent ?? "";
const btn = (label: string) => [...document.querySelectorAll("button")].find((b) => b.textContent?.trim() === label || b.getAttribute("aria-label") === label)!;
const type = async (el: HTMLTextAreaElement, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
});
const mount = async (comments: DeckComment[], over: Record<string, unknown> = {}) => {
  const h = cb();
  await act(async () => root.render(createElement(CommentsPanel, { ...base, comments, ...h, ...over } as never)));
  return h;
};
beforeEach(() => { const host = document.createElement("div"); document.body.append(host); root = createRoot(host); });
afterEach(async () => { await act(async () => root.unmount()); document.body.innerHTML = ""; });

describe("CommentsPanel", () => {
  it("shows this slide's open comments by default and every visible one under All slides", async () => {
    await mount([c("a", "s1"), c("b", "s2"), c("gone", "s9")]);
    expect(text()).toContain("text a"); expect(text()).not.toContain("text b");
    await act(async () => btn("All slides").click());
    expect(text()).toContain("text a"); expect(text()).toContain("text b"); expect(text()).toContain("Slide 2");
    expect(text()).not.toContain("text gone");
  });
  it("hides resolved comments until asked", async () => {
    await mount([c("a", "s1", { resolved: true })]);
    expect(text()).not.toContain("text a"); expect(text()).toContain("No comments on this slide.");
    await act(async () => (document.querySelector('input[type="checkbox"]') as HTMLInputElement).click());
    expect(text()).toContain("text a"); expect(btn("Reopen")).toBeTruthy();
  });
  it("renders comment text as text, never HTML", async () => {
    await mount([c("a", "s1", { text: "<img src=x onerror=alert(1)>", replies: [{ id: "r", author: "<b>B</b>", authorId: "u", text: "<script>1</script>", at: "" }] })]);
    expect(document.querySelector("img, script, b")).toBeNull();
    expect(text()).toContain("<img src=x onerror=alert(1)>");
  });
  it("gives a viewer the list and Go to, and nothing that writes", async () => {
    const h = await mount([c("a", "s1", { replies: [{ id: "r", author: "B", authorId: "u2", text: "re", at: "" }] })], { canWrite: false });
    expect(document.querySelector("textarea")).toBeNull();
    for (const l of ["Reply", "Resolve", "Delete", "Delete reply"]) expect(btn(l)).toBeUndefined();
    await act(async () => btn("Go to slide 1").click());
    expect(h.onJump).toHaveBeenCalledWith("s1", undefined);
  });
  it("adds a comment with trimmed text, then clears", async () => {
    const h = await mount([]);
    const ta = document.querySelector("textarea") as HTMLTextAreaElement;
    expect(btn("Comment on slide 1").hasAttribute("disabled")).toBe(true);
    await type(ta, "  hello  ");
    await act(async () => btn("Comment on slide 1").click());
    expect(h.onAdd).toHaveBeenCalledWith("hello");
    expect((document.querySelector("textarea") as HTMLTextAreaElement).value).toBe("");
  });
  it("replies, resolves, deletes and jumps with the right ids", async () => {
    const h = await mount([c("a", "s1", { elementId: "e1", replies: [{ id: "r1", author: "B", authorId: "u2", text: "re", at: "" }] })]);
    await act(async () => btn("Resolve").click()); expect(h.onResolve).toHaveBeenCalledWith("a", true);
    await act(async () => btn("Delete reply").click()); expect(h.onDeleteReply).toHaveBeenCalledWith("a", "r1");
    await act(async () => btn("Delete").click()); expect(h.onDelete).toHaveBeenCalledWith("a");
    await act(async () => btn("Go to slide 1").click()); expect(h.onJump).toHaveBeenCalledWith("s1", "e1");
    await act(async () => btn("Reply").click());
    const box = document.querySelector('[data-comment="a"] textarea') as HTMLTextAreaElement;
    await type(box, "yes");
    await act(async () => btn("Send reply").click()); expect(h.onReply).toHaveBeenCalledWith("a", "yes");
  });
  it("comments on deleted slides do not count towards the cap", async () => {
    await mount(Array.from({ length: MAX_COMMENTS }, (_, i) => c(`c${i}`, "gone")));
    expect(text()).not.toContain("most comments it can hold");
    await type(document.querySelector("textarea") as HTMLTextAreaElement, "x");
    expect(btn("Comment on slide 1").hasAttribute("disabled")).toBe(false);
  });
  it("Reply puts the caret in its box", async () => {
    await mount([c("a", "s1")]);
    await act(async () => btn("Reply").click());
    expect(document.activeElement).toBe(document.querySelector('[data-comment="a"] textarea'));
  });
  it("disables the composer at the cap and says so", async () => {
    await mount(Array.from({ length: MAX_COMMENTS }, (_, i) => c(`c${i}`, "s1")));
    expect(text()).toContain("This deck has the most comments it can hold.");
    await type(document.querySelector("textarea") as HTMLTextAreaElement, "x");
    expect(btn("Comment on slide 1").hasAttribute("disabled")).toBe(true);
  });
  it("keys typed in the composer call nothing", async () => {
    const h = await mount([c("a", "s1")]);
    const ta = document.querySelector("textarea") as HTMLTextAreaElement;
    await act(async () => { for (const init of [{ key: "Delete" }, { key: "Backspace" }, { key: "z", ctrlKey: true }]) ta.dispatchEvent(new KeyboardEvent("keydown", { ...init, bubbles: true })); });
    for (const f of Object.values(h)) expect(f).not.toHaveBeenCalled();
  });
});

describe("useComments", () => {
  it("re-renders on a change and returns the same array between changes", async () => {
    const doc = new Y.Doc(); ensureDeck(doc); const s = slideIds(doc)[0]; addSlide(doc);
    const seen: DeckComment[][] = [];
    const Probe = () => { seen.push(useComments(doc)); return null; };
    await act(async () => root.render(createElement(Probe)));
    expect(seen.at(-1)).toEqual([]);
    const id = addComment(doc, { id: "u", name: "A" }, { slideId: s }, "hi")!;
    await act(async () => {});
    expect(seen.at(-1)).toHaveLength(1);
    const before = seen.at(-1); await act(async () => root.render(createElement(Probe)));
    expect(seen.at(-1)).toBe(before);
    addReply(doc, { id: "u", name: "A" }, id, "again"); await act(async () => {});
    expect(seen.at(-1)![0].replies).toHaveLength(1);
    expect(readComments(doc)).toHaveLength(1);
  });
});
