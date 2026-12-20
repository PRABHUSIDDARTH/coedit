# Sheets: insert, delete and resize rows and columns Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Insert and delete rows and columns, resize them by dragging, on a 26 x 200 grid, with formulas, chart ranges, column types, widths and heights following, one undo step per operation, and a toast to other open editors.

**Architecture:** A pure planner (`lib/sheet-structure.ts`) turns one operation plus the sheet's data into a plan of writes and deletes; it uses a new whole-reference mapper on the formula scanner (`rewriteReferences`). `applyStructure` in `sheet.ts` applies a plan in one `editSheet`. Sizes live in two new synced maps. The editor wires a context menu, header items, shortcuts and resize handles to these. Peers are told through an awareness note (`lib/sheet-notices.ts`). The planner is the only place that knows rows are addressed by position, so a later move to stable ids replaces it.

**Tech Stack:** Next.js 16 / React 19 / TypeScript, Yjs, HyperFormula (existing), Radix ContextMenu via the existing `radix-ui` dependency, vitest (+ jsdom). No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-21-sheets-rows-columns-design.md` (all of it, including "Builder calls added by the review" and "Owner decisions").

## Global Constraints

- Frontend only; no backend, sync or schema change; no new dependency. Cells stay `Y.Map("cells")` keyed `A1`..`Z200`; types stay `Y.Map("columnTypes")` keyed by letter; new optional maps `colWidths` (letter -> pixels) and `rowHeights` (row number as text -> pixels).
- Columns stay A-Z; `ROWS` becomes 200. Every bound uses `ROWS`/`COLS` (also `parseRange` in `lib/chart.ts` and texts that say "100").
- Every operation is ONE `editSheet` covering cells, types, widths, heights, chart range edits and chart removals; `createSheetHistory` tracks all of them.
- Insert is refused (nothing changes) when a non-empty cell would move beyond row 200 or column Z; a reference pushed past the edge becomes `#REF!`. Delete never needs room.
- Reference rules: insert at `at` shifts references at index >= `at` (absolute `$` too); a range grows only when `start < at <= end` (an insert at `end + 1` does not grow it); delete turns references in the band into `#REF!`, shifts later ones back, shrinks ranges, and a range wholly inside the band becomes one `#REF!`; reversed ranges are normalised; whole-column ranges react to column operations only and whole-row ranges to row operations only; strings, plain text and `Sheet1!`-qualified references are left alone.
- A chart whose whole range is deleted is removed (counted in the toast; undo brings it back). Slide-chart snapshots are not rewritten.
- Sizes: width 40-600 px (default 120), height 24-400 px (default 32); stored values that are not finite numbers in range are ignored (default used). Drags change a CSS variable, not React state, and write once on release.
- Viewers see sizes but get no handles and no menu items. An open cell edit is committed before an operation; a pending cut is cancelled explicitly; after an insert the new band is selected (full width for rows, full height for columns); after a delete the selection collapses to the cell now at the band's start (clamped); undo/redo leave the selection alone.
- Right-click: only the primary button starts a selection or drag; a right-click outside the block moves the selection to that cell first, inside keeps the block.
- Concurrency is accepted as documented (a racing edit can lose a cell; two inserts interleave); the actor publishes a note in awareness ("<name> inserted 2 rows above row 7"), others toast it once; clients never toast their own, and a client first seen is not replayed an old note.
- `make test` and `make lint` green; one commit per task; Firefox and Safari are not checked unless they are.

## Review Focus

1. Reference rewrite on odd input: every reference kind (`A1`, `$A$1`, `A1:B2`, `A:B`, `1:3`, lowercase, reversed `B5:A1`) against insert before / at / inside / at `end + 1` / after, delete before / inside / across an edge / wholly containing a range, shifting past row 200 or column Z, strings and errors untouched, a 10,000-character formula (Tasks 2, 3).
2. Data loss: insert refused with content on the last row or column and allowed with only blank cells there; deleting the whole used area; a count of 0, negative, fractional or larger than the grid; undo restores cells, types, widths, heights, charts and removed charts in one step (Tasks 3, 4, 7).
3. Peers: a peer's note with hostile shape (huge text, wrong types, missing user) never throws and shows at most once; the engine and grid match the shared map after a many-key transaction; two peers applying plans converge to the same map (Tasks 4, 5, 7).
4. Hostile sizes: NaN, Infinity, negative, string or enormous widths/heights in the shared maps never reach the layout (Tasks 4, 6).
5. UI: right-click keeps a block; an open edit is committed first; pending cut cancelled; viewer has no handles or menu items; Shift+F10 opens the menu; arrow keys resize a focused handle; a drag does not re-render every cell; 200 rows stays smooth (Tasks 1, 6, 7, 8).

