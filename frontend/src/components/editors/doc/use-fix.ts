"use client";

import type { Editor } from "@tiptap/core";
import { useRef, useState } from "react";
import { requestFixes } from "@/api/fix";
import { acceptAll, acceptOne, reject, skippedText, textMap, toItems, type Outcome } from "@/lib/fix";
import type { FixState } from "./fix-panel";

/** State of the Fix mistakes panel for one editor. A late reply to an older request is ignored. */
export function useFix(fileId: string, editor: Editor | null) {
  const [state, setState] = useState<FixState | null>(null); // null: the panel is closed
  const [notice, setNotice] = useState("");
  const latest = useRef(0);

  const check = async () => {
    if (!editor) return;
    const request = ++latest.current;
    setNotice("");
    setState({ phase: "loading" });
    try {
      const result = await requestFixes(fileId, textMap(editor.state.doc).text);
      if (request === latest.current) setState({ phase: "ready", items: toItems(result.changes), model: result.model, truncated: result.truncated });
    } catch (err) {
      if (request === latest.current) setState({ phase: "error", message: err instanceof Error ? err.message : "The check failed." });
    }
  };
  const take = (accept: (items: Extract<FixState, { phase: "ready" }>["items"]) => Outcome) => {
    if (state?.phase !== "ready") return;
    const outcome = accept(state.items);
    setState({ ...state, items: outcome.items });
    setNotice(skippedText(outcome.skipped));
  };

  return {
    state,
    notice,
    check,
    accept: (id: string) => take((items) => acceptOne(editor!, items, id)),
    acceptAll: () => take((items) => acceptAll(editor!, items)),
    reject: (id: string) => take((items) => ({ items: reject(items, id), skipped: 0 })),
    close: () => { latest.current++; setState(null); },
  };
}
