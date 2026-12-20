import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { getTheme } from "@/lib/slide-themes";
import { DEFAULTS, type SlideElement, type SlideSnapshot } from "@/lib/slides";
import { shapePoints } from "@/lib/slide-shapes";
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
    const slide: SlideSnapshot = { id: "s", bg: "theme:bg", notes: "", layout: "blank", transition: { kind: "none", ms: 400 }, elements: [] };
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

  describe("phase 2 shapes, arrows, dashes and widths", () => {
    it("draws a plain v1 line byte for byte as before", () => {
      expect(render(el({ id: "l", type: "line", h: 0, w: 400 }))).toBe('<div style="position:absolute;left:160px;top:120px;width:400px;height:0;box-sizing:border-box;border-top:4px solid #0f172a"></div>');
    });
    it("draws polygon shapes with their points", () => {
      const html = render(el({ id: "s", type: "shape", shape: "star", fill: "#ff0000" }));
      expect(html).toContain("<polygon");
      expect(html).toContain(`points="${shapePoints("star")}"`);
      expect(html).toContain('fill="#ff0000"');
    });
    it("draws roundRect with a border radius and no polygon", () => {
      const html = render(el({ id: "s", type: "shape", shape: "roundRect", fill: "#00ff00" }));
      expect(html).toContain("border-radius:24px");
      expect(html).not.toContain("<polygon");
    });
    it("draws an unknown shape as a plain rectangle, not nothing", () => {
      expect(render(el({ id: "s", type: "shape", shape: "", fill: "#00ff00" }))).toContain("background:#00ff00");
    });
    it("rotates shapes", () => {
      expect(render(el({ id: "s", type: "shape", shape: "diamond", rot: 30 }))).toContain("rotate(30deg)");
    });
    it("adds arrowheads only where asked", () => {
      const end = render(el({ id: "l", type: "line", h: 0, arrowEnd: true }));
      expect(end.match(/data-arrow="end"/g)).toHaveLength(1);
      expect(end).not.toContain('data-arrow="start"');
      const both = render(el({ id: "l", type: "line", h: 0, arrowStart: true, arrowEnd: true }));
      expect(both).toContain('data-arrow="start"'); expect(both).toContain('data-arrow="end"');
    });
    it("dashes and widens lines and outlines", () => {
      expect(render(el({ id: "l", type: "line", h: 0, dash: true }))).toContain("border-top:4px dashed");
      expect(render(el({ id: "l", type: "line", h: 0, strokeWidth: 10 }))).toContain("border-top:10px solid");
      expect(render(el({ id: "r", type: "rect", stroke: "#000000", strokeWidth: 8 }))).toContain("border:8px solid #000000");
      expect(render(el({ id: "r", type: "rect", stroke: "#000000" }))).toContain("border:3px solid #000000");
    });
  });
});
