import type { ImportedElement } from "./slides";

/** Slide layouts: what "New slide ▸ <layout>" puts on the slide. Placeholders are ordinary text boxes with a role. */
export type LayoutId = "title" | "title-content" | "two-columns" | "section" | "title-only" | "blank";

export const LAYOUTS: { id: LayoutId; name: string }[] = [
  { id: "title", name: "Title" },
  { id: "title-content", name: "Title and content" },
  { id: "two-columns", name: "Two columns" },
  { id: "section", name: "Section header" },
  { id: "title-only", name: "Title only" },
  { id: "blank", name: "Blank" },
];

// Same as SLIDE_W × SLIDE_H in slides.ts (not imported: slides.ts imports this module). The layout
// tests check every placeholder fits that slide.
const W = 1280;
const M = 80; // side margin

const box = (role: "title" | "subtitle" | "body", x: number, y: number, w: number, h: number, fontSize: number, extra: Partial<ImportedElement> = {}): ImportedElement =>
  ({ type: "text", role, x, y, w, h, fontSize, text: "", color: "theme:text", font: "", fill: "", ...extra });

const heading = () => box("title", M, 48, W - 2 * M, 100, 48, { bold: true });

/** The placeholders a layout creates, top to bottom then left to right. Unknown layouts have none. */
export function placeholders(layout: string): ImportedElement[] {
  switch (layout) {
    case "title":
      return [box("title", 120, 220, W - 240, 140, 64, { bold: true, align: "center" }), box("subtitle", 160, 380, W - 320, 80, 32, { align: "center" })];
    case "title-content":
      return [heading(), box("body", M, 170, W - 2 * M, 500, 28)];
    case "two-columns": {
      const colW = (W - 2 * M - 40) / 2;
      return [heading(), box("body", M, 170, colW, 500, 28), box("body", M + colW + 40, 170, colW, 500, 28)];
    }
    case "section":
      return [box("title", 120, 260, W - 240, 120, 60, { bold: true }), box("subtitle", 120, 390, W - 240, 70, 28)];
    case "title-only":
      return [heading()];
    default:
      return [];
  }
}
