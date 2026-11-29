# Coedit launch site

A single-page, dark-only launch site for **Coedit** (early preview): realtime collaborative docs, sheets and canvas, an AI council, and docLM. It is a standalone Vite + React + TypeScript static build. It shares no code with the Coedit app repository.

## Run, build, deploy

| Step | Command | Notes |
|---|---|---|
| Install | `pnpm install` | pnpm 11 (pinned through `packageManager`). `npm install` also works. |
| Dev | `pnpm dev` | http://localhost:3000 |
| Build | `pnpm build` | Runs `tsc --noEmit` and then `vite build`, writing to `dist/` |
| Preview build | `pnpm preview` | http://localhost:4173 |
| Re-export glass fallbacks | `python3 scripts/render_mark.py` | Needs `pnpm dev` running and Playwright with Chromium. Writes `public/img/mark{,@2x}.{png,webp}` and `evidence/svg-vs-3d.png` |
| Re-run acceptance evidence | `python3 scripts/evidence.py` | Needs `pnpm preview` running. Writes screenshots, overflow and network audit to `evidence/` |

**Deploy.** `dist/` is a fully static folder with no server, environment variables or secrets. Upload it to any static host (Netlify, Vercel static, Cloudflare Pages, S3 + CloudFront, GitHub Pages). It is a single route, so no rewrites are needed. It has **not** been deployed anywhere public yet. That waits for approval.

## Pinned versions

| Package | Version | Use |
|---|---|---|
| vite / @vitejs/plugin-react | 8.4.0 / 6.3.0 | build |
| react / react-dom | 19.3.1 | UI |
| typescript | 5.9.3 (strict) | types |
| gsap | 3.15.1 | ScrollTrigger and SplitText, imported from `gsap/ScrollTrigger` and `gsap/SplitText` in the public `gsap` npm package |
| lenis | 1.3.29 | smooth scroll, driven by the GSAP ticker |
| motion | 14.14.0 | Workspace section and nav hide-on-scroll |
| animejs | 4.5.0 | Focus aperture |
| three / @react-three/fiber / @react-three/drei | 0.187.0 / 9.8.2 / 10.7.9 | glass mark |
| geist | 1.9.2 | Geist and Geist Mono, self-hosted in `public/fonts` |

**SplitText license.** Since GSAP 3.13, all plugins including SplitText ship in the public `gsap` package under the GSAP Standard "no charge" license (gsap.com/standard-license). No Club or private registry package is used.

## Architecture

The initial bundle contains only React, the nav and the hero, which shows a static glass picture with CSS pointer parallax. Every other section is a `React.lazy` chunk mounted by an IntersectionObserver (`src/lib/LazySection.tsx`, rootMargin 150%). Libraries load per section:

- GSAP, ScrollTrigger and SplitText load through `loadGsap()`.
- Motion loads in Workspace, plus a dynamic import for the nav.
- Anime.js loads in Focus.
- Three, R3F and drei load in `MarkScene`.
- Lenis starts after idle and is skipped under reduced motion.

The hero upgrades to the R3F scene only after `load` plus idle, on a desktop with WebGL and motion allowed, and then crossfades. First paint never waits for WebGL.

**Glass mark** (`src/three/markGeometry.ts`, `src/three/MarkScene.tsx`):

- **Geometry.** The exact supplied SVG is parsed with `SVGLoader`, then built with `ExtrudeGeometry` (depth 10, bevel 15 / 15, bevelOffset -15, so the silhouette matches the SVG outline exactly; 16 bevel segments). It is translated by -128, Y-flipped, and the pivot is centred.
- **Material.** `MeshTransmissionMaterial`: transmission 1, thickness 0.8, roughness 0.05, ior 1.45, chromaticAberration 0.05, anisotropicBlur 0.06, clearcoat 1.
- **Lighting.** A local Lightformer-only Environment with two soft white strips, a side strip, a faint warm fill and one thin #ff5a1f rim light. No HDR is fetched.
- **Backdrop.** A canvas texture of a dark panel with the big "Coedit" wordmark, UI lines and a baked soft contact shadow.
- **Runtime.** DPR is capped at 2, the frameloop is `never` offscreen, and geometry and textures are disposed on unmount.
- **Fallbacks.** Transparent PNG and WebP renders at 1x and 2x (`public/img/`), exported from this same scene.

