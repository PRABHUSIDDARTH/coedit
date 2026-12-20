"use client";

import { useMemo, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { getTheme } from "@/lib/slide-themes";
import { readDeck, readTheme } from "@/lib/slides";

/** The deck and its theme, re-read on any change to the document (and to the undo stacks, when a history is given). */
export function useDeck(doc: Y.Doc, history?: Y.UndoManager) {
  const store = useMemo(() => {
    let version = 0;
    return {
      subscribe(cb: () => void) {
        const bump = () => { version++; cb(); };
        // meta too: it holds the theme, which anyone in the deck may switch
        const order = doc.getArray("order"), slides = doc.getMap("slides"), meta = doc.getMap("meta");
        order.observe(bump); slides.observeDeep(bump); meta.observe(bump);
        history?.on("stack-item-added", bump); history?.on("stack-item-popped", bump); history?.on("stack-cleared", bump);
        return () => { order.unobserve(bump); slides.unobserveDeep(bump); meta.unobserve(bump); history?.off("stack-item-added", bump); history?.off("stack-item-popped", bump); history?.off("stack-cleared", bump); };
      },
      get: () => version,
    };
  }, [doc, history]);
  const version = useSyncExternalStore(store.subscribe, store.get, () => 0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const deck = useMemo(() => readDeck(doc), [doc, version]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const theme = useMemo(() => getTheme(readTheme(doc)), [doc, version]);
  return { deck, theme };
}
