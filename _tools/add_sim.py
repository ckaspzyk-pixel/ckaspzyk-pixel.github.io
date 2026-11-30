"""Publish (or update) one HTML sim into a class, then rebuild the landing pages.

Usage:
  python _tools/add_sim.py PATH/TO/sim.html [--class grade-11-physics] [--slug name]
                           [--title "..."] [--description "..."] [--unit "..."] [--update] [--keep]

- If --class is omitted, the file's parent folder name is used (inbox/<class>/sim.html).
- An existing sim is UPDATED (same URL) when the file name matches the name it was
  first published from ("source"), or when --slug names it explicitly.
- Otherwise a slug is made from the file name ("Projectile Motion.html" -> projectile-motion).
  If that slug already belongs to a sim published from a DIFFERENT file, the command
  refuses unless --update is given (prevents silently overwriting another sim).
- Replacing a sim that was published from a DIFFERENT file name (including browser
  renames like "Sim (1).html") always requires --update, whichever way it is targeted.
- A file inside the project's inbox/ is moved to inbox/processed/ afterwards (unless --keep).
- A banner image for the class page is made by screenshotting the sim in headless Chrome
  (or use --preview picture.png; --no-preview to skip). A failed screenshot only warns.
- Nothing is changed if any step fails. Commit and push are done separately.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_site  # noqa: E402
import preview as preview_tool  # noqa: E402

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
    if text.lstrip("﻿").startswith("---"):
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
        c = re.search(r"content=([\"'])(.*?)\1", d.group(0), re.I | re.S)
        desc = html.unescape(re.sub(r"\s+", " ", c.group(2))).strip() if c else ""
    return title, desc


def atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def exact_child(folder: Path, name: str) -> None:
    """Raise if folder holds `name` under different letter case (works locally on FAT32, 404s live)."""
    if folder.is_dir():
        for existing in os.listdir(folder):
            if existing.lower() == name.lower() and existing != name:
                raise AddError(f"{folder.name}/{existing} differs only in letter case from {name!r}; "
                               "rename it to lowercase first (links are case-sensitive)")


def add_sim(src: Path, root: Path, cls: str | None = None, slug: str | None = None, title: str | None = None,
            description: str | None = None, unit: str | None = None, keep: bool = False,
            update: bool = False, today: str | None = None, preview: Path | None = None,
            make_preview: bool = True) -> dict:
    src, root = src.resolve(), root.resolve()
    if not src.is_file():
        raise AddError(f"{src} not found")
    inbox = root.parent / "inbox"
    if inbox / "processed" in src.parents:
        raise AddError(f"{src.name} is in inbox/processed (already published); copy it into inbox/<class>/ instead")
    today = today or dt.date.today().isoformat()

    catalog = build_site.load_catalog(root)
    build_site.validate(catalog, root)          # refuse to touch a site that is already broken
    class_slugs = [c["slug"] for c in catalog["classes"]]
    cls = cls or src.parent.name
    if cls not in class_slugs:
        raise AddError(f"class {cls!r} is not one of: {', '.join(class_slugs)} (use --class)")

    data, text = sniff(src)
    source = src.name
    sims = catalog.setdefault("sims", [])
    in_class = [s for s in sims if s.get("class") == cls]
    same_source = [s for s in in_class if (s.get("source") or "").lower() == source.lower()]
    if len(same_source) > 1:
        raise AddError(f"several {cls} sims were published from {source!r} "
                       f"({', '.join(s['slug'] for s in same_source)}); use --slug to choose one")
    if slug:
        entry = next((s for s in in_class if s.get("slug") == slug), None)
    elif same_source:
        entry = same_source[0]
    else:
        slug = slugify(src.stem)
        entry = next((s for s in in_class if s.get("slug") == slug), None)
    if entry is None and same_source:
        raise AddError(f"{source!r} already publishes {cls}/{same_source[0]['slug']}; rename the file to "
                       "publish it as a separate sim")
    if entry is not None:
        slug = entry["slug"]
        if (entry.get("source") or "").lower() != source.lower():
            if not update:
                raise AddError(f"{cls}/{slug} was published from {entry.get('source') or 'another file'!r}, "
                               f"not {source!r}. Use --update to replace it, or --slug with a NEW name to "
                               "publish this file separately")
            if same_source and same_source[0] is not entry:
                raise AddError(f"{source!r} already publishes {cls}/{same_source[0]['slug']}")
    err = build_site.slug_problem(slug)
    if err:
        raise AddError(f"slug {slug!r} {err} (use --slug)")
    exact_child(root / cls, slug)

    html_title, html_desc = meta_from_html(text)
    action = "updated" if entry else "added"
    if entry is None:
        entry = {"class": cls, "slug": slug, "added": today}
        sims.append(entry)
    entry["title"] = title or entry.get("title") or html_title or slug.replace("-", " ").title()
    entry["description"] = description if description is not None else (entry.get("description") or html_desc)
    entry["unit"] = unit if unit is not None else entry.get("unit", "")
    entry.setdefault("added", today)
    entry["updated"] = today
    entry["source"] = source
    entry.setdefault("hidden", False)

    dest = root / cls / slug / "index.html"
    catalog_path = root / "_catalog.json"
    old_sim = dest.read_bytes() if dest.is_file() else None
    if action == "added" and old_sim is not None and not update:
        raise AddError(f"{cls}/{slug}/index.html already exists but is not in the catalog; "
                       "use --update to replace it, or --slug to choose another name")
    folder_existed = dest.parent.exists()
    old_catalog = catalog_path.read_bytes()
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        exact_child(dest.parent, "index.html")
        atomic_write(dest, data)
        atomic_write(catalog_path, (json.dumps(catalog, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        changed, warnings = build_site.build(root)
    except BaseException:
        # Roll back so the site is exactly as it was.
        atomic_write(catalog_path, old_catalog)
        if old_sim is not None:
            atomic_write(dest, old_sim)
        elif not folder_existed:
            shutil.rmtree(dest.parent, ignore_errors=True)
        elif dest.exists():
            dest.unlink()
        try:
            build_site.build(root)
        except build_site.CatalogError:
            pass
        raise

    # Banner image: after the site is consistent, so a screenshot problem never blocks publishing.
    preview_note = None
    if preview is not None or make_preview:
        try:
            preview_note = preview_tool.set_preview(dest.parent, preview.resolve() if preview else None)
            changed2, warnings = build_site.build(root)
            changed = sorted(set(changed) | set(changed2))
        except (preview_tool.PreviewError, OSError) as exc:
            warnings = list(warnings) + [f"no preview image: {exc}"]

    moved_to = None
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
            "changed": changed, "warnings": warnings, "moved_to": str(moved_to) if moved_to else None,
            "preview": preview_note}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Publish one HTML sim into a class.")
    ap.add_argument("file", type=Path)
    ap.add_argument("--class", dest="cls")
    ap.add_argument("--slug")
    ap.add_argument("--title")
    ap.add_argument("--description")
    ap.add_argument("--unit")
    ap.add_argument("--update", action="store_true", help="allow replacing a sim published from a different file")
    ap.add_argument("--keep", action="store_true", help="do not move the source file to inbox/processed")
    ap.add_argument("--preview", type=Path, help="banner image to use instead of a screenshot")
    ap.add_argument("--no-preview", action="store_true", help="do not make a banner image")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    a = ap.parse_args(argv)
    try:
        r = add_sim(a.file, a.root, a.cls, a.slug, a.title, a.description, a.unit, a.keep, a.update,
                    preview=a.preview, make_preview=not a.no_preview)
    except (AddError, build_site.CatalogError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for w in r["warnings"]:
        print(f"warning: {w}")
    print(f"{r['action']}: {r['title']}  ->  {r['url']}")
    print(f"class page: {r['class_url']}")
    if r["preview"]:
        print(f"banner image: {r['preview']}")
    if r["moved_to"]:
        print(f"original moved to: {r['moved_to']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
