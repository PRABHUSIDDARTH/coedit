/**
 * Fix mistakes: finding a suggestion's words in plain text. No editor, UI or other imports, so
 * the sync tests can use it too. The server applies the same word rule (backend/app/council/
 * fix.py); both are tested against backend/tests/fixtures/match_cases.json.
 * All offsets are UTF-16 units.
 */

const WORD = /^[\p{L}\p{N}\p{M}_]$/u;
const APOSTROPHE = /^['’]$/;

/** The whole character (a surrogate pair counts as one) just before, or starting at, `at`. */
const charBefore = (text: string, at: number): string => Array.from(text.slice(Math.max(0, at - 2), at)).pop() ?? "";
const charAt = (text: string, at: number): string => Array.from(text.slice(at, at + 2))[0] ?? "";

/** Does the word go on from this edge? An apostrophe between letters ("it's") does not end it. */
function continuesBefore(text: string, start: number): boolean {
  const c = charBefore(text, start);
  return WORD.test(c) || (APOSTROPHE.test(c) && WORD.test(charBefore(text, start - c.length)));
}
function continuesAfter(text: string, end: number): boolean {
  const c = charAt(text, end);
  return WORD.test(c) || (APOSTROPHE.test(c) && WORD.test(charAt(text, end + c.length)));
}

/** Where `part` occurs as whole words: "are" is not found in "spare". */
export function wordMatches(text: string, part: string): number[] {
  const found: number[] = [];
  if (!part) return found;
  const wordStart = WORD.test(charAt(part, 0));
  const wordEnd = WORD.test(charBefore(part, part.length));
  for (let start = text.indexOf(part); start !== -1; start = text.indexOf(part, start + 1)) {
    if (wordStart && continuesBefore(text, start)) continue;
    if (wordEnd && continuesAfter(text, start + part.length)) continue;
    found.push(start);
  }
  return found;
}

/** What stood around the words when the suggestion arrived. */
export interface Anchor { before: string; after: string }

const CONTEXT = 20;
/** This much of one side must still be the same to call it the same place. */
const NEEDED = 8;

export const captureAnchor = (text: string, start: number, end: number): Anchor => ({
  before: text.slice(Math.max(0, start - CONTEXT), start),
  after: text.slice(end, end + CONTEXT),
});

export type Found = { ok: true; start: number } | { ok: false; why: "gone" | "unclear" };

/**
 * Where the suggestion's words are NOW. "gone": they are nowhere as whole words. "unclear":
 * they are there, but no single place still has the text that stood next to them, so
 * replacing any of them could change something the suggestion was not about.
 */
export function reanchor(text: string, original: string, anchor: Anchor): Found {
  const starts = wordMatches(text, original);
  if (starts.length === 0) return { ok: false, why: "gone" };
  const sides = starts.map((start) => {
    const head = text.slice(0, start);
    const tail = text.slice(start + original.length);
    // a short side means the text began or ended there: then all of it must be the same
    const left = anchor.before.length < NEEDED ? head === anchor.before : head.endsWith(anchor.before.slice(-NEEDED));
    const right = anchor.after.length < NEEDED ? tail === anchor.after : tail.startsWith(anchor.after.slice(0, NEEDED));
    return { start, score: Number(left) + Number(right) };
  });
  const best = Math.max(...sides.map((s) => s.score));
  const fit = sides.filter((s) => s.score === best);
  return best > 0 && fit.length === 1 ? { ok: true, start: fit[0].start } : { ok: false, why: "unclear" };
}

export const STALE_REPLY = "The document changed while it was being checked, so the suggestions were dropped. Check again.";
/** A reply is only used if the document still reads as it did when it was sent. */
export const staleReply = (sent: string, current: string): string | null => (sent === current ? null : STALE_REPLY);
