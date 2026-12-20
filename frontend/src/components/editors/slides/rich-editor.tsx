"use client";
import Collaboration from "@tiptap/extension-collaboration";
import CollaborationCaret from "@tiptap/extension-collaboration-caret";
import type { Editor } from "@tiptap/core";
import { EditorContent, useEditor } from "@tiptap/react";
import { useEffect, useRef, type CSSProperties } from "react";
import type * as Y from "yjs";
import { plainOf, readRich, RICH_EXTENSIONS } from "@/lib/slide-rich";
import { TEXT_PLACEHOLDER } from "@/lib/slides";

export interface RichEditorProps {
  fragment: Y.XmlFragment;
  /** Collaboration provider; carets are drawn only when it has a working awareness. */
  provider?: { awareness?: unknown } | null;
  user: { id: string; name: string; color: string };
  style: CSSProperties;
  editable: boolean;
  onReady?: (editor: Editor | null) => void;
  /** Escape, or focus left the box and its toolbar. */
  onExit: () => void;
  /** Called as the editor goes away, so the caller can keep the plain-text copy current. */
  onClose?: () => void;
}

const hasAwareness = (p: RichEditorProps["provider"]) => !!p && typeof (p.awareness as { getStates?: unknown } | undefined)?.getStates === "function";

/** A TipTap editor bound to one text box's fragment: live co-typing, marks, lists. Mounted only while the box is being edited. */
export function RichEditor({ fragment, provider, user, style, editable, onReady, onExit, onClose }: RichEditorProps) {
  const exit = useRef(onExit), close = useRef(onClose), ready = useRef(onReady);
  useEffect(() => { exit.current = onExit; close.current = onClose; ready.current = onReady; });

  const editor = useEditor({
    immediatelyRender: false,
    editable,
    extensions: [
      ...RICH_EXTENSIONS,
      Collaboration.configure({ fragment }),
      ...(hasAwareness(provider)
        ? [CollaborationCaret.configure({
            provider,
            user: { id: user.id, name: user.name, color: user.color },
            render: (u: { name: string; color: string }) => {
              const caret = document.createElement("span"); caret.className = "remote-caret"; caret.style.setProperty("--c", u.color);
              const label = document.createElement("span"); label.className = "remote-caret__label"; label.textContent = u.name.split(" ")[0];
              caret.appendChild(label); return caret;
            },
          })]
        : []),
    ],
    editorProps: {
      attributes: { role: "textbox", "aria-multiline": "true", "aria-label": "Edit text", style: "outline:none;min-height:1em" },
      handleKeyDown: (_v, ev) => { if (ev.key === "Escape") { exit.current(); return true; } return false; },
    },
    onBlur: ({ event }) => {
      const to = (event as FocusEvent).relatedTarget as HTMLElement | null;
      if (to?.closest?.("[data-rich-toolbar]")) return;
      exit.current();
    },
  }, [fragment]);

  useEffect(() => { ready.current?.(editor); return () => ready.current?.(null); }, [editor]);

  // Focus once the editor's element is really in the page: a frame after it exists (`onCreate` can fire before it is attached, and
  // the click that opened the box then leaves focus on the toolbar button). A fresh box holds the placeholder, selected so typing
  // replaces it; real text keeps the caret at its end.
  useEffect(() => {
    if (!editor || !editable) return;
    let tries = 0, frame = 0, retry = 0;
    const go = () => {
      if (editor.isDestroyed) return;
      if (!editor.view.dom.isConnected && tries++ < 20) { frame = requestAnimationFrame(go); return; }
      editor.commands.focus(plainOf(readRich(fragment)) === TEXT_PLACEHOLDER ? "all" : "end");
      // TipTap focuses on a later frame; if something took focus back in between, take it again.
      retry = window.setTimeout(() => { if (!editor.isDestroyed && !editor.isFocused) { editor.view.dom.focus(); } }, 120);
    };
    frame = requestAnimationFrame(go);
    return () => { cancelAnimationFrame(frame); clearTimeout(retry); };
  }, [editor, editable, fragment]);
  useEffect(() => () => close.current?.(), []);

  return <div data-rich-editor style={style}><EditorContent editor={editor} /></div>;
}
