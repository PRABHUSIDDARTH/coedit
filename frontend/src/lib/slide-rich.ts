import { Extension, getSchema, type Extensions } from "@tiptap/core";
import Highlight from "@tiptap/extension-highlight";
import TextAlign from "@tiptap/extension-text-align";
import { FontSize, TextStyle } from "@tiptap/extension-text-style";
import StarterKit from "@tiptap/starter-kit";
import { prosemirrorJSONToYXmlFragment, yXmlFragmentToProsemirrorJSON } from "@tiptap/y-tiptap";
import type * as Y from "yjs";
import { cssColour, safeColour } from "./slide-themes";

/** A ProseMirror JSON node. Anything that did not come from our own editor goes through `sanitiseRich` first. */
export interface RichNode { type: string; attrs?: Record<string, unknown>; content?: RichNode[]; text?: string; marks?: { type: string; attrs?: Record<string, unknown> }[] }
export type RichDoc = { type: "doc"; content: RichNode[] };

/** `listDepth` counts nested lists (a list inside a list item is one deeper); the rest bound what one box may hold. */
export const RICH_LIMITS = { listDepth: 4, nodes: 5000, chars: 100_000, sizeMin: 8, sizeMax: 400, indentMax: 6 } as const;
export const INDENT_PX = 40;

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    indent: { indent: () => ReturnType; outdent: () => ReturnType };
  }
}

/** Paragraph indent for plain paragraphs; inside a list the same commands (and Tab, Shift+Tab) nest and lift the item. */
const Indent = Extension.create({
  name: "indent",
  addGlobalAttributes() {
    return [{ types: ["paragraph"], attributes: { indent: { default: 0, parseHTML: (el) => Number(el.getAttribute("data-indent")) || 0, renderHTML: (a) => (a.indent ? { "data-indent": a.indent, style: `margin-left:${a.indent * INDENT_PX}px` } : {}) } } }];
  },
  addCommands() {
    const step = (delta: 1 | -1) => () => ({ editor, tr, state, commands }: { editor: { isActive: (n: string) => boolean }; tr: import("@tiptap/pm/state").Transaction; state: import("@tiptap/pm/state").EditorState; commands: { sinkListItem: (t: string) => boolean; liftListItem: (t: string) => boolean } }) => {
      if (editor.isActive("listItem")) return delta > 0 ? commands.sinkListItem("listItem") : commands.liftListItem("listItem");
      let changed = false;
      state.doc.nodesBetween(state.selection.from, state.selection.to, (n, pos) => {
        if (n.type.name !== "paragraph") return true;
        const cur = Number(n.attrs.indent) || 0, next = Math.min(RICH_LIMITS.indentMax, Math.max(0, cur + delta));
        if (next !== cur) { tr.setNodeMarkup(pos, undefined, { ...n.attrs, indent: next }); changed = true; }
        return false;
      });
      return changed;
    };
    return { indent: step(1), outdent: step(-1) };
  },
  addKeyboardShortcuts() {
    return { Tab: () => { this.editor.commands.indent(); return true; }, "Shift-Tab": () => { this.editor.commands.outdent(); return true; } };
  },
});

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    runColor: { setColor: (color: string) => ReturnType; unsetColor: () => ReturnType };
  }
}

/** Text colour as a textStyle attribute, like TipTap's Color, but a `theme:` token is drawn through a CSS variable so the editing box matches the stage. */
const RunColor = Extension.create({
  name: "runColor",
  addGlobalAttributes() {
    return [{ types: ["textStyle"], attributes: { color: { default: null, parseHTML: (el) => safeColour(el.style.color) || null, renderHTML: (a) => (a.color ? { style: `color: ${cssColour(String(a.color))}` } : {}) } } }];
  },
  addCommands() {
    return {
      setColor: (color) => ({ chain }) => chain().setMark("textStyle", { color }).run(),
      unsetColor: () => ({ chain }) => chain().setMark("textStyle", { color: null }).removeEmptyTextStyle().run(),
    };
  },
});

const RunHighlight = Highlight.extend({
  addAttributes() {
    return { color: { default: null, parseHTML: (el) => el.getAttribute("data-color"), renderHTML: (a) => (a.color ? { "data-color": a.color, style: `background-color: ${cssColour(String(a.color))}; color: inherit` } : {}) } };
  },
});

export const RICH_EXTENSIONS: Extensions = [
  // History comes from Yjs (Collaboration). Slides have no headings, quotes or code.
  StarterKit.configure({ undoRedo: false, heading: false, blockquote: false, codeBlock: false, code: false, horizontalRule: false, trailingNode: false, link: { openOnClick: false, autolink: false, linkOnPaste: false, protocols: ["mailto"] } }),
  TextStyle, RunColor, FontSize, RunHighlight.configure({ multicolor: true }),
  TextAlign.configure({ types: ["paragraph"], defaultAlignment: null }),
  Indent,
];

