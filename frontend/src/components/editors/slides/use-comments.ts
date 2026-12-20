import { useMemo, useRef, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { readComments, type DeckComment } from "@/lib/slide-comments";

/** The deck's comments, re-read only when something under the `comments` array changed. */
export function useComments(doc: Y.Doc): DeckComment[] {
  const version = useRef(0);
  const arr = doc.getArray("comments");
  const v = useSyncExternalStore(
    (cb) => { const on = () => { version.current++; cb(); }; arr.observeDeep(on); return () => arr.unobserveDeep(on); },
    () => version.current,
    () => 0,
  );
  // eslint-disable-next-line react-hooks/exhaustive-deps -- `v` is the change counter
  return useMemo(() => readComments(doc), [doc, v]);
}