---

### Task 1: A 200-row grid

**Files:**
- Modify: `frontend/src/lib/formula.ts` (`ROWS = 200`), `frontend/src/lib/chart.ts` (`parseRange` bound uses `ROWS`), `frontend/src/components/editors/sheet/chart-panel.tsx` and `frontend/src/lib/importFile.ts` (texts derive from `ROWS`), comments in `csv.ts`, `sheet.ts`, `formula.ts`, `sheet-clipboard.ts`; tests that hard-code 100 rows (`sheet-clipboard.test.ts`, `sheet-refs.test.ts`, `sheet-fill.test.ts`, `sheet-range.test.ts`, `sheet-editor.test.ts`, `csv`/`chart` tests): derive expectations from `ROWS`.

**Interfaces:**
- Produces: `ROWS === 200` everywhere; `parseRange("A150:B160")` valid, `parseRange("A1:A201")` null.

- [ ] **Step 1: Write the failing tests:** `parseKey("A200")` is `{col:0,row:199}` and `parseKey("A201")` null; `parseRange("A150:B160")` is valid and `"A1:A201"` null; a CSV with 150 rows imports without truncation and 201 truncates; `parseSheetPayload` accepts 200 rows and rejects 201; `shiftFormula("=A200",1,0)` is `=#REF!`; the editor renders 200 `tbody tr`; fill to the last row stops at row 200; `chart-panel` help text names `ROWS`.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib src/components/editors/sheet`. Expected: FAIL on the new tests.
- [ ] **Step 3: Implement:** set `ROWS = 200`; make `parseRange` use it; replace each hard-coded 100 in code and visible text by `ROWS`; fix existing tests to derive from `ROWS`.
- [ ] **Step 4: Run to see them pass.** Run: `cd frontend && npx vitest run src/lib src/components/editors`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): a 200-row grid"`

### Task 2: Whole-reference mapper on the scanner

**Files:**
- Modify: `frontend/src/lib/sheet-refs.ts`, `frontend/src/lib/sheet-refs.test.ts`

**Interfaces:**
- Produces:
  ```ts
  type RefUnit =
    | { kind: "cell"; col: number; row: number }
    | { kind: "range"; c0: number; r0: number; c1: number; r1: number } // ends as written (may be reversed)
    | { kind: "cols"; c0: number; c1: number }
    | { kind: "rows"; r0: number; r1: number };
  rewriteReferences(raw: string, visit: (ref: RefUnit) => RefUnit | null | undefined): { text: string; offGrid: number }
  ```
  `visit` returning `undefined` leaves the reference as written, `null` writes `#REF!` (counted in `offGrid`), a unit of the same kind writes the new numbers; the scanner keeps each end's `$` flags and letter case and turns a new value off the grid (column outside A-Z or row outside 1..ROWS) into `#REF!`. Same formula detection (leading spaces allowed, text untouched), same string/function-name/`Sheet!` handling as `shiftFormula`, no zero-offset shortcut. `shiftFormula` keeps its behaviour and all its tests (sharing the scanner is the builder's call).

- [ ] **Step 1: Write the failing tests:** identity visitor leaves every sample formula unchanged (including strings, `LOG10(A1)`, `1E5`, `#REF!`); a visitor that adds 1 to every cell row turns `=A1+B2` into `=A2+B3` and `=$A$1` into `=$A$2`; a range visitor sees `{c0,r0,c1,r1}` as written for `=SUM(B5:A1)`; `cols` and `rows` kinds are reported for `=SUM(A:B)` and `=SUM(1:3)`; `null` gives `#REF!` with `offGrid` counted once per range; a visitor result past row `ROWS` or column Z gives `#REF!`; `=Sheet1!A1` is passed to the visitor as nothing (left alone); a 10,000-character formula runs in under 100 ms; non-formulas return unchanged.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/sheet-refs.test.ts`. Expected: FAIL (`rewriteReferences` missing).
- [ ] **Step 3: Implement `rewriteReferences`** in `sheet-refs.ts` on the existing scanner; keep every existing `shiftFormula` test green.
- [ ] **Step 4: Run to see them pass.** Run: `cd frontend && npx vitest run src/lib/sheet-refs.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): map whole references in a formula"`

