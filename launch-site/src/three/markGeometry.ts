import { ExtrudeGeometry, Shape, type BufferGeometry, type Vector2 } from "three";
import { SVGLoader } from "three/examples/jsm/loaders/SVGLoader.js";

/**
 * The exact supplied coedit-symbol.svg (viewBox 256x256). Gradients and strokes are 2D
 * shading and are ignored: only the two path outlines are used.
 *  - "(" : ring segment, outer r=102, inner r=62 (40 thick), r=20 end caps, centred (128,116)
 *  - ")" : same shape mirrored, shifted down 24 units, centred (128,140)
 */
export const MARK_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><defs><linearGradient id="aL" gradientUnits="userSpaceOnUse" x1="0" y1="24" x2="0" y2="208"><stop offset="0" stop-color="#E6E6E6"/><stop offset="1" stop-color="#1A1A1A"/></linearGradient><linearGradient id="aR" gradientUnits="userSpaceOnUse" x1="0" y1="48" x2="0" y2="232"><stop offset="0" stop-color="#1A1A1A"/><stop offset="1" stop-color="#E6E6E6"/></linearGradient></defs><path d="M84.89,208.44 A102,102 0 0 1 84.89,23.56 A20,20 0 0 1 101.8,59.81 A62,62 0 0 0 101.8,172.19 A20,20 0 0 1 84.89,208.44 Z" fill="url(#aL)" stroke="#808080" stroke-opacity="0.6" stroke-width="3" stroke-linejoin="round"/><path d="M171.11,47.56 A102,102 0 0 1 171.11,232.44 A20,20 0 0 1 154.2,196.19 A62,62 0 0 0 154.2,83.81 A20,20 0 0 1 171.11,47.56 Z" fill="url(#aR)" stroke="#808080" stroke-opacity="0.6" stroke-width="3" stroke-linejoin="round"/></svg>`;

/** SVG units -> world units. The 256-unit viewBox becomes 2.56 world units. */
export const UNIT = 0.01;

/**
 * Builds one merged ExtrudeGeometry for both crescents.
 * Bevel uses bevelOffset = -bevelSize so the widest silhouette equals the SVG outline exactly
 * (the front cap is inset, the bevel rolls out to the true contour): thick, soft, tube-like.
 */
export function buildMarkGeometry(): BufferGeometry {
  const data = new SVGLoader().parse(MARK_SVG);
  // Sample each parsed path densely and drop coincident vertices: the closing arc of each path ends
  // on (or within float error of) its start point, which otherwise produces a bevel spike.
  const shapes = data.paths
    .flatMap((p) => SVGLoader.createShapes(p))
    .map((sh) => new Shape(dedupe(sh.getPoints(96))));
  const bevel = 15; // SVG units; crescent body is 40 thick, so the cap face stays 10 wide
  const geo = new ExtrudeGeometry(shapes, {
    depth: 10,
    curveSegments: 1,
    bevelEnabled: true,
    bevelThickness: bevel,
    bevelSize: bevel,
    bevelOffset: -bevel,
    bevelSegments: 16,
  });
  // Pivot on the mark centre (128,128) and flip SVG's downward Y.
  // scale(1,-1,-1) is a 180 deg rotation about X, so triangle winding and normals stay valid.
  geo.translate(-128, -128, 0);
  geo.scale(UNIT, -UNIT, -UNIT);
  geo.computeBoundingBox();
  const bb = geo.boundingBox!;
  geo.translate(0, 0, -(bb.min.z + bb.max.z) / 2);
  geo.computeVertexNormals();
  return geo;
}

function dedupe(pts: Vector2[]): Vector2[] {
  const out: Vector2[] = [];
  for (const p of pts) {
    const last = out[out.length - 1];
    if (!last || last.distanceTo(p) > 0.05) out.push(p);
  }
  while (out.length > 2 && out[0].distanceTo(out[out.length - 1]) <= 0.05) out.pop();
  return out;
}
