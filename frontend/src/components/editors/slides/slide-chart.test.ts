import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { DEFAULT_CHART } from "@/lib/chart";
import { getTheme } from "@/lib/slide-themes";
import { addChart, ensureDeck, readDeck, slideIds } from "@/lib/slides";
import { serializeElements, parseClipboard, pasteElements } from "@/lib/slide-clipboard";
import { SlideView } from "./slide-view";

const theme = getTheme("classic");
const deck = () => { const d = new Y.Doc(); ensureDeck(d); const s = slideIds(d)[0]; return { d, s }; };

describe("chart elements in SlideView", () => {
  it("draws an svg chart at the element's box, in full size and in a thumbnail", () => {
    const { d, s } = deck(); addChart(d, s);
    const slide = readDeck(d)[0];
    for (const scale of [1, 0.11]) {
      const out = renderToString(createElement(SlideView, { slide, theme, scale }));
      expect(out).toContain('role="img"'); expect(out).toContain('width="640"'); expect(out).toContain('height="400"');
      expect(out).toContain("Q1");
    }
  });
  it("draws an empty box for a chart whose data is unreadable", () => {
    const { d, s } = deck(); addChart(d, s); const slide = readDeck(d)[0];
    slide.elements[0] = { ...slide.elements[0], chart: null };
    const out = renderToString(createElement(SlideView, { slide, theme, scale: 1 }));
    expect(out).not.toContain("<svg");
  });
});

describe("chart elements on the clipboard", () => {
  it("copy and paste keep the chart and its source", () => {
    const { d, s } = deck();
    const src = { fileId: "f1", range: "A1:C4", header: true, seriesIn: "cols" as const, at: "2026-12-20T10:00:00.000Z" };
    addChart(d, s, { ...DEFAULT_CHART, kind: "line", title: "Sales" }, src);
    const payload = parseClipboard(serializeElements(readDeck(d)[0].elements).json)!;
    const other = new Y.Doc(); ensureDeck(other); const t = slideIds(other)[0];
    expect(pasteElements(other, t, payload).ids).toHaveLength(1);
    expect(readDeck(other)[0].elements[0]).toMatchObject({ type: "chart", chart: { kind: "line", title: "Sales" }, source: src });
  });
  it("drops a chart element whose spec is unreadable, and keeps the others", () => {
    const raw = JSON.stringify({ version: 1, elements: [{ type: "chart", x: 0, y: 0, w: 100, h: 100, chart: { kind: "radar" } }, { type: "rect", x: 0, y: 0, w: 10, h: 10 }] });
    expect(parseClipboard(raw)!.elements.map((e) => e.type)).toEqual(["rect"]);
  });
});