### Task 3: The structure planner

**Files:**
- Create: `frontend/src/lib/sheet-structure.ts`, `frontend/src/lib/sheet-structure.test.ts`

**Interfaces:**
- Consumes: Task 2 `rewriteReferences`/`RefUnit`; `parseKey`, `cellKey`, `columnName`, `COLS`, `ROWS`; `parseRange` from `chart.ts`.
- Produces:
  ```ts
  interface StructureOp { axis: "row" | "col"; kind: "insert" | "delete"; at: number; count: number }  // at: 0-based
  interface StructureInput {
    cells: ReadonlyMap<string, string>; types: ReadonlyMap<string, string>;
    widths: ReadonlyMap<string, number>; heights: ReadonlyMap<string, number>;
    charts: readonly { id: string; range: string }[];
  }
  interface StructurePlan {
    cells: { writes: [string, string][]; deletes: string[] };
    types: { writes: [string, string][]; deletes: string[] };
    widths: { writes: [string, number][]; deletes: string[] };
    heights: { writes: [string, number][]; deletes: string[] };
    charts: { updates: { id: string; range: string }[]; removed: string[] };
    offGrid: number;            // references turned into #REF!
  }
  planStructure(input: StructureInput, op: StructureOp): StructurePlan | { refused: string }
  describeOp(op: StructureOp): string   // "inserted 2 rows above row 7", "deleted column C", "deleted rows 3-5", "inserted 1 column left of C"
  ```
  `count` is clamped to an integer in 1..grid size (a non-number or < 1 gives `{refused}`); `at` outside the grid gives `{refused}`; a plan lists only what changes (writes where the final value differs, deletes for keys no longer present).

- [ ] **Step 1: Write the failing tests (each as `planStructure` input -> expected plan):** insert 1 row at index 2 moves `A3` to `A4` and leaves `A1`/`A2`; `=SUM(A1:A5)` becomes `=SUM(A1:A6)` for an insert at index 2 but stays for an insert at index 5 (`end + 1`); `=A3` becomes `=A4`, `=$A$3` becomes `=$A$4`, `=A2` stays; delete rows 2-3 (index 1, count 2): a cell in the band is deleted, `=A2` becomes `=#REF!` with `offGrid` 1, `=SUM(A1:A5)` becomes `=SUM(A1:A3)`, `=SUM(A2:A3)` becomes `=SUM(#REF!)`, a later cell moves up by 2; the same matrix for columns (`=SUM(A:B)`, widths and types move with columns, those in the band are deleted); a row operation leaves `=SUM(A:B)` and column widths alone, a column operation leaves `=SUM(1:3)` and row heights alone; reversed `=SUM(B5:A1)` is normalised; row heights move with rows (`"3"` -> `"4"` on insert); a chart range `A1:D6` follows (`A1:D7` after an insert inside), and a chart whose whole range is deleted is in `removed`; insert is refused with the count in the message when a cell at row 200 would move (`{ refused }` and no plan) and allowed when only blank cells are past the edge; a formula referencing row 200 becomes `=#REF!` after an insert above it; deleting every row clears all cells; deleting more than exist is clamped; `count` 0, -1, 1.5, NaN, `at` -1 and 5000 are refused; strings and `Sheet1!A1` untouched; `describeOp` texts for all four cases and a multi-row span.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/sheet-structure.test.ts`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the planner: index mapping `insert: i >= at ? i + count : i`; `delete: i < at ? i : i < at + count ? null : i - count`; range rule `insert: lo >= at -> both +count; lo < at <= hi -> hi + count; hi < at -> unchanged`, `delete: wholly inside -> null; else newLo = lo < at ? lo : at (when lo is in the band) or lo - count (after it), newHi = hi >= at + count ? hi - count : at - 1`; apply to cell text through `rewriteReferences`, to chart ranges through the same rules on the parsed range.
- [ ] **Step 4: Run to see them pass.** Run: `cd frontend && npx vitest run src/lib/sheet-structure.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): plan inserting and deleting rows and columns"`

