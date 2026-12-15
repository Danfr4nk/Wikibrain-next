import copy
import json
import tempfile
import unittest
from pathlib import Path

from wikibrain.classification import query, resolve, term_directory
from wikibrain.entries import populate
from wikibrain.project_public import Preview, union
from wikibrain.public_release import validate
from wikibrain.public_site import Site

from test_entries import ArchiveFixture


def example():
    terms = [
        {"id": "person-river", "label": "River", "kind": "person", "aliases": ["R"]},
        {"id": "person-robin", "label": "Robin", "kind": "person", "aliases": ["R"]},
        {"id": "event-launch", "label": "Launch", "kind": "event", "aliases": []},
        {"id": "topic-delay", "label": "Delay", "kind": "topic", "aliases": []},
    ]
    fact = {"id": "record-a", "title": "Launch delay", "text": "River described the delay.",
            "event_date": "2026-01-05", "report_date": "2026-01-06", "coverage": "partial",
            "tags": [{"term": "person-river", "role": "subject"}, {"term": "event-launch", "role": "reported_factor"},
                     {"term": "topic-delay", "role": "direct"}],
            "citations": [{"id": "cite-one", "label": "Public citation", "excerpt": "The team discussed the delay."}]}
    second = {**fact, "id": "record-b", "title": "Context", "text": "A separate exchange.", "tags": [
        {"term": "person-robin", "role": "candidate"}, {"term": "event-launch", "role": "context"}
    ]}
    return {"version": 1, "status": "published", "terms": terms, "records": [fact, second], "articles": [
        {"slug": "river", "title": "River", "kind": "person", "revision": 5, "records": ["record-a"]},
        {"slug": "launch", "title": "Launch", "kind": "event", "revision": 6, "records": ["record-a", "record-b"]},
    ]}


class PublicReleaseTest(unittest.TestCase):
    def test_conflicting_aliases_exact_record_facets_and_separate_dates(self):
        dataset = example()
        facts = dataset["records"]
        _, aliases = term_directory(dataset["terms"])
        self.assertEqual(resolve(aliases, "person", "r"), ["person-river", "person-robin"])
        self.assertEqual(query(facts, [("person-river", []), ("event-launch", ["reported_factor"])]), [facts[0]])
        self.assertEqual(query(facts, [("person-robin", []), ("topic-delay", [])]), [])
        self.assertEqual(query(facts, [("event-launch", [])], "event_date", since="2026-01-06"), [])
        self.assertEqual(query(facts, [("event-launch", [])], "report_date", since="2026-01-06"), facts)

    def test_site_base_pinned_agent_pages_and_no_archived_original(self):
        release = example()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, "release")
            snapshot = validate(release)
            Site(path, "/Wikibrain-next/", release, snapshot).build()
            self.assertTrue((path / ".nojekyll").is_file())
            main = (path / "index.html").read_text()
            self.assertIn('/Wikibrain-next/agent/', main)
            self.assertIn('/Wikibrain-next/assets/art/cold-white.png', main)
            fact = json.loads((path / "agent/snapshots" / snapshot / "records/record-a.json").read_text())
            self.assertEqual(len(fact["entries"]), 2)
            html = (path / "entries/river/index.html").read_text()
            self.assertIn("The team discussed the delay.", html)
            self.assertNotIn("Download original", html)
            index = json.loads((path / "agent/manifest.json").read_text())
            page = json.loads((path / index["record_pages"][0].removeprefix("/Wikibrain-next/")).read_text())
            self.assertEqual(page["snapshot"], snapshot)
            self.assertIsNone(page["next"])
            self.assertIn(snapshot, index["pinned"])

    def test_long_snapshot_has_a_pinned_continuation(self):
        release = example()
        for n in range(55):
            key = f"more-{n}"
            release["records"].append({**release["records"][0], "id": key})
            release["articles"][0]["records"].append(key)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, "release")
            snapshot = validate(release)
            Site(path, "/", release, snapshot).build()
            first = json.loads((path / "agent/snapshots" / snapshot / "pages/1.json").read_text())
            self.assertEqual(len(first["records"]), 50)
            self.assertEqual(first["next"], f"/agent/snapshots/{snapshot}/pages/2.json")

    def test_public_validator_rejects_internal_fields_and_restricted_values(self):
        release = example()
        for forbidden in ("/workspace/archive", "RAWLOGS", "https://example.test/archive"):
            changed = copy.deepcopy(release)
            changed["records"][0]["text"] = forbidden
            with self.subTest(forbidden=forbidden), self.assertRaises(ValueError):
                validate(changed)
        release["records"][0]["text"] = "At 88 Orchard Lane, call (555) 123-4567."
        validate(release)
        release["records"][0]["citations"][0]["raw_path"] = "hidden/report.md"
        with self.assertRaises(ValueError):
            validate(release)


class PrivateProjectionTest(ArchiveFixture):
    def test_revision_bound_excerpts_and_cumulative_limit(self):
        packet = populate(self.db, self.packet)
        revision = self.db.execute("SELECT id FROM entry_revisions WHERE entry_id='cup'").fetchone()[0]
        table = {}
        publisher = Preview(self.state, self.db, {"identifier_key": "ab" * 32, "blocked_terms": ["restricted fixture identity"]}, table)
        plan = {"terms": [], "articles": [{"entry": "cup", "revision": revision, "title": "Cup",
                                         "records": [packet]}], "records": {
            packet: {"title": "A move", "text": "An item changed place.", "tags": [],
                     "citations": [{"source_id": 1, "line": 1, "label": "Fixture excerpt", "excerpt": "cobalt teacup"}]}
        }}
        allowed = publisher.compile(plan)
        self.assertEqual(allowed["records"][0]["citations"][0]["excerpt"], "cobalt teacup")
        self.assertEqual(publisher.compile(plan), allowed)
        bad = copy.deepcopy(plan)
        bad["records"][packet]["citations"][0]["excerpt"] = "The cobalt teacup was moved."
        with self.assertRaisesRegex(ValueError, "exposure limit"):
            publisher.compile(bad)
        bad["records"][packet]["citations"][0].update(line=2, excerpt=None)
        with self.assertRaisesRegex(ValueError, "outside"):
            publisher.compile(bad)
        bad["records"][packet]["citations"] = plan["records"][packet]["citations"]
        bad["records"][packet]["text"] = "A restricted fixture identity appeared."
        with self.assertRaisesRegex(ValueError, "blocklist"):
            publisher.compile(bad)

    def test_overlapping_ranges_are_unioned(self):
        self.assertEqual(union([[0, 3], [2, 5], [1, 4], [10, 15]]), [[0, 5], [10, 15]])
