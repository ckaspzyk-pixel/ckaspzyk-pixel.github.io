"""Publish (or update) one HTML sim into a class, then rebuild the landing pages.

Usage:
  python _tools/add_sim.py PATH/TO/sim.html [--class grade-11-physics] [--slug name]
                           [--title "..."] [--description "..."] [--unit "..."] [--keep]

- If --class is omitted, the file's parent folder name is used (inbox/<class>/sim.html).
- If --slug is omitted, it is made from the file name ("Projectile Motion.html" -> projectile-motion).
- An existing class/slug is an UPDATE: the file is replaced, the URL stays the same.
- A file inside the project's inbox/ is moved to inbox/processed/ afterwards (unless --keep).
Commit and push are done separately.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_site  # noqa: E402

SITE_URL = "https://ckaspzyk-pixel.github.io"


class AddError(Exception):
    pass


def slugify(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def sniff(path: Path) -> tuple[bytes, str]:
    if path.suffix.lower() not in {".html", ".htm"}:
        raise AddError(f"{path.name}: only .html files are supported")
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace")
    stripped = text.lstrip("﻿")
    if stripped.startswith("---"):
        raise AddError(f"{path.name}: file starts with '---', which GitHub Pages (Jekyll) would treat as front matter")
    if not re.search(r"<(!doctype\s+html|html|body|script|canvas|svg)\b", text, re.I):
        raise AddError(f"{path.name}: does not look like an HTML page")
    return data, text


def meta_from_html(text: str) -> tuple[str, str]:
    t = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    d = re.search(r"<meta\s+[^>]*name=[\"']description[\"'][^>]*>", text, re.I)
    title = html.unescape(re.sub(r"\s+", " ", t.group(1))).strip() if t else ""
    desc = ""
    if d:
        c = re.search(r"content=[\"']([^\"']*)[\"']", d.group(0), re.I)
        desc = html.unescape(c.group(1)).strip() if c else ""
    return title, desc


def add_sim(src: Path, root: Path, cls: str | None = None, slug: str | None = None, title: str | None = None,
            description: str | None = None, unit: str | None = None, keep: bool = False,
            today: str | None = None) -> dict:
    src, root = src.resolve(), root.resolve()
    if not src.is_file():
        raise AddError(f"{src} not found")
    today = today or dt.date.today().isoformat()
    catalog = build_site.load_catalog(root)
    class_slugs = [c["slug"] for c in catalog["classes"]]
    cls = cls or src.parent.name
    if cls not in class_slugs:
        raise AddError(f"class {cls!r} is not one of: {', '.join(class_slugs)} (use --class)")
    slug = slug or slugify(src.stem)
    if not build_site.SLUG_RE.match(slug):
        raise AddError(f"slug {slug!r} must be lowercase letters/digits separated by hyphens (use --slug)")

    data, text = sniff(src)
    html_title, html_desc = meta_from_html(text)
    sims = catalog.setdefault("sims", [])
    entry = next((s for s in sims if s["class"] == cls and s["slug"] == slug), None)
    action = "updated" if entry else "added"
    if entry is None:
        entry = {"class": cls, "slug": slug, "title": "", "description": "", "unit": "",
                 "added": today, "updated": today, "hidden": False}
        sims.append(entry)
    entry["title"] = title or entry["title"] or html_title or slug.replace("-", " ").title()
    entry["description"] = description if description is not None else (entry["description"] or html_desc)
    if unit is not None:
        entry["unit"] = unit
    entry["updated"] = today

    dest = root / cls / slug / "index.html"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    (root / "_catalog.json").write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n",
                                        encoding="utf-8", newline="\n")
    changed, warnings = build_site.build(root)

    moved_to = None
    inbox = root.parent / "inbox"
    if not keep and inbox in src.parents:
        processed = inbox / "processed"
        processed.mkdir(exist_ok=True)
        target = processed / f"{today}-{cls}-{src.name}"
        n = 2
        while target.exists():
            target = processed / f"{today}-{cls}-{src.stem}-{n}{src.suffix}"
            n += 1
        shutil.move(str(src), str(target))
        moved_to = target

    return {"action": action, "class": cls, "slug": slug, "title": entry["title"],
            "url": f"{SITE_URL}/{cls}/{slug}/", "class_url": f"{SITE_URL}/{cls}/",
            "changed": changed, "warnings": warnings, "moved_to": str(moved_to) if moved_to else None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Publish one HTML sim into a class.")
    ap.add_argument("file", type=Path)
    ap.add_argument("--class", dest="cls")
    ap.add_argument("--slug")
    ap.add_argument("--title")
    ap.add_argument("--description")
    ap.add_argument("--unit")
    ap.add_argument("--keep", action="store_true", help="do not move the source file to inbox/processed")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    a = ap.parse_args(argv)
    try:
        r = add_sim(a.file, a.root, a.cls, a.slug, a.title, a.description, a.unit, a.keep)
    except (AddError, build_site.CatalogError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for w in r["warnings"]:
        print(f"warning: {w}")
    print(f"{r['action']}: {r['title']}  ->  {r['url']}")
    print(f"class page: {r['class_url']}")
    if r["moved_to"]:
        print(f"original moved to: {r['moved_to']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
