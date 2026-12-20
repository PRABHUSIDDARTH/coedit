# Slides v2, phase 2 (Editing) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Slides editor edits like PowerPoint: select and move several elements, group them, copy and paste, align and distribute, snap while dragging, draw more shapes and arrows, and see where others have selected.

**Architecture:** Pure maths (bounds, align, distribute, snap, group expansion) lives in `lib/slide-arrange.ts` and is tested without React. Document operations (`groupElements`, `moveElements`, `pasteElements`, …) live in `lib/slides.ts` / `lib/slide-clipboard.ts`, each one `editDeck` transaction so one action is one undo step. The editor changes its selection from one id to a set of ids and calls those functions. Peers' selections ride on Yjs awareness (`slideSel`), never in the document.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs (+ awareness), pptxgenjs, vitest (+ jsdom).

**Spec:** `docs/superpowers/specs/2026-12-20-slides-v2-design.md` (goals B6, B7, B8, B10, B13; data model rows `groupId`, `shape`, line fields; builder's calls on snap, clipboard, groups). Phase 1 (`2026-12-20-slides-v2-phase1-look.md`) is merged.

## Global Constraints

- Additive data model: a v1 or phase-1 deck (no `groupId`, `shape`, `arrowStart`, `arrowEnd`, `dash`, `strokeWidth`) opens, renders and exports exactly as before. Missing key = default below.
- New element keys: `groupId: string` (`""` = ungrouped; one level, no nesting), `shape: ShapeKind` (for `type: "shape"`), `arrowStart: boolean`, `arrowEnd: boolean`, `dash: boolean`, `strokeWidth: number` (px; `0` = the v1 default: 4 for lines, 3 for shape outlines).
- `ShapeKind` ids, in menu order: `roundRect`, `triangle`, `diamond`, `rightArrow`, `chevron`, `star`, `speech`. v1 `rect` and `ellipse` types stay as they are.
- Snap distance 6 px on screen (so `6 / scale` slide px). Arrow keys nudge 1 px, Shift + arrow 10 px.
- Clipboard: MIME `application/x-coedit-slides+json`, plain text as fallback (the elements' text joined by newlines).
- Groups: one level; rotation stays per element; resizing a group or a multi-selection scales each member's box.
- Limits unchanged: 200 slides, 500 elements per slide. Paste and duplicate stop at the limit and say so in a toast.
- Peers' selections are awareness only (`slideSel: { slideId: string; ids: string[] }`), drawn in the peer's seat colour (`seatColor`), and cleared when the local selection is empty or the editor unmounts.
- No backend or sync change, so no new permission tests. No new dependencies. Viewers can select, copy and see peers' selections; everything that writes is disabled for them.
- `make test` and `make lint` green; one commit per green task (AGENTS.md).

## Review Focus

1. A peer deletes or ungroups an element I have selected or am dragging: the selection drops the missing id, the release writes nothing for it, nothing throws (Tasks 2, 5).
2. A hostile or stale clipboard payload (wrong version, non-array, NaN/huge numbers, 10 000 elements, text with HTML): `parseClipboard` returns `null` or a clamped payload, never throws; pasted text is data and never HTML (Task 3).
3. Pasting or duplicating past 500 elements pastes what fits, reports the rest, and stays one undo step (Task 3).
4. Groups whose members are on different slides after a peer's cut/paste, or a `groupId` with one member left: treated as ungrouped, never as a phantom group (Tasks 1, 2).
5. Align or distribute on one element, on zero, or with all elements identical: no change and no NaN (Task 2).

---

### Task 1: Model fields: groups, shapes, line styles

**Files:**
- Modify: `frontend/src/lib/slides.ts`, `frontend/src/lib/slides.test.ts`
- Create: `frontend/src/lib/slide-shapes.ts`, `frontend/src/lib/slide-shapes.test.ts`

**Interfaces:**
- Produces (`slide-shapes.ts`):
  ```ts
  export type ShapeKind = "roundRect" | "triangle" | "diamond" | "rightArrow" | "chevron" | "star" | "speech";
  export const SHAPES: { id: ShapeKind; name: string }[];                // menu order from Global Constraints
  export function isShapeKind(v: unknown): v is ShapeKind;
  export function shapePoints(kind: ShapeKind): string | null;           // SVG `points` in a 0..100 box; null for roundRect (drawn with border-radius)
  ```
- Produces (`slides.ts`): `ElementType` gains `"shape"`; `SlideElement` gains `groupId: string; shape: ShapeKind | ""; arrowStart: boolean; arrowEnd: boolean; dash: boolean; strokeWidth: number`; `DEFAULTS` gains `groupId: "", shape: "", arrowStart: false, arrowEnd: false, dash: false, strokeWidth: 0`; `THEMED.shape = { fill: "theme:accent1" }`; `addElement(…, "shape", { shape })` works; `readSlide` reads the new keys (unknown `shape` or non-number width → defaults, width clamped 0–40).
- `ElementPatch` therefore accepts the new keys, so `updateElements` needs no change.

- [ ] **Step 1: Write the failing tests.** `slide-shapes.test.ts`: `SHAPES.map(s => s.id)` equals the Global Constraints list; `shapePoints("roundRect")` is `null`; every other kind returns a string of ≥ 3 `x,y` pairs all within 0–100; `isShapeKind("star")` true, `isShapeKind("blob")` false. `slides.test.ts` (new `describe("phase 2 fields")`): a v1 element reads with the defaults above; `addElement(doc, s, "shape", { shape: "star" })` reads back `type "shape"`, `shape "star"`, fill `theme:accent1`; an unknown `shape` string reads as `""`; `strokeWidth` `-3` reads 0 and `999` reads 40; `duplicateSlide` keeps `groupId` and `shape`.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/lib/slide-shapes.test.ts src/lib/slides.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** both files. Polygon points are the builder's call within the test (a 5-point star as 10 points; speech bubble as a rectangle outline with a tail at the bottom-left).
- [ ] **Step 4: Run.** Expected: PASS, including every existing slides test.
- [ ] **Step 5: Commit** `feat(slides): model fields for groups, shapes and line styles`.

### Task 2: Arrange maths and group operations

**Files:**
- Create: `frontend/src/lib/slide-arrange.ts`, `frontend/src/lib/slide-arrange.test.ts`
- Modify: `frontend/src/lib/slides.ts`, `frontend/src/lib/slides.test.ts`

**Interfaces:**
- Consumes: `SlideElement`, `editDeck`, `elementsOf` (Task 1 types).
- Produces (`slide-arrange.ts`, all pure; it exports `interface Rect { x: number; y: number; w: number; h: number }`, which `slides.ts` and `use-selection.ts` import):
  ```ts
  export function boundsOf(rects: Rect[]): Rect | null;                       // null for []
  export function expandGroups(all: SlideElement[], ids: string[]): string[]; // adds every member of each group an id belongs to; a groupId with one member counts as ungrouped; unknown ids dropped
  export type AlignMode = "left" | "center" | "right" | "top" | "middle" | "bottom";
  export function alignRects(rects: Rect[], mode: AlignMode, to: "selection" | "slide"): Rect[];   // same length, same order; only x or y changes
  export function distributeRects(rects: Rect[], axis: "horizontal" | "vertical"): Rect[];         // equal gaps between neighbours, outer two fixed; < 3 rects returned unchanged
  export interface Guide { axis: "x" | "y"; at: number }
  export function snapRect(moving: Rect, others: Rect[], threshold: number): { dx: number; dy: number; guides: Guide[] };
  export function scaleRects(rects: Rect[], from: Rect, to: Rect): Rect[];   // each rect keeps its relative place and size inside the new bounds; a zero-size `from` axis scales by 1
  ```
  `snapRect` candidates: the slide edges and centre lines (`SLIDE_W`, `SLIDE_H`) plus each other rect's left, centre, right (x) and top, middle, bottom (y); it takes the nearest candidate within `threshold` per axis for any of the moving rect's three lines, and reports a guide per snapped axis.
- Produces (`slides.ts`):
  ```ts
  export function moveElements(doc: Y.Doc, slideId: string, ids: string[], dx: number, dy: number): void;       // one step; ids no longer present are skipped
  export function setElementRects(doc: Y.Doc, slideId: string, rects: Record<string, Rect>): void;              // one step; used by align, distribute and multi-resize
  export function groupElements(doc: Y.Doc, slideId: string, ids: string[]): string | null;                    // needs ≥ 2 existing ids; returns the new groupId (first removes the ids from any old group)
  export function ungroupElements(doc: Y.Doc, slideId: string, ids: string[]): void;                           // clears groupId of every member of every group the ids belong to
  ```
  `deleteElements` is unchanged: callers pass `expandGroups` results.

- [ ] **Step 1: Write the failing tests.** `slide-arrange.test.ts`: `boundsOf([])` null and two rects give their union; `expandGroups` — selecting one member returns all members, an id whose group has one member returns only itself, an unknown id is dropped; `alignRects` left/center/right/top/middle/bottom to selection and to slide (assert exact numbers on a 3-rect fixture), a single rect aligned to selection is unchanged; `distributeRects` horizontal gives equal gaps on 4 rects and returns 2 rects unchanged, identical rects produce no NaN; `snapRect` snaps a rect 4 px from the slide's left edge (`dx -4`, guide `{axis:"x", at:0}`), snaps its centre to another rect's centre, does nothing at 7 px with threshold 6, and snaps both axes at once; `scaleRects` doubling the bounds doubles each offset and size, a width-0 `from` does not produce NaN. `slides.test.ts`: `moveElements` moves two elements as one undo step and skips a deleted id; `setElementRects` writes only x/y/w/h; `groupElements` assigns one shared id, returns `null` for < 2 existing ids, and re-grouping moves ids out of the old group (the old group left with one member reads as ungrouped through `expandGroups`); `ungroupElements` on one member clears the whole group; two clients (two `Y.Doc` synced with `Y.applyUpdate`) moving different elements, and one moving while the other deletes the same element, converge without throwing.
- [ ] **Step 2: Run** the two files. Expected: FAIL.
- [ ] **Step 3: Implement.** Rotated elements use their unrotated box everywhere (builder's call: PowerPoint snaps to the rotated outline, a later refinement); say so in a comment on `snapRect`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): arrange maths, move, group and ungroup`.

### Task 3: Clipboard

**Files:**
- Create: `frontend/src/lib/slide-clipboard.ts`, `frontend/src/lib/slide-clipboard.test.ts`

**Interfaces:**
- Consumes: `SlideElement`, `addElement`-style creation (`MAX_ELEMENTS`), `editDeck`, `readSlide`.
- Produces:
  ```ts
  export const CLIPBOARD_MIME = "application/x-coedit-slides+json";
  export interface ClipboardPayload { version: 1; elements: ImportedElement[] }   // ImportedElement from slides.ts; ids are not carried, groupId values are local labels
  export function serializeElements(elements: SlideElement[]): { json: string; text: string };
  export function parseClipboard(raw: string): ClipboardPayload | null;           // never throws; null unless version 1 and 1..500 elements; unknown types dropped; numbers clamped through the same rules as readSlide; `blobId`s kept (images are workspace blobs); strings capped at 20 000 chars
  export function pasteElements(doc: Y.Doc, slideId: string, payload: ClipboardPayload, offset?: number): { ids: string[]; dropped: number };
  ```
  `pasteElements` runs as one `editDeck` step, gives every element a new id and the next `z` in order, remaps each `groupId` to a fresh one (a group's members stay together, a label used once becomes `""`), offsets by `offset` (default `CASCADE_STEP`) so a paste does not land exactly on the original, copies text into a new `Y.Text`, and stops at `MAX_ELEMENTS`, returning how many it left out as `dropped`.
- Cut = serialise, then `deleteElements`; duplicate = serialise then `pasteElements` on the same slide. Both are composed in the editor (Task 5), not here.

- [ ] **Step 1: Write the failing tests.** Round trip: serialise two grouped elements and one text box, parse, paste into a different `Y.Doc` — the pasted elements have new ids, equal text/fill/size, shifted by the offset, still share one (new) `groupId`, and sit above existing elements. `text` is the text boxes' text joined by `\n`. A single-member group label pastes as `""`. Hostile input to `parseClipboard`: `""`, `"nope"`, `"[]"`, `{"version":2,…}`, `{"version":1,"elements":"x"}`, 501 elements, `{"x": NaN-like "1e999"}`, a `<script>` text value (kept as plain text, no HTML interpretation — assert the stored string equals the input) — each returns `null` or a payload whose numbers are all finite and inside the `clampRect` limits. Pasting 3 elements onto a slide with 499 gives `ids.length 1`, `dropped 2`, one undo step (`createDeckHistory`, one `undo()` removes it).
- [ ] **Step 2: Run** `npx vitest run src/lib/slide-clipboard.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): clipboard serialise, parse and paste`.

### Task 4: Rendering shapes, arrows, dashes and outline width

**Files:**
- Modify: `frontend/src/components/editors/slides/slide-view.tsx`, `frontend/src/components/editors/slides/slide-view.test.ts`

**Interfaces:**
- Consumes: Task 1 fields and `shapePoints`.
- Produces: `ElementView` renders `type "shape"` as an absolutely positioned `<svg viewBox="0 0 100 100" preserveAspectRatio="none">` with one `<polygon points>` (fill resolved through the theme, outline `vector-effect: non-scaling-stroke`), or a `div` with `borderRadius: 24` for `roundRect`. Lines render `strokeWidth || 4` thick, `dashed` when `dash`, and each of `arrowStart` / `arrowEnd` as a CSS-border triangle child at that end. A shape or line that sets none of the new keys has exactly the style it had before.

- [ ] **Step 1: Write the failing tests** (`renderToStaticMarkup`, existing harness): a `star` shape has a `<polygon>` whose `points` equal `shapePoints("star")`; `roundRect` has `border-radius:24px` and no `<polygon>`; a line with `arrowEnd` contains one `data-arrow="end"` node and none for start; `dash` gives `border-top:4px dashed`; `strokeWidth: 10` gives `10px`; a plain v1 line's markup is byte-identical to a snapshot string written in the test; a rotated shape keeps `transform: rotate(…)`; unknown `shape` renders a rectangle, not nothing.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides/slide-view.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** in `ElementView` / `elementStyle`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): render more shapes, arrowheads, dashes and outline width`.

### Task 5: Multi-select, group, clipboard and keyboard in the editor

**Files:**
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`
- Create: `frontend/src/components/editors/slides/use-selection.ts` (the selection set, pruning and marquee maths, so `slides-editor.tsx` does not grow further)

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces (`use-selection.ts`):
  ```ts
  export function useSelection(elements: SlideElement[], slideId: string | undefined): {
    ids: string[];                                   // always group-expanded, always existing elements of the current slide, in z order
    set(ids: string[]): void;                        // expands groups
    toggle(id: string): void;                        // shift-click: adds or removes the id and its group
    clear(): void;
  };
  export function elementsInRect(elements: SlideElement[], rect: Rect): string[];   // elements whose box intersects the marquee
  ```
  Selection resets when the slide changes and drops ids a peer deleted (derived on render, no stale state).
- Editor behaviour (replaces `selected: string | null`):
  - Click selects an element and its group; Shift-click toggles; dragging empty stage draws a marquee that selects intersecting elements; click on empty stage clears (as today).
  - Move, and corner-resize of the selection's bounding box (`scaleRects`), apply to all selected on release as one `setElementRects` step; rotate handle only when exactly one element is selected.
  - Inspector patches (`patch`) apply to all selected ids; with several selected the title reads "N elements" and the rotation field is hidden.
  - Toolbar/inspector buttons: **Group** (≥ 2 selected and not all in one group), **Ungroup** (any grouped), both through `groupElements` / `ungroupElements`.
  - Keyboard: Delete/Backspace deletes the selection; arrows nudge all selected; Ctrl/⌘+A selects all on the slide; Escape clears.
  - Clipboard on the editor root: `onCopy`, `onCut`, `onPaste` events (not key handlers, so the OS clipboard works) write/read `CLIPBOARD_MIME` plus `text/plain`; paste of image files goes through the existing `addImage`; paste of unrecognised text does nothing (no new text box); Ctrl/⌘+D duplicates the selection through serialise + `pasteElements`. Paste and duplicate select the new elements and toast `"Pasted N, skipped M (500 element limit)"` when `dropped > 0`. Inside a textarea or input the browser's own copy/paste is left alone.
  - Read-only: select, copy and Ctrl+A work; cut, paste, duplicate, group, drag and delete do nothing.
- A gesture whose element a peer deleted mid-drag writes nothing for it and does not throw.

- [ ] **Step 1: Write the failing tests.** `use-selection` in `slides-editor.test.ts` or its own `use-selection.test.ts`: `elementsInRect` includes a partly overlapping element and excludes a disjoint one; selecting one member of a group selects all; toggling a grouped id removes the whole group; an id removed from the doc disappears from `ids` on the next render. Editor (existing jsdom harness, using `PointerEvent`/`ClipboardEvent` with a `DataTransfer` stub): shift-click two shapes → inspector says "2 elements"; marquee drag over both selects both; moving the pair one step writes both and one `Undo` restores both; Group then deleting one member's group-mate via click-delete removes the whole group; Ungroup leaves them separate; Ctrl+C then Ctrl+V adds copies selected and offset, with the original untouched; Ctrl+D duplicates; Ctrl+X removes and a paste restores; paste of a payload with 600 elements adds nothing and does not throw; paste of an image `File` calls the upload mutation once; as `readOnly`, paste and Group do nothing; deleting a selected element from a second `Y.Doc` synced into the first mid-gesture leaves no error on release.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): multi-select, group, copy, cut, paste and duplicate`.

### Task 6: Align, distribute and snap guides

**Files:**
- Create: `frontend/src/components/editors/slides/arrange-menu.tsx`
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: `alignRects`, `distributeRects`, `snapRect`, `setElementRects`, the selection from Task 5.
- Produces: `ArrangeMenu({ selected, onAlign(mode, to), onDistribute(axis), disabled })`, a toolbar `DropdownMenu` (`aria-label="Arrange"`) with items **Align left / centre / right / top / middle / bottom**, **Distribute horizontally / vertically**, and a radio pair **Relative to: Selection | Slide**. With one element selected "Selection" falls back to the slide; Distribute is disabled below 3 elements. While moving, `snapRect` (threshold `6 / scale`) adjusts the dragged rectangle and the stage draws each returned `Guide` as a 1 px line in `#f43f5e`; guides vanish on release. Holding Alt while dragging disables snapping.

- [ ] **Step 1: Write the failing tests** (jsdom harness): with three rectangles selected, choosing "Align left" sets all `x` to the leftmost in one undo step; "Relative to: Slide" then "Align centre" puts the bounding box's centre at 640; "Distribute horizontally" equalises gaps and is disabled (`aria-disabled`) with two selected; dragging one element so its left edge ends 4 px from another's right edge lands exactly on it, and a guide element `[data-guide="x"]` exists during the drag and not after release; the same drag with `altKey` does not snap; read-only disables the menu.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides`. Expected: FAIL.
- [ ] **Step 3: Implement.** Snapping applies to the dragged selection's bounding box, with every unselected element as a target.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): align, distribute and snap guides`.

### Task 7: Shape and line tools and inspector controls

**Files:**
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: Tasks 1 and 4.
- Produces: toolbar **Shape** menu (`aria-label="Add shape"`, one item per `SHAPES` entry named by `name`, next to the rectangle and ellipse buttons, which stay) adding `addElement(doc, slide.id, "shape", { shape })`; toolbar **Line** menu (`aria-label="Add line"` replaces the single button) with **Line**, **Arrow**, **Double arrow**, **Dashed line**, adding a `line` with `{}`, `{ arrowEnd: true }`, `{ arrowStart: true, arrowEnd: true }`, `{ dash: true }`. Inspector, for shapes, rects, ellipses and lines: **Outline width** number (0–40, `0` shows as "Default"), and for lines **Dashed**, **Start arrow**, **End arrow** toggles (`aria-pressed`). Shape fill/outline use the existing `Color` controls.

- [ ] **Step 1: Write the failing tests:** choosing "Star" in the Shape menu adds one selected `shape` element with `shape "star"`; "Double arrow" adds a line with both arrows; the End arrow toggle flips `arrowEnd` and a second click flips it back; Outline width `12` writes `strokeWidth 12`, `-5` clamps to `0`, `abc` is ignored; the controls are disabled when read-only; the existing "Add rectangle", "Add ellipse" and "Add text box" buttons still work.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides`. Expected: FAIL.
- [ ] **Step 3: Implement.** Update any existing test that clicked `button[aria-label="Add line"]` to open the menu first.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): shape and line menus with arrow, dash and width controls`.

### Task 8: .pptx for shapes, arrows, dashes and widths

**Files:**
- Modify: `frontend/src/lib/pptx.ts`, `frontend/src/lib/pptx.test.ts`

**Interfaces:**
- Consumes: Task 1 fields.
- Export mapping to pptxgenjs shape names: `roundRect → "roundRect"`, `triangle → "triangle"`, `diamond → "diamond"`, `rightArrow → "rightArrow"`, `chevron → "chevron"`, `star → "star5"`, `speech → "wedgeRoundRectCallout"`. Lines and outlines write `width: (strokeWidth || default) * 0.75` pt, `dashType: "dash"` when `dash`, `beginArrowType` / `endArrowType: "triangle"` for the arrows. Groups are written flat (`groupId` is dropped; the toast already lists omissions, add "groups (kept as separate shapes)"). Import: the inverse preset map (`prst` of `roundRect`, `triangle`, `diamond`, `rightArrow`, `chevron`, `star5`, `wedgeRoundRectCallout` → `type "shape"` with that `shape`, instead of today's "drawn as a rectangle" drop), `a:ln/@w` (EMU ÷ 12700 × 4/3 → px, rounded), `a:prstDash` (any value but `solid` → `dash`), `a:headEnd`/`a:tailEnd` with `type` ≠ `none` → `arrowStart` / `arrowEnd`. `grpSp` is still dropped and reported.

- [ ] **Step 1: Write the failing tests** (existing round-trip harness, tolerance 1%): each of the seven shapes survives export → `parsePptx`; a line with both arrows, dashed, width 10 survives with `arrowStart`, `arrowEnd`, `dash` true and `strokeWidth` within 1 px; a shape outline width survives; a grouped pair exports as two shapes and imports ungrouped; an unmapped preset (`"pentagon"`) is still dropped to a rectangle and reported; a v1 line (no new keys) exports with width 3 pt and no arrows, as before.
- [ ] **Step 2: Run** `npx vitest run src/lib/pptx.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): export and import shapes, arrowheads, dashes and widths`.

### Task 9: Peers' selections on the stage

**Files:**
- Modify: `frontend/src/lib/collab/awareness.ts`, `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`
- Create: `frontend/src/components/editors/slides/peer-selections.tsx`
- Test: `frontend/src/lib/collab/awareness.test.ts` (new, if none exists)

**Interfaces:**
- Produces: `Peer` gains `slideSel?: { slideId: string; ids: string[] }`, parsed defensively from the awareness state (wrong shape → `undefined`; `ids` capped at 500 strings). `PeerSelections({ peers, slideId, elements, scale })` draws a 2 px outline plus a small name tag in `seatColor(peer.seat)` around every element a peer selected on this slide (rotation included, pointer-events none, skipping ids that no longer exist). The editor publishes its own selection with `provider?.awareness.setLocalStateField("slideSel", ids.length ? { slideId, ids } : null)` in an effect and clears it on unmount.

- [ ] **Step 1: Write the failing tests.** `awareness.test.ts`: a fake provider whose awareness has one peer with `slideSel`, one with `slideSel: "x"`, one with 3000 ids → `usePeers` yields the valid one, `undefined`, and 500 ids. Editor: with `usePeers` mocked to return a peer selecting an element, a `[data-peer-selection]` node exists on that slide and not on another slide; a peer selecting a deleted id draws nothing; locally selecting an element calls `setLocalStateField("slideSel", …)` with the slide id and ids, and clearing the selection calls it with `null`.
- [ ] **Step 2: Run** `npx vitest run src/lib/collab src/components/editors/slides`. Expected: FAIL.
- [ ] **Step 3: Implement.** Update the editor test's `usePeers` and `session.provider` mocks as needed.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): show other people's selections on the stage`.

### Task 10: Full gates and browser check

**Files:** none new (fixes only, if the checks find something). Also fix the phase-1 nit: the selection outline's handles must follow a rotated element (rotate the handle layer about the element centre, as the outline already is) — one small test in `slides-editor.test.ts` asserting the handle container carries `rotate(<rot>deg)`.

- [ ] **Step 1:** `make test` and `make lint` from the repo root. Expected: all green (`env -u ANTHROPIC_BASE_URL` for the backend RAG script tests; the backend needs the db container). Update `README.md` only if a dependency was added (none expected) and `docs/FEATURE_GAPS.md` to tick off the items this phase delivers.
- [ ] **Step 2:** Browser check against a throwaway compose project (`-p coedit_slidescheck`, default ports free, `down -v` afterwards; `smoke-*@example.com` users only; open `http://127.0.0.1:5173` for one user and `http://localhost:5173` for a second to check peers). Then:
  - add each of the seven shapes, an arrow, a double arrow and a dashed line
  - shift-click and marquee-select, move, resize and delete several together
  - group, move the group, ungroup
  - copy/paste and duplicate within a slide, paste onto another slide, paste into another deck
  - paste an image from the OS clipboard
  - align and distribute; drag near another element and an edge to see the guides; hold Alt to disable
  - second user selects an element: outline in their seat colour on the first user's stage
  - export to .pptx (the download dialog cannot be driven from the pane; the unit round trip stands in for re-import)
  - open a phase-1 deck: unchanged

  Expected: no console errors; screenshots match the spec's description.
- [ ] **Step 3:** Commit any fixes (one commit), then open the phase-2 PR.
