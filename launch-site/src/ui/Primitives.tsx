import { useEffect, useRef, type ReactNode } from "react";
import { GITHUB_URL, PORTFOLIO_URL, reducedMotion } from "../lib/env";

/** Lightweight magnetic behaviour (plain pointer math, no library) for the initial bundle. */
function useMagnet<T extends HTMLElement>(strength = 0.35) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || reducedMotion() || window.matchMedia("(hover: none)").matches) return;
    const move = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      const x = (e.clientX - (r.left + r.width / 2)) * strength;
      const y = (e.clientY - (r.top + r.height / 2)) * strength;
      el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    };
    const leave = () => {
      el.style.transform = "";
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerleave", leave);
    return () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerleave", leave);
    };
  }, [strength]);
  return ref;
}

export function PortfolioPill({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
  const ref = useMagnet<HTMLAnchorElement>();
  return (
    <a ref={ref} className={`pill pill-primary pill-${size} magnetic`} href={PORTFOLIO_URL} target="_blank" rel="noopener">
      View Portfolio
      <Arrow />
    </a>
  );
}

export function GithubPill({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
  return (
    <a className={`pill pill-ghost pill-${size}`} href={GITHUB_URL} target="_blank" rel="noopener">
      View on GitHub
    </a>
  );
}

export function Arrow() {
  return (
    <svg className="pill-arrow" width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
      <path d="M3 11 L11 3 M5 3 H11 V9" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

/** Small Geist Mono tag naming the motion library a section demonstrates. */
export function Tag({ children }: { children: ReactNode }) {
  return (
    <span className="lib-tag mono">
      <span className="sr-only">Motion library: </span>
      <span className="lib-dot" aria-hidden="true" />
      {children}
    </span>
  );
}

export function SectionHead({
  index,
  tag,
  title,
  children,
}: {
  index: string;
  tag: string;
  title: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="sec-head">
      <div className="sec-meta">
        <span className="mono sec-index">{index}</span>
        <Tag>{tag}</Tag>
      </div>
      <h2 className="sec-title">{title}</h2>
      {children ? <p className="sec-lede">{children}</p> : null}
    </header>
  );
}

/** Pre-rendered transparent glass mark (exported from the R3F scene). */
export function MarkPicture({ className = "", eager = false }: { className?: string; eager?: boolean }) {
  return (
    <picture className={className}>
      <source type="image/webp" srcSet="/img/mark.webp 1x, /img/mark@2x.webp 2x" />
      <img
        src="/img/mark.png"
        srcSet="/img/mark.png 1x, /img/mark@2x.png 2x"
        width={640}
        height={640}
        alt="The Coedit mark: two thick glass arcs facing each other like brackets"
        loading={eager ? "eager" : "lazy"}
        decoding="async"
        {...(eager ? { fetchPriority: "high" as const } : {})}
      />
    </picture>
  );
}

/** Static stand-in for the 3D backdrop: dark panel, large wordmark and a few UI lines. */
export function WordmarkPanel({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`wm-panel${compact ? " wm-compact" : ""}`} aria-hidden="true">
      <div className="wm-ui wm-ui-top mono">
        <span>launch-notes</span>
        <span className="wm-dot" />
        <span>2 editing</span>
      </div>
      <div className="wm-word">Coedit</div>
      <div className="wm-ui wm-ui-bottom">
        <span className="wm-bar" style={{ width: "38%" }} />
        <span className="wm-bar" style={{ width: "24%" }} />
        <span className="wm-bar wm-bar-accent" style={{ width: "9%" }} />
      </div>
    </div>
  );
}
