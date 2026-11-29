import { GithubPill, PortfolioPill, Tag } from "../ui/Primitives";
import { LogoMark } from "./Nav";

export default function Final() {
  return (
    <>
      <section className="final sec" aria-labelledby="final-title">
        <div className="sec-meta">
          <span className="mono sec-index">10</span>
          <Tag>CSS</Tag>
        </div>
        <h2 id="final-title" className="final-h">
          Two minds.
          <br />
          One document.
        </h2>
        <p className="final-sub">Coedit is an early preview, not publicly available. The code and the rest of the work are one click away.</p>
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
