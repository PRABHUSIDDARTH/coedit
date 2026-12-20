// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import JSZip from "jszip";
import { exportPptx, parsePptx } from "./pptx";
import type { SlideSnapshot } from "./slides";

const el = (o: Partial<SlideSnapshot["elements"][number]> & { id: string; type: SlideSnapshot["elements"][number]["type"] }) =>
  ({ x: 160, y: 120, w: 400, h: 120, z: 0, fill: "", stroke: "", color: "#0f172a", fontSize: 32, bold: false, italic: false, align: "left" as const, text: "", blobId: "", rot: 0, opacity: 1, role: "" as const, font: "", ...o });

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
});
