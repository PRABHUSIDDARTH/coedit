"use client";

import type { Editor } from "@tiptap/core";
import { useRef, useState } from "react";
import { requestFixes } from "@/api/fix";
import { acceptAll, acceptOne, outcomeText, reject, staleReply, textMap, toItems, type Outcome } from "@/lib/fix";
import type { FixState } from "./fix-panel";

/** State of the Fix mistakes panel for one editor. A late reply to an older request is ignored. */
export function useFix(fileId: string, editor: Editor | null, provider: string | null, onFailed?: () => void) {
  const [state, setState] = useState<FixState | null>(null); // null: the panel is closed
  const [notice, setNotice] = useState("");
  const latest = useRef(0);

  const check = async () => {
    if (!editor) return;
    const request = ++latest.current;
    setNotice("");
    setState({ phase: "loading" });
    try {
      const sent = textMap(editor.state.doc).text;
      const result = await requestFixes(fileId, sent, provider);
      if (request !== latest.current) return; // superseded, or the panel was closed
      const stale = staleReply(sent, textMap(editor.state.doc).text);
      setState(stale ? { phase: "error", message: stale } : { phase: "ready", items: toItems(result.changes, sent), model: result.model, truncated: result.truncated, sentTo: result.data_left_system ? result.backend : null });
    } catch (err) {
      onFailed?.(); // the server's settings or notice may have changed since the page loaded
      if (request === latest.current) setState({ phase: "error", message: err instanceof Error ? err.message : "The check failed." });
    }
  };
  const take = (accept: (items: Extract<FixState, { phase: "ready" }>["items"]) => Outcome) => {
    if (state?.phase !== "ready") return;
    const outcome = accept(state.items);
    setState({ ...state, items: outcome.items });
    setNotice(outcomeText(outcome.why));
  };

  return {
    state,
    notice,
    check,
    accept: (id: string) => take((items) => acceptOne(editor!, items, id)),
    acceptAll: () => take((items) => acceptAll(editor!, items)),
    reject: (id: string) => take((items) => ({ items: reject(items, id), skipped: 0, why: [] })),
    close: () => { latest.current++; setState(null); },
  };
}
