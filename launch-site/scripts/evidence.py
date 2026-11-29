"""Acceptance evidence: section screenshots (390 / 1440), reduced-motion + mobile fallbacks,
overflow check at 360/390/768/1440 and a runtime network audit.

Usage: python3 scripts/evidence.py [base_url]   (default http://localhost:4173, i.e. `pnpm preview`)
"""
import json
import sys
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
OUT = Path(__file__).resolve().parent.parent / "evidence"
OUT.mkdir(exist_ok=True)
ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
SECTIONS = ["top", "zoom", "pan", "workspace", "focus", "mark", "playground", "limits", "final"]
report = {"overflow": {}, "requests_offorigin": [], "shots": []}
origin = urlparse(BASE).netloc


def warm(pg):
    """Scroll the whole page so every lazy section mounts, then return to top."""
    h = pg.evaluate("document.documentElement.scrollHeight")
    y = 0
    while y < h:
        pg.evaluate(f"window.scrollTo(0,{y})")
        pg.wait_for_timeout(120)
        y += 500
        h = pg.evaluate("document.documentElement.scrollHeight")
    pg.wait_for_timeout(800)
    pg.evaluate("window.scrollTo(0,0)")
    pg.wait_for_timeout(600)


def section_top(pg, sid):
    return pg.evaluate(
        """(sid) => {
          const el = sid === 'top' ? document.getElementById('top') : document.querySelector(`[data-section="${sid}"]`);
          let node = el; while (node.parentElement && node.parentElement.classList.contains('pin-spacer')) node = node.parentElement;
          const r = (node.closest('.pin-spacer') || node).getBoundingClientRect();
          const spacer = el.querySelector('.pin-spacer') || el.closest('.pin-spacer');
          const h = (spacer || el).getBoundingClientRect().height;
          return { top: r.top + window.scrollY, h };
        }""",
        sid,
    )


def scroll_to(pg, y):
    pg.evaluate(f"(() => {{ const l = window.__lenis; if (l) l.scrollTo({y}, {{ immediate: true }}); else window.scrollTo(0,{y}); }})()")
    pg.wait_for_timeout(900)


def shoot(ctx_kwargs, tag, positions_fn):
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/chromium", args=ARGS)
        ctx = b.new_context(**ctx_kwargs)
        pg = ctx.new_page()
        pg.on("request", lambda r: report["requests_offorigin"].append(r.url) if urlparse(r.url).netloc not in (origin, "") and not r.url.startswith("data:") else None)
        pg.goto(BASE, wait_until="networkidle")
        pg.wait_for_timeout(1500)
        warm(pg)
        vh = ctx_kwargs["viewport"]["height"]
        for sid in SECTIONS:
            info = section_top(pg, sid)
            for i, frac in enumerate(positions_fn(sid)):
                y = info["top"] + max(0, info["h"] - vh) * frac
                scroll_to(pg, y)
                if sid == "mark":
                    pg.wait_for_timeout(4000)
                name = f"{tag}-{sid}{'' if i == 0 else '-' + str(i + 1)}.png"
                pg.screenshot(path=str(OUT / name))
                report["shots"].append(name)
        b.close()


def pinned_positions(sid):
    return {"top": [0, 0.55], "zoom": [0.25, 0.95], "pan": [0.05, 0.6], "workspace": [0, 0.7], "playground": [0, 0.8], "limits": [0, 0.9]}.get(sid, [0])


def flat_positions(sid):
    return {"workspace": [0, 0.6], "playground": [0, 0.7], "limits": [0, 0.8], "focus": [0, 0.8], "pan": [0, 0.8]}.get(sid, [0])


# Desktop 1440
shoot({"viewport": {"width": 1440, "height": 900}}, "1440", pinned_positions)
# Mobile 390 (touch)
shoot({"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2}, "390", flat_positions)
# Reduced motion, desktop
shoot({"viewport": {"width": 1440, "height": 900}, "reduced_motion": "reduce"}, "rm-1440", flat_positions)

# Overflow at four widths
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=ARGS)
    for w in (360, 390, 768, 1440):
        for rm in ("no-preference", "reduce"):
            ctx = b.new_context(viewport={"width": w, "height": 860}, reduced_motion=rm, is_mobile=w <= 768, has_touch=w <= 768)
            pg = ctx.new_page()
            pg.goto(BASE, wait_until="networkidle")
            warm(pg)
            vals = pg.evaluate(
                """() => {
                  const d = document.documentElement;
                  let maxY = 0, worst = 0;
                  const steps = Math.ceil(d.scrollHeight / 400);
                  return { scrollWidth: d.scrollWidth, clientWidth: d.clientWidth, bodyScrollWidth: document.body.scrollWidth };
                }"""
            )
            # Sample overflow at several scroll positions (pins change layout while scrolling)
            diffs = []
            h = pg.evaluate("document.documentElement.scrollHeight")
            for y in range(0, h, max(400, h // 25)):
                pg.evaluate(f"window.scrollTo(0,{y})")
                pg.wait_for_timeout(60)
                diffs.append(pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth"))
            vals["max_diff_while_scrolling"] = max(diffs)
            report["overflow"][f"{w}-{rm}"] = vals
            ctx.close()
    b.close()

(OUT / "report.json").write_text(json.dumps(report, indent=2))
print(json.dumps({k: v for k, v in report.items() if k != "shots"}, indent=2))
print(len(report["shots"]), "screenshots")
