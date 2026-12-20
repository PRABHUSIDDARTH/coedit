import { describe, expect, it } from "vitest";
import { alignRects, boundsOf, distributeRects, expandGroups, scaleRects, snapRect, type Rect } from "./slide-arrange";
import { DEFAULTS, SLIDE_H, SLIDE_W, type SlideElement } from "./slides";

const el = (id: string, groupId = ""): SlideElement => ({ ...DEFAULTS, id, type: "rect", text: "", groupId });
const R = (x: number, y: number, w: number, h: number): Rect => ({ x, y, w, h });

describe("boundsOf", () => {
  it("is null for nothing and the union otherwise", () => {
    expect(boundsOf([])).toBeNull();
    expect(boundsOf([R(10, 20, 30, 40), R(100, 0, 10, 10)])).toEqual(R(10, 0, 100, 60));
  });
});

describe("expandGroups", () => {
  const all = [el("a", "g"), el("b", "g"), el("c"), el("d", "solo")];
  it("adds every member of a selected id's group", () => expect(expandGroups(all, ["a"]).sort()).toEqual(["a", "b"]));
  it("treats a one-member group as ungrouped", () => expect(expandGroups(all, ["d"])).toEqual(["d"]));
  it("drops unknown ids", () => expect(expandGroups(all, ["zzz", "c"])).toEqual(["c"]));
});

describe("alignRects", () => {
  const rs = [R(10, 10, 50, 20), R(100, 40, 20, 20), R(200, 5, 40, 80)];
  it("aligns to the selection", () => {
    expect(alignRects(rs, "left", "selection").map((r) => r.x)).toEqual([10, 10, 10]);
    expect(alignRects(rs, "right", "selection").map((r) => r.x)).toEqual([190, 220, 200]);
    expect(alignRects(rs, "center", "selection").map((r) => r.x)).toEqual([100, 115, 105]);
    expect(alignRects(rs, "top", "selection").map((r) => r.y)).toEqual([5, 5, 5]);
    expect(alignRects(rs, "bottom", "selection").map((r) => r.y)).toEqual([65, 65, 5]);
    expect(alignRects(rs, "middle", "selection").map((r) => r.y)).toEqual([35, 35, 5]);
  });
  it("aligns to the slide", () => {
    expect(alignRects(rs, "center", "slide").map((r) => r.x)).toEqual([SLIDE_W / 2 - 25, SLIDE_W / 2 - 10, SLIDE_W / 2 - 20]);
    expect(alignRects(rs, "bottom", "slide").map((r) => r.y)).toEqual([SLIDE_H - 20, SLIDE_H - 20, SLIDE_H - 80]);
  });
  it("leaves a lone element alone relative to the selection, and never changes the other axis or size", () => {
    expect(alignRects([R(33, 44, 5, 6)], "left", "selection")).toEqual([R(33, 44, 5, 6)]);
    expect(alignRects(rs, "left", "selection").map((r) => [r.y, r.w, r.h])).toEqual(rs.map((r) => [r.y, r.w, r.h]));
    expect(alignRects([], "left", "slide")).toEqual([]);
  });
});

describe("distributeRects", () => {
  it("equalises the gaps and keeps the outer two", () => {
    const out = distributeRects([R(0, 0, 10, 10), R(15, 0, 10, 10), R(20, 0, 10, 10), R(90, 0, 10, 10)], "horizontal");
    expect(out.map((r) => r.x)).toEqual([0, 30, 60, 90]);
  });
  it("keeps order when the input is not sorted", () => {
    const out = distributeRects([R(90, 0, 10, 10), R(0, 0, 10, 10), R(20, 0, 10, 10)], "horizontal");
    expect(out.map((r) => r.x)).toEqual([90, 0, 45]);
  });
  it("returns fewer than three unchanged and never produces NaN for identical rects", () => {
    const two = [R(0, 0, 10, 10), R(50, 0, 10, 10)];
    expect(distributeRects(two, "vertical")).toEqual(two);
    const same = [R(5, 5, 10, 10), R(5, 5, 10, 10), R(5, 5, 10, 10)];
    for (const r of distributeRects(same, "horizontal")) expect(Number.isFinite(r.x)).toBe(true);
  });
  it("distributes vertically", () => {
    const out = distributeRects([R(0, 0, 10, 10), R(0, 5, 10, 10), R(0, 100, 10, 10)], "vertical");
    expect(out.map((r) => r.y)).toEqual([0, 50, 100]);
  });
});

describe("snapRect", () => {
  it("snaps the left edge to the slide edge", () => {
    const s = snapRect(R(4, 300, 50, 50), [], 6);
    expect(s.dx).toBe(-4);
    expect(s.guides).toContainEqual({ axis: "x", at: 0 });
  });
  it("snaps a centre to another element's centre", () => {
    const s = snapRect(R(203, 500, 100, 20), [R(200, 100, 100, 20)], 6);
    expect(s.dx).toBe(-3);
    expect(s.guides).toContainEqual({ axis: "x", at: 250 });
  });
  it("does nothing beyond the threshold", () => {
    const s = snapRect(R(7, 107, 50, 50), [], 6);
    expect(s).toEqual({ dx: 0, dy: 0, guides: [] });
  });
  it("snaps both axes at once", () => {
    const s = snapRect(R(3, 2, 50, 50), [], 6);
    expect([s.dx, s.dy]).toEqual([-3, -2]);
    expect(s.guides).toHaveLength(2);
  });
});

describe("scaleRects", () => {
  it("scales offsets and sizes with the bounds", () => {
    const out = scaleRects([R(10, 10, 10, 10), R(30, 10, 10, 10)], R(10, 10, 30, 10), R(10, 10, 60, 20));
    expect(out).toEqual([R(10, 10, 20, 20), R(50, 10, 20, 20)]);
  });
  it("scales by 1 on a zero-size axis instead of producing NaN", () => {
    const out = scaleRects([R(10, 10, 0, 10)], R(10, 10, 0, 10), R(20, 20, 50, 30));
    for (const v of Object.values(out[0])) expect(Number.isFinite(v)).toBe(true);
  });
});
