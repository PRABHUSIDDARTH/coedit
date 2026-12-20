import * as Y from "yjs";
import { readSlide } from "./slides";

export const MAX_COMMENTS = 500;
export const MAX_REPLIES = 200;
export const MAX_COMMENT_TEXT = 4000;
/** Comment writes use their own origin, so the deck's undo history (which tracks only LOCAL_EDIT) never touches them. */
export const COMMENT_ORIGIN = Symbol("slides-comment");

export interface CommentReply { id: string; author: string; authorId: string; text: string; at: string }
export interface DeckComment extends CommentReply { slideId: string; elementId?: string; resolved: boolean; replies: CommentReply[] }
export interface CommentAuthor { id: string; name: string }

const list = (doc: Y.Doc) => doc.getArray<unknown>("comments");
const uid = () => crypto.randomUUID();

const asObject = (v: unknown): Record<string, unknown> | null => {
  const o = v instanceof Y.Map ? v.toJSON() : v;
  return o && typeof o === "object" && !Array.isArray(o) ? (o as Record<string, unknown>) : null;
};
const own = (o: Record<string, unknown>, k: string): unknown => (Object.hasOwn(o, k) ? o[k] : undefined);
const short = (v: unknown, max = 100): string | null => (typeof v === "string" && v.length > 0 && v.length <= max ? v : null);

function cleanReply(v: unknown): CommentReply | null {
  const o = asObject(v); if (!o) return null;
  const id = short(own(o, "id")), author = short(own(o, "author")), authorId = short(own(o, "authorId"));
  const text = own(o, "text"), at = own(o, "at");
  if (!id || !author || !authorId || typeof text !== "string") return null;
  return { id, author, authorId, text: text.slice(0, MAX_COMMENT_TEXT), at: typeof at === "string" && at.length <= 40 ? at : "" };
}

function cleanComment(v: unknown): DeckComment | null {
  const o = asObject(v); if (!o) return null;
  const base = cleanReply(o); const slideId = short(own(o, "slideId"));
  if (!base || !slideId) return null;
  const out: DeckComment = { ...base, slideId, resolved: own(o, "resolved") === true, replies: [] };
  const el = short(own(o, "elementId")); if (el) out.elementId = el;
  const reps = own(o, "replies");
  if (Array.isArray(reps)) {
    const seen = new Set<string>();
    for (const r of reps) {
      if (out.replies.length >= MAX_REPLIES) break;
      const c = cleanReply(r); if (c && !seen.has(c.id)) { seen.add(c.id); out.replies.push(c); }
    }
  }
  return out;
}

/** Every comment in document order: allowlisted field by field, capped, first of a repeated id wins. */
export function readComments(doc: Y.Doc): DeckComment[] {
  const out: DeckComment[] = []; const seen = new Set<string>();
  for (const raw of list(doc).toArray()) {
    if (out.length >= MAX_COMMENTS) break;
    const c = cleanComment(raw); if (c && !seen.has(c.id)) { seen.add(c.id); out.push(c); }
  }
  return out;
}

const find = (doc: Y.Doc, id: string): Y.Map<unknown> | null => {
  for (const e of list(doc).toArray()) if (e instanceof Y.Map && e.get("id") === id) return e;
  return null;
};
const clip = (t: string) => t.trim().slice(0, MAX_COMMENT_TEXT);

export function addComment(doc: Y.Doc, who: CommentAuthor, target: { slideId: string; elementId?: string }, text: string): string | null {
  const body = clip(text);
  if (!body || readComments(doc).length >= MAX_COMMENTS) return null;
  const slide = readSlide(doc, target.slideId);
  if (!slide || (target.elementId !== undefined && !slide.elements.some((e) => e.id === target.elementId))) return null;
  const id = uid();
  const m = new Y.Map<unknown>();
  doc.transact(() => {
    m.set("id", id); m.set("slideId", target.slideId);
    if (target.elementId !== undefined) m.set("elementId", target.elementId);
    m.set("author", who.name); m.set("authorId", who.id); m.set("text", body);
    m.set("at", new Date().toISOString()); m.set("resolved", false); m.set("replies", new Y.Array());
    list(doc).push([m]);
  }, COMMENT_ORIGIN);
  return id;
}

export function addReply(doc: Y.Doc, who: CommentAuthor, commentId: string, text: string): string | null {
  const body = clip(text); const m = find(doc, commentId);
  if (!body || !m) return null;
  const reps = m.get("replies");
  if (!(reps instanceof Y.Array) || reps.length >= MAX_REPLIES) return null;
  const id = uid();
  doc.transact(() => reps.push([{ id, author: who.name, authorId: who.id, text: body, at: new Date().toISOString() }]), COMMENT_ORIGIN);
  return id;
}

export function setResolved(doc: Y.Doc, commentId: string, resolved: boolean): void {
  const m = find(doc, commentId);
  if (m) doc.transact(() => m.set("resolved", resolved), COMMENT_ORIGIN);
}

export function deleteComment(doc: Y.Doc, commentId: string): void {
  const i = list(doc).toArray().findIndex((e) => e instanceof Y.Map && e.get("id") === commentId);
  if (i >= 0) doc.transact(() => list(doc).delete(i, 1), COMMENT_ORIGIN);
}

export function deleteReply(doc: Y.Doc, commentId: string, replyId: string): void {
  const reps = find(doc, commentId)?.get("replies");
  if (!(reps instanceof Y.Array)) return;
  const i = reps.toArray().findIndex((r) => (r as { id?: unknown })?.id === replyId);
  if (i >= 0) doc.transact(() => reps.delete(i, 1), COMMENT_ORIGIN);
}

export const visibleComments = (all: DeckComment[], ids: string[]): DeckComment[] => { const s = new Set(ids); return all.filter((c) => s.has(c.slideId)); };

export function openCounts(all: DeckComment[], ids: string[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const c of visibleComments(all, ids)) if (!c.resolved) m.set(c.slideId, (m.get(c.slideId) ?? 0) + 1);
  return m;
}
