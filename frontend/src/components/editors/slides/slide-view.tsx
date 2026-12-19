import type { CSSProperties } from "react";
import { SLIDE_H, SLIDE_W, type SlideElement, type SlideSnapshot } from "@/lib/slides";

const JUSTIFY = { left: "flex-start", center: "center", right: "flex-end" } as const;

export function elementStyle(e: SlideElement): CSSProperties {
  const base: CSSProperties = { position: "absolute", left: e.x, top: e.y, width: e.w, height: e.type === "line" ? 0 : e.h, boxSizing: "border-box" };
  if (e.type === "line") return { ...base, borderTop: `4px solid ${e.stroke || "#0f172a"}` };
  const box: CSSProperties = { ...base, background: e.fill || "transparent", border: e.stroke ? `3px solid ${e.stroke}` : undefined };
  if (e.type === "ellipse") box.borderRadius = "50%";
  return box;
}

export function ElementView({ e, imageUrl }: { e: SlideElement; imageUrl?: (blobId: string) => string }) {
  const style = elementStyle(e);
  if (e.type === "text") {
    return (
      <div style={{ ...style, display: "flex", alignItems: "flex-start", justifyContent: JUSTIFY[e.align], color: e.color, fontSize: e.fontSize, fontWeight: e.bold ? 700 : 400, fontStyle: e.italic ? "italic" : "normal", textAlign: e.align, lineHeight: 1.2, whiteSpace: "pre-wrap", overflowWrap: "anywhere", overflow: "hidden", fontFamily: "Arial, Helvetica, sans-serif" }}>
        <span style={{ width: "100%" }}>{e.text}</span>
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
export function SlideView({ slide, scale, imageUrl, children }: { slide: SlideSnapshot; scale: number; imageUrl?: (blobId: string) => string; children?: React.ReactNode }) {
  return (
    <div style={{ width: SLIDE_W * scale, height: SLIDE_H * scale, position: "relative", overflow: "hidden", background: slide.bg }}>
      <div style={{ width: SLIDE_W, height: SLIDE_H, position: "absolute", left: 0, top: 0, transform: `scale(${scale})`, transformOrigin: "top left" }}>
        {slide.elements.map((e) => <ElementView key={e.id} e={e} imageUrl={imageUrl} />)}
        {children}
      </div>
    </div>
  );
}
