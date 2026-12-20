import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { LAYOUTS } from "./slide-layouts";
import { TEMPLATES } from "./slide-templates";
import { THEMES } from "./slide-themes";
import { loadDeck, readDeck, readTheme, SLIDE_H, SLIDE_W } from "./slides";

describe("slide templates", () => {
  it("offers Blank first, then five starters, in order", () => {
    expect(TEMPLATES.map((t) => t.id)).toEqual(["blank", "pitch", "project-update", "lesson", "report", "portfolio"]);
    expect(TEMPLATES[0].content()).toBeNull();
    for (const t of TEMPLATES) { expect(t.name).toBeTruthy(); expect(t.description).toBeTruthy(); }
  });

  it("every starter loads into a valid, themed deck with filled-in text", () => {
    const layouts = new Set(LAYOUTS.map((l) => l.id as string));
    for (const t of TEMPLATES.slice(1)) {
      const content = t.content()!;
      const d = new Y.Doc();
      loadDeck(d, content);
      expect(THEMES.map((x) => x.id), t.id).toContain(readTheme(d));
      expect(readTheme(d), t.id).not.toBe("classic");
      const deck = readDeck(d);
      expect(deck.length, t.id).toBeGreaterThanOrEqual(3);
      expect(deck.length, t.id).toBeLessThanOrEqual(8);
      for (const s of deck) {
        expect(layouts.has(s.layout), `${t.id} layout ${s.layout}`).toBe(true);
        for (const e of s.elements) {
          expect(e.x).toBeGreaterThanOrEqual(0); expect(e.y).toBeGreaterThanOrEqual(0);
          expect(e.x + e.w).toBeLessThanOrEqual(SLIDE_W); expect(e.y + e.h).toBeLessThanOrEqual(SLIDE_H);
          if (e.role) expect(e.text.trim(), `${t.id}: empty ${e.role}`).not.toBe("");
          expect(e.blobId).toBe("");
        }
      }
    }
  });

  it("returns a fresh copy each time", () => {
    const a = TEMPLATES[1].content()!; a.slides[0].elements[0].text = "changed";
    expect(TEMPLATES[1].content()!.slides[0].elements[0].text).not.toBe("changed");
  });
});
