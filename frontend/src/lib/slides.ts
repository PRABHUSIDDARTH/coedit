import * as Y from "yjs";
import { plainOf, readRich, richFromText, sanitiseRich, writeRich, type RichDoc } from "./slide-rich";
import { placeholders } from "./slide-layouts";
import { DEFAULT_THEME } from "./slide-themes";
import type { Rect } from "./slide-arrange";
import { isShapeKind, type ShapeKind } from "./slide-shapes";

/** Slide canvas size in design pixels; the stage scales it to fit. */
export const SLIDE_W = 1280;
export const SLIDE_H = 720;
export const MAX_SLIDES = 200;
export const MAX_ELEMENTS = 500;

export type ElementType = "text" | "rect" | "ellipse" | "line" | "image" | "shape";
export type Align = "left" | "center" | "right";
/** Placeholder role: drives the theme font and the "Click to add …" prompt when the box is empty. */
export type ElementRole = "" | "title" | "subtitle" | "body";

/** Plain snapshot of one element. Text lives in a shared Y.Text; `text` here is its current value. */
export interface SlideElement {
  id: string;
  type: ElementType;
  x: number; y: number; w: number; h: number;
  z: number;
  fill: string;
  stroke: string;
  color: string;
  fontSize: number;
  bold: boolean;
  italic: boolean;
  align: Align;
  text: string;
  blobId: string;
  /** Degrees, 0 <= rot < 360. */
  rot: number;
  /** 0 (invisible) to 1. */
  opacity: number;
  role: ElementRole;
  /** "" (follow the role), "theme:title", "theme:body" or a font family. */
  font: string;
  /** Elements with the same non-empty id move, select and delete together (one level). */
  groupId: string;
  /** For `type: "shape"`; "" otherwise. */
  shape: ShapeKind | "";
  arrowStart: boolean;
  arrowEnd: boolean;
  dash: boolean;
  /** Outline or line width in px; 0 = the v1 default (4 for lines, 3 for shape outlines). */
  strokeWidth: number;
  /** Rich text (text boxes): a snapshot of the element's `rich` fragment, or null for a v1 box. When set, `text` is its plain text. */
  rich?: RichDoc | null;
}

export interface SlideSnapshot { id: string; bg: string; notes: string; layout: string; elements: SlideElement[] }

/** Transaction origin of this client's own edits; only this origin is undoable. */
export const LOCAL_EDIT = Symbol("slides-local-edit");

export function editDeck(doc: Y.Doc, fn: () => void): void {
  doc.transact(fn, LOCAL_EDIT);
}

const order = (doc: Y.Doc) => doc.getArray<string>("order");
const slides = (doc: Y.Doc) => doc.getMap<Y.Map<unknown>>("slides");

export const DEFAULTS: Omit<SlideElement, "id" | "type" | "text"> = {
  x: 160, y: 120, w: 400, h: 120, z: 0,
  fill: "#e2e8f0", stroke: "", color: "#0f172a", fontSize: 32, bold: false, italic: false, align: "left", blobId: "",
  rot: 0, opacity: 1, role: "", font: "",
  groupId: "", shape: "", arrowStart: false, arrowEnd: false, dash: false, strokeWidth: 0,
};

/** What a new element gets from the toolbar: theme references, so a theme switch restyles it. */
const THEMED: Partial<Record<ElementType, Partial<SlideElement>>> = {
  text: { color: "theme:text" },
  rect: { fill: "theme:accent1" },
  ellipse: { fill: "theme:accent1" },
  shape: { fill: "theme:accent1" },
  line: { stroke: "theme:text" },
};

/** Any value to 0 <= degrees < 360; anything that is not a finite number is 0. */
export function normaliseRotation(v: unknown): number {
  if (typeof v !== "number" || !Number.isFinite(v)) return 0;
  return ((v % 360) + 360) % 360;
}

export function slideIds(doc: Y.Doc): string[] {
  return order(doc).toArray();
}

