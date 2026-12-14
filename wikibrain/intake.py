"""Verify file manifests, preserve raw bytes, and index initial text spans."""

import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

EXCLUDED = re.compile(r"cumthread[\W_]*3|raw[\W_]*logs", re.IGNORECASE)
SCOPES = {"source", "borderline"}
DAILY_CLASS = "sammy-daily"


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate manifest key: {key}")
        result[key] = value
    return result


def parse_manifest(raw):
    manifest = json.loads(raw, object_pairs_hook=reject_duplicate_keys)
    if not isinstance(manifest, dict) or set(manifest) != {"batch_id", "scope", "files"}:
        raise ValueError("Expected batch_id, scope and files")
    if not isinstance(manifest["batch_id"], str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", manifest["batch_id"]
    ):
        raise ValueError("Invalid batch ID")
    if not isinstance(manifest["scope"], str) or manifest["scope"] not in SCOPES:
        raise ValueError("Scope must be source or borderline")
    if not isinstance(manifest["files"], list) or not manifest["files"]:
        raise ValueError("Expected a nonempty files array")
    files = {}
    for item in manifest["files"]:
        required = {"path", "bytes", "sha256", "source_class", "origin"}
        if not isinstance(item, dict) or required - item.keys():
            raise ValueError("A manifest file is missing required metadata")
        if any(not isinstance(item[k], str) or not item[k].strip() for k in required - {"bytes"}):
            raise ValueError("File metadata strings must be nonempty")
        path = item["path"]
        if (path.startswith("/") or "\\" in path or
                any(ord(ch) < 32 for ch in path) or
                any(part in {"", ".", ".."} for part in path.split("/"))):
            raise ValueError(f"Unsafe manifest path: {path!r}")
        if path in files:
            raise ValueError(f"Repeated path: {path}")
        if type(item["bytes"]) is not int or item["bytes"] < 0:
            raise ValueError(f"Invalid byte count: {path}")
        if not re.fullmatch(r"[0-9a-f]{64}", item["sha256"]):
            raise ValueError(f"Invalid SHA-256: {path}")
        allowed = required | ({"author", "subject", "closed_at"} if item["source_class"] == DAILY_CLASS else set())
        if set(item) != allowed:
            raise ValueError(f"Unexpected or missing file metadata: {path}")
        files[path] = item
    return manifest, files


def sammy_day(item):
    if item.get("author") != "Sammy" or item.get("subject") != "Dan Frank":
        raise ValueError("Daily report provenance must declare Sammy and Dan Frank")
    name = PurePosixPath(item["path"]).name
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.md", name):
        raise ValueError("Expected a YYYY-MM-DD.md day report")
    day = date.fromisoformat(name[:-3])
    if day < date(2026, 9, 9):
        raise ValueError("Report predates the daily run")
    if not isinstance(item.get("closed_at"), str):
        raise ValueError("Expected the day-close timestamp with offset")
    closed_at = datetime.fromisoformat(item["closed_at"])
    timezone = ZoneInfo("America/New_York")
    if closed_at.utcoffset() is None:
        raise ValueError("Day-close timestamp needs an explicit offset")
    day_end = datetime.combine(day + timedelta(days=1), time.min, timezone)
    if closed_at < day_end or closed_at > datetime.now(timezone):
        raise ValueError("Report must be copied after New York day-close")
    return day.isoformat()


def inventory(root):
    """Inventory every regular file without following symbolic links."""
    paths = set()
    failures = []

    def walk_error(error):
        failures.append({"path": error.filename, "error": str(error)})

    for directory, dirs, names in os.walk(root, onerror=walk_error):
        for name in sorted(dirs + names):
            path = Path(directory, name)
            relative = path.relative_to(root).as_posix()
            try:
                mode = path.lstat().st_mode
                if stat.S_ISREG(mode):
                    paths.add(relative)
                elif not stat.S_ISDIR(mode):
                    failures.append({"path": relative, "error": "Expected regular file or directory"})
                    if name in dirs:
                        dirs.remove(name)
                if EXCLUDED.search(relative):
                    failures.append({"path": relative, "error": "Excluded material"})
            except OSError as error:
                failures.append({"path": relative, "error": str(error)})
    return paths, failures


def hash_file(path, output=None):
    digest = hashlib.sha256()
    size = 0
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("Expected a regular file")
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
            if output is not None:
                output.write(chunk)
    return size, digest.hexdigest()


