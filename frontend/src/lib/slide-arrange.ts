import { SLIDE_H, SLIDE_W, type SlideElement } from "./slides";

export interface Rect { x: number; y: number; w: number; h: number }
export type AlignMode = "left" | "center" | "right" | "top" | "middle" | "bottom";
export interface Guide { axis: "x" | "y"; at: number }

export function boundsOf(rects: Rect[]): Rect | null {
  if (rects.length === 0) return null;
  const x = Math.min(...rects.map((r) => r.x)), y = Math.min(...rects.map((r) => r.y));
  return { x, y, w: Math.max(...rects.map((r) => r.x + r.w)) - x, h: Math.max(...rects.map((r) => r.y + r.h)) - y };
}

/** The ids plus every member of each group they belong to. A group with one member counts as ungrouped; unknown ids are dropped. */
export function expandGroups(all: SlideElement[], ids: string[]): string[] {
  const byGroup = new Map<string, string[]>();
  for (const e of all) if (e.groupId) byGroup.set(e.groupId, [...(byGroup.get(e.groupId) ?? []), e.id]);
  const known = new Map(all.map((e) => [e.id, e]));
  const out = new Set<string>();
  for (const id of ids) {
    const e = known.get(id);
    if (!e) continue;
    out.add(id);
    const members = e.groupId ? byGroup.get(e.groupId) ?? [] : [];
    if (members.length > 1) members.forEach((m) => out.add(m));
  }
  return [...out];
}

export function alignRects(rects: Rect[], mode: AlignMode, to: "selection" | "slide"): Rect[] {
  const box = to === "slide" ? { x: 0, y: 0, w: SLIDE_W, h: SLIDE_H } : boundsOf(rects);
  if (!box) return [];
  return rects.map((r) => {
    switch (mode) {
      case "left": return { ...r, x: box.x };
      case "center": return { ...r, x: box.x + (box.w - r.w) / 2 };
      case "right": return { ...r, x: box.x + box.w - r.w };
      case "top": return { ...r, y: box.y };
      case "middle": return { ...r, y: box.y + (box.h - r.h) / 2 };
      default: return { ...r, y: box.y + box.h - r.h };
    }
  });
}

/** Equal gaps between neighbours with the outer two fixed; fewer than three are returned unchanged. */
export function distributeRects(rects: Rect[], axis: "horizontal" | "vertical"): Rect[] {
  if (rects.length < 3) return rects;
  const pos = axis === "horizontal" ? "x" : "y", size = axis === "horizontal" ? "w" : "h";
  const order = rects.map((_, i) => i).sort((a, b) => rects[a][pos] - rects[b][pos]);
  const first = rects[order[0]], last = rects[order[order.length - 1]];
  const span = last[pos] + last[size] - first[pos];
  const gap = (span - order.reduce((n, i) => n + rects[i][size], 0)) / (order.length - 1);
  const out = rects.map((r) => ({ ...r }));
  let at = first[pos];
  for (const i of order) { out[i][pos] = at; at += rects[i][size] + gap; }
  return out;
}

/**
 * Nudge `moving` onto the nearest slide edge or centre line, or edge/centre of another rect, within
 * `threshold` per axis. Rotated elements are treated as their unrotated box (PowerPoint snaps to the rotated outline).
 */
export function snapRect(moving: Rect, others: Rect[], threshold: number): { dx: number; dy: number; guides: Guide[] } {
  const xs = [0, SLIDE_W / 2, SLIDE_W, ...others.flatMap((o) => [o.x, o.x + o.w / 2, o.x + o.w])];
  const ys = [0, SLIDE_H / 2, SLIDE_H, ...others.flatMap((o) => [o.y, o.y + o.h / 2, o.y + o.h])];
  const axis = (lines: number[], cands: number[], kind: "x" | "y") => {
    let best: number | null = null;
    for (const l of lines) for (const c of cands) if (Math.abs(c - l) <= threshold && (best === null || Math.abs(c - l) < Math.abs(best))) best = c - l;
    if (best === null) return { d: 0, guides: [] as Guide[] };
    const at = new Set(cands.filter((c) => lines.some((l) => Math.abs(l + best! - c) < 0.01)));
    return { d: best, guides: [...at].map((a) => ({ axis: kind, at: a })) };
  };
  const x = axis([moving.x, moving.x + moving.w / 2, moving.x + moving.w], xs, "x");
  const y = axis([moving.y, moving.y + moving.h / 2, moving.y + moving.h], ys, "y");
  return { dx: x.d, dy: y.d, guides: [...x.guides, ...y.guides] };
}

/** Each rect keeps its relative place and size inside the new bounds; a zero-size axis scales by 1. */
export function scaleRects(rects: Rect[], from: Rect, to: Rect): Rect[] {
  const sx = from.w ? to.w / from.w : 1, sy = from.h ? to.h / from.h : 1;
  return rects.map((r) => ({ x: to.x + (r.x - from.x) * sx, y: to.y + (r.y - from.y) * sy, w: r.w * sx, h: r.h * sy }));
}
