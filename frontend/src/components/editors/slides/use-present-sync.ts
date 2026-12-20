"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { openPresentChannel, type PresentChannel } from "@/lib/present-channel";
import { clampState, type PlayState } from "@/lib/slide-motion";
import type { SlideSnapshot } from "@/lib/slides";

/**
 * Where the presentation is, shared between the presenter's window and the audience window. Each window keeps the state it was told
 * unclamped (the deck may still be loading) and clamps it against its own deck when read. Only the presenter answers `hello`, so a
 * window that opens late catches up; changes made here are posted, changes received are not echoed back.
 */
export function usePresentSync({ fileId, slides, start, role, onEnd }: {
  fileId: string; slides: SlideSnapshot[]; start: number; role: "presenter" | "audience"; onEnd: () => void;
}) {
  const [raw, setRaw] = useState<PlayState>({ slide: start, step: 0 });
  const live = useRef({ slides, raw, onEnd });
  const chan = useRef<PresentChannel | null>(null);
  useEffect(() => { live.current = { slides, raw, onEnd }; });

  useEffect(() => {
    const ch = openPresentChannel(fileId, (m) => {
      if (m.t === "state") { live.current.raw = { slide: m.slide, step: m.step }; setRaw(live.current.raw); }
      else if (m.t === "hello") { if (role === "presenter") { const s = clampState(live.current.slides, live.current.raw); ch.post({ t: "state", ...s }); } }
      else live.current.onEnd();
    });
    chan.current = ch;
    if (role === "audience") ch.post({ t: "hello" });
    const bye = () => ch.post({ t: "end" }); // this window is closing
    window.addEventListener("pagehide", bye);
    return () => { window.removeEventListener("pagehide", bye); ch.close(); chan.current = null; };
  }, [fileId, role]);

  const setState = useCallback((s: PlayState) => {
    const c = clampState(live.current.slides, s);
    live.current.raw = c; setRaw(c);
    chan.current?.post({ t: "state", ...c });
  }, []);
  const end = useCallback(() => chan.current?.post({ t: "end" }), []);
  return { state: clampState(slides, raw), setState, end };
}
