# Charts: Sheets and Slides, linked by a snapshot

Status: written 2026-12-20, awaiting the owner's approval. Closes FEATURE_GAPS row 16 (Charts) and the
"charts" part of row 17.

## Why

People want to see numbers as a picture: a chart next to the cells it comes from, and the same chart in a
deck. Today neither editor has one, and the Slides v2 spec listed charts as a non-goal. The owner chose:
charts in both editors, linked; a charting library; native PowerPoint charts on export; and the link is a
**snapshot** (the deck keeps a copy of the data and can refresh it on demand), not a live connection.

## Goals

1. **Sheets:** add a chart from a typed cell range, see it next to the grid (drawn live from the cells),
   edit it, delete it. Kinds: bar, line, area, pie; bar and area can be stacked.
2. **Slides:** a `chart` element on a slide, drawn the same way, in the editor, thumbnails, Present, the
   presenter view and the audience window. Its data can be edited in the deck.
3. **Link by snapshot:** "Copy for slides" in Sheets, then paste in a deck, makes a slide chart that holds a
   copy of the data and remembers where it came from. "Update from sheet" re-reads that range.
4. **.pptx export:** a slide chart exports as a native, editable PowerPoint chart (pptxgenjs `addChart`).
5. Hostile or malformed chart data from a peer or the clipboard never breaks rendering or export.

## Non-goals

- Live updating of a slide chart while someone edits the sheet. Importing charts from .pptx or .xlsx (they
  stay dropped, as now). Combo charts, scatter, bubble, secondary axes, trendlines, data labels editing, per-point
  colours, chart animations. Charts in Docs. Several ranges in one chart. A range picker by dragging (the grid has
  one active cell today). Charts from a sheet you cannot open.

## Anti-goals

A chart that shows numbers the sheet never had; a slide chart that silently looks live when it is a copy (the
inspector always says "Data copied from <sheet name> <range> <time>"); a library that adds a licence the repo
cannot ship (GPL-3.0-or-later, `make licences`).

## Constraints

- New dependency needs a README note and must pass `make licences`. No `@tiptap-pro/*`.
- Additive: decks and sheets without charts open, render, export and edit exactly as before.
- Viewers read only. Chart text is rendered as text. No backend or sync change.
- Everything rendered must be deterministic at any scale: no animation, no hover or tooltips in slides, no
  measuring from the DOM (sizes come from the element's box).

## Approaches considered

*Link:* (1) **snapshot link** (chosen): the slide chart carries its data and a source reference, refreshed on
demand, so viewers and presenter windows never need access to the sheet; (2) live link: a second sync
connection from the deck to the sheet, needing per-viewer access, one extra connection per window and a story for
inaccessible sheets; (3) no link: two unrelated chart kinds.
*Library:* **Recharts** (chosen; MIT; SVG, so it scales with the slide, renders in `react-dom/server` tests and
thumbnails, and gives axes, legend and the four kinds declaratively; cost: it brings redux-toolkit, immer and
victory-vendor transitively, which `make licences` must accept); Chart.js (canvas; blurry under CSS scaling and heavy
per thumbnail); visx (small SVG pieces, but we would write each kind ourselves); ECharts (60 MB, too heavy).
The dependency is loaded with a dynamic import so the editors that show no chart do not pay for it.
*Export:* native via pptxgenjs, which the repo already uses; a picture or nothing were the alternatives.

## Design

**Shared model** (`lib/chart.ts`, pure, no React): `ChartSpec { kind: "bar"|"line"|"area"|"pie"; stacked: boolean;
title: string; legend: boolean; categories: string[]; series: { name: string; values: (number|null)[] }[] }`.
Caps: 50 categories, 10 series, title 100 and names 60 characters, values finite and within ±1e15 else `null`.
`cleanChartSpec(unknown): ChartSpec | null` is an allowlist reader (own keys only, bounded, never throws).
`chartFromRange(values: string[][], opts): ChartSpec` turns a rectangular block of computed cell values into a
spec: the first row names the series and the first column names the categories (options flip rows/columns and
turn the header off); text that is not a number becomes `null`; at most the caps are taken. Series colours are
`accent1`..`accent6` of the theme by index, resolved at draw time (so a theme change recolours).

**Renderer** (`components/chart/chart-view.tsx`): `ChartView({ spec, width, height, theme })` draws an SVG with
Recharts at the given pixel size, animations off, `role="img"` with an `aria-label` that names the title, kind and
series. A pie uses the first series. Loaded through `next/dynamic` (client only).

**Sheets:** the sheet's Y.Doc gains `charts`, a `Y.Array` of `Y.Map`s `{ id, kind, stacked, title, legend, range,
header, seriesIn }` (range as `"A1:D6"` text, parsed against 26 columns by 100 rows). A **Charts** strip beside
the grid lists them; "Add chart" opens a form (range text with a live preview, kind, title, options). Values are
read from the formula engine's computed cells, so a chart follows formulas. Editors add, edit and delete; viewers
see. Chart writes go in `createSheetHistory`'s scope so they are undoable. Each chart has **Copy for slides**,
which puts a slide-clipboard payload (the existing `CLIPBOARD_MIME`) with one `chart` element on the clipboard:
the spec as it is now plus `source { fileId, fileName, range, header, seriesIn, at }`.

**Slides:** element type `chart` with `chart: ChartSpec` and `source?` as plain JSON on the element, read through
`cleanChartSpec`/`cleanSource` in `readSlide`, `loadDeck` and `cleanElement` (the clipboard path), like `crop`.
Pasting the Sheets payload creates it, so no cross-document write exists. The inspector edits kind, title, legend,
stacked, and a small data table (rename series and categories, edit values, add or remove a row or column within the
caps). **Update from sheet** (editors only, only when `source` is set): opens a short-lived read-only collab session
to that file (the existing ticket flow, so the sheet's own permissions apply), loads its `cells` into a
`SheetEngine`, runs `chartFromRange` with the stored range and options, replaces the series and categories (keeping
kind, title, legend, stacked), stamps `source.at`, and closes the session. Failure (no access, deleted file, timeout
of 10 s, range now empty) leaves the chart untouched and says why in a toast. It is one undo step.

**Export:** `exportPptx` maps a chart element to `slide.addChart` (bar, line, area, pie; stacked bars and areas;
title; legend; series colours resolved from the theme) at the element's box. Round trip check: the exported zip
contains `ppt/charts/chart*.xml` with the series names and values. A deck's .pptx import keeps ignoring charts.

**Presenting and thumbnails:** `SlideView` draws a chart element with `ChartView` at the element's box size.
Charts never take part in animations differently from other elements (a chart can carry `anim`).

## Decisions made for the owner's three answers

Both editors, linked by snapshot; Recharts; native .pptx charts. Sheets keeps one sheet per file, so a chart
references a range on that one sheet. The range is typed, because the grid has no multi-cell selection.

## Left to the builder

Exact form layouts and copy; chart colours beyond the six accents; Recharts margin and tick tuning; whether the
Sheets strip is a side panel or sits under the grid; error wording; test fixtures. Phasing is the builder's call
(suggested order: model + renderer + export; slide element + inspector; Sheets charts + copy; Update from sheet),
each phase green and shippable on its own.

## Risks to check early

The licence check on Recharts' transitive packages; Recharts rendering at fractional scales inside the slide's
CSS transform; a Recharts re-render per thumbnail (memoise on the spec); pptxgenjs chart options for stacked and
pie; a second collab session in the browser for Update from sheet in `react-dom` tests (mock `useCollab`'s ticket
and provider as the existing editor tests do).