/** Create the deck skeleton (meta + one empty slide) when a brand-new deck is first opened. */
export function ensureDeck(doc: Y.Doc): void {
  if (order(doc).length > 0) return;
  editDeckUntracked(doc, () => {
    const meta = doc.getMap<unknown>("meta");
    meta.set("version", 1); meta.set("width", SLIDE_W); meta.set("height", SLIDE_H);
    meta.set("theme", DEFAULT_THEME); // set from the start, so setDeckTheme never converts colours in a new deck
    addSlide(doc);
  });
}

/** Setup that must not be undoable: undoing it would leave a deck with no slide. */
function editDeckUntracked(doc: Y.Doc, fn: () => void): void {
  doc.transact(fn, "slides-init");
}

function newSlideMap(bg = "theme:bg", notes = "", elements: [string, Y.Map<unknown>][] = [], layout = ""): Y.Map<unknown> {
  const m = new Y.Map<unknown>();
  m.set("bg", bg);
  if (layout) m.set("layout", layout);
  const n = new Y.Text(); if (notes) n.insert(0, notes);
  m.set("notes", n);
  const els = new Y.Map<Y.Map<unknown>>();
  elements.forEach(([id, e]) => els.set(id, e));
  m.set("elements", els);
  return m;
}

const uid = () => crypto.randomUUID();

/** Add a slide after `afterIndex` (default: at the end) with a layout's placeholders, as one step. */
export function addSlide(doc: Y.Doc, afterIndex?: number, layout = "blank"): string | null {
  if (order(doc).length >= MAX_SLIDES) return null;
  const id = uid();
  doc.transact(() => {
    slides(doc).set(id, newSlideMap(undefined, "", [], layout === "blank" ? "" : layout));
    const at = afterIndex === undefined ? order(doc).length : Math.min(afterIndex + 1, order(doc).length);
    order(doc).insert(at, [id]);
    for (const p of placeholders(layout)) addElement(doc, id, p.type, p); // joins this transaction
  }, doc.getMap("meta").size === 0 ? "slides-init" : LOCAL_EDIT);
  return id;
}

export function deleteSlide(doc: Y.Doc, id: string): void {
  editDeck(doc, () => {
    if (order(doc).length <= 1) return; // a deck always keeps one slide
    const i = order(doc).toArray().indexOf(id);
    if (i < 0) return;
    order(doc).delete(i, 1);
    slides(doc).delete(id);
  });
}

export function moveSlide(doc: Y.Doc, from: number, to: number): void {
  editDeck(doc, () => {
    const arr = order(doc);
    if (from === to || from < 0 || to < 0 || from >= arr.length || to >= arr.length) return;
    const id = arr.get(from);
    arr.delete(from, 1);
    arr.insert(to, [id]);
  });
}

export function duplicateSlide(doc: Y.Doc, id: string): string | null {
  const src = slides(doc).get(id);
  if (!src || order(doc).length >= MAX_SLIDES) return null;
  const copy = uid();
  editDeck(doc, () => {
    const els: [string, Y.Map<unknown>][] = [];
    const richs: [Y.Map<unknown>, RichDoc][] = [];
    (src.get("elements") as Y.Map<Y.Map<unknown>>).forEach((el) => {
      const e = new Y.Map<unknown>();
      el.forEach((v, k) => { if (!(v instanceof Y.Text) && !(v instanceof Y.XmlFragment)) e.set(k, v); });
      const r = richOf(el); if (r) richs.push([e, r]);
      const t = new Y.Text();
      const text = (el.get("text") as Y.Text | undefined)?.toString() ?? "";
      if (text) t.insert(0, text);
      e.set("text", t);
      els.push([uid(), e]);
    });
    const m = newSlideMap(src.get("bg") as string, (src.get("notes") as Y.Text).toString(), els);
    slides(doc).set(copy, m);
    richs.forEach(([e, r]) => attachRich(e, r));
    order(doc).insert(order(doc).toArray().indexOf(id) + 1, [copy]);
  });
  return copy;
}

export function setSlideBg(doc: Y.Doc, id: string, bg: string): void {
  editDeck(doc, () => slides(doc).get(id)?.set("bg", bg));
}

