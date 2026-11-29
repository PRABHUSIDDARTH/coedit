import { useEffect, useRef, useState } from "react";
import { AnimatePresence, animate, LayoutGroup, motion, useInView, useMotionTemplate, useMotionValue, useReducedMotion, useSpring } from "motion/react";
import { PORTFOLIO_URL } from "../lib/env";
import { Arrow, MarkPicture, SectionHead } from "../ui/Primitives";
import { CanvasScreen, DocsScreen, SheetScreen } from "../ui/Screens";

const TABS = [
  { id: "docs", label: "Docs", C: DocsScreen },
  { id: "sheets", label: "Sheets", C: SheetScreen },
  { id: "canvas", label: "Canvas", C: CanvasScreen },
] as const;

const EXPO = [0.16, 1, 0.3, 1] as const;

export default function Workspace() {
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("docs");
  const current = TABS.find((t) => t.id === tab)!;
  const rm = useReducedMotion();

  return (
    <section className="ws sec" aria-labelledby="ws-title">
      <SectionHead index="05" tag="Motion" title={<span id="ws-title">Three editors. Two are live.</span>}>
        Switch surfaces without switching tools. In docs and sheets, everyone sees the same state as it changes. The canvas is single-user.
      </SectionHead>

      <div className="ws-bento">
        <div className="card ws-switch">
          <LayoutGroup id="ws-tabs">
            <div className="seg" role="tablist" aria-label="Workspace surface">
              {TABS.map((t) => (
                <button
                  key={t.id}
                  role="tab"
                  id={`tab-${t.id}`}
                  aria-selected={tab === t.id}
                  aria-controls="ws-panel"
                  className="seg-btn"
                  onClick={() => setTab(t.id)}
                  onKeyDown={(e) => {
                    const i = TABS.findIndex((x) => x.id === tab);
                    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                      const n = (i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length;
                      setTab(TABS[n].id);
                      document.getElementById(`tab-${TABS[n].id}`)?.focus();
                    }
                  }}
                  tabIndex={tab === t.id ? 0 : -1}
                >
                  {tab === t.id ? <motion.span layoutId="seg-pill" className="seg-pill" transition={rm ? { duration: 0 } : { type: "spring", stiffness: 420, damping: 36 }} /> : null}
                  <span className="seg-label">{t.label}</span>
                </button>
              ))}
            </div>
          </LayoutGroup>
          <div id="ws-panel" role="tabpanel" aria-labelledby={`tab-${tab}`} className="ws-preview">
            <AnimatePresence mode="wait" initial={false}>
              <motion.div
                key={tab}
                initial={rm ? false : { opacity: 0, y: 18, filter: "blur(6px)" }}
                animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
                exit={rm ? undefined : { opacity: 0, y: -12, filter: "blur(6px)" }}
                transition={{ duration: 0.55, ease: EXPO }}
              >
                <current.C />
              </motion.div>
            </AnimatePresence>
          </div>
        </div>

        <Spotlight />

        <div className="card ws-metrics">
          <span className="mono card-k">docLM · frozen 150-document set · human text with errors added by code</span>
          <div className="metric-hero">
            <div className="mh-main">
              <span className="mono mh-k">score, base → docLM v2</span>
              <span className="mh-v num">
                <CountUp to={0.107} decimals={3} /> <span className="mh-arrow">→</span> <CountUp to={0.758} decimals={3} />
              </span>
            </div>
            <div className="mh-main mh-caveat">
              <span className="mono mh-k">unseen error types</span>
              <span className="mh-v num">0.530</span>
              <span className="mh-note">gain not statistically significant</span>
            </div>
          </div>
          <dl className="metric-row">
            <div>
              <dt className="mono">seen error types</dt>
              <dd className="num">0.830</dd>
            </div>
            <div>
              <dt className="mono">spurious edits, clean text</dt>
              <dd className="num">
                <CountUp to={11.1} decimals={1} />% <span className="muted">(base 97.8%)</span>
              </dd>
            </div>
            <div>
              <dt className="mono">valid JSON</dt>
              <dd className="num">
                <CountUp to={100} decimals={0} />%
              </dd>
            </div>
          </dl>
        </div>

        <div className="card ws-cta">
          <span className="mono card-k">built by PrabhuSiddarth</span>
          <p className="ws-cta-line">See the rest of the work.</p>
          <MarkPicture className="ws-cta-mark" />
          <MagneticCTA />
        </div>
      </div>
    </section>
  );
}

function Spotlight() {
  const x = useMotionValue(-400);
  const y = useMotionValue(-400);
  const sx = useSpring(x, { stiffness: 260, damping: 30 });
  const sy = useSpring(y, { stiffness: 260, damping: 30 });
  const bg = useMotionTemplate`radial-gradient(420px circle at ${sx}px ${sy}px, rgba(255,90,31,0.16), transparent 60%)`;
  return (
    <div
      className="card ws-spot"
      onPointerMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        x.set(e.clientX - r.left);
        y.set(e.clientY - r.top);
      }}
      onPointerLeave={() => {
        x.set(-400);
        y.set(-400);
      }}
    >
      <motion.div className="spot-light" style={{ background: bg }} aria-hidden="true" />
      <span className="mono card-k">council</span>
      <h3 className="spot-h">Several seats draft. One synthesis.</h3>
      <p className="spot-p">
        With your own API key, the model seats you pick write drafts, critique each other with scored reviews, and synthesise one handoff pack. All seats may
        share one underlying model unless you configure different ones.
      </p>
    </div>
  );
}

function MagneticCTA() {
  const ref = useRef<HTMLAnchorElement>(null);
  const x = useSpring(0, { stiffness: 300, damping: 18, mass: 0.6 });
  const y = useSpring(0, { stiffness: 300, damping: 18, mass: 0.6 });
  const rm = useReducedMotion();
  return (
    <motion.a
      ref={ref}
      href={PORTFOLIO_URL}
      target="_blank"
      rel="noopener"
      className="pill pill-primary pill-lg"
      style={rm ? undefined : { x, y }}
      onPointerMove={(e) => {
        if (rm || e.pointerType !== "mouse") return;
        const r = ref.current!.getBoundingClientRect();
        const pull = (d: number, max: number) => Math.max(-max, Math.min(max, d * 0.4));
        x.set(pull(e.clientX - (r.left + r.width / 2), 12));
        y.set(pull(e.clientY - (r.top + r.height / 2), 8));
      }}
      onPointerLeave={() => {
        x.set(0);
        y.set(0);
      }}
    >
      View Portfolio
      <Arrow />
    </motion.a>
  );
}

/** Count-up for FACT numbers only (0.107, 0.758, 11.1, 100). Final value is server-rendered text. */
function CountUp({ to, decimals }: { to: number; decimals: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true, margin: "-10% 0px" });
  const rm = useReducedMotion();
  useEffect(() => {
    const el = ref.current;
    if (!el || !inView || rm) return;
    const c = animate(0, to, {
      duration: 1.6,
      ease: EXPO as unknown as [number, number, number, number],
      onUpdate: (v) => {
        el.textContent = v.toFixed(decimals);
      },
    });
    return () => c.stop();
  }, [inView, to, decimals, rm]);
  return (
    <span ref={ref} className="countup">
      {to.toFixed(decimals)}
    </span>
  );
}
