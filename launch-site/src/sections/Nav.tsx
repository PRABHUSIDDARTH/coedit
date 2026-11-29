import { useEffect, useRef, useState } from "react";
import { reducedMotion, whenIdle } from "../lib/env";
import { GithubPill, PortfolioPill } from "../ui/Primitives";

export function LogoMark({ size = 22 }: { size?: number }) {
  // Exact supplied paths, flat fill for the small nav logo.
  return (
    <svg width={size} height={size} viewBox="0 0 256 256" aria-hidden="true">
      <path d="M84.89,208.44 A102,102 0 0 1 84.89,23.56 A20,20 0 0 1 101.8,59.81 A62,62 0 0 0 101.8,172.19 A20,20 0 0 1 84.89,208.44 Z" fill="#ededea" />
      <path d="M171.11,47.56 A102,102 0 0 1 171.11,232.44 A20,20 0 0 1 154.2,196.19 A62,62 0 0 0 154.2,83.81 A20,20 0 0 1 171.11,47.56 Z" fill="#ededea" />
    </svg>
  );
}

export function Nav() {
  const ref = useRef<HTMLElement>(null);
  const [tagsOn, setTagsOn] = useState(() => document.documentElement.classList.contains("tags-on"));

  useEffect(() => {
    document.documentElement.classList.toggle("tags-on", tagsOn);
    try {
      localStorage.setItem("coedit-tags", tagsOn ? "on" : "off");
    } catch {
      /* storage unavailable */
    }
  }, [tagsOn]);

  // Hide-on-scroll, animated with Motion's vanilla animate(), loaded after idle.
  useEffect(() => {
    if (reducedMotion()) return;
    let off = () => {};
    whenIdle(async () => {
      const { animate } = await import("motion");
      const nav = ref.current;
      if (!nav) return;
      let last = window.scrollY;
      let hidden = false;
      const onScroll = () => {
        const y = window.scrollY;
        const dy = y - last;
        if (Math.abs(dy) < 6) return;
        const hide = dy > 0 && y > 160 && !nav.contains(document.activeElement);
        last = y;
        if (hide === hidden) return;
        hidden = hide;
        animate(nav, { y: hide ? "-130%" : "0%" }, { duration: 0.5, ease: [0.16, 1, 0.3, 1] });
      };
      window.addEventListener("scroll", onScroll, { passive: true });
      const onFocus = () => {
        if (hidden) {
          hidden = false;
          animate(nav, { y: "0%" }, { duration: 0.3 });
        }
      };
      nav.addEventListener("focusin", onFocus);
      off = () => {
        window.removeEventListener("scroll", onScroll);
        nav.removeEventListener("focusin", onFocus);
      };
    });
    return () => off();
  }, []);

  return (
    <header className="nav-wrap">
      <nav ref={ref} className="nav" aria-label="Primary">
        <a className="nav-logo" href="#top">
          <LogoMark />
          <span>Coedit</span>
          <span className="nav-status mono">early preview</span>
          <span className="sr-only">, back to top</span>
        </a>
        <div className="nav-actions">
          <button
            type="button"
            className="tag-toggle mono"
            aria-pressed={tagsOn}
            onClick={() => setTagsOn((v) => !v)}
            title="Show or hide the motion-library tags on every section"
          >
            <span className="tt-dot" aria-hidden="true" />
            <span className="tt-long">library tags</span>
            <span className="tt-short">tags</span>
            <span className="tt-state">{tagsOn ? "on" : "off"}</span>
          </button>
          <span className="nav-gh">
            <GithubPill size="sm" />
          </span>
          <PortfolioPill size="sm" />
        </div>
      </nav>
    </header>
  );
}
