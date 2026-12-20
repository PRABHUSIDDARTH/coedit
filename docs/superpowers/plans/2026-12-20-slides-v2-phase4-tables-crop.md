# Slides v2, phase 4 (Tables and crop) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A slide can hold a table (rows × columns of plain-text cells; add and remove rows and columns; a header-row style), and an image can be cropped by dragging its edges. Both survive copy, paste, duplicate and a .pptx round trip.

**Architecture:** A table is a new element type `table` whose Y.Map holds `rows: Y.Array<Y.Array<Y.Text>>`, `colW: Y.Array<number>` and `header: boolean` (spec data model). Everything outside the editor works from a plain snapshot (`SlideElement.table`) read by `readSlide`. Crop is a plain `{ l, t, r, b }` value on image elements. Row and column operations, crop maths and table parsing are pure functions in `lib/`; the editor, renderer, clipboard and pptx code call them.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs, pptxgenjs, vitest (+ jsdom). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-20-slides-v2-design.md` (goals B11 and B12; data model rows `crop` and `table`; the `.pptx` section; the non-goal "rich text in table cells"). Phases 1 to 3 are merged. Opacity for every element shipped in phase 1.

## Global Constraints

- Additive: a deck with no table and no crop opens, renders, exports and edits exactly as before. An image with no `crop` key reads as `{ l: 0, t: 0, r: 0, b: 0 }`.
- Table limits: 1–20 rows, 1–12 columns, cell text ≤ 2 000 characters (longer is truncated, never an error). A table always keeps at least one row and one column. `colW` are fractions that sum to 1 (renormalised when read).
- Crop: each side 0–0.95, and `l + r ≤ 0.95`, `t + b ≤ 0.95` (clamped, never an error). The element box is the **visible** part: dragging a crop edge moves the box edge by the same distance, so the picture does not rescale.
- Cell text is plain text. It is rendered as text, never as HTML, and the table has no rich text (spec non-goal).
- Every Yjs type is new per placement: copy, paste, duplicate slide, `loadDeck` and pptx import never reuse a `Y.Array` or `Y.Text` from another place (Yjs throws).
- Viewers see tables and crops and cannot edit them. Limits unchanged (200 slides, 500 elements, 8 MiB sync message). No backend or sync change.
- `make test` and `make lint` green; one commit per green task (AGENTS.md).

## Review Focus

1. Hostile table or crop payloads from a peer, the clipboard or an imported file (10 000 rows, ragged rows, non-string cells, `NaN` or negative `colW`, crop of 5 or `l + r ≥ 1`, markup in cell text): the parser returns a bounded, valid table or null; rendering and export never throw or divide by zero (Tasks 1, 3, 6).
2. Two people add a column (or a row, or delete one) at the same moment: the table converges, every row has the same number of cells, no cell text is lost (Task 1).
3. Copy, paste into another deck, duplicate slide, and the pptx round trip give a table with fresh Yjs types and the same text (Tasks 3, 6).
4. Deleting the last row or column, or the cell a peer is typing in, never leaves an empty or ragged table and never crashes the open editor (Tasks 1, 4).
5. Cropping an image, then resizing it, rotating it, or exporting it: the visible region is the same everywhere (stage, thumbnail, Present, .pptx) (Tasks 2, 5, 6).

---

### Task 1: Table and crop model

**Files:**
- Create: `frontend/src/lib/slide-table.ts` (pure helpers), `frontend/src/lib/slide-table.test.ts`
- Modify: `frontend/src/lib/slides.ts`, `frontend/src/lib/slides.test.ts`

**Interfaces:**
- Produces, in `slide-table.ts`:
  - `export interface TableData { rows: string[][]; colW: number[]; header: boolean }`
  - `export const TABLE_LIMITS = { rows: 20, cols: 12, cell: 2000 }`
  - `export function cleanTable(raw: unknown): TableData | null` (the allowlist: bounded rows and columns, string cells truncated, ragged rows padded with `""`, `colW` finite and positive else even, renormalised to sum 1, `header` boolean; null when `raw` is not an object with a non-empty `rows` array)
  - `export interface Crop { l: number; t: number; r: number; b: number }`, `export const NO_CROP: Crop`, `export function cleanCrop(raw: unknown): Crop` (finite, clamped to the Global Constraints, `NO_CROP` for anything else)
  - `export function evenTable(rows: number, cols: number, header?: boolean): TableData`
- Produces, in `slides.ts`: `ElementType` gains `"table"`; `SlideElement` gains `table?: TableData | null` and `crop: Crop`; `ElementPatch` omits `table`; and
  - `addTable(doc: Y.Doc, slideId: string, rows: number, cols: number): string | null` (new element of type `table`, header on, centred, 640 × 40·rows px; null at the element limit)
  - `setCellText(doc, slideId, id, row: number, col: number, text: string): void` (diff via `setText`, so concurrent typing in one cell merges)
  - `insertTableRow(doc, slideId, id, at: number): void`, `removeTableRow(doc, slideId, id, at: number): void`, `insertTableCol(doc, slideId, id, at: number): void`, `removeTableCol(doc, slideId, id, at: number): void` (clamped indexes; removing the last row or column does nothing)
  - `setTableHeader(doc, slideId, id, on: boolean): void`, `setColWidths(doc, slideId, id, colW: number[]): void`
  - `setCrop(doc, slideId, ids: string[], crop: Crop): void` (image elements only; clamped by `cleanCrop`)
  - `attachTable(e: Y.Map<unknown>, t: TableData): void` (private to the module and used by `addElement`, `duplicateSlide`, `loadDeck`: builds fresh Y types after `e` is integrated)
- Consumes: `editDeck`, `setText`, `elementsOf`, `uid` from `slides.ts`.

- [ ] **Step 1: Write the failing tests.** In `slide-table.test.ts`:
  - `cleanTable` of a 10 000-row object returns 20 rows; a 100-column row returns 12 columns; cells that are numbers or objects become `""`; a 5 000-character cell is 2 000; ragged rows are padded to the widest row; `colW` of `[NaN, -1, 3]` becomes even; `colW` `[1, 3]` becomes `[0.25, 0.75]`; `"<img onerror=x>"` is kept verbatim as text; `cleanTable(null)`, `cleanTable({})`, `cleanTable({ rows: [] })` are null.
  - `cleanCrop`: `{ l: 5 }` gives `l: 0.95`; `{ l: 0.6, r: 0.6 }` gives `l + r ≤ 0.95`; `NaN` and strings give 0; `cleanCrop(undefined)` equals `NO_CROP`.
  - In `slides.test.ts` (new `describe("tables")`): `addTable` then `readSlide` gives a `rows × cols` table of `""` with header on; `setCellText` shows in the snapshot; row and column insert and remove work at the start, middle and end; the last row and column cannot be removed; undo of one `insertTableRow` removes exactly that row (400 ms apart as the other undo tests do).
  - Two-client convergence (Review Focus 2): two `Y.Doc`s synced with `Y.applyUpdate` both ways; each calls `insertTableCol` at 1 before seeing the other; after sync both read a table with `cols + 2` columns in every row and no cell text lost. Same for two `insertTableRow` at once, and for `removeTableRow` of the same row on both (one row removed, not two).
  - A row added concurrently with a column insert: after sync, every row has `colW.length` cells (the snapshot pads, it never reads a ragged table).
  - `readSlide` of an image with no `crop` gives `NO_CROP`; `setCrop` round-trips and clamps; `setCrop` on a text element does nothing.
  - `duplicateSlide` of a slide with a table: the copy has the same table, editing the copy's cell leaves the source unchanged (no shared Yjs type, no throw). `loadDeck` with `{ type: "table", table }` content builds a table.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/lib/slide-table.test.ts src/lib/slides.test.ts` — Expected: FAIL (modules and functions missing).
