# Charts: Sheets and Slides, linked by a snapshot

Status: written 2026-12-20, awaiting the owner's approval. Reviewed once by a fresh reader; the six calls it forced are marked "builder call (review)". Closes FEATURE_GAPS row 16 (Charts) and the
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
cannot ship (GPL-3.0-or-later, `make licences`). The inspector line reads "Data copied from <sheet> <range> <time>".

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
turn the header off); text that is not a number becomes `null`; at most the caps are taken.

**Colours (builder call, review):** the themes' `accent1` is a pale surface colour, so series do not use theme accents.
A chart has its own fixed palette of 8 data colours chosen to be readable on light and dark backgrounds (`CHART_COLORS`
in `lib/chart.ts`), taken by series index (a pie colours its slices by category index). Axis, grid and label colours come
from the surface it sits on: the deck theme's `text` and `muted` on a slide (so a chart on a dark theme stays legible), the
app's light/dark tokens in Sheets. The same palette goes to the .pptx.

**Renderer** (`components/chart/chart-view.tsx`): `ChartView({ spec, width, height, theme })` draws an SVG with
Recharts at the given pixel size, animations off, `role="img"` with an `aria-label` that names the title, kind and
series. A pie uses the first series.

**Server render (builder call, review):** `ChartView` is a pure component that must produce its SVG under
`react-dom/server` (the slides tests render that way). Editors reach it through a thin lazy wrapper (a box with the chart's
title until the chunk loads); tests exercise `ChartView` directly. The first task of the plan is a spike that proves Recharts
renders bars, axes and slices under `renderToString` and passes `make licences`; if it does not, the library becomes visx
(MIT, SVG, small) with the same `ChartView` contract, and the owner is told.

**Sheets:** the sheet's Y.Doc gains `charts`, a `Y.Array` of `Y.Map`s `{ id, kind, stacked, title, legend, range,
header, seriesIn }` (range as `"A1:D6"` text, parsed against 26 columns by 100 rows). A **Charts** strip beside
the grid lists them; "Add chart" opens a form (range text with a live preview, kind, title, options). Values are
read from the formula engine's computed cells, so a chart follows formulas. Editors add, edit and delete; viewers
see. Chart writes go in `createSheetHistory`'s scope so they are undoable. Each chart has **Copy for slides**,
which puts a slide-clipboard payload (the existing `CLIPBOARD_MIME`) with one `chart` element on the clipboard:
the spec as it is now plus `source { fileId, range, header, seriesIn, at }`.

**Copy handoff (builder call, review):** the clipboard's custom type can only be written inside a real copy event, so a chart card is
focusable and Ctrl/Cmd+C on it copies; the button runs `document.execCommand("copy")` with a one-shot `copy` listener that sets
the payload, and if that returns false it toasts "Select the chart and press Ctrl+C". The Slides paste path does not change.

**Slides:** element type `chart`. **Storage (builder call, review):** the element's `chart` is a `Y.Map` with the scalar keys `kind`,
`stacked`, `title`, `legend` and a `source` object, plus `data` (categories and series) as one plain object, so a peer renaming
the title and someone refreshing the data never overwrite each other; two people editing the data table at once is last
writer wins, accepted. Readers `cleanChartSpec`/`cleanSource` run in `readSlide`, `loadDeck` and `cleanElement` (the clipboard
path); the clipboard and `loadDeck` carry the plain `ChartSpec` and the element builder makes the Y.Map.
Pasting the Sheets payload creates it, so no cross-document write exists. The inspector edits kind, title, legend,
stacked, and a small data table (rename series and categories, edit values, add or remove a row or column within the
caps). **Update from sheet** (editors only, only when `source` is set): opens a short-lived collab session to that file
(an imperative one-shot helper using the existing ticket flow, so the sheet's own permissions apply; awareness off so the user
does not appear as a peer; it never writes. A sheet editor gets a writable connection from the server, so read-only is our
discipline here, not a server guarantee, and no backend change is made (builder call, review)), loads its `cells` into a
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

## Builder calls added by the review

- Fixed chart palette instead of theme accents; labels follow the surface (above).
- Copy handoff: Ctrl/Cmd+C on a focused chart card, plus a button with an `execCommand` fallback and a toast.
- `ChartView` pure and server-renderable, lazy wrapper in editors, library spike first with visx as the fallback.
- "Update from sheet" is client-side read-only (editors' tickets are writable server-side), awareness off, no backend change.
- Slide chart stored as a `Y.Map` (scalars) with `data` as one plain value.
- `source` stores the sheet's id, not its name; the inspector shows the name looked up from the workspace file list when the
  viewer can see that file, else "a sheet". A deck pasted into another workspace therefore leaks an id, not a title.