/** Replace a Y.Text's content with `next` by touching only the changed middle, so concurrent typing elsewhere survives. */
export function setText(t: Y.Text, next: string): void {
  const prev = t.toString();
  if (prev === next) return;
  let a = 0;
  while (a < prev.length && a < next.length && prev[a] === next[a]) a++;
  let b = 0;
  while (b < prev.length - a && b < next.length - a && prev[prev.length - 1 - b] === next[next.length - 1 - b]) b++;
  const run = () => {
    if (prev.length - a - b > 0) t.delete(a, prev.length - a - b);
    if (next.length - a - b > 0) t.insert(a, next.slice(a, next.length - b));
  };
  if (t.doc) editDeck(t.doc, run); else run();
}

export function setNotes(doc: Y.Doc, id: string, text: string): void {
  const t = slides(doc).get(id)?.get("notes") as Y.Text | undefined;
  if (t) setText(t, text);
}

function elementsOf(doc: Y.Doc, slideId: string): Y.Map<Y.Map<unknown>> | undefined {
  return slides(doc).get(slideId)?.get("elements") as Y.Map<Y.Map<unknown>> | undefined;
}

/** What a new text box says until someone types; editing starts with it selected so typing replaces it. */
export const TEXT_PLACEHOLDER = "Text";

/** Step between new elements, so each one lands below and right of the last instead of exactly on top of it. */
export const CASCADE_STEP = 24;

/** The first spot from (x, y) down the diagonal that no element already starts at; wraps back near the top-left. */
export function freeSpot(taken: { x: number; y: number }[], x: number, y: number): { x: number; y: number } {
  const used = new Set(taken.map((p) => `${p.x},${p.y}`));
  for (let i = 0; i < 40; i++) {
    const p = { x: x + (i % 20) * CASCADE_STEP + Math.floor(i / 20) * 8, y: y + (i % 20) * CASCADE_STEP };
    if (!used.has(`${p.x},${p.y}`)) return p;
  }
  return { x, y };
}

/** Give an element (already inside a doc) a new `rich` fragment holding `rich`. Never reuses a Yjs type from another place. */
function attachRich(e: Y.Map<unknown>, rich: RichDoc): Y.XmlFragment {
  const frag = new Y.XmlFragment();
  e.set("rich", frag);
  writeRich(e.get("rich") as Y.XmlFragment, rich);
  return e.get("rich") as Y.XmlFragment;
}

/** The element's rich fragment, creating it from its plain text on first use (not an undo step). Null for a missing or non-text element. */
export function ensureRich(doc: Y.Doc, slideId: string, id: string): Y.XmlFragment | null {
  const e = elementsOf(doc, slideId)?.get(id);
  if (!e || e.get("type") !== "text") return null;
  const have = e.get("rich");
  if (have instanceof Y.XmlFragment) return have;
  let frag: Y.XmlFragment | null = null;
  // Untracked on purpose: undoing the upgrade would delete a fragment a collaborator may since have typed into.
  doc.transact(() => { frag = attachRich(e, richFromText((e.get("text") as Y.Text | undefined)?.toString() ?? "")); }, MIRROR_ORIGIN);
  return frag;
}

/** The element's live `rich` fragment, or null (v1 box, missing element). */
export function richFragment(doc: Y.Doc, slideId: string, id: string): Y.XmlFragment | null {
  const f = elementsOf(doc, slideId)?.get(id)?.get("rich");
  return f instanceof Y.XmlFragment ? f : null;
}

/** Origin of the plain-text copy kept for older clients: not undoable, not an edit of its own. */
export const MIRROR_ORIGIN = Symbol("slides-text-mirror");

/** Copy a rich box's plain text into its `text` Y.Text so a client that only knows `text` shows the current words. */
export function mirrorRichText(doc: Y.Doc, slideId: string, id: string): void {
  const e = elementsOf(doc, slideId)?.get(id); const f = e?.get("rich"); const t = e?.get("text");
  if (!(f instanceof Y.XmlFragment) || !(t instanceof Y.Text)) return;
  const next = plainOf(readRich(f));
  if (t.toString() !== next) doc.transact(() => setText(t, next), MIRROR_ORIGIN);
}