def database(state):
    connection = sqlite3.connect(state / "archive.sqlite3", timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def object_path(state, digest):
    return state / "objects" / digest[:2] / digest


def rejected(batch_id, failures, received=()):
    return {
        "status": "rejected",
        "batch_id": batch_id,
        "received_files": len(received),
        "archived_files_this_attempt": 0,
        "failures": failures,
    }


def ingest(root, manifest_path, state, include_borderline=False):
    if root.is_symlink() or manifest_path.is_symlink():
        return rejected(None, [{"error": "Use a regular manifest and a real batch directory"}])
    root, manifest_path, state = (path.resolve() for path in (root, manifest_path, state))
    if not root.is_dir() or not manifest_path.is_file():
        return rejected(None, [{"error": "Batch directory or manifest unavailable"}])
    if (state.is_relative_to(root) or root.is_relative_to(state) or
            manifest_path.is_relative_to(root) or manifest_path.is_relative_to(state)):
        return rejected(None, [{"error": "Use separate batch, manifest and archive locations"}])
    if any(EXCLUDED.search(str(path)) for path in (root, manifest_path)):
        return rejected(None, [{"error": "Excluded batch or manifest path"}])
    try:
        raw = manifest_path.read_bytes()
        manifest, files = parse_manifest(raw)
    except (OSError, ValueError) as error:
        return rejected(None, [{"error": str(error)}])
    batch_id = manifest["batch_id"]
    received, failures = inventory(root)
    if manifest["scope"] == "borderline" and not include_borderline:
        failures.append({"error": "Borderline scope requires explicit inclusion"})
    days = {}
    for path, item in files.items():
        if any(EXCLUDED.search(value) for value in (path, item["origin"], item["source_class"], batch_id)):
            failures.append({"path": path, "error": "Excluded material"})
        if root.name.casefold() in {"wiki", "kb"} or path.split("/")[0].casefold() in {"wiki", "kb"}:
            failures.append({"path": path, "error": "Prior WikiBrain output path"})
        if item["source_class"] == DAILY_CLASS:
            try:
                day = sammy_day(item)
                if day in days.values():
                    raise ValueError(f"Two reports for canonical day {day}")
                days[path] = day
            except (ValueError, OverflowError) as error:
                failures.append({"path": path, "error": str(error)})
    failures.extend({"path": path, "error": "Missing file"} for path in sorted(files.keys() - received))
    failures.extend({"path": path, "error": "Undeclared file"} for path in sorted(received - files.keys()))
    if failures:
        return rejected(batch_id, failures, received)

    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="verify-", dir=state) as temporary:
        stage = Path(temporary)
        staged = {}
        for index, (path, item) in enumerate(sorted(files.items())):
            destination = stage / str(index)
            try:
                with destination.open("xb") as copy:
                    size, digest = hash_file(root / path, copy)
                    copy.flush()
                    os.fsync(copy.fileno())
                if (size, digest) != (item["bytes"], item["sha256"]):
                    failures.append({
                        "path": path,
                        "error": "Manifest mismatch",
                        "expected_bytes": item["bytes"],
                        "received_bytes": size,
                        "expected_sha256": item["sha256"],
                        "received_sha256": digest,
                    })
                staged[path] = destination
            except (OSError, ValueError) as error:
                failures.append({"path": path, "error": str(error)})
        final_inventory, inventory_failures = inventory(root)
        failures.extend(inventory_failures)
        failures.extend({"path": path, "error": "Directory changed during verification"}
                        for path in sorted(received ^ final_inventory))
        if failures:
            return rejected(batch_id, failures, received)
        receipt = register_batch(state, raw, manifest, files, staged, days)
        if receipt["status"] == "rejected":
            return receipt
        verified = audit_receipt(state, receipt, receipt["status"])
        if verified["status"] == "archive_audit_failed":
            return verified
        indexed = index_batch(state, batch_id)
        return {**indexed, "status": verified["status"],
                "current_archive_files_verified": verified["current_archive_files_verified"]}


