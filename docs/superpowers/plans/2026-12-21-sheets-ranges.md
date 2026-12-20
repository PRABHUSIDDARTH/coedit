# Sheets: ranges, copy/paste and fill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Select a rectangle of cells, copy/cut/paste blocks (inside Coedit with formulas shifted, and to/from Excel as tab-separated text), clear a block, and fill by dragging a corner handle or Ctrl+D / Ctrl+R.

**Architecture:** Four pure modules do the thinking and are tested without a browser: `sheet-refs` (shift references in a formula), `sheet-range` (rectangle maths), `sheet-fill` (series and repeat rules) and `sheet-clipboard` (block, TSV, payload reader, paste planning). `sheet.ts` gains one write helper (`applyCells`) that does a whole operation as one undoable `editSheet`. `sheet-editor.tsx` only wires selection, mouse, keys and clipboard events to them.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs, HyperFormula (existing; test oracle only), papaparse (existing), vitest (+ jsdom). No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-21-sheets-ranges-design.md` (all of it, including "Builder calls added by the review").

## Global Constraints

- Frontend only; no new dependency; stay inside `COLS = 26`, `ROWS = 100` (`lib/formula.ts`). Cells are raw strings in `Y.Map("cells")` keyed `A1`..`Z100`; every operation is ONE `editSheet` transaction (one undo step) and writes with `cells.set`/`delete` directly.
- Viewers (`session.readOnly`) can select and copy; paste, cut, fill, Delete and Ctrl+D/R do nothing for them.
- Reuse `Range` and `parseRange` from `lib/chart.ts` (`{c0,r0,c1,r1}`); the editor's `Pos` is `{row,col}`. Cell text is capped at 10,000 characters on paste (and typing gets the same cap).
- Cut keeps the source and marks it; it clears the source when the paste lands, only if the clipboard still holds our own cut. Escape clears the mark.
- Clipboard `text/plain` is `engine.display` values as TSV (cells with tab, newline or quote are quoted); the custom type is `application/x-coedit-sheet+json` `{version:1, fileId, origin:{c0,r0}, rows}`. Paste-in parses TSV with Papa and an explicit `"\t"` delimiter (never `parseCsv`). Copy/paste/Ctrl+D inside the cell editor or the formula bar stay with the browser (`inField` guard).
- A paste or fill that shifts a reference off the grid writes `#REF!` (a range with an off-grid end becomes a single `#REF!`) and the toast counts those and dropped cells.
- `make test` and `make lint` green; one commit per task; Firefox and Safari clipboard behaviour is not checked unless it is.

## Review Focus

1. Formula reference shifting on odd input: `$` mixes, ranges, whole-axis `A:B` / `1:3`, lowercase `=a1`, `LOG10(A1)` (a function name, not a reference), `"A1"` inside a string, shifting off the grid (row < 1, column < A, past Z or 100) giving `#REF!`, formulas that are already errors, a 10,000-character formula (Tasks 1, 3).
2. Hostile clipboard text or payload: huge TSV (rows, columns, a single enormous cell), quotes and embedded tabs/newlines, `\r\n`, a malformed or forged custom payload (wrong shapes, non-strings, absurd origin), `__proto__` keys; never throws and never writes outside the grid (Task 3).
3. Fill: float steps (0.1, 0.2 continues 0.3 not 0.30000000000000004), `Q01` width, `A-9`, decimals repeat, a single number repeats, a single `Q1` steps, formulas shift not series, fill up/left, dragging back inside the selection does nothing (Tasks 2, 6).
4. Focus and keys: Ctrl+C/V/X/D/R inside the cell editor or formula bar are not taken; Ctrl+D/R need `preventDefault` and exclude `altKey`; Cmd+R is not taken; Shift+Tab still moves left; typing, Enter, F2 with a block edit the anchor; mouse-up outside the grid ends a drag (Tasks 4, 5, 6).
5. Undo, peers and viewers: each paste/fill/cut/clear is one undo step and undo restores a cut's source; a viewer never writes; two peers pasting at once do not crash; the Charts panel still works (Tasks 3, 5).

