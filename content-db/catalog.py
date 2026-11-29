"""Build and refresh the public Fate Atlas content catalog without service credentials."""
import argparse
import hashlib
import json
import re
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

ORIGIN = "https://fateatlas.net"
SITE_INFO = ORIGIN + "/site-info.json"
SITEMAP = ORIGIN + "/sitemap.xml"
METHODS = dict(tarot="europe", ziwei="china", bazi="china", chenggu="china", huangji="china",
               omikuji="japan", runes="nordic", vedic="india")
SOURCE_PATH = re.compile(re.escape(ORIGIN) + r"/sources/[a-z0-9]+(?:-[a-z0-9]+)*(?:[.]html)?")
APP_ID = 1178698068
ROOT = Path(__file__).resolve().parent
MAX_BODY = 2_000_000


def field(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 1500
            or any(ord(c) < 32 and c not in "\n\r\t" for c in value)):
        raise ValueError("Invalid public text field")
    return value.strip()


def ordered_unique(rows, key):
    result = sorted(rows, key=lambda item: item[key])
    if len(result) != len({item[key] for item in result}):
        raise ValueError(f"Duplicate {key} in public catalog")
    return result


def public_projection(raw):
    # Never persist the upstream payload or unrelated fields such as support, filings, accounts or legal.
    if raw["url"] not in {ORIGIN, ORIGIN + "/"}:
        raise ValueError("Unexpected site identity")
    sources = []
    for item in raw["sources"]:
        url = field(item["url"])
        if not SOURCE_PATH.fullmatch(url):
            raise ValueError("Unexpected source URL")
        modified = item.get("dateModified")
        if modified is not None and date.fromisoformat(modified).isoformat() != modified:
            raise ValueError("Source date must be YYYY-MM-DD")
        sources.append(dict(url=url, name=field(item["name"]), description=field(item["description"]),
                            **({"dateModified": modified} if modified else {})))
    sources = ordered_unique(sources, "url")
    known_sources = {s["url"] for s in sources}
    if not known_sources:
        raise ValueError("Empty source catalog")
    methods = []
    for item in raw["methods"]:
        key = item["id"]
        url = ORIGIN + "/" + key
        if (item["region"] != METHODS.get(key) or key not in METHODS or item["url"] != url
                or item["englishUrl"] != url + "?lang=en"):
            raise ValueError("Unexpected method or method URL")
        links = item["relatedSources"]
        if not isinstance(links, list) or len(links) != len(set(links)) or set(links) - known_sources:
            raise ValueError("Invalid method-to-source links")
        answers = [{key: field(row[key]) for key in ("q", "a", "enQ", "enA")} for row in item["answers"]]
        answers = ordered_unique(answers, "q")
        if len({row["enQ"] for row in answers}) != len(answers):
            raise ValueError("Duplicate English question")
        methods.append(dict(id=key, name=field(item["name"]), url=url, englishUrl=item["englishUrl"],
                            region=METHODS[key], intro=field(item["intro"]), answers=answers,
                            relatedSources=sorted(links)))
    methods = ordered_unique(methods, "id")
    if {m["id"] for m in methods} != METHODS.keys():
        raise ValueError("Incomplete methods catalog")
    return dict(schema=1, url=ORIGIN, methods=methods, sources=sources)


def strict_catalog(data):
    clean = public_projection(data)
    if clean != data:
        raise ValueError("Committed catalog has unknown or noncanonical fields; regenerate by projection")
    return clean


def validate_sitemap(xml, catalog):
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    # The official endpoint never needs a DTD, external entities or processing instructions.
    if b"<!" in xml:
        raise ValueError("Sitemap contains unsupported declarations")
    root = ElementTree.fromstring(xml)
    if root.tag != ns + "urlset":
        raise ValueError("Unexpected sitemap document")
    urls = {}
    for element in root.findall(ns + "url"):
        url = element.findtext(ns + "loc")
        if url in urls:
            raise ValueError("Sitemap has a duplicate URL")
        urls[url] = element.findtext(ns + "lastmod")
    for source in catalog["sources"]:
        url = source["url"]
        if url not in urls or source.get("dateModified") not in (None, urls[url]):
            raise ValueError(f"Missing URL or mismatched content date in sitemap: {url}")
    for method in catalog["methods"]:
        if not {method["url"], method["englishUrl"]}.issubset(urls):
            raise ValueError(f"Missing method in sitemap: {method['id']}")


