import { describe, expect, it } from "vitest";
import { LAYOUTS, placeholders } from "./slide-layouts";
import { SLIDE_H, SLIDE_W } from "./slides";

const overlaps = (a: { x?: number; y?: number; w?: number; h?: number }, b: typeof a) =>
  a.x! < b.x! + b.w! && b.x! < a.x! + a.w! && a.y! < b.y! + b.h! && b.y! < a.y! + a.h!;

describe("slide layouts", () => {
  it("lists the six layouts in order", () => {
    expect(LAYOUTS).toEqual([
      { id: "title", name: "Title" }, { id: "title-content", name: "Title and content" }, { id: "two-columns", name: "Two columns" },
      { id: "section", name: "Section header" }, { id: "title-only", name: "Title only" }, { id: "blank", name: "Blank" },
    ]);
  });

  it("gives each layout its placeholders", () => {
    const roles = (id: string) => placeholders(id).map((e) => e.role);
    expect(roles("title")).toEqual(["title", "subtitle"]);
    expect(roles("title-content")).toEqual(["title", "body"]);
    expect(roles("two-columns")).toEqual(["title", "body", "body"]);
    expect(roles("section")).toEqual(["title", "subtitle"]);
    expect(roles("title-only")).toEqual(["title"]);
    expect(placeholders("blank")).toEqual([]);
    expect(placeholders("nope")).toEqual([]);
  });

  it("makes empty, themed text boxes inside the slide, titles larger than bodies", () => {
    for (const { id } of LAYOUTS) {
      const els = placeholders(id);
      for (const e of els) {
        expect(e).toMatchObject({ type: "text", text: "", color: "theme:text", font: "" });
        expect(e.x).toBeGreaterThanOrEqual(0); expect(e.y).toBeGreaterThanOrEqual(0);
        expect(e.x! + e.w!).toBeLessThanOrEqual(SLIDE_W); expect(e.y! + e.h!).toBeLessThanOrEqual(SLIDE_H);
      }
      const title = els.find((e) => e.role === "title");
      for (const e of els.filter((x) => x.role !== "title")) expect(title!.fontSize!).toBeGreaterThan(e.fontSize!);
    }
    const [, left, right] = placeholders("two-columns");
    expect(overlaps(left, right)).toBe(false);
    expect(left.x!).toBeLessThan(right.x!);
  });
});
