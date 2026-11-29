import { useRef } from "react";
import { reducedMotion } from "../lib/env";
import { SectionHead } from "../ui/Primitives";
import { revealGsap } from "../playground/gsapReveal";
import { revealMotion } from "../playground/motionReveal";
import { revealAnime } from "../playground/animeReveal";
import "../playground/cssReveal.css";
import gsapSrc from "../playground/gsapReveal.ts?raw";
import motionSrc from "../playground/motionReveal.ts?raw";
import animeSrc from "../playground/animeReveal.ts?raw";
import cssSrc from "../playground/cssReveal.css?raw";

type Lane = { id: string; lib: string; src: string; run: (el: HTMLElement) => void };

const LANES: Lane[] = [
  { id: "gsap", lib: "GSAP", src: gsapSrc, run: (el) => void revealGsap(el) },
  { id: "motion", lib: "Motion", src: motionSrc, run: (el) => void revealMotion(el) },
  { id: "anime", lib: "Anime.js", src: animeSrc, run: (el) => void revealAnime(el) },
  {
    id: "css",
    lib: "plain CSS",
    src: cssSrc,
    run: (el) => {
      el.classList.remove("play");
      void el.offsetWidth;
      el.classList.add("play");
    },
  },
];

export default function Playground() {
  return (
    <section className="pg sec" aria-labelledby="pg-title">
      <SectionHead index="08" tag="GSAP · Motion · Anime.js · CSS" title={<span id="pg-title">Same reveal. Four engines.</span>}>
        One card reveal with an expo ease, written four ways. Replay each and read the exact code that runs.
      </SectionHead>
      <div className="pg-grid">
        {LANES.map((l) => (
          <LaneCard key={l.id} lane={l} />
        ))}
      </div>
    </section>
  );
}

function LaneCard({ lane }: { lane: Lane }) {
  const card = useRef<HTMLDivElement>(null);
  return (
    <article className="pg-lane card" aria-label={`${lane.lib} version`}>
      <div className="pg-top">
        <span className="lib-tag mono pg-lib">
          <span className="lib-dot" aria-hidden="true" />
          {lane.lib}
        </span>
        <button
          type="button"
          className="pill pill-ghost pill-sm"
          onClick={() => {
            if (card.current && !reducedMotion()) lane.run(card.current);
          }}
        >
          Replay <span className="sr-only">{lane.lib} reveal</span>
        </button>
      </div>
      <div className="pg-stage">
        <div ref={card} className={`pg-card${lane.id === "css" ? " pg-css-card" : ""}`}>
          <span className="mono">Fix mistakes</span>
          <span className="sb" style={{ width: "70%" }} />
          <span className="sb sb-accent" style={{ width: "42%" }} />
        </div>
      </div>
      <pre className="pg-code mono" tabIndex={0} aria-label={`${lane.lib} source code`}>
        <code>{lane.src.trim()}</code>
      </pre>
    </article>
  );
}