**Product screens.** No real app screenshots were supplied, so every product screen is a clean schematic UI render labelled "Schematic render" (`src/ui/Screens.tsx`). To use real screenshots, replace the matching component with an `<img>`.

## Acceptance

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Build passes; 390 and 1440 screenshots of every section | **Pass** | `pnpm build` (tsc strict + vite). `evidence/1440-*.png`, `evidence/390-*.png` (top, zoom, pan, workspace, focus, mark, playground, limits, final) |
| 2 | Reduced-motion and mobile fallbacks | **Pass** | `evidence/rm-1440-*.png` (reduced motion: no Lenis, pin, scrub, SplitText, iris or WebGL; static layout). `evidence/390-*.png` (no pin; pan is a scroll-snap row; zoom is a fade with static callouts; mark is a static image with tap-to-load) |
| 3 | Overflow = 0 at 360/390/768/1440 | **Pass** | `evidence/report.json` → `overflow`: scrollWidth − clientWidth = 0 at every width, with and without reduced motion, sampled throughout the scroll. `html, body { overflow-x: clip }` is set as a guard, and `bodyScrollWidth` is also reported |
| 4 | Claims mapped to FACTS | **Pass** | Table below. Unmapped phrases were removed or rewritten during review ("cell-level presence", "one live document model", "built by one developer", "the mark is the product") |
| 5 | Lighthouse and bundle sizes | **Pass (mobile)** | `evidence/lighthouse/mobile.report.html`: **Performance 94, Accessibility 100**, Best Practices 96, SEO 92, LCP 2.7 s, CLS 0, TBT 0 ms. Desktop (`desktop.report.html`): Accessibility 100, Performance 64. Desktop TBT comes from the hero's R3F upgrade running on SwiftShader software WebGL in the headless sandbox, not representative of a real GPU (mobile never loads WebGL in the hero). Bundles in the table below |
| 6 | No secrets; no runtime network calls except links | **Pass** | `evidence/report.json` → `requests_offorigin: []`. Fonts, images and the environment are all local. No env vars or keys exist in the project |
| 7 | SVG vs orthographic 3D; glass on dark; fps; fallback use | **Pass / not measured (fps)** | `evidence/svg-vs-3d.png` shows the SVG, the ortho front view and the overlay: the same crescents, 40-unit thickness, round caps and 24-unit offset. Glass look: `evidence/1440-mark.png`, `evidence/1440-top.png`. Fallback: `evidence/rm-1440-mark.png`, `evidence/390-mark.png`. **fps:** this sandbox only has software WebGL (SwiftShader), so a ≥50 fps measurement on a mid-range laptop could not be made here and is **not claimed**. The scene is built for it (single mesh, DPR ≤ 2, no HDR, paused offscreen). Check with Chrome DevTools → Rendering → FPS meter on target hardware |

### Bundle sizes (gzipped, `pnpm build`)

| | Size |
|---|---|
| **Initial JS (after lazy loading)** | **74.1 KB** (`index-*.js`) + CSS 7.2 KB. Target was < 150 KB |
| All JS if loaded eagerly (before lazy loading) | ≈ 488 KB |
| Lazy: MarkScene (three + R3F + drei) | 277.5 KB |
| Lazy: Workspace (Motion) / Motion `animate` for nav | 32.1 KB / 27.1 KB |
| Lazy: gsap / ScrollTrigger / SplitText | 27.6 / 17.6 / 3.4 KB |
| Lazy: Anime.js / Lenis | 12.0 / 6.1 KB |
| Lazy: section chunks (Zoom, Pan, Focus, Playground, Limits, Final, Screens) | 0.5–2 KB each |

