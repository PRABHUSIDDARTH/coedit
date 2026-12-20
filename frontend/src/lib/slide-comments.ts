import * as Y from "yjs";
import { readSlide, slideIds } from "./slides";

/** Comments on existing slides a deck holds (writers refuse past it). */
export const MAX_COMMENTS = 500;
/** Entries the reader looks at, whatever a peer wrote; room for comments left on deleted slides. */
export const MAX_READ = 2000;
export const MAX_REPLIES = 200;
export const MAX_COMMENT_TEXT = 4000;
/** Comment writes use their own origin, so the deck's undo history (which tracks only LOCAL_EDIT) never touches them. */
export const COMMENT_ORIGIN = Symbol("slides-comment");

export interface CommentReply { id: string; author: string; authorId: string; text: string; at: string }
export interface DeckComment extends CommentReply { slideId: string; elementId?: string; resolved: boolean; replies: CommentReply[] }
export interface CommentAuthor { id: string; name: string }

const list = (doc: Y.Doc) => doc.getArray<unknown>("comments");
const uid = () => crypto.randomUUID();

const plain = (v: unknown): Record<string, unknown> | null => (v && typeof v === "object" && !Array.isArray(v) && !(v instanceof Y.AbstractType) ? (v as Record<string, unknown>) : null);
const own = (o: Record<string, unknown>, k: string): unknown => (Object.hasOwn(o, k) ? o[k] : undefined);
const short = (v: unknown, max = 100): string | null => (typeof v === "string" && v.length > 0 && v.length <= max ? v : null);
const when = (v: unknown): string => (typeof v === "string" && v.length <= 40 && !Number.isNaN(Date.parse(v)) ? v : "");

/** A reply is a plain object inside the comment's `replies` Y.Array (that is all the writers make, so all that is shown). */
function cleanReply(v: unknown): CommentReply | null {
  const o = plain(v); if (!o) return null;
  const id = short(own(o, "id")), author = short(own(o, "author")), authorId = short(own(o, "authorId")), text = own(o, "text");
  if (!id || !author || !authorId || typeof text !== "string") return null;
  return { id, author, authorId, text: text.slice(0, MAX_COMMENT_TEXT), at: when(own(o, "at")) };
}

/** A comment is a Y.Map, read key by key with `get`: only what the writers can also change is shown. */
function cleanComment(m: unknown): DeckComment | null {
  if (!(m instanceof Y.Map)) return null;
  const id = short(m.get("id")), author = short(m.get("author")), authorId = short(m.get("authorId")), slideId = short(m.get("slideId")), text = m.get("text");
  if (!id || !author || !authorId || !slideId || typeof text !== "string") return null;
  const out: DeckComment = { id, author, authorId, text: text.slice(0, MAX_COMMENT_TEXT), at: when(m.get("at")), slideId, resolved: m.get("resolved") === true, replies: [] };
  const el = short(m.get("elementId")); if (el) out.elementId = el;
  const reps = m.get("replies");
  if (reps instanceof Y.Array) {
    const seen = new Set<string>();
    for (const r of reps.toArray()) {
      if (out.replies.length >= MAX_REPLIES) break;
      const c = cleanReply(r); if (c && !seen.has(c.id)) { seen.add(c.id); out.replies.push(c); }
    }
  }
  return out;
}

/** Every comment in document order, capped, the first of a repeated id winning (the writers pick the same one). */
export function readComments(doc: Y.Doc): DeckComment[] {
  const out: DeckComment[] = []; const seen = new Set<string>();
  const all = list(doc);
  for (let i = 0; i < all.length && out.length < MAX_READ; i++) {
    const c = cleanComment(all.get(i)); if (c && !seen.has(c.id)) { seen.add(c.id); out.push(c); }
  }
  return out;
}

const find = (doc: Y.Doc, id: string): Y.Map<unknown> | null => {
  const all = list(doc);
  for (let i = 0; i < all.length; i++) { const e = all.get(i); if (e instanceof Y.Map && cleanComment(e)?.id === id) return e; }
  return null;
};
const clip = (t: string) => t.trim().slice(0, MAX_COMMENT_TEXT);

export function addComment(doc: Y.Doc, who: CommentAuthor, target: { slideId: string; elementId?: string }, text: string): string | null {
  const body = clip(text);
  if (!body || visibleComments(readComments(doc), slideIds(doc)).length >= MAX_COMMENTS) return null;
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
  const m = find(doc, commentId); if (!m) return;
  const i = list(doc).toArray().indexOf(m);
  if (i >= 0) doc.transact(() => list(doc).delete(i, 1), COMMENT_ORIGIN);
}

export function deleteReply(doc: Y.Doc, commentId: string, replyId: string): void {
  const reps = find(doc, commentId)?.get("replies");
  if (!(reps instanceof Y.Array)) return;
  const i = reps.toArray().findIndex((r) => cleanReply(r)?.id === replyId);
  if (i >= 0) doc.transact(() => reps.delete(i, 1), COMMENT_ORIGIN);
}

export const visibleComments = (all: DeckComment[], ids: string[]): DeckComment[] => { const s = new Set(ids); return all.filter((c) => s.has(c.slideId)); };

export function openCounts(all: DeckComment[], ids: string[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const c of visibleComments(all, ids)) if (!c.resolved) m.set(c.slideId, (m.get(c.slideId) ?? 0) + 1);
  return m;
}
