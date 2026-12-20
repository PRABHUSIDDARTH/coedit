"use client";

import { useEffect, useRef, useState } from "react";
import type { SlideTheme } from "@/lib/slide-themes";
import { SLIDE_H, SLIDE_W, type SlideSnapshot } from "@/lib/slides";
import { SlideView } from "./slide-view";

/** Full-screen presenting. Arrow keys, space or a click advance; Escape leaves. Works for viewers too. */
export function Present({ slides, theme, start, onExit, imageUrl }: { slides: SlideSnapshot[]; theme: SlideTheme; start: number; onExit: () => void; imageUrl?: (id: string) => string }) {
  const [i, setI] = useState(Math.min(start, slides.length - 1));
  const [size, setSize] = useState({ w: 0, h: 0 });
  const root = useRef<HTMLDivElement>(null);
  const last = slides.length - 1;
  const go = (n: number) => setI((c) => Math.max(0, Math.min(last, c + n)));

  useEffect(() => {
    const el = root.current;
    el?.focus();
    void el?.requestFullscreen?.().catch(() => undefined);
    const measure = () => setSize({ w: window.innerWidth, h: window.innerHeight });
    measure();
    window.addEventListener("resize", measure);
    const onFs = () => { if (!document.fullscreenElement) onExit(); };
    document.addEventListener("fullscreenchange", onFs);
    return () => {
      window.removeEventListener("resize", measure);
      document.removeEventListener("fullscreenchange", onFs);
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const slide = slides[Math.min(i, last)];
  const scale = size.w ? Math.min(size.w / SLIDE_W, size.h / SLIDE_H) : 0.5;
  return (
    <div ref={root} role="dialog" aria-label="Presenting" aria-modal tabIndex={-1} className="fixed inset-0 z-[100] flex items-center justify-center bg-black outline-none"
      onClick={() => go(1)}
      onKeyDown={(e) => {
        if (e.key === "Escape") onExit();
        else if (["ArrowRight", "ArrowDown", "PageDown", " ", "Enter"].includes(e.key)) { e.preventDefault(); go(1); }
        else if (["ArrowLeft", "ArrowUp", "PageUp", "Backspace"].includes(e.key)) { e.preventDefault(); go(-1); }
        else if (e.key === "Home") setI(0);
        else if (e.key === "End") setI(last);
      }}>
      {slide && <SlideView slide={slide} theme={theme} scale={scale} imageUrl={imageUrl} />}
      <div className="pointer-events-none absolute bottom-3 right-4 rounded bg-black/50 px-2 py-0.5 text-xs text-white/80" aria-live="polite">{i + 1} / {slides.length}</div>
    </div>
  );
}
