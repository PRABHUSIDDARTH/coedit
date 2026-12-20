/**
 * Slide themes (docs/superpowers/specs/2026-12-20-slides-v2-design.md). Themes live in code; a deck
 * stores only `meta.theme`. Element colours may be "theme:<token>" and fonts "theme:title" or
 * "theme:body"; they are resolved here at render and export time, so switching a theme writes one key.
 */

export type ThemeToken = "bg" | "text" | "muted" | "accent1" | "accent2" | "accent3" | "accent4" | "accent5" | "accent6";
export const THEME_TOKENS: ThemeToken[] = ["bg", "text", "muted", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6"];

/** `css` is a font-family value; `pptx` the face name written to PowerPoint (which substitutes a missing font). */
export interface FontSpec { css: string; pptx: string }
export interface SlideTheme { id: string; name: string; colors: Record<ThemeToken, string>; fonts: { title: FontSpec; body: FontSpec } }

// Theme fonts first use the CSS variables set by next/font (components/editors/slides/fonts.ts;
// Inter and Sora come from the app layout), then the plain family name, then a generic fallback.
const FAMILIES: Record<string, string> = {
  Arial: "Arial, Helvetica, sans-serif",
  Georgia: "Georgia, serif",
  Verdana: "Verdana, Geneva, sans-serif",
  "Courier New": "'Courier New', Courier, monospace",
  Inter: "var(--font-inter), Inter, Arial, sans-serif",
  Sora: "var(--font-sora), Sora, Arial, sans-serif",
  Lora: "var(--font-lora), Lora, Georgia, serif",
  "Playfair Display": "var(--font-playfair), 'Playfair Display', Georgia, serif",
  "Space Grotesk": "var(--font-space-grotesk), 'Space Grotesk', Arial, sans-serif",
  "Source Serif 4": "var(--font-source-serif), 'Source Serif 4', Georgia, serif",
};
/** Families offered in the font picker. */
export const FONT_CHOICES = Object.keys(FAMILIES);

// Own properties only: a value from another client could name "constructor" or "__proto__".
const font = (name: string): FontSpec => ({ css: Object.hasOwn(FAMILIES, name) ? FAMILIES[name] : `${name}, sans-serif`, pptx: name });

export const THEMES: SlideTheme[] = [
  {
    id: "classic", name: "Classic",
    colors: { bg: "#ffffff", text: "#0f172a", muted: "#64748b", accent1: "#e2e8f0", accent2: "#3b82f6", accent3: "#10b981", accent4: "#f59e0b", accent5: "#ef4444", accent6: "#8b5cf6" },
    fonts: { title: font("Arial"), body: font("Arial") },
  },
  {
    id: "midnight", name: "Midnight",
    colors: { bg: "#0b1120", text: "#e2e8f0", muted: "#94a3b8", accent1: "#1e293b", accent2: "#38bdf8", accent3: "#a78bfa", accent4: "#f472b6", accent5: "#34d399", accent6: "#fbbf24" },
    fonts: { title: font("Space Grotesk"), body: font("Inter") },
  },
  {
    id: "sunrise", name: "Sunrise",
    colors: { bg: "#fff7ed", text: "#431407", muted: "#9a3412", accent1: "#fed7aa", accent2: "#ea580c", accent3: "#db2777", accent4: "#f59e0b", accent5: "#7c2d12", accent6: "#be123c" },
    fonts: { title: font("Playfair Display"), body: font("Source Serif 4") },
  },
  {
    id: "forest", name: "Forest",
    colors: { bg: "#f0fdf4", text: "#14532d", muted: "#4d7c5a", accent1: "#bbf7d0", accent2: "#16a34a", accent3: "#0d9488", accent4: "#65a30d", accent5: "#a16207", accent6: "#166534" },
    fonts: { title: font("Lora"), body: font("Inter") },
  },
  {
    id: "paper", name: "Paper",
    colors: { bg: "#faf8f3", text: "#1c1917", muted: "#78716c", accent1: "#e7e5e4", accent2: "#57534e", accent3: "#b45309", accent4: "#0f766e", accent5: "#9f1239", accent6: "#1d4ed8" },
    fonts: { title: font("Source Serif 4"), body: font("Source Serif 4") },
  },
  {
    id: "bold", name: "Bold",
    colors: { bg: "#111111", text: "#ffffff", muted: "#a3a3a3", accent1: "#facc15", accent2: "#ef4444", accent3: "#3b82f6", accent4: "#22c55e", accent5: "#f97316", accent6: "#ec4899" },
    fonts: { title: font("Sora"), body: font("Inter") },
  },
];

export const DEFAULT_THEME = "classic";

/** Unknown or missing ids (an older deck, or one a newer client wrote) fall back to classic. */
export function getTheme(id: string | undefined | null): SlideTheme {
  return THEMES.find((t) => t.id === id) ?? THEMES[0];
}

export function isThemeRef(value: string): boolean {
  return value.startsWith("theme:");
}

/** "" stays "" (no colour); a literal stays as it is; an unknown token gives the theme's text colour. */
export function resolveColor(value: string, theme: SlideTheme): string {
  if (!isThemeRef(value)) return value;
  const token = value.slice(6);
  return Object.hasOwn(theme.colors, token) ? theme.colors[token as ThemeToken] : theme.colors.text;
}

/** "" follows the element's role (titles get the title font); "theme:title"/"theme:body" pick one; anything else is a family. */
export function resolveFont(value: string, theme: SlideTheme, role: "" | "title" | "subtitle" | "body"): FontSpec {
  if (value === "theme:title" || (value === "" && role === "title")) return theme.fonts.title;
  if (value === "" || value === "theme:body" || isThemeRef(value)) return theme.fonts.body;
  return font(value);
}

/** Only values the inspector can produce: nothing a browser would fetch or interpret (`url(...)`) ends up in the shared deck. */
export function safeColour(v: unknown, fallback = ""): string {
  return typeof v === "string" && (/^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(v) || (v.startsWith("theme:") && (THEME_TOKENS as string[]).includes(v.slice(6)))) ? v : fallback;
}
export function safeFont(v: unknown): string {
  return v === "theme:title" || v === "theme:body" || (typeof v === "string" && FONT_CHOICES.includes(v)) ? v : "";
}

/** CSS for a colour stored in a deck: a `theme:` token becomes a variable (see `themeVars`), a hex stays. Used where a library writes the style itself. */
export function cssColour(v: string): string {
  return v.startsWith("theme:") && (THEME_TOKENS as string[]).includes(v.slice(6)) ? `var(--slide-${v.slice(6)})` : safeColour(v);
}
/** The variables `cssColour` refers to, for the element that holds an editor. */
export function themeVars(theme: SlideTheme): Record<string, string> {
  return Object.fromEntries(THEME_TOKENS.map((t) => [`--slide-${t}`, theme.colors[t]]));
}
