"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { advance, animSteps, clampState, entranceKeyframes, hiddenIds, MOTION_MS, prefersReducedMotion, retreat, transitionKeyframes, withoutAnimations, type PlayState } from "@/lib/slide-motion";
import type { SlideTheme } from "@/lib/slide-themes";
import { SLIDE_H, SLIDE_W, type SlideSnapshot } from "@/lib/slides";
import { SlideView } from "./slide-view";

function play(node: Element | null | undefined, frames: Keyframe[], ms: number) {
  if (node && frames.length && typeof node.animate === "function") node.animate(frames, { duration: ms, easing: "ease-out", fill: "both" });
}

/**
 * Full-screen presenting. Arrow keys, space or a click advance (one animation, then the next slide); Escape leaves. Works for viewers too.
 * Uncontrolled by default; pass `state` and `onState` to drive it from outside (the presenter view does).
 */
export function Present({ slides, theme, start, onExit, imageUrl, state, onState }: {
  slides: SlideSnapshot[]; theme: SlideTheme; start: number; onExit: () => void; imageUrl?: (id: string) => string;
  state?: PlayState; onState?: (s: PlayState) => void;
}) {
  const [own, setOwn] = useState<PlayState>({ slide: start, step: 0 });
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [reduced] = useState(prefersReducedMotion);
  const root = useRef<HTMLDivElement>(null);
  const slideNode = useRef<HTMLDivElement>(null);
  const nodes = useRef(new Map<string, HTMLElement>());
  const prev = useRef<PlayState | null>(null);
  const jumped = useRef(false); // Home and End cut straight there

  // Under reduced motion there are no animations to click through: every element is shown and a click changes slide.
  const playable = useMemo(() => (reduced ? withoutAnimations(slides) : slides), [slides, reduced]);
  const cur = clampState(playable, state ?? own);
  const last = slides.length - 1;
  const set = (s: PlayState) => { onState?.(s); if (!state) setOwn(s); };

  useEffect(() => {
    const el = root.current;
    el?.focus();
    // A menu that opened this may still hold focus for a moment as it closes; take it back once it has gone.
    const refocus = setTimeout(() => { if (!el?.contains(document.activeElement)) el?.focus(); }, 60);
    void el?.requestFullscreen?.().catch(() => undefined);
    const measure = () => setSize({ w: window.innerWidth, h: window.innerHeight });
    measure();
    window.addEventListener("resize", measure);
    const onFs = () => { if (!document.fullscreenElement) onExit(); };
    document.addEventListener("fullscreenchange", onFs);
    return () => {
      clearTimeout(refocus);
      window.removeEventListener("resize", measure);
      document.removeEventListener("fullscreenchange", onFs);
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const slide = playable[cur.slide];
  const hidden = useMemo(() => (slide ? hiddenIds(slide.elements, cur.step) : new Set<string>()), [slide, cur.step]);

  // Animate what this step brought in, before paint so the new element never flashes fully shown first.
  useLayoutEffect(() => {
    const before = prev.current; prev.current = cur;
    const cut = jumped.current; jumped.current = false;
    if (!before || cut || reduced || !slide) return;
    if (cur.slide > before.slide) play(slideNode.current, transitionKeyframes(slide.transition.kind), slide.transition.ms);
    else if (cur.slide === before.slide && cur.step === before.step + 1) {
      const id = animSteps(slide.elements)[cur.step - 1];
      const kind = slide.elements.find((e) => e.id === id)?.anim?.kind;
      if (id && kind) play(nodes.current.get(id), entranceKeyframes(kind), MOTION_MS.default);
    }
  });

  const go = (dir: 1 | -1) => set((dir === 1 ? advance : retreat)(playable, cur));
  const scale = size.w ? Math.min(size.w / SLIDE_W, size.h / SLIDE_H) : 0.5;
  return (
    <div ref={root} role="dialog" aria-label="Presenting" aria-modal tabIndex={-1} className="fixed inset-0 z-[100] flex items-center justify-center bg-black outline-none"
      onClick={() => {
        // The audience window cannot go full screen on its own (no user gesture at load); its first click does it.
        if (!document.fullscreenElement) void root.current?.requestFullscreen?.().catch(() => undefined);
        go(1);
      }}
      // Nothing typed, copied or pasted while presenting reaches the editor underneath.
      onCopy={(e) => e.stopPropagation()} onCut={(e) => e.stopPropagation()} onPaste={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === "Escape") onExit();
        else if (["ArrowRight", "ArrowDown", "PageDown", " ", "Enter"].includes(e.key)) { e.preventDefault(); go(1); }
        else if (["ArrowLeft", "ArrowUp", "PageUp", "Backspace"].includes(e.key)) { e.preventDefault(); go(-1); }
        else if (e.key === "Home") { jumped.current = true; set({ slide: 0, step: 0 }); }
        else if (e.key === "End") { jumped.current = true; set(clampState(playable, { slide: last, step: Number.MAX_SAFE_INTEGER })); }
      }}>
      {slide && (
        <div ref={slideNode}>
          <SlideView slide={slide} theme={theme} scale={scale} imageUrl={imageUrl} hidden={hidden}
            elementRef={(id, n) => { if (n) nodes.current.set(id, n); else nodes.current.delete(id); }} />
        </div>
      )}
      <div className="pointer-events-none absolute bottom-3 right-4 rounded bg-black/50 px-2 py-0.5 text-xs text-white/80" aria-live="polite">{cur.slide + 1} / {slides.length}</div>
    </div>
  );
}
