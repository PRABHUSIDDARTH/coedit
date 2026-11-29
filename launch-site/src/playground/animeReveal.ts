import { animate } from "animejs";

export function revealAnime(card: HTMLElement) {
  return animate(card, {
    translateY: ["30%", "0%"],
    opacity: [0, 1],
    clipPath: ["inset(100% 0% 0% 0% round 20px)", "inset(0% 0% 0% 0% round 20px)"],
    duration: 1100,
    ease: "outExpo",
  });
}
