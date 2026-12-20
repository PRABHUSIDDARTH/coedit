import { flattenRich, RICH_LIMITS, sanitiseRich, type RichDoc, type RichNode } from "./slide-rich";
import { CHART_COLORS, type ChartSpec } from "./chart";
import { cleanTable, TABLE_LIMITS, type TableData } from "./slide-table";
import { DEFAULT_THEME, getTheme, resolveColor, resolveFont } from "./slide-themes";
import { DEFAULTS, normaliseRotation, SLIDE_H, SLIDE_W, type DeckContent, type ImportedElement, type SlideSnapshot } from "./slides";

const PX_PER_INCH = SLIDE_W / (13.333); // 96
const inch = (px: number) => px / PX_PER_INCH;
/** Our shape ids and PowerPoint's preset geometry names. */
const PRESET: Record<string, string> = { roundRect: "roundRect", triangle: "triangle", diamond: "diamond", rightArrow: "rightArrow", chevron: "chevron", star: "star5", speech: "wedgeRoundRectCallout" };
const SHAPE_OF_PRESET = Object.fromEntries(Object.entries(PRESET).map(([k, v]) => [v, k])) as Record<string, string>;
const hex = (c: string) => { const h = c.replace("#", "").toUpperCase(); return h.length === 3 ? [...h].map((d) => d + d).join("") : h; };

/** A chart spec as pptxgenjs's addChart arguments: native, editable in PowerPoint; a blank cell stays blank (a gap); a pie takes no negative or blank slices. */
function chartArgs(pptx: { charts: Record<"BAR" | "LINE" | "AREA" | "PIE", unknown> }, c: ChartSpec, pos: { x: number; y: number; w: number; h: number }, col: (v: string) => string): { type: never; rows: never; opts: never } {
  const { categories, series } = c.data;
  const labels = categories.length ? categories : [" "];
  const used = c.kind === "pie" ? series.slice(0, 1) : series;
  const rows = (used.length ? used : [{ name: " ", values: [] as (number | null)[] }]).map((s) => ({ name: s.name || " ", labels, values: labels.map((_, i) => { const v = s.values[i] ?? null; return c.kind === "pie" ? Math.max(0, v ?? 0) : v; }) }));
  const palette = (c.kind === "pie" ? labels : rows).map((_, i) => hex(CHART_COLORS[i % CHART_COLORS.length]));
  const type = { bar: pptx.charts.BAR, line: pptx.charts.LINE, area: pptx.charts.AREA, pie: pptx.charts.PIE }[c.kind];
  const opts = {
    ...pos, chartColors: palette, showLegend: c.legend, legendPos: "b", legendColor: hex(col("theme:text")),
    displayBlanksAs: "gap" as const,
    showTitle: c.title !== "", ...(c.title ? { title: c.title, titleColor: hex(col("theme:text")), titleFontSize: 16 } : {}),
    catAxisLabelColor: hex(col("theme:text")), valAxisLabelColor: hex(col("theme:text")),
    ...(c.kind === "bar" ? { barDir: "col" as const } : {}),
    ...(c.stacked && (c.kind === "bar" || c.kind === "area") ? { barGrouping: "stacked" as const } : {}),
  };
  return { type: type as never, rows: rows as never, opts: opts as never };
}

/** True when there is no rich doc, or every run of it carries the mark: only then may the whole box be bold or italic. */
const allRuns = (rich: RichDoc | null | undefined, k: "bold" | "italic") => !rich || flattenRich(rich).every((p) => p.runs.every((r) => r[k]));

/** Rich text as pptxgenjs text runs: character marks on each run, paragraph settings repeated on the runs of that paragraph. */
function richRuns(doc: RichDoc, col: (v: string) => string) {
  const paras = flattenRich(doc);
  return paras.flatMap((p, i) => {
    const para = {
      ...(p.align ? { align: p.align } : {}),
      ...(p.list ? { bullet: p.list === "number" ? { type: "number" as const } : true, indentLevel: p.level } : p.indent ? { indentLevel: p.indent } : {}),
    };
    const runs = p.runs.length ? p.runs : [{ text: "", bold: false, italic: false, underline: false, strike: false, color: "", highlight: "", size: 0, href: "" }];
    return runs.map((r, j) => ({
      text: r.text,
      options: {
        ...para,
        ...(r.bold ? { bold: true } : {}), ...(r.italic ? { italic: true } : {}),
        ...(r.underline ? { underline: { style: "sng" as const } } : {}), ...(r.strike ? { strike: "sngStrike" as const } : {}),
        ...(r.color ? { color: col(r.color) } : {}), ...(r.highlight ? { highlight: col(r.highlight) } : {}),
        ...(r.size ? { fontSize: r.size * 0.75 } : {}), ...(r.href ? { hyperlink: { url: r.href } } : {}),
        ...(j === runs.length - 1 && i < paras.length - 1 ? { breakLine: true } : {}),
      },
    }));
  });
}

