"""Make the card banner image (preview.webp) for a sim in headless Chrome.

Usage:  python _tools/preview.py grade-12-physics/my-sim [--root SITE_DIR]
        python _tools/preview.py --all            (every sim in the catalog)

The banner shows a picture taken from inside the sim. A temporary copy of the sim gets
_tools/preview_focus.js, which fills the screen with the biggest figure showing when the page
opens, or else the richest diagram stored in the page's scripts; with neither, the banner is a
plain screenshot of the top of the page. The published sim is never changed. Pages render with
"prefers-reduced-motion" on, so animations are shown in their finished state. Banners are 960x540.

A hand-made banner page _tools/banners/<slug>.html (1280x720) is used instead when it exists.
A teacher-supplied image can be used instead: add_sim.py --preview picture.png
(it is copied as-is to preview.<ext>).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PREVIEW_NAMES = ("preview.webp", "preview.png", "preview.jpg")
BROWSERS = [
    # Chrome first: Edge headless silently produced no screenshot on the teacher's PC (2026-11-30).
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "chromium", "chromium-browser",
]


TOOLS = Path(__file__).resolve().parent
FOCUS_JS = TOOLS / "preview_focus.js"
BANNERS = TOOLS / "banners"
SIM_VIEW = (960, 540, 1.0)       # window width, height, device scale -> a 960x540 banner
BANNER_VIEW = (1280, 720, 0.75)  # hand-made banner pages are laid out at 1280x720


class PreviewError(Exception):
    pass


def find_browser() -> str | None:
    for b in BROWSERS:
        if os.path.isabs(b) and os.path.isfile(b):
            return b
        if not os.path.isabs(b) and shutil.which(b):
            return shutil.which(b)
    return None


def existing_preview(sim_dir: Path) -> str | None:
    """Name of the preview image in sim_dir, if any (exact lowercase name only)."""
    if not sim_dir.is_dir():
        return None
    names = set(os.listdir(sim_dir))
    return next((n for n in PREVIEW_NAMES if n in names), None)


def remove_tree(path: str, tries: int = 10) -> None:
    """Delete a temporary folder. Chrome's helper processes may still be closing files for a moment, so retry."""
    for _ in range(tries):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return
        time.sleep(0.5)


def inject_focus(html: str, script: str) -> str:
    """Return html with <script>script</script> placed before the last </body> (or at the end)."""
    tag = "<script>\n" + script.replace("</script", "<\\/script") + "\n</script>\n"
    i = html.lower().rfind("</body>")
    return html + tag if i < 0 else html[:i] + tag + html[i:]


def capture(sim_html: Path, out: Path, browser: str | None = None, timeout: int = 120,
            focus: bool = False, view: tuple = SIM_VIEW) -> Path:
    """Screenshot sim_html into out (.webp). With focus, fill the screen with a figure from the page first.
    Raises PreviewError if it cannot."""
    browser = browser or find_browser()
    if not browser:
        raise PreviewError("no Chrome/Edge found for screenshots")
    tmp = tempfile.mkdtemp(prefix="sim-preview-")
    try:
        page = sim_html
        if focus:
            page = Path(tmp) / "page.html"
            html = sim_html.read_text(encoding="utf-8", errors="surrogateescape")
            page.write_text(inject_focus(html, FOCUS_JS.read_text(encoding="utf-8")),
                            encoding="utf-8", errors="surrogateescape")
        shot = Path(tmp) / "shot.webp"
        w, h, scale = view
        cmd = [browser, "--headless=new", "--hide-scrollbars", f"--window-size={w},{h}",
               f"--force-device-scale-factor={scale}", f"--virtual-time-budget={15000 if focus else 8000}",
               "--force-prefers-reduced-motion", "--no-first-run", "--no-default-browser-check",
               f"--user-data-dir={Path(tmp) / 'profile'}", f"--screenshot={shot}", page.resolve().as_uri()]
        try:
            # Chrome leaves ~25 MB of its own temp files per run: keep them in tmp so they are deleted below.
            env = dict(os.environ, TMP=tmp, TEMP=tmp, TMPDIR=tmp)
            subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PreviewError(f"browser failed: {exc}")
        if not shot.is_file() or shot.stat().st_size < 1000:
            raise PreviewError("browser produced no screenshot")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out.with_name(out.name + ".tmp")
        shutil.copyfile(shot, tmp_out)
        os.replace(tmp_out, out)
    finally:
        remove_tree(tmp)
    return out


def set_preview(sim_dir: Path, image: Path | None = None, browser: str | None = None) -> str:
    """Create/replace the sim's preview (from `image`, or a screenshot). Returns the file name."""
    if image is not None:
        ext = image.suffix.lower().replace(".jpeg", ".jpg")
        name = f"preview{ext}"
        if name not in PREVIEW_NAMES:
            raise PreviewError(f"{image.name}: preview must be .webp, .png or .jpg")
        tmp_out = sim_dir / (name + ".tmp")
        shutil.copyfile(image, tmp_out)
        os.replace(tmp_out, sim_dir / name)
    else:
        name = "preview.webp"
        custom = BANNERS / f"{sim_dir.name}.html"
        if custom.is_file():
            capture(custom, sim_dir / name, browser, view=BANNER_VIEW)
        else:
            capture(sim_dir / "index.html", sim_dir / name, browser, focus=True)
    for other in PREVIEW_NAMES:          # only one preview per sim
        if other != name and (sim_dir / other).exists():
            (sim_dir / other).unlink()
    return name


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_site
    ap = argparse.ArgumentParser(description="Make card preview images for sims.")
    ap.add_argument("sim", nargs="?", help="<class>/<slug>")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    a = ap.parse_args(argv)
    if not a.sim and not a.all:
        ap.error("give <class>/<slug> or --all")
    catalog = build_site.load_catalog(a.root)
    targets = [f"{s['class']}/{s['slug']}" for s in catalog.get("sims", [])] if a.all else [a.sim.strip("/")]
    ok = True
    for t in targets:
        try:
            print(f"{t}: {set_preview(a.root / t)}")
        except PreviewError as exc:
            ok = False
            print(f"{t}: FAILED ({exc})", file=sys.stderr)
    try:
        changed, _ = build_site.build(a.root)
        print("updated: " + (", ".join(changed) if changed else "(nothing changed)"))
    except build_site.CatalogError as exc:
        print(f"BUILD FAILED:\n{exc}", file=sys.stderr)
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
