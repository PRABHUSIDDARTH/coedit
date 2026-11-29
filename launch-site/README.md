# Coedit launch site

A single-page, dark-only launch site for **Coedit** (early preview): realtime collaborative docs and sheets, a single-user canvas, an AI council, and docLM. It is a standalone Vite + React + TypeScript static build. It shares no code with the Coedit app repository.

## Run, build, deploy

| Step | Command | Notes |
|---|---|---|
| Install | `pnpm install` | pnpm 11 (pinned through `packageManager`). `npm install` also works. |
| Dev | `pnpm dev` | http://localhost:3000 |
| Build | `pnpm build` | Runs `tsc --noEmit` and then `vite build`, writing to `dist/` |
| Preview build | `pnpm preview` | http://localhost:4173 |
| Re-export glass fallbacks | `python3 scripts/render_mark.py` | Needs `pnpm dev` running and Playwright with Chromium. Writes `public/img/mark{,@2x}.{png,webp}` and `evidence/svg-vs-3d.png` (`evidence/` is not committed) |
| Re-run acceptance evidence | `python3 scripts/evidence.py` | Needs `pnpm preview` running. Writes screenshots, overflow and network audit to `evidence/` |

**Deploy.** `dist/` is a fully static folder with no server, environment variables or secrets. The Vercel project serves the repository's `website/` folder with no build step, so publishing means building here, copying the output into `website/` (keeping its `README.md` and `vercel.json`) and merging to `main`. See `website/README.md`.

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

## Checks

Checked in headless Chrome against a local preview on 2026-11-29. Not tested on mid-range hardware.

- No horizontal overflow at 360, 390, 768 and 1440 px.
- 768 px and below, and reduced motion: no pinning, no WebGL context, no three.js request; the mark is a static image.
- No requests to other hosts.
- Mark geometry: the orthographic front view matches the filled outline of `coedit-symbol.svg` (40-unit crescents, 20-unit round caps, 24-unit offset). The SVG's 3-unit grey stroke is not reproduced.
- Initial JavaScript 74 kB gzip; the three.js scene (278 kB gzip) is a separate chunk.

## Claims mapped to facts

Every sentence and number in the copy maps to a FACT, as an explicit visual label, or as navigation and UI text. Purely structural UI text (section numbers 01–10, library tags, "Replay", "Accept / Reject" placeholders, schematic labels such as "Seat 1", "you", "collaborator", the Playground's real code) carries no product claim.

| Copy (location) | Mapped FACT |
|---|---|
| "early preview" (nav, footer); "Early preview · not publicly available" (hero); "Coedit is an early preview and is not publicly available." (limits); "Coedit is an early preview, not publicly available." (final) | Status: early preview, not publicly available |
| "Write together. Decide with a council." (hero) | Multi-user editing; AI council |
| "Realtime collaborative docs and sheets, a single-user canvas, and an AI council whose seats draft, critique and synthesise." (hero) | Docs and sheets sync live; the canvas is single-user; council seats draft, critique and synthesise |
| "One document. Every mind in it." (zoom) | Multi-user editing with live sync |
| "Scroll into a schematic of the editor: presence, suggestions you accept or reject, and comments." (zoom) | Multi-user editing; Fix mistakes accept/reject; comments in docs |
| Callouts "Live cursors and presence", "Fix mistakes panel", "Inline comments", "AI council" (zoom) | Labels specified by the brief; multi-user live sync; Fix mistakes; comments; council |
| "Six surfaces, one workspace." (pan) | The six surfaces shown: Docs, Sheets, Canvas, Council, Founder survey, Fix mistakes |
| "docs · multi-user editing, live sync, comments" | Multi-user editing with live sync; comments |
| "sheets · realtime, multi-user, live sync"; "canvas · single-user drawing board" | Sheets sync live; the canvas is single-user |
| "council · draft, critique, synthesise; seats may share one model"; "Seats may share one underlying model unless configured otherwise" | Council seats draft, critique and synthesise; all seats may share one underlying model unless configured |
| "Simulated respondents - hypotheses to test, not market evidence" (pan, focus, limits) | Required founder-survey label |
| "Hypotheses", "Plan revision · patches", "applied by code", "Contracts · OpenAPI + schemas", "Architecture"; "simulated respondents → hypotheses → patch-based plan revision (patches applied by code) → contracts (OpenAPI + schemas) → architecture" | Founder survey pipeline |
| "suggest_edits · max 4,000 chars"; "strict JSON edits"; "accept → normal edit path → live sync"; "docLM · suggest_edits · accept or reject" | docLM: one task suggest_edits, strict JSON, 4,000 character cap; accept/reject; accepted edits use the normal edit path and sync |
| "Three editors. Two are live." / "Switch surfaces without switching tools. In docs and sheets, everyone sees the same state as it changes. The canvas is single-user." (workspace) | Docs and sheets sync live; the canvas is single-user |
| "Several seats draft. One synthesis." / "With your own API key, the model seats you pick write drafts, critique each other with scored reviews, and synthesise one handoff pack..." | AI council, including the shared-model caveat |
| "docLM · frozen 150-document set · human text with errors added by code" | docLM model card: the frozen set is human text with errors injected by code; it does not measure errors people actually make |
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
| "Realtime docs and sheets" / "Multi-user editing with live sync, and comments in docs. The canvas is single-user." | Docs and sheets sync live; comments in docs; the canvas is single-user |
| "An AI council" / "Model seats draft, critique each other and synthesise one handoff pack. All seats may share one underlying model unless you configure different ones." | AI council with caveat |
| "One task: suggest_edits" / "An open base model (Phi-4-mini, MIT licence) with a small LoRA adapter, returning strict JSON edits..." Up to 4,000 characters per request. | docLM model card; the Fix mistakes limit of 4,000 characters. These features are not yet on `main` |
| "Not a general writing model" / "On the separate held-out multi-task set docLM did not improve: 0.591 vs base 0.597. That is why it is used only for suggest_edits." | Held-out multi-task 0.591 vs 0.597 (required in Honest Limits) |
| "Unseen error types" / "0.530 on unseen error types, and that gain is not statistically significant. Spurious edits on clean text are 11.1% (base 97.8%), not zero." | Unseen 0.530 not significant; spurious 11.1% vs 97.8% |
| "Founder survey is simulated" | Founder survey uses simulated respondents |
| "Two minds. One document." (final) | Multi-user editing of one document |
| "The code and the rest of the work are one click away." (final) | The GitHub and Portfolio links |
| "Built by PrabhuSiddarth" (footer) | Required footer |
| Meta title "Coedit: write together, decide with a council"; description "Coedit is an early preview: realtime collaborative docs and sheets, a single-user canvas, an AI council, and docLM, a small model fine-tuned for one task: suggesting edits." | Status; product facts; docLM one task |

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
```
