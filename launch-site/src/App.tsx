import { lazy, useEffect } from "react";
import { LazySection } from "./lib/LazySection";
import { startSmoothScroll } from "./lib/gsap";
import { whenIdle } from "./lib/env";
import { Nav } from "./sections/Nav";
import { Hero } from "./sections/Hero";

const Zoom = lazy(() => import("./sections/Zoom"));
const Pan = lazy(() => import("./sections/Pan"));
const Workspace = lazy(() => import("./sections/Workspace"));
const Focus = lazy(() => import("./sections/Focus"));
const MarkSection = lazy(() => import("./sections/MarkSection"));
const Playground = lazy(() => import("./sections/Playground"));
const Limits = lazy(() => import("./sections/Limits"));
const Final = lazy(() => import("./sections/Final"));

export default function App() {
  useEffect(() => {
    whenIdle(() => void startSmoothScroll(), 1200);
  }, []);

  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <Nav />
      <main id="main">
        <Hero />
        <LazySection id="zoom" label="The Zoom" component={Zoom} minHeight="100vh" />
        <LazySection id="pan" label="The Pan" component={Pan} minHeight="100vh" />
        <LazySection id="workspace" label="Workspace" component={Workspace} minHeight="140vh" />
        <LazySection id="focus" label="Focus" component={Focus} minHeight="110vh" />
        <LazySection id="mark" label="The Mark" component={MarkSection} minHeight="100vh" />
        <LazySection id="playground" label="Playground" component={Playground} minHeight="120vh" />
        <LazySection id="limits" label="Honest limits" component={Limits} minHeight="110vh" />
        <LazySection id="final" label="Final" component={Final} minHeight="80vh" />
      </main>
      <div className="grain" aria-hidden="true" />
    </>
  );
}
