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
import preview  # noqa: E402

SIM = "<!DOCTYPE html><html><head><title>Projectile Motion</title>" \
      "<meta name=\"description\" content=\"Launch a ball &amp; watch it fly.\"></head><body><canvas></canvas></body></html>"


def fake_capture(sim_html, out, browser=None, timeout=120, **kw):
    out.write_bytes(b"RIFF" + b"\0" * 2000)
    return out


def failing_capture(sim_html, out, browser=None, timeout=120, **kw):
    raise preview.PreviewError("no Chrome/Edge found for screenshots")


class SiteTestCase(unittest.TestCase):
    def setUp(self):
        self._real_capture = preview.capture
        preview.capture = fake_capture          # never launch a real browser in tests
        self.addCleanup(setattr, preview, "capture", self._real_capture)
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


class ReviewRegressionTests(SiteTestCase):
    """Regression tests for reviewer findings M1-M4, L1-L4, L6, L8 (2026-11-30)."""

    def sim_bytes(self, cls, slug):
        return (self.root / cls / slug / "index.html").read_text(encoding="utf-8")

    def test_m1_different_file_same_slug_refused_without_update(self):
        add_sim.add_sim(self.drop("grade-11-physics", "Projectile Motion.html"), self.root, today="2026-11-30")
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "projectile_motion.html", SIM.replace("canvas", "svg")),
                            self.root, today="2026-11-30")
        self.assertIn("<canvas>", self.sim_bytes("grade-11-physics", "projectile-motion"))
        r = add_sim.add_sim(self.inbox / "grade-11-physics/projectile_motion.html", self.root, update=True, today="2026-11-30")
        self.assertEqual(r["action"], "updated")
        self.assertIn("<svg>", self.sim_bytes("grade-11-physics", "projectile-motion"))

    def test_m2_same_file_name_updates_with_custom_slug_and_rename_never_overwrites(self):
        add_sim.add_sim(self.drop("grade-11-physics", "Proj v3.html"), self.root, slug="proj", today="2026-11-01")
        r = add_sim.add_sim(self.drop("grade-11-physics", "Proj v3.html", SIM.replace("canvas", "svg")), self.root, today="2026-11-30")
        self.assertEqual((r["action"], r["slug"]), ("updated", "proj"))
        # A browser rename is a different file: it never overwrites; it becomes its own sim.
        r = add_sim.add_sim(self.drop("grade-11-physics", "Proj v3 (1).html"), self.root, today="2026-11-30")
        self.assertEqual((r["action"], r["slug"]), ("added", "proj-v3-1"))
        self.assertIn("<svg>", self.sim_bytes("grade-11-physics", "proj"))

    def test_m3_wrong_case_folder_is_an_error(self):
        add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, today="2026-11-30")
        (self.root / "grade-11-physics/proj").rename(self.root / "grade-11-physics/Proj")
        with self.assertRaises(build_site.CatalogError) as ctx:
            build_site.build(self.root)
        self.assertIn("must be named exactly 'proj'", str(ctx.exception))

    def test_m3_add_into_wrong_case_existing_folder_refused(self):
        (self.root / "grade-11-physics/Proj").mkdir(parents=True)
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, today="2026-11-30")

    def test_m3_wrong_case_index_file_is_an_error(self):
        add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, today="2026-11-30")
        p = self.root / "grade-11-physics/proj/index.html"
        p.rename(p.with_name("tmp.html"))
        p.with_name("tmp.html").rename(p.with_name("INDEX.HTML"))
        with self.assertRaises(build_site.CatalogError):
            build_site.build(self.root)

    def test_m4_broken_site_refused_before_any_write(self):
        add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, today="2026-11-30")
        cat = self.catalog()
        cat["sims"].append({"class": "grade-11-physics", "slug": "ghost", "title": "Ghost"})
        (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
        before_cat = (self.root / "_catalog.json").read_bytes()
        src = self.drop("grade-11-physics", "proj.html", SIM.replace("canvas", "svg"))
        with self.assertRaises(build_site.CatalogError):
            add_sim.add_sim(src, self.root, today="2026-11-30")
        self.assertEqual((self.root / "_catalog.json").read_bytes(), before_cat)
        self.assertIn("<canvas>", self.sim_bytes("grade-11-physics", "proj"))
        self.assertTrue(src.exists())

    def test_m4_rollback_when_build_fails_after_write(self):
        add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, today="2026-11-30")
        before_cat = (self.root / "_catalog.json").read_bytes()
        original_build = build_site.build
        build_site.build = lambda root: (_ for _ in ()).throw(build_site.CatalogError("boom"))
        try:
            with self.assertRaises(build_site.CatalogError):
                add_sim.add_sim(self.drop("grade-11-physics", "proj.html", SIM.replace("canvas", "svg")), self.root)
            with self.assertRaises(build_site.CatalogError):
                add_sim.add_sim(self.drop("grade-11-physics", "brand-new.html"), self.root)
        finally:
            build_site.build = original_build
        self.assertEqual((self.root / "_catalog.json").read_bytes(), before_cat)
        self.assertIn("<canvas>", self.sim_bytes("grade-11-physics", "proj"))
        self.assertFalse((self.root / "grade-11-physics/brand-new").exists())

    def test_l1_minimal_hand_written_entry_does_not_crash(self):
        (self.root / "grade-11-physics/proj").mkdir(parents=True)
        (self.root / "grade-11-physics/proj/index.html").write_text(SIM, encoding="utf-8")
        cat = self.catalog()
        cat["sims"].append({"class": "grade-11-physics", "slug": "proj", "title": "Proj"})
        (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
        with self.assertRaises(add_sim.AddError):   # no recorded source file: never overwrite silently
            add_sim.add_sim(self.drop("grade-11-physics", "proj.html"), self.root, today="2026-11-30")
        r = add_sim.add_sim(self.inbox / "grade-11-physics/proj.html", self.root, update=True, today="2026-11-30")
        self.assertEqual(r["action"], "updated")
        self.assertEqual(self.catalog()["sims"][0]["source"], "proj.html")

    def test_l2_description_with_apostrophe(self):
        add_sim.add_sim(self.drop("grade-11-physics", "s.html",
                                  "<html><head><meta name=\"description\" content=\"Snell's law demo\"></head></html>"),
                        self.root, today="2026-11-30")
        self.assertEqual(self.catalog()["sims"][0]["description"], "Snell's law demo")

    def test_l3_ungrouped_sims_render_before_units(self):
        add_sim.add_sim(self.drop("grade-11-physics", "a.html"), self.root, unit="Kinematics", today="2026-11-30")
        add_sim.add_sim(self.drop("grade-11-physics", "b.html"), self.root, today="2026-11-30")
        text = (self.root / "grade-11-physics/index.html").read_text(encoding="utf-8")
        self.assertLess(text.index('href="b/"'), text.index("Kinematics"))

    def test_l4_wrong_types_and_bom_catalog(self):
        add_sim.add_sim(self.drop("grade-11-physics", "a.html"), self.root, today="2026-11-30")
        for bad in ({"added": 20261130}, {"hidden": "false"}, {"slug": 5}):
            cat = self.catalog()
            cat["sims"][0].update(bad)
            (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
            with self.assertRaises(build_site.CatalogError, msg=bad):
                build_site.build(self.root)
            cat["sims"][0].update({"added": "2026-11-30", "hidden": False, "slug": "a"})
            (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
        (self.root / "_catalog.json").write_text(json.dumps(self.catalog()), encoding="utf-8-sig")
        build_site.build(self.root)

    def test_l6_processed_file_refused(self):
        src = self.drop("grade-11-physics", "z.html")
        add_sim.add_sim(src, self.root, today="2026-11-30")
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.inbox / "processed/2026-11-30-grade-11-physics-z.html", self.root, cls="grade-11-physics")

    def test_l8_reserved_windows_names_rejected(self):
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "c.html"), self.root, slug="con")


    def test_n1_numbered_files_are_separate_sims(self):
        add_sim.add_sim(self.drop("grade-11-physics", "Unit 3 Lab (1).html"), self.root, today="2026-11-30")
        r = add_sim.add_sim(self.drop("grade-11-physics", "Unit 3 Lab (2).html", SIM.replace("canvas", "svg")),
                            self.root, today="2026-11-30")
        self.assertEqual(r["action"], "added")
        self.assertIn("<canvas>", self.sim_bytes("grade-11-physics", "unit-3-lab-1"))
        self.assertIn("<svg>", self.sim_bytes("grade-11-physics", "unit-3-lab-2"))

    def test_n2_explicit_slug_of_other_sim_requires_update(self):
        add_sim.add_sim(self.drop("grade-11-physics", "Waves.html"), self.root, today="2026-11-30")
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "Optics.html", SIM.replace("canvas", "svg")),
                            self.root, slug="waves", today="2026-11-30")
        self.assertIn("<canvas>", self.sim_bytes("grade-11-physics", "waves"))
        add_sim.add_sim(self.inbox / "grade-11-physics/Optics.html", self.root, slug="waves", update=True, today="2026-11-30")
        self.assertEqual(self.catalog()["sims"][0]["source"], "Optics.html")

    def test_n3_same_source_cannot_create_second_sim(self):
        add_sim.add_sim(self.drop("grade-11-physics", "Sim.html"), self.root, today="2026-11-30")
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "Sim.html"), self.root, slug="sim-v2", today="2026-11-30")
        self.assertEqual([s["slug"] for s in self.catalog()["sims"]], ["sim"])

    def test_n3_duplicate_sources_in_catalog_fail_validation(self):
        add_sim.add_sim(self.drop("grade-11-physics", "a.html"), self.root, today="2026-11-30")
        add_sim.add_sim(self.drop("grade-11-physics", "b.html"), self.root, today="2026-11-30")
        cat = self.catalog()
        cat["sims"][1]["source"] = "A.html"
        (self.root / "_catalog.json").write_text(json.dumps(cat), encoding="utf-8")
        with self.assertRaises(build_site.CatalogError):
            build_site.build(self.root)


    def test_uncatalogued_existing_folder_not_overwritten(self):
        (self.root / "grade-11-physics/orphan").mkdir(parents=True)
        (self.root / "grade-11-physics/orphan/index.html").write_text("<html>OLD</html>", encoding="utf-8")
        with self.assertRaises(add_sim.AddError):
            add_sim.add_sim(self.drop("grade-11-physics", "Orphan.html"), self.root, today="2026-11-30")
        self.assertEqual(self.sim_bytes("grade-11-physics", "orphan"), "<html>OLD</html>")
        r = add_sim.add_sim(self.inbox / "grade-11-physics/Orphan.html", self.root, update=True, today="2026-11-30")
        self.assertEqual(r["slug"], "orphan")

    def test_update_with_renamed_file_rewrites_source(self):
        add_sim.add_sim(self.drop("grade-11-physics", "Waves.html"), self.root, today="2026-11-30")
        add_sim.add_sim(self.drop("grade-11-physics", "Waves v2.html"), self.root, slug="waves", update=True, today="2026-11-30")
        self.assertEqual(self.catalog()["sims"][0]["source"], "Waves v2.html")
        r = add_sim.add_sim(self.drop("grade-11-physics", "Waves v2.html"), self.root, today="2026-11-30")
        self.assertEqual((r["action"], r["slug"]), ("updated", "waves"))


