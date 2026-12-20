import { describe, expect, it } from "vitest";
import { isShapeKind, SHAPES, shapePoints } from "./slide-shapes";

describe("slide shapes", () => {
  it("lists the seven shapes in menu order", () => {
    expect(SHAPES.map((s) => s.id)).toEqual(["roundRect", "triangle", "diamond", "rightArrow", "chevron", "star", "speech"]);
  });
  it("draws roundRect with border-radius, every other shape as a polygon inside the 0..100 box", () => {
    expect(shapePoints("roundRect")).toBeNull();
    for (const { id } of SHAPES.filter((s) => s.id !== "roundRect")) {
      const pts = shapePoints(id)!.trim().split(/\s+/).map((p) => p.split(",").map(Number));
      expect(pts.length).toBeGreaterThanOrEqual(3);
      for (const [x, y] of pts) { expect(x).toBeGreaterThanOrEqual(0); expect(x).toBeLessThanOrEqual(100); expect(y).toBeGreaterThanOrEqual(0); expect(y).toBeLessThanOrEqual(100); }
    }
  });
  it("recognises shape kinds", () => {
    expect(isShapeKind("star")).toBe(true);
    expect(isShapeKind("blob")).toBe(false);
    expect(isShapeKind(3)).toBe(false);
  });
});
