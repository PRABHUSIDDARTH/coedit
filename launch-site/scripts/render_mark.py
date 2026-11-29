"""Export the glass-mark fallback images from the live R3F scene, plus the SVG vs ortho 3D comparison.

Usage: python3 scripts/render_mark.py [base_url]   (default http://localhost:3000)
Writes public/img/mark.png, mark@2x.png, mark.webp, mark@2x.webp and evidence/svg-vs-3d.png
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000"
ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "public" / "img"
EVID = ROOT / "evidence"
IMG.mkdir(parents=True, exist_ok=True)
EVID.mkdir(exist_ok=True)
ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=ARGS)
    for size, name in ((640, "mark"), (1280, "mark@2x")):
        pg = b.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
        pg.goto(f"{BASE}/?render=mark&size={size}")
        pg.wait_for_selector('#render-target[data-ready="true"]', timeout=120000)
        pg.wait_for_timeout(1500)
        pg.locator("#render-target").screenshot(path=str(IMG / f"{name}.png"), omit_background=True)
        pg.close()
        im = Image.open(IMG / f"{name}.png").convert("RGBA")
        im.save(IMG / f"{name}.png", optimize=True)
        im.save(IMG / f"{name}.webp", "WEBP", quality=86, method=6)
    pg = b.new_page(viewport={"width": 1700, "height": 640})
    pg.goto(f"{BASE}/?render=compare")
    pg.wait_for_selector('#render-target[data-ready="true"]', timeout=120000)
    pg.wait_for_timeout(2500)
    pg.locator("#render-target").screenshot(path=str(EVID / "svg-vs-3d.png"))
    b.close()
print("done")
