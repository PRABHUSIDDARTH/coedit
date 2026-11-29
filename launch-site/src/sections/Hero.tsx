import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { hasWebGL, isMobile, MOTION_ANY, MOTION_DESKTOP, reducedMotion, whenIdle } from "../lib/env";
import { loadGsap } from "../lib/gsap";
import { GithubPill, MarkPicture, PortfolioPill, Tag, WordmarkPanel } from "../ui/Primitives";

const MarkScene = lazy(() => import("../three/MarkScene"));

export function Hero() {
  const root = useRef<HTMLElement>(null);
  const visual = useRef<HTMLDivElement>(null);
  const [want3d, setWant3d] = useState(false);
  const [ready3d, setReady3d] = useState(false);
  const [active, setActive] = useState(true);

  // CSS pointer parallax for the static image (max 8deg), before and alongside WebGL.
  useEffect(() => {
    const el = visual.current;
    if (!el || reducedMotion() || window.matchMedia("(hover: none)").matches) return;
    let raf = 0;
    const move = (e: PointerEvent) => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const x = (e.clientX / window.innerWidth) * 2 - 1;
        const y = (e.clientY / window.innerHeight) * 2 - 1;
        el.style.setProperty("--rx", `${(-y * 8).toFixed(2)}deg`);
        el.style.setProperty("--ry", `${(x * 8).toFixed(2)}deg`);
      });
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => {
      window.removeEventListener("pointermove", move);
      cancelAnimationFrame(raf);
    };
  }, []);

  // Upgrade to the R3F scene only after load + idle, on capable desktop viewports.
  useEffect(() => {
    if (reducedMotion() || isMobile() || !hasWebGL()) return;
    const go = () => whenIdle(() => setWant3d(true), 2500);
    if (document.readyState === "complete") go();
    else window.addEventListener("load", go, { once: true });
  }, []);

  // Pause the hero canvas when offscreen.
  useEffect(() => {
    const el = root.current;
    if (!el || !want3d) return;
    const io = new IntersectionObserver(([e]) => setActive(e.isIntersecting), { threshold: 0 });
    io.observe(el);
    return () => io.disconnect();
  }, [want3d]);

  // GSAP + SplitText: masked line rise, then the pinned, scrubbed exit with an orange iris.
  useEffect(() => {
    if (reducedMotion()) return;
    let revert = () => {};
    let cancelled = false;
    loadGsap().then(({ gsap, SplitText }) => {
      if (cancelled || !root.current) return;
      const el = root.current;
      const h1 = el.querySelector<HTMLElement>(".hero-h")!;
      const mm = gsap.matchMedia();
      mm.add(MOTION_ANY, () => {
        if (isMobile()) return; // mobile: static headline (protects LCP), no pinning
        const split = SplitText.create(h1, { type: "lines,chars", mask: "lines", linesClass: "hl-line", charsClass: "hl-char" });
        gsap.from(split.lines, { yPercent: 110, duration: 1.3, stagger: 0.12, ease: "expo.out", delay: 0.05 });
        gsap.from(el.querySelectorAll(".hero-fade"), { y: 24, opacity: 0, duration: 1.1, stagger: 0.08, ease: "expo.out", delay: 0.35 });
        return () => split.revert();
      });
      mm.add(MOTION_DESKTOP, () => {
        const chars = h1.querySelectorAll(".hl-char");
        const iris = el.querySelector<HTMLElement>(".iris")!;
        const v = visual.current!;
        const place = () => {
          const r = v.getBoundingClientRect();
          const hr = el.getBoundingClientRect();
          iris.style.setProperty("--cx", `${r.left - hr.left + r.width / 2}px`);
          iris.style.setProperty("--cy", `${r.top - hr.top + r.height / 2}px`);
        };
        place();
        const tl = gsap.timeline({
          defaults: { ease: "power3.inOut" },
          scrollTrigger: {
            trigger: el,
            start: "top top",
            end: "+=140%",
            pin: true,
            scrub: 0.7,
            refreshPriority: 10,
            onRefresh: place,
          },
        });
        // Exit animates the .hero-x wrappers; the intro animates the inner .hero-fade elements,
        // so the two never fight over the same properties.
        tl.fromTo(
          el.querySelectorAll(".hero-x"),
          { filter: "blur(0px)", opacity: 1, y: 0 },
          { filter: "blur(14px)", opacity: 0, y: -30, stagger: 0.04, duration: 0.3, immediateRender: false },
          0,
        )
          .fromTo(
            chars,
            { opacity: 1, filter: "blur(0px)", yPercent: 0 },
            { opacity: 0, filter: "blur(10px)", yPercent: -40, stagger: { each: 0.008, from: "random" }, duration: 0.3, immediateRender: false },
            0.08,
          )
          .fromTo(v, { scale: 1 }, { scale: 0.92, duration: 0.6, immediateRender: false }, 0.2)
          .fromTo(iris, { "--r": "120vmax", opacity: 1 }, { "--r": "0vmax", duration: 0.55, ease: "expo.inOut" }, 0.4)
          .to({}, { duration: 0.1 });
      });
      revert = () => mm.revert();
    });
    return () => {
      cancelled = true;
      revert();
    };
  }, []);

  return (
    <section ref={root} className="hero" id="top" aria-labelledby="hero-title">
      <div className="hero-grid">
        <div className="hero-copy">
          <div className="hero-x">
            <div className="hero-fade hero-meta">
              <span className="mono sec-index">01 · 02</span>
              <Tag>Lenis + GSAP SplitText</Tag>
            </div>
          </div>
          <div className="hero-x">
            <p className="hero-fade eyebrow mono">Early preview · not publicly available</p>
          </div>
          <h1 id="hero-title" className="hero-h">
            Write together. Decide with a council.
          </h1>
          <div className="hero-x">
            <p className="hero-fade hero-sub">
              Realtime collaborative docs and sheets, a single-user canvas, and an AI council whose seats draft, critique and synthesise.
            </p>
          </div>
          <div className="hero-x">
            <div className="hero-fade hero-cta">
              <PortfolioPill size="lg" />
              <GithubPill size="lg" />
            </div>
          </div>
        </div>
        <div ref={visual} className={`hero-visual${ready3d ? " is-3d" : ""}`}>
          <div className="hv-tilt">
            <WordmarkPanel compact />
            <MarkPicture className="hero-mark" eager />
          </div>
          {want3d ? (
            <Suspense fallback={null}>
              <div className="hv-canvas">
                <MarkScene mode="hero" active={active} onReady={() => setReady3d(true)} />
              </div>
            </Suspense>
          ) : null}
        </div>
      </div>
      <div className="iris" aria-hidden="true" />
    </section>
  );
}
