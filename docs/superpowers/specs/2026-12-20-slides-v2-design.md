# Slides v2: closer to Canva, Google Slides and PowerPoint

Status: direction approved by the project owner in the thread, 2026-12-20 ("sounds right, start with
slides"). This document is the written design. It builds on
`2026-12-19-slides-editor-design.md` (v1, built and merged) and does not repeat it.

It overrides one line of `docs/FEATURE_GAPS.md`: "Skip for now: slide themes, … transitions and
animations". The owner asked for them.

## Intent

Coedit's Slides editor works, but it feels like a drawing tool, not a presentation tool. Today you
get boxes, shapes, lines, images, a background colour, plain speaker notes, Present, .pptx import
and export, and own-edit undo. The owner wants decks that look designed without effort (like Canva),
edit like PowerPoint, and present like Google Slides, while keeping what coedit already does well:
editing together live, roles, and PowerPoint round trips.

Slides is the first of four editor projects (then Docs, Sheets, Canvas). Each project gets its own
design and pull requests.

## Goals

**A. Look (themes, layouts, templates)**
1. Six built-in themes. A theme sets the slide background, text colours, a 6-colour accent palette,
   and a title font and a body font. Changing the theme restyles the whole deck at once.
2. Colours and fonts on elements can be *theme references* (for example "accent 2", "title font").
   These follow the theme. Literal colours stay literal.
3. Slide layouts when adding a slide: Title, Title + content, Two columns, Section header,
   Title only, Blank. A layout creates placeholder text boxes ("Click to add title") with
   theme styling.
4. A template gallery when creating a deck: Blank plus about 5 small starter decks (pitch,
   project update, lesson, report, portfolio), each built from a theme and layouts. They are
   our own content, with no stock photos.

**B. Editing like PowerPoint**
5. Rich text inside a text box, per character: bold, italic, underline, strikethrough, colour,
   highlight, font size; per paragraph: alignment, bullet and numbered lists, indent. Links.
6. Multi-select (shift-click, drag a selection box), group and ungroup, and moving, resizing
   and deleting several elements together.
7. Copy, cut, paste and duplicate (Ctrl/⌘+C/X/V/D) within a deck and between decks. Pasting an
   image from the OS clipboard uploads it like "Add image".
8. Align (left, centre, right, top, middle, bottom) and distribute (horizontally, vertically),
   to the slide or to the selection. Snap guides while dragging: to slide edges and centre, and to
   other elements' edges and centres.
9. Rotation for every element (handle plus a number field).
10. More shapes: rounded rectangle, triangle, diamond, right arrow, chevron, star, speech
    bubble. Lines with an optional arrowhead at either end, and a dashed style. Outline width.
11. Tables: rows × columns of text cells, adding and removing rows and columns, a header-row
    style. Cell text is plain in this version.
12. Image cropping (drag the crop edges) and opacity for every element.
13. Others' selections are shown on the stage in their seat colour, like cells in Sheets.

**C. Presenting**
14. Slide transitions: none, fade, slide, zoom, set per slide or "apply to all".
15. Entrance animations per element: appear, fade, fly in (from the left, right or bottom),
    zoom. They play in order on click in Present, and appear in an order list in the inspector.
16. Presenter view: Present opens the audience view in a new window. The presenter's window shows
    the current slide, the next slide, the notes, a timer and the slide count. Advancing in either
    window moves both. Without a second window it falls back to today's single full screen.
17. Comments on a slide or an element: add, reply, resolve and delete, like Docs' comment list.
    A badge on the slide thumbnail shows that a slide has open comments.

## Non-goals

- Charts, SmartArt, video and audio, embedded docs or sheets, master-slide editing, custom
  theme builders, morph or motion-path animations, exit animations, slide-sized drawing with a pen.
- Rich text in table cells (plain text in v2).
- Server-side rendering or a thumbnail service.
- Transitions and animations in the exported .pptx (pptxgenjs cannot write them). Export says what
  it left out, as import already does.

## Anti-goals (failure even if it works)

- A v1 deck that opens wrong, loses text or cannot be edited after this ships.
- Two people editing different parts of a slide overwriting each other.
- An exported .pptx that PowerPoint repairs or opens with broken text.
- A theme change that rewrites colours the user chose by hand.

## Constraints

- GPL-3.0-or-later repository. New JS dependencies must be MIT, BSD or Apache, pass
  `make licences`, and get a README note. TipTap: free (MIT) extensions only, no `@tiptap-pro/*`.
- Same sync path as v1: one Y.Doc per deck through the Hocuspocus sidecar, opaque to the server.
  No backend or sync changes should be needed. If one is, it gets a permission test per AGENTS.md.
- Limits stay: 200 slides, 500 elements per slide, and the sync message limit (8 MiB).
- Fonts: the six themes use fonts that are free to bundle (SIL OFL or Apache), loaded with
  `next/font` so no request goes to Google at runtime. Export names the same fonts. PowerPoint
  substitutes a font when it is missing.

## Approaches

### Rich text in text boxes (the main decision)

1. **A TipTap editor per text box, bound to a `Y.XmlFragment` stored in the element (chosen).**
   This is the stack Docs already uses: Collaboration on a fragment gives live co-typing,
   carets, marks and lists, and the extensions needed are free. Display (not editing) uses a small
   renderer from the fragment to React (paragraphs, marks, lists), so thumbnails and Present do not
   start editors. Cost: one editor exists only while a box is being edited, and export and import
   must map runs.
2. **Keep `Y.Text` and use its formatting attributes, with our own contenteditable binding.** No new
   editor, but writing a correct collaborative contenteditable binding is the hard part that TipTap
   already solves, and lists would have to be built from scratch.
3. **Store HTML strings per box.** Simple, but last-write-wins per box: two people typing in one box
   clobber each other. Fails the co-editing goal.

### The data model change

1. **Additive fields and lazy upgrade (chosen).** New keys sit next to v1 keys. Readers treat a
   missing key as its v1 default. A v1 text box keeps its `text: Y.Text` until someone edits it,
   when its content is copied once into a new `rich` fragment in the same transaction. `meta.version`
   becomes 2 when any v2 feature is first used, as a hint only.
2. **A one-time migration of the whole deck on open.** Simpler readers, but whoever opens first
   rewrites every element while others may be editing (a merge hazard), and an older client
   still open somewhere would see empty boxes.

### Presenter view sync

1. **Two windows of the same app, joined by `BroadcastChannel` (chosen).** Same origin, no server
   work. The audience window renders from the same Y.Doc session.
2. **Through the sync server (awareness).** Would allow presenting to remote viewers, but that is a
   different feature ("follow the presenter"), and it is left for later.

## Data model changes (all additive)

`meta`: Y.Map
- `theme`: string (theme id; missing = "classic", which reproduces v1's look).

slide: Y.Map
- `layout`: string (layout id, missing = "blank"). Informational: placeholders are ordinary elements.
- `transition`: `{ kind: "none"|"fade"|"slide"|"zoom", ms: number }` (missing = none).
- `bg`: unchanged; may now also be a theme reference (below).

element: Y.Map, new keys
- `rot`: degrees (missing = 0).
- `opacity`: 0–1 (missing = 1).
- `groupId`: string or "" (elements with the same id move, select and delete together; one level
  only, no nested groups).
- `role`: "" | "title" | "body" | "subtitle" (placeholders; drives the theme font and the
  placeholder prompt when empty).
- `shape`: for `type: "shape"`, one of the shapes in goal 10. v1's `rect` and `ellipse` types stay
  as they are.
- line: `arrowStart`, `arrowEnd`: boolean; `dash`: boolean; `strokeWidth`: number.
- `crop`: `{ l, t, r, b }` fractions 0–1 (images).
- `anim`: `{ kind: "appear"|"fade"|"fly-left"|"fly-right"|"fly-up"|"zoom", order: number }`
  or missing.
- `rich`: `Y.XmlFragment` (text boxes, rich text). When present it wins over `text`.
- table (`type: "table"`): `rows: Y.Array<Y.Array<Y.Text>>` plus `colW: Y.Array<number>` (fractions)
  and `header: boolean`.
- Colour fields (`fill`, `stroke`, `color`, `bg`) accept `"theme:<token>"`, where the tokens are
  `bg`, `text`, `muted`, `accent1`–`accent6`. Font: `font` = `"theme:title"`, `"theme:body"` or a
  literal family.

New top-level: `comments`: `Y.Array` of `{ id, slideId, elementId?, author, authorId, text, at,
resolved, replies: [...] }`, the same shape as Docs' comments plus `slideId` and `elementId`.

Theme definitions live in code (`lib/slide-themes.ts`), not in the document. A deck stores only the
theme id, so a theme fix reaches every deck.

## UI sketch

```
┌ toolbar: Undo Redo │ Text Shape▾ Line▾ Image Table │ Theme▾ Layout▾ │ Arrange▾ │ … Present▾ ┐
├ slides ┬──────────────────── stage ──────────────────────────┬ inspector ─────────────┤
│ [1] ●  │   snap guides while dragging, rotation handle,       │ Element / Slide tabs  │
│ [2]    │   peers' selections in their seat colour             │ fill, outline, text,  │
│ [3] 💬 │                                                       │ position/size/rotation│
│ + ▾    │                                                       │ animation, transition │
└────────┴── speaker notes ─────────────────────────────────────┴───────────────────────┘
Present ▾ : Present (single screen) · Presenter view (two windows) · From current slide
```

Text formatting (goal 5) appears as a floating bar above the box while editing, like Docs' bubble
menu.

## .pptx

- Export: themes are written as literal colours and fonts. Rich runs are written as text runs
  (bold, italic, underline, strike, colour, size, font), paragraphs as aligned and bulleted.
  Rotation, opacity, shapes (mapped to pptxgenjs shape names), arrowheads and dash, tables and
  image crop are all exported. Transitions, animations and comments are not, and a toast lists
  what was left out.
- Import: runs, bullets, rotation, the mapped shapes, tables and crop are read. Anything else is
  dropped and listed (unchanged behaviour). The theme is set to "classic" and colours are kept
  literal.

## Testing

- Unit (vitest, `lib/`): theme resolution; layout creation; lazy v1→rich upgrade (including two
  clients upgrading the same box at once); group, align, distribute and snap maths; clipboard
  serialise and parse; table row and column ops; animation ordering; transition and animation
  timing; comments ops; pptx round trip for every new field (exported then imported, within 1%).
- Component (jsdom, like `slides-editor.test.ts`): multi-select and group, paste, rotate by
  field, theme switch restyles theme-referenced colours only, presenter channel messages advance
  both windows.
- Two-client Yjs tests: concurrent edits to different elements, to the same box's text, and to the
  same element's different properties all converge.
- v1 compatibility: a fixture Y.Doc written by v1 code opens, renders and exports unchanged.
- Browser check (Claude in Chrome on a local stack): create from a template, switch theme, rich
  text, group, align, present with transitions and animations, presenter view, export and reopen.

## Phasing (one PR each)

1. **Look:** themes, theme references, layouts, template gallery, rotation, opacity.
2. **Editing:** multi-select, group, clipboard, align and distribute, snap guides, more shapes and
   arrows, peers' selections.
3. **Rich text:** TipTap boxes with lazy upgrade, the display renderer, pptx runs.
4. **Tables and crop.**
5. **Presenting:** transitions, animations, presenter view.
6. **Comments.**

Each phase keeps `make test` and `make lint` green and ships on its own. Phases 1–2 are the largest
win for the effort.

## Builder's calls (settled here, owner may change)

- Theme names and colours: classic (v1 look), midnight, sunrise, forest, paper, bold. Fonts from
  the OFL set (for example Inter, Sora, Lora, Playfair Display, Space Grotesk, Source Serif 4).
- Snap distance 6 px on screen. Arrow keys nudge 1 px; Shift + arrow nudges 10 px (as v1).
- Clipboard format: a custom MIME type `application/x-coedit-slides+json`, with plain text as a
  fallback. Pasting into another app gives the text.
- Animations play on click, in `order`. A "with previous" option is left for later.
- Presenter timer counts up from when Present starts and can be reset.
- v1 text box fields after the rich upgrade: `bold`/`italic` become marks over the whole text at
  upgrade time; `fontSize`, `color`, `align` and `font` stay as the box's defaults, which
  per-character marks override. The inspector edits the selection's marks while a box is being
  edited, and the box defaults otherwise.
- Undo: the deck's own-edit UndoManager also tracks the rich-text binding's origin, so one Undo
  history covers typing and moves. Inside an open box Ctrl/⌘+Z undoes typing first, as in Docs.
- Groups: one level, no nesting. Rotation is per element (a group does not rotate as one); resize
  of a group scales each member's box.
- Comments: same rule as Docs. Editors and owners add, reply, resolve and delete their own; viewers
  read. Resolve and delete by any editor.
- Templates: offered in the "New slides" flow from the file tree. Choosing one creates the file
  and fills it through the existing pending-import path (`loadDeck`), so it is one non-undoable
  step.
- Theme fonts load only on the slides and present routes, not app-wide.

## Left to the builder

Exact inspector layout, icons, keyboard shortcuts beyond those named, template content, transition
and animation durations (300–500 ms) and easing, and how layouts place placeholders.