/** Build a .pptx from a deck snapshot. `imageData` returns a data URL for a stored image, or null to leave it out. */
/** Theme references are written as the theme's literal colours and font names; PowerPoint has no link back to the theme. */
export async function exportPptx(deck: SlideSnapshot[], title: string, imageData?: (blobId: string) => Promise<string | null>, themeId: string = DEFAULT_THEME): Promise<Blob> {
  const { default: PptxGenJS } = await import("pptxgenjs");
  const theme = getTheme(themeId);
  const col = (v: string) => hex(resolveColor(v, theme));
  const pptx = new PptxGenJS();
  pptx.layout = "LAYOUT_16x9"; // 10 x 5.625 in; we define our own 13.333 x 7.5 below
  pptx.defineLayout({ name: "COEDIT", width: 13.333, height: 7.5 });
  pptx.layout = "COEDIT";
  pptx.title = title;
  const headers: boolean[][] = []; // per slide, in order: does each table have a header row (pptxgenjs cannot write the flag)
  for (const s of deck) {
    const slide = pptx.addSlide();
    const mine: boolean[] = []; headers.push(mine);
    slide.background = { color: col(s.bg) || "FFFFFF" };
    if (s.notes) slide.addNotes(s.notes);
    for (const e of s.elements) {
      const pos = { x: inch(e.x), y: inch(e.y), w: inch(e.w), h: inch(e.h) };
      const look = { rotate: e.rot || undefined };
      const transparency = e.opacity < 1 ? Math.round((1 - e.opacity) * 100) : undefined;
      if (e.type === "text") {
        if (e.role && !e.text.trim()) continue; // an empty placeholder: only a prompt on the editing stage
        slide.addText(e.rich ? richRuns(e.rich, col) : e.text, {
          ...pos, ...look, fontSize: e.fontSize * 0.75, bold: e.bold, italic: e.italic, align: e.align, color: col(e.color), transparency,
          fontFace: resolveFont(e.font, theme, e.role).pptx, valign: "top", margin: 0, fill: e.fill ? { color: col(e.fill), transparency } : undefined,
        });
      } else if (e.type === "image") {
        const data = e.blobId && imageData ? await imageData(e.blobId) : null;
        const { l, t, r, b } = e.crop;
        if (data && (l || t || r || b)) {
          // pptxgenjs takes the whole picture's size as w and h and the visible region as `sizing`, and writes the source rectangle from the two.
          const fw = pos.w / Math.max(0.05, 1 - l - r), fh = pos.h / Math.max(0.05, 1 - t - b);
          slide.addImage({ data, x: pos.x, y: pos.y, w: fw, h: fh, ...look, transparency, sizing: { type: "crop", x: l * fw, y: t * fh, w: pos.w, h: pos.h } });
        } else if (data) slide.addImage({ data, ...pos, ...look, transparency, sizing: { type: "contain", w: pos.w, h: pos.h } });
      } else if (e.type === "table" && e.table) {
        const tb = e.table; mine.push(tb.header);
        const rows = tb.rows.map((cells, ri) => cells.map((text) => ({ text, options: tb.header && ri === 0 ? { bold: true, fill: { color: col("theme:accent1") } } : {} })));
        slide.addTable(rows, {
          x: pos.x, y: pos.y, w: pos.w, colW: tb.colW.map((f) => f * pos.w), rowH: pos.h / tb.rows.length,
          fontSize: e.fontSize * 0.75, color: col(e.color), fontFace: resolveFont(e.font, theme, "body").pptx, valign: "top", margin: 0.05,
          border: { type: "solid", pt: 1, color: col("theme:muted") },
        });
      } else if (e.type === "chart" && e.chart) {
        const a = chartArgs(pptx as never, e.chart, pos, col);
        slide.addChart(a.type, a.rows, a.opts);
      } else if (e.type === "line") {
        slide.addShape("line", {
          ...pos, ...look, h: 0,
          line: { color: col(e.stroke || "#0f172a"), width: (e.strokeWidth || 4) * 0.75, transparency, ...(e.dash ? { dashType: "dash" as const } : {}), ...(e.arrowStart ? { beginArrowType: "triangle" as const } : {}), ...(e.arrowEnd ? { endArrowType: "triangle" as const } : {}) },
        });
      } else if (e.type === "rect" || e.type === "ellipse" || (e.type === "shape" && PRESET[e.shape])) {
        const name = e.type === "shape" ? PRESET[e.shape] : e.type === "rect" ? "rect" : "ellipse";
        slide.addShape(name as never, { ...pos, ...look, fill: e.fill ? { color: col(e.fill), transparency } : { type: "none" }, line: e.stroke ? { color: col(e.stroke), width: e.strokeWidth ? e.strokeWidth * 0.75 : 2, transparency } : { type: "none" } });
      }
    }
  }
  const blob = (await pptx.write({ outputType: "blob" })) as Blob;
  if (!headers.some((h) => h.includes(true))) return blob;
  // Mark each header-row table (`firstRow`) in the slide XML, matching tables by their order on the slide.
  const { default: JSZip } = await import("jszip");
  const zip = await JSZip.loadAsync(blob);
  for (let i = 0; i < headers.length; i++) {
    if (!headers[i].includes(true)) continue;
    const name = `ppt/slides/slide${i + 1}.xml`;
    let n = 0;
    zip.file(name, (await zip.file(name)!.async("string")).replace(/<a:tblPr\/>/g, (m) => (headers[i][n++] ? '<a:tblPr firstRow="1" bandRow="1"/>' : m)));
  }
  return zip.generateAsync({ type: "blob", mimeType: blob.type });
}

