"""Exercise the public CLI against disposable synthetic batches."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wikibrain.intake import ingest


class IntakeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.batch = self.root / "batch"
        self.batch.mkdir()
        self.state = self.root / "state"
        self.manifest = self.root / "manifest.json"

    def invoke(self, *args, exit_code=0):
        run = subprocess.run(
            [sys.executable, "-m", "wikibrain", "--state", str(self.state), *map(str, args)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(run.returncode, exit_code, run.stderr + run.stdout)
        return json.loads(run.stdout)

    def write_file(self, name, content, source_class="fixture", **metadata):
        path = self.batch / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(content)
        return {"path": name, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                "source_class": source_class, "origin": "Synthetic fixture", **metadata}

    def write_manifest(self, *records, batch_id="fixture", scope="source"):
        self.manifest.write_text(json.dumps({"batch_id": batch_id, "scope": scope, "files": records}))

    def ingest(self, *flags, exit_code=0):
        return self.invoke("ingest", "--batch", self.batch, "--manifest", self.manifest, *flags,
                           exit_code=exit_code)

    def test_archive_index_search_and_retry(self):
        content = b"\xef\xbb\xbfSynthetic report\r\n\r\nA cobalt teacup appears.\r\n"
        report = self.write_file("2026-09-09.md", content, "sammy-daily",
                                 author="Sammy", subject="Dan Frank", closed_at="2026-09-10T00:00:00-04:00")
        duplicate = self.write_file("copy.txt", content)
        media = self.write_file("audio.wav", b"synthetic binary")
        invalid = self.write_file("bad.txt", b"\xff")
        self.write_manifest(report, duplicate, media, invalid)
        receipt = self.ingest()
        self.assertEqual(receipt["status"], "archived")
        self.assertEqual(receipt["received_files"], 4)
        self.assertEqual(receipt["archived_files"], 4)
        self.assertEqual(receipt["unique_objects_in_batch"], 3)
        self.assertEqual(receipt["files_with_line_extraction"], 2)
        self.assertEqual(receipt["passages_indexed"], 4)
        self.assertEqual(receipt["cross_check"], "not_implemented")
        self.assertEqual({row["path"] for row in receipt["failures"]}, {"audio.wav", "bad.txt"})
        sha = report["sha256"]
        self.assertEqual((self.state / "objects" / sha[:2] / sha).read_bytes(), content)
        hits = self.invoke("search", "cobalt teacup")
        self.assertEqual({hit["path"] for hit in hits}, {"2026-09-09.md", "copy.txt"})
        self.assertTrue(all(hit["line_number"] == 3 and hit["sha256"] == sha
                            and hit["text"] == "A cobalt teacup appears." for hit in hits))
        self.assertEqual(self.invoke("audit", "fixture")["current_archive_files_verified"], 4)
        self.assertEqual(self.ingest()["status"], "already_archived")
        self.assertEqual(self.invoke("search", "cobalt teacup"), hits)
        self.write_manifest(report, duplicate, media, invalid, batch_id="another")
        self.assertIn("Canonical day already archived", self.ingest(exit_code=1)["failures"][0]["error"])

    def test_index_failure_leaves_durable_archive_receipt_and_retries(self):
        record = self.write_file("record.md", b"Cobalt teacup")
        self.write_manifest(record)
        with patch("wikibrain.intake.index_text", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                ingest(self.batch, self.manifest, self.state)
        before = self.invoke("audit", "fixture")
        self.assertEqual(before["line_indexing"], "pending")
        self.assertEqual(before["current_archive_files_verified"], 1)
        self.assertEqual(self.invoke("search", "cobalt teacup"), [])
        after = self.ingest()
        self.assertEqual(after["status"], "already_archived")
        self.assertEqual(after["passages_indexed"], 1)

    def test_all_hash_mismatches_are_itemized_and_nothing_is_admitted(self):
        left = self.write_file("one.md", b"one")
        right = self.write_file("two.md", b"two")
        self.write_manifest(left, right)
        (self.batch / "one.md").write_bytes(b"stale")
        (self.batch / "two.md").write_bytes(b"too")
        receipt = self.ingest(exit_code=1)
        self.assertEqual(receipt["archived_files_this_attempt"], 0)
        self.assertEqual({row["path"] for row in receipt["failures"]}, {"one.md", "two.md"})
        self.assertFalse((self.state / "objects").exists())

    def test_undeclared_symlink_and_excluded_provenance(self):
        record = self.write_file("ordinary.md", b"fixture")
        record["origin"] = "RAWLOGS"
        self.write_manifest(record)
        self.write_file("extra.md", b"extra")
        (self.batch / "alias.md").symlink_to("ordinary.md")
        receipt = self.ingest(exit_code=1)
        self.assertEqual({row["path"] for row in receipt["failures"]}, {"ordinary.md", "extra.md", "alias.md"})
        self.assertFalse((self.state / "objects").exists())

    def test_frans_report_and_early_day_copy_are_rejected(self):
        record = self.write_file("2026-09-09.md", b"fixture", "sammy-daily",
                                 author="Fran", subject="Dan Frank", closed_at="2026-09-10T00:00:00-04:00")
        self.write_manifest(record)
        self.assertIn("Sammy and Dan Frank", self.ingest(exit_code=1)["failures"][0]["error"])
        record.update(author="Sammy", closed_at="2026-09-09T23:59:00-04:00")
        self.write_manifest(record)
        self.assertIn("day-close", self.ingest(exit_code=1)["failures"][0]["error"])

    def test_missing_archive_object_is_detected_on_audit_and_retry(self):
        record = self.write_file("a.md", b"fixture")
        self.write_manifest(record, scope="borderline")
        self.assertEqual(self.ingest(exit_code=1)["status"], "rejected")
        self.assertEqual(self.ingest("--include-borderline")["status"], "archived")
        sha = record["sha256"]
        (self.state / "objects" / sha[:2] / sha).unlink()
        self.assertEqual(self.invoke("audit", "fixture", exit_code=1)["current_archive_files_verified"], 0)
        self.assertEqual(self.ingest("--include-borderline", exit_code=1)["status"], "archive_audit_failed")
