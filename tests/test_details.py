from test_entries import ArchiveFixture
from wikibrain.details import candidates


class DetailCandidateTest(ArchiveFixture):
    def test_canonical_date_tag_claim_and_correction_remain_attributed(self):
        self.db.execute("INSERT INTO sammy_days VALUES (?, ?)", ("2026-09-09", 1))
        text = "- [event|medium] claim ID: cup-2 replaces claim cup-1. Exact words remain."
        # Add a synthetic addressed passage through the same FTS trigger.
        self.db.execute("INSERT INTO passages(source_id,line_number,text) VALUES (?,?,?)", (1, 2, text))
        item = next(row for row in candidates(self.db, "fixture") if row["citations"][0]["first"] == 2)
        self.assertEqual(item["text"], text)
        self.assertEqual(item["report_date"], "2026-09-09")
        self.assertNotIn("event_date", item)
        self.assertEqual(item["source_tag"], {"kind": "event", "confidence": "medium"})
        self.assertEqual(item["source_claim_id"], "cup-2")
        self.assertEqual(item["corrects_source_claim"], "cup-1")
