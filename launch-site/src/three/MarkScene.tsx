import { useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Environment, Lightformer, MeshTransmissionMaterial, OrthographicCamera } from "@react-three/drei";
import { CanvasTexture, MathUtils, SRGBColorSpace, type Group } from "three";
import { buildMarkGeometry } from "./markGeometry";

export type MarkMode = "hero" | "full" | "render" | "ortho";

type Props = {
  mode: MarkMode;
  /** When false the render loop is stopped (offscreen). */
  active?: boolean;
  onReady?: () => void;
  /** Element that receives drag input in "full" mode. */
  dragTarget?: React.RefObject<HTMLElement | null>;
};

const DEG = Math.PI / 180;

export default function MarkScene({ mode, active = true, onReady, dragTarget }: Props) {
  const transparent = mode === "render" || mode === "ortho";
  return (
    <Canvas
      className="mark-canvas"
      // Measure layout size, not the on-screen box: the hero exit scales this canvas, and measuring
      // the scaled box made it shrink inside its panel and show a doubled frame.
      resize={{ offsetSize: true }}
      frameloop={active ? "always" : "never"}
      dpr={[1, 2]}
      gl={{ antialias: true, alpha: transparent, powerPreference: "high-performance", preserveDrawingBuffer: transparent }}
      camera={{ position: [0, 0, mode === "render" ? 5.2 : 7], fov: 30 }}
      aria-hidden="true"
    >
      {mode === "ortho" ? <OrthographicCamera makeDefault position={[0, 0, 10]} zoom={200} /> : null}
      <Studio />
      {mode === "render" ? null : <Backdrop compact={mode === "hero"} />}
      <Rig mode={mode} dragTarget={dragTarget}>
        <GlassMark mode={mode} />
      </Rig>
      <ReadySignal onReady={onReady} />
    </Canvas>
  );
}

/** Local studio: two long soft white strips (above + side), a faint warm fill, ONE thin orange rim. */
function Studio() {
  return (
    <Environment resolution={256} background={false} frames={1}>
      <color attach="background" args={["#0c0c0f"]} />
      <Lightformer form="rect" intensity={6} color="#ffffff" position={[0, 4.5, 1]} rotation-x={Math.PI / 2} scale={[12, 1.2, 1]} />
      <Lightformer form="rect" intensity={3} color="#ffffff" position={[0, 3.2, -3]} rotation-x={Math.PI / 2.6} scale={[10, 0.5, 1]} />
      <Lightformer form="rect" intensity={4.5} color="#ffffff" position={[5, 1.5, 1]} rotation-y={-Math.PI / 2} scale={[10, 0.9, 1]} />
      <Lightformer form="rect" intensity={0.6} color="#ffd8b0" position={[-5, -1, 3]} rotation-y={Math.PI / 2} scale={[6, 6, 1]} />
      <Lightformer form="rect" intensity={3.2} color="#ff5a1f" position={[-3.2, 0.5, -4]} rotation-y={Math.PI / 5} scale={[0.12, 7, 1]} />
    </Environment>
  );
}

function GlassMark({ mode }: { mode: MarkMode }) {
  const geometry = useMemo(() => buildMarkGeometry(), []);
  useEffect(() => () => geometry.dispose(), [geometry]);
  // Export mode has no scene behind the glass: give the transmission a soft studio gradient to bend.
  const bg = useMemo(() => (mode === "render" ? exportBackground() : undefined), [mode]);
  useEffect(() => () => bg?.dispose(), [bg]);
  return (
    <mesh geometry={geometry}>
      <MeshTransmissionMaterial
        transmission={1}
        thickness={0.8}
        roughness={0.05}
        ior={1.45}
        chromaticAberration={0.05}
        anisotropicBlur={0.06}
        distortion={0.05}
        distortionScale={0.3}
        temporalDistortion={0}
        clearcoat={1}
        clearcoatRoughness={0.04}
        attenuationDistance={3}
        attenuationColor="#ffffff"
        color="#ffffff"
        samples={mode === "full" ? 8 : 6}
        resolution={mode === "hero" ? 512 : 1024}
        backside={mode === "full"}
        backsideThickness={0.4}
        background={bg}
        envMapIntensity={1.5}
      />
    </mesh>
  );
}

