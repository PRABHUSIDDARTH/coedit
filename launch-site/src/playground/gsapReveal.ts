import { gsap } from "gsap";

export function revealGsap(card: HTMLElement) {
  return gsap.fromTo(
    card,
    { yPercent: 30, opacity: 0, clipPath: "inset(100% 0% 0% 0% round 20px)" },
    { yPercent: 0, opacity: 1, clipPath: "inset(0% 0% 0% 0% round 20px)", duration: 1.1, ease: "expo.out" },
  );
}
