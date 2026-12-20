// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import JSZip from "jszip";
import { exportPptx, parsePptx } from "./pptx";
import { getTheme } from "./slide-themes";
import type { SlideSnapshot } from "./slides";

const el = (o: Partial<SlideSnapshot["elements"][number]> & { id: string; type: SlideSnapshot["elements"][number]["type"] }) =>
  ({ x: 160, y: 120, w: 400, h: 120, z: 0, fill: "", stroke: "", color: "#0f172a", fontSize: 32, bold: false, italic: false, align: "left" as const, text: "", blobId: "", rot: 0, opacity: 1, role: "" as const, font: "", groupId: "", shape: "" as const, arrowStart: false, arrowEnd: false, dash: false, strokeWidth: 0, ...o });

const deck: SlideSnapshot[] = [
  { id: "a", bg: "#ffeedd", notes: "Say hello", layout: "blank", elements: [el({ id: "1", type: "text", text: "Title\nSecond line", fontSize: 40, bold: true, align: "center", color: "#ff0000", x: 100, y: 50, w: 800, h: 100 }), el({ id: "2", type: "rect", fill: "#00ff00", x: 640, y: 360, w: 320, h: 180 })] },
  { id: "b", bg: "#ffffff", notes: "", layout: "blank", elements: [el({ id: "3", type: "ellipse", fill: "#0000ff" }), el({ id: "4", type: "line", stroke: "#111111", h: 0, w: 300 })] },
];

describe("pptx round trip", () => {
  it("keeps slide count, text, notes, colours and positions", async () => {
    const blob = await exportPptx(deck, "Deck");
    const { content, dropped } = await parsePptx(new File([blob], "d.pptx"));
    expect(dropped).toEqual([]);
    expect(content.slides).toHaveLength(2);
    const s1 = content.slides[0];
    expect(s1.bg).toBe("#ffeedd");
    expect(s1.notes).toBe("Say hello");
    const t = s1.elements.find((e) => e.type === "text")!;
    expect(t.text).toBe("Title\nSecond line");
    expect(t).toMatchObject({ bold: true, align: "center", color: "#ff0000" });
    expect(Math.abs(t.x! - 100)).toBeLessThan(2); expect(Math.abs(t.w! - 800)).toBeLessThan(2);
    expect(Math.abs(t.fontSize! - 40)).toBeLessThanOrEqual(1);
    const r = s1.elements.find((e) => e.type === "rect")!;
    expect(r.fill).toBe("#00ff00"); expect(Math.abs(r.y! - 360)).toBeLessThan(2);
    expect(content.slides[1].elements.map((e) => e.type).sort()).toEqual(["ellipse", "line"]);
  });
  it("rejects files that are not presentations", async () => {
    await expect(parsePptx(new File(["nope"], "x.pptx"))).rejects.toThrow(/not a valid/);
    const zip = new JSZip(); zip.file("hello.txt", "x");
    await expect(parsePptx(new File([await zip.generateAsync({ type: "blob" })], "x.pptx"))).rejects.toThrow(/not a PowerPoint/);
  });

  it("writes theme references as the theme's literal colours and fonts", async () => {
    const sunrise = getTheme("sunrise");
    const themed: SlideSnapshot[] = [{ id: "t", bg: "theme:bg", notes: "", layout: "blank", elements: [
      el({ id: "r", type: "rect", fill: "theme:accent2", x: 100, y: 100, w: 200, h: 100 }),
      el({ id: "x", type: "text", text: "Hello", color: "theme:text", font: "theme:title", x: 100, y: 300, w: 600, h: 100 }),
    ] }];
    const blob = await exportPptx(themed, "Deck", undefined, "sunrise");
    const { content } = await parsePptx(new File([blob], "d.pptx"));
    expect(content.slides[0].bg).toBe(sunrise.colors.bg);
    expect(content.slides[0].elements.find((e) => e.type === "rect")!.fill).toBe(sunrise.colors.accent2);
    expect(content.slides[0].elements.find((e) => e.type === "text")!.color).toBe(sunrise.colors.text);
    const xml = await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
    expect(xml).toContain('typeface="Playfair Display"');
  });

  it("round-trips rotation", async () => {
    const blob = await exportPptx([{ id: "s", bg: "#ffffff", notes: "", layout: "blank", elements: [el({ id: "r", type: "rect", fill: "#00ff00", rot: 30 })] }], "Deck");
    const { content } = await parsePptx(new File([blob], "d.pptx"));
    expect(Math.abs(content.slides[0].elements[0].rot! - 30)).toBeLessThan(0.5);
  });

  it("writes opacity as fill alpha", async () => {
    const blob = await exportPptx([{ id: "s", bg: "#ffffff", notes: "", layout: "blank", elements: [el({ id: "r", type: "rect", fill: "#00ff00", opacity: 0.4 })] }], "Deck");
    const xml = await (await JSZip.loadAsync(blob)).file("ppt/slides/slide1.xml")!.async("string");
    expect(xml).toContain('<a:alpha val="40000"/>');
  });

  it("skips empty placeholders", async () => {
    const blob = await exportPptx([{ id: "s", bg: "#ffffff", notes: "", layout: "title", elements: [el({ id: "p", type: "text", text: "", role: "title" })] }], "Deck");
    const { content } = await parsePptx(new File([blob], "d.pptx"));
    expect(content.slides[0].elements).toEqual([]);
  });

  it("exports a deck whose colours or font name an inherited property", async () => {
    const odd: SlideSnapshot[] = [{ id: "s", bg: "theme:__proto__", notes: "", layout: "blank", elements: [
      el({ id: "r", type: "rect", fill: "theme:constructor" }), el({ id: "t", type: "text", text: "x", font: "constructor" }),
    ] }];
    await expect(exportPptx(odd, "Deck")).resolves.toBeInstanceOf(Blob);
  });
});
