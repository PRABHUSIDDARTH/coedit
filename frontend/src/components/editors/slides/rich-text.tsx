import type { CSSProperties, ReactNode } from "react";
import { flattenRich, INDENT_PX, type Para, type Run, type RichDoc } from "@/lib/slide-rich";
import { resolveColor, type SlideTheme } from "@/lib/slide-themes";

function runStyle(r: Run, theme: SlideTheme): CSSProperties {
  const s: CSSProperties = {};
  if (r.bold) s.fontWeight = 700;
  if (r.italic) s.fontStyle = "italic";
  const deco = [r.underline && "underline", r.strike && "line-through"].filter(Boolean).join(" ");
  if (deco) s.textDecoration = deco;
  if (r.color) s.color = resolveColor(r.color, theme);
  if (r.highlight) s.backgroundColor = resolveColor(r.highlight, theme);
  if (r.size) s.fontSize = r.size;
  return s;
}

function Runs({ runs, theme }: { runs: Run[]; theme: SlideTheme }) {
  if (!runs.length || runs.every((r) => !r.text)) return <br />;
  return runs.map((r, i) => {
    const span = <span key={i} style={runStyle(r, theme)}>{r.text}</span>;
    // Only http(s) and mailto links survive `flattenRich`; the link opens in a new tab and cannot reach the opener.
    return r.href ? <a key={i} href={r.href} rel="noopener noreferrer" target="_blank" style={{ color: "inherit", textDecoration: "underline" }}>{span}</a> : span;
  });
}

const reset: CSSProperties = { margin: 0, padding: 0 };

/** Group consecutive list paragraphs of one level into nested <ul>/<ol>. */
function listFrom(paras: Para[], start: number, level: number, theme: SlideTheme, key: string): [ReactNode, number] {
  const kind = paras[start].list;
  const items: ReactNode[] = [];
  let i = start;
  while (i < paras.length && paras[i].list === kind && paras[i].level === level) {
    const para = paras[i]; i++;
    let nested: ReactNode = null;
    if (i < paras.length && paras[i].list && paras[i].level > level) {
      const [node, next] = listFrom(paras, i, level + 1, theme, `${key}.${i}`);
      nested = node; i = next;
      while (i < paras.length && paras[i].list && paras[i].level > level) { // a second nested list of another kind
        const [more, after] = listFrom(paras, i, level + 1, theme, `${key}.${i}`);
        nested = <>{nested}{more}</>; i = after;
      }
    }
    items.push(<li key={i} style={{ ...reset, textAlign: para.align || undefined }}><Runs runs={para.runs} theme={theme} />{nested}</li>);
  }
  const style: CSSProperties = { ...reset, paddingLeft: INDENT_PX, listStyleType: kind === "number" ? "decimal" : level % 2 ? "circle" : "disc" };
  return [kind === "number" ? <ol key={key} start={paras[start].n} style={style}>{items}</ol> : <ul key={key} style={style}>{items}</ul>, i];
}

/** A rich text snapshot as paragraphs, lists and runs. Nothing is injected as HTML. */
export function RichText({ doc, theme }: { doc: RichDoc; theme: SlideTheme }) {
  const paras = flattenRich(doc);
  const out: ReactNode[] = [];
  for (let i = 0; i < paras.length;) {
    const p = paras[i];
    if (p.list) { const [node, next] = listFrom(paras, i, p.level, theme, `l${i}`); out.push(node); i = next; continue; }
    out.push(<p key={i} style={{ ...reset, textAlign: p.align || undefined, paddingLeft: p.indent ? p.indent * INDENT_PX : undefined }}><Runs runs={p.runs} theme={theme} /></p>);
    i++;
  }
  return <>{out}</>;
}
