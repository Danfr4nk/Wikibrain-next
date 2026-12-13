"""Produce source-faithful detail candidates for indexed paragraphs."""

import argparse
import json
import re
from contextlib import closing
from pathlib import Path

from .intake import database

TAG = re.compile(r"^\s*(?:[-*]\s+)?\[(?P<kind>[a-z][\w-]*)\|(?P<confidence>[a-z][\w-]*)\]", re.I)
IDENTIFIER = re.compile(r"\bclaim(?:[_ -]+id)?\s*[:=]\s*[`\"]?([0-9A-Za-z](?:[0-9A-Za-z_.:-]*[0-9A-Za-z])?)", re.I)
REPLACES = re.compile(r"\b(?:replaces|corrects)\s+claim\s*[:=]?\s*[`\"]?([0-9A-Za-z](?:[0-9A-Za-z_.:-]*[0-9A-Za-z])?)", re.I)


def candidates(connection, batch):
    rows = connection.execute(
        """SELECT s.id AS source_id,s.path,s.sha256,p.id AS passage_id,p.line_number,p.text, d.day
           FROM passages p JOIN sources s ON s.id=p.source_id
           LEFT JOIN sammy_days d ON d.source_id=s.id
           WHERE s.batch_id=? ORDER BY s.id,p.line_number""", (batch,)
    )
    for row in rows:
        number = row["line_number"]
        text = row["text"]
        item = {
            "id": f"{batch}:{row['path']}#{number}",
            "anchor_passage": row["passage_id"],
            "text": text,
            "citations": [{"source_id": row["source_id"], "first": number, "last": number}],
            "status": "span_candidate",
        }
        if row["day"]:
            item["report_date"] = row["day"]
        tag = TAG.match(text)
        if tag:
            item["source_tag"] = tag.groupdict()
        correction = REPLACES.search(text)
        if correction:
            item["corrects_source_claim"] = correction.group(1)
        identifier = IDENTIFIER.search(text)
        if identifier:
            item["source_claim_id"] = identifier.group(1)
        yield item


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("batch")
    args = parser.parse_args()
    if not (args.state / "archive.sqlite3").is_file():
        parser.error("Archive has not been initialized")
    with closing(database(args.state)) as connection:
        if not connection.execute("SELECT 1 FROM batches WHERE batch_id=?", (args.batch,)).fetchone():
            parser.error("Unknown batch")
        for item in candidates(connection, args.batch):
            print(json.dumps(item, ensure_ascii=False))


if __name__ == "__main__":
    main()
