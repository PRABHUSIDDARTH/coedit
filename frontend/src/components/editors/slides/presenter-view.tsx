"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { advance, clampState, hiddenIds, prefersReducedMotion, retreat, withoutAnimations, type PlayState } from "@/lib/slide-motion";
import type { SlideTheme } from "@/lib/slide-themes";
import type { SlideSnapshot } from "@/lib/slides";
import { SlideView } from "./slide-view";
import { usePresentSync } from "./use-present-sync";

const clock = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

/** The presenter's screen: what the audience sees, the next slide, the speaker notes, a timer and the count. */
export function PresenterView({ slides, theme, state, onState, onExit, imageUrl }: {
  slides: SlideSnapshot[]; theme: SlideTheme; state: PlayState; onState: (s: PlayState) => void; onExit: () => void; imageUrl?: (id: string) => string;
}) {
  // Same as the audience window: with reduced motion there are no animation steps.
  const [reduced] = useState(prefersReducedMotion);
  const play = useMemo(() => (reduced ? withoutAnimations(slides) : slides), [slides, reduced]);
  const cur = clampState(play, state);
  const slide = play[cur.slide];
  const next = play[cur.slide + 1];
  const root = useRef<HTMLDivElement>(null);
  const startedAt = useRef(0);
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const el = root.current;
    el?.focus();
    // A menu that opened this may still hold focus for a moment as it closes; take it back once it has gone.
    const t = setTimeout(() => { if (!el?.contains(document.activeElement)) el?.focus(); }, 60);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    startedAt.current = Date.now();
    const t = setInterval(() => setElapsed(Math.floor((Date.now() - startedAt.current) / 1000)), 500);
    return () => clearInterval(t);
  }, []);
  const go = (dir: 1 | -1) => onState((dir === 1 ? advance : retreat)(play, cur));
  const none = () => {};

  return (
    <div ref={root} role="dialog" aria-label="Presenter view" tabIndex={-1} className="fixed inset-0 z-[100] flex flex-col gap-3 overflow-auto bg-neutral-950 p-4 text-white outline-none"
      onCopy={(e) => e.stopPropagation()} onCut={(e) => e.stopPropagation()} onPaste={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        e.stopPropagation(); // nothing typed here reaches the editor underneath
        if ((e.key === "Enter" || e.key === " ") && (e.target as Element).closest("button")) return; // that is the button's own press
        if (e.key === "Escape") onExit();
        else if (["ArrowRight", "ArrowDown", "PageDown", " ", "Enter"].includes(e.key)) { e.preventDefault(); go(1); }
        else if (["ArrowLeft", "ArrowUp", "PageUp", "Backspace"].includes(e.key)) { e.preventDefault(); go(-1); }
      }}>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-medium" aria-live="polite">Slide {cur.slide + 1} of {slides.length}</span>
        <span className="font-mono tabular-nums" aria-label="Elapsed time">{clock(elapsed)}</span>
        <Button type="button" size="sm" variant="outline" className="text-foreground" onClick={() => { startedAt.current = Date.now(); setElapsed(0); }}>Reset timer</Button>
        <span className="flex-1" />
        <Button type="button" size="sm" variant="outline" className="text-foreground" onClick={() => go(-1)}>Previous</Button>
        <Button type="button" size="sm" variant="outline" className="text-foreground" onClick={() => go(1)}>Next</Button>
        <Button type="button" size="sm" onClick={onExit}>End presentation</Button>
      </div>
      <div className="flex min-h-0 flex-1 flex-wrap items-start gap-4">
        <div data-testid="current-slide" className="shrink-0 ring-1 ring-white/20">
          {slide && <SlideView slide={slide} theme={theme} scale={0.55} imageUrl={imageUrl} hidden={hiddenIds(slide.elements, cur.step)} elementRef={none} />}
        </div>
        <div className="flex min-w-64 flex-1 flex-col gap-3">
          <div>
            <div className="mb-1 text-xs uppercase tracking-wide text-white/60">Next slide</div>
            {next
              ? <div data-testid="next-slide" className="inline-block ring-1 ring-white/20"><SlideView slide={next} theme={theme} scale={0.25} imageUrl={imageUrl} /></div>
              : <div className="text-sm text-white/70">End of slides</div>}
          </div>
          <section aria-label="Speaker notes" className="min-h-24 flex-1 overflow-auto whitespace-pre-wrap rounded border border-white/20 p-3 text-base leading-relaxed">
            {slide?.notes || <span className="text-white/50">No notes for this slide.</span>}
          </section>
        </div>
      </div>
    </div>
  );
}

/** The presenter's window: the view plus the link to the audience window. Exiting here ends the audience window too. */
export function PresenterSession({ fileId, slides, theme, start, onExit, imageUrl }: {
  fileId: string; slides: SlideSnapshot[]; theme: SlideTheme; start: number; onExit: () => void; imageUrl?: (id: string) => string;
}) {
  const { state, setState, end } = usePresentSync({ fileId, slides, start, role: "presenter", onEnd: onExit });
  return <PresenterView slides={slides} theme={theme} state={state} onState={setState} onExit={() => { end(); onExit(); }} imageUrl={imageUrl} />;
}
