import copy
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from catalog import ROOT, build, changes, decode, public_projection, serialize, strict_catalog, validate_sitemap


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.catalog = strict_catalog(decode(ROOT / "catalog.json"))

    def sitemap(self, omit=None, override=None):
        sources = [(s["url"], s.get("dateModified")) for s in self.catalog["sources"]]
        methods = [(m[k], None) for m in self.catalog["methods"] for k in ("url", "englishUrl")]
        items = []
        for url, modified in sources + methods:
            if url == omit:
                continue
            if override and url == override[0]:
                modified = override[1]
            stamp = f"<lastmod>{modified}</lastmod>" if modified else ""
            items.append(f"<url><loc>{url}</loc>{stamp}</url>")
        return ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                + "".join(items) + "</urlset>").encode()

    def test_projection_drops_non_catalog_fields(self):
        raw = copy.deepcopy(self.catalog)
        raw["supportEmail"] = "never-copy@example.invalid"
        raw["orders"] = ["never-copy-order"]
        raw["methods"][0]["account"] = "never-copy-account"
        self.assertEqual(public_projection(raw), self.catalog)
        with self.assertRaises(ValueError):
            strict_catalog(raw)

    def test_projection_rejects_non_public_or_duplicate_urls(self):
        for url in ("https://fateatlas.net/account", "https://example.invalid/sources/guide",
                    "https://fateatlas.net/sources/guide?q=private"):
            raw = copy.deepcopy(self.catalog)
            raw["sources"][0]["url"] = url
            with self.subTest(url=url), self.assertRaises(ValueError):
                public_projection(raw)
        raw = copy.deepcopy(self.catalog)
        raw["sources"].append(raw["sources"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate url"):
            public_projection(raw)

    def test_projection_rejects_broken_method_link(self):
        raw = copy.deepcopy(self.catalog)
        raw["methods"][0]["relatedSources"].append("https://fateatlas.net/sources/deleted")
        with self.assertRaisesRegex(ValueError, "method-to-source"):
            public_projection(raw)

    def test_sitemap_rejects_missing_urls_and_stale_dates(self):
        validate_sitemap(self.sitemap(), self.catalog)
        url = next(s["url"] for s in self.catalog["sources"] if s.get("dateModified"))
        with self.assertRaises(ValueError):
            validate_sitemap(self.sitemap(omit=url), self.catalog)
        with self.assertRaises(ValueError):
            validate_sitemap(self.sitemap(override=(url, "2020-01-01")), self.catalog)

    def test_build_and_query_with_integrity_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "content.sqlite"
            counts = build(self.catalog, out)
            self.assertEqual(counts["sources"], len(self.catalog["sources"]))
            self.assertEqual(counts["answers"], sum(2 * len(m["answers"]) for m in self.catalog["methods"]))
            with sqlite3.connect(out) as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(db.execute("SELECT value FROM metadata WHERE key = 'catalog_sha256'").fetchone()[0],
                                 hashlib.sha256(serialize(self.catalog)).hexdigest())
                count = db.execute("SELECT count(*) FROM method_sources WHERE method_id = ?", ("bazi",)).fetchone()[0]
                self.assertGreater(count, 0)
            self.assertEqual(build(self.catalog, out), counts)

    def test_build_refuses_other_database(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "other.sqlite"
            with sqlite3.connect(out) as db:
                db.execute("CREATE TABLE untouched(id INTEGER)")
            before = out.read_bytes()
            with self.assertRaisesRegex(ValueError, "outside this catalog"):
                build(self.catalog, out)
            self.assertEqual(out.read_bytes(), before)

    def test_diff_reports_changed_and_removed_source(self):
        before = copy.deepcopy(self.catalog)
        after = copy.deepcopy(self.catalog)
        changed = after["sources"][0]["url"]
        after["sources"][0]["description"] = "Different."
        removed = after["sources"].pop()["url"]
        result = changes(before, after)
        self.assertEqual(result["sources"], {"added": [], "changed": [changed], "removed": [removed]})
        self.assertEqual(result["methods"]["changed"], [])


if __name__ == "__main__":
    unittest.main()
