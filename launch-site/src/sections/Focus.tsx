import { useCallback, useEffect, useRef, useState } from "react";
import { animate, createDraggable, type JSAnimation } from "animejs";
import { reducedMotion } from "../lib/env";
import { SectionHead } from "../ui/Primitives";
import { SIMULATED_LABEL, SurveyScreen } from "../ui/Screens";

const BLADES = 7;
const R = 100; // outer radius of the aperture housing (viewBox units, centre 0,0)

/** Blade polygons for an opening value v in [0,1]. Opening polygon radius grows and twists. */
function blades(v: number) {
  const r = 8 + v * 78;
  const twist = (1 - v) * 0.9;
  const pts = Array.from({ length: BLADES }, (_, i) => {
    const a = (i / BLADES) * Math.PI * 2 + twist;
    return [Math.cos(a) * r, Math.sin(a) * r] as const;
  });
  return pts.map((p, i) => {
    const q = pts[(i + 1) % BLADES];
    // extend the edge p->q outward to well beyond the housing
    const dx = q[0] - p[0];
    const dy = q[1] - p[1];
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const L = 240;
    const far1 = [q[0] + ux * L, q[1] + uy * L];
    const nx = -uy;
    const ny = ux;
    const far2 = [far1[0] - nx * L, far1[1] - ny * L];
    const far3 = [p[0] - nx * L, p[1] - ny * L];
    return `M${p[0].toFixed(2)} ${p[1].toFixed(2)} L${q[0].toFixed(2)} ${q[1].toFixed(2)} L${far1[0].toFixed(2)} ${far1[1].toFixed(2)} L${far2[0].toFixed(2)} ${far2[1].toFixed(2)} L${far3[0].toFixed(2)} ${far3[1].toFixed(2)} Z`;
  });
}

export default function Focus() {
  const [target, setTarget] = useState(0.15);
  const [shown, setShown] = useState(0.15);
  const state = useRef({ v: 0.15 });
  const anim = useRef<JSAnimation | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const setTo = useCallback((v: number, immediate = false) => {
    const nv = Math.min(1, Math.max(0, v));
    setTarget(nv);
    anim.current?.pause();
    if (immediate || reducedMotion()) {
      state.current.v = nv;
      setShown(nv);
      return;
    }
    anim.current = animate(state.current, {
      v: nv,
      duration: 900,
      ease: "outExpo",
      onUpdate: () => setShown(state.current.v),
    });
  }, []);

  useEffect(
    () => () => {
      anim.current?.pause();
    },
    [],
  );

  // Drag around the ring with Anime.js Draggable. It drags a plain object, so the SVG itself never
  // moves; x and y are the distance dragged, which added to the starting point gives the angle.
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const angleAt = (px: number, py: number) => {
      const r = svg.getBoundingClientRect();
      return Math.atan2(py - (r.top + r.height / 2), px - (r.left + r.width / 2));
    };
    const start = { x: 0, y: 0, dx: 0, dy: 0, angle: 0, v: 0 };
    // Draggable reports distances only, so note where the pointer went down (capture: runs first).
    const down = (e: PointerEvent) => {
      Object.assign(start, { x: e.clientX, y: e.clientY, angle: angleAt(e.clientX, e.clientY), v: state.current.v });
    };
    svg.addEventListener("pointerdown", down, true);
    const draggable = createDraggable(
      { x: 0, y: 0 },
      {
        trigger: svg,
        container: [-100000, 100000, 100000, -100000],
        onGrab: (self) => {
          anim.current?.pause();
          // Draggable keeps its position between drags and has read it before this runs, so remember it.
          start.dx = self.x;
          start.dy = self.y;
        },
        onDrag: (self) => {
          const angle = angleAt(start.x + self.x - start.dx, start.y + self.y - start.dy);
          let da = angle - start.angle;
          if (da > Math.PI) da -= Math.PI * 2;
          if (da < -Math.PI) da += Math.PI * 2;
          start.angle = angle;
          start.v = Math.min(1, Math.max(0, start.v + da / (Math.PI * 1.2)));
          setTo(start.v, true);
        },
      },
    );
    return () => {
      svg.removeEventListener("pointerdown", down, true);
      draggable.revert();
    };
  }, [setTo]);

  // Open the iris once when the section enters (Anime.js), unless reduced motion.
  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    const io = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) {
          io.disconnect();
          if (!reducedMotion()) setTo(0.45);
        }
      },
      { threshold: 0.6 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [setTo]);

  const blur = (1 - shown) * 14;
  const paths = blades(shown);
  const pct = Math.round(target * 100);

  return (
    <section className="focus sec" aria-labelledby="focus-title">
      <SectionHead index="06" tag="Anime.js" title={<span id="focus-title">Clarity comes from evidence you test, not from guesses.</span>}>
        Turn the aperture. The founder-survey results sharpen as it opens.
      </SectionHead>
      <div className="focus-grid">
        <div className="focus-control card">
          <svg
            ref={svgRef}
            className="aperture"
            viewBox="-110 -110 220 220"
            role="slider"
            tabIndex={0}
            aria-label="Aperture opening"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={pct}
            aria-valuetext={`${pct}% open`}
            onKeyDown={(e) => {
              const step = e.shiftKey ? 0.2 : 0.05;
              if (e.key === "ArrowRight" || e.key === "ArrowUp") setTo(target + step);
              else if (e.key === "ArrowLeft" || e.key === "ArrowDown") setTo(target - step);
              else if (e.key === "Home") setTo(0);
              else if (e.key === "End") setTo(1);
              else return;
              e.preventDefault();
            }}
          >
            <defs>
              <clipPath id="ap-clip">
                <circle r={R} />
              </clipPath>
            </defs>
            <circle r={R + 6} className="ap-housing" />
            <g clipPath="url(#ap-clip)">
              {paths.map((d, i) => (
                <path key={i} d={d} className="ap-blade" />
              ))}
            </g>
            <circle r={R} className="ap-ring" />
            <circle r={R + 6} className="ap-track" pathLength={1} strokeDasharray={`${shown} 1`} transform="rotate(-90)" />
          </svg>
          <div className="ap-readout">
            <span className="mono">aperture</span>
            <span className="num">{pct}%</span>
          </div>
          <div className="ap-btns">
            <button type="button" className="pill pill-ghost pill-sm" onClick={() => setTo(target - 0.25)} aria-label="Close aperture">
              Close
            </button>
            <button type="button" className="pill pill-ghost pill-sm" onClick={() => setTo(target + 0.25)} aria-label="Open aperture">
              Open
            </button>
          </div>
          <p className="ap-hint mono">drag around the ring · or focus it and use arrow keys</p>
        </div>
        <figure className="focus-shot">
          <div className="focus-blur" style={{ filter: blur > 0.2 ? `blur(${blur.toFixed(2)}px)` : "none" }}>
            <SurveyScreen />
          </div>
          <figcaption>
            <span className="focus-cap">Clarity comes from evidence you test, not from guesses</span>
            <span className="mono focus-label">{SIMULATED_LABEL}</span>
          </figcaption>
        </figure>
      </div>
      <p className="focus-flow mono">
        simulated respondents → hypotheses → patch-based plan revision (patches applied by code) → contracts (OpenAPI + schemas) → architecture
      </p>
    </section>
  );
}
