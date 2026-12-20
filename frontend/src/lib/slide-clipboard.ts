import * as Y from "yjs";
import { isShapeKind } from "./slide-shapes";
import { FONT_CHOICES, THEME_TOKENS } from "./slide-themes";
import {
  addElement, CASCADE_STEP, clampRect, DEFAULTS, editDeck, MAX_ELEMENTS, normaliseRotation, type ElementType, type ImportedElement, type SlideElement,
} from "./slides";

export const CLIPBOARD_MIME = "application/x-coedit-slides+json";
/** Pasted elements keep nothing but content: ids and z are assigned on paste; `groupId` values are only labels. */
export interface ClipboardPayload { version: 1; elements: ImportedElement[] }

const MAX_RAW = 5 * 1024 * 1024;
const MAX_STRING = 20_000;
const TYPES: ElementType[] = ["text", "rect", "ellipse", "line", "image", "shape"];

export function serializeElements(elements: SlideElement[]): { json: string; text: string } {
  const sorted = [...elements].sort((a, b) => a.z - b.z);
  const payload: ClipboardPayload = {
    version: 1,
    elements: sorted.map((e) => { const { id: _id, z: _z, ...rest } = e; void _id; void _z; return rest; }),
  };
  return { json: JSON.stringify(payload), text: sorted.filter((e) => e.type === "text").map((e) => e.text).join("\n") };
}

/** Only values the inspector can produce: nothing a browser would fetch or interpret (`url(...)`) ends up in the shared deck. */
const colour = (v: unknown, d = "") =>
  typeof v === "string" && (/^#([0-9a-f]{3}|[0-9a-f]{6})$/i.test(v) || (v.startsWith("theme:") && (THEME_TOKENS as string[]).includes(v.slice(6)))) ? v : d;
const font = (v: unknown) => (v === "theme:title" || v === "theme:body" || (typeof v === "string" && FONT_CHOICES.includes(v)) ? (v as string) : "");
const fin = (v: unknown, d: number) => (typeof v === "number" && Number.isFinite(v) ? v : d);
const s = (v: unknown, d = "") => (typeof v === "string" ? v.slice(0, MAX_STRING) : d);

function cleanElement(raw: unknown): ImportedElement | null {
  if (typeof raw !== "object" || raw === null) return null;
  const o = raw as Record<string, unknown>;
  if (!TYPES.includes(o.type as ElementType)) return null;
  const box = clampRect({ x: fin(o.x, DEFAULTS.x), y: fin(o.y, DEFAULTS.y), w: fin(o.w, DEFAULTS.w), h: fin(o.h, DEFAULTS.h) });
  return {
    type: o.type as ElementType, ...box,
    fill: colour(o.fill), stroke: colour(o.stroke), color: colour(o.color, DEFAULTS.color), font: font(o.font), text: s(o.text), blobId: s(o.blobId), groupId: s(o.groupId),
    fontSize: Math.min(200, Math.max(8, fin(o.fontSize, DEFAULTS.fontSize))),
    bold: o.bold === true, italic: o.italic === true, dash: o.dash === true, arrowStart: o.arrowStart === true, arrowEnd: o.arrowEnd === true,
    align: o.align === "center" || o.align === "right" ? o.align : "left",
    rot: normaliseRotation(o.rot),
    opacity: Math.min(1, Math.max(0, fin(o.opacity, 1))),
    role: o.role === "title" || o.role === "subtitle" || o.role === "body" ? o.role : "",
    shape: isShapeKind(o.shape) ? o.shape : "",
    strokeWidth: Math.min(40, Math.max(0, fin(o.strokeWidth, 0))),
  };
}

/** Parse what another client (or a stale one) put on the clipboard. Never throws; null unless it is a usable version-1 payload. */
export function parseClipboard(raw: string): ClipboardPayload | null {
  if (typeof raw !== "string" || raw.length === 0 || raw.length > MAX_RAW) return null;
  let data: unknown;
  try { data = JSON.parse(raw); } catch { return null; }
  if (typeof data !== "object" || data === null) return null;
  const p = data as { version?: unknown; elements?: unknown };
  if (p.version !== 1 || !Array.isArray(p.elements) || p.elements.length === 0 || p.elements.length > MAX_ELEMENTS) return null;
  const elements = p.elements.map(cleanElement).filter((e): e is ImportedElement => e !== null);
  return elements.length ? { version: 1, elements } : null;
}

/** Add the payload's elements above the slide's existing ones as one undo step; stops at the element limit. */
export function pasteElements(doc: Y.Doc, slideId: string, payload: ClipboardPayload, offset = CASCADE_STEP): { ids: string[]; dropped: number } {
  const uses = new Map<string, number>();
  for (const e of payload.elements) if (e.groupId) uses.set(e.groupId, (uses.get(e.groupId) ?? 0) + 1);
  const fresh = new Map<string, string>();
  const ids: string[] = [];
  editDeck(doc, () => {
    for (const e of payload.elements) {
      const label = e.groupId ?? "";
      if (label && uses.get(label)! > 1 && !fresh.has(label)) fresh.set(label, crypto.randomUUID());
      const groupId = label && uses.get(label)! > 1 ? fresh.get(label)! : "";
      const id = addElement(doc, slideId, e.type, { ...e, groupId, x: (e.x ?? DEFAULTS.x) + offset, y: (e.y ?? DEFAULTS.y) + offset });
      if (id) ids.push(id);
    }
  });
  return { ids, dropped: payload.elements.length - ids.length };
}
