"""The dated, readable research journal must remain accessible from both V3 entry views."""
from html.parser import HTMLParser
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1] / "docs" / "v3"


class PageLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.ids = []
        self.times = []
        self.tables = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a":
            self.links.append(attrs.get("href"))
        if tag == "time":
            self.times.append(attrs.get("datetime"))
        if tag == "table":
            self.tables += 1


def parse(path):
    parser = PageLinks()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


class ResearchJournalTests(unittest.TestCase):
    def test_journal_links_from_recap_and_research(self):
        index = (ROOT / "index.html").read_text(encoding="utf-8")
        for view in ("recap", "recherche"):
            section = index.split('id="' + view + '"', 1)[1].split("</section>", 1)[0]
            self.assertIn('href="./journal-recherche.html"', section)

    def test_journal_is_dated_with_return_and_no_real_orders(self):
        path = ROOT / "journal-recherche.html"
        page = parse(path)
        self.assertIn("./#recap", page.links)
        self.assertIn("./#recherche", page.links)
        self.assertIn("2026-12-22", page.times)
        self.assertEqual(len(page.ids), len(set(page.ids)))
        self.assertGreaterEqual(page.tables, 2)
        text = path.read_text(encoding="utf-8")
        self.assertIn("Aucun ordre réel", text)
        self.assertIn("16 semaines et 3 mois civils complets", text)
        self.assertIn("−2,84544 %", text)


if __name__ == "__main__":
    unittest.main()
