export type ShapeKind = "roundRect" | "triangle" | "diamond" | "rightArrow" | "chevron" | "star" | "speech";

/** Menu order. v1's rectangle and ellipse stay as their own element types. */
export const SHAPES: { id: ShapeKind; name: string }[] = [
  { id: "roundRect", name: "Rounded rectangle" },
  { id: "triangle", name: "Triangle" },
  { id: "diamond", name: "Diamond" },
  { id: "rightArrow", name: "Right arrow" },
  { id: "chevron", name: "Chevron" },
  { id: "star", name: "Star" },
  { id: "speech", name: "Speech bubble" },
];

const IDS = new Set<string>(SHAPES.map((s) => s.id));
export function isShapeKind(v: unknown): v is ShapeKind {
  return typeof v === "string" && IDS.has(v);
}

const POINTS: Record<Exclude<ShapeKind, "roundRect">, string> = {
  triangle: "50,0 100,100 0,100",
  diamond: "50,0 100,50 50,100 0,50",
  rightArrow: "0,30 60,30 60,0 100,50 60,100 60,70 0,70",
  chevron: "0,0 65,0 100,50 65,100 0,100 35,50",
  star: "50,0 61,35 98,35 68,57 79,91 50,70 21,91 32,57 2,35 39,35",
  speech: "0,0 100,0 100,75 40,75 15,100 20,75 0,75",
};

/** SVG `points` in a 0..100 box; null for roundRect, which is drawn with border-radius. */
export function shapePoints(kind: ShapeKind): string | null {
  return kind === "roundRect" ? null : POINTS[kind];
}
