"use client";

import type { HocuspocusProvider } from "@hocuspocus/provider";
import { useMemo, useSyncExternalStore } from "react";
import { seatForUser } from "@/lib/seats";

export interface Peer { id: string; name: string; seat: number; cell?: string; /** Slides: what this person has selected. */ slideSel?: { slideId: string; ids: string[] } }

const MAX_SEL = 500;
function readSlideSel(v: unknown): Peer["slideSel"] {
  if (typeof v !== "object" || v === null) return undefined;
  const { slideId, ids } = v as { slideId?: unknown; ids?: unknown };
  if (typeof slideId !== "string" || !Array.isArray(ids)) return undefined;
  return { slideId, ids: ids.filter((i): i is string => typeof i === "string").slice(0, MAX_SEL) };
}

/** One entry per other person in an awareness state (several tabs collapse). */
export function peersFrom(a: { clientID: number; getStates(): Map<number, Record<string, unknown>> }): Peer[] {
  const byId = new Map<string, Peer>();
  a.getStates().forEach((state, clientId) => {
    const u = state.user as { id?: string; name?: string } | undefined;
    if (clientId === a.clientID || !(u?.id ?? u?.name)) return;
    const id = (u.id ?? u.name) as string; // scripted peers set only a name
    byId.set(id, { id, name: u.name ?? "Someone", seat: seatForUser(id), cell: typeof state.cell === "string" ? state.cell : undefined, slideSel: readSlideSel(state.slideSel) });
  });
  return [...byId.values()];
}

/** Who else has this document open, from Yjs awareness. One entry per person (several tabs collapse). */
export function usePeers(provider: HocuspocusProvider | undefined): Peer[] {
  const store = useMemo(() => {
    const box = { snapshot: [] as Peer[] };
    const read = () => (provider?.awareness ? peersFrom(provider.awareness as never) : []);
    return {
      subscribe(cb: () => void) {
        const a = provider?.awareness;
        const onChange = () => { box.snapshot = read(); cb(); };
        box.snapshot = read();
        a?.on("change", onChange);
        return () => a?.off("change", onChange);
      },
      get: () => box.snapshot,
    };
  }, [provider]);
  return useSyncExternalStore(store.subscribe, store.get, () => []);
}