- [ ] **Step 3: Implement** the interfaces above. `readSlide` stays a pure read and builds `table` through `cleanTable` from the Y types (ragged or missing parts read as `""`); `colW` is read through `cleanTable` so it always matches the column count of the widest row. `insertTableCol` and `removeTableCol` change every row and `colW` in one `editDeck`. Add `table`/`crop` keys to `DEFAULTS` handling the same way `rich` is special-cased (not written as plain values by `addElement`).
- [ ] **Step 4: Run** the same command and then `npx vitest run` — Expected: all PASS.
- [ ] **Step 5: Commit** `feat(slides): table and crop model` (stage with `git add frontend/src`).

---

### Task 2: Draw tables and crops

**Files:**
- Create: `frontend/src/components/editors/slides/table-view.tsx`, `frontend/src/components/editors/slides/table-view.test.ts`
- Modify: `frontend/src/components/editors/slides/slide-view.tsx` (+ its test)

**Interfaces:**
- Consumes: `SlideElement.table`, `SlideElement.crop`, `resolveColor`, `SlideTheme` (`theme.colors.text`, `.muted`, `.accent1`, `.bg`).
- Produces: `TableView({ table, theme, w, h }: { table: TableData; theme: SlideTheme; w: number; h: number })` renders a `<table>` of `w × h` px with equal row heights (`h / rows`), column widths from `colW`, a 1 px border in `theme.colors.muted`, header row bold on a tint of `theme.colors.accent1`, cell text via `{text}` (React escapes it), `overflow: hidden`, `white-space: pre-wrap`, font size from the element's `fontSize` (default 24 when the element is new: `addTable` sets 24). `ElementView` renders it for `e.type === "table"`. For an image with a non-zero crop `ElementView` renders a clipping wrapper (the element box, `overflow: hidden`) around an `<img>` sized `w / (1 - l - r)` by `h / (1 - t - b)` and offset by `-l · imgW`, `-t · imgH`, `objectFit: "fill"`.

