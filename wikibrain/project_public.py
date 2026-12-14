"""Project explicitly approved, revision-pinned articles from a private archive."""

import argparse
import hashlib
import hmac
import json
import os
import re
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from .classification import normalize
from .entries import entry_view
from .intake import database, hash_file, object_path
from .portal import refs_for
from .public_release import shape, validate


def union(intervals):
    merged = []
    for first, last in sorted(intervals):
        if first < 0 or last <= first:
            raise ValueError("Invalid publication ledger range")
        if merged and first <= merged[-1][1]:
            merged[-1][1] = max(last, merged[-1][1])
        else:
            merged.append([first, last])
    return merged


class Preview:
    def __init__(self, state, connection, policy, ledger):
        self.state = state
        self.connection = connection
        shape(policy, "identifier_key blocked_terms")
        key = bytes.fromhex(policy["identifier_key"])
        if len(key) < 32 or not policy["blocked_terms"] or any(not normalize(s) for s in policy["blocked_terms"]):
            raise ValueError("Configure the private publication key and restricted identities")
        self.key = key
        self.blocked = [normalize(s) for s in policy["blocked_terms"]]
        self.ledger = ledger
        self.sources = {}

    def opaque(self, kind, value):
        return kind + "-" + hmac.digest(self.key, (kind + ":" + value).encode(), "sha256").hex()[:24]

    def source(self, source_id):
        if source_id not in self.sources:
            row = self.connection.execute("SELECT id,sha256,size FROM sources WHERE id=?", (source_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown archive source")
            blob = object_path(self.state, row["sha256"])
            if hash_file(blob) != (row["size"], row["sha256"]):
                raise ValueError("Archive source failed verification")
            text = blob.read_text(encoding="utf-8-sig")
            lines = text.split("\n")
            offsets = [0]
            for line in lines:
                offsets.append(offsets[-1] + len(line) + 1)
            self.sources[source_id] = (text, lines, offsets, hashlib.sha256(text.encode()).hexdigest())
        return self.sources[source_id]

    def citation(self, choice, refs):
        shape(choice, "source_id line label excerpt")
        source_id, number = choice["source_id"], choice["line"]
        if (type(number) is not int or type(source_id) is not int or
                not any(ref["source_id"] == source_id and ref["first"] <= number <= ref["last"] for ref in refs)):
            raise ValueError("Citation lies outside the selected packet's existing evidence")
        excerpt = choice["excerpt"]
        if excerpt is not None:
            text, lines, offsets, identity = self.source(source_id)
            if number > len(lines) or not excerpt or lines[number - 1].count(excerpt) != 1:
                raise ValueError("A public excerpt must match one unambiguous span on its cited line")
            first = offsets[number - 1] + lines[number - 1].index(excerpt)
            spans = union([*self.ledger.get(identity, []), [first, first + len(excerpt)]])
            # Keep a cumulative restriction across revisions and duplicate copies.
            if sum(end - start for start, end in spans) > len(text) // 2:
                raise ValueError("Cumulative source excerpts must remain below the source exposure limit")
            self.ledger[identity] = spans
        citation_key = json.dumps([source_id, number, choice["label"], excerpt], ensure_ascii=False)
        return {"id": self.opaque("cite", citation_key), "label": choice["label"], "excerpt": excerpt}

    def compile(self, plan, *, public_slugs=None):
        shape(plan, "terms articles records")
        article_rows = []
        public_slugs = public_slugs or {}
        allowed = {}
        for spec in plan["articles"]:
            shape(spec, "entry revision title records")
            article = entry_view(self.connection, spec["entry"], spec["revision"])
            packets = {row["packet_id"]: row["packet"] for row in article["history"]}
            for packet_id in spec["records"]:
                if packet_id not in packets:
                    raise ValueError("Selected packet is absent from the approved article revision")
                allowed[packet_id] = packets[packet_id]
            article_rows.append({"slug": public_slugs.get(article["id"], article["id"]), "revision": article["revision"],
                                 "kind": article["kind"], "title": spec["title"],
                                 "records": [self.opaque("record", key) for key in spec["records"]]})
        if set(plan["records"]) != set(allowed):
            raise ValueError("Approval must describe every public packet exactly once")

        packets = []
        for key, packet in allowed.items():
            public = plan["records"][key]
            shape(public, "title text tags citations")
            from .article_design import date_of

            detail = packet["detail"]
            packets.append({"id": self.opaque("record", key), "title": public["title"], "text": public["text"],
                            "tags": public["tags"], "coverage": packet["coverage"]["status"],
                            "event_date": date_of(detail, "event"), "report_date": date_of(detail, "report"),
                            "citations": [self.citation(choice, refs_for(packet)) for choice in public["citations"]]})
        result = {"version": 1, "status": "published", "articles": article_rows,
                  "records": packets, "terms": plan["terms"]}
        validate(result)
        content = normalize(json.dumps(result, ensure_ascii=False))
        if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", content) for term in self.blocked):
            raise ValueError("Release overlaps the private publication blocklist")
        # Catch a complete source pasted verbatim in a prose field. Review remains
        # necessary for aliases, abbreviated addresses, and paraphrased disclosures.
        fields = [normalize(value) for item in packets for value in (item["title"], item["text"])]
        for source_id in {ref["source_id"] for packet in allowed.values() for ref in refs_for(packet)}:
            source = self.connection.execute("SELECT extraction_status FROM sources WHERE id=?", (source_id,)).fetchone()
            if source is not None and source["extraction_status"] == "text_spans_indexed":
                raw = normalize(self.source(source_id)[0])
                if raw and any(raw in field for field in fields):
                    raise ValueError("Public prose contains a complete cited source")
        return result


def replace_json(path, document):
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
        temp = Path(handle.name)
        json.dump(document, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    ledger = args.state / "publication-ledger.json"
    import fcntl

    with (args.state / "publication.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ranges = json.loads(ledger.read_text()) if ledger.exists() else {}
        with closing(database(args.state)) as connection:
            preview = Preview(args.state, connection, json.loads(args.policy.read_text()), ranges)
            result = preview.compile(json.loads(args.approval.read_text()))
        replace_json(ledger, ranges)
        replace_json(args.output, result)
    print(f"Prepared {len(result['articles'])} public articles and {len(result['records'])} distinct records.")


if __name__ == "__main__":
    main()