### Task 4: Applying a plan, sizes and history

**Files:**
- Modify: `frontend/src/lib/sheet.ts`, `frontend/src/lib/sheet.test.ts`

**Interfaces:**
- Consumes: Task 3 `StructurePlan`.
- Produces in `sheet.ts`:
  ```ts
  const DEFAULT_COL_WIDTH = 120, DEFAULT_ROW_HEIGHT = 32;
  readSize(value: unknown, kind: "col" | "row"): number      // strict: finite number within 40-600 / 24-400, else the default
  setColumnWidth(doc: Y.Doc, letter: string, px: number | null): void   // null clears; clamps; one undoable edit
  setRowHeight(doc: Y.Doc, row: number, px: number | null): void        // row is 0-based
  applyStructure(doc: Y.Doc, plan: StructurePlan): void                  // one editSheet over cells, columnTypes, colWidths, rowHeights, charts
  createSheetHistory(cells, types, charts?, sizes?: Y.Map<number>[]): Y.UndoManager
  ```
  Maps are `doc.getMap("colWidths")` / `doc.getMap("rowHeights")`.

- [ ] **Step 1: Write the failing tests (`sheet.test.ts`):** `readSize` returns the default for NaN, Infinity, negative, a string, 0 and 10_000 and clamps nothing silently (out of range = default); `setColumnWidth` clamps 5 to 40 and 9000 to 600 and `null` removes the key; `applyStructure` of a plan that moves cells, types, widths, heights and edits one chart range and removes another applies everything and one `history.undo()` restores all of it (cells, types, widths, heights, the edited range, the removed chart); redo repeats it; two docs that apply plans produced from the same base converge to equal maps after exchanging updates (no throw); `bindSheet`'s engine matches the cells map after a plan that rewrites 5,000 keys (and finishes in under a few seconds).
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/sheet.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** the helpers and `applyStructure` (direct `set`/`delete` inside one `editSheet`; chart edits by id; removals by id); extend `createSheetHistory` to track the sizes maps.
- [ ] **Step 4: Run to see them pass, then `src/lib`.** Run: `cd frontend && npx vitest run src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): apply a structure plan in one undo step; sizes maps"`

### Task 5: Telling the other editors

**Files:**
- Create: `frontend/src/lib/sheet-notices.ts`, `frontend/src/lib/sheet-notices.test.ts`

**Interfaces:**
- Produces:
  ```ts
  publishStructureNote(provider: { setAwarenessField(name: string, value: unknown): void } | undefined, text: string): void   // sets field "structure" to { n, text } with n strictly increasing per call
  readStructureNotes(states: Map<number, Record<string, unknown>>, selfClientId: number, seen: Map<number, number>): { who: string; text: string }[]
  useStructureNotices(provider: HocuspocusProvider | undefined, onNote: (who: string, text: string) => void): void
  ```
  `readStructureNotes` is a strict reader: `structure.n` a finite number, `structure.text` a string cut to 200 characters, `user.name` a string cut to 80 (else "Someone"); skips the client itself; the first time a client is seen only records its `n`; later it returns a note when `n` differs from the recorded one; never throws.

- [ ] **Step 1: Write the failing tests:** publish sets `structure` with a larger `n` each call; a first sighting returns nothing and a changed `n` returns one note; the same `n` twice returns one; own client skipped; wrong types, missing user, a 100,000-character text, `__proto__` keys, a non-object `structure` produce no throw and cut/no note; the hook calls `onNote` once per new note and unsubscribes on unmount (fake awareness with `on/off('change')`).
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/lib/sheet-notices.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** the three functions (`n` from a module counter seeded with `Date.now()`).
- [ ] **Step 4: Run to see them pass.** Run: `cd frontend && npx vitest run src/lib/sheet-notices.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): tell other editors about row and column changes"`

### Task 6: Sizes in the grid

