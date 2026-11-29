import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { hasWebGL, isMobile, reducedMotion } from "../lib/env";
import { MarkPicture, WordmarkPanel } from "../ui/Primitives";

const MarkScene = lazy(() => import("../three/MarkScene"));

type Gate = "auto" | "never";

function gate(): Gate {
  // Size is checked before WebGL, so small screens never create a context, not even as a probe.
  if (reducedMotion() || isMobile() || !hasWebGL()) return "never";
  return "auto";
}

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

  return (
    <section ref={root} className="mark sec-full" aria-labelledby="mark-title">
      <div className="mark-head">
        <h2 id="mark-title" className="sec-title">The Coedit logo in 3D</h2>
        {live ? <p className="sec-lede">Drag to rotate it, or use the arrow keys.</p> : null}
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
        {load && !ready ? <span className="mark-loading mono" role="status">loading 3D scene…</span> : null}
        {mode === "never" ? <span className="mark-note mono">static image · 3D is off on small screens, with reduced motion or without WebGL</span> : null}
      </div>
    </section>
  );
}