let schema: ReturnType<typeof getSchema> | null = null;
const getRichSchema = () => (schema ??= getSchema(RICH_EXTENSIONS));

const EMPTY: RichDoc = { type: "doc", content: [{ type: "paragraph" }] };
const ALIGNS = ["left", "center", "right"];
const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

function safeHref(v: unknown): string {
  if (typeof v !== "string" || v.length > 2000) return "";
  try { const u = new URL(v); return ["http:", "https:", "mailto:"].includes(u.protocol) ? v : ""; } catch { return ""; }
}

function cleanMarks(raw: unknown): RichNode["marks"] {
  if (!Array.isArray(raw)) return undefined;
  const out: NonNullable<RichNode["marks"]> = []; const seen = new Set<string>();
  for (const m of raw) {
    if (!isObj(m) || typeof m.type !== "string" || seen.has(m.type)) continue;
    const a = isObj(m.attrs) ? m.attrs : {};
    if (["bold", "italic", "underline", "strike"].includes(m.type)) out.push({ type: m.type });
    else if (m.type === "link") { const href = safeHref(a.href); if (href) out.push({ type: "link", attrs: { href } }); }
    else if (m.type === "highlight") { const color = safeColour(a.color); if (color) out.push({ type: "highlight", attrs: { color } }); }
    else if (m.type === "textStyle") {
      const attrs: Record<string, unknown> = {};
      const color = safeColour(a.color); if (color) attrs.color = color;
      const px = typeof a.fontSize === "string" ? /^(\d+(?:\.\d+)?)px$/.exec(a.fontSize) : null;
      if (px) attrs.fontSize = `${Math.min(RICH_LIMITS.sizeMax, Math.max(RICH_LIMITS.sizeMin, Math.round(Number(px[1]))))}px`;
      if (Object.keys(attrs).length) out.push({ type: "textStyle", attrs });
    } else continue;
    seen.add(m.type);
  }
  return out.length ? out : undefined;
}

/** Allowlist walk: known nodes and marks, checked attributes, bounded size. Never throws; returns null for something that is not a doc. */
export function sanitiseRich(v: unknown): RichDoc | null {
  if (!isObj(v) || v.type !== "doc" || !Array.isArray(v.content)) return null;
  const budget = { nodes: RICH_LIMITS.nodes, chars: RICH_LIMITS.chars };
  const take = () => budget.nodes-- > 0;

  const inline = (raw: unknown[]): RichNode[] => {
    const out: RichNode[] = [];
    for (const n of raw) {
      if (!isObj(n) || budget.nodes <= 0 || budget.chars <= 0) break;
      if (n.type === "hardBreak") { if (take()) out.push({ type: "hardBreak" }); }
      else if (n.type === "text" && typeof n.text === "string" && n.text) {
        if (!take()) break;
        const text = n.text.slice(0, budget.chars); budget.chars -= text.length;
        const marks = cleanMarks(n.marks);
        out.push({ type: "text", text, ...(marks ? { marks } : {}) });
      }
    }
    return out;
  };
  const paragraph = (n: Record<string, unknown>): RichNode | null => {
    if (!take()) return null;
    const a = isObj(n.attrs) ? n.attrs : {}; const attrs: Record<string, unknown> = {};
    if (typeof a.textAlign === "string" && ALIGNS.includes(a.textAlign)) attrs.textAlign = a.textAlign;
    if (typeof a.indent === "number" && Number.isFinite(a.indent) && a.indent > 0) attrs.indent = Math.min(RICH_LIMITS.indentMax, Math.floor(a.indent));
    const content = Array.isArray(n.content) ? inline(n.content) : [];
    return { type: "paragraph", ...(Object.keys(attrs).length ? { attrs } : {}), ...(content.length ? { content } : {}) };
  };
  const list = (n: Record<string, unknown>, depth: number): RichNode | null => {
    if (depth > RICH_LIMITS.listDepth || !Array.isArray(n.content) || !take()) return null;
    const items: RichNode[] = [];
    for (const it of n.content) {
      if (!isObj(it) || it.type !== "listItem" || !Array.isArray(it.content) || !take()) continue;
      const kids = blocks(it.content, depth + 1, true);
      if (kids[0]?.type !== "paragraph") kids.unshift({ type: "paragraph" }); // a list item starts with a paragraph
      items.push({ type: "listItem", content: kids });
    }
    if (!items.length) return null;
    const start = isObj(n.attrs) && typeof n.attrs.start === "number" && Number.isInteger(n.attrs.start) && n.attrs.start >= 1 && n.attrs.start <= 9999 ? n.attrs.start : 1;
    return { type: n.type as string, ...(n.type === "orderedList" && start !== 1 ? { attrs: { start } } : {}), content: items };
  };
  const blocks = (raw: unknown[], depth: number, inItem = false): RichNode[] => {
    const out: RichNode[] = [];
    for (const n of raw) {
      if (!isObj(n) || budget.nodes <= 0) break;
      const r = n.type === "paragraph" ? paragraph(n) : n.type === "bulletList" || n.type === "orderedList" ? list(n, inItem ? depth : depth + 1) : null;
      if (r) out.push(r);
    }
    return out;
  };

  const content = blocks(v.content, 0);
  return { type: "doc", content: content.length ? content : [{ type: "paragraph" }] };
}