## Claims mapped to facts

Every sentence and number in the copy maps to a FACT, as an explicit visual label, or as navigation and UI text. Purely structural UI text (section numbers 01–10, library tags, "Replay", "Accept / Reject" placeholders, schematic labels such as "Seat 1", "you", "collaborator", the Playground's real code) carries no product claim.

| Copy (location) | Mapped FACT |
|---|---|
| "early preview" (nav, footer); "Early preview · not publicly available" (hero); "Coedit is an early preview and is not publicly available." (limits); "Coedit is an early preview, not publicly available." (final) | Status: early preview, not publicly available |
| "Write together. Decide with a council." (hero) | Multi-user editing; AI council |
| "Realtime collaborative docs, sheets and canvas, with an AI council whose seats draft and compare answers." (hero) | Realtime collaborative docs/sheets/canvas; council seats draft and compare |
| "One document. Every mind in it." (zoom) | Multi-user editing with live sync |
| "Scroll into the editor: presence, suggestions you accept or reject, comments and the council, in one place." (zoom) | Multi-user editing; Fix mistakes accept/reject; comments; AI council |
| Callouts "Live cursors and presence", "Fix mistakes panel", "Inline comments", "AI council" (zoom) | Labels specified by the brief; multi-user live sync; Fix mistakes; comments; council |
| "Six surfaces, one session." (pan) | The six surfaces shown: Docs, Sheets, Canvas, Council, Founder survey, Fix mistakes |
| "docs · multi-user editing, live sync, comments" | Multi-user editing with live sync; comments |
| "sheets · realtime, multi-user, live sync"; "canvas · shared board, multi-user, live sync" | Realtime collaborative sheets/canvas; live sync |
| "council · seats draft and compare; may share one model"; "Seats may share one underlying model unless configured otherwise" | Council seats draft and compare; all seats may share one underlying model unless configured |
| "Simulated respondents - hypotheses to test, not market evidence" (pan, focus, limits) | Required founder-survey label |
| "Hypotheses", "Plan revision · patches", "verified", "Contracts · OpenAPI + schemas", "Architecture"; "simulated respondents → hypotheses → patch-based plan revision (verified patches) → contracts (OpenAPI + schemas) → architecture" | Founder survey pipeline |
| "suggest_edits · max 4,000 chars"; "strict JSON edits"; "accept → normal edit path → live sync"; "docLM · suggest_edits · accept or reject" | docLM: one task suggest_edits, strict JSON, 4,000 character cap; accept/reject; accepted edits use the normal edit path and sync |
| "Three editors. All of them live." / "Switch surfaces without switching tools. Everyone sees the same state, as it changes." (workspace) | Docs/sheets/canvas in one workspace; realtime live sync |
| "Several seats draft. You compare." / "The AI council runs several model seats on the same question and lays their drafts side by side. All seats may share one underlying model unless you configure different ones." | AI council FACT, including the shared-model caveat |
| "docLM · frozen 150-document set, human-written text" | Frozen 150-document set built from human-written text |
| **0.107 → 0.758** (count-up) "score, base → docLM v2" | Score 0.107 (base) to 0.758 (docLM v2) |
| **0.530** "unseen error types · gain not statistically significant", shown beside the headline at the same visual weight | Unseen error types 0.530 (not significant) |
| 0.830 "seen error types" | Seen error types 0.830 |
| **11.1%** (count-up) "spurious edits, clean text (base 97.8%)" | Spurious edits 11.1% (base 97.8%) |
| **100%** (count-up) "valid JSON" | Valid JSON 100% |
| "built by PrabhuSiddarth" / "See the rest of the work." / "View Portfolio" / "View on GitHub" | Navigation to the required links |
| "Clarity comes from evidence you test, not from guesses." | Required caption |
| "Turn the aperture. The founder-survey results sharpen as it opens." / "aperture 15%", "Open", "Close", "drag around the ring · or focus it and use arrow keys" | Interaction instructions (no product claim) |
| "The mark, in glass." / "Two arcs facing each other, made of glass, bending the document behind them." | Describes the on-page 3D visual (no product claim) |
| "Two arcs, two minds, one document" / "Built from the SVG, not a mock-up" / "Drag to rotate" | Required callouts. "Built from the SVG" is verified by `evidence/svg-vs-3d.png` |
| "static render · 3D disabled for reduced motion or no WebGL" | Describes fallback behaviour |
| "Same reveal. Four engines." / "One card reveal with an expo ease, written four ways. Replay each and read the exact code that runs." | Describes the Playground; snippets are imported with `?raw` from `src/playground/*`, the same files that run |
| "What it is today. What it is not yet." / "Here is the honest line." | Section framing |
| "Realtime docs, sheets and canvas" / "Multi-user editing with live sync, and comments." | Realtime collaborative docs/sheets/canvas; live sync; comments |
| "An AI council" / "Several model seats draft and compare answers. All seats may share one underlying model unless you configure different ones." | AI council with caveat |
| "One task: suggest_edits" / "A 3.8B-parameter open model (Phi-4-mini base, MIT) with a small LoRA adapter, returning strict JSON edits. Fix mistakes shows suggestions you accept or reject; accepted edits go through the normal edit path, so they sync in realtime. Up to 4,000 characters per request." | docLM FACT ("open" refers to the MIT-licensed base) |
| "Not a general writing model" / "On the separate held-out multi-task set docLM did not improve: 0.591 vs base 0.597. That is why it is used only for suggest_edits." | Held-out multi-task 0.591 vs 0.597 (required in Honest Limits) |
| "Unseen error types" / "0.530 on unseen error types, and that gain is not statistically significant. Spurious edits on clean text are 11.1% (base 97.8%), not zero." | Unseen 0.530 not significant; spurious 11.1% vs 97.8% |
| "Founder survey is simulated" | Founder survey uses simulated respondents |
| "Planned · not built": "Proofread task", "Google Drive connect", "PDF filling" | Planned items, labelled as planned |
| "Two minds. One document." (final) | Multi-user editing of one document |
| "The code and the rest of the work are one click away." (final) | The GitHub and Portfolio links |
| "Built by PrabhuSiddarth" (footer) | Required footer |
| Meta title "Coedit: write together, decide with a council"; description "Coedit is an early preview of realtime collaborative docs, sheets and canvas, with an AI council and docLM, a small model fine-tuned for one task: suggesting edits." | Status; product FACTS; docLM one task |

Phrases that are deliberately absent: "available now", "launch day", any date, signup, waitlist, Buy and Download.

## Accessibility notes

- Every interactive control has a target of at least 44 px and an orange `:focus-visible` ring.
- The aperture is a `role="slider"` with arrow, Home and End key support. The mark stage rotates with the arrow keys.
- The library-tag toggle is an `aria-pressed` button and its state persists in `localStorage`.
- Lazy placeholders are `role="status"` with `aria-busy`.
- Muted text meets WCAG 2.2 AA contrast. Lighthouse Accessibility scores 100 on both mobile and desktop.

## Project layout

```
src/main.tsx            entry (?render=mark|compare → tooling pages)
src/App.tsx             nav, hero, lazy sections, grain
src/sections/*          one file per section
src/three/*             SVG geometry, R3F scene, export/compare page
src/ui/*                pills, tags, schematic screens
src/lib/*               env detection, gsap/lenis loader, LazySection
src/playground/*        the four reveal implementations (also shown as code)
public/                 fonts, glass fallbacks, coedit-symbol.svg
scripts/                fallback renderer and evidence runner
evidence/               screenshots, report.json, svg-vs-3d.png, lighthouse/
```