const MAX_BYTES = 25 * 1024 * 1024;
const MAX_ENTRIES = 2000;
const MAX_XML = 8 * 1024 * 1024;

export interface PptxResult { content: DeckContent; dropped: string[] }

const A = "http://schemas.openxmlformats.org/drawingml/2006/main";
const P = "http://schemas.openxmlformats.org/presentationml/2006/main";
const R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";

const kids = (el: Element, ns: string, name: string) => [...el.children].filter((c) => c.localName === name && c.namespaceURI === ns);
const first = (el: Element | null | undefined, ns: string, name: string) => (el ? kids(el, ns, name)[0] ?? null : null);
const path = (el: Element | null, ...names: [string, string][]) => names.reduce<Element | null>((cur, [ns, n]) => first(cur, ns, n), el);
const solid = (el: Element | null | undefined): string => {
  const c = first(first(el, A, "solidFill"), A, "srgbClr");
  const v = c?.getAttribute("val");
  return v && /^[0-9a-f]{6}$/i.test(v) ? `#${v.toLowerCase()}` : "";
};

/** An `a:tbl` as plain cells: text only, merged cells kept as separate cells (and reported), cut to the table limits (and reported). */
function readTable(tbl: Element, drop: (what: string) => void): { table: TableData; fontSize: number; emuW: number; emuH: number } | null {
  const trs = kids(tbl, A, "tr");
  const grid = first(tbl, A, "tblGrid");
  const widths = grid ? kids(grid, A, "gridCol").map((c) => Number(c.getAttribute("w")) || 0) : [];
  let merged = false, size = 0;
  const rows = trs.map((tr) => kids(tr, A, "tc").map((tc) => {
    if (Number(tc.getAttribute("gridSpan")) > 1 || Number(tc.getAttribute("rowSpan")) > 1 || ["1", "true"].includes(tc.getAttribute("hMerge") ?? "") || ["1", "true"].includes(tc.getAttribute("vMerge") ?? "")) merged = true;
    const body = first(tc, A, "txBody");
    if (!size) size = Number(first(first(first(body, A, "p"), A, "r"), A, "rPr")?.getAttribute("sz")) / 100 || 0;
    return (body ? kids(body, A, "p") : []).map((p) => kids(p, A, "r").concat(kids(p, A, "fld")).map((r) => first(r, A, "t")?.textContent ?? "").join("")).join("\n");
  }));
  const cols = Math.max(0, ...rows.map((r) => r.length));
  if (merged) drop("a table with merged cells (cells kept separate)");
  if (rows.length > TABLE_LIMITS.rows || cols > TABLE_LIMITS.cols) drop(`a table cut to ${TABLE_LIMITS.rows} rows × ${TABLE_LIMITS.cols} columns`);
  const header = tbl.querySelector("tblPr")?.getAttribute("firstRow") === "1";
  const table = cleanTable({ rows, colW: widths.slice(0, TABLE_LIMITS.cols), header });
  const emuH = trs.reduce((a, tr) => a + (Number(tr.getAttribute("h")) || 0), 0);
  return table ? { table, fontSize: size ? Math.round(size * (4 / 3)) : 24, emuW: widths.reduce((a, b) => a + b, 0), emuH } : null;
}

