import type { CSSProperties } from "react";
import { shapePoints } from "@/lib/slide-shapes";
import { resolveColor, resolveFont, type SlideTheme } from "@/lib/slide-themes";
import { SLIDE_H, SLIDE_W, type SlideElement, type SlideSnapshot } from "@/lib/slides";

import { ChartView } from "@/components/chart/chart-view";
import { RichText } from "./rich-text";
import { TableView } from "./table-view";

const JUSTIFY = { left: "flex-start", center: "center", right: "flex-end" } as const;

/** What an empty placeholder says on the editing stage (never in thumbnails, Present or exports). */
export const PROMPT = { title: "Click to add title", subtitle: "Click to add subtitle", body: "Click to add text" } as const;

/** Rotation and opacity, only when set, so a v1 element's style is unchanged. */
function transformStyle(e: SlideElement): CSSProperties {
  const s: CSSProperties = {};
  if (e.rot) { s.transform = `rotate(${e.rot}deg)`; s.transformOrigin = "center"; }
  if (e.opacity < 1) s.opacity = e.opacity;
  return s;
}

export function elementStyle(e: SlideElement, theme: SlideTheme): CSSProperties {
  const base: CSSProperties = { position: "absolute", left: e.x, top: e.y, width: e.w, height: e.type === "line" ? 0 : e.h, boxSizing: "border-box", ...transformStyle(e) };
  const stroke = resolveColor(e.stroke, theme);
  if (e.type === "line") return { ...base, borderTop: `${e.strokeWidth || 4}px ${e.dash ? "dashed" : "solid"} ${stroke || "#0f172a"}` };
  const box: CSSProperties = { ...base, background: resolveColor(e.fill, theme) || "transparent", border: stroke ? `${e.strokeWidth || 3}px solid ${stroke}` : undefined };
  if (e.type === "ellipse") box.borderRadius = "50%";
  if (e.type === "shape" && e.shape === "roundRect") box.borderRadius = 24;
  return box;
}

/** The text box's typography, shared with the editing textarea so both look the same. */
export function textStyle(e: SlideElement, theme: SlideTheme): CSSProperties {
  return {
    color: resolveColor(e.color, theme), fontSize: e.fontSize, fontWeight: e.bold ? 700 : 400, fontStyle: e.italic ? "italic" : "normal",
    textAlign: e.align, lineHeight: 1.2, fontFamily: resolveFont(e.font, theme, e.role).css,
  };
}

