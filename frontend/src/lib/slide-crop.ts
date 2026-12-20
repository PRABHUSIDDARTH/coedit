import { CROP_MAX, NO_CROP, cleanCrop, type Crop } from "./slide-table";

export type CropEdge = "l" | "t" | "r" | "b";
export interface CropBox { x: number; y: number; w: number; h: number; rot: number; crop: Crop }
const MIN_SIDE = 8;

/** Move the box centre by (sx, sy) given in the element's own axes, rotated into slide coordinates. */
function shifted(e: CropBox, w: number, h: number, sx: number, sy: number): { x: number; y: number } {
  const a = (e.rot * Math.PI) / 180, cos = Math.cos(a), sin = Math.sin(a);
  const cx = e.x + e.w / 2 + sx * cos - sy * sin, cy = e.y + e.h / 2 + sx * sin + sy * cos;
  return { x: cx - w / 2, y: cy - h / 2 };
}

/**
 * Drag one crop edge by `d` slide px along its own axis (positive moves the edge inward, negative uncrops). The box is the visible part, so
 * its edge moves by the same distance and the picture keeps its size. Clamped to the crop limits and a minimum box size; a non-number does nothing.
 */
export function cropEdge(e: CropBox, edge: CropEdge, d: number): CropBox {
  const crop = cleanCrop(e.crop);
  if (!Number.isFinite(d)) return { ...e, crop };
  const horizontal = edge === "l" || edge === "r";
  const size = horizontal ? e.w : e.h;
  const other = horizontal ? (edge === "l" ? crop.r : crop.l) : (edge === "t" ? crop.b : crop.t);
  const mine = crop[edge];
  const full = size / Math.max(1e-6, 1 - mine - other);
  const most = Math.min(CROP_MAX - other, 1 - MIN_SIDE / full - other); // largest value this side may take
  const next = Math.min(Math.max(0, mine + d / full), Math.max(mine, most)); // never forced inward by the minimum, only stopped
  const moved = (next - mine) * full; // the real inward distance
  const w = horizontal ? e.w - moved : e.w, h = horizontal ? e.h : e.h - moved;
  const sign = edge === "l" || edge === "t" ? 1 : -1;
  const at = horizontal ? shifted(e, w, h, (sign * moved) / 2, 0) : shifted(e, w, h, 0, (sign * moved) / 2);
  return { ...e, ...at, w, h, crop: { ...crop, [edge]: next } };
}

/** Show the whole picture again, growing the box around the part that was visible. */
export function resetCrop(e: CropBox): CropBox {
  const { l, t, r, b } = cleanCrop(e.crop);
  const w = e.w / Math.max(1e-6, 1 - l - r), h = e.h / Math.max(1e-6, 1 - t - b);
  return { ...e, ...shifted(e, w, h, ((r - l) * w) / 2, ((b - t) * h) / 2), w, h, crop: { ...NO_CROP } };
}
