import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_entries import ArchiveFixture
from wikibrain.entries import populate
from wikibrain.reader import make_server


class ReaderTest(ArchiveFixture):
    def setUp(self):
        super().setUp()
        populate(self.db, self.packet)
        self.token = "synthetic-token-private-reader"
        self.server = self.enterContext(make_server(self.state, self.token))
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def get(self, path, auth=True):
        headers = {"Authorization": f"Bearer {self.token}"} if auth else {}
        with urlopen(Request(f"http://127.0.0.1:{self.server.server_port}{path}", headers=headers)) as reply:
            return reply.read().decode()

    def test_private_reader_and_api_share_full_cited_packet(self):
        with self.assertRaises(HTTPError) as issue:
            self.get("/v1/entries/cup", auth=False)
        self.assertEqual(issue.exception.code, 401)
        page = self.get("/entries/cup")
        entry = json.loads(self.get("/v1/entries/cup"))
        context = json.loads(self.get("/v1/context?entry=cup"))
        self.assertEqual(context["records"], entry["history"])
        self.assertIn("The cobalt teacup was moved.", page)
        self.assertIn("It was actually blue.", page)
        self.assertIn("/sources/1/1/1", page)
        source = json.loads(self.get("/v1/sources/1/passages/1"))
        result = json.loads(self.get("/v1/search?q=cobalt"))["passages"][0]
        self.assertEqual(source["passages"][0]["text"], result["text"])
        self.assertEqual(source["sha256"], result["sha256"])

    def test_continuation_keeps_pinned_revision_across_new_ingest(self):
        self.packet["detail"]["id"] = "second"
        populate(self.db, self.packet)
        first = json.loads(self.get("/v1/context?entry=cup&budget=2300"))
        self.assertIsNotNone(first["next"])
        self.packet["detail"]["id"] = "third"
        populate(self.db, self.packet)
        second = json.loads(self.get(first["next"]))
        self.assertEqual(first["revision"], second["revision"])
        self.assertEqual(second["records"][0]["packet"]["detail"]["id"], "second")
        self.assertIsNone(second["next"])

    def test_alias_navigation_and_event_timeline(self):
        self.packet["detail"]["id"] = "dated"
        self.packet["detail"]["event_date"] = "2012-08-14"
        self.packet["detail"]["report_date"] = "2026-09-09"
        self.packet["placements"][0]["aliases"] = ["Tea vessel"]
        populate(self.db, self.packet)
        result = json.loads(self.get("/v1/search?q=Tea%20vessel"))
        self.assertEqual(result["entries"][0]["id"], "cup")
        timeline = self.get("/timeline")
        self.assertIn("2012-08-14", timeline)
        self.assertNotIn("2026-09-09", timeline)