export function ElementView({ e, theme, imageUrl, prompts = false }: { e: SlideElement; theme: SlideTheme; imageUrl?: (blobId: string) => string; prompts?: boolean }) {
  const style = elementStyle(e, theme);
  if (e.type === "text") {
    const prompt = prompts && e.role && !e.text ? PROMPT[e.role] : null;
    if (e.rich && !prompt) {
      return <div style={{ ...style, ...textStyle(e, theme), whiteSpace: "pre-wrap", overflowWrap: "anywhere", overflow: "hidden" }}><RichText doc={e.rich} theme={theme} /></div>;
    }
    return (
      <div style={{ ...style, display: "flex", alignItems: "flex-start", justifyContent: JUSTIFY[e.align], ...textStyle(e, theme), whiteSpace: "pre-wrap", overflowWrap: "anywhere", overflow: "hidden" }}>
        {prompt ? <span style={{ width: "100%", color: theme.colors.muted }}>{prompt}</span> : <span style={{ width: "100%" }}>{e.text}</span>}
      </div>
    );
  }
  if (e.type === "chart") {
    if (!e.chart) return <div style={style} />;
    const { text, muted } = theme.colors;
    return <div style={style}><ChartView spec={e.chart} width={e.w} height={e.h} colors={{ text, muted, grid: /^#[0-9a-f]{6}$/i.test(muted) ? `${muted}55` : muted }} /></div>;
  }
  if (e.type === "table") {
    if (!e.table) return <div style={style} />;
    return <TableView table={e.table} theme={theme} w={e.w} h={e.h} color={e.color} fontSize={e.fontSize} style={style} />;
  }
  if (e.type === "image") {
    const src = e.blobId && imageUrl ? imageUrl(e.blobId) : undefined;
    const { l, t, r, b } = e.crop;
    if (!(l || t || r || b)) {
      // eslint-disable-next-line @next/next/no-img-element
      return <img alt="" src={src} draggable={false} style={{ ...style, objectFit: "contain" }} />;
    }
    // The box is the visible part: draw the whole picture larger and shift it so only the cropped region shows.
    const fullW = e.w / Math.max(0.05, 1 - l - r), fullH = e.h / Math.max(0.05, 1 - t - b);
    return (
      <div style={{ ...style, overflow: "hidden" }}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img alt="" src={src} draggable={false} style={{ position: "absolute", width: fullW, height: fullH, left: -l * fullW, top: -t * fullH, objectFit: "fill", maxWidth: "none" }} />
      </div>
    );
  }
  if (e.type === "shape" && e.shape && e.shape !== "roundRect") {
    const stroke = resolveColor(e.stroke, theme);
    const { background: _b, border: _o, ...frame } = style; void _b; void _o;
    return (
      <svg data-shape={e.shape} viewBox="0 0 100 100" preserveAspectRatio="none" style={{ ...frame, overflow: "visible" }}>
        <polygon points={shapePoints(e.shape) ?? ""} fill={resolveColor(e.fill, theme) || "none"} stroke={stroke || "none"} strokeWidth={e.strokeWidth || 3} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
      </svg>
    );
  }
  if (e.type === "line" && (e.arrowStart || e.arrowEnd)) {
    const t = e.strokeWidth || 4, head = Math.max(8, t * 3), color = resolveColor(e.stroke, theme) || "#0f172a";
    const tri = (end: boolean): CSSProperties => ({
      position: "absolute", top: -t / 2 - head, width: 0, height: 0, borderTop: `${head}px solid transparent`, borderBottom: `${head}px solid transparent`,
      ...(end ? { right: 0, borderLeft: `${head * 1.6}px solid ${color}` } : { left: 0, borderRight: `${head * 1.6}px solid ${color}` }),
    });
    return <div style={style}>{e.arrowStart && <div data-arrow="start" style={tri(false)} />}{e.arrowEnd && <div data-arrow="end" style={tri(true)} />}</div>;
  }
  return <div style={style} />;
}

/** One slide drawn at design size; the caller scales it. Used by the stage, the sorter thumbnails and present mode. */
/**
 * `hidden` leaves elements out (Present: animations that have not played yet). `elementRef` wraps each element in a full-slide, inert
 * box that it reports, so Present can animate one element; without it the markup is unchanged.
 */
export function SlideView({ slide, theme, scale, imageUrl, prompts = false, hidden, elementRef, children }: { slide: SlideSnapshot; theme: SlideTheme; scale: number; imageUrl?: (blobId: string) => string; prompts?: boolean; hidden?: ReadonlySet<string>; elementRef?: (id: string, node: HTMLElement | null) => void; children?: React.ReactNode }) {
  return (
    <div style={{ width: SLIDE_W * scale, height: SLIDE_H * scale, position: "relative", overflow: "hidden", background: resolveColor(slide.bg, theme) }}>
      <div style={{ width: SLIDE_W, height: SLIDE_H, position: "absolute", left: 0, top: 0, transform: `scale(${scale})`, transformOrigin: "top left" }}>
        {slide.elements.map((e) => {
          if (hidden?.has(e.id)) return null;
          const view = <ElementView key={e.id} e={e} theme={theme} imageUrl={imageUrl} prompts={prompts} />;
          return elementRef
            ? <div key={e.id} data-present-element={e.id} ref={(n) => elementRef(e.id, n)} style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>{view}</div>
            : view;
        })}
        {children}
      </div>
    </div>
  );
}
