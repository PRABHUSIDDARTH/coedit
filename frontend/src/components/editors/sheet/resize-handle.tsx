"use client";

import { SIZE_LIMITS } from "@/lib/sheet";
import { cn } from "@/lib/utils";

const STEP = 10;

/**
 * The drag edge of a column header (right edge) or a row header (bottom edge). A drag only reports
 * the size so far (`onPreview`, which the grid applies straight to the DOM) and reports the final one
 * once on release (`onCommit`); double-click clears the size (`onCommit(null)`); arrow keys change it
 * by 10 px. It is a separator widget, so it works from the keyboard and tells screen readers its size.
 */
export function ResizeHandle({ kind, id, label, value, tabbable, onPreview, onCommit }: {
  kind: "col" | "row"; id: string; label: string; value: number; tabbable: boolean;
  onPreview: (px: number) => void; onCommit: (px: number | null) => void;
}) {
  const [lo, hi] = SIZE_LIMITS[kind];
  const clamp = (px: number) => Math.min(hi, Math.max(lo, Math.round(px)));
  const pos = (e: { clientX: number; clientY: number }) => (kind === "col" ? e.clientX : e.clientY);

  const onDown = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const from = pos(e);
    let px = value;
    const move = (m: MouseEvent) => { px = clamp(value + pos(m) - from); onPreview(px); };
    const up = () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      if (px !== value) onCommit(px);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  const onKey = (e: React.KeyboardEvent) => {
    e.stopPropagation(); // the grid's own keys (move, type, delete) are not for a handle
    const grow = e.key === "ArrowRight" || e.key === "ArrowDown";
    if (!grow && e.key !== "ArrowLeft" && e.key !== "ArrowUp") return;
    e.preventDefault();
    onCommit(clamp(value + (grow ? STEP : -STEP)));
  };

  return (
    <div role="separator" data-resize={id} aria-label={label} aria-orientation={kind === "col" ? "vertical" : "horizontal"}
      aria-valuenow={value} aria-valuemin={lo} aria-valuemax={hi} tabIndex={tabbable ? 0 : -1}
      onMouseDown={onDown} onDoubleClick={(e) => { e.stopPropagation(); onCommit(null); }} onKeyDown={onKey}
      className={cn("absolute z-10 outline-none hover:bg-azure/40 focus-visible:bg-azure/60",
        kind === "col" ? "right-0 top-0 h-full w-1.5 cursor-col-resize" : "bottom-0 left-0 h-1.5 w-full cursor-row-resize")} />
  );
}
