import json
from unittest.mock import patch

from test_entries import ArchiveFixture
from wikibrain.entries import entry_view, populate
from wikibrain.jev import assemble, execute_live, execute_offline, load_plan, plan, validate_response


class JevTest(ArchiveFixture):
    def setUp(self):
        super().setUp()
        self.policy = {"include": 0.75, "review": 0.40, "placement": 0.70}

    @staticmethod
    def fake(request):
        answers = {}
        for key, question in request["questions"].items():
            if question["type"] == "noul":
                answers[key] = {"type": "noul", "noul": 0.90 if key in {"related", "differs"} else 0.1}
            else:
                answers[key] = {"type": "choice", "choice": "direct", "confidence": 0.8,
                                "probabilities": {"direct": 0.85, "indirect": 0.05, "unrelated": 0.05, "unresolved": 0.05}}
        return json.dumps({"model": request["model"], "answers": answers,
                           "usage": {"input_tokens": 120, "output_tokens": 19}}, indent=3)

    def test_resume_raw_response_replay_and_cited_population(self):
        identifier = plan(self.db, 1, placements=[{"entry_id": "cup", "title": "Cup", "kind": "object"}])
        self.assertEqual(execute_offline(self.db, identifier, self.fake, limit=1)["succeeded"], 1)
        self.assertEqual(assemble(self.db, identifier, self.policy)["coverage"]["status"], "partial")
        summary = execute_offline(self.db, identifier, self.fake)
        self.assertEqual((summary["attempted"], summary["cached"]), (1, 1))
        packet = assemble(self.db, identifier, self.policy)
        self.assertEqual(packet["coverage"]["status"], "complete")
        self.assertEqual(packet["coverage"]["checked"], {"report": 1})
        self.assertEqual(packet["evidence"][0]["citation"]["first"], 3)
        self.assertIn("differs", packet["evidence"][0]["relation"])
        populate(self.db, packet)
        self.assertEqual(entry_view(self.db, "cup")["history"][0]["packet"]["detail"]["text"], "The cobalt teacup was moved.")
        changed = assemble(self.db, identifier, {**self.policy, "include": 0.95})
        self.assertEqual(changed["evidence"][0]["relation"], "unresolved relationship")
        task = load_plan(self.db, identifier)["tasks"][0]
        raw = self.db.execute("SELECT raw_response FROM jev_responses WHERE request LIKE '%same_event%'").fetchone()[0]
        self.assertEqual(raw, self.fake(task["request"]))

    def test_withheld_candidate_never_reaches_transport_and_gate_stays_closed(self):
        identifier = plan(self.db, 1, approved_candidates=[])
        with patch("wikibrain.jev.live_transport") as network:
            with self.assertRaisesRegex(ValueError, "exact approved"):
                execute_live(self.db, identifier, "0" * 64, "synthetic-key")
            with self.assertRaisesRegex(ValueError, "server-side"):
                execute_live(self.db, identifier, identifier, "")
            network.assert_not_called()
        def forbidden(_):
            self.fail("Withheld content was sent")
        self.assertEqual(execute_offline(self.db, identifier, forbidden)["attempted"], 0)
        coverage = assemble(self.db, identifier, self.policy)["coverage"]
        self.assertEqual(coverage["withheld"], {"report": 1})
        self.assertEqual(coverage["status"], "partial")

    def test_wrong_response_is_listed_and_retry_completes(self):
        identifier = plan(self.db, 1)
        def wrong(request):
            answer = json.loads(self.fake(request))
            answer["answers"]["same_event"]["noul"] = 9
            return json.dumps(answer)
        report = execute_offline(self.db, identifier, wrong)
        self.assertEqual(report["succeeded"], 0)
        self.assertIn("Invalid Noul", report["failures"][0]["error"])
        self.assertIsNotNone(assemble(self.db, identifier, self.policy)["coverage"]["pending"][0]["last_failure"])
        self.assertEqual(execute_offline(self.db, identifier, self.fake)["succeeded"], 1)

    def test_score_response_matches_documented_shape(self):
        request = {"model": "jev-1.14.0", "questions": {"degree": {
            "type": "score", "instructions": "Rate degree", "criteria": ["Weak", "Strong"],
        }}}
        response = {"model": request["model"], "usage": {"input_tokens": 10, "output_tokens": 9},
                    "answers": {"degree": {"type": "score", "score": 0.8, "confidence": 0.7,
                                            "legend": {"0": "Weak", "1": "Strong"},
                                            "probabilities": {"0": 0.2, "1": 0.8}}}}
        validate_response(request, response)

    def test_historic_event_uses_event_time_and_preserves_report_time_and_location(self):
        annotations = {
            "1": {"event_start": "2012-08-14T14:00:00-04:00", "report_date": "2026-09-09"},
            "2": {"event_start": "2012-08-14T13:55:00-04:00", "report_date": "2012-08-14",
                  "location": {"label": "Synthetic station", "precision_m": 25}},
        }
        identifier = plan(self.db, 1, annotations=annotations, window_minutes=30)
        execute_offline(self.db, identifier, self.fake)
        packet = assemble(self.db, identifier, self.policy)
        self.assertEqual(packet["detail"]["event_start"], "2012-08-14T14:00:00-04:00")
        self.assertEqual(packet["detail"]["report_date"], "2026-09-09")
        self.assertEqual(packet["time_windows"]["before"][0]["citation"]["first"], 3)
        self.assertEqual(packet["locations"][0]["annotations"]["location"]["precision_m"], 25)

    def test_approved_live_plan_never_retries_failed_deliveries(self):
        identifier = plan(self.db, 1, placements=[{"entry_id": "cup", "title": "Cup", "kind": "object"}])
        with patch("wikibrain.jev.live_transport") as constructor:
            constructor.return_value.side_effect = RuntimeError("TypeSafe returned HTTP 429")
            first = execute_live(self.db, identifier, identifier, "synthetic-key", limit=1)
            self.assertEqual(first["consumed_deliveries"], 1)
            self.assertEqual(first["failures"][0]["error"], "TypeSafe returned HTTP 429")
            constructor.return_value.side_effect = self.fake
            second = execute_live(self.db, identifier, identifier, "synthetic-key")
            self.assertEqual(second["consumed_deliveries"], 2)
            self.assertEqual(second["succeeded"], 1)
            self.assertEqual(constructor.return_value.call_count, 2)
            repeat = execute_live(self.db, identifier, identifier, "synthetic-key")
            self.assertEqual(repeat["attempted_this_invocation"], 0)
            self.assertEqual(constructor.return_value.call_count, 2)

    def test_transport_will_not_retry_http_429(self):
        from io import BytesIO
        from urllib.error import HTTPError
        from wikibrain.jev import URL, live_transport

        with patch("wikibrain.jev.build_opener") as opener:
            opened = opener.return_value.open
            opened.side_effect = HTTPError(URL, 429, "rate limit", {}, BytesIO(b""))
            with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                live_transport("synthetic-key")({"state": "synthetic"})
            opened.assert_called_once()
