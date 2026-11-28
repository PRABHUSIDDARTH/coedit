/** "Fix mistakes" in the editor: the text that is checked, and how a suggestion is accepted. */
import type { Editor } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import type { FixChange } from "@/api/fix";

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
export type FixItem = FixChange & { decision: Decision };

export const toItems = (changes: FixChange[]): FixItem[] => changes.map((c) => ({ ...c, decision: "open" }));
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

/**
 * Replace one suggestion's text through the editor's command chain, the same path as typing, so
 * the collaboration extension sends it to everyone. Returns false, changing nothing, unless the
 * original is still at its position and nowhere else.
 */
function apply(editor: Editor, item: FixItem): boolean {
  if (!editor.isEditable || !item.position) return false;
  const { text, positions } = textMap(editor.state.doc);
  const { start, end } = item.position;
  if (text.slice(start, end) !== item.original || text.indexOf(item.original) !== start || text.indexOf(item.original, start + 1) !== -1) return false;
  for (let i = start; i < end; i++) if (positions[i] === -1 || (i > start && positions[i] !== positions[i - 1] + 1)) return false;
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

export interface Outcome { items: FixItem[]; skipped: number }

export function acceptOne(editor: Editor, items: FixItem[], id: string): Outcome {
  const item = items.find((i) => i.id === id);
  if (!item || !canAccept(item)) return { items, skipped: 0 };
  if (!apply(editor, item)) return { items: decide(items, id, "skipped"), skipped: 1 };
  const { start, end } = item.position!;
  const shift = item.replacement.length - item.original.length;
  let skipped = 0;
  const next = items.map((other): FixItem => {
    if (other.id === id) return { ...other, decision: "accepted" };
    if (!canAccept(other)) return other;
    const at = other.position!;
    if (at.end <= start) return other;
    if (at.start >= end) return { ...other, position: { start: at.start + shift, end: at.end + shift } };
    skipped++; // it overlaps the text just replaced
    return { ...other, decision: "skipped" };
  });
  return { items: next, skipped };
}

/** Every open suggestion that can be placed, from the end of the document backwards. */
export function acceptAll(editor: Editor, items: FixItem[]): Outcome {
  const order = items.filter(canAccept).sort((a, b) => b.position!.start - a.position!.start).map((i) => i.id);
  return order.reduce<Outcome>((done, id) => {
    const step = acceptOne(editor, done.items, id);
    return { items: step.items, skipped: done.skipped + step.skipped };
  }, { items, skipped: 0 });
}

export function skippedText(count: number): string {
  if (!count) return "";
  const what = count === 1 ? "1 suggestion was" : `${count} suggestions were`;
  return `${what} skipped: the text has changed since it was suggested. Check again for fresh suggestions.`;
}
