import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { getTheme } from "@/lib/slide-themes";
import { DEFAULTS, type SlideElement, type SlideSnapshot } from "@/lib/slides";
import { ElementView, PROMPT, SlideView } from "./slide-view";

const el = (o: Partial<SlideElement> & Pick<SlideElement, "id" | "type">): SlideElement => ({ ...DEFAULTS, text: "", ...o });
const render = (e: SlideElement, theme = "classic", prompts = false) =>
  renderToStaticMarkup(createElement(ElementView, { e, theme: getTheme(theme), prompts }));

describe("ElementView and SlideView", () => {
  it("draws a v1 deck exactly as before under the classic theme", () => {
    const text = render(el({ id: "t", type: "text", text: "Hi", color: "#0f172a" }));
    expect(text).toContain("color:#0f172a");
    expect(text).toContain("font-family:Arial, Helvetica, sans-serif");
    const rect = render(el({ id: "r", type: "rect", fill: "#e2e8f0" }));
    expect(rect).toContain("background:#e2e8f0");
    for (const html of [text, rect]) {
      expect(html).not.toContain("transform");
      expect(html).not.toContain("opacity");
    }
  });

  it("resolves theme references with the deck's theme and keeps literals", () => {
    const m = getTheme("midnight");
    expect(render(el({ id: "r", type: "rect", fill: "theme:accent1" }), "midnight")).toContain(`background:${m.colors.accent1}`);
    expect(render(el({ id: "r", type: "rect", fill: "#ff0000" }), "midnight")).toContain("background:#ff0000");
    expect(render(el({ id: "t", type: "text", text: "x", color: "theme:text", role: "title" }), "midnight")).toContain(`font-family:${m.fonts.title.css.split(",")[0]}`); // the rest is HTML-escaped (quotes)
    const slide: SlideSnapshot = { id: "s", bg: "theme:bg", notes: "", layout: "blank", elements: [] };
    expect(renderToStaticMarkup(createElement(SlideView, { slide, theme: m, scale: 0.5 }))).toContain(`background:${m.colors.bg}`);
  });

  it("rotates and fades elements", () => {
    const html = render(el({ id: "r", type: "rect", rot: 30, opacity: 0.5 }));
    expect(html).toContain("transform:rotate(30deg)");
    expect(html).toContain("transform-origin:center");
    expect(html).toContain("opacity:0.5");
  });

  it("shows an empty placeholder's prompt only when asked", () => {
    const empty = el({ id: "t", type: "text", text: "", role: "title" });
    expect(render(empty, "classic", true)).toContain(PROMPT.title);
    expect(render(empty, "classic", false)).not.toContain(PROMPT.title);
    expect(render(el({ id: "t", type: "text", text: "Real title", role: "title" }), "classic", true)).not.toContain(PROMPT.title);
    expect(PROMPT).toEqual({ title: "Click to add title", subtitle: "Click to add subtitle", body: "Click to add text" });
  });
});