---

### Task 1: Reference shifter

**Files:**
- Create: `frontend/src/lib/sheet-refs.ts`, `frontend/src/lib/sheet-refs.test.ts`

**Interfaces:**
- Produces: `shiftFormula(raw: string, dRow: number, dCol: number): { text: string; offGrid: number }`: non-formulas (no leading `=`) return unchanged with `offGrid: 0`; `offGrid` counts references turned into `#REF!`.

- [ ] **Step 1: Write the failing tests** (`sheet-refs.test.ts`): `=B2+C2` by (1,0) is `=B3+C3`; by (0,1) is `=C2+D2`; `=$B$2+B$2+$B2` by (2,2) is `=$B$2+D$2+$B4`; `=SUM(B2:B5)` by (1,1) is `=SUM(C3:C6)`; `=a1` by (1,0) is `=a2` (case kept); `=A:B` by (0,1) is `=B:C` and `=1:3` by (2,0) is `=3:5`; `=LOG10(A1)` shifts only `A1`; `="A1"&A1` shifts only the unquoted `A1`; `=A1` by (-1,0) is `=#REF!` with `offGrid: 1`; `=B1` by (0,-2) and `=Z1` by (0,1) and `=A100` by (1,0) are `#REF!`; `=SUM(A1:B2)` by (-1,0) is `=SUM(#REF!)` with `offGrid: 1`, one count per range; `=SUM(A1:B2)` by (1,0) in-grid is fine; `AA1`-style (two letters) is not a reference and is left untouched; plain text `A1` and `Q1` are unchanged; `=#REF!+A1` shifts only `A1`; a 10,000-character formula returns in under 100 ms. Oracle test: for 30 in-grid formula/offset pairs, build a scratch `HyperFormula` with the formula at `B2`, `copy` and `paste` it by the offset, read `getCellFormula` and expect the same text as `shiftFormula` (case-insensitive compare).
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/sheet-refs.test.ts`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement `shiftFormula`** as a scanner (not one big regex): skip double-quoted strings; a reference token is `$?[A-Za-z]` + `$?\d{1,3}` not preceded by a letter, digit, `_`, `.` and not followed by a letter, digit, `_` or `(`; a range is two reference (or two column, or two row) tokens joined by `:`; an absolute part (`$`) does not move; a result outside A1..Z100 makes the whole reference or range `#REF!`.
- [ ] **Step 4: Run to see them pass.** Run: `cd frontend && npx vitest run src/lib/sheet-refs.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): shift references in a formula"`

### Task 2: Range maths and fill rules

**Files:**
- Create: `frontend/src/lib/sheet-range.ts`, `frontend/src/lib/sheet-fill.ts`, `frontend/src/lib/sheet-range.test.ts`, `frontend/src/lib/sheet-fill.test.ts`

**Interfaces:**
- Consumes: Task 1 `shiftFormula`; `Range`, `parseRange` from `lib/chart.ts`; `COLS`, `ROWS`, `cellKey` from `lib/formula.ts`.
- Produces in `sheet-range.ts`: `rangeOf(a: {row:number;col:number}, b: {row:number;col:number}): Range` (normalised), `inRange(r: Range, row: number, col: number): boolean`, `clampRange(r: Range): Range` (to the grid), `rangeLabel(r: Range): string` (`"B2"` for one cell, else `"B2:D6"`), `sizeOf(r: Range): { rows: number; cols: number }`. In `sheet-fill.ts`: `type FillDirection = "down" | "up" | "right" | "left"`; `fillRange(source: string[][], count: number, direction: FillDirection): { cells: string[][]; offGrid: number }` where `cells` holds only the `count` new lines (rows for down/up, columns' worth of rows for right/left, in sheet order) and `source` is the block being extended.

- [ ] **Step 1: Write the failing tests.** Range: `rangeOf` swaps corners; `rangeLabel` one cell vs block and `A100:Z100`; `clampRange`. Fill (each case as `source`, `count`, `direction` to `cells`): one number `["5"]` down x3 repeats `5,5,5`; `["1"],["2"]` down x3 is `3,4,5`; `["10"],["8"]` is `6,4,2`; `["0.1"],["0.2"]` x2 is `0.3,0.4`; one `Q1` down x2 is `Q2,Q3`; `Q01`,`Q02` x1 is `Q03`; `A-9` one cell x1 is `A-10`; `v1.5` repeats; `Item 7`,`Item 9` x2 is `Item 11,Item 13`; mixed prefixes cycle-repeat; text `a`,`b` x3 cycles `a,b,a`; a formula `=B1+1` down x2 from row 1 gives `=B2+1`,`=B3+1`; a series continues up and left with negative steps (`["3"],["4"]` filled up x2 is `2,1`); right/left use the source's rows as lines (a 2-row source filled right x2 gives two rows each continuing its own series); `offGrid` counts formulas pushed off the grid.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/sheet-range.test.ts src/lib/sheet-fill.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** both modules. Per source line (a column for down/up, a row for right/left): all raw values match `NUMBER` (from `formula.ts`, export it) and there are 2+ then linear with start + i*step (step from the last two, backwards for up/left), rounded with `Number(x.toPrecision(10))`; one number repeats; text ending in an integer (`/^(.*?)(-?\d+)$/` with a leading `-` part of the prefix only when preceded by a non-digit, width kept by zero padding) with 2+ cells and one shared prefix and a consistent step continues, one cell steps by +1 (backwards for up/left); a value starting with `=` is shifted by its distance via `shiftFormula` (count `offGrid`); anything else cycles.
- [ ] **Step 4: Run to see them pass.** Run: `cd frontend && npx vitest run src/lib/sheet-range.test.ts src/lib/sheet-fill.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): range maths and fill rules"`

### Task 3: Clipboard model and write helper

**Files:**
- Create: `frontend/src/lib/sheet-clipboard.ts`, `frontend/src/lib/sheet-clipboard.test.ts`
- Modify: `frontend/src/lib/sheet.ts`, `frontend/src/lib/sheet.test.ts`

**Interfaces:**
- Consumes: Tasks 1-2; `Papa` (papaparse).
- Produces in `sheet-clipboard.ts`: `SHEET_MIME = "application/x-coedit-sheet+json"`; `interface Block { origin: { c0: number; r0: number }; rows: string[][] }`; `copyPayload(fileId: string, block: Block): string`; `toTsv(rows: string[][]): string`; `parseSheetPayload(raw: string): { fileId: string; block: Block } | null` (strict allowlist reader, bounded to 100 rows x 26 columns, strings capped at 10,000 characters, never throws); `parseTsv(text: string): string[][]` (Papa with `delimiter: "\t"`, bounded the same way); `planPaste(block: Block | null, rows: string[][], at: { row: number; col: number }, selection: Range): { writes: [string, string][]; dropped: number; offGrid: number }` (shifts formulas when `block` is given, tiles a block that exactly divides the selection, truncates at the grid edge). In `sheet.ts`: `applyCells(doc: Y.Doc, cells: Y.Map<string>, writes: readonly (readonly [string, string])[], clears?: readonly string[]): void` writing and deleting in one `editSheet` (empty string deletes).

- [ ] **Step 1: Write the failing tests.** Payload: `copyPayload` then `parseSheetPayload` round-trips; rejects wrong version, non-string cells, ragged or oversize shapes (101 rows, 27 columns), a 10,001-character cell (cut to 10,000), `__proto__` keys and non-JSON without throwing. TSV: `toTsv([["a","b"],["c\td","e\"f"]])` quotes the awkward cells; `parseTsv` handles `\r\n`, a trailing newline, quoted tabs and newlines, a single value, `1,000` (no comma split), 10,000 rows (cut to 100), a 100,000-character cell (cut). `planPaste`: a block copied at B2 with `=A2+1` at B2 pasted at D5 writes `=C5+1`-style shifted formulas; plain TSV rows write values and a leading `=` text is a formula; a 1x1 clipboard over a 3x2 selection repeats into all six; a 2x1 block over a 4x1 selection tiles twice, over a 3x1 selection pastes once; pasting at Z100 drops cells past the edge and counts `dropped`; off-grid shifts count `offGrid`. `applyCells` (in `sheet.test.ts`): writes, empty string deletes, one undo step restores all through `createSheetHistory`, two peers applying at once converge.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/sheet-clipboard.test.ts src/lib/sheet.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** the module and `applyCells` as specified (direct `cells.set`/`delete` inside one `editSheet`; no `writeCell` loop).
- [ ] **Step 4: Run to see them pass, then `src/lib`.** Run: `cd frontend && npx vitest run src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): clipboard model and one-step cell writes"`

### Task 4: Selection in the grid

**Files:**
- Modify: `frontend/src/components/editors/sheet/sheet-editor.tsx`, `frontend/src/components/editors/sheet/sheet-editor.test.ts`

**Interfaces:**
- Consumes: Task 2 `rangeOf`, `inRange`, `rangeLabel`; Task 3 `applyCells`.
- Produces: editor state `anchor: Pos`, `head: Pos` (the selection is `rangeOf(anchor, head)`; `sel` stays the anchor so every existing use keeps working); mouse drag, shift+click and shift+arrows extend; plain arrows, Tab, Enter commit and collapse; typing, Enter and F2 with a block edit the anchor; Escape collapses a block to its anchor; Delete/Backspace clear the whole block in one `applyCells`; the status box shows `rangeLabel` (wide enough for `A100:Z100`); selected cells are tinted and carry `aria-selected`; the grid has `select-none` while dragging; a window `mouseup` ends a drag; each cell's rendering is memoised so a drag re-renders only changed cells.

- [ ] **Step 1: Write the failing tests** (jsdom, mocks as in `sheet-editor.test.ts`): mouse-down on B2, move to D4, up: the box reads `B2:D4` and 9 cells are `aria-selected`; shift+click extends; Shift+ArrowRight/Down extend; ArrowDown collapses to one cell below; Shift+Tab still moves left; Escape collapses; typing `x` with a block selected starts editing the anchor (the box reads the anchor); Delete on a 2x2 block clears four cells and one undo restores all four; a viewer's Delete clears nothing; a mouse-up on `window` after leaving the grid ends the drag (a later mouse-move does not extend); with 10 cells rendered, moving the head does not re-run `formatCell` for unchanged cells (spy on `./format`).
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/sheet`. Expected: FAIL.
- [ ] **Step 3: Implement** in `sheet-editor.tsx` (extract a memoised `GridCell` inside the file if that keeps the render cheap). Existing behaviour for one selected cell must not change; the existing tests stay green.
- [ ] **Step 4: Run to see them pass, then the sheet folder.** Run: `cd frontend && npx vitest run src/components/editors/sheet src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): select a block of cells"`

### Task 5: Copy, cut, paste, Ctrl+D / Ctrl+R

**Files:**
- Modify: `frontend/src/components/editors/sheet/sheet-editor.tsx`, `frontend/src/components/editors/sheet/sheet-editor.test.ts`

**Interfaces:**
- Consumes: Task 3 module and `applyCells`; Task 2 `fillRange`; Task 4 selection.
- Produces: `onCopy`/`onCut`/`onPaste` on the grid; an `inField` guard so the cell editor input and the formula bar keep native behaviour; a dashed outline on a cut block; Ctrl+D and Ctrl+R (`ctrlKey` only, plus Cmd+D on Mac; never `altKey`; `preventDefault`); toast text `Pasted N cells; M did not fit` / `K references became #REF!` when those counts are non-zero.

- [ ] **Step 1: Write the failing tests:** a copy event on the grid sets `text/plain` TSV of computed values and `SHEET_MIME` with the raw block and `preventDefault`s; the same event dispatched from the cell editor input or the formula bar does not; paste of our payload at another cell writes shifted formulas in one undo step; paste of Excel-style TSV writes values; a 1x1 clipboard fills a selection; cut then paste moves the block and clears the source in the same undo step, and undo restores the source; cut then a second copy cancels the pending clear; Escape clears the cut mark; a viewer's cut/paste/Ctrl+D do nothing but copy works; Ctrl+D with one cell copies the cell above, with a block fills from its first row; Ctrl+R mirrors it; Ctrl+D with `altKey` or inside an input does nothing; Cmd+R is not prevented; a paste past the grid edge toasts the dropped count (`sonner` mocked).
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/sheet`. Expected: FAIL.
- [ ] **Step 3: Implement** the handlers with `applyCells`; keep the pending cut in a ref `{ range; fileId; at }` valid only while the clipboard payload we wrote is the one pasted.
- [ ] **Step 4: Run to see them pass, then the sheet folder and `src/lib`.** Run: `cd frontend && npx vitest run src/components/editors/sheet src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): copy, cut, paste and fill by keyboard"`