/** The paragraphs and runs of an imported text shape as a rich doc: marks, alignment, bullets and numbers (nested by `lvl`), indent. Links keep their text only. */
function readRichText(paras: Element[], sx: number, drop: (what: string) => void): RichDoc | null {
  const blocks: RichNode[] = [];
  const stack: { node: RichNode; level: number }[] = [];
  for (const pEl of paras.slice(0, RICH_LIMITS.nodes)) {
    const pPr = first(pEl, A, "pPr");
    const lvl = Math.max(0, Math.min(8, Number(pPr?.getAttribute("lvl")) || 0));
    const list = first(pPr, A, "buAutoNum") ? "orderedList" : first(pPr, A, "buChar") ? "bulletList" : "";
    const algn = ({ l: "left", ctr: "center", r: "right" } as Record<string, string>)[pPr?.getAttribute("algn") ?? ""];
    const content: RichNode[] = [];
    for (const k of pEl.children) {
      if (k.localName === "br") { content.push({ type: "hardBreak" }); continue; }
      if (k.localName !== "r" && k.localName !== "fld") continue;
      const text = first(k, A, "t")?.textContent ?? "";
      if (!text) continue;
      const rPr = first(k, A, "rPr");
      const marks: NonNullable<RichNode["marks"]> = [];
      if (rPr?.getAttribute("b") === "1") marks.push({ type: "bold" });
      if (rPr?.getAttribute("i") === "1") marks.push({ type: "italic" });
      const u = rPr?.getAttribute("u"); if (u && u !== "none") marks.push({ type: "underline" });
      const st = rPr?.getAttribute("strike"); if (st && st !== "noStrike") marks.push({ type: "strike" });
      const color = solid(rPr), sz = Number(rPr?.getAttribute("sz")) / 100;
      const style: Record<string, unknown> = {};
      if (color) style.color = color;
      if (sz > 0) style.fontSize = `${Math.round(sz * 12700 * sx)}px`;
      if (Object.keys(style).length) marks.push({ type: "textStyle", attrs: style });
      const hl = first(first(rPr, A, "highlight"), A, "srgbClr")?.getAttribute("val");
      if (hl && /^[0-9a-f]{6}$/i.test(hl)) marks.push({ type: "highlight", attrs: { color: `#${hl.toLowerCase()}` } });
      if (first(rPr, A, "hlinkClick")) drop("hyperlink (kept as plain text)");
      content.push({ type: "text", text, ...(marks.length ? { marks } : {}) });
    }
    const attrs: Record<string, unknown> = {};
    if (algn) attrs.textAlign = algn;
    if (!list && lvl) attrs.indent = lvl;
    const para: RichNode = { type: "paragraph", ...(Object.keys(attrs).length ? { attrs } : {}), ...(content.length ? { content } : {}) };
    if (!list) { stack.length = 0; blocks.push(para); continue; }
    while (stack.length && (stack[stack.length - 1].level > lvl || (stack[stack.length - 1].level === lvl && stack[stack.length - 1].node.type !== list))) stack.pop();
    if (!stack.length || stack[stack.length - 1].level < lvl) {
      const node: RichNode = { type: list, content: [] };
      const parent = stack[stack.length - 1]?.node.content?.at(-1);
      if (parent) parent.content!.push(node); else blocks.push(node);
      stack.push({ node, level: lvl });
    }
    stack[stack.length - 1].node.content!.push({ type: "listItem", content: [para] });
  }
  return sanitiseRich({ type: "doc", content: blocks });
}

