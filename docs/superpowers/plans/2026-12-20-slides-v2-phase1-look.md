# Slides v2, phase 1 (Look) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Decks get themes that restyle the whole deck, slide layouts with placeholders, a template gallery when creating a deck, and rotation and opacity on every element.

**Architecture:** Themes are code (`lib/slide-themes.ts`); a deck stores only `meta.theme`. Element colours may be `"theme:<token>"` references, resolved at render time, so a theme switch writes one key. Layouts are pure functions that return placeholder elements. Templates are `DeckContent` values loaded through the existing pending-import path.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs, `next/font/google`, pptxgenjs, jszip, vitest (+ jsdom).

**Spec:** `docs/superpowers/specs/2026-12-20-slides-v2-design.md` (goals A1–A4, B9, B12 opacity; data model; .pptx; builder's calls).

## Global Constraints

- Additive data model only: a v1 deck (no `meta.theme`, literal colours, no `rot`/`opacity`/`role`/`font`) must open, render and export as before.
- Missing `meta.theme` = `"classic"`, and classic reproduces v1's look exactly: bg `#ffffff`, text `#0f172a`, shape fill `#e2e8f0`, font `Arial, Helvetica, sans-serif` (pptx `Arial`).
- Theme tokens: `bg`, `text`, `muted`, `accent1`–`accent6`. Reference form `"theme:<token>"`. Font references `"theme:title"`, `"theme:body"`.
- Theme ids and order: `classic`, `midnight`, `sunrise`, `forest`, `paper`, `bold`.
- Layout ids: `title`, `title-content`, `two-columns`, `section`, `title-only`, `blank`.
- Limits unchanged: 200 slides, 500 elements per slide.
- New JS dependencies: none expected (`next/font/google` is part of Next). Fonts must be OFL or Apache; note them in the README.
- Theme fonts load only on the slides route and in the new-deck dialog (loaded lazily), not app-wide.
- `make test` and `make lint` green; one commit per green task (AGENTS.md).

## Review Focus

1. A v1 deck opened after this ships looks identical (classic theme, literal colours): Task 3 renders a v1 fixture and compares styles.
2. A newer client writes an unknown theme id or token (`"theme:accent9"`): render falls back to classic / the theme's text colour, no crash: Task 1.
3. One person switches theme while another moves an element: both converge, theme-referenced colours follow, hand-picked literals don't change: Task 2.
4. Rotation values outside 0–359 (negative, 720, `NaN`, a string) normalise on read: Task 2.
5. An empty placeholder shows its prompt only on the editing stage, not in thumbnails, Present or the export: Tasks 3 and 6.

---

### Task 1: Theme definitions and resolution

**Files:**
- Create: `frontend/src/lib/slide-themes.ts`
- Test: `frontend/src/lib/slide-themes.test.ts`

**Interfaces:**
- Produces:
  ```ts
  export type ThemeToken = "bg" | "text" | "muted" | "accent1" | "accent2" | "accent3" | "accent4" | "accent5" | "accent6";
  export const THEME_TOKENS: ThemeToken[];
  export interface FontSpec { css: string; pptx: string }
  export interface SlideTheme { id: string; name: string; colors: Record<ThemeToken, string>; fonts: { title: FontSpec; body: FontSpec } }
  export const THEMES: SlideTheme[];
  export const DEFAULT_THEME = "classic";
  export function getTheme(id: string | undefined | null): SlideTheme;
  export function isThemeRef(value: string): boolean;               // starts with "theme:"
  export function resolveColor(value: string, theme: SlideTheme): string;
  export function resolveFont(value: string, theme: SlideTheme, role: "" | "title" | "subtitle" | "body"): FontSpec;
  ```

- [ ] **Step 1: Write the failing tests** `slide-themes.test.ts`:
  - `classic matches v1`: `getTheme("classic").colors` has `bg "#ffffff"`, `text "#0f172a"`, `accent1 "#e2e8f0"`; both fonts `{ css: "Arial, Helvetica, sans-serif", pptx: "Arial" }`.
  - `six themes in order`: `THEMES.map(t => t.id)` equals the Global Constraints list; every theme has all 9 tokens as `#rrggbb`.
  - `readable`: for every theme, WCAG contrast of `text` on `bg` ≥ 4.5 and `muted` on `bg` ≥ 3 (write a small `contrast(a, b)` helper in the test).
  - `fallbacks`: `getTheme("nope")`, `getTheme(undefined)` → classic; `resolveColor("theme:accent9", t)` → `t.colors.text`; `resolveColor("", t)` → `""`; `resolveColor("#123456", t)` → `"#123456"`; `resolveColor("theme:accent2", t)` → `t.colors.accent2`.
  - `fonts`: `resolveFont("", t, "title")` → `t.fonts.title`; `resolveFont("", t, "")` → `t.fonts.body`; `resolveFont("theme:title", t, "body")` → title; `resolveFont("Georgia", t, "")` → `{ css: "Georgia, serif", pptx: "Georgia" }` for the literal families in `FONT_CHOICES` (export it from this file: `Arial`, `Georgia`, `Verdana`, `Courier New`, and the six theme fonts), and `{ css: "<name>, sans-serif", pptx: "<name>" }` for anything else.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/lib/slide-themes.test.ts`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `slide-themes.ts`. Fonts per theme (title / body): classic Arial/Arial; midnight Space Grotesk/Inter; sunrise Playfair Display/Source Serif 4; forest Lora/Inter; paper Source Serif 4/Source Serif 4; bold Sora/Inter. `css` uses the CSS variables from Task 3 first, for example `var(--font-lora), Lora, Georgia, serif`; Inter and Sora use the app's existing `--font-inter` / `--font-sora`. Colours are the builder's call within the contrast test; `accent1` is the default shape fill.
- [ ] **Step 4: Run** the test. Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): theme definitions and colour/font resolution`.

### Task 2: Model fields, deck theme, themed defaults

**Files:**
- Modify: `frontend/src/lib/slides.ts`
- Test: `frontend/src/lib/slides.test.ts`

**Interfaces:**
- Consumes: `DEFAULT_THEME` (Task 1); `placeholders` (Task 4). Until Task 4 lands, `addSlide` passes `"blank"`; Task 4 wires the call.
- Produces:
  ```ts
  // SlideElement gains:
  rot: number; opacity: number; role: "" | "title" | "subtitle" | "body"; font: string;
  // SlideSnapshot gains:
  layout: string;
  export function readTheme(doc: Y.Doc): string;          // meta.theme ?? "classic"
  export function setDeckTheme(doc: Y.Doc, id: string): void;
  export function normaliseRotation(v: unknown): number;  // 0 <= r < 360; non-finite → 0
  // DeckContent: { theme?: string; slides: { bg: string; notes: string; layout?: string; elements: ImportedElement[] }[] }
  ```

- [ ] **Step 1: Write the failing tests** in `slides.test.ts`:
  - `reads v1 elements with new defaults`: an element written with only v1 keys reads `rot 0, opacity 1, role "", font ""`; slide `layout "blank"`; `readTheme` → `"classic"`.
  - `normaliseRotation`: `-90 → 270`, `720 → 0`, `45.5 → 45.5`, `NaN → 0`, `"x" → 0`. `opacity` clamps `1.5 → 1`, `-1 → 0`.
  - `new toolbar elements use theme references`: `addElement(d,s,"text")` → `color "theme:text"`; `"rect"`/`"ellipse"` → `fill "theme:accent1"`; `"line"` → `stroke "theme:text"`; an explicit `init` value wins. New slides (`addSlide`, `ensureDeck`) get `bg "theme:bg"`.
  - `setDeckTheme on a v1 deck converts only the v1 defaults, once`: literal `#ffffff` bg, `#0f172a` text colour and line stroke, `#e2e8f0` shape fill become their references; `#ff0000` stays; `meta.theme` is set. Calling it again with another id changes only `meta.theme`. It is undoable as one step.
  - `theme switch merges with a concurrent move` (two docs, `sync` helper): A calls `setDeckTheme("midnight")` while B moves a rect; after sync both read theme `midnight`, the moved `x`, and the rect's `fill "theme:accent1"`.
  - `loadDeck keeps the theme and layouts`: `loadDeck(d, { theme: "forest", slides: [{ bg: "theme:bg", notes: "", layout: "title", elements: [] }] })` → `readTheme "forest"`, slide `layout "title"`; without `theme` → `"classic"`.
- [ ] **Step 2: Run** `npx vitest run src/lib/slides.test.ts`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** in `slides.ts`: read the new keys in `readSlide`, using `normaliseRotation` and the clamp; keep `DEFAULTS` unchanged (it is the v1 fallback); apply theme-reference defaults in `addElement` only for keys absent from `init`; `newSlideMap` default `bg` → `"theme:bg"`, plus an optional `layout`; `setDeckTheme` inside `editDeck`, doing the conversion only while `meta.theme` is absent; `loadDeck` writes `meta.theme` and each slide's `layout`.
- [ ] **Step 4: Run** `npx vitest run src/lib/slides.test.ts src/lib/pptx.test.ts`. Expected: PASS (the pptx test still uses literal colours).
- [ ] **Step 5: Commit** `feat(slides): theme references, rotation, opacity, roles in the deck model`.

### Task 3: Rendering with themes, fonts, rotation, opacity and prompts

**Files:**
- Create: `frontend/src/components/editors/slides/fonts.ts`
- Modify: `frontend/src/components/editors/slides/slide-view.tsx`, `present.tsx`, `slides-editor.tsx` (callers only: pass `theme`, wrap the root in the fonts class)
- Test: `frontend/src/components/editors/slides/slide-view.test.ts`

**Interfaces:**
- Consumes: `getTheme`, `resolveColor`, `resolveFont` (Task 1); `SlideElement.rot/opacity/role/font`, `readTheme` (Task 2).
- Produces:
  ```ts
  // fonts.ts
  export const slideFontsClass: string;   // the .variable classes of Lora, Playfair_Display, Space_Grotesk, Source_Serif_4 (next/font/google, subsets ["latin"], display "swap")
  // slide-view.tsx
  export const PROMPT: Record<"title" | "subtitle" | "body", string>; // "Click to add title" | "Click to add subtitle" | "Click to add text"
  export function ElementView(p: { e: SlideElement; theme: SlideTheme; imageUrl?: (id: string) => string; prompts?: boolean }): JSX.Element;
  export function SlideView(p: { slide: SlideSnapshot; theme: SlideTheme; scale: number; imageUrl?: (id: string) => string; prompts?: boolean; children?: React.ReactNode }): JSX.Element;
  ```

- [ ] **Step 1: Write the failing tests** (`renderToStaticMarkup`; mock `./fonts` with `vi.mock` in every test that imports the editor, since `next/font` does not run under vitest):
  - `v1 fixture looks as before`: a v1 text element (`#0f172a`, Arial) and a rect (`#e2e8f0`) under `getTheme("classic")` render `color:#0f172a`, `font-family:Arial, Helvetica, sans-serif` and `background:#e2e8f0`, with no `transform` and no `opacity` style.
  - `references follow the theme`: a rect with `fill "theme:accent1"` renders `midnight`'s `accent1`; a slide with `bg "theme:bg"` renders `midnight`'s `bg`; a literal `#ff0000` stays.
  - `rotation and opacity`: `rot 30, opacity 0.5` → `transform:rotate(30deg)`, `transform-origin:center`, `opacity:0.5`.
  - `prompts only when asked`: an empty text element with `role "title"` renders `Click to add title` with `prompts` and renders nothing without it; one with text never shows the prompt.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides`. Expected: the new test FAILS.
- [ ] **Step 3: Implement.** `ElementView` resolves `fill`/`stroke`/`color` with `resolveColor` and the font with `resolveFont(e.font, theme, e.role)`, then adds the rotation and opacity. The prompt uses `theme.colors.muted`. `SlideView` resolves `slide.bg`. Callers: the editor stage passes `prompts`; the thumbnails, `Present` and the edit textarea (resolved colour and font) do not. The editor reads `readTheme(doc)` alongside `readDeck` (in the same memo). Wrap the editor root `div` in `slideFontsClass`.
- [ ] **Step 4: Run** `npx vitest run src/components/editors/slides src/lib`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): render themes, theme fonts, rotation, opacity and placeholder prompts`.

### Task 4: Layouts

**Files:**
- Create: `frontend/src/lib/slide-layouts.ts`
- Modify: `frontend/src/lib/slides.ts` (`addSlide(doc, afterIndex?, layout = "blank")`), `slides-editor.tsx` (the New slide button becomes a menu)
- Test: `frontend/src/lib/slide-layouts.test.ts`, `slides-editor.test.ts`

**Interfaces:**
- Consumes: `ImportedElement`, `SLIDE_W`, `SLIDE_H` (type and constants from `slides.ts`, type-only import to avoid a cycle).
- Produces:
  ```ts
  export type LayoutId = "title" | "title-content" | "two-columns" | "section" | "title-only" | "blank";
  export const LAYOUTS: { id: LayoutId; name: string }[];   // names: "Title", "Title and content", "Two columns", "Section header", "Title only", "Blank"
  export function placeholders(layout: string): ImportedElement[];  // unknown → []
  export function addSlide(doc: Y.Doc, afterIndex?: number, layout?: string): string | null;  // in slides.ts
  ```

- [ ] **Step 1: Write the failing tests:**
  - `slide-layouts.test.ts`: `placeholders("title")` has one `role "title"` and one `role "subtitle"`; `title-content` has a title and a body; `two-columns` a title and two bodies side by side, not overlapping; `section` a title and a subtitle; `title-only` one title; `blank` and `"nope"` → `[]`. All are `type "text"` with `text ""`, `color "theme:text"`, `font ""` and boxes inside `0..SLIDE_W` × `0..SLIDE_H`. Titles are larger than bodies.
  - `slides.test.ts`: `addSlide(d, 0, "two-columns")` creates a slide with `layout "two-columns"` and those three elements; it is undoable as one step.
  - `slides-editor.test.ts`: clicking `New slide` opens a menu with the six layout names; choosing "Title and content" adds a slide with a title and a body, and selects it.
- [ ] **Step 2: Run** the three test files. Expected: FAIL.
- [ ] **Step 3: Implement** `placeholders` (positions are the builder's call within the test), `addSlide`'s layout argument (elements created through the same path as `addElement`, in the same transaction), and the menu (`DropdownMenu` from `components/ui`, trigger `aria-label="New slide"`).
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): slide layouts with placeholders`.

### Task 5: Editor controls: theme menu, palette, font, rotation, opacity

**Files:**
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`
- Test: `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: `THEMES`, `THEME_TOKENS`, `FONT_CHOICES`, `resolveColor` (Task 1); `setDeckTheme`, `readTheme`, `normaliseRotation`, `updateElements` (Task 2).
- Produces: no exports. The controls, by accessible name:
  - Toolbar `Theme` menu: one item per theme (its name and 6 swatches), current one checked.
  - Inspector `Color` gains a palette row: buttons `aria-label="Theme colour <token>"`; the current reference shows as pressed; the native picker still sets a literal.
  - Text: `Font` select with "Title font (theme)" = `theme:title`, "Body font (theme)" = `theme:body`, then `FONT_CHOICES`.
  - Every element: `Rotation` number input (degrees) and `Opacity` range (0–100 %); a rotate handle above the selection (drag; Shift snaps to 15°). The gesture kind is `"rotate"`, with one write on release as for move.

- [ ] **Step 1: Write the failing tests** (existing harness):
  - `theme switch restyles references only`: add a rectangle (theme reference) and set a second one's fill to `#ff0000`; choose `Midnight` in `Theme`. The first rect's rendered background is midnight's `accent1`, the second stays `#ff0000`, and `readTheme` is `"midnight"`.
  - `palette sets a reference`: select the rect and click `Theme colour accent3` → its `fill` is `"theme:accent3"`.
  - `rotation and opacity fields`: type `-30` in `Rotation` → stored `rot 330`; set `Opacity` to 40 → `opacity 0.4`.
  - `font select`: choose "Title font (theme)" on a text box → `font "theme:title"`.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides`. Expected: FAIL.
- [ ] **Step 3: Implement** the controls. Rotation angle from the pointer is `atan2` about the element centre in slide coordinates, using `normaliseRotation`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): theme menu, theme palette, fonts, rotation and opacity controls`.

### Task 6: .pptx: theme, fonts, rotation, opacity

**Files:**
- Modify: `frontend/src/lib/pptx.ts`, `slides-editor.tsx` (pass the deck's theme to export)
- Test: `frontend/src/lib/pptx.test.ts`

**Interfaces:**
- Consumes: `getTheme`, `resolveColor`, `resolveFont` (Task 1).
- Produces: `exportPptx(deck: SlideSnapshot[], title: string, imageData?: (blobId: string) => Promise<string | null>, themeId?: string): Promise<Blob>`. Import adds `rot` to `ImportedElement`.

- [ ] **Step 1: Write the failing tests:**
  - `themes export as literals`: a deck with `bg "theme:bg"`, a rect `fill "theme:accent2"` and a text box with `font "theme:title"`, exported with `"sunrise"` and re-imported, gives sunrise's literal colours. The text's `fontFace` in the slide XML is sunrise's title `pptx` name (read `ppt/slides/slide1.xml` with JSZip and look for `typeface="Playfair Display"`).
  - `rotation round trip`: a rect with `rot 30` imports with `rot` within 0.5 of 30.
  - `opacity`: a rect with `opacity 0.4` writes `<a:alpha val="40000"/>` in its fill.
  - `empty placeholders are skipped`: an empty `role "title"` box produces no text shape; a slide with only that box imports with 0 elements.
  - The existing round-trip test still passes unchanged (classic by default).
- [ ] **Step 2: Run** `npx vitest run src/lib/pptx.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.** Export: resolve every colour and font through the theme, `rotate: e.rot`, fill or `transparency: Math.round((1 - e.opacity) * 100)` (also for text and images), skip empty placeholders. Import: `rot = Number(xfrm.getAttribute("rot") ?? 0) / 60000` through `normaliseRotation`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): export themes, fonts, rotation and opacity to .pptx; import rotation`.

### Task 7: Templates and the new-deck gallery

**Files:**
- Create: `frontend/src/lib/slide-templates.ts`, `frontend/src/components/app/new-deck-dialog.tsx`
- Modify: `frontend/src/components/app/file-tree.tsx` (`newFile("slides", …)` opens the gallery, loaded with `next/dynamic`), `README.md` (theme fonts: names and OFL/Apache licences)
- Test: `frontend/src/lib/slide-templates.test.ts`, `frontend/src/components/app/new-deck-dialog.test.ts`

**Interfaces:**
- Consumes: `DeckContent`, `loadDeck`, `readDeck`, `readTheme` (Task 2); `placeholders` (Task 4); `SlideView`, `slideFontsClass` (Task 3); `setPendingImport` (existing).
- Produces:
  ```ts
  export interface SlideTemplate { id: string; name: string; description: string; content: () => DeckContent | null } // null = Blank
  export const TEMPLATES: SlideTemplate[];  // ids in order: "blank", "pitch", "project-update", "lesson", "report", "portfolio"
  export function NewDeckDialog(p: { onSubmit: (name: string, templateId: string) => void; onClose: () => void }): JSX.Element;
  ```

- [ ] **Step 1: Write the failing tests:**
  - `slide-templates.test.ts`: the ids are in order; `blank.content()` is `null`; every other template loads with `loadDeck` into a fresh Y.Doc, uses a theme id from `THEMES` other than classic, has 3–8 slides each with a valid `layout`, every element inside the slide, no empty placeholders (templates ship with text), and no `blobId`.
  - `new-deck-dialog.test.ts` (jsdom; mock `@/components/editors/slides/fonts`): it shows the name field (default "Untitled slides") and six template cards named as `TEMPLATES`, with Blank selected; picking "Pitch" and submitting calls `onSubmit("Untitled slides", "pitch")`; an empty name disables Create.
- [ ] **Step 2: Run** both. Expected: FAIL.
- [ ] **Step 3: Implement.** Templates are built from `placeholders(...)` filled with short original copy (no stock images). The dialog shows each first slide with `SlideView` at about 0.15 scale under the template's theme. In the file tree's submit: `createFile`, then, when `content()` is not null, `setPendingImport(created.id, { kind: "slides", deck })` before navigating (as import does).
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): template gallery when creating a deck`.

### Task 8: Full gates and browser check

**Files:** none new (fixes only, if the checks find something).

- [ ] **Step 1:** `make test` and `make lint` from the repo root. Expected: all green. The four backend RAG script tests need `ANTHROPIC_BASE_URL` unset in the shell; run them with `env -u ANTHROPIC_BASE_URL` if the session sets it. The backend RAG indexer reads slide text through `text`, which is unchanged. Confirm `test_rag*` slides tests pass.
- [ ] **Step 2:** Browser check against a throwaway compose project (as for the RAG check: `-p coedit_slidescheck`, its own ports, `down -v` afterwards; `smoke-*@example.com` users only). Rebuild web. Then:
  - create a deck from "Pitch" and from Blank
  - switch theme (references restyle, a hand-picked colour stays)
  - add each layout
  - rotate and fade a shape
  - Present
  - export and re-import a .pptx
  - open the v1 fixture deck: it looks unchanged

  Expected: no console errors; screenshots match the spec's description.
- [ ] **Step 3:** Commit any fixes (one commit), then open the phase-1 PR.
