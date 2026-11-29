import { useEffect, useRef, useState, type ComponentType } from "react";
import { MOTION_DESKTOP } from "../lib/env";
import { loadGsap } from "../lib/gsap";
import { SectionHead } from "../ui/Primitives";
import { CanvasScreen, CouncilScreen, DocsScreen, FixScreen, SheetScreen, SIMULATED_LABEL, SurveyScreen } from "../ui/Screens";

const ITEMS: { name: string; caption: string; C: ComponentType }[] = [
  { name: "Docs", caption: "docs · multi-user editing, live sync, comments", C: DocsScreen },
  { name: "Sheets", caption: "sheets · realtime, multi-user, live sync", C: SheetScreen },
  { name: "Canvas", caption: "canvas · single-user drawing board", C: CanvasScreen },
  { name: "Council", caption: "council · draft, critique, synthesise; seats may share one model", C: CouncilScreen },
  { name: "Founder survey", caption: SIMULATED_LABEL, C: SurveyScreen },
  { name: "Fix mistakes", caption: "docLM · suggest_edits · accept or reject", C: FixScreen },
];

export default function Pan() {
  const root = useRef<HTMLElement>(null);
  const [activeIdx, setActiveIdx] = useState(0);

  useEffect(() => {
    let revert = () => {};
    let cancelled = false;
    loadGsap().then(({ gsap }) => {
      const el = root.current;
      if (cancelled || !el) return;
      const mm = gsap.matchMedia();
      mm.add(MOTION_DESKTOP, () => {
        const track = el.querySelector<HTMLElement>(".pan-track")!;
        const viewport = el.querySelector<HTMLElement>(".pan-viewport")!;
        const dist = () => Math.max(0, track.scrollWidth - viewport.clientWidth);
        gsap.to(track, {
          x: () => -dist(),
          ease: "none",
          scrollTrigger: {
            trigger: el,
            start: "top top",
            end: () => `+=${dist() * 1.1}`,
            pin: true,
            scrub: 0.8,
            invalidateOnRefresh: true,
            refreshPriority: 8,
            onUpdate: (st) => setActiveIdx(Math.min(ITEMS.length - 1, Math.round(st.progress * (ITEMS.length - 1)))),
          },
        });
      });
      revert = () => mm.revert();
    });
    return () => {
      cancelled = true;
      revert();
    };
  }, []);

  return (
    <section ref={root} className="pan sec" aria-labelledby="pan-title">
      <div className="pan-layout">
        <div className="pan-master">
          <SectionHead index="04" tag="GSAP ScrollTrigger · pin" title={<span id="pan-title">Six surfaces, one workspace.</span>} />
          <ol className="pan-list" aria-label="Screens">
            {ITEMS.map((it, i) => (
              <li key={it.name} className={i === activeIdx ? "on" : ""}>
                <span className="mono">{String(i + 1).padStart(2, "0")}</span>
                {it.name}
              </li>
            ))}
          </ol>
        </div>
        <div className="pan-viewport" tabIndex={0} aria-label="Gallery of Coedit screens, scroll horizontally on small screens">
          <div className="pan-track">
            {ITEMS.map(({ name, caption, C }, i) => (
              <figure key={name} className={`pan-card${i === activeIdx ? " on" : ""}`}>
                <C />
                <figcaption className="mono">
                  <span>{String(i + 1).padStart(2, "0")} / {name}</span>
                  <span className="pan-cap">{caption}</span>
                </figcaption>
              </figure>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
