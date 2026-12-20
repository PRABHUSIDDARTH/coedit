import { useEffect, useRef, type CSSProperties } from "react";
import { TABLE_LIMITS, type TableData } from "@/lib/slide-table";
import { resolveColor, type SlideTheme } from "@/lib/slide-themes";

/** The table's cells as plain-text fields, laid out like `TableView`. Tab and Shift+Tab move between cells; Escape leaves. */
export function TableEditor({ table, theme, w, h, color, fontSize, style, editable, active, onActive, onCell, onTab, onExit }: {
  table: TableData; theme: SlideTheme; w: number; h: number; color?: string; fontSize?: number; style?: CSSProperties; editable: boolean;
  active: { r: number; c: number }; onActive: (cell: { r: number; c: number }) => void;
  onCell: (r: number, c: number, text: string) => void; onTab: (r: number, c: number, back: boolean) => void; onExit: () => void;
}) {
  const refs = useRef(new Map<string, HTMLTextAreaElement>());
  const rows = table.rows.length, rowH = rows ? h / rows : h;
  const ar = Math.min(active.r, rows - 1), ac = Math.min(active.c, table.colW.length - 1);
  // Follow the active cell (the first one on opening, the next one after Tab).
  useEffect(() => { refs.current.get(`${ar},${ac}`)?.focus(); }, [ar, ac, rows]);
  const line = `1px solid ${theme.colors.muted}`;
  const cell: CSSProperties = { border: line, padding: 0, overflow: "hidden", verticalAlign: "top", boxSizing: "border-box" };
  return (
    <table data-table-editor style={{ ...style, width: w, height: h, borderCollapse: "collapse", tableLayout: "fixed", color: resolveColor(color ?? "theme:text", theme), fontSize: fontSize ?? 24, lineHeight: 1.2, outline: "2px solid #3b82f6" }}>
      <colgroup>{table.colW.map((f, i) => <col key={i} style={{ width: `${f * 100}%` }} />)}</colgroup>
      <tbody>
        {table.rows.map((cells, r) => (
          <tr key={r} style={{ height: rowH }}>
            {cells.map((text, c) => {
              const head = table.header && r === 0;
              const Tag = head ? "th" : "td";
              return (
                <Tag key={c} style={{ ...cell, background: head ? theme.colors.accent1 : undefined }}>
                  <textarea
                    ref={(el) => { if (el) refs.current.set(`${r},${c}`, el); else refs.current.delete(`${r},${c}`); }}
                    aria-label={`Cell row ${r + 1}, column ${c + 1}`} value={text} readOnly={!editable} maxLength={TABLE_LIMITS.cell}
                    onFocus={() => onActive({ r, c })} onChange={(e) => onCell(r, c, e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") { e.preventDefault(); onExit(); }
                      else if (e.key === "Tab") { e.preventDefault(); onTab(r, c, e.shiftKey); }
                    }}
                    style={{ display: "block", width: "100%", height: "100%", resize: "none", border: 0, outline: 0, background: "transparent", color: "inherit", font: "inherit", fontWeight: head ? 700 : 400, lineHeight: "inherit", padding: "4px 8px", boxSizing: "border-box", overflow: "hidden" }}
                  />
                </Tag>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
