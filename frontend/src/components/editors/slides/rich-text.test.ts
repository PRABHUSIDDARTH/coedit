import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { sanitiseRich, type RichDoc, type RichNode } from "@/lib/slide-rich";
import { getTheme } from "@/lib/slide-themes";
import { DEFAULTS, type SlideElement } from "@/lib/slides";
import { ElementView } from "./slide-view";

const p = (text: string, marks?: RichNode["marks"], attrs?: Record<string, unknown>): RichNode =>
  ({ type: "paragraph", ...(attrs ? { attrs } : {}), content: text ? [{ type: "text", text, ...(marks ? { marks } : {}) }] : [] });
const box = (rich: RichDoc | null, o: Partial<SlideElement> = {}): SlideElement => ({ ...DEFAULTS, id: "t", type: "text", text: "", rich, ...o });
const doc = (...content: RichNode[]) => ({ type: "doc", content }) as RichDoc;
const render = (e: SlideElement, theme = "classic", prompts = false) => renderToStaticMarkup(createElement(ElementView, { e, theme: getTheme(theme), prompts }));

describe("rich text drawing", () => {
  it("draws character marks", () => {
    const html = render(box(doc(p("Hi", [{ type: "bold" }, { type: "underline" }, { type: "strike" }, { type: "textStyle", attrs: { color: "#ff0000", fontSize: "48px" } }, { type: "highlight", attrs: { color: "#ffff00" } }]))));
    expect(html).toContain("font-weight:700");
    expect(html).toContain("text-decoration:underline line-through");
    expect(html).toContain("color:#ff0000");
    expect(html).toContain("font-size:48px");
    expect(html).toContain("background-color:#ffff00");
  });
  it("a palette colour follows the theme, a hand-picked one does not", () => {
    const d = doc(p("a", [{ type: "textStyle", attrs: { color: "theme:accent2" } }]), p("b", [{ type: "textStyle", attrs: { color: "#123456" } }]));
    const classic = render(box(d), "classic"), midnight = render(box(d), "midnight");
    expect(classic).toContain(`color:${getTheme("classic").colors.accent2}`);
    expect(midnight).toContain(`color:${getTheme("midnight").colors.accent2}`);
    expect(classic).toContain("color:#123456");
    expect(midnight).toContain("color:#123456");
  });
  it("links open safely and unsafe ones are plain text", () => {
    const ok = render(box(doc(p("go", [{ type: "link", attrs: { href: "https://a.b/c" } }]))));
    expect(ok).toContain('href="https://a.b/c"');
    expect(ok).toContain('rel="noopener noreferrer"');
    expect(ok).toContain('target="_blank"');
    const bad = render(box({ type: "doc", content: [p("go", [{ type: "link", attrs: { href: "javascript:alert(1)" } }])] }));
    expect(bad).not.toContain("<a");
    expect(bad).not.toContain("javascript:");
  });
  it("draws lists, nesting, indent and paragraph alignment", () => {
    const html = render(box(doc(
      { type: "orderedList", content: [{ type: "listItem", content: [p("one")] }, { type: "listItem", content: [p("two"), { type: "bulletList", content: [{ type: "listItem", content: [p("sub")] }] }] }] },
      p("indented", undefined, { indent: 2 }),
      p("mid", undefined, { textAlign: "center" }),
    ), { align: "right" }));
    expect(html.match(/<li/g)).toHaveLength(3);
    expect(html).toContain("<ol");
    expect(html).toContain("<ul");
    expect(html).toContain("padding-left:80px");
    expect(html).toMatch(/text-align:center[^>]*><span[^>]*>mid/);
  });
  it("leaves a v1 box alone, and shows the prompt for an empty rich placeholder", () => {
    expect(render(box(null, { text: "Plain" }))).toContain("Plain");
    const empty = box(doc(p("")), { role: "title" });
    expect(render(empty, "classic", true)).toContain("Click to add title");
    expect(render(empty, "classic", false)).not.toContain("Click to add title");
  });
  it("stays bounded for a huge doc", () => {
    const html = render(box(sanitiseRich(doc(...Array.from({ length: 6000 }, () => p("a"))))));
    expect(html.match(/<p/g)!.length).toBeLessThanOrEqual(5000);
  });
});