/** Read a .pptx in the browser. Anything it cannot place (charts, SmartArt, pictures, tables, theme colours) is dropped and reported. */
export async function parsePptx(file: File): Promise<PptxResult> {
  if (file.size > MAX_BYTES) throw new Error("That presentation is too large to import (limit 25 MB).");
  const { default: JSZip } = await import("jszip");
  let zip: Awaited<ReturnType<typeof JSZip.loadAsync>>;
  try { zip = await JSZip.loadAsync(await file.arrayBuffer()); } catch { throw new Error("That file is not a valid .pptx."); }
  if (Object.keys(zip.files).length > MAX_ENTRIES) throw new Error("That presentation has too many parts to import safely.");

  const xml = async (name: string): Promise<Document | null> => {
    const f = zip.file(name);
    if (!f) return null;
    const text = await f.async("string");
    if (text.length > MAX_XML) throw new Error("That presentation contains an oversized part and was not imported.");
    const doc = new DOMParser().parseFromString(text, "application/xml");
    return doc.querySelector("parsererror") ? null : doc;
  };
  const rels = async (part: string) => {
    const dir = part.slice(0, part.lastIndexOf("/") + 1);
    const d = await xml(`${dir}_rels/${part.slice(dir.length)}.rels`);
    const map = new Map<string, { target: string; type: string }>();
    d?.querySelectorAll("Relationship").forEach((r) => {
      const t = r.getAttribute("Target") ?? "";
      const abs = t.startsWith("/") ? t.slice(1) : new URL(t, `http://x/${dir}`).pathname.slice(1);
      map.set(r.getAttribute("Id") ?? "", { target: abs, type: r.getAttribute("Type") ?? "" });
    });
    return map;
  };

  const pres = await xml("ppt/presentation.xml");
  if (!pres) throw new Error("That file is not a PowerPoint presentation.");
  const sz = pres.getElementsByTagNameNS(P, "sldSz")[0];
  const cx = Number(sz?.getAttribute("cx")) || 12192000, cy = Number(sz?.getAttribute("cy")) || 6858000;
  const sx = SLIDE_W / cx, sy = SLIDE_H / cy;
  const presRels = await rels("ppt/presentation.xml");
  const slideParts = [...pres.getElementsByTagNameNS(P, "sldId")].map((n) => presRels.get(n.getAttributeNS(R, "id") ?? "")?.target).filter((t): t is string => !!t);

  const dropped = new Map<string, number>();
  const drop = (what: string) => dropped.set(what, (dropped.get(what) ?? 0) + 1);
  const slides: DeckContent["slides"] = [];

  for (const part of slideParts) {
    const doc = await xml(part);
    if (!doc) { drop("an unreadable slide"); continue; }
    const cSld = doc.getElementsByTagNameNS(P, "cSld")[0];
    const bg = solid(path(first(cSld, P, "bg"), [P, "bgPr"]));
    const elements: ImportedElement[] = [];
    const tree = first(cSld, P, "spTree");
    let stack = 0;
    for (const node of tree ? [...tree.children] : []) {
      const name = node.localName;
      if (name === "sp" || name === "cxnSp") {
        const spPr = first(node, P, "spPr");
        const xfrm = first(spPr, A, "xfrm");
        const off = first(xfrm, A, "off"), ext = first(xfrm, A, "ext");
        const geom = first(spPr, A, "prstGeom")?.getAttribute("prst") ?? "rect";
        const body = first(node, P, "txBody");
        const paras = body ? kids(body, A, "p") : [];
        const text = paras.map((p) => kids(p, A, "r").concat(kids(p, A, "fld")).map((r) => first(r, A, "t")?.textContent ?? "").join("")).join("\n").replace(/\n+$/, "");
        let box = { x: 0, y: 0, w: 0, h: 0 };
        if (off && ext) box = { x: Number(off.getAttribute("x")) * sx, y: Number(off.getAttribute("y")) * sy, w: Number(ext.getAttribute("cx")) * sx, h: Number(ext.getAttribute("cy")) * sy };
        else if (text) { box = { x: 80, y: 60 + stack * 120, w: SLIDE_W - 160, h: 100 }; stack++; } // a placeholder that inherits its place from the layout
        else continue;
        const placed = { ...box, rot: normaliseRotation(Number(xfrm?.getAttribute("rot") ?? 0) / 60000) }; // OOXML: 60000ths of a degree
        const ln = first(spPr, A, "ln");
        const lnColor = solid(ln);
        const lnPx = Number(ln?.getAttribute("w")) ? Math.round((Number(ln!.getAttribute("w")) / 12700) * (4 / 3)) : 0;
        const dash = (first(ln, A, "prstDash")?.getAttribute("val") ?? "solid") !== "solid";
        const hasEnd = (n: string) => { const t = first(ln, A, n)?.getAttribute("type"); return !!t && t !== "none"; };
        const fill = solid(spPr);
        if (text) {
          const firstPara = paras.find((p) => kids(p, A, "r").length) ?? paras[0];
          const run = firstPara ? kids(firstPara, A, "r")[0] : undefined;
          const rPr = run ? first(run, A, "rPr") : null;
          const ptSize = Number(rPr?.getAttribute("sz")) / 100 || 18;
          const algn = first(firstPara, A, "pPr")?.getAttribute("algn");
          const rich = readRichText(paras, sx, drop);
          const el: ImportedElement = {
            type: "text", ...placed, text, fill, stroke: lnColor,
            fontSize: Math.max(8, Math.round((ptSize * 12700 * sx) )), bold: rPr?.getAttribute("b") === "1" && allRuns(rich, "bold"), italic: rPr?.getAttribute("i") === "1" && allRuns(rich, "italic"),
            color: solid(rPr) || DEFAULTS.color, align: algn === "ctr" ? "center" : algn === "r" ? "right" : "left",
            rich: rich ?? undefined,
          };
          elements.push(el);
        } else if (name === "cxnSp" || geom === "line" || geom === "straightConnector1") {
          elements.push({ type: "line", ...placed, h: 0, stroke: lnColor || "#0f172a", fill: "", strokeWidth: lnPx, dash, arrowStart: hasEnd("headEnd"), arrowEnd: hasEnd("tailEnd") });
        } else if (geom === "ellipse") elements.push({ type: "ellipse", ...placed, fill: fill || "", stroke: lnColor, strokeWidth: lnPx });
        else if (SHAPE_OF_PRESET[geom]) elements.push({ type: "shape", shape: SHAPE_OF_PRESET[geom] as never, ...placed, fill: fill || "", stroke: lnColor, strokeWidth: lnPx });
        else {
          if (geom !== "rect") drop(`a ${geom} shape (drawn as a rectangle)`);
          elements.push({ type: "rect", ...placed, fill: fill || "", stroke: lnColor, strokeWidth: lnPx });
        }
      } else if (name === "pic") drop("a picture");
      else if (name === "graphicFrame") {
        const tbl = node.getElementsByTagNameNS(A, "tbl")[0];
        const t = tbl ? readTable(tbl, drop) : null;
        const xf = first(node, P, "xfrm"), off = first(xf, A, "off"), ext = first(xf, A, "ext");
        if (t && off && ext) elements.push({ type: "table", table: t.table, fontSize: t.fontSize, x: Number(off.getAttribute("x")) * sx, y: Number(off.getAttribute("y")) * sy, w: (t.emuW || Number(ext.getAttribute("cx"))) * sx, h: (t.emuH || Number(ext.getAttribute("cy"))) * sy });
        else drop(tbl ? "a table without a position" : "a chart or diagram");
      }
      else if (name === "grpSp") drop("a group of shapes");
    }

    let notes = "";
    for (const r of (await rels(part)).values()) {
      if (!r.type.endsWith("/notesSlide")) continue;
      const nd = await xml(r.target);
      const parts: string[] = [];
      nd?.querySelectorAll("sp").forEach((sp) => {
        const ph = sp.getElementsByTagNameNS(P, "ph")[0];
        if (ph?.getAttribute("type") === "body") parts.push([...sp.getElementsByTagNameNS(A, "p")].map((p) => [...p.getElementsByTagNameNS(A, "t")].map((t) => t.textContent).join("")).join("\n"));
      });
      notes = parts.join("\n").trim();
    }
    slides.push({ bg: bg || "#ffffff", notes, elements });
  }
  if (slides.length === 0) throw new Error("That presentation has no slides.");
  return { content: { slides }, dropped: [...dropped].map(([w, n]) => `${n} × ${w}`) };
}
