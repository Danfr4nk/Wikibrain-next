import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

from wikibrain.entries import entry_view
from wikibrain.intake import database
from wikibrain.legacy_migration import archive, convert
from wikibrain.portal import render_entry
from wikibrain.reader import context


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("mistune"),
                     "install requirements-private.txt for legacy migration tests")
class LegacyMigrationTest(unittest.TestCase):
    def test_full_text_front_matter_links_and_repeat_import(self):
        with tempfile.TemporaryDirectory() as root:
            state = Path(root) / "state"
            objects = Path(root) / "objects"
            commit = "3" * 40
            contents = {
                "wiki/people/sample-person.md": (
                    '---\ntitle: Sample person\npage_type: entity\naliases: [Sample alias]\n'
                    'tags: [archive, childhood]\n---\n# Portrait\n\n'
                    '[[second|Related article]] and **strong text**.\n\n'
                    '| A | B |\n| --- | --- |\n| C | D |\n\n'
                    '<script>void(0)</script>\n'
                ).encode(),
                "wiki/people/second.md": b"# Second\n\nOriginal paragraph.\n",
                "wiki/people/example.webp": b"synthetic attachment bytes",
            }
            acquisition = {"pins": {"wikibrain": commit}, "assets_and_candidates": []}
            for path, payload in contents.items():
                blob = hashlib.sha1(f"blob {len(payload)}\0".encode() + payload).hexdigest()
                target = objects / blob[:2] / blob
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
                acquisition["assets_and_candidates"].append({
                    "repo": "wikibrain", "commit": commit, "git_blob": blob, "path": path,
                    "status": "verified", "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
                })
            receipt, by_path = archive(state, acquisition, objects)
            db = database(state)
            self.addCleanup(db.close)
            mapping, packets = convert(db, state, receipt, by_path)
            self.assertEqual(convert(db, state, receipt, by_path), (mapping, packets))
            self.assertEqual(receipt["archived_files"], 3)
            self.assertEqual(len(mapping), 2)
            view = entry_view(db, "sample-person")
            self.assertEqual(view["kind"], "person")
            result = context(db, "sample-person", budget=20000)
            details = [item["packet"]["detail"] for item in result["records"]]
            self.assertEqual(details[0]["legacy"]["front_matter"]["tags"], ["archive", "childhood"])
            self.assertEqual(details[1]["text"], contents["wiki/people/sample-person.md"].decode().split("---\n", 2)[2].rstrip("\n"))
            self.assertEqual(len(view["history"]), 2)
            self.assertEqual(details[1]["citations"][0]["first"], 7)
            page = render_entry(db, view, "article", False)
            self.assertIn('<a href="/entries/second">Related article</a>', page)
            self.assertIn("<strong>strong text</strong>", page)
            self.assertIn("<table>", page)
            self.assertIn("&lt;script&gt;", page)
            self.assertNotIn("<script>void", page)
