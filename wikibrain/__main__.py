"""Command-line intake, archive audit, and literal phrase search."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .intake import audit_receipt, database, ingest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    admission = commands.add_parser("ingest")
    admission.add_argument("--batch", type=Path, required=True)
    admission.add_argument("--manifest", type=Path, required=True)
    admission.add_argument("--include-borderline", action="store_true")
    commands.add_parser("audit").add_argument("batch_id")
    commands.add_parser("search").add_argument("phrase")
    args = parser.parse_args()

    try:
        if args.command == "ingest":
            result = ingest(args.batch, args.manifest, args.state, args.include_borderline)
        else:
            if not (args.state / "archive.sqlite3").is_file():
                parser.error("Archive has not been initialized")
            with closing(database(args.state)) as connection:
                if args.command == "audit":
                    row = connection.execute("SELECT receipt_json FROM batches WHERE batch_id=?",
                                             (args.batch_id,)).fetchone()
                    if row is None:
                        parser.error("Unknown batch ID")
                    result = audit_receipt(args.state, json.loads(row["receipt_json"]), "archive_verified")
                else:
                    if not args.phrase.strip():
                        parser.error("Search phrase cannot be empty")
                    phrase = '"' + args.phrase.replace('"', '""') + '"'
                    result = [dict(row) for row in connection.execute(
                        """SELECT s.batch_id, s.path, s.sha256, p.line_number, p.text
                           FROM passage_fts f
                           JOIN passages p ON p.id=f.rowid
                           JOIN sources s ON s.id=p.source_id
                           WHERE passage_fts MATCH ?
                           ORDER BY rank, p.id""", (phrase,)
                    )]
    except (OSError, ValueError, sqlite3.Error) as error:
        result = {"status": "error", "failures": [{"stage": args.command, "error": str(error)}]}
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return int(isinstance(result, dict) and result["status"] in {"error", "rejected", "archive_audit_failed"})


if __name__ == "__main__":
    raise SystemExit(main())
