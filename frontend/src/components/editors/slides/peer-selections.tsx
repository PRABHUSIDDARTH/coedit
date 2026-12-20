import { seatColor } from "@/lib/seats";
import type { Peer } from "@/lib/collab/awareness";
import type { SlideElement } from "@/lib/slides";

/** Outlines, in each person's seat colour, the elements other people have selected on this slide. Slide coordinates; `scale` keeps lines thin. */
export function PeerSelections({ peers, slideId, elements, scale }: { peers: Peer[]; slideId: string; elements: SlideElement[]; scale: number }) {
  const byId = new Map(elements.map((e) => [e.id, e]));
  return (
    <>
      {peers.flatMap((p) => (p.slideSel?.slideId === slideId ? p.slideSel.ids : []).flatMap((id) => {
        const e = byId.get(id);
        if (!e) return [];
        return [(
          <div key={`${p.id}:${id}`} data-peer-selection={p.id} style={{ position: "absolute", left: e.x, top: e.y, width: e.w, height: e.h, outline: `${2 / scale}px solid ${seatColor(p.seat)}`, pointerEvents: "none", transform: e.rot ? `rotate(${e.rot}deg)` : undefined }}>
            <span style={{ position: "absolute", left: 0, top: -14 / scale, fontSize: 11 / scale, lineHeight: 1.2, padding: `0 ${3 / scale}px`, background: seatColor(p.seat), color: "var(--on-fill)", whiteSpace: "nowrap" }}>{p.name}</span>
          </div>
        )];
      }))}
    </>
  );
}
