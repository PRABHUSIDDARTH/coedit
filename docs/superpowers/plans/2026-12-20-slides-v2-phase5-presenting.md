# Slides v2, phase 5 (Presenting) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deck can have a transition per slide and an entrance animation per element, both played in Present, and "Presenter view" opens an audience window on a second screen while the presenter's window shows the current slide, the next slide, the notes, a timer and the slide count, with either window advancing both.

**Architecture:** Transitions and animations are two additive keys (`slide.transition`, `element.anim`, plain objects like `crop`), read through allowlists. All playback maths (step order, next/previous state, keyframes) is pure code in `lib/slide-motion.ts`; Present only applies it, with the Web Animations API, skipped under `prefers-reduced-motion`. The two windows are two copies of the app on one origin, each with its own Y.Doc session, joined by a `BroadcastChannel` that carries only `{ slide, step }` (spec: "Presenter view sync", option 1). The audience window is a new bare route outside the app shell.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs, vitest (+ jsdom). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-20-slides-v2-design.md` (goals C14 to C16; data model rows `transition` and `anim`; "Presenter view sync"; builder's calls "Animations play on click, in `order`" and "Presenter timer counts up from when Present starts and can be reset"). Phases 1 to 4 are merged; comments (goal 17) are phase 6.

## Global Constraints

- Additive: a deck with no transition and no animation opens, renders, exports, edits and presents exactly as before (a slide with no `transition` reads as `{ kind: "none", ms: 400 }`; an element with no `anim` reads as `null`).
- Transition kinds: `none`, `fade`, `slide`, `zoom`. Entrance kinds: `appear`, `fade`, `fly-left`, `fly-right`, `fly-up`, `zoom`. Anything else from a peer reads as none. Durations are clamped to 100–2 000 ms, default 400 (spec: 300–500 ms).
- Animations play on click, in `order`; there is no "with previous". The stored `order` is never trusted: playback ranks elements by `(order, z, id)`, so duplicate, missing or huge values still give a total order.
- A transition plays on the incoming slide only (no outgoing animation). Nothing animates under `prefers-reduced-motion: reduce`: slides cut and every element is simply shown.
- Only the editor, thumbnails and the single-screen and audience views differ in animation state: thumbnails and the stage always show every element.
- The channel carries `{ slide, step }` and nothing else about the deck; deck content comes from each window's own Y.Doc. Messages are validated (integers, clamped to the deck) before use. Same origin only.
- Without a second window (popup blocked) Present falls back to today's single full screen, with a toast. Viewers can present and open the presenter view; they cannot change transitions or animations.
- Transitions and animations are not exported to .pptx; a toast on export lists them as left out when the deck has any (spec, ".pptx"). No backend or sync change. `make test` and `make lint` green; one commit per green task (AGENTS.md).

## Review Focus

1. Hostile `transition` and `anim` values from a peer, the clipboard or an import (unknown kinds, `NaN`, negative or huge `ms` and `order`, strings, arrays, an object with `__proto__`): the readers return a bounded valid value or none, and playback never throws or stalls (Task 1).
2. Two animated elements with the same `order`, a gap, or an element deleted or un-animated while a presentation is running: steps stay a total order, `step` never points past the last animation, the slide never ends up half-revealed with no way forward (Tasks 1, 3).
3. Stepping backwards: Back from the first click of a slide returns to the previous slide fully revealed, and Back at the very start does nothing (Tasks 1, 3, 4).
4. A peer edits the deck, adds or deletes slides, or changes the slide you are on, while presenting: the slide index is clamped, the presentation does not crash or jump to a different slide's step (Tasks 3, 4).
5. Channel messages from another tab, a closed partner window, or garbage (wrong shape, `NaN`, index out of range, a `hello` flood): ignored or clamped; closing the presenter ends the audience window and vice versa; reduced motion and a blocked popup both fall back cleanly (Task 4).

---

### Task 1: Motion model and playback maths

**Files:**
- Create: `frontend/src/lib/slide-motion.ts`, `frontend/src/lib/slide-motion.test.ts`
- Modify: `frontend/src/lib/slides.ts`, `frontend/src/lib/slides.test.ts`, `frontend/src/lib/slide-clipboard.ts`, `frontend/src/lib/slide-clipboard.test.ts`

**Interfaces:**
- Produces, in `slide-motion.ts`:
  - `export type TransitionKind = "none" | "fade" | "slide" | "zoom"`, `export interface Transition { kind: TransitionKind; ms: number }`, `export const NO_TRANSITION: Transition` (`none`, 400), `export function cleanTransition(raw: unknown): Transition`
  - `export type AnimKind = "appear" | "fade" | "fly-left" | "fly-right" | "fly-up" | "zoom"`, `export interface Anim { kind: AnimKind; order: number }`, `export function cleanAnim(raw: unknown): Anim | null`
  - `export function animSteps(elements: { id: string; z: number; anim?: Anim | null }[]): string[]` (ids of animated elements in playback order, ranked by `(order, z, id)`)
  - `export interface PlayState { slide: number; step: number }`
  - `export function clampState(slides: { elements: { id: string; z: number; anim?: Anim | null }[] }[], s: PlayState): PlayState` (integers; slide into range, step into `0..animSteps(slide).length`; an empty deck gives `{0,0}`)
  - `export function advance(slides, s: PlayState): PlayState` (step + 1 while the slide has unplayed animations, else next slide at step 0; stays put on the last slide when fully revealed) and `export function retreat(slides, s: PlayState): PlayState` (step − 1 while step > 0, else the previous slide with every animation revealed; stays put at `{0,0}`)
  - `export function hiddenIds(elements, step: number): Set<string>` (animated ids with rank > step; rank is 1-based)
  - `export function entranceKeyframes(kind: AnimKind): Keyframe[]` and `export function transitionKeyframes(kind: TransitionKind): Keyframe[]` (`appear` and `none` give `[]`; otherwise opacity and a transform, as plain `Keyframe` objects)
- Produces, in `slides.ts`: `SlideSnapshot` gains `transition: Transition`; `SlideElement` gains `anim: Anim | null` (`DEFAULTS.anim = null`); `ElementPatch` omits `anim`; and
  - `setTransition(doc: Y.Doc, slideIds: string[], t: Transition): void` (one `editDeck`; a `none` transition deletes the key; "apply to all" is the caller passing every slide id)
  - `setAnim(doc: Y.Doc, slideId: string, ids: string[], kind: AnimKind | null): void` (one `editDeck`; `null` deletes the key and renumbers the rest; an element that already has an `anim` keeps its `order` and takes the new kind; a new one gets `order` = one more than the current largest; ids that no longer exist are skipped)
  - `moveAnim(doc: Y.Doc, slideId: string, id: string, by: -1 | 1): void` (swaps the element's place in `animSteps`; renumbers every animated element `1..n` in the same `editDeck`)
- Consumes: `editDeck`, `elementsOf`, `slides` from `slides.ts`.

- [ ] **Step 1: Write the failing tests.** In `slide-motion.test.ts`:
  - `cleanTransition`: `{ kind: "fade", ms: 99999 }` gives `ms: 2000`; `ms: -5` gives 100; `NaN` and a string give 400; an unknown kind, `undefined`, an array, `null` and `JSON.parse('{"__proto__":{"kind":"fade"}}')` give `NO_TRANSITION`. `cleanAnim`: unknown kind gives `null`; `order` that is `NaN`, negative, fractional or huge becomes a finite integer in `0..1000`.
  - `animSteps` with equal orders breaks ties by `z` then `id`; elements without `anim` are absent; gaps and duplicates still give each id once.
  - `advance`/`retreat` on a three-slide fixture (slide 1 has 2 animations, slide 2 none, slide 3 one): walk forward from `{0,0}` and assert the exact sequence `{0,1} {0,2} {1,0} {2,0} {2,1} {2,1}` (stays on the end); walk back from `{2,1}` asserts `{2,0} {1,0} {0,2} {0,1} {0,0} {0,0}` (Review Focus 3).
  - `clampState`: a step past the last animation (an element was un-animated) is clamped; a slide index past the end (slides deleted) is clamped; `NaN` and negatives give 0; an empty deck gives `{0,0}` (Review Focus 2 and 4).
  - `hiddenIds` at step 0, 1, 2 for two animated elements and one plain one.
  - `entranceKeyframes("appear")` is `[]`; every other kind returns at least two frames whose first frame has `opacity` 0 (fly kinds also a `translate`), ending at the identity; the same for `transitionKeyframes`.
  - In `slides.test.ts` (new `describe("motion")`): a slide with no `transition` reads `NO_TRANSITION`; `setTransition` over two slide ids shows on both and is one undo step; `setTransition` with `none` removes the key; a hostile stored `transition` (`{ kind: "spin", ms: 1e9 }`) reads as `NO_TRANSITION`. `setAnim` gives `order` 1, 2, 3 to three elements in the order they are animated; un-animating the middle one renumbers to 1, 2; `moveAnim(…, +1)` swaps two and the snapshot's `animSteps` reflects it; both are one undo step; two clients that both animate a different element at once end with distinct-or-tied orders that still give a total `animSteps`. `duplicateSlide` copies the transition and every `anim` (check by changing the copy and leaving the original alone), and `loadDeck` accepts both.
  - In `slide-clipboard.test.ts`: copy and paste an animated element keeps its `anim` (the pasted element gets `order` after the slide's existing ones, so pasting never reorders others); a hostile `anim` in a payload is cleaned.
- [ ] **Step 2: Run them and watch them fail.** Run: `cd frontend && npx vitest run src/lib/slide-motion.test.ts src/lib/slides.test.ts src/lib/slide-clipboard.test.ts`. Expected: FAIL (module and functions missing).
- [ ] **Step 3: Implement `slide-motion.ts`** per the Interfaces; plain functions, no React, no Yjs. Stored `transition` and `anim` are plain objects (like `crop`), read with `cleanTransition`/`cleanAnim` in `readSlide`; `readSlide` returns the snapshot's `transition` and `anim`.
- [ ] **Step 4: Implement the `slides.ts` changes.** `addElement` skips the `anim` key when null; `duplicateSlide`'s generic copy and `loadDeck` already copy plain values, so add the two keys only where an allowlist names fields. `ImportedElement`/`DeckContent` carry `anim` and `transition`; `loadDeck` cleans them. `slide-clipboard.ts` `cleanElement` adds `anim: cleanAnim(o.anim)`; `pasteElements` re-numbers pasted `order` values to follow the slide's current largest, keeping their relative order.
- [ ] **Step 5: Run the three test files, then `cd frontend && npx vitest run` and `npx tsc --noEmit`.** Expected: PASS, no type errors. (Existing `SlideSnapshot`/`SlideElement` literals in tests gain the new fields; fix those helpers the way phase 4 fixed `crop`.)
- [ ] **Step 6: Commit.** `git add frontend/src && git commit -m "feat(slides): transition and animation model"`

---

### Task 2: Transition and animation controls in the inspector

**Files:**
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: `setTransition`, `setAnim`, `moveAnim`, `Transition`, `Anim`, `animSteps`, and `SlideSnapshot.transition`, `SlideElement.anim` from Task 1.
- Produces: no new exports. UI with these accessible names (the tests use them):
  - slide inspector (shown when nothing is selected, under "Slide background"): a `Transition` select (`None`, `Fade`, `Slide`, `Zoom`), a `Duration` number field in ms, and an `Apply to all slides` button;
  - element inspector (one or more elements selected, not tables' cell mode): an `Animation` select (`None`, `Appear`, `Fade in`, `Fly in from left`, `Fly in from right`, `Fly in from below`, `Zoom in`);
  - slide inspector also lists `Animation order`: one row per animated element (its type or first words of its text, plus its animation), each with `Move earlier` and `Move later` buttons (first and last row disable one each). Selecting a row selects the element.

- [ ] **Step 1: Write the failing tests** (jsdom, like the phase 3 and 4 editor tests). Changing `Transition` to Fade writes `transition` on the current slide only; `Apply to all slides` writes it on every slide in one undo step; `Duration` clamps to 100–2 000; choosing an `Animation` on a selected element writes `anim`; with two animated elements the order list shows two rows and `Move later` on the first swaps them; setting `Animation` to `None` removes the row; for a viewer every one of these controls is disabled and no key is written.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/slides/slides-editor.test.ts`. Expected: FAIL (controls absent).
- [ ] **Step 3: Implement the controls** in the existing inspector, using the same select and button components as the crop and table controls. Multi-selection sets the same kind on all selected (`setAnim` with several ids, in selection order of the slide's z-order).
- [ ] **Step 4: Run the editor tests, then the whole frontend suite, `npx tsc --noEmit` and `pnpm lint`.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(slides): transition and animation controls"`

---

### Task 3: Play transitions and animations in Present

**Files:**
- Modify: `frontend/src/components/editors/slides/present.tsx`, `frontend/src/components/editors/slides/slide-view.tsx`, `frontend/src/components/editors/slides/slides-editor.tsx`
- Create: `frontend/src/components/editors/slides/present.test.ts`

**Interfaces:**
- Consumes: `advance`, `retreat`, `clampState`, `hiddenIds`, `entranceKeyframes`, `transitionKeyframes`, `PlayState` from Task 1.
- Produces:
  - `SlideView` gains an optional prop `hidden?: ReadonlySet<string>` (those elements are not rendered; default none, so the stage and thumbnails are unchanged) and an optional `elementRef?: (id: string, node: HTMLElement | null) => void` (called for each element's wrapper so Present can animate the one that just appeared). If wrapping each element adds an element, the wrapper is `position: absolute; inset: 0; pointer-events: none` with children keeping their own events, and does not change any layout, rotation or opacity.
  - `Present` props become `{ slides; theme; start; onExit; imageUrl?; state?: PlayState; onState?: (s: PlayState) => void }`. Uncontrolled (as today) when `state` is omitted; controlled when given, which is how Task 4 drives it. Keys: Right, Down, PageDown, Space, Enter and a click call `advance`; Left, Up, PageUp, Backspace call `retreat`; Home and End jump to the first slide and to the last slide fully revealed; Escape exits.
  - The "N / M" counter stays; while a slide has unplayed animations it is unchanged (the count is of slides).

- [ ] **Step 1: Write the failing tests** (`react-dom/server` + jsdom per the repo's pattern; stub `Element.prototype.animate` with a spy, and `window.matchMedia` for reduced motion). A slide with two animated elements first renders neither; one click renders the first and calls `animate` once with `entranceKeyframes(kind)` and the slide's duration; the second click renders both; the third moves to the next slide and calls `animate` with `transitionKeyframes` of that slide's `transition` and its `ms`; Back from the next slide shows the previous slide with both elements and calls no entrance animation; `appear` and `none` call `animate` zero times; with `matchMedia("(prefers-reduced-motion: reduce)")` matching, `animate` is never called and every element is shown at once (no click-through needed); when the `slides` prop changes so that the current slide is gone or its animation count drops, the shown state is the clamped one and Escape, Right and Left still work (Review Focus 2 and 4); without `Element.prototype.animate` (older jsdom) nothing throws.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/slides/present.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.** Keep `state` as `PlayState` (internal `useState`, or the controlled prop), always passed through `clampState(slides, …)` at render so a deck that changes underneath never indexes past the end. On a step or slide change, run the incoming animation once with `node.animate(keyframes, { duration: ms, easing: "ease-out", fill: "both" })`; a slide change animates the slide's wrapper with `transitionKeyframes`. Guard `typeof node.animate === "function"` and the reduced-motion query. In the editor, `Present` keeps being given the live `deck`, and the editor passes `start` as before.
- [ ] **Step 4: Run Present's tests, the whole suite, `tsc`, lint.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(slides): play transitions and animations in Present"`

---

### Task 4: Presenter view and the audience window

**Files:**
- Create: `frontend/src/lib/present-channel.ts`, `frontend/src/lib/present-channel.test.ts`, `frontend/src/components/editors/slides/presenter-view.tsx`, `frontend/src/components/editors/slides/presenter-view.test.ts`, `frontend/src/components/editors/slides/audience-window.tsx`, `frontend/src/app/present/[id]/page.tsx`
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: `PlayState`, `clampState`, `advance`, `retreat` (Task 1); the controlled `Present` (Task 3); `useCollab`, `useFileLookup`, `readDeck` and the deck-observing code in `Surface` (extract it into a small `useDeck(doc)` hook in `use-deck.ts` and use it from both, no behaviour change); `RequireAuth`.
- Produces, in `present-channel.ts`:
  - `export type PresentMessage = { t: "state"; slide: number; step: number } | { t: "hello" } | { t: "end" }`
  - `export function parseMessage(raw: unknown): PresentMessage | null` (shape and type check; `slide`/`step` must be finite integers, 0–100 000, else `null`)
  - `export function openPresentChannel(fileId: string, onMessage: (m: PresentMessage) => void): { post: (m: PresentMessage) => void; close: () => void }` (a `BroadcastChannel` named `coedit-present:<fileId>`; messages go through `parseMessage`; a missing `BroadcastChannel` gives a no-op channel)
- Produces: `PresenterView({ slides, theme, state, onState, notes?, onExit, imageUrl })` (the presenter's screen: current slide large, next slide small (or "End of slides"), the slide's speaker notes, "Slide N of M", a timer `mm:ss` counting up from when the view mounted with a `Reset timer` button, `Previous`/`Next` buttons, same keys as Present); `AudienceWindow({ fileId })` (opens its own `useCollab`, renders `Present` controlled from the channel, hides all chrome, the first click requests fullscreen); the route `/present/[id]` (client page: `RequireAuth` then `AudienceWindow`, no app shell; reads `?from=<n>`).
- The `Present` split in the toolbar becomes a menu: `Present` (from the first slide), `From current slide`, `Presenter view` (menu items with exactly these names).

- [ ] **Step 1: Write the failing tests.** `present-channel.test.ts`: `parseMessage` accepts the three shapes and rejects `{ t: "state", slide: NaN }`, negatives, fractions, `1e9`, a string `slide`, arrays, `null`, extra types (Review Focus 5); two channels with the same file id exchange a message through a fake `BroadcastChannel`, a different file id does not receive it, a message the parser rejects never reaches `onMessage`; `close` stops delivery; no `BroadcastChannel` in the environment returns a channel whose `post` and `close` do nothing. `presenter-view.test.ts`: shows current and next slide, the current slide's notes, "Slide 2 of 5", an "End of slides" next panel on the last slide; the timer shows `00:00` then `01:05` under fake timers and `Reset timer` returns it to `00:00`; `Next` and the Right key call `onState` with `advance`'s result, Left with `retreat`'s; the notes are rendered as text, never HTML. `slides-editor.test.ts`: the `Present` menu offers the three items; choosing `Presenter view` calls `window.open` with a URL ending `/present/<fileId>?from=<index>` and shows the presenter view; when `window.open` returns `null` it shows a toast and falls back to the single-screen Present instead (Review Focus 5); the presenter's state changes are posted on the channel and a `state` message received from the audience moves the presenter; closing the presenter posts `end`.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/present-channel.test.ts src/components/editors/slides`. Expected: FAIL.
- [ ] **Step 3: Implement.** The presenter window owns no authority: both windows hold `PlayState` and post it on every local change, and apply a received state through `clampState` against their own deck (so a stale index can never go out of range). On `hello` a window replies with its current state, so a late-opened audience window catches up; the audience sends `hello` on mount. `end` or `pagehide` in one window makes the other call `onExit`/`window.close()` (guard `window.close` for windows not opened by script). The audience's `imageUrl` is built as `Surface` builds it. Reuse the viewer-safe path: nothing in these views writes to the doc.
- [ ] **Step 4: Run the new tests, the whole suite, `tsc`, lint.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(slides): presenter view and audience window"`

---

### Task 5: Left-out toast, browser check, docs

**Files:**
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx` (the export button), `frontend/src/components/editors/slides/slides-editor.test.ts`, `docs/FEATURE_GAPS.md`
- Test: browser check, nothing new beyond the above.

**Interfaces:**
- Consumes: `SlideSnapshot.transition` and `SlideElement.anim`.
- Produces: `.pptx` export shows `toast.info("Left out of the .pptx: transitions, animations")` (naming only what the deck actually has) after the download starts; a deck with neither shows no extra toast.

- [ ] **Step 1: Write the failing tests.** Exporting a deck that has a transition shows the toast naming transitions only; one with an animation and a transition names both; neither shows none. (Mock the pptx writer the way the existing export tests do.)
- [ ] **Step 2: Run to see them fail, then implement** the check next to the export handler. Run: `cd frontend && npx vitest run src/components/editors/slides/slides-editor.test.ts`. Expected: FAIL, then PASS.
- [ ] **Step 3: Gates.** Run `make lint`, `make licences`, then `cd frontend && npx vitest run`. Expected: green. (No backend or sync change; the backend and sync suites need not run.)
- [ ] **Step 4: Browser check** on a throwaway stack: `docker compose -p coedit_slidescheck up -d --build`, browse `http://127.0.0.1:5173`, use only a `smoke-*@example.com` account. Check: set Fade and Zoom on slides, apply to all, animate three elements, reorder them, Present and click through (animations in order, transitions play, Back reveals fully), the browser's reduced-motion setting cuts instead of animating, `Presenter view` opens the audience window and either window advances both, closing one ends the other, notes and timer show, a blocked popup falls back to single screen, Escape leaves, the console is clean. Fix findings in their own commit with a failing test first. Tear down with `docker compose -p coedit_slidescheck down -v` (never on the main `coedit` project). Report what the pane could not drive (a second physical screen, fullscreen on the audience window).
- [ ] **Step 5: Docs.** In `docs/FEATURE_GAPS.md` row 17, add "Transitions, entrance animations and a presenter view (phase 5; not exported to .pptx)" and change "Still missing" to comments and charts. Commit with `git add -f docs/FEATURE_GAPS.md` (docs are in `.git/info/exclude`).
- [ ] **Step 6: Commit.** `git commit -m "feat(slides): say what the .pptx leaves out; phase 5 docs"`