**Files:**
- Modify: `frontend/src/components/editors/sheet/sheet-editor.tsx`, `frontend/src/components/editors/sheet/sheet-editor.test.ts`
- Create: `frontend/src/components/editors/sheet/resize-handle.tsx`

**Interfaces:**
- Consumes: Task 4 `readSize`, `setColumnWidth`, `setRowHeight`, `DEFAULT_*`, history with sizes maps.
- Produces: the table is `table-fixed` with a `<colgroup>` whose `<col>` widths come from CSS variables `--col-A`..`--col-Z` (set on the grid from the stored widths; defaults 120 px) and rows take `--row-N` heights; the old `min-w-[7.5rem]` and fixed `minWidth` go; the editor's store re-renders when `colWidths` or `rowHeights` change; `ResizeHandle` (`role="separator"`, `aria-orientation`, `aria-valuenow`, focusable) on each column header's right edge and each row header's bottom edge, outside the header's dropdown button; mouse drag updates only the CSS variable and writes once on mouse-up; double-click clears the stored size; ArrowLeft/Up shrink and ArrowRight/Down grow a focused handle by 10 px (clamped), each press one write; viewers get no handles.

- [ ] **Step 1: Write the failing tests:** stored widths and heights appear on the `<col>` elements and row style; a peer writing `colWidths` re-renders; hostile stored values (NaN, `"x"`, -5, 1e9) give the default; mouse-down on a column handle, move events on `window`, then mouse-up writes the width once and one Ctrl+Z restores it; during the drag `formatCell` is not called again (spy as in the ranges tests); double-click removes the key; ArrowRight on a focused separator adds 10 and clamps at 600; a viewer has no `[role="separator"]`; the column dropdown still opens from the header button (the handle does not swallow it).
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/sheet`. Expected: FAIL.
- [ ] **Step 3: Implement** the layout and `ResizeHandle` (pointer position -> clamped width; variable update on the grid element; release writes).
- [ ] **Step 4: Run to see them pass, then the sheet folder and `src/lib`.** Run: `cd frontend && npx vitest run src/components/editors/sheet src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): resize columns and rows"`

### Task 7: Insert and delete from the context menu

**Files:**
- Create: `frontend/src/components/ui/context-menu.tsx` (thin wrapper of `ContextMenu` from `radix-ui`, same style as `dropdown-menu.tsx`)
- Modify: `frontend/src/components/editors/sheet/sheet-editor.tsx`, `frontend/src/components/editors/sheet/sheet-editor.test.ts`

**Interfaces:**
- Consumes: Tasks 3, 4, 5.
- Produces: inside `Surface`, `runStructure(op: StructureOp)`: commit an open edit; read cells, types, sizes and `readCharts` into a `StructureInput`; `planStructure`; on `{ refused }` toast it and stop; `applyStructure`; cancel a pending cut; set the selection (insert: the new band full width/height; delete: the cell at the band's start, clamped); `publishStructureNote(provider, \`${me.display_name} ${describeOp(op)}\`)`; toast how many charts were removed and how many references became `#REF!` when non-zero. `useStructureNotices` shows `"<who> <text>"` as a toast. Cell right-click opens the menu (Insert N rows above / below, Delete N row(s), Insert N columns left / right, Delete N column(s), N from the selection); row headers have the same menu on right-click. `Cell`'s mouse-down ignores non-primary buttons; a context-menu open outside the block moves the selection to that cell first. Items are absent for viewers.

- [ ] **Step 1: Write the failing tests:** a right-click mouse-down on a cell does not start a drag or collapse a block; the context menu opens on `contextmenu`, outside a block it moves the selection first; "Insert 3 rows above" on a 3-row selection shifts cells and formulas down by 3, selects A-Z for the new band, and one Ctrl+Z restores; "Insert row below" uses the last selected row + 1; "Delete row" removes the band and `=A2` pointing into it becomes `=#REF!`; an open cell edit is committed first; a pending cut mark disappears; an insert with content on row 200 is refused with a toast and changes nothing; a chart on the deleted range is removed and the toast says so; deleting a column moves its type and width; the awareness field `structure` is set with the text after an operation and a second client's note shows as a toast once (fake provider); a viewer sees no menu items.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/sheet`. Expected: FAIL. (If Radix menus cannot be driven in jsdom, drive them through `contextmenu` + pointer events as Radix's own tests do, and ledger the approach.)
- [ ] **Step 3: Implement** the wrapper, `runStructure`, the menus and the mouse-down fix.
- [ ] **Step 4: Run to see them pass, then the sheet folder and `src/lib`.** Run: `cd frontend && npx vitest run src/components/editors/sheet src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): insert and delete rows and columns"`

