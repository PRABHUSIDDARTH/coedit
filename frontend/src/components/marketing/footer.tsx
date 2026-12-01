import { Logo } from "@/components/brand/logo";

// Sections of the home page, the one page with this footer. Link only to what exists.
const PRODUCT = [
  { href: "#docs", label: "Docs" },
  { href: "#sheets", label: "Sheets" },
  { href: "#canvas", label: "Canvas" },
  { href: "#council", label: "AI Council" },
];
const LICENSE_URL = "https://github.com/PRABHUSIDDARTH/coedit/blob/main/LICENSE";

export function Footer() {
  return (
    <footer className="py-14">
      <div className="grid gap-10 px-4 sm:px-6 md:grid-cols-12">
        <div className="md:col-span-5">
          <Logo height={26} />
          <p className="mt-4 max-w-xs text-sm text-ink-2">Docs, sheets and a canvas, with a Council that thinks it through with you.</p>
        </div>
        <nav aria-label="Footer" className="md:col-span-7 md:justify-self-end">
          <h3 className="text-sm font-semibold text-ink">Product</h3>
          <ul className="mt-3 space-y-2 text-sm">
            {PRODUCT.map((l) => <li key={l.href}><a href={l.href} className="text-ink-2 hover:text-ink">{l.label}</a></li>)}
          </ul>
        </nav>
      </div>
      <div className="page-x mt-12 border-t border-border pt-6 text-xs text-ink-3">
        © 2026 Coedit. Free software under the <a href={LICENSE_URL} className="underline underline-offset-2 hover:text-ink">GNU General Public License, version 3 or later</a>.
      </div>
    </footer>
  );
}
