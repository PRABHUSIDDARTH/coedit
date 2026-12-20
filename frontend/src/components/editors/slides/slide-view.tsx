import type { CSSProperties } from "react";
import { resolveColor, resolveFont, type SlideTheme } from "@/lib/slide-themes";
import { SLIDE_H, SLIDE_W, type SlideElement, type SlideSnapshot } from "@/lib/slides";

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
  if (e.type === "line") return { ...base, borderTop: `4px solid ${stroke || "#0f172a"}` };
  const box: CSSProperties = { ...base, background: resolveColor(e.fill, theme) || "transparent", border: stroke ? `3px solid ${stroke}` : undefined };
  if (e.type === "ellipse") box.borderRadius = "50%";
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
    return (
      <div style={{ ...style, display: "flex", alignItems: "flex-start", justifyContent: JUSTIFY[e.align], ...textStyle(e, theme), whiteSpace: "pre-wrap", overflowWrap: "anywhere", overflow: "hidden" }}>
        {prompt ? <span style={{ width: "100%", color: theme.colors.muted }}>{prompt}</span> : <span style={{ width: "100%" }}>{e.text}</span>}
      </div>
    );
  }
  if (e.type === "image") {
    // eslint-disable-next-line @next/next/no-img-element
    return <img alt="" src={e.blobId && imageUrl ? imageUrl(e.blobId) : undefined} draggable={false} style={{ ...style, objectFit: "contain" }} />;
  }
  return <div style={style} />;
}

/** One slide drawn at design size; the caller scales it. Used by the stage, the sorter thumbnails and present mode. */
export function SlideView({ slide, theme, scale, imageUrl, prompts = false, children }: { slide: SlideSnapshot; theme: SlideTheme; scale: number; imageUrl?: (blobId: string) => string; prompts?: boolean; children?: React.ReactNode }) {
  return (
    <div style={{ width: SLIDE_W * scale, height: SLIDE_H * scale, position: "relative", overflow: "hidden", background: resolveColor(slide.bg, theme) }}>
      <div style={{ width: SLIDE_W, height: SLIDE_H, position: "absolute", left: 0, top: 0, transform: `scale(${scale})`, transformOrigin: "top left" }}>
        {slide.elements.map((e) => <ElementView key={e.id} e={e} theme={theme} imageUrl={imageUrl} prompts={prompts} />)}
        {children}
      </div>
    </div>
  );
}
