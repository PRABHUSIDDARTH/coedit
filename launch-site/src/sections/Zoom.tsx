import { useEffect, useRef } from "react";
import { MOTION_ANY, MOTION_DESKTOP } from "../lib/env";
import { loadGsap } from "../lib/gsap";
import { SectionHead } from "../ui/Primitives";
import { DocsScreen } from "../ui/Screens";

/**
 * Stage is 1600x1000 (16:10). The screen sits at x 160..1440, y 80..880 (80% x 80%).
 * Anchors are computed from the fixed region percentages of DocsScreen.
 */
const SX = 160;
const SY = 80;
const SW = 1280;
const SH = 800;
const at = (px: number, py: number) => [SX + SW * px, SY + SH * py] as const;

const CALLOUTS = [
  { n: "01", label: "Live cursors and presence", anchor: at(0.3, 0.33), box: [28, 26], align: "start" },
  { n: "02", label: "Fix mistakes panel", anchor: at(0.82, 0.3), box: [1572, 26], align: "end" },
  { n: "03", label: "Inline comments", anchor: at(0.47, 0.6), box: [28, 974], align: "start" },
  { n: "04", label: "AI council", anchor: at(0.82, 0.8), box: [1572, 974], align: "end" },
] as const;

export default function Zoom() {
  const root = useRef<HTMLElement>(null);

  useEffect(() => {
    let revert = () => {};
    let cancelled = false;
    loadGsap().then(({ gsap }) => {
      const el = root.current;
      if (cancelled || !el) return;
      const mm = gsap.matchMedia();
      const shot = el.querySelector(".zoom-shot");
      const lines = el.querySelectorAll(".zoom-line");
      const dots = el.querySelectorAll(".zoom-dot");
      const labels = el.querySelectorAll(".zoom-label");
      mm.add(MOTION_DESKTOP, () => {
        gsap.set(lines, { strokeDashoffset: 1 });
        gsap.set([dots, labels], { opacity: 0 });
        const tl = gsap.timeline({
          defaults: { ease: "none" },
          scrollTrigger: { trigger: el, start: "top top", end: "+=220%", pin: true, scrub: 0.8, refreshPriority: 9 },
        });
        tl.fromTo(el.querySelector(".zoom-inner"), { opacity: 0 }, { opacity: 1, duration: 0.08 }, 0)
          .fromTo(el.querySelector(".zoom-head"), { opacity: 1, y: 0 }, { opacity: 0, y: -40, duration: 0.14 }, 0.1)
          .fromTo(shot, { opacity: 0 }, { opacity: 1, duration: 0.1 }, 0.2)
          .fromTo(shot, { scale: 0.5, yPercent: 30, rotateX: 16 }, { scale: 1, yPercent: 0, rotateX: 0, duration: 0.3, ease: "power3.out" }, 0.2);
        CALLOUTS.forEach((_, i) => {
          const t = 0.5 + i * 0.11;
          tl.to(dots[i], { opacity: 1, duration: 0.03 }, t)
            .to(lines[i], { strokeDashoffset: 0, duration: 0.1, ease: "power2.inOut" }, t)
            .to(labels[i], { opacity: 1, duration: 0.05 }, t + 0.07);
        });
        tl.to({}, { duration: 0.12 });
      });
      mm.add(`${MOTION_ANY} and (max-width: 768px)`, () => {
        gsap.from(shot, { opacity: 0, y: 40, duration: 1.1, scrollTrigger: { trigger: shot, start: "top 85%" } });
      });
      revert = () => mm.revert();
    });
    return () => {
      cancelled = true;
      revert();
    };
  }, []);

  return (
    <section ref={root} className="zoom sec" aria-labelledby="zoom-title">
      <div className="zoom-inner">
        <div className="zoom-head">
          <SectionHead index="03" tag="GSAP ScrollTrigger" title={<span id="zoom-title">One document. Every mind in it.</span>}>
            Scroll into the editor: presence, suggestions you accept or reject, comments and the council, in one place.
          </SectionHead>
        </div>
        <div className="zoom-stage">
          <div className="zoom-shot">
            <DocsScreen />
          </div>
          <svg className="zoom-svg" viewBox="0 0 1600 1000" preserveAspectRatio="none" aria-hidden="true">
            {CALLOUTS.map((c) => {
              const [ax, ay] = c.anchor;
              const [bx, by] = c.box;
              const midX = c.align === "start" ? bx + 260 : bx - 260;
              return (
                <g key={c.n}>
                  <path className="zoom-line" pathLength={1} d={`M${midX} ${by} L${ax} ${by} L${ax} ${ay}`} vectorEffect="non-scaling-stroke" />
                  <circle className="zoom-dot" cx={ax} cy={ay} r={7} />
                </g>
              );
            })}
          </svg>
          {CALLOUTS.map((c) => (
            <span
              key={c.n}
              className={`zoom-label mono zl-${c.align} ${c.box[1] > 500 ? "zl-bottom" : "zl-top"}`}
              style={{ left: `${(c.box[0] / 1600) * 100}%`, top: `${(c.box[1] / 1000) * 100}%` }}
            >
              <b>{c.n}</b> {c.label}
            </span>
          ))}
        </div>
        <ol className="zoom-list mono" aria-label="Callouts">
          {CALLOUTS.map((c) => (
            <li key={c.n}>
              <b>{c.n}</b> {c.label}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