### Task 6: Fill handle

**Files:**
- Modify: `frontend/src/components/editors/sheet/sheet-editor.tsx`, `frontend/src/components/editors/sheet/sheet-editor.test.ts`

**Interfaces:**
- Consumes: Task 2 `fillRange`, Task 3 `applyCells`, Task 4 selection.
- Produces: a small handle at the selection's bottom-right cell (editors only, `aria-label="Fill handle"`); dragging it along the axis with the larger movement extends the target, clamped to the grid, and fills on release in one undo step; dragging back inside the selection does nothing; mouse-up anywhere ends the drag; the selection grows to include the filled cells; the toast counts `#REF!` results.

- [ ] **Step 1: Write the failing tests:** with `1`,`2` selected in A1:A2, dragging the handle to A5 fills `3,4,5` and one undo removes them; dragging right fills along rows; a drag that first goes inside the selection writes nothing; dragging past row 100 clamps; a viewer sees no handle; formulas shift down the fill; a single `Q1` drag fills `Q2`,`Q3`; the Charts panel still lists and draws a chart after a fill.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/sheet`. Expected: FAIL.
- [ ] **Step 3: Implement** the handle and drag with pointer positions mapped to cells via `elementFromPoint` or the cell `data-*` attributes (cells carry `data-row`/`data-col`); no auto-scroll.
- [ ] **Step 4: Run to see them pass, then the suites touched.** Run: `cd frontend && npx vitest run src/components/editors/sheet src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): drag to fill"`

