import { SectionHead } from "../ui/Primitives";

export default function Limits() {
  return (
    <section className="lim sec" aria-labelledby="lim-title">
      <SectionHead index="09" tag="CSS only" title={<span id="lim-title">What it is today. What it is not yet.</span>}>
        Coedit is an early preview and is not publicly available. Here is the honest line.
      </SectionHead>
      <div className="lim-bento">
        <div className="card lim-today lim-a">
          <span className="mono card-k">today</span>
          <h3>Realtime docs, sheets and canvas</h3>
          <p>Multi-user editing with live sync, and comments.</p>
        </div>
        <div className="card lim-today lim-b">
          <span className="mono card-k">today</span>
          <h3>An AI council</h3>
          <p>Several model seats draft and compare answers. All seats may share one underlying model unless you configure different ones.</p>
        </div>
        <div className="card lim-today lim-c">
          <span className="mono card-k">today · docLM</span>
          <h3>One task: suggest_edits</h3>
          <p>
            A 3.8B-parameter open model (Phi-4-mini base, MIT) with a small LoRA adapter, returning strict JSON edits. Fix mistakes shows suggestions you
            accept or reject; accepted edits go through the normal edit path, so they sync in realtime. Up to 4,000 characters per request.
          </p>
        </div>
        <div className="card lim-not lim-d">
          <span className="mono card-k">not yet</span>
          <h3>Not a general writing model</h3>
          <p>
            On the separate held-out multi-task set docLM did not improve: <span className="num">0.591</span> vs base <span className="num">0.597</span>.
            That is why it is used only for suggest_edits.
          </p>
        </div>
        <div className="card lim-not lim-e">
          <span className="mono card-k">not yet</span>
          <h3>Unseen error types</h3>
          <p>
            <span className="num">0.530</span> on unseen error types, and that gain is not statistically significant. Spurious edits on clean text are{" "}
            <span className="num">11.1%</span> (base <span className="num">97.8%</span>), not zero.
          </p>
        </div>
        <div className="card lim-not lim-f">
          <span className="mono card-k">not yet</span>
          <h3>Founder survey is simulated</h3>
          <p>Simulated respondents - hypotheses to test, not market evidence.</p>
        </div>
        <div className="card lim-plan lim-g">
          <span className="mono card-k">planned · not built</span>
          <ul className="plan-list">
            <li>
              <span className="mono plan-tag">planned</span> Proofread task
            </li>
            <li>
              <span className="mono plan-tag">planned</span> Google Drive connect
            </li>
            <li>
              <span className="mono plan-tag">planned</span> PDF filling
            </li>
          </ul>
        </div>
      </div>
    </section>
  );
}
