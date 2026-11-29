import { animate } from "motion";

export function revealMotion(card: HTMLElement) {
  return animate(
    card,
    {
      transform: ["translateY(30%)", "translateY(0%)"],
      opacity: [0, 1],
      clipPath: ["inset(100% 0% 0% 0% round 20px)", "inset(0% 0% 0% 0% round 20px)"],
    },
    { duration: 1.1, ease: [0.16, 1, 0.3, 1] },
  );
}
