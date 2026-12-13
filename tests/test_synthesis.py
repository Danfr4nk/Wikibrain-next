from test_entries import ArchiveFixture
from wikibrain.entries import populate
from wikibrain.synthesis import register, retire, run_test


class SynthesisTest(ArchiveFixture):
    def setUp(self):
        super().setUp()
        self.protocol = {"test": "Inspect every statement about the cup",
                         "counterexample": "The cup was described as blue",
                         "method": "fixture-rules", "min_support": 1, "max_challenges": 0}

    @staticmethod
    def judge(statement, protocol, passage):
        return "supports" if "moved" in passage["text"] else "challenges"

    def test_preregistration_counterevidence_revision_and_retest(self):
        populate(self.db, self.packet)
        self.assertEqual(register(self.db, "cup", "The cup moved and was cobalt.", self.protocol), 1)
        result = run_test(self.db, "cup", "fixture-rules", self.judge)
        self.assertEqual(result["outcome"], "challenged")
        self.assertEqual(result["judged_passages"], 2)
        self.assertTrue(all(row["entry_revisions"] for row in result["evidence"]))
        self.assertEqual([row["line_number"] for row in result["evidence"]], [1, 3])
        self.packet["detail"]["id"] = "revisit"
        populate(self.db, self.packet)
        self.assertEqual(self.db.execute("SELECT status FROM synthesis_queue").fetchone()[0], "pending")
        again = run_test(self.db, "cup", "fixture-rules", self.judge)
        self.assertGreater(again["generation"], result["generation"])
        self.assertEqual(register(self.db, "cup", "The cup moved.", self.protocol), 2)
        retire(self.db, "cup", "Replaced in review")
        self.assertEqual(self.db.execute("SELECT count(*) FROM synthesis_results").fetchone()[0], 2)

    def test_judge_failure_is_listed_and_prevents_supported_outcome(self):
        register(self.db, "cup", "The cup moved.", self.protocol)
        def judge(_, __, passage):
            if passage["line_number"] == 3:
                raise RuntimeError("fixture failure")
            return "supports"
        result = run_test(self.db, "cup", "fixture-rules", judge)
        self.assertEqual(result["outcome"], "inconclusive")
        self.assertEqual(result["judged_passages"], 1)
        self.assertEqual(result["failures"][0]["error"], "fixture failure")
