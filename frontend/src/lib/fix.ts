/** "Fix mistakes" in the editor: the text that is checked, and how a suggestion is accepted. */
import type { Editor } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import type { FixChange } from "@/api/fix";
import { captureAnchor, reanchor, type Anchor } from "./fix-anchor";

export { staleReply, STALE_REPLY } from "./fix-anchor";

export interface TextMap {
  /** The document as plain text, one line per block. */
  text: string;
  /** For each UTF-16 unit of `text`, its position in the document; -1 for a line break. */
  positions: number[];
}

export function textMap(doc: PMNode): TextMap {
  let text = "";
  let blocks = 0;
  const positions: number[] = [];
  const lineBreak = () => { text += "\n"; positions.push(-1); };
  doc.descendants((node, pos) => {
    if (!node.isTextblock) return true;
    if (blocks++ > 0) lineBreak();
    node.forEach((child, offset) => {
      if (!child.isText) return lineBreak(); // a hard break
      const value = child.text ?? "";
      for (let i = 0; i < value.length; i++) positions.push(pos + 1 + offset + i);
      text += value;
    });
    return false;
  });
  return { text, positions };
}

export type Decision = "open" | "accepted" | "rejected" | "skipped";
/** `anchor` is the text around the words when the suggestion arrived; accepting looks for it. */
export type FixItem = FixChange & { decision: Decision; anchor?: Anchor };

/** `text` is the text that was checked; positions in `changes` refer to it. */
export const toItems = (changes: FixChange[], text: string): FixItem[] =>
  changes.map((c) => ({ ...c, decision: "open", anchor: c.position ? captureAnchor(text, c.position.start, c.position.end) : undefined }));

export const openItems = (items: FixItem[]): FixItem[] => items.filter((i) => i.decision === "open");
export const canAccept = (item: FixItem): boolean => item.decision === "open" && item.status === "ok" && item.position !== null;

const decide = (items: FixItem[], id: string, decision: Decision): FixItem[] => items.map((i) => (i.id === id ? { ...i, decision } : i));
export const reject = (items: FixItem[], id: string): FixItem[] => decide(items, id, "rejected");

const isHighSurrogate = (text: string, i: number) => /[\uD800-\uDBFF]/.test(text.charAt(i));
const isLowSurrogate = (text: string, i: number) => /[\uDC00-\uDFFF]/.test(text.charAt(i));

/** The smallest edit that turns `a` into `b`: how much both keep at the start and at the end. */
function unchanged(a: string, b: string): { head: number; tail: number } {
  const most = Math.min(a.length, b.length);
  let head = 0;
  while (head < most && a[head] === b[head]) head++;
  if (head > 0 && isHighSurrogate(a, head - 1)) head--; // never split a pair
  let tail = 0;
  while (tail < most - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  if (tail > 0 && isLowSurrogate(a, a.length - tail)) tail--;
  return { head, tail };
}

export type Why = "gone" | "unclear" | "overlap" | "readonly";

/** Where an item's words are in the editor's current text. */
function locate(editor: Editor, item: FixItem): { start: number; positions: number[] } | Why {
  if (!item.anchor) return "unclear";
  const { text, positions } = textMap(editor.state.doc);
  const found = reanchor(text, item.original, item.anchor);
  if (!found.ok) return found.why;
  const end = found.start + item.original.length;
  for (let i = found.start; i < end; i++) if (positions[i] === -1 || (i > found.start && positions[i] !== positions[i - 1] + 1)) return "gone";
  return { start: found.start, positions };
}

/** Replace the words at `start` through the editor's command chain, the same path as typing, so
 * the collaboration extension sends the change to everyone. */
function replace(editor: Editor, item: FixItem, start: number, positions: number[]): boolean {
  const end = start + item.original.length;
  const { head, tail } = unchanged(item.original, item.replacement);
  // only the characters that differ are touched, so formatting and comments on the rest stay
  const from = head < item.original.length ? positions[start + head] : positions[end - 1] + 1;
  const to = from + (item.original.length - head - tail);
  const insert = item.replacement.slice(head, item.replacement.length - tail);
  return editor.chain().command(({ tr }) => {
    if (insert) tr.insertText(insert, from, to); // insertText: never parsed as HTML
    else tr.delete(from, to);
    return true;
  }).run();
}

export interface Outcome { items: FixItem[]; skipped: number; why: Why[] }

export function acceptOne(editor: Editor, items: FixItem[], id: string): Outcome {
  const item = items.find((i) => i.id === id);
  if (!item || !canAccept(item)) return { items, skipped: 0, why: [] };
  const refuse = (why: Why): Outcome => ({ items: decide(items, id, "skipped"), skipped: 1, why: [why] });
  if (!editor.isEditable) return refuse("readonly");
  const here = locate(editor, item);
  if (typeof here === "string") return refuse(here);
  const { start } = here;
  const end = start + item.original.length;
  // where the other open suggestions are now, before this change moves them
  const others = new Map(items.filter((o) => o.id !== id && canAccept(o)).map((o) => [o.id, locate(editor, o)]));
  if (!replace(editor, item, start, here.positions)) return refuse("readonly");
  const shift = item.replacement.length - item.original.length;
  const text = textMap(editor.state.doc).text;
  const why: Why[] = [];
  const next = items.map((other): FixItem => {
    if (other.id === id) return { ...other, decision: "accepted" };
    const at = others.get(other.id);
    if (at === undefined || typeof at === "string") return other; // refused when it is accepted
    const stop = at.start + other.original.length;
    if (at.start < end && stop > start) {
      why.push("overlap");
      return { ...other, decision: "skipped" };
    }
    const moved = at.start >= end ? at.start + shift : at.start;
    // its neighbours may just have changed: remember what is around it now
    return { ...other, position: { start: moved, end: moved + other.original.length }, anchor: captureAnchor(text, moved, moved + other.original.length) };
  });
  return { items: next, skipped: why.length, why };
}

/** Every open suggestion that can be placed, from the end of the document backwards. */
export function acceptAll(editor: Editor, items: FixItem[]): Outcome {
  const order = items.filter(canAccept).sort((a, b) => b.position!.start - a.position!.start).map((i) => i.id);
  return order.reduce<Outcome>((done, id) => {
    const step = acceptOne(editor, done.items, id);
    return { items: step.items, skipped: done.skipped + step.skipped, why: [...done.why, ...step.why] };
  }, { items, skipped: 0, why: [] });
}

const BECAUSE: Record<Why, (many: boolean) => string> = {
  gone: (many) => `${many ? "their" : "its"} text is no longer in the document`,
  unclear: (many) => `the document changed around ${many ? "them" : "it"}, so it is not clear which text was meant`,
  overlap: (many) => `${many ? "they overlap" : "it overlaps"} a change you just accepted`,
  readonly: () => "you can no longer edit this document",
};

export function outcomeText(why: Why[]): string {
  if (!why.length) return "";
  const parts = (Object.keys(BECAUSE) as Why[]).flatMap((reason) => {
    const count = why.filter((w) => w === reason).length;
    if (!count) return [];
    return [`${count} ${count === 1 ? "suggestion was" : "suggestions were"} not applied: ${BECAUSE[reason](count > 1)}.`];
  });
  return `${parts.join(" ")} Check again for fresh suggestions.`;
}
