import { describe, expect, it } from "vitest";
import { FONT_CHOICES, getTheme, isThemeRef, resolveColor, resolveFont, safeColour, safeFont, THEME_TOKENS, THEMES } from "./slide-themes";

/** WCAG 2 contrast ratio of two #rrggbb colours. */
function contrast(a: string, b: string): number {
  const lum = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

describe("slide themes", () => {
  it("classic matches the v1 look", () => {
    const c = getTheme("classic");
    expect(c.colors).toMatchObject({ bg: "#ffffff", text: "#0f172a", accent1: "#e2e8f0" });
    expect(c.fonts.title).toEqual({ css: "Arial, Helvetica, sans-serif", pptx: "Arial" });
    expect(c.fonts.body).toEqual({ css: "Arial, Helvetica, sans-serif", pptx: "Arial" });
  });

  it("has six themes in order, each with every token as #rrggbb", () => {
    expect(THEMES.map((t) => t.id)).toEqual(["classic", "midnight", "sunrise", "forest", "paper", "bold"]);
    for (const t of THEMES) for (const tok of THEME_TOKENS) expect(t.colors[tok], `${t.id}.${tok}`).toMatch(/^#[0-9a-f]{6}$/);
  });

  it("keeps text readable on every theme", () => {
    for (const t of THEMES) {
      expect(contrast(t.colors.text, t.colors.bg), `${t.id} text`).toBeGreaterThanOrEqual(4.5);
      expect(contrast(t.colors.muted, t.colors.bg), `${t.id} muted`).toBeGreaterThanOrEqual(3);
    }
  });

  it("falls back instead of failing on unknown themes and tokens", () => {
    const t = getTheme("midnight");
    expect(getTheme("nope").id).toBe("classic");
    expect(getTheme(undefined).id).toBe("classic");
    expect(getTheme(null).id).toBe("classic");
    expect(resolveColor("theme:accent9", t)).toBe(t.colors.text);
    expect(resolveColor("", t)).toBe("");
    expect(resolveColor("#123456", t)).toBe("#123456");
    expect(resolveColor("theme:accent2", t)).toBe(t.colors.accent2);
    expect(isThemeRef("theme:bg")).toBe(true);
    expect(isThemeRef("#ffffff")).toBe(false);
  });

  it("resolves fonts by reference, role and literal family", () => {
    const t = getTheme("sunrise");
    expect(resolveFont("", t, "title")).toEqual(t.fonts.title);
    expect(resolveFont("", t, "subtitle")).toEqual(t.fonts.body);
    expect(resolveFont("", t, "")).toEqual(t.fonts.body);
    expect(resolveFont("theme:title", t, "body")).toEqual(t.fonts.title);
    expect(resolveFont("theme:body", t, "title")).toEqual(t.fonts.body);
    expect(resolveFont("Georgia", t, "")).toEqual({ css: "Georgia, serif", pptx: "Georgia" });
    expect(resolveFont("Comic Neue", t, "")).toEqual({ css: "Comic Neue, sans-serif", pptx: "Comic Neue" });
    expect(FONT_CHOICES).toEqual(expect.arrayContaining(["Arial", "Georgia", "Verdana", "Courier New", "Inter", "Sora", "Lora", "Playfair Display", "Space Grotesk", "Source Serif 4"]));
    for (const f of FONT_CHOICES) expect(resolveFont(f, t, "").pptx).toBe(f);
  });

  it("never resolves to an inherited property (a value from an untrusted collaborator)", () => {
    const t = getTheme("forest");
    for (const k of ["constructor", "__proto__", "toString", "hasOwnProperty"]) {
      expect(resolveColor(`theme:${k}`, t)).toBe(t.colors.text);
      expect(resolveFont(k, t, "")).toEqual({ css: `${k}, sans-serif`, pptx: k });
    }
  });
});

describe("safeColour and safeFont", () => {
  it("accept only what the inspector produces", () => {
    expect(safeColour("url(https://x)")).toBe("");
    expect(safeColour("#ABC")).toBe("#ABC");
    expect(safeColour("theme:accent2")).toBe("theme:accent2");
    expect(safeColour("theme:evil", "#000")).toBe("#000");
    expect(safeFont("x;background:url(//t)")).toBe("");
    expect(safeFont("theme:body")).toBe("theme:body");
  });
});
