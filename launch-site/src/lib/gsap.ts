import type { gsap as GsapType } from "gsap";
import type { ScrollTrigger as ScrollTriggerType } from "gsap/ScrollTrigger";
import type { SplitText as SplitTextType } from "gsap/SplitText";

export type GsapKit = {
  gsap: typeof GsapType;
  ScrollTrigger: typeof ScrollTriggerType;
  SplitText: typeof SplitTextType;
};

let kit: Promise<GsapKit> | null = null;

/** GSAP core + ScrollTrigger + SplitText, loaded on demand (never in the initial bundle). */
export function loadGsap(): Promise<GsapKit> {
  kit ??= Promise.all([import("gsap"), import("gsap/ScrollTrigger"), import("gsap/SplitText")]).then(
    ([g, st, sp]) => {
      const gsap = g.gsap;
      gsap.registerPlugin(st.ScrollTrigger, sp.SplitText);
      gsap.defaults({ ease: "expo.out" });
      return { gsap, ScrollTrigger: st.ScrollTrigger, SplitText: sp.SplitText };
    },
  );
  return kit;
}

let refreshTimer = 0;
/** Debounced ScrollTrigger.refresh, called whenever a lazy section mounts and changes layout. */
export function requestRefresh() {
  if (!kit) return;
  window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(() => {
    kit!.then(({ ScrollTrigger }) => ScrollTrigger.refresh());
  }, 120);
}

let lenisStarted = false;
/** Lenis synced to the GSAP ticker. Skipped entirely under prefers-reduced-motion. */
export async function startSmoothScroll() {
  if (lenisStarted || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  lenisStarted = true;
  const [{ default: Lenis }, { gsap, ScrollTrigger }] = await Promise.all([import("lenis"), loadGsap()]);
  const lenis = new Lenis({ lerp: 0.11, smoothWheel: true });
  lenis.on("scroll", ScrollTrigger.update);
  gsap.ticker.add((time) => lenis.raf(time * 1000));
  gsap.ticker.lagSmoothing(0);
  (window as Window & { __lenis?: unknown }).__lenis = lenis;
}
