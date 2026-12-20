"use client";

import type { HocuspocusProvider } from "@hocuspocus/provider";
import { useEffect, useRef } from "react";

const MAX_TEXT = 200;
const MAX_NAME = 80;
const NONE = -1;
let counter = Date.now();

/**
 * Tell the other editors what this client just did to the sheet's rows or columns ("inserted 2 rows
 * above row 7"), through awareness. Awareness is ephemeral: someone who is offline, or joins later, is
 * not told. A structural change can race with what a peer is typing, so the note lets them look again.
 */
export function publishStructureNote(provider: { setAwarenessField(name: string, value: unknown): void } | undefined, text: string): void {
  provider?.setAwarenessField("structure", { n: ++counter, text: text.slice(0, MAX_TEXT) });
}

/**
 * New notes in an awareness state. `seen` (one per listener) holds the last note number per client: a
 * client seen for the first time is only recorded, so a note that was already there is not replayed;
 * after that a changed number is a new note. This client's own note is skipped. Reads every field
 * defensively: awareness comes from other people's browsers.
 */
export function readStructureNotes(states: ReadonlyMap<number, Record<string, unknown>>, selfClientId: number, seen: Map<number, number>): { who: string; text: string }[] {
  const notes: { who: string; text: string }[] = [];
  for (const id of [...seen.keys()]) if (!states.has(id)) seen.delete(id);
  states.forEach((state, id) => {
    if (id === selfClientId || typeof state !== "object" || state === null) return;
    const st = state.structure;
    const note = typeof st === "object" && st !== null && !Array.isArray(st) ? (st as { n?: unknown; text?: unknown }) : null;
    const n = note && typeof note.n === "number" && Number.isFinite(note.n) && typeof note.text === "string" && note.text ? note.n : null;
    if (!seen.has(id)) { seen.set(id, n ?? NONE); return; }
    if (n === null || n === seen.get(id)) return;
    seen.set(id, n);
    const user = state.user as { name?: unknown } | null | undefined;
    const name = user && typeof user === "object" && typeof user.name === "string" && user.name ? user.name.slice(0, MAX_NAME) : "Someone";
    notes.push({ who: name, text: (note!.text as string).slice(0, MAX_TEXT) });
  });
  return notes;
}

/** Call `onNote` once for each note another editor publishes while this component is mounted. */
export function useStructureNotices(provider: HocuspocusProvider | undefined, onNote: (who: string, text: string) => void): void {
  const cb = useRef(onNote);
  useEffect(() => { cb.current = onNote; });
  useEffect(() => {
    const a = provider?.awareness;
    if (!a) return;
    const seen = new Map<number, number>();
    const read = () => { for (const n of readStructureNotes(a.getStates() as Map<number, Record<string, unknown>>, a.clientID, seen)) cb.current(n.who, n.text); };
    read();
    a.on("change", read);
    return () => a.off("change", read);
  }, [provider]);
}
