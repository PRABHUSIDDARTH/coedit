import { useState } from "react";
import MarkScene from "./MarkScene";
import { MARK_SVG } from "./markGeometry";

/** Outline-only version of the supplied paths, for the overlay proof. */
const OUTLINE = MARK_SVG.replace(/fill="url\(#a[LR]\)"/g, 'fill="none"')
  .replace(/stroke="#808080"/g, 'stroke="#ff5a1f"')
  .replace(/stroke-width="3"/g, 'stroke-width="1"')
  .replace(/stroke-opacity="0.6"/g, 'stroke-opacity="1"');

export default function RenderPage({ kind }: { kind: string }) {
  const [ready, setReady] = useState(false);
  if (kind === "mark") {
    // Truly transparent export: drop the site background for this tooling page only.
    document.documentElement.style.background = "transparent";
    document.body.style.background = "transparent";
    const size = Number(new URLSearchParams(location.search).get("size") || 640);
    return (
      <div id="render-target" data-ready={ready} style={{ width: size, height: size, background: "transparent" }}>
        <MarkScene mode="render" onReady={() => setReady(true)} />
      </div>
    );
  }
  // compare: SVG | orthographic 3D front view | overlay of SVG outline on the 3D view
  const S = 512;
  const svgUrl = `data:image/svg+xml;utf8,${encodeURIComponent(MARK_SVG)}`;
  const outlineUrl = `data:image/svg+xml;utf8,${encodeURIComponent(OUTLINE)}`;
  return (
    <div id="render-target" data-ready={ready} className="cmp">
      <figure>
        <img src={svgUrl} width={S} height={S} alt="Supplied SVG" />
        <figcaption className="mono">coedit-symbol.svg (supplied)</figcaption>
      </figure>
      <figure>
        <div style={{ width: S, height: S }}>
          <MarkScene mode="ortho" onReady={() => setReady(true)} />
        </div>
        <figcaption className="mono">R3F ExtrudeGeometry · orthographic front view</figcaption>
      </figure>
      <figure>
        <div style={{ width: S, height: S, position: "relative" }}>
          <MarkScene mode="ortho" />
          <img src={outlineUrl} width={S} height={S} alt="" style={{ position: "absolute", inset: 0 }} />
        </div>
        <figcaption className="mono">overlay · SVG outline (orange) on 3D silhouette</figcaption>
      </figure>
    </div>
  );
}