class PreviewTests(SiteTestCase):
    def page(self):
        return (self.root / "grade-12-physics/index.html").read_text(encoding="utf-8")

    def test_add_makes_screenshot_banner(self):
        r = add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, today="2026-11-30")
        self.assertEqual(r["preview"], "preview.webp")
        self.assertTrue((self.root / "grade-12-physics/lab/preview.webp").is_file())
        self.assertIn('<img src="lab/preview.webp?v=2026-11-30" alt=""', self.page())
        self.assertNotIn('class="band"', self.page())

    def test_screenshot_failure_still_publishes_without_banner(self):
        preview.capture = failing_capture
        r = add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, today="2026-11-30")
        self.assertIsNone(r["preview"])
        self.assertTrue(any("no preview image" in w for w in r["warnings"]))
        self.assertIn('href="lab/"', self.page())
        self.assertIn('class="band"', self.page())

    def test_teacher_image_replaces_screenshot(self):
        add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, today="2026-11-01")
        img = self.tmp / "pic.PNG"
        img.write_bytes(b"\x89PNG" + b"\0" * 100)
        add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, preview=img, today="2026-11-30")
        d = self.root / "grade-12-physics/lab"
        self.assertTrue((d / "preview.png").is_file())
        self.assertFalse((d / "preview.webp").exists())
        self.assertIn('lab/preview.png?v=2026-11-30', self.page())

    def test_no_preview_flag_and_wrong_case_ignored(self):
        add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, make_preview=False, today="2026-11-30")
        (self.root / "grade-12-physics/lab/PREVIEW.WEBP").write_bytes(b"x")
        build_site.build(self.root)
        self.assertNotIn("<img", self.page())

    def test_bad_preview_type_rejected_but_sim_published(self):
        img = self.tmp / "pic.gif"
        img.write_bytes(b"GIF89a")
        r = add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, preview=img, today="2026-11-30")
        self.assertIsNone(r["preview"])
        self.assertIn('href="lab/"', self.page())

    def _record_captures(self):
        calls = []

        def recording_capture(sim_html, out, browser=None, timeout=120, **kw):
            calls.append((Path(sim_html), kw))
            return fake_capture(sim_html, out)
        preview.capture = recording_capture
        return calls

    def test_sim_banner_uses_figure_focus(self):
        calls = self._record_captures()
        add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, today="2026-11-30")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0].name, "index.html")
        self.assertTrue(calls[0][1].get("focus"))

    def test_hand_made_banner_page_used_when_present(self):
        calls = self._record_captures()
        custom = preview.BANNERS / "zz-test-only-banner.html"
        custom.write_text("<html><body>banner</body></html>", encoding="utf-8")
        self.addCleanup(custom.unlink)
        add_sim.add_sim(self.drop("grade-12-physics", "lab.html"), self.root, slug="zz-test-only-banner", today="2026-11-30")
        self.assertEqual(calls[0][0], custom)
        self.assertFalse(calls[0][1].get("focus"))
        self.assertEqual(calls[0][1].get("view"), preview.BANNER_VIEW)


class FocusScriptTests(unittest.TestCase):
    def test_inject_goes_before_last_body_close(self):
        out = preview.inject_focus("<html><BODY><p>a</p></BODY></html>", "run()")
        self.assertTrue(out.endswith("<script>\nrun()\n</script>\n</BODY></html>"))

    def test_inject_appends_without_body_and_escapes_script_close(self):
        out = preview.inject_focus("<p>a</p>", "x = '</script>'")
        self.assertEqual(out, "<p>a</p><script>\nx = '<\\/script>'\n</script>\n")

    def test_focus_script_ships_with_tools(self):
        self.assertTrue(preview.FOCUS_JS.is_file())
        self.assertIn("data-banner-focus", preview.FOCUS_JS.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
