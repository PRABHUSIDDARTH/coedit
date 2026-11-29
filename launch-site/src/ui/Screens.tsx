/**
 * Clean, clearly schematic UI renders of Coedit screens.
 * No product screenshots were supplied with the brief (only the og reference render),
 * so every screen is labelled "Schematic render". They show only features listed in FACTS.
 */
import type { CSSProperties, ReactNode } from "react";

export const SIMULATED_LABEL = "Simulated respondents - hypotheses to test, not market evidence";

function Frame({ title, kind, children, className = "" }: { title: string; kind: string; children: ReactNode; className?: string }) {
  return (
    <div className={`scr ${className}`} role="img" aria-label={`Schematic render of the Coedit ${kind} screen`}>
      <div className="scr-chrome">
        <span className="scr-dots" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        <span className="scr-title mono">{title}</span>
        <span className="scr-badge mono">Schematic render</span>
      </div>
      <div className="scr-body">{children}</div>
    </div>
  );
}

const Bar = ({ w, accent = false, style }: { w: string; accent?: boolean; style?: CSSProperties }) => (
  <span className={`sb${accent ? " sb-accent" : ""}`} style={{ width: w, ...style }} />
);

function Cursor({ x, y, label, tone = "a" }: { x: string; y: string; label: string; tone?: "a" | "b" }) {
  return (
    <span className={`cur cur-${tone}`} style={{ left: x, top: y }}>
      <span className="cur-caret" />
      <span className="cur-label mono">{label}</span>
    </span>
  );
}

/** Docs editor. Region positions are fixed percentages so The Zoom can aim leader lines at them. */
export function DocsScreen() {
  return (
    <Frame title="launch-notes · Docs" kind="docs editor" className="scr-docs">
      <div className="docs-toolbar">
        <span className="tb-pill" />
        <span className="tb-pill" />
        <span className="tb-pill tb-short" />
        <span className="tb-sep" />
        <span className="tb-pill tb-short" />
        <span className="presence">
          <i className="pa" />
          <i className="pb" />
        </span>
      </div>
      <div className="docs-page">
        <Bar w="46%" style={{ height: "4.2%", marginBottom: "4%" }} />
        <Bar w="88%" />
        <Bar w="92%" />
        <Bar w="70%" />
        <div className="docs-gap" />
        <Bar w="84%" />
        <span className="docs-hl">
          <Bar w="60%" />
        </span>
        <Bar w="90%" />
        <Bar w="52%" />
        <div className="docs-gap" />
        <Bar w="86%" />
        <Bar w="78%" />
        <Bar w="40%" />
        <Cursor x="30%" y="20%" label="you" tone="a" />
        <Cursor x="58%" y="70%" label="collaborator" tone="b" />
        <div className="docs-comment">
          <span className="mono dc-h">Comment</span>
          <Bar w="90%" />
          <Bar w="60%" />
        </div>
      </div>
      <aside className="docs-fix">
        <span className="mono panel-h">Fix mistakes · docLM</span>
        <div className="fix-card">
          <span className="fix-old" />
          <span className="fix-new" />
          <span className="fix-actions">
            <b>Accept</b>
            <i>Reject</i>
          </span>
        </div>
        <div className="fix-card">
          <span className="fix-old" style={{ width: "40%" }} />
          <span className="fix-new" style={{ width: "52%" }} />
          <span className="fix-actions">
            <b>Accept</b>
            <i>Reject</i>
          </span>
        </div>
      </aside>
      <aside className="docs-council">
        <span className="mono panel-h">Council</span>
        <div className="seats">
          {["Seat 1", "Seat 2", "Seat 3"].map((s) => (
            <span key={s} className="seat">
              <span className="mono">{s}</span>
              <Bar w="80%" />
              <Bar w="56%" />
            </span>
          ))}
        </div>
      </aside>
    </Frame>
  );
}

export function SheetScreen() {
  const cols = ["A", "B", "C", "D", "E", "F"];
  return (
    <Frame title="planning · Sheets" kind="sheets" className="scr-sheet">
      <div className="sheet-grid" aria-hidden="true">
        <span className="sh-corner" />
        {cols.map((c) => (
          <span key={c} className="sh-col mono">
            {c}
          </span>
        ))}
        {Array.from({ length: 9 }).map((_, r) => (
          <Row key={r} r={r} n={cols.length} />
        ))}
      </div>
      <Cursor x="47%" y="38%" label="you" tone="a" />
      <Cursor x="72%" y="66%" label="collaborator" tone="b" />
    </Frame>
  );
}

