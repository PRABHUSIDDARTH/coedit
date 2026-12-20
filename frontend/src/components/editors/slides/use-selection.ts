import { useCallback, useMemo, useState } from "react";
import { expandGroups, type Rect } from "@/lib/slide-arrange";
import type { SlideElement } from "@/lib/slides";

/** Ids of the elements whose box touches the marquee (a thin line counts with a 20 px hit height). */
export function elementsInRect(elements: SlideElement[], rect: Rect): string[] {
  return elements.filter((e) => {
    const h = e.type === "line" ? Math.max(e.h, 20) : e.h, y = e.type === "line" ? e.y - (h - e.h) / 2 : e.y;
    return e.x <= rect.x + rect.w && e.x + e.w >= rect.x && y <= rect.y + rect.h && y + h >= rect.y;
  }).map((e) => e.id);
}

/**
 * The selection of the slide on stage. `ids` is derived on every render: group-expanded, only elements that still exist
 * (a peer may have deleted or regrouped them), in stacking order, and empty when the slide changes.
 */
export function useSelection(elements: SlideElement[], slideId: string | undefined) {
  const [raw, setRaw] = useState<{ slideId?: string; ids: string[] }>({ ids: [] });
  const ids = useMemo(() => {
    if (raw.slideId !== slideId) return [];
    const keep = new Set(expandGroups(elements, raw.ids));
    return elements.filter((e) => keep.has(e.id)).map((e) => e.id);
  }, [elements, raw, slideId]);

  const set = useCallback((next: string[]) => setRaw({ slideId, ids: next }), [slideId]);
  const clear = useCallback(() => setRaw((r) => (r.ids.length ? { slideId, ids: [] } : r)), [slideId]);
  const toggle = useCallback((id: string) => {
    const group = expandGroups(elements, [id]);
    const has = group.every((g) => ids.includes(g));
    setRaw({ slideId, ids: has ? ids.filter((i) => !group.includes(i)) : [...new Set([...ids, ...group])] });
  }, [elements, ids, slideId]);
  return { ids, set, toggle, clear };
}
