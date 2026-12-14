"""Persist cited context packets and append entry revisions."""

import hashlib
import json
import re
from pathlib import Path


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def install(connection, name):
    connection.executescript(Path(__file__).with_name(name + ".sql").read_text())


def citation(connection, source_id, first, last, *, receipts=None):
    if type(source_id) is not int or type(first) is not int or type(last) is not int or not 0 < first <= last:
        raise ValueError("Invalid source or line range")
    row = connection.execute(
        """SELECT id AS source_id,batch_id,path,sha256,size
           FROM sources WHERE id=?""", (source_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"Unknown source {source_id}")
    result = dict(row)
    batch_id = row["batch_id"]
    if receipts is None:
        receipts = {}
    if batch_id not in receipts:
        receipt = connection.execute("SELECT receipt_json FROM batches WHERE batch_id=?", (batch_id,)).fetchone()
        receipts[batch_id] = {item["source_id"]: item for item in json.loads(receipt[0])["files"]}
    file = receipts[batch_id][source_id]
    if last > file["lines_read"]:
        raise ValueError(f"Line range outside indexed source {source_id}")
    passages = connection.execute(
        """SELECT line_number, text FROM passages
           WHERE source_id=? AND line_number BETWEEN ? AND ? ORDER BY line_number""",
        (source_id, first, last),
    ).fetchall()
    if not passages:
        raise ValueError("Citation must include an indexed passage")
    return {**result, "first": first, "last": last, "passages": [dict(p) for p in passages]}


def populate(connection, packet):
    """Store an immutable packet and append an operation to each relevant entry."""
    return populate_many(connection, [packet])[0]


def populate_many(connection, packets, *, record_review=True):
    """Commit a set of packets together and reuse their batch receipts."""
    install(connection, "entries")
    receipts = {}
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        return [_populate(connection, packet, receipts, record_review) for packet in packets]


def _populate(connection, packet, receipts, record_review):
    detail = packet["detail"]
    if not all(isinstance(detail.get(key), str) and detail[key].strip() for key in ("id", "text")):
        raise ValueError("Detail requires an ID and complete text")
    if not detail["citations"]:
        raise ValueError("Detail requires a citation")
    resolved_detail = {**detail, "citations": [citation(connection, **ref, receipts=receipts) for ref in detail["citations"]]}
    evidence = [
        {**item, "citation": citation(connection, **item["citation"], receipts=receipts)}
        for item in packet["evidence"]
    ]
    placements = list(packet["placements"])
    unresolved = [p for p in placements if p["relation"] == "unresolved"]
    concrete = [p for p in placements if p["relation"] in {"direct", "indirect"}]
    if len(unresolved) + len(concrete) != len(placements):
        raise ValueError("Invalid placement relation")
    if len({p["entry_id"] for p in placements}) != len(placements):
        raise ValueError("An entry can occur only once in a packet's placement list")
    if (record_review and packet["coverage"].get("status") != "complete") or unresolved or not concrete:
        concrete.append({
            "entry_id": "provisional-" + fingerprint(detail["id"]),
            "title": "Unresolved placement for " + detail["id"],
            "kind": "provisional",
            "relation": "provisional",
        })
    windows = {
        key: [{**item, "citation": citation(connection, **item["citation"], receipts=receipts)} for item in items]
        for key, items in packet.get("time_windows", {}).items()
    }
    locations = [
        {**item, "citation": citation(connection, **item["citation"], receipts=receipts)}
        for item in packet.get("locations", [])
    ]
    body = {**packet, "detail": resolved_detail, "evidence": evidence,
            "time_windows": windows, "locations": locations}
    packet_id = fingerprint(body)
    connection.execute("INSERT OR IGNORE INTO context_packets VALUES (?,?)", (packet_id, encode(body)))
    for placement in concrete:
        entry = placement["entry_id"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,127}", entry):
            raise ValueError("Invalid entry ID")
        identity = (entry, placement["title"], placement["kind"])
        connection.execute("INSERT OR IGNORE INTO entries VALUES (?,?,?)", identity)
        existing = connection.execute("SELECT * FROM entries WHERE id=?", (entry,)).fetchone()
        if tuple(existing) != identity:
            raise ValueError(f"Entry identity conflicts for {entry}")
        for alias in placement.get("aliases", []):
            if not isinstance(alias, str) or not alias.strip():
                raise ValueError("Entry alias must be nonempty text")
            connection.execute("INSERT OR IGNORE INTO entry_aliases VALUES (?,?)", (entry, alias.strip()))
        connection.execute(
            """INSERT OR IGNORE INTO entry_revisions(entry_id,packet_id,placement) VALUES (?,?,?)""",
            (entry, packet_id, placement["relation"]),
        )
    return packet_id


def entry_view(connection, entry_id, revision=None):
    entry = connection.execute("SELECT * FROM entries WHERE id=?", (entry_id,)).fetchone()
    if entry is None:
        raise ValueError("Unknown entry")
    if revision is not None and not connection.execute(
        "SELECT 1 FROM entry_revisions WHERE entry_id=? AND id=?", (entry_id, revision)
    ).fetchone():
        raise ValueError("Unknown entry revision")
    rows = connection.execute(
        """SELECT r.id,r.packet_id,r.placement,p.document FROM entry_revisions r
           JOIN context_packets p ON p.id=r.packet_id
           WHERE r.entry_id=? AND r.id<=COALESCE(?,r.id) ORDER BY r.id""", (entry_id, revision)
    ).fetchall()
    history = [{"revision": row["id"], "packet_id": row["packet_id"], "placement": row["placement"],
                "packet": json.loads(row["document"])} for row in rows]
    return {**dict(entry), "revision": history[-1]["revision"], "history": history}



def main():
    import argparse
    from contextlib import closing

    from .intake import database

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("packet", type=Path)
    args = parser.parse_args()
    if not (args.state / "archive.sqlite3").is_file():
        parser.error("Archive has not been initialized")
    try:
        with closing(database(args.state)) as connection:
            print(encode({"packet_id": populate(connection, json.loads(args.packet.read_text()))}))
    except (OSError, KeyError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