export function addElement(doc: Y.Doc, slideId: string, type: ElementType, init: Partial<SlideElement> = {}): string | null {
  const els = elementsOf(doc, slideId);
  if (!els || els.size >= MAX_ELEMENTS) return null;
  const id = uid();
  editDeck(doc, () => {
    const z = Math.max(-1, ...[...els.values()].map((e) => (e.get("z") as number) ?? 0)) + 1;
    // A caller that places the element (images, imports) keeps its spot; the toolbar's elements cascade.
    const spot = init.x === undefined && init.y === undefined
      ? freeSpot([...els.values()].map((e) => ({ x: num(e.get("x"), DEFAULTS.x), y: num(e.get("y"), DEFAULTS.y) })), DEFAULTS.x, DEFAULTS.y)
      : {};
    const themed = Object.fromEntries(Object.entries(THEMED[type] ?? {}).filter(([k]) => !(k in init)));
    const base = { ...DEFAULTS, ...spot, ...(type === "text" ? { fill: "", w: 560, h: 90 } : {}), ...(type === "line" ? { fill: "", stroke: "#0f172a", h: 0, w: 320 } : {}), ...themed, ...init, z };
    const e = new Y.Map<unknown>();
    e.set("type", type);
    for (const [k, v] of Object.entries(base)) if (k !== "text" && k !== "id" && k !== "type" && k !== "rich") e.set(k, v);
    const t = new Y.Text();
    t.insert(0, type === "text" ? (init.rich ? plainOf(init.rich) : (init.text ?? TEXT_PLACEHOLDER)) : "");
    e.set("text", t);
    els.set(id, e);
    if (type === "text" && init.rich) attachRich(e, init.rich);
  });
  return id;
}

export type ElementPatch = Partial<Omit<SlideElement, "id" | "type" | "text" | "rich">>;

export function updateElements(doc: Y.Doc, slideId: string, ids: string[], patch: ElementPatch): void {
  const els = elementsOf(doc, slideId);
  if (!els) return;
  editDeck(doc, () => {
    for (const id of ids) {
      const e = els.get(id);
      if (!e) continue;
      for (const [k, v] of Object.entries(patch)) if (e.get(k) !== v) e.set(k, v);
    }
  });
}

/** Move several elements together as one step; ids that no longer exist are skipped. */
export function moveElements(doc: Y.Doc, slideId: string, ids: string[], dx: number, dy: number): void {
  const els = elementsOf(doc, slideId);
  if (!els) return;
  editDeck(doc, () => {
    for (const id of ids) {
      const e = els.get(id);
      if (e) { e.set("x", num(e.get("x"), DEFAULTS.x) + dx); e.set("y", num(e.get("y"), DEFAULTS.y) + dy); }
    }
  });
}

/** Write boxes for several elements as one step (align, distribute, multi-resize); missing ids are skipped. */
export function setElementRects(doc: Y.Doc, slideId: string, rects: Record<string, Rect>): void {
  const els = elementsOf(doc, slideId);
  if (!els) return;
  editDeck(doc, () => {
    for (const [id, r] of Object.entries(rects)) {
      const e = els.get(id);
      if (!e) continue;
      for (const k of ["x", "y", "w", "h"] as const) if (e.get(k) !== r[k]) e.set(k, r[k]);
    }
  });
}

/** Group existing elements under a fresh id (leaving any old group). Needs two or more; returns the id. */
export function groupElements(doc: Y.Doc, slideId: string, ids: string[]): string | null {
  const els = elementsOf(doc, slideId);
  const present = [...new Set(ids)].filter((id) => els?.has(id));
  if (!els || present.length < 2) return null;
  const gid = uid();
  editDeck(doc, () => present.forEach((id) => els.get(id)!.set("groupId", gid)));
  return gid;
}

/** Dissolve every group the given elements belong to. */
export function ungroupElements(doc: Y.Doc, slideId: string, ids: string[]): void {
  const els = elementsOf(doc, slideId);
  if (!els) return;
  const gids = new Set(ids.map((id) => str(els.get(id)?.get("groupId"), "")).filter(Boolean));
  if (gids.size === 0) return;
  editDeck(doc, () => els.forEach((e) => { if (gids.has(str(e.get("groupId"), ""))) e.set("groupId", ""); }));
}

