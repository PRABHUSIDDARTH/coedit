import { describe, expect, it } from "vitest";
import { cropEdge, resetCrop } from "./slide-crop";
import { NO_CROP } from "./slide-table";

const img = (o: Partial<{ x: number; y: number; w: number; h: number; rot: number; crop: typeof NO_CROP }> = {}) => ({ x: 100, y: 100, w: 200, h: 100, rot: 0, crop: NO_CROP, ...o });
const fullW = (e: ReturnType<typeof img>) => e.w / (1 - e.crop.l - e.crop.r);

describe("cropEdge", () => {
  it("dragging the left edge in crops that part and moves the box edge with it", () => {
    const r = cropEdge(img(), "l", 50);
    expect(r).toMatchObject({ x: 150, w: 150, y: 100, h: 100 });
    expect(r.crop.l).toBeCloseTo(0.25);
  });
  it("dragging it back out restores the picture", () => {
    const once = { ...img(), ...cropEdge(img(), "l", 50) };
    const back = cropEdge(once, "l", -50);
    expect(back).toMatchObject({ x: 100, w: 200 });
    expect(back.crop.l).toBeCloseTo(0);
  });
  it("does not rescale the picture: the full width stays the same", () => {
    const a = img();
    const r = { ...a, ...cropEdge(a, "r", 80) };
    expect(fullW(r)).toBeCloseTo(fullW(a));
    const t = { ...r, ...cropEdge(r, "t", 30) };
    expect(t.h / (1 - t.crop.t - t.crop.b)).toBeCloseTo(100);
  });
  it("stops at the limit and at a minimum box size", () => {
    const r = cropEdge(img({ crop: { l: 0.5, t: 0, r: 0, b: 0 }, w: 100 }), "r", 10_000);
    expect(r.crop.l + r.crop.r).toBeLessThanOrEqual(0.95 + 1e-9);
    expect(r.w).toBeGreaterThanOrEqual(8);
    expect(cropEdge(img({ w: 10 }), "l", 1000).w).toBeGreaterThanOrEqual(8);
  });
  it("cannot uncrop past the full picture", () => {
    expect(cropEdge(img(), "l", -500).crop.l).toBe(0);
  });
  it("moves along the element's own axis when it is rotated", () => {
    const a = img({ rot: 90 });
    const r = cropEdge(a, "l", 40);
    const centre = (e: { x: number; y: number; w: number; h: number }) => [e.x + e.w / 2, e.y + e.h / 2];
    expect(centre(r)[0]).toBeCloseTo(centre(a)[0]);
    expect(centre(r)[1]).toBeCloseTo(centre(a)[1] + 20);
    expect(r.w).toBeCloseTo(160);
  });
  it("ignores a distance that is not a number", () => {
    expect(cropEdge(img(), "l", Number.NaN)).toMatchObject({ x: 100, y: 100, w: 200, h: 100, crop: NO_CROP });
  });
});

describe("resetCrop", () => {
  it("restores the full picture around the visible part", () => {
    const a = img({ x: 150, w: 100, crop: { l: 0.25, t: 0, r: 0.25, b: 0 } });
    const r = resetCrop(a);
    expect(r).toMatchObject({ x: 100, w: 200, h: 100, crop: NO_CROP });
  });
});