function Row({ r, n }: { r: number; n: number }) {
  return (
    <>
      <span className="sh-row mono">{r + 1}</span>
      {Array.from({ length: n }).map((_, c) => (
        <span key={c} className={`sh-cell${r === 3 && c === 2 ? " sh-sel" : ""}${r === 6 && c === 4 ? " sh-sel-b" : ""}`}>
          {(r + c) % 3 !== 0 ? <Bar w={`${40 + ((r * 7 + c * 13) % 45)}%`} /> : null}
        </span>
      ))}
    </>
  );
}

export function CanvasScreen() {
  return (
    <Frame title="architecture · Canvas" kind="canvas" className="scr-canvas">
      <svg className="cv-links" viewBox="0 0 100 62" preserveAspectRatio="none" aria-hidden="true">
        <path d="M24 18 C 40 18, 40 34, 52 34" />
        <path d="M24 44 C 40 44, 40 34, 52 34" />
        <path d="M70 34 C 78 34, 78 18, 84 18" />
      </svg>
      <span className="cv-node" style={{ left: "8%", top: "20%" }}>
        <Bar w="70%" />
        <Bar w="44%" />
      </span>
      <span className="cv-node" style={{ left: "8%", top: "62%" }}>
        <Bar w="60%" />
        <Bar w="38%" />
      </span>
      <span className="cv-node cv-node-focus" style={{ left: "44%", top: "41%" }}>
        <Bar w="66%" />
        <Bar w="50%" />
      </span>
      <span className="cv-node cv-sticky" style={{ left: "78%", top: "18%" }}>
        <Bar w="70%" />
      </span>
      <Cursor x="62%" y="30%" label="you" tone="a" />
      <Cursor x="30%" y="78%" label="collaborator" tone="b" />
    </Frame>
  );
}

export function CouncilScreen() {
  return (
    <Frame title="decision · Council" kind="AI council" className="scr-council">
      <div className="cn-prompt">
        <span className="mono">Question</span>
        <Bar w="58%" />
      </div>
      <div className="cn-seats">
        {[1, 2, 3].map((i) => (
          <div key={i} className="cn-seat">
            <span className="mono cn-seat-h">Seat {i} · draft</span>
            <Bar w="92%" />
            <Bar w="84%" />
            <Bar w="70%" />
            <Bar w="88%" />
            <Bar w={`${40 + i * 10}%`} />
          </div>
        ))}
      </div>
      <div className="cn-compare">
        <span className="mono">Compare drafts</span>
        <span className="cn-note mono">Seats may share one underlying model unless configured otherwise</span>
      </div>
    </Frame>
  );
}

export function SurveyScreen() {
  const cols = [
    { h: "Hypotheses", n: 4 },
    { h: "Plan revision · patches", n: 3, check: true },
    { h: "Contracts · OpenAPI + schemas", n: 3 },
    { h: "Architecture", n: 2 },
  ];
  return (
    <Frame title="founder survey · results" kind="founder survey results" className="scr-survey">
      <div className="sv-label mono">{SIMULATED_LABEL}</div>
      <div className="sv-cols">
        {cols.map((c) => (
          <div key={c.h} className="sv-col">
            <span className="mono sv-h">{c.h}</span>
            {Array.from({ length: c.n }).map((_, i) => (
              <span key={i} className="sv-card">
                {c.check ? <span className="sv-check mono">verified</span> : null}
                <Bar w={`${60 + ((i * 17) % 30)}%`} />
                <Bar w={`${35 + ((i * 23) % 30)}%`} />
              </span>
            ))}
          </div>
        ))}
      </div>
    </Frame>
  );
}

export function FixScreen() {
  return (
    <Frame title="Fix mistakes · docLM" kind="Fix mistakes panel" className="scr-fix">
      <div className="fx-doc">
        <Bar w="80%" />
        <span className="fx-mark">
          <Bar w="34%" />
        </span>
        <Bar w="88%" />
        <Bar w="64%" />
        <span className="fx-mark">
          <Bar w="22%" />
        </span>
        <Bar w="76%" />
      </div>
      <div className="fx-side">
        <span className="mono panel-h">suggest_edits · max 4,000 chars</span>
        {[0, 1].map((i) => (
          <div key={i} className="fix-card">
            <span className="fix-old" />
            <span className="fix-new" />
            <span className="fix-actions">
              <b>Accept</b>
              <i>Reject</i>
            </span>
          </div>
        ))}
        <pre className="fx-json mono" aria-hidden="true">{"strict JSON edits\naccept → normal edit path → live sync"}</pre>
      </div>
    </Frame>
  );
}
