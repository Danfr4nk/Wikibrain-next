"""Rehash a private legacy migration and read back every cited record."""

import argparse
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path

from .intake import database, hash_file, object_path


def verify(connection, state, receipt):
    counts = Counter()
    kinds = Counter()
    failures = []
    failures.extend(["SQLite integrity check", row[0]] for row in connection.execute("PRAGMA integrity_check")
                    if row[0] != "ok")
    failures.extend(["SQLite foreign key", list(row)] for row in connection.execute("PRAGMA foreign_key_check"))
    batch = "legacy-" + receipt["source_pins"]["wikibrain"][:12]
    for row in connection.execute("SELECT path,sha256,size FROM sources WHERE batch_id=?", (batch,)):
        try:
            if hash_file(object_path(state, row["sha256"])) != (row["size"], row["sha256"]):
                raise ValueError("Archive byte or SHA-256 mismatch")
            counts["objects_rehashed"] += 1
            counts["verified_bytes"] += row["size"]
        except (OSError, ValueError) as error:
            failures.append([row["path"], str(error)])
    for article in receipt["articles"]:
        path = article["path"]
        if article["status"] == "archived_empty":
            counts["empty_articles"] += 1
            continue
        source_id = article["source_id"]
        row = connection.execute(
            "SELECT e.id,e.kind FROM legacy_articles l JOIN entries e ON e.id=l.entry_id WHERE l.source_id=?",
            (source_id,),
        ).fetchone()
        if not row or row["id"] != article["entry"]:
            failures.append([path, "Entry mapping mismatch"])
            continue
        kinds[row["kind"]] += 1
        try:
            lines = object_path(state, article["sha256"]).read_text(encoding="utf-8-sig").removesuffix("\n").split("\n")
        except (OSError, UnicodeError) as error:
            failures.append([path, str(error)])
            continue
        indexed = {row["line_number"]: row["text"] for row in connection.execute(
            "SELECT line_number,text FROM passages WHERE source_id=?", (source_id,),
        )}
        expected = {number: line for number, line in enumerate(lines, 1) if line.strip()}
        for number in sorted(expected.keys() | indexed.keys()):
            if expected.get(number) != indexed.get(number):
                failures.append([path, number, "Indexed line differs from archived text"])
        covered = set()
        found = 0
        for record in connection.execute(
            """SELECT p.document,r.placement FROM entry_revisions r JOIN context_packets p ON p.id=r.packet_id
               WHERE r.entry_id=? ORDER BY r.id""", (article["entry"],),
        ):
            detail = json.loads(record["document"])["detail"]
            refs = detail["citations"]
            if not detail.get("legacy") or not any(ref["source_id"] == source_id for ref in refs):
                continue
            found += 1
            ref = refs[0]
            first, last = ref["first"], ref["last"]
            if (len(refs) != 1 or ref["sha256"] != article["sha256"] or
                    detail["legacy"]["git_blob"] != article["git_blob"] or record["placement"] != "direct"):
                failures.append([path, first, last, "Provenance or placement mismatch"])
            if detail["text"] != "\n".join(lines[first - 1:last]):
                failures.append([path, first, last, "Record differs from original text"])
            span = set(range(first, last + 1))
            passages = {p["line_number"]: p["text"] for p in ref["passages"]}
            if passages != {number: indexed[number] for number in span if number in indexed}:
                failures.append([path, first, last, "Citation differs from indexed lines"])
            if covered & span:
                failures.append([path, first, last, "Overlapping record ranges"])
            covered.update(span)
        if missing := sorted(expected.keys() - covered):
            failures.append([path, missing, "Unrepresented original lines"])
        if found != article["sections"]:
            failures.append([path, found, article["sections"], "Wrong record count"])
        counts["articles_read_back"] += 1
        counts["records_read_back"] += found
        counts["nonblank_lines_read_back"] += len(expected)
    counts["distinct_migration_entries"] = connection.execute(
        "SELECT COUNT(DISTINCT entry_id) FROM legacy_articles",
    ).fetchone()[0]
    counts["indexed_article_passages"] = connection.execute(
        "SELECT COUNT(*) FROM passages p JOIN sources s ON s.id=p.source_id WHERE s.batch_id=?", (batch,),
    ).fetchone()[0]
    expectations = {
        "articles_read_back": sum(a["status"] == "translated" for a in receipt["articles"]),
        "records_read_back": receipt["translated_sections"],
        "nonblank_lines_read_back": receipt["article_passages_indexed"],
        "indexed_article_passages": receipt["article_passages_indexed"],
        "objects_rehashed": receipt["archived_objects"],
        "verified_bytes": receipt["archived_bytes"],
    }
    for key, expected in expectations.items():
        if counts[key] != expected:
            failures.append([key, counts[key], expected, "Unexpected total"])
    return {"counts": dict(counts), "kinds": dict(kinds), "failures": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    with closing(database(args.state)) as connection:
        result = verify(connection, args.state, json.loads(args.receipt.read_text()))
    args.report.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({**result, "failures": len(result["failures"])}, indent=2))
    return bool(result["failures"])


if __name__ == "__main__":
    raise SystemExit(main())
