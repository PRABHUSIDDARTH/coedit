"use client";
import type { Editor } from "@tiptap/core";
import { useEditorState } from "@tiptap/react";
import { AlignCenter, AlignLeft, AlignRight, Baseline, Bold, Highlighter, IndentDecrease, IndentIncrease, Italic, Link2, List, ListOrdered, Minus, Plus, Strikethrough, Underline } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { RICH_LIMITS } from "@/lib/slide-rich";
import { safeColour, THEME_TOKENS, type SlideTheme } from "@/lib/slide-themes";

type Panel = "colour" | "highlight" | "link" | null;

function linkOk(v: string): boolean {
  try { return ["http:", "https:", "mailto:"].includes(new URL(v).protocol); } catch { return false; }
}

/** Formatting for the box being edited. Buttons keep the editor's focus (mousedown is not allowed to move it). */
export function FormatBar({ editor, theme, baseSize = 32 }: { editor: Editor; theme: SlideTheme; baseSize?: number }) {
  const st = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive("bold"), italic: e.isActive("italic"), underline: e.isActive("underline"), strike: e.isActive("strike"), link: e.isActive("link"),
      bullet: e.isActive("bulletList"), number: e.isActive("orderedList"),
      align: (["left", "center", "right"] as const).find((a) => e.isActive({ textAlign: a })) ?? "",
      size: Number.parseInt(String(e.getAttributes("textStyle").fontSize ?? ""), 10) || 0,
    }),
  });
  const [panel, setPanel] = useState<Panel>(null);
  const [draft, setDraft] = useState<{ size?: string; hex?: string; link?: string }>({});
  const [linkError, setLinkError] = useState("");
  const chain = () => editor.chain().focus();
  const keep = (e: React.MouseEvent) => { if (!(e.target as HTMLElement).closest("input")) e.preventDefault(); };

  const tool = (label: string, icon: ReactNode, run: () => void, pressed?: boolean) => (
    <Button type="button" variant={pressed ? "secondary" : "ghost"} size="sm" aria-label={label} title={label} aria-pressed={pressed === undefined ? undefined : pressed} onClick={run}>{icon}</Button>
  );
  const setSize = (n: number) => chain().setFontSize(`${Math.min(RICH_LIMITS.sizeMax, Math.max(RICH_LIMITS.sizeMin, Math.round(n)))}px`).run();
  const commitSize = () => { const n = Number(draft.size); if (draft.size !== undefined && draft.size.trim() !== "" && Number.isFinite(n)) setSize(n); setDraft((d) => ({ ...d, size: undefined })); };

  const swatches = (kind: "colour" | "highlight") => {
    const name = kind === "colour" ? "Text colour" : "Highlight";
    const apply = (v: string) => { if (kind === "colour") chain().setColor(v).run(); else chain().setHighlight({ color: v }).run(); };
    const clear = () => { if (kind === "colour") chain().unsetColor().run(); else chain().unsetHighlight().run(); };
    return (
      <div className="flex items-center gap-1" role="group" aria-label={`${name} choices`}>
        {THEME_TOKENS.map((t) => (
          <button key={t} type="button" aria-label={`${name} ${t}`} title={t} onClick={() => apply(`theme:${t}`)}
            className="size-5 rounded border border-border" style={{ background: theme.colors[t] }} />
        ))}
        <input aria-label={`${name} hex`} placeholder="#rrggbb" value={draft.hex ?? ""} className="h-6 w-20 rounded border border-border bg-transparent px-1 text-xs"
          onChange={(e) => setDraft((d) => ({ ...d, hex: e.target.value }))}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); const v = safeColour(draft.hex?.trim()); if (v.startsWith("#")) apply(v); setDraft((d) => ({ ...d, hex: undefined })); } }} />
        <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${name.toLowerCase()}`} onClick={clear}>None</Button>
      </div>
    );
  };

  const commitLink = () => {
    const v = (draft.link ?? "").trim();
    if (!v) { chain().extendMarkRange("link").unsetLink().run(); setPanel(null); setLinkError(""); return; }
    if (!linkOk(v)) { setLinkError("Links must start with http://, https:// or mailto:"); return; }
    chain().extendMarkRange("link").setLink({ href: v }).run();
    setDraft((d) => ({ ...d, link: undefined })); setLinkError(""); setPanel(null);
  };

  return (
    <div role="toolbar" aria-label="Text formatting" data-rich-toolbar className="flex flex-wrap items-center gap-1 border-b border-border bg-surface px-3 py-1" onMouseDown={keep}>
      {tool("Bold", <Bold className="size-4" />, () => chain().toggleBold().run(), st.bold)}
      {tool("Italic", <Italic className="size-4" />, () => chain().toggleItalic().run(), st.italic)}
      {tool("Underline", <Underline className="size-4" />, () => chain().toggleUnderline().run(), st.underline)}
      {tool("Strikethrough", <Strikethrough className="size-4" />, () => chain().toggleStrike().run(), st.strike)}
      {tool("Text colour", <Baseline className="size-4" />, () => setPanel(panel === "colour" ? null : "colour"))}
      {tool("Highlight", <Highlighter className="size-4" />, () => setPanel(panel === "highlight" ? null : "highlight"))}
      <span className="mx-1 h-5 w-px bg-border" />
      {tool("Smaller text", <Minus className="size-4" />, () => setSize((st.size || baseSize) - 2))}
      <input aria-label="Font size" inputMode="numeric" placeholder={String(baseSize)} className="h-7 w-12 rounded border border-border bg-transparent px-1 text-center text-sm"
        value={draft.size ?? (st.size ? String(st.size) : "")} onChange={(e) => setDraft((d) => ({ ...d, size: e.target.value }))}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commitSize(); } }} onBlur={() => setDraft((d) => ({ ...d, size: undefined }))} />
      {tool("Larger text", <Plus className="size-4" />, () => setSize((st.size || baseSize) + 2))}
      <span className="mx-1 h-5 w-px bg-border" />
      {tool("Align left", <AlignLeft className="size-4" />, () => chain().setTextAlign("left").run(), st.align === "left")}
      {tool("Align centre", <AlignCenter className="size-4" />, () => chain().setTextAlign("center").run(), st.align === "center")}
      {tool("Align right", <AlignRight className="size-4" />, () => chain().setTextAlign("right").run(), st.align === "right")}
      <span className="mx-1 h-5 w-px bg-border" />
      {tool("Bulleted list", <List className="size-4" />, () => chain().toggleBulletList().run(), st.bullet)}
      {tool("Numbered list", <ListOrdered className="size-4" />, () => chain().toggleOrderedList().run(), st.number)}
      {tool("Outdent", <IndentDecrease className="size-4" />, () => chain().outdent().run())}
      {tool("Indent", <IndentIncrease className="size-4" />, () => chain().indent().run())}
      {tool("Link", <Link2 className="size-4" />, () => { setPanel(panel === "link" ? null : "link"); setLinkError(""); }, st.link)}
      {panel === "colour" && swatches("colour")}
      {panel === "highlight" && swatches("highlight")}
      {panel === "link" && (
        <div className="flex items-center gap-1">
          <input aria-label="Link address" placeholder="https://" value={draft.link ?? (editor.getAttributes("link").href as string | undefined) ?? ""} className="h-6 w-56 rounded border border-border bg-transparent px-1 text-xs"
            onChange={(e) => { setLinkError(""); setDraft((d) => ({ ...d, link: e.target.value })); }}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commitLink(); } }} />
          {linkError && <span role="alert" className="text-xs text-danger">{linkError}</span>}
        </div>
      )}
    </div>
  );
}
