import type { CSSProperties } from "react";
import type { TableData } from "@/lib/slide-table";
import { resolveColor, type SlideTheme } from "@/lib/slide-themes";

/** A table drawn at design size: equal row heights, column widths from `colW`, the header row bold on a tint. Cell text is text, never markup. */
export function TableView({ table, theme, w, h, color, fontSize, style }: { table: TableData; theme: SlideTheme; w: number; h: number; color?: string; fontSize?: number; style?: CSSProperties }) {
  const rows = table.rows.length;
  const rowH = rows ? h / rows : h;
  const line = `1px solid ${theme.colors.muted}`;
  const cell: CSSProperties = { border: line, padding: "4px 8px", overflow: "hidden", whiteSpace: "pre-wrap", overflowWrap: "anywhere", verticalAlign: "top", textAlign: "left", boxSizing: "border-box" };
  return (
    <table style={{ ...style, width: w, height: h, borderCollapse: "collapse", tableLayout: "fixed", color: resolveColor(color ?? "theme:text", theme), fontSize: fontSize ?? 24, lineHeight: 1.2 }}>
      <colgroup>{table.colW.map((f, i) => <col key={i} style={{ width: `${f * 100}%` }} />)}</colgroup>
      <tbody>
        {table.rows.map((cells, r) => {
          const head = table.header && r === 0;
          return (
            <tr key={r} style={{ height: rowH }}>
              {cells.map((text, c) => head
                ? <th key={c} style={{ ...cell, fontWeight: 700, background: theme.colors.accent1 }}>{text}</th>
                : <td key={c} style={cell}>{text}</td>)}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
