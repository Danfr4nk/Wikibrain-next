import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from wikibrain.public_article import build_markdown
from wikibrain.public_release import validate
from wikibrain.public_site import Site


class PublicArticleTest(unittest.TestCase):
    def test_markdown_keeps_structure_and_blocks_source_destinations(self):
        md = build_markdown(lambda target: "/Test/entries/eligible/" if target == "eligible" else None)
        text = (
            "First paragraph with **bold** and *emphasis*.\n\n"
            "Second paragraph. [Internal](eligible) [External](https://example.test).\n\n"
            "1. one\n   - nested\n\n"
            "| Label | Value |\n| --- | ---: |\n| Test | 42 |\n\n"
            "> Excerpt\n\n```python\nvalue = 42\n```\n\n<script>unsafe()</script>"
        )
        rendered = md(text)
        for marker in ("<p>Second", "<strong>bold</strong>", "<em>emphasis</em>", "<ol>", "<ul>",
                       "<thead>", "<blockquote>", "language-python", "&lt;script&gt;", "/Test/entries/eligible/"):
            self.assertIn(marker, rendered)
        self.assertNotIn("https://example.test", rendered)
        self.assertNotIn("<script>", rendered)

        paragraph = "An example sentence explaining one part of the material. " * 28
        self.assertGreater(build_markdown(lambda _: None)(paragraph).count("<p>"), 1)

    def test_public_and_pinned_views_share_structured_records_and_stable_anchors(self):
        cites = [{"id": "cite-one", "label": "Sample source", "excerpt": None}]
        term = {"id": "topic-sample", "kind": "topic", "label": "Sample topic", "aliases": []}
        texts = [
            ("Overview", "An opening paragraph long enough for a source-derived preview to be available to readers."),
            ("Numbers", "| A | B |\n| --- | --- |\n| 1 | 2 |"),
            ("References", "- Source information"),
        ]
        records = [
            {"id": f"record-{i}", "title": title, "text": text, "coverage": "partial",
             "event_date": "2026-01-02" if i == 1 else None, "report_date": "2026-03-04" if i == 2 else None,
             "tags": [{"term": term["id"], "role": "direct"}], "citations": cites}
            for i, (title, text) in enumerate(texts, 1)
        ]
        articles = [
            {"slug": "article-one", "title": "Article One", "kind": "event", "revision": 1,
             "records": [r["id"] for r in records]},
            {"slug": "article-two", "title": "Article Two", "kind": "event", "revision": 2,
             "records": ["record-1"]},
        ]
        release = {"version": 1, "status": "published", "articles": articles, "records": records, "terms": [term]}
        snapshot = validate(release)
        with TemporaryDirectory() as parent:
            path = Path(parent) / "site"
            site = Site(path, "/Test/", release, snapshot)
            site.build()
            html = (path / "entries/article-one/index.html").read_text()
            pin = (path / site.snapshot_dir / "read/article-one/index.html").read_text()
            for content in (html, pin):
                for marker in ("wb-infobox", "article-atlas.webp", 'id="record-2"', "<table>",
                               "wb-appendix", 'datetime="2026-01-02"', "Related articles",
                               'href="#cite-cite-one"', "wb-section-link"):
                    self.assertIn(marker, content)
            self.assertIn(f'{site.snapshot_dir}read/article-two/', pin)
            data = json.loads((path / site.snapshot_dir / "articles/article-one.json").read_text())
            self.assertEqual([item["text"] for item in data["records"]], [text for _, text in texts])
            self.assertEqual(html.count('id="cite-cite-one"'), 1)
