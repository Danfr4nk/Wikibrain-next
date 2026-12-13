import contextlib
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from wikibrain.entries import entry_view, populate
from wikibrain.intake import database, ingest


class ArchiveFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "state"
        batch = self.root / "batch"
        batch.mkdir()
        data = b"The cobalt teacup was moved.\n\nIt was actually blue.\n"
        (batch / "report.md").write_bytes(data)
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps({"batch_id": "fixture", "scope": "source", "files": [{
            "path": "report.md", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "source_class": "report", "origin": "Synthetic report"
        }]}))
        assert ingest(batch, manifest, self.state)["status"] == "archived"
        self.db = self.enterContext(contextlib.closing(database(self.state)))
        self.ref = {"source_id": 1, "first": 1, "last": 1}
        self.other = {"source_id": 1, "first": 3, "last": 3}
        self.packet = {
            "detail": {"id": "cup-move", "text": "The cobalt teacup was moved.", "citations": [self.ref]},
            "evidence": [{"relation": "differs", "text": "It was actually blue.", "citation": self.other}],
            "coverage": {"status": "complete", "snapshot": "synthetic"},
            "placements": [
                {"entry_id": "cup", "title": "Cup", "kind": "object", "relation": "direct"},
                {"entry_id": "kitchen", "title": "Kitchen", "kind": "place", "relation": "indirect"},
                {"entry_id": "shelf", "title": "Shelf", "kind": "place", "relation": "unresolved"},
            ],
        }


class EntryTest(ArchiveFixture):
    def test_packet_is_inline_on_all_placements_and_retry_is_idempotent(self):
        packet_id = populate(self.db, self.packet)
        self.assertEqual(populate(self.db, self.packet), packet_id)
        direct = entry_view(self.db, "cup")["history"]
        indirect = entry_view(self.db, "kitchen")["history"]
        self.assertEqual(len(direct), 1)
        self.assertEqual(direct[0]["packet"], indirect[0]["packet"])
        self.assertEqual(direct[0]["packet"]["evidence"][0]["citation"]["passages"][0]["line_number"], 3)
        provisional = self.db.execute("SELECT id FROM entries WHERE kind='provisional'").fetchone()[0]
        self.assertEqual(entry_view(self.db, provisional)["history"][0]["packet"], direct[0]["packet"])

    def test_correction_appends_and_previous_revision_stays_readable(self):
        populate(self.db, self.packet)
        old = entry_view(self.db, "cup")
        self.packet["detail"] = {"id": "cup-color", "text": "It was actually blue.", "citations": [self.other],
                                 "corrects": "cup-move"}
        populate(self.db, self.packet)
        new = entry_view(self.db, "cup")
        self.assertEqual(len(new["history"]), 2)
        self.assertEqual(new["history"][-1]["packet"]["detail"]["corrects"], "cup-move")
        self.assertEqual(entry_view(self.db, "cup", old["revision"]), old)

    def test_bad_citation_leaves_no_entries(self):
        self.packet["evidence"][0]["citation"] = {"source_id": 1, "first": 99, "last": 99}
        with self.assertRaisesRegex(ValueError, "outside indexed source"):
            populate(self.db, self.packet)
        self.assertEqual(self.db.execute("SELECT count(*) FROM entries").fetchone()[0], 0)
