import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { hasWebGL, isMobile, reducedMotion } from "../lib/env";
import { MarkPicture, Tag, WordmarkPanel } from "../ui/Primitives";

const MarkScene = lazy(() => import("../three/MarkScene"));

type Gate = "auto" | "never";

function gate(): Gate {
  // Size is checked before WebGL, so small screens never create a context, not even as a probe.
  if (reducedMotion() || isMobile() || !hasWebGL()) return "never";
  return "auto";
}

const CALLOUTS = [
  { t: "Two arcs, two minds, one document", x: 9, y: 24, ax: 41, ay: 36 },
  { t: "Built from the SVG, not a mock-up", x: 91, y: 30, ax: 58, ay: 44, end: true },
  { t: "Drag to rotate", x: 88, y: 82, ax: 57, ay: 66, end: true },
];

export default function MarkSection() {
  const root = useRef<HTMLElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [mode] = useState<Gate>(gate);
  const [load, setLoad] = useState(false);
  const [ready, setReady] = useState(false);
  const [active, setActive] = useState(false);

  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const io = new IntersectionObserver(
      ([e]) => {
        setActive(e.isIntersecting);
        if (e.isIntersecting && mode === "auto") setLoad(true);
      },
      { rootMargin: "20% 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [mode]);

  const interactive = load && ready;
  const live = mode === "auto";
  const callouts = live ? CALLOUTS : CALLOUTS.filter((c) => c.t !== "Drag to rotate");

  return (
    <section ref={root} className="mark sec-full" aria-labelledby="mark-title">
      <div className="mark-head">
        <div className="sec-meta">
          <span className="mono sec-index">07</span>
          <Tag>React Three Fiber</Tag>
        </div>
        <h2 id="mark-title" className="sec-title">The mark, in glass.</h2>
        <p className="sec-lede">Two arcs facing each other, made of glass, bending the document behind them.</p>
      </div>
      <div
        ref={stage}
        className={`mark-stage${interactive ? " is-live" : ""}`}
        tabIndex={interactive ? 0 : -1}
        role={interactive ? "application" : undefined}
        aria-label={interactive ? "3D Coedit mark. Drag, or use arrow keys, to rotate." : undefined}
      >
        <div className="mark-fallback" aria-hidden={ready}>
          <WordmarkPanel />
          <MarkPicture className="mark-static" />
        </div>
        {load ? (
          <Suspense fallback={null}>
            <div className={`mark-live${ready ? " on" : ""}`}>
              <MarkScene mode="full" active={active} dragTarget={stage} onReady={() => setReady(true)} />
            </div>
          </Suspense>
        ) : null}
        {live ? (
          <svg className="mark-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            {callouts.map((c) => (
              <g key={c.t}>
                <line x1={c.x} y1={c.y} x2={c.ax} y2={c.ay} vectorEffect="non-scaling-stroke" />
                <circle cx={c.ax} cy={c.ay} r={0.5} />
              </g>
            ))}
          </svg>
        ) : null}
        {callouts.map((c) => (
          <span key={c.t} className={`mark-call mono${c.end ? " end" : ""}`} style={{ left: `${c.x}%`, top: `${c.y}%` }}>
            {c.t}
          </span>
        ))}
        {load && !ready ? <span className="mark-loading mono" role="status">loading 3D scene…</span> : null}
        {mode === "never" ? <span className="mark-note mono">static image · 3D is off on small screens, with reduced motion or without WebGL</span> : null}
      </div>
    </section>
  );
}
