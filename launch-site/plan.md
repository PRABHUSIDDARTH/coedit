# Coedit launch site — plan

1. Stack (pinned): Vite 8.4.0, React 19.3.1, TypeScript 5.9.3, static build to `dist/`. No server, no CDNs, no runtime network calls.
2. Motion libs, each lazy per section: gsap 3.15.1 (ScrollTrigger + SplitText), lenis 1.3.29, motion 14.14.0, animejs 4.5.0, three 0.187.0 + @react-three/fiber 9.8.2 + @react-three/drei 10.7.9.
3. SplitText license: since GSAP 3.13 all plugins incl. SplitText ship in the public `gsap` npm package under the GSAP Standard "no charge" license (gsap.com/standard-license). Used: `gsap/SplitText` from `gsap@3.15.1`.
4. Fonts: Geist + Geist Mono woff2 copied from the `geist@1.9.2` npm package into `public/fonts`, `@font-face` with `font-display: swap` + metric-matched fallback to avoid CLS.
5. Initial bundle = React + shell + CSS only. Each section is `React.lazy` + IntersectionObserver (`LazySection`) that imports its own libraries when ~1 viewport away.
6. Smooth scroll: `scroll.ts` lazily loads Lenis+GSAP, syncs `lenis.on('scroll', ScrollTrigger.update)`, `gsap.ticker.add`, `lagSmoothing(0)`. Disabled under reduced motion.
7. Glass mark: `GlassMark.tsx` parses the exact pasted SVG with SVGLoader -> shapes -> ExtrudeGeometry (rounded bevel), Y flipped, centred on (128,128); MeshTransmissionMaterial; Lightformer-only Environment (no HDR fetch); ContactShadows; one orange rim light.
8. Fallback PNG/WebP (1x, 2x, transparent) rendered from the same scene with headless Chromium (`scripts/render_mark.py`) via a `?render=mark` route.
9. Hero: static glass PNG + CSS pointer parallax, upgraded to R3F after idle/load (desktop, motion OK). GSAP pinned exit: blur copy, SplitText chars dissolve, orange iris closes to black.
10. Zoom: pinned scrub into schematic editor render, SVG leader lines draw via stroke-dashoffset to 4 labels.
11. Pan: pinned horizontal gallery of 6 schematic screens (no screenshots were attached, only the og render), mono captions; mobile = scroll-snap row.
12. Workspace (Motion): hide-on-scroll nav, layoutId pills Docs/Sheets/Canvas, spotlight card, magnetic CTA, count-ups only 0.107, 0.758, 11.1, 100.
13. Focus (Anime.js): draggable/keyboard SVG aperture (role=slider) sharpening the schematic survey results; simulated-respondents label.
14. Mark (R3F): full-bleed drag-to-rotate with inertia, 3 callouts, frameloop paused offscreen, dpr<=2, dispose on unmount, fallback under RM/no-WebGL/<=768 (tap to load).
15. Playground: same expo card reveal in GSAP / Motion / Anime.js / CSS with replay + real snippet. Limits bento + Final + footer "Built by PrabhuSiddarth".
16. Structure: `src/main.tsx`, `App.tsx`, `sections/*` (one per section), `three/*` (GlassMark, MarkScene, svg data), `ui/*` (Pill, Tag, schematic screens), `lib/*` (scroll, env, lazy), `styles/*`.
17. Design: locked user system — dark #0b0b0c / #111113 / #17171a, text #ededea, one accent #ff5a1f, Geist/Geist Mono, pills, 20px cards, grain, asymmetric bento, expo easing.
18. Copy only from FACTS; claims table in README. Evidence: build, screenshots 390/1440, RM + mobile, overflow, Lighthouse, bundle before/after, ortho SVG-vs-3D comparison.
