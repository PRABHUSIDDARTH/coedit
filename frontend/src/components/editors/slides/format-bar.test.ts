// @vitest-environment jsdom
import { Editor } from "@tiptap/core";
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { RICH_EXTENSIONS, richFromText, type RichNode } from "@/lib/slide-rich";
import { getTheme } from "@/lib/slide-themes";
import { FormatBar } from "./format-bar";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
Range.prototype.getClientRects ??= (() => ({ length: 0, item: () => null, [Symbol.iterator]: function* () {} })) as unknown as typeof Range.prototype.getClientRects;
Range.prototype.getBoundingClientRect ??= () => new DOMRect();

let root: Root, ed: Editor;
const mount = async (text = "one\ntwo") => {
  ed = new Editor({ element: document.body.appendChild(document.createElement("div")), extensions: RICH_EXTENSIONS, content: richFromText(text) });
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  await act(async () => root.render(createElement(FormatBar, { editor: ed, theme: getTheme("classic") })));
};
beforeEach(() => { document.body.innerHTML = ""; });
afterEach(async () => { await act(async () => root.unmount()); ed.destroy(); });

const q = <T extends Element>(sel: string) => document.querySelector<T>(sel)!;
const btn = (label: string) => q<HTMLButtonElement>(`button[aria-label="${label}"]`);
const click = (el: Element) => act(async () => { el.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
const setInput = (el: HTMLInputElement, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
});
const enter = (el: Element) => act(async () => { el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
const all = () => act(async () => { ed.commands.selectAll(); });
const marksOf = (n: RichNode): string[] => [...(n.marks ?? []).map((m) => m.type), ...(n.content ?? []).flatMap(marksOf)];
const json = () => ed.getJSON() as unknown as { content: RichNode[] };
const find = (n: RichNode, type: string): RichNode | undefined => (n.type === type ? n : (n.content ?? []).map((c) => find(c, type)).find(Boolean));

describe("format bar", () => {
  it("is a toolbar the editor's blur handler can recognise", async () => {
    await mount();
    expect(q('[role="toolbar"]').hasAttribute("data-rich-toolbar")).toBe(true);
  });
  it("bold, underline and strikethrough set marks and report pressed", async () => {
    await mount(); await all();
    await click(btn("Bold")); await click(btn("Underline")); await click(btn("Strikethrough"));
    const m = marksOf({ type: "doc", content: json().content });
    expect(m).toEqual(expect.arrayContaining(["bold", "underline", "strike"]));
    expect(btn("Bold").getAttribute("aria-pressed")).toBe("true");
    expect(btn("Italic").getAttribute("aria-pressed")).toBe("false");
  });
  it("with nothing selected, a mark applies to what is typed next", async () => {
    await mount("");
    await click(btn("Bold"));
    await act(async () => { ed.commands.insertContent("x"); });
    expect(marksOf({ type: "doc", content: json().content })).toContain("bold");
  });
  it("text colour takes a palette token or a hex, and ignores anything else", async () => {
    await mount(); await all();
    await click(btn("Text colour"));
    await click(btn("Text colour accent2"));
    expect(find(json().content[0], "text")?.marks?.find((m) => m.type === "textStyle")?.attrs?.color).toBe("theme:accent2");
    const hex = q<HTMLInputElement>('input[aria-label="Text colour hex"]');
    await setInput(hex, "#ff0000"); await enter(hex);
    expect(find(json().content[0], "text")?.marks?.find((m) => m.type === "textStyle")?.attrs?.color).toBe("#ff0000");
    await setInput(hex, "url(x)"); await enter(hex);
    expect(find(json().content[0], "text")?.marks?.find((m) => m.type === "textStyle")?.attrs?.color).toBe("#ff0000");
  });
  it("highlight takes a palette token", async () => {
    await mount(); await all();
    await click(btn("Highlight")); await click(btn("Highlight accent3"));
    expect(find(json().content[0], "text")?.marks?.find((m) => m.type === "highlight")?.attrs?.color).toBe("theme:accent3");
  });
  it("font size is clamped and steps by two", async () => {
    await mount(); await all();
    const size = q<HTMLInputElement>('input[aria-label="Font size"]');
    await setInput(size, "9999"); await enter(size);
    const fs = () => find(json().content[0], "text")?.marks?.find((m) => m.type === "textStyle")?.attrs?.fontSize;
    expect(fs()).toBe("400px");
    await setInput(size, "30"); await enter(size);
    await click(btn("Larger text"));
    expect(fs()).toBe("32px");
  });
  it("aligns every selected paragraph", async () => {
    await mount(); await all();
    await click(btn("Align centre"));
    expect(json().content.map((p) => p.attrs?.textAlign)).toEqual(["center", "center"]);
  });
  it("numbered list, Tab nests the second item, Shift+Tab lifts it", async () => {
    await mount(); await all();
    await click(btn("Numbered list"));
    expect(json().content[0].type).toBe("orderedList");
    await act(async () => { ed.commands.setTextSelection(ed.state.doc.content.size - 3); ed.commands.indent(); });
    expect(find(json().content[0], "orderedList")!.content![0].content!.some((c) => c.type === "orderedList")).toBe(true);
    await act(async () => { ed.commands.outdent(); });
    expect(json().content[0].content).toHaveLength(2);
  });
  it("indents a plain paragraph and stops at six", async () => {
    await mount("solo");
    for (let i = 0; i < 8; i++) await click(btn("Indent"));
    expect(json().content[0].attrs?.indent).toBe(6);
    await click(btn("Outdent"));
    expect(json().content[0].attrs?.indent).toBe(5);
  });
  it("a link accepts https and refuses javascript:", async () => {
    await mount("go"); await all();
    await click(btn("Link"));
    const url = q<HTMLInputElement>('input[aria-label="Link address"]');
    await setInput(url, "javascript:alert(1)"); await enter(url);
    expect(marksOf({ type: "doc", content: json().content })).not.toContain("link");
    expect(document.querySelector('[role="alert"]')).not.toBeNull();
    await setInput(url, "https://a.b"); await enter(url);
    expect(find(json().content[0], "text")?.marks?.find((m) => m.type === "link")?.attrs?.href).toBe("https://a.b");
  });
});
