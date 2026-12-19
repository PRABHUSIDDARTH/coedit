import { FileText, PenTool, Presentation, Sparkles, Table2, type LucideIcon } from "lucide-react";

export type PageKind = "doc" | "sheet" | "slides" | "canvas" | "council";

export const KIND_META: Record<PageKind, { icon: LucideIcon }> = {
  doc: { icon: FileText }, sheet: { icon: Table2 }, slides: { icon: Presentation }, canvas: { icon: PenTool }, council: { icon: Sparkles },
};
