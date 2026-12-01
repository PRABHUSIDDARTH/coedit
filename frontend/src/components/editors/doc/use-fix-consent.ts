"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { CouncilConfig } from "@/api/council";
import { giveConsent } from "@/api/fix";
import { needsConsent } from "./fix-consent";

/** Puts the consent dialog in front of `check` whenever the server would refuse without it. */
export function useFixConsent(config: CouncilConfig | undefined, check: () => void) {
  const queries = useQueryClient();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const refresh = () => queries.invalidateQueries({ queryKey: ["council-config"] });

  return {
    open: open && !!config?.fix_notice,
    busy,
    error,
    /** Use for every control that starts a check. */
    start: () => {
      if (!needsConsent(config)) return check();
      setError("");
      setOpen(true);
    },
    cancel: () => setOpen(false),
    agree: async () => {
      if (!config?.fix_notice) return;
      setBusy(true);
      setError("");
      try {
        await giveConsent(config.fix_notice);
        setOpen(false);
        check();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Your answer could not be saved.");
      } finally {
        setBusy(false);
        void refresh(); // the notice may be a newer one by now
      }
    },
  };
}