### Task 7: Gates, browser check, docs

**Files:**
- Modify: `docs/FEATURE_GAPS.md`; fixes found by the check, each test-first

**Interfaces:** none new.

- [ ] **Step 1: Gates.** Run `make lint`, `make licences`, then `cd frontend && npx vitest run`. Expected: green. (No backend or sync change.)
- [ ] **Step 2: Browser check** on a throwaway stack (ports override file with `services: db: ports: !override []`; `docker compose -p coedit_slidescheck -f docker-compose.yml -f <override> up -d --build`; `http://127.0.0.1:5173`; a new `smoke-*@example.com` account, password never repeated; seed cells with a temporary script under `sync/scripts/` deleted afterwards). Check: drag-select and shift-extend, the label and tint; Delete a block and Ctrl+Z; copy and paste a block with formulas (relative shift visible); cut and paste moves and Ctrl+Z restores; Ctrl+D / Ctrl+R; the fill handle (numbers, `Q1`, a formula); paste TSV (a synthetic paste event carrying Excel-style text, since the pane's keystrokes do not run native clipboard commands: say so); a viewer account; the Charts panel following a fill; console clean. Fix any finding test-first in its own commit. Tear down only that project with `down -v` (never on the main `coedit` project; its db container holds port 5433).
- [ ] **Step 3: Docs.** In `docs/FEATURE_GAPS.md` mark rows 8 and 9 shipped with the limits (one rectangle, no date series, cut does not rewrite references, no auto-scroll while dragging), and fix the build-order list. Commit with `git add -f`.
- [ ] **Step 4: Commit.** `git commit -m "docs: sheets ranges and fill status in FEATURE_GAPS"`