export function setElementText(doc: Y.Doc, slideId: string, id: string, text: string): void {
  const t = elementsOf(doc, slideId)?.get(id)?.get("text") as Y.Text | undefined;
  if (t) setText(t, text);
}

export function deleteElements(doc: Y.Doc, slideId: string, ids: string[]): void {
  const els = elementsOf(doc, slideId);
  if (els) editDeck(doc, () => ids.forEach((id) => els.delete(id)));
}

/** Move to the top (`front`) or bottom of the stack. */
export function restack(doc: Y.Doc, slideId: string, id: string, where: "front" | "back"): void {
  const els = elementsOf(doc, slideId);
  const e = els?.get(id);
  if (!els || !e) return;
  const zs = [...els.values()].map((m) => (m.get("z") as number) ?? 0);
  editDeck(doc, () => e.set("z", where === "front" ? Math.max(...zs) + 1 : Math.min(...zs) - 1));
}

/** The deck's theme id; v1 decks have none and look like "classic". */
export function readTheme(doc: Y.Doc): string {
  const t = doc.getMap<unknown>("meta").get("theme");
  return typeof t === "string" && t ? t : DEFAULT_THEME;
}

/** v1's literal defaults and the theme references they become on a deck's first theme choice. */
const V1_DEFAULTS = { bg: "#ffffff", text: "#0f172a", fill: "#e2e8f0" } as const;

/**
 * Switch the deck's theme (one undoable step). The first time a v1 deck (no `meta.theme`) gets a
 * theme, its untouched v1 default colours become theme references so the deck restyles; after
 * that only `meta.theme` changes, and colours someone picked stay as they are.
 */
export function setDeckTheme(doc: Y.Doc, id: string): void {
  const meta = doc.getMap<unknown>("meta");
  editDeck(doc, () => {
    if (!meta.has("theme")) {
      slides(doc).forEach((s) => {
        if (s.get("bg") === V1_DEFAULTS.bg) s.set("bg", "theme:bg");
        (s.get("elements") as Y.Map<Y.Map<unknown>>).forEach((e) => {
          const type = e.get("type");
          if (type === "text" && e.get("color") === V1_DEFAULTS.text) e.set("color", "theme:text");
          if ((type === "rect" || type === "ellipse") && e.get("fill") === V1_DEFAULTS.fill) e.set("fill", "theme:accent1");
          if (type === "line" && e.get("stroke") === V1_DEFAULTS.text) e.set("stroke", "theme:text");
        });
      });
    }
    meta.set("theme", id);
  });
}

const num = (v: unknown, d: number) => (typeof v === "number" && Number.isFinite(v) ? v : d);
const str = (v: unknown, d: string) => (typeof v === "string" ? v : d);

function richOf(e: Y.Map<unknown>): RichDoc | null {
  const f = e.get("rich");
  return f instanceof Y.XmlFragment ? readRich(f) : null;
}

export function readSlide(doc: Y.Doc, id: string): SlideSnapshot | null {
  const s = slides(doc).get(id);
  if (!s) return null;
  const els = s.get("elements") as Y.Map<Y.Map<unknown>>;
  const elements: SlideElement[] = [];
  els.forEach((e, eid) => {
    const type = str(e.get("type"), "rect") as ElementType;
    elements.push({
      id: eid, type,
      x: num(e.get("x"), DEFAULTS.x), y: num(e.get("y"), DEFAULTS.y), w: num(e.get("w"), DEFAULTS.w), h: num(e.get("h"), DEFAULTS.h),
      z: num(e.get("z"), 0),
      fill: str(e.get("fill"), ""), stroke: str(e.get("stroke"), ""), color: str(e.get("color"), DEFAULTS.color),
      fontSize: num(e.get("fontSize"), DEFAULTS.fontSize), bold: e.get("bold") === true, italic: e.get("italic") === true,
      align: (["left", "center", "right"].includes(e.get("align") as string) ? e.get("align") : "left") as Align,
      text: richOf(e) ? plainOf(richOf(e)!) : (e.get("text") as Y.Text | undefined)?.toString() ?? "",
      rich: richOf(e),
      blobId: str(e.get("blobId"), ""),
      rot: normaliseRotation(e.get("rot")),
      opacity: Math.min(1, Math.max(0, num(e.get("opacity"), 1))),
      role: (["title", "subtitle", "body"].includes(e.get("role") as string) ? e.get("role") : "") as ElementRole,
      font: str(e.get("font"), ""),
      groupId: str(e.get("groupId"), ""),
      shape: isShapeKind(e.get("shape")) ? (e.get("shape") as ShapeKind) : "",
      arrowStart: e.get("arrowStart") === true, arrowEnd: e.get("arrowEnd") === true, dash: e.get("dash") === true,
      strokeWidth: Math.min(40, Math.max(0, num(e.get("strokeWidth"), 0))),
    });
  });
  elements.sort((a, b) => a.z - b.z || a.id.localeCompare(b.id));
  return { id, bg: str(s.get("bg"), "#ffffff"), notes: (s.get("notes") as Y.Text | undefined)?.toString() ?? "", layout: str(s.get("layout"), "blank") || "blank", elements };
}