export function richFromText(text: string): RichDoc {
  return { type: "doc", content: text.split("\n").map((line) => (line ? { type: "paragraph", content: [{ type: "text", text: line }] } : { type: "paragraph" })) };
}

/** Paragraphs and list items joined by newlines. */
export function plainOf(doc: RichDoc): string {
  const lines: string[] = [];
  const text = (n: RichNode): string => (n.type === "text" ? (n.text ?? "") : n.type === "hardBreak" ? "\n" : (n.content ?? []).map(text).join(""));
  const walk = (n: RichNode) => {
    if (n.type === "paragraph") lines.push(text(n));
    else (n.content ?? []).forEach(walk);
  };
  doc.content.forEach(walk);
  return lines.join("\n");
}

export function readRich(frag: Y.XmlFragment): RichDoc {
  try {
    const d = sanitiseRich(yXmlFragmentToProsemirrorJSON(frag));
    return d && d.content.length ? d : EMPTY;
  } catch { return EMPTY; }
}

/** Replace the fragment's content. The fragment must already be part of a Y.Doc. */
export function writeRich(frag: Y.XmlFragment, doc: RichDoc): void {
  if (frag.length) frag.delete(0, frag.length);
  prosemirrorJSONToYXmlFragment(getRichSchema(), sanitiseRich(doc) ?? EMPTY, frag);
}

export interface Run { text: string; bold: boolean; italic: boolean; underline: boolean; strike: boolean; color: string; highlight: string; size: number; href: string }
export interface Para { runs: Run[]; align: "left" | "center" | "right" | ""; list: "" | "bullet" | "number"; level: number; indent: number; n: number }

function runsOf(p: RichNode): Run[] {
  return (p.content ?? []).flatMap((n): Run[] => {
    const base: Run = { text: "", bold: false, italic: false, underline: false, strike: false, color: "", highlight: "", size: 0, href: "" };
    if (n.type === "hardBreak") return [{ ...base, text: "\n" }];
    if (n.type !== "text") return [];
    const run = { ...base, text: n.text ?? "" };
    for (const m of n.marks ?? []) {
      const a = m.attrs ?? {};
      if (m.type === "bold" || m.type === "italic" || m.type === "underline" || m.type === "strike") run[m.type] = true;
      else if (m.type === "link") run.href = safeHref(a.href);
      else if (m.type === "highlight") run.highlight = safeColour(a.color);
      else if (m.type === "textStyle") {
        run.color = safeColour(a.color);
        const px = typeof a.fontSize === "string" ? /^(\d+(?:\.\d+)?)px$/.exec(a.fontSize) : null;
        run.size = px ? Math.min(RICH_LIMITS.sizeMax, Math.max(RICH_LIMITS.sizeMin, Math.round(Number(px[1])))) : 0;
      }
    }
    return [run];
  });
}

/** One entry per paragraph or list item, in reading order, for the renderer and the .pptx exporter. */
export function flattenRich(doc: RichDoc): Para[] {
  const out: Para[] = [];
  const para = (p: RichNode, list: Para["list"], level: number, n: number): Para => {
    const a = p.attrs ?? {};
    return {
      runs: runsOf(p), list, level, n, indent: list ? 0 : typeof a.indent === "number" ? a.indent : 0,
      align: typeof a.textAlign === "string" && ALIGNS.includes(a.textAlign) ? (a.textAlign as Para["align"]) : "",
    };
  };
  const walkList = (l: RichNode, level: number) => {
    const kind = l.type === "orderedList" ? "number" : "bullet";
    let n = typeof l.attrs?.start === "number" ? l.attrs.start : 1;
    for (const item of l.content ?? []) {
      let first = true;
      for (const c of item.content ?? []) {
        if (c.type === "paragraph") { out.push(para(c, kind, level, n)); first = false; }
        else if (c.type === "bulletList" || c.type === "orderedList") walkList(c, level + 1);
      }
      if (first) out.push(para({ type: "paragraph" }, kind, level, n));
      n++;
    }
  };
  for (const n of doc.content) {
    if (n.type === "paragraph") out.push(para(n, "", 0, 0));
    else if (n.type === "bulletList" || n.type === "orderedList") walkList(n, 0);
  }
  return out;
}
