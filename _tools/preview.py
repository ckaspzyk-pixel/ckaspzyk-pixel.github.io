"""Make the card banner image (preview.webp) for a sim by screenshotting it in headless Chrome.

Usage:  python _tools/preview.py grade-12-physics/my-sim [--root SITE_DIR]
        python _tools/preview.py --all            (every sim in the catalog)

The sim is rendered at 1440x900 with "prefers-reduced-motion" on, so animations that
build up over time are shown in their finished state, then saved at half size as WebP.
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


def capture(sim_html: Path, out: Path, browser: str | None = None, timeout: int = 120) -> Path:
    """Screenshot sim_html into out (.webp). Raises PreviewError if it cannot."""
    browser = browser or find_browser()
    if not browser:
        raise PreviewError("no Chrome/Edge found for screenshots")
    with tempfile.TemporaryDirectory() as tmp:
        shot = Path(tmp) / "shot.webp"
        cmd = [browser, "--headless=new", "--hide-scrollbars", "--window-size=1440,900",
               "--force-device-scale-factor=0.5", "--virtual-time-budget=8000",
               "--force-prefers-reduced-motion", "--no-first-run", "--no-default-browser-check",
               f"--user-data-dir={Path(tmp) / 'profile'}", f"--screenshot={shot}", sim_html.resolve().as_uri()]
        try:
            subprocess.run(cmd, capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PreviewError(f"browser failed: {exc}")
        if not shot.is_file() or shot.stat().st_size < 1000:
            raise PreviewError("browser produced no screenshot")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out.with_name(out.name + ".tmp")
        shutil.copyfile(shot, tmp_out)
        os.replace(tmp_out, out)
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
        capture(sim_dir / "index.html", sim_dir / name, browser)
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