### Task 8: Header items, keyboard and accessibility

**Files:**
- Modify: `frontend/src/components/editors/sheet/sheet-editor.tsx`, `frontend/src/components/editors/sheet/sheet-editor.test.ts`

**Interfaces:**
- Consumes: Task 7 `runStructure`.
- Produces: the column header dropdown gains Insert column left / right and Delete column, acting on that column when the selection does not include it and on the selection when it does; Shift+F10 or the ContextMenu key on the grid opens the cell menu at the active cell; Ctrl+Shift+= inserts rows above the selection (columns left with Alt held), Ctrl+- deletes the selected rows (columns with Alt), both `preventDefault`ed, ignored with Meta-only combinations the browser owns, in fields, and for viewers.

- [ ] **Step 1: Write the failing tests:** the column dropdown shows the three items with the right counts and inserts at the clicked column; with a multi-column selection containing it, it acts on the selection; Shift+F10 on the grid opens the menu; Ctrl+Shift+= inserts a row above the active cell and Alt+Ctrl+Shift+= a column; Ctrl+- deletes the row and Alt+Ctrl+- the column; none of them act inside the cell editor or formula bar or for a viewer; separators expose `aria-valuenow` that follows a resize.
- [ ] **Step 2: Run to see them fail.** Run: `cd frontend && npx vitest run src/components/editors/sheet`. Expected: FAIL.
- [ ] **Step 3: Implement** the items and the key handling in `onGridKey`.
- [ ] **Step 4: Run to see them pass, then the sheet folder and `src/lib`.** Run: `cd frontend && npx vitest run src/components/editors/sheet src/lib`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(sheets): column header items and keyboard shortcuts for rows and columns"`

### Task 9: Gates, measurements, browser check, docs

**Files:**
- Modify: `docs/FEATURE_GAPS.md`; fixes found by the check, each test-first

**Interfaces:** none new.

- [ ] **Step 1: Gates.** Run `make lint`, `make licences`, then `cd frontend && npx vitest run`. Expected: green. (No backend or sync change.)
- [ ] **Step 2: Measure** the update size of inserting a row at row 1 of a full sheet (5,200 cells; `Y.encodeStateAsUpdate` diff) and the time of `planStructure` + `applyStructure` + engine reload at 5,200 keys; record both in the ledger and, if the update exceeds 1 MiB or the time exceeds 1 s, ledger a ruling on what you did.
- [ ] **Step 3: Browser check** on a throwaway stack (ports override with `services: db: ports: !override []`; `docker compose -p coedit_slidescheck -f docker-compose.yml -f <override> up -d --build`; `http://127.0.0.1:5173`; a new `smoke-*@example.com` account created from the page's own `fetch`, password never repeated; seed cells and a chart with a temporary script under `sync/scripts/` deleted afterwards). Check with real input: insert and delete rows and columns from the context menu (formulas and the chart follow, selection lands on the new band); a refused insert on a full last row; resize a column and a row by dragging, double-click reset; right-click inside a block keeps it; Ctrl+Z restores one operation; scroll and drag feel smooth at 200 rows; a second window (`http://localhost:5173` cookie jar is separate) as a second user sees the "inserted" toast and the shifted data; a viewer account if one can be made; console clean. Fix any finding test-first in its own commit. Tear down only that project with `down -v` (never the main `coedit` project; its db container holds port 5433).
- [ ] **Step 4: Docs.** In `docs/FEATURE_GAPS.md` mark row 11 shipped with its limits (columns stay A-Z, 200 rows without virtualisation, concurrent edits can race a structural change, slide-chart snapshots keep their range, no hide/freeze), update the build order and the "Rough size" line. Commit with `git add -f`.
- [ ] **Step 5: Commit.** `git commit -m "docs: sheets rows and columns status in FEATURE_GAPS"`