def serialize(catalog):
    return (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def atomic_bytes(out, data):
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as f:
        pending = Path(f.name)
        try:
            f.write(data)
            f.close()
            pending.replace(out)
        finally:
            pending.unlink(missing_ok=True)


def build(catalog, out):
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        with sqlite3.connect(out.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            if conn.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
                raise ValueError("Refusing to replace a database outside this catalog")
    with tempfile.TemporaryDirectory(dir=out.parent) as staging:
        pending = Path(staging) / "index.sqlite"
        db = sqlite3.connect(pending)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
            with db:
                db.executemany("INSERT INTO metadata VALUES (?, ?)",
                               [("origin", ORIGIN), ("schema_version", "1"),
                                ("catalog_sha256", hashlib.sha256(serialize(catalog)).hexdigest())])
                db.executemany("INSERT INTO sources VALUES (?, ?, ?, ?)", [
                    (s["url"], s["name"], s["description"], s.get("dateModified")) for s in catalog["sources"]
                ])
                for m in catalog["methods"]:
                    db.execute("INSERT INTO methods VALUES (?, ?, ?, ?, ?, ?)",
                               tuple(m[key] for key in ("id", "name", "url", "englishUrl", "region", "intro")))
                    db.executemany("INSERT INTO method_sources VALUES (?, ?)",
                                   [(m["id"], url) for url in m["relatedSources"]])
                    db.executemany("INSERT INTO answers VALUES (?, ?, ?, ?)", [
                        (m["id"], lang, a[q], a[k]) for a in m["answers"]
                        for lang, q, k in (("zh-Hans", "q", "a"), ("en", "enQ", "enA"))
                    ])
                if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute(
                        "PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("SQLite integrity validation failed")
                counts = {table: db.execute("SELECT count(*) FROM " + table).fetchone()[0]
                          for table in ("methods", "sources", "method_sources", "answers")}
        finally:
            db.close()
        pending.replace(out)
    return counts


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, media):
    with build_opener(NoRedirect).open(Request(url, headers={
            "Accept": media, "User-Agent": "FateAtlasPublicCatalog/1.0"}), timeout=20) as response:
        if response.headers.get_content_type() != media:
            raise ValueError(f"Unexpected content type at {url}")
        payload = response.read(MAX_BODY + 1)
        if len(payload) > MAX_BODY:
            raise ValueError(f"Payload too large at {url}")
        return payload


def changes(before, after):
    def report(group, key):
        a = {entry[key]: entry for entry in before[group]}
        b = {entry[key]: entry for entry in after[group]}
        return dict(added=sorted(b.keys() - a.keys()), removed=sorted(a.keys() - b.keys()),
                    changed=sorted(k for k in a.keys() & b.keys() if a[k] != b[k]))
    return dict(methods=report("methods", "id"), sources=report("sources", "url"))


def decode(path):
    return json.loads(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    compile_catalog = sub.add_parser("build")
    compile_catalog.add_argument("--input", type=Path, default=ROOT / "catalog.json")
    compile_catalog.add_argument("--db", type=Path, required=True)
    for action in ("import-public", "refresh"):
        refresh = sub.add_parser(action)
        refresh.add_argument("--output", type=Path, required=True)
        if action == "import-public":
            refresh.add_argument("--site-info", type=Path, required=True)
            refresh.add_argument("--sitemap", type=Path, required=True)
        else:
            refresh.add_argument("--baseline", type=Path, default=ROOT / "catalog.json")
    args = parser.parse_args()
    if args.action == "build":
        counts = build(strict_catalog(decode(args.input)), args.db)
        print(json.dumps(counts))
        return
    if args.action == "import-public":
        raw, xml = decode(args.site_info), args.sitemap.read_bytes()
    else:
        if args.baseline.resolve() == args.output.resolve():
            raise ValueError("Write a candidate file before replacing the committed baseline")
        baseline = strict_catalog(decode(args.baseline))
        raw, xml = json.loads(fetch(SITE_INFO, "application/json")), fetch(SITEMAP, "application/xml")
    catalog = public_projection(raw)
    validate_sitemap(xml, catalog)
    if args.action == "refresh":
        print(json.dumps(changes(baseline, catalog), ensure_ascii=False))
    atomic_bytes(args.output, serialize(catalog))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, ElementTree.ParseError) as exc:
        sys.exit(f"Catalog error: {exc}")
