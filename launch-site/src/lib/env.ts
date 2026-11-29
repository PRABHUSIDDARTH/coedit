// Environment detection shared by every section. Kept tiny: it ships in the initial bundle.
export const reducedMotion = (): boolean =>
  typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export const isMobile = (): boolean =>
  typeof window !== "undefined" && window.matchMedia("(max-width: 768px)").matches;

let webgl: boolean | null = null;
export function hasWebGL(): boolean {
  if (webgl !== null) return webgl;
  try {
    const c = document.createElement("canvas");
    webgl = !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    webgl = false;
  }
  return webgl;
}

/** Media query used by every pinned / scrubbed GSAP effect. */
export const MOTION_DESKTOP = "(min-width: 769px) and (prefers-reduced-motion: no-preference)";
export const MOTION_ANY = "(prefers-reduced-motion: no-preference)";

export const PORTFOLIO_URL = "https://prabhusiddarth.dev";
export const GITHUB_URL = "https://github.com/PRABHUSIDDARTH/coedit";

export function whenIdle(cb: () => void, timeout = 1500) {
  const w = window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number };
  if (w.requestIdleCallback) w.requestIdleCallback(cb, { timeout });
  else setTimeout(cb, 200);
}
