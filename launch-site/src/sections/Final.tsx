import { GithubPill, PortfolioPill } from "../ui/Primitives";
import { LogoMark } from "./Nav";

export default function Final() {
  return (
    <>
      <section className="final sec" aria-labelledby="final-title">
        <h2 id="final-title" className="final-h">Code and portfolio</h2>
        <p className="final-sub">Coedit is an early preview, not publicly available. The source is on GitHub, and more work is on the portfolio site.</p>
        <div className="final-cta">
          <PortfolioPill size="lg" />
          <GithubPill size="lg" />
        </div>
      </section>
      <footer className="foot">
        <span className="foot-l">
          <LogoMark size={18} />
          <span>Built by PrabhuSiddarth</span>
        </span>
        <span className="mono foot-r">Coedit · early preview</span>
      </footer>
    </>
  );
}
