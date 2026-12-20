// @vitest-environment jsdom
import { Editor } from "@tiptap/core";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { flattenRich, RICH_EXTENSIONS, plainOf, readRich, richFromText, RICH_LIMITS, sanitiseRich, writeRich, type RichDoc } from "./slide-rich";

const para = (text: string, marks?: { type: string; attrs?: Record<string, unknown> }[], attrs?: Record<string, unknown>) =>
  ({ type: "paragraph", ...(attrs ? { attrs } : {}), content: text ? [{ type: "text", text, ...(marks ? { marks } : {}) }] : [] });
const doc = (...content: unknown[]) => ({ type: "doc", content }) as RichDoc;

describe("richFromText and plainOf", () => {
  it("one paragraph per line, and back", () => {
    expect(richFromText("a\nb").content).toHaveLength(2);
    expect(plainOf(richFromText("a\n\nb"))).toBe("a\n\nb");
    expect(plainOf(richFromText(""))).toBe("");
  });
});

describe("sanitiseRich", () => {
  it("drops unknown nodes and marks, bad links, bad colours and bad sizes", () => {
    const d = sanitiseRich(doc(
      { type: "script", content: [] },
      para("x", [{ type: "bold" }, { type: "evil" }, { type: "link", attrs: { href: "javascript:alert(1)" } }]),
      para("y", [{ type: "link", attrs: { href: "https://a.b" } }, { type: "textStyle", attrs: { color: "url(https://t)", fontSize: "9999px" } }]),
      para("z", [{ type: "textStyle", attrs: { fontSize: "NaNpx" } }]),
    ))!;
    expect(d.content).toHaveLength(3);
    const marks = (i: number) => d.content[i].content![0].marks ?? [];
    expect(marks(0)).toEqual([{ type: "bold" }]);
    expect(marks(1).find((m) => m.type === "link")?.attrs?.href).toBe("https://a.b");
    const style = marks(1).find((m) => m.type === "textStyle");
    expect(style?.attrs?.color ?? null).toBeNull();
    expect(style?.attrs?.fontSize).toBe(`${RICH_LIMITS.sizeMax}px`);
    expect(marks(2).find((m) => m.type === "textStyle")?.attrs?.fontSize ?? null).toBeNull();
  });
  it("bounds nodes, characters and depth without throwing", () => {
    const many = sanitiseRich(doc(...Array.from({ length: 6000 }, () => para("a"))))!;
    expect(many.content.length).toBeLessThanOrEqual(RICH_LIMITS.nodes);
    const long = sanitiseRich(doc(para("x".repeat(200_000))))!;
    expect(plainOf(long).length).toBe(RICH_LIMITS.chars);
    let deep: unknown = para("d");
    for (let i = 0; i < 30; i++) deep = { type: "bulletList", content: [{ type: "listItem", content: [deep] }] };
    expect(() => sanitiseRich(doc(deep))).not.toThrow();
  });
  it("returns null for things that are not a doc", () => {
    expect(sanitiseRich(null)).toBeNull();
    expect(sanitiseRich("x")).toBeNull();
    expect(sanitiseRich({ type: "x" })).toBeNull();
  });
});

describe("readRich and writeRich", () => {
  it("round-trip marks, alignment, nested lists and indent", () => {
    const input = doc(
      para("hi", [{ type: "bold" }, { type: "textStyle", attrs: { color: "#ff0000" } }], { textAlign: "center" }),
      { type: "bulletList", content: [{ type: "listItem", content: [para("one"), { type: "bulletList", content: [{ type: "listItem", content: [para("nested")] }] }] }] },
      para("indented", undefined, { indent: 2 }),
    );
    const ydoc = new Y.Doc(); const frag = ydoc.getXmlFragment("f");
    writeRich(frag, sanitiseRich(input)!);
    const out = readRich(frag);
    expect(plainOf(out)).toBe("hi\none\nnested\nindented");
    expect(out.content[0].attrs?.textAlign).toBe("center");
    expect(out.content[0].content![0].marks?.map((m) => m.type).sort()).toEqual(["bold", "textStyle"]);
    expect(out.content[2].attrs?.indent).toBe(2);
    expect(out.content[1].type).toBe("bulletList");
  });
  it("an empty fragment reads as one empty paragraph", () => {
    expect(readRich(new Y.Doc().getXmlFragment("f"))).toEqual({ type: "doc", content: [{ type: "paragraph" }] });
  });
});

describe("flattenRich", () => {
  it("numbers ordered lists and levels nested ones", () => {
    const d = doc(
      { type: "orderedList", content: ["a", "b", "c"].map((t) => ({ type: "listItem", content: [para(t)] })) },
      { type: "bulletList", content: [{ type: "listItem", content: [para("p"), { type: "bulletList", content: [{ type: "listItem", content: [para("q")] }] }] }] },
    );
    const f = flattenRich(d);
    expect(f.slice(0, 3).map((p) => [p.list, p.n])).toEqual([["number", 1], ["number", 2], ["number", 3]]);
    expect(f[4]).toMatchObject({ list: "bullet", level: 1 });
    expect(f[0].runs[0]).toMatchObject({ text: "a", bold: false, size: 0, href: "" });
  });
});

describe("the editor schema", () => {
  it("adds no trailing empty paragraph of its own (it would be saved into the box)", () => {
    const ed = new Editor({ element: document.createElement("div"), extensions: RICH_EXTENSIONS, content: richFromText("one\ntwo") });
    ed.commands.selectAll(); ed.commands.toggleOrderedList();
    expect(plainOf(ed.getJSON() as never)).toBe("one\ntwo");
    ed.destroy();
  });
});