def register_batch(state, raw, manifest, files, staged, days):
    batch_id = manifest["batch_id"]
    manifest_digest = hashlib.sha256(raw).hexdigest()
    with closing(database(state)) as connection, connection:
        connection.executescript(Path(__file__).with_name("schema.sql").read_text())
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT receipt_json FROM batches WHERE batch_id=?", (batch_id,)
        ).fetchone()
        if existing:
            receipt = json.loads(existing["receipt_json"])
            if receipt["manifest_sha256"] != manifest_digest:
                return rejected(batch_id, [{"error": "Batch ID already belongs to a different manifest"}], files)
            return {**receipt, "status": "already_archived"}

        for path, day in days.items():
            if connection.execute("SELECT 1 FROM sammy_days WHERE day=?", (day,)).fetchone():
                return rejected(batch_id, [{"path": path, "error": f"Canonical day already archived: {day}"}], files)

        # Validate all existing objects before installing any new objects for this batch.
        failures = []
        for path, item in sorted(files.items()):
            target = object_path(state, item["sha256"])
            if target.exists() or target.is_symlink():
                try:
                    if hash_file(target) != (item["bytes"], item["sha256"]):
                        raise ValueError("Existing archive object failed verification")
                except (OSError, ValueError) as error:
                    failures.append({"path": path, "error": str(error)})
        if failures:
            return rejected(batch_id, failures, files)

        connection.execute("INSERT INTO batches VALUES (?, ?, '{}')", (batch_id, raw))
        rows = []
        for path, item in sorted(files.items()):
            target = object_path(state, item["sha256"])
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                os.chmod(staged[path], 0o400)
                os.link(staged[path], target)
                sync_directory(target.parent)
            source_id = connection.execute(
                """INSERT INTO sources
                   (batch_id, path, source_class, origin, sha256, size, extraction_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (batch_id, path, item["source_class"], item["origin"], item["sha256"], item["bytes"], "pending"),
            ).lastrowid
            if path in days:
                connection.execute("INSERT INTO sammy_days VALUES (?, ?)", (days[path], source_id))
            connection.execute("INSERT INTO pending_work VALUES (?, 'extract_source')", (source_id,))
            rows.append({
                **item,
                "source_id": source_id,
                "archived_bytes": item["bytes"],
                "archived_sha256": item["sha256"],
                "extraction": "pending",
                "lines_read": 0,
                "passages_indexed": 0,
                "next_stage": "extract_source",
            })
        receipt = {
            "status": "archived",
            "batch_id": batch_id,
            "scope": manifest["scope"],
            "manifest_sha256": manifest_digest,
            "received_files": len(files),
            "received_bytes": sum(item["bytes"] for item in files.values()),
            "archived_files": len(rows),
            "archived_bytes": sum(row["archived_bytes"] for row in rows),
            "unique_objects_in_batch": len({row["sha256"] for row in rows}),
            "files_with_line_extraction": 0,
            "passages_indexed": 0,
            "line_indexing": "pending",
            "cross_check": "not_implemented",
            "files": rows,
            "failures": [],
        }
        sync_directory(state / "objects")
        sync_directory(state)
        connection.execute("UPDATE batches SET receipt_json=? WHERE batch_id=?",
                           (json.dumps(receipt), batch_id))
        return receipt


def index_batch(state, batch_id):
    # Archive receipts are durable before extraction begins. A crash during
    # indexing rolls back just this transaction, so the same ingest can resume.
    with closing(database(state)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        receipt = json.loads(connection.execute(
            "SELECT receipt_json FROM batches WHERE batch_id=?", (batch_id,)
        ).fetchone()["receipt_json"])
        if receipt["line_indexing"] != "pending":
            return receipt
        for row in receipt["files"]:
            source_id = row["source_id"]
            if receipt["scope"] == "legacy-editorial" and row["source_class"] == "legacy-asset":
                status, text, error = "preserved_attachment", None, None
            else:
                status, text, error = extract_text(object_path(state, row["sha256"]), row["path"])
            line_count, passage_count = index_text(connection, source_id, text)
            next_stage = ("legacy_attachment" if status == "preserved_attachment" else
                          "extract_details" if status == "text_spans_indexed" else "extract_source")
            connection.execute("UPDATE sources SET extraction_status=? WHERE id=?", (status, source_id))
            connection.execute("UPDATE pending_work SET next_stage=? WHERE source_id=?", (next_stage, source_id))
            row.update(extraction=status, lines_read=line_count, passages_indexed=passage_count,
                       next_stage=next_stage)
            if error:
                row["extraction_failure"] = error
                receipt["failures"].append({"path": row["path"], "stage": "extraction", "error": error})
        receipt["line_indexing"] = "pass_with_gaps" if receipt["failures"] else "pass"
        receipt["files_with_line_extraction"] = sum(row["extraction"] == "text_spans_indexed"
                                                    for row in receipt["files"])
        receipt["passages_indexed"] = sum(row["passages_indexed"] for row in receipt["files"])
        connection.execute("UPDATE batches SET receipt_json=? WHERE batch_id=?",
                           (json.dumps(receipt), batch_id))
        return receipt


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def extract_text(path, source_path):
    if PurePosixPath(source_path).suffix.lower() not in {".md", ".txt"}:
        return "extractor_pending", None, "No extractor implemented for this format"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (UnicodeError, OSError) as error:
        return "extraction_failed", None, str(error)
    if "\x00" in text:
        return "extraction_failed", None, "NUL byte in text input"
    return "text_spans_indexed", text, None


def index_text(connection, source_id, text):
    line_count = passage_count = 0
    if text:
        lines = text.removesuffix("\n").split("\n")
        for line_count, line in enumerate(lines, start=1):
            if line.strip():
                connection.execute("INSERT INTO passages(source_id, line_number, text) VALUES (?, ?, ?)",
                                   (source_id, line_count, line))
                passage_count += 1
    return line_count, passage_count


def audit_receipt(state, receipt, status):
    failures = []
    for row in receipt["files"]:
        try:
            actual = hash_file(object_path(state, row["sha256"]))
            if actual != (row["bytes"], row["sha256"]):
                failures.append({"path": row["path"], "stage": "archive_audit",
                                 "observed_bytes": actual[0], "observed_sha256": actual[1],
                                 "error": "Archived bytes differ from receipt"})
        except (OSError, ValueError) as error:
            failures.append({"path": row["path"], "stage": "archive_audit", "error": str(error)})
    return {
        **receipt,
        "status": "archive_audit_failed" if failures else status,
        "current_archive_files_verified": len(receipt["files"]) - len(failures),
        "failures": receipt["failures"] + failures,
    }