export function readDeck(doc: Y.Doc): SlideSnapshot[] {
  return slideIds(doc).flatMap((id) => readSlide(doc, id) ?? []);
}

/** Undo and redo for this client's own edits to the whole deck; collaborators' changes are never touched. */
export function createDeckHistory(doc: Y.Doc): Y.UndoManager {
  // meta too: a theme switch is an undoable edit. Setup and imports write meta under untracked origins.
  return new Y.UndoManager([order(doc), slides(doc), doc.getMap("meta")], { trackedOrigins: new Set([LOCAL_EDIT]), captureTimeout: 400 });
}

/** Clamp a rectangle so some of it stays on the slide. */
export function clampRect(r: { x: number; y: number; w: number; h: number }) {
  const w = Math.min(Math.max(r.w, 8), SLIDE_W * 2), h = Math.min(Math.max(r.h, 0), SLIDE_H * 2);
  return { x: Math.min(Math.max(r.x, -w + 24), SLIDE_W - 24), y: Math.min(Math.max(r.y, -h + 24), SLIDE_H - 24), w, h };
}

export type ImportedElement = Partial<SlideElement> & { type: ElementType };

/** Plain deck content, as read from a .pptx. */
export interface DeckContent { theme?: string; slides: { bg: string; notes: string; layout?: string; elements: ImportedElement[] }[] }

/** Fill an empty deck from parsed content in one non-undoable step. Replaces the placeholder first slide. */
export function loadDeck(doc: Y.Doc, content: DeckContent): void {
  doc.transact(() => {
    const meta = doc.getMap<unknown>("meta");
    meta.set("version", 1); meta.set("width", SLIDE_W); meta.set("height", SLIDE_H);
    meta.set("theme", content.theme ?? DEFAULT_THEME); // set, so a later theme switch converts nothing in imported decks
    const arr = order(doc);
    arr.delete(0, arr.length);
    slides(doc).clear();
    for (const s of content.slides.slice(0, MAX_SLIDES)) {
      const richs: [Y.Map<unknown>, RichDoc][] = [];
      const els: [string, Y.Map<unknown>][] = s.elements.slice(0, MAX_ELEMENTS).map((el, z) => {
        const e = new Y.Map<unknown>();
        const merged = { ...DEFAULTS, z, ...(el.type === "text" ? { fill: "" } : {}), ...el };
        for (const [k, v] of Object.entries(merged)) if (k !== "text" && k !== "id" && k !== "rich") e.set(k, v);
        const rich = el.type === "text" ? sanitiseRich(el.rich) : null;
        if (rich) richs.push([e, rich]);
        const t = new Y.Text(); const plain = rich ? plainOf(rich) : el.text; if (plain) t.insert(0, plain);
        e.set("text", t);
        return [uid(), e];
      });
      const id = uid();
      slides(doc).set(id, newSlideMap(s.bg || "#ffffff", s.notes, els, s.layout ?? ""));
      richs.forEach(([e, r]) => attachRich(e, r));
      arr.push([id]);
    }
    if (arr.length === 0) addSlideRaw(doc);
  }, "slides-init");
}

function addSlideRaw(doc: Y.Doc): void {
  const id = uid();
  slides(doc).set(id, newSlideMap());
  order(doc).push([id]);
}