/** Pointer parallax (hero/ortho-free modes) and damped drag rotation with inertia (full). */
function Rig({ mode, children, dragTarget }: { mode: MarkMode; children: React.ReactNode; dragTarget?: Props["dragTarget"] }) {
  const g = useRef<Group>(null);
  const s = useRef({ yaw: 0, pitch: 0, vy: 0, vp: 0, drag: false, lx: 0, ly: 0, px: 0, py: 0, t: 0 });

  useEffect(() => {
    if (mode === "render" || mode === "ortho") return;
    const onMove = (e: PointerEvent) => {
      s.current.px = (e.clientX / window.innerWidth) * 2 - 1;
      s.current.py = (e.clientY / window.innerHeight) * 2 - 1;
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, [mode]);

  useEffect(() => {
    const el = dragTarget?.current;
    if (mode !== "full" || !el) return;
    const st = s.current;
    const down = (e: PointerEvent) => {
      st.drag = true;
      st.lx = e.clientX;
      st.ly = e.clientY;
      el.setPointerCapture(e.pointerId);
      el.classList.add("dragging");
    };
    const move = (e: PointerEvent) => {
      if (!st.drag) return;
      const dx = e.clientX - st.lx;
      const dy = e.clientY - st.ly;
      st.lx = e.clientX;
      st.ly = e.clientY;
      st.vy = dx * 0.006;
      st.vp = dy * 0.004;
      st.yaw += st.vy;
      st.pitch = MathUtils.clamp(st.pitch + st.vp, -35 * DEG, 35 * DEG);
    };
    const up = (e: PointerEvent) => {
      st.drag = false;
      el.classList.remove("dragging");
      if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId);
    };
    const key = (e: KeyboardEvent) => {
      const step = 0.06;
      if (e.key === "ArrowLeft") st.vy -= step;
      else if (e.key === "ArrowRight") st.vy += step;
      else if (e.key === "ArrowUp") st.vp -= step * 0.5;
      else if (e.key === "ArrowDown") st.vp += step * 0.5;
      else return;
      e.preventDefault();
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    el.addEventListener("keydown", key);
    return () => {
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      el.removeEventListener("keydown", key);
    };
  }, [mode, dragTarget]);

  useFrame((_, dt) => {
    const grp = g.current;
    if (!grp) return;
    const st = s.current;
    const d = Math.min(dt, 1 / 30);
    st.t += d;
    if (mode === "render" || mode === "ortho") {
      grp.rotation.set(mode === "render" ? -4 * DEG : 0, mode === "render" ? 10 * DEG : 0, 0);
      return;
    }
    if (mode === "hero") {
      // Small parallax, max 8 degrees, plus a slow drift.
      const ty = st.px * 8 * DEG;
      const tx = st.py * 8 * DEG;
      grp.rotation.y = MathUtils.damp(grp.rotation.y, ty + Math.sin(st.t * 0.4) * 2 * DEG, 3, d);
      grp.rotation.x = MathUtils.damp(grp.rotation.x, tx, 3, d);
      grp.position.y = Math.sin(st.t * 0.6) * 0.03;
      return;
    }
    // full: inertia + damping, gentle idle spin when untouched
    if (!st.drag) {
      st.yaw += st.vy;
      st.pitch = MathUtils.clamp(st.pitch + st.vp, -35 * DEG, 35 * DEG);
      st.vy *= Math.pow(0.04, d); // exponential damping
      st.vp *= Math.pow(0.04, d);
      st.pitch = MathUtils.damp(st.pitch, 0, 0.8, d);
      st.yaw += d * 0.12;
    }
    grp.rotation.y = MathUtils.damp(grp.rotation.y, st.yaw + st.px * 4 * DEG, 8, d);
    grp.rotation.x = MathUtils.damp(grp.rotation.x, st.pitch, 8, d);
    grp.position.y = Math.sin(st.t * 0.6) * 0.03;
  });

  return <group ref={g}>{children}</group>;
}

/** Real content behind the glass: dark panel, large off-white wordmark, a few UI lines. */
function Backdrop({ compact }: { compact: boolean }) {
  const { viewport, camera, size } = useThree();
  const z = -1.7;
  const vp = viewport.getCurrentViewport(camera, [0, 0, z]);
  const texture = useMemo(() => {
    const t = new CanvasTexture(document.createElement("canvas"));
    t.colorSpace = SRGBColorSpace;
    return t;
  }, []);
  useEffect(() => () => texture.dispose(), [texture]);

  useEffect(() => {
    let cancelled = false;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(size.width * dpr);
    const h = Math.round(size.height * dpr);
    document.fonts
      .load(`700 ${Math.round(h * 0.2)}px Geist`)
      .catch(() => undefined)
      .then(() => {
        if (cancelled) return;
        drawBackdrop(texture.image as HTMLCanvasElement, w, h, compact);
        texture.needsUpdate = true;
      });
    return () => {
      cancelled = true;
    };
  }, [size.width, size.height, texture, compact]);

  return (
    <mesh position={[0, 0, z]}>
      <planeGeometry args={[vp.width, vp.height]} />
      <meshBasicMaterial map={texture} toneMapped={false} />
    </mesh>
  );
}

function drawBackdrop(c: HTMLCanvasElement, w: number, h: number, compact: boolean) {
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  const bg = ctx.createRadialGradient(w * 0.5, h * 0.42, 0, w * 0.5, h * 0.5, Math.max(w, h) * 0.75);
  bg.addColorStop(0, "#26262b");
  bg.addColorStop(1, "#0b0b0c");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);
  // soft light-box glow behind the mark, so the glass body has something bright to bend
  const glow = ctx.createRadialGradient(w * 0.5, h * 0.48, 0, w * 0.5, h * 0.48, Math.min(w, h) * 0.42);
  glow.addColorStop(0, "rgba(237,237,234,0.16)");
  glow.addColorStop(1, "rgba(237,237,234,0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, w, h);

  // soft contact shadow under the mark (baked into the backdrop: no extra render pass)
  const sy = h * 0.5 + Math.min(w, h) * (compact ? 0.36 : 0.3);
  ctx.save();
  ctx.translate(w / 2, sy);
  ctx.scale(1, 0.12);
  const sh = ctx.createRadialGradient(0, 0, 0, 0, 0, Math.min(w, h) * 0.3);
  sh.addColorStop(0, "rgba(0,0,0,0.6)");
  sh.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = sh;
  ctx.fillRect(-w, -h * 4, w * 2, h * 8);
  ctx.restore();

  // hairline grid
  ctx.strokeStyle = "rgba(255,255,255,0.045)";
  ctx.lineWidth = 1;
  const step = Math.round(Math.min(w, h) / 10);
  for (let x = step; x < w; x += step) {
    ctx.beginPath();
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, h);
    ctx.stroke();
  }
  for (let y = step; y < h; y += step) {
    ctx.beginPath();
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(w, y + 0.5);
    ctx.stroke();
  }

  // wordmark
  const fs = Math.min(h * (compact ? 0.24 : 0.3), w * (compact ? 0.27 : 0.24));
  ctx.fillStyle = "#ededea";
  ctx.font = `700 ${fs}px Geist, system-ui, sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  (ctx as CanvasRenderingContext2D & { letterSpacing?: string }).letterSpacing = `${-0.045 * fs}px`;
  ctx.fillText("Coedit", w / 2, h * 0.5);

  // a few UI lines
  const u = Math.min(w, h) / 40;
  ctx.font = `500 ${u * 1.05}px "Geist Mono", ui-monospace, monospace`;
  ctx.textAlign = "left";
  (ctx as CanvasRenderingContext2D & { letterSpacing?: string }).letterSpacing = "0px";
  ctx.fillStyle = "rgba(237,237,234,0.55)";
  ctx.fillText("launch-notes", u * 2.4, u * 2.8);
  ctx.fillStyle = "#ff5a1f";
  ctx.beginPath();
  ctx.arc(w - u * 3, u * 2.8, u * 0.45, 0, Math.PI * 2);
  ctx.fill();
  const bars = [0.42, 0.3, 0.36];
  bars.forEach((bw, i) => {
    ctx.fillStyle = "rgba(237,237,234,0.14)";
    roundRect(ctx, u * 2.4, h - u * (7 - i * 1.7), w * bw, u * 0.7, u * 0.35);
  });
  ctx.fillStyle = "rgba(237,237,234,0.75)";
  ctx.fillRect(u * 2.4 + w * 0.3 + u * 0.4, h - u * 5.55, u * 0.14, u * 1.2);
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
  ctx.fill();
}

function ReadySignal({ onReady }: { onReady?: () => void }) {
  const frames = useRef(0);
  const done = useRef(false);
  useFrame(() => {
    if (done.current) return;
    frames.current += 1;
    if (frames.current > 6) {
      done.current = true;
      onReady?.();
    }
  });
  return null;
}

function exportBackground() {
  const c = document.createElement("canvas");
  c.width = c.height = 512;
  const ctx = c.getContext("2d")!;
  const g = ctx.createLinearGradient(0, 0, 0, 512);
  g.addColorStop(0, "#c9ced6");
  g.addColorStop(0.45, "#7d828b");
  g.addColorStop(0.55, "#2a2c31");
  g.addColorStop(1, "#9ca1a9");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 512, 512);
  ctx.fillStyle = "#0b0b0c";
  ctx.font = "700 150px Geist, system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText("Coedit", 256, 270);
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace;
  return t;
}
