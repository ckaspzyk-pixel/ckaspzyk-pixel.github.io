"""Tests for build_site.py and add_sim.py.  Run:  python -m unittest discover -s _tools -v"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import add_sim  # noqa: E402
import build_site  # noqa: E402

SIM = "<!DOCTYPE html><html><head><title>Projectile Motion</title>" \
      "<meta name=\"description\" content=\"Launch a ball &amp; watch it fly.\"></head><body><canvas></canvas></body></html>"


class SiteTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "site"
        self.root.mkdir()
        shutil.copy(HERE.parent / "_catalog.json", self.root / "_catalog.json")
        catalog = json.loads((self.root / "_catalog.json").read_text(encoding="utf-8"))
        catalog["sims"] = []
        (self.root / "_catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
        self.inbox = self.tmp / "inbox"
        for c in catalog["classes"]:
            (self.inbox / c["slug"]).mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def drop(self, cls: str, name: str, content: str = SIM) -> Path:
        p = self.inbox / cls / name
        p.write_text(content, encoding="utf-8")
        return p

    def catalog(self) -> dict:
        return json.loads((self.root / "_catalog.json").read_text(encoding="utf-8"))


class BuildTests(SiteTestCase):
    def test_builds_home_and_all_class_pages(self):
        changed, warnings = build_site.build(self.root)
        self.assertEqual(sorted(changed), sorted(
            ["index.html", "grade-12-physics/index.html", "grade-11-physics/index.html", "grade-10-science/index.html"]))
        self.assertEqual(warnings, [])
        home = (self.root / "index.html").read_text(encoding="utf-8")
        for slug in ("grade-12-physics/", "grade-11-physics/", "grade-10-science/"):
            self.assertIn(f'href="{slug}"', home)
        self.assertIn("No simulations yet", (self.root / "grade-10-science/index.html").read_text(encoding="utf-8"))

    def test_deterministic_and_idempotent(self):
        build_site.build(self.root)
        first = (self.root / "index.html").read_bytes()
        changed, _ = build_site.build(self.root)
        self.assertEqual(changed, [])
        self.assertEqual(first, (self.root / "index.html").read_bytes())

    def test_no_external_urls_in_generated_pages(self):
        add_sim.add_sim(self.drop("grade-11-physics", "Proj.html"), self.root, today="2026-11-30")
        for p in [self.root / "index.html", self.root / "grade-11-physics/index.html"]:
            text = p.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r'(src|href)="(https?:)?//', text), p)

    def test_missing_sim_folder_fails_build(self):
        cat = self.catalog()
        cat["sims"].append({"class": "grade-11-physics", "slug": "ghost", "title": "Ghost", "added": "2026-11-30"})
        (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
        with self.assertRaises(build_site.CatalogError) as ctx:
            build_site.build(self.root)
        self.assertIn("ghost/index.html does not exist", str(ctx.exception))

    def test_bad_slug_fails_build(self):
        cat = self.catalog()
        (self.root / "grade-11-physics/Bad Name").mkdir(parents=True)
        (self.root / "grade-11-physics/Bad Name/index.html").write_text("x", encoding="utf-8")
        cat["sims"].append({"class": "grade-11-physics", "slug": "Bad Name", "title": "B"})
        (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
        with self.assertRaises(build_site.CatalogError):
            build_site.build(self.root)

    def test_orphan_folder_warns(self):
        (self.root / "grade-12-physics/stray").mkdir(parents=True)
        _, warnings = build_site.build(self.root)
        self.assertTrue(any("stray" in w for w in warnings))

    def test_html_is_escaped(self):
        add_sim.add_sim(self.drop("grade-11-physics", "x.html"), self.root, title="<b>Hi</b>", today="2026-11-30")
        text = (self.root / "grade-11-physics/index.html").read_text(encoding="utf-8")
        self.assertIn("&lt;b&gt;Hi&lt;/b&gt;", text)
        self.assertNotIn("<b>Hi</b>", text)

    def test_hidden_sim_not_listed_but_folder_kept(self):
        add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, today="2026-11-30")
        cat = self.catalog()
        cat["sims"][0]["hidden"] = True
        (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
        build_site.build(self.root)
        self.assertNotIn('href="proj/"', (self.root / "grade-11-physics/index.html").read_text(encoding="utf-8"))
        self.assertTrue((self.root / "grade-11-physics/proj/index.html").is_file())

    def test_units_group_sims(self):
        add_sim.add_sim(self.drop("grade-11-physics", "a.html"), self.root, unit="Kinematics", today="2026-11-30")
        text = (self.root / "grade-11-physics/index.html").read_text(encoding="utf-8")
        self.assertIn('<h2 class="unit">Kinematics</h2>', text)


class AddSimTests(SiteTestCase):
    def test_add_copies_unchanged_records_and_moves_original(self):
        src = self.drop("grade-11-physics", "Projectile Motion.html")
        r = add_sim.add_sim(src, self.root, today="2026-11-30")
        self.assertEqual(r["action"], "added")
        self.assertEqual(r["url"], "https://ckaspzyk-pixel.github.io/grade-11-physics/projectile-motion/")
        dest = self.root / "grade-11-physics/projectile-motion/index.html"
        self.assertEqual(dest.read_text(encoding="utf-8"), SIM)
        self.assertFalse(src.exists())
        self.assertTrue((self.inbox / "processed/2026-11-30-grade-11-physics-Projectile Motion.html").is_file())
        entry = self.catalog()["sims"][0]
        self.assertEqual(entry["title"], "Projectile Motion")
        self.assertEqual(entry["description"], "Launch a ball & watch it fly.")
        page = (self.root / "grade-11-physics/index.html").read_text(encoding="utf-8")
        self.assertIn('href="projectile-motion/"', page)
        self.assertIn('data-added="2026-11-30"', page)
        self.assertIn("1 simulation", (self.root / "index.html").read_text(encoding="utf-8"))

    def test_update_keeps_url_and_added_date(self):
        add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, description="Mine", today="2026-11-01")
        r = add_sim.add_sim(self.drop("grade-11-physics", "proj.html", SIM.replace("<canvas>", "<canvas id=v2>")),
                            self.root, today="2026-11-30")
        self.assertEqual(r["action"], "updated")
        sims = self.catalog()["sims"]
        self.assertEqual(len(sims), 1)
        self.assertEqual((sims[0]["added"], sims[0]["updated"], sims[0]["description"]), ("2026-11-01", "2026-11-30", "Mine"))
        self.assertIn("v2", (self.root / "grade-11-physics/proj/index.html").read_text(encoding="utf-8"))
        self.assertTrue((self.inbox / "processed/2026-11-30-grade-11-physics-proj.html").is_file())

    def test_duplicate_processed_name_gets_suffix(self):
        add_sim.add_sim(self.drop("grade-11-physics", "p.html"), self.root, today="2026-11-30")
        add_sim.add_sim(self.drop("grade-11-physics", "p.html"), self.root, today="2026-11-30")
        self.assertTrue((self.inbox / "processed/2026-11-30-grade-11-physics-p-2.html").is_file())

    def test_rejects_front_matter_unknown_class_bad_slug_non_html(self):
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "fm.html", "---\nx: 1\n---\n<html></html>"), self.root)
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "a.html"), self.root, cls="grade-9")
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "b.html"), self.root, slug="Bad_Slug")
        txt = self.inbox / "grade-11-physics/notes.txt"
        txt.write_text("<html>", encoding="utf-8")
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(txt, self.root)
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "plain.html", "just text"), self.root)
        self.assertEqual(self.catalog()["sims"], [])

    def test_keep_and_outside_inbox_do_not_move(self):
        src = self.drop("grade-10-science", "k.html")
        add_sim.add_sim(src, self.root, keep=True, today="2026-11-30")
        self.assertTrue(src.exists())
        outside = self.tmp / "elsewhere.html"
        outside.write_text(SIM, encoding="utf-8")
        add_sim.add_sim(outside, self.root, cls="grade-10-science", today="2026-11-30")
        self.assertTrue(outside.exists())

    def test_slugify(self):
        self.assertEqual(add_sim.slugify("Snell's Law (v2) Ünit"), "snell-s-law-v2-unit")


if __name__ == "__main__":
    unittest.main()