- [ ] **Step 1: Write the failing tests** (`react-dom/server`, no DOM library, like `rich-text.test.ts`): a 2 × 3 table renders 2 `tr` and 6 cells in order; the header row cells are `th` with bold, the rest `td`; a cell holding `<b>x</b>` renders as escaped text (`&lt;b&gt;`) and no `<b>` element; `colW` `[0.5, 0.25, 0.25]` gives widths 50% / 25% / 25%; an empty `rows` array (hand-built, bypassing `cleanTable`) renders an empty table without throwing; an image with `crop { l: 0.25, r: 0.25, t: 0, b: 0 }` at `w = 200, h = 100` renders an `img` 400 px wide with `left: -100px`; an image with `l + r` of 1 (hand-built) does not produce `Infinity` or `NaN` in any style.
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides/table-view.test.ts src/components/editors/slides/slide-view.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** `TableView` and the `ElementView` changes. Guard the crop divisor (`Math.max(0.05, 1 - l - r)`).
- [ ] **Step 4: Run** the same command and `npx vitest run` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): draw tables and cropped images`.

---

### Task 3: Copy, paste, duplicate and import of tables and crop

**Files:**
- Modify: `frontend/src/lib/slide-clipboard.ts` (+ test), `frontend/src/lib/slides.ts` (`addElement`, `duplicateSlide`, `loadDeck` if Task 1 did not finish them), `frontend/src/lib/slides.test.ts`

**Interfaces:**
- Consumes: `cleanTable`, `cleanCrop`, `attachTable` from Task 1.
- Produces: `serializeElements` carries `table` and `crop`; `parseClipboard` runs `table` through `cleanTable` and `crop` through `cleanCrop` and accepts `"table"` as a type; `pasteElements` of a table gives a new table with fresh Yjs types. `ImportedElement` may carry `table`.

- [ ] **Step 1: Write the failing tests:** serialise then parse keeps a 3 × 2 table's text, header flag and `colW`; a payload with a 10 000-row table comes back with 20 rows; a payload whose `table.rows` holds numbers comes back with `""` cells; a crop of `{ l: 9 }` comes back clamped; pasting into a **different** `Y.Doc` gives a table with the same text and editing it does not touch the source doc; pasting the same payload twice gives two independent tables (edit one, the other is unchanged); the plain-text clipboard line for a table selection is its cells joined by tabs and newlines (`serializeElements(...).text`).
- [ ] **Step 2: Run** `npx vitest run src/lib/slide-clipboard.test.ts src/lib/slides.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** it. `serializeElements` text for a table: rows joined by `\n`, cells by `\t`.
- [ ] **Step 4: Run** the same command and `npx vitest run` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): copy, paste and duplicate tables and crops`.

---

### Task 4: Add and edit tables

**Files:**
- Create: `frontend/src/components/editors/slides/table-editor.tsx`
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: Task 1's table functions, `TableView` from Task 2, the editor's selection and `readOnly`.
- Produces: `TableEditor({ table, theme, w, h, editable, onCell, onTab, onExit }: { table: TableData; theme: SlideTheme; w: number; h: number; editable: boolean; onCell: (row: number, col: number, text: string) => void; onTab: ... ; onExit: () => void })` draws the same grid as `TableView` with a `<textarea aria-label="Cell row R, column C">` in each cell (plain text, no HTML). Toolbar button `Add table` (aria-label `"Add table"`) calls `addTable(doc, slide.id, 3, 3)` and selects the new element. Double-click or Enter on a selected table enters cell editing (focus goes to cell 1,1); Tab and Shift+Tab move between cells (Tab in the last cell adds a row); Escape or clicking outside leaves editing. Inspector for a selected table: buttons `Insert row above`, `Insert row below`, `Delete row`, `Insert column left`, `Insert column right`, `Delete column` (acting on the active cell, or the first cell when none), a `Header row` toggle (`aria-pressed`), `Text colour` is not offered. All disabled for viewers.

- [ ] **Step 1: Write the failing tests** in `slides-editor.test.ts` (jsdom, same helpers as the rich text tests): clicking `Add table` adds a table with 9 cell textareas after double-click and selects it; typing "A1" into cell 1,1 reaches the snapshot (`readDeck`); Tab moves focus to cell 1,2; Tab in the last cell adds a row; each inspector button changes the table as named (assert row and column counts); `Delete row` on a one-row table does nothing; a viewer (`readOnly`) sees the table, `Add table` is disabled, cell textareas are `readOnly`/absent and no inspector button is enabled; deleting, from the other client, the row that cell editing is in does not throw (the editor leaves edit mode); two undos after `Add table` and one cell edit remove the cell text, then the table (400 ms apart).
- [ ] **Step 2: Run** `npx vitest run src/components/editors/slides/slides-editor.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement.** Cell text goes through `setCellText` on input (diff-based). Keep `onKeyDown` from the slide's global shortcuts out of cell textareas the way the rich editor does (arrow keys and Delete in a cell must not move or delete the element).
- [ ] **Step 4: Run** the same command and `npx vitest run` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): add and edit tables`.

---

### Task 5: Crop an image

**Files:**
- Create: `frontend/src/lib/slide-crop.ts`, `frontend/src/lib/slide-crop.test.ts`
- Modify: `frontend/src/components/editors/slides/slides-editor.tsx`, `frontend/src/components/editors/slides/slides-editor.test.ts`

**Interfaces:**
- Consumes: `Crop`, `cleanCrop`, `NO_CROP`, `setCrop`, `setElementRects`.
- Produces, in `slide-crop.ts`: `export type CropEdge = "l" | "t" | "r" | "b"`; `export function cropEdge(el: { x: number; y: number; w: number; h: number; rot: number; crop: Crop }, edge: CropEdge, d: number): { x: number; y: number; w: number; h: number; crop: Crop }` where `d` is the drag distance in slide px along that edge's axis (positive moves the edge inward, negative uncrops). The visible box edge moves by `d` and the crop fraction changes by `d / fullSize` where `fullSize = w / (1 - l - r)` (width) or `h / (1 - t - b)` (height); the result is clamped to the Global Constraints and never makes `w` or `h` smaller than 8 px. For a rotated element the edge moves along the element's own axis (rotate `d` by `rot` for x and y). In the editor: an image's inspector has a `Crop` toggle (`aria-pressed`); in crop mode four edge handles (`aria-label="Crop left edge"` and so on) are drawn on the selected image and dragged like the resize handles; the inspector also has `Reset crop`. Moves of the box (`setElementRects`) and the crop change are one undo step.

- [ ] **Step 1: Write the failing tests:** `slide-crop.test.ts`: dragging `l` by 50 on a 200 × 100 image with no crop gives `x + 50`, `w 150`, `crop.l 0.25`; dragging `l` by −50 afterwards restores it; the visible region does not rescale (the full image width `w / (1 - l - r)` is 200 before and after); dragging `r` past the limit stops at `l + r = 0.95`; a 90° rotated element's `l` drag moves `y` not `x`; `d = NaN` returns the input unchanged; a tiny box never goes under 8 px. Editor test: selecting an image shows `Crop`; toggling it shows four handles; `Reset crop` restores `NO_CROP` and the original box; a viewer sees no `Crop` button.
- [ ] **Step 2: Run** `npx vitest run src/lib/slide-crop.test.ts src/components/editors/slides/slides-editor.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** `cropEdge` and the handles (pointer capture and snapping off, as for resize). `Reset crop` restores the full-size box from the current crop.
- [ ] **Step 4: Run** the same command and `npx vitest run` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): crop images`.

---

### Task 6: Tables and crop in .pptx

**Files:**
- Modify: `frontend/src/lib/pptx.ts`, `frontend/src/lib/pptx.test.ts`

**Interfaces:**
- Consumes: `TableData`, `Crop`, `cleanTable`, `cleanCrop`.
- Produces: export writes a table with `slide.addTable` (cell text, `colW` converted to inches from the element width, row height `h / rows`, a header row filled with the theme's accent colour and bold, borders in the muted colour) and a cropped image with a source rectangle (`a:srcRect` with `l`, `t`, `r`, `b` in thousandths of a percent) so PowerPoint shows the same visible part. Import reads `a:graphicFrame` tables (`a:tbl`: `a:tblGrid/a:gridCol w` for column widths, `a:tr`, `a:tc`, the text of each cell's paragraphs joined by `\n`; `firstRow="1"` on `a:tblPr` sets `header`) through `cleanTable`, and `a:srcRect` on `p:pic` into `crop`. Merged cells (`gridSpan`, `rowSpan`, `hMerge`, `vMerge`) are read as separate cells and reported as `"a table with merged cells (cells kept separate)"`. Pictures are still dropped and listed on import (reading them is out of scope), so crop is round-tripped only on the export side here. Other graphic frames (charts, diagrams) are still dropped and listed.

- [ ] **Step 1: Write the failing tests:** export a 3 × 2 table and read the slide XML: it holds an `a:tbl` with 3 `a:tr`, 6 `a:tc`, the cell text, and `firstRow="1"` when the header is on; round trip (`exportPptx` then `parsePptx`) gives the same rows, header flag and `colW` within 1%; a table with `"<b>"`, `&` and a newline in a cell round-trips as text; an empty cell round-trips as `""`; export of an image with `crop { l: 0.25, r: 0.25, t: 0.1, b: 0 }` writes `a:srcRect` with `l="25000"`, `r="25000"`, `t="10000"` (find out with a probe test how pptxgenjs's `sizing: { type: "crop" }` computes it, and use it or post-process; ledger a ruling if you post-process); an import of hand-edited XML with a `gridSpan` cell reports the merged-cell note; an import with a 500-row table keeps 20 rows and reports `"a table cut to 20 rows × 12 columns"`; a chart graphic frame is still dropped and listed. v1 compatibility: the existing text-slide fixture test still passes.
- [ ] **Step 2: Run** `npx vitest run src/lib/pptx.test.ts` — Expected: FAIL.
- [ ] **Step 3: Implement** export and import. Reuse the import's `sx` EMU scaling for column widths.
- [ ] **Step 4: Run** the same command and `npx vitest run` — Expected: PASS.
- [ ] **Step 5: Commit** `feat(slides): export and import tables and crop`.

---

### Task 7: Check it in a browser, update docs

**Files:**
- Modify: `docs/FEATURE_GAPS.md` (force-add: `docs/` is git-excluded), `README.md` only if a dependency was added (none planned)

- [ ] **Step 1: Run the gates:** `make lint`; `make licences`; `make test` (if port 5433 clashes run the three suites separately; unset `ANTHROPIC_BASE_URL` for the backend tests). Expected: all green.
- [ ] **Step 2: Browser check** on a throwaway stack (`docker compose -p coedit_slidescheck up -d --build`; browse `http://127.0.0.1:5173`; use only a `smoke-*@example.com` account; never `down -v` the main `coedit` project): add a table, type in cells, Tab through, add and remove rows and columns, toggle the header, move and resize it, copy and paste onto another slide, duplicate the slide, view it in Present and the thumbnail; add an image, crop it by dragging each edge, resize it, reset the crop, export to .pptx and re-import the file. Say in the report what the pane could not drive (download dialog, a second user). Check the console for errors. Fix anything found in its own commit with a test that failed first. Tear down with `docker compose -p coedit_slidescheck down -v` only.
- [ ] **Step 3: Update `docs/FEATURE_GAPS.md`** row 17: phase 4 done (tables and crop); still missing: transitions, animations, presenter view, comments, charts. Commit `docs: slides v2 phase 4 status in FEATURE_GAPS` with `git add -f`.
