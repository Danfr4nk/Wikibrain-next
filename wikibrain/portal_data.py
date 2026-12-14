"""Read models for the private WikiBrain portal."""

import json
from collections import Counter
from itertools import combinations


def entries(connection, phrase="", kind="", order="title", match_records=False):
    sort = "latest DESC, e.title COLLATE NOCASE" if order == "recent" else "e.title COLLATE NOCASE"
    return [dict(row) for row in connection.execute(
        f"""SELECT e.*,count(r.id) AS revisions,max(r.id) AS latest,
                   (SELECT json_extract(p.document,'$.detail.text')
                    FROM entry_revisions x JOIN context_packets p ON p.id=x.packet_id
                    WHERE x.entry_id=e.id AND COALESCE(json_extract(p.document,'$.detail.format'),'')<>'metadata'
                    ORDER BY x.placement!='direct', x.id LIMIT 1) AS intro
            FROM entries e JOIN entry_revisions r ON e.id=r.entry_id
            WHERE (?='' OR e.kind=?) AND (
                ?='' OR instr(lower(e.title),lower(?))>0
                OR EXISTS (SELECT 1 FROM entry_aliases a WHERE a.entry_id=e.id
                           AND instr(lower(a.alias),lower(?))>0)
                OR (? AND EXISTS (SELECT 1 FROM entry_revisions y JOIN context_packets packet ON packet.id=y.packet_id
                    WHERE y.entry_id=e.id AND (
                    instr(lower(json_extract(packet.document,'$.detail.heading')),lower(?))>0 OR
                    instr(lower(json_extract(packet.document,'$.detail.text')),lower(?))>0))))
            GROUP BY e.id ORDER BY {sort}""",
        (kind, kind, phrase, phrase, phrase, match_records, phrase, phrase),
    )]


def stats(connection):
    row = connection.execute(
        """SELECT
           (SELECT count(*) FROM entries WHERE kind!='provisional') AS entries,
           (SELECT count(*) FROM entries WHERE kind='provisional') AS provisional,
           (SELECT count(*) FROM sources) AS sources,
           (SELECT count(*) FROM passages) AS passages,
           (SELECT count(*) FROM context_packets) AS packets,
           (SELECT count(*) FROM batches) AS batches"""
    ).fetchone()
    return dict(row)


def timeline(connection, date_field, since="", until=""):
    result = []
    for row in connection.execute(
        """SELECT e.title,e.kind,e.id AS entry_id,r.id AS revision,r.packet_id,r.placement,
                  p.document FROM entry_revisions r JOIN entries e ON e.id=r.entry_id
                  JOIN context_packets p ON p.id=r.packet_id WHERE e.kind!='provisional'
                  ORDER BY r.placement!='direct',r.id"""
    ):
        detail = json.loads(row["document"])["detail"]
        value = (detail.get("event_start") or detail.get("event_date")) if date_field == "event" else detail.get("report_date")
        if isinstance(value, str) and value and (not since or value[:10] >= since) and (not until or value[:10] <= until):
            record = {k: v for k, v in dict(row).items() if k != "document"}
            result.append({**record, "detail": detail, "date": value})
    return sorted(result, key=lambda row: (row["date"], row["revision"]))


def graph(connection, center=None, max_nodes=30):
    weights = Counter()
    packet_members = {}
    for row in connection.execute(
        """SELECT r.packet_id,e.id FROM entry_revisions r JOIN entries e ON e.id=r.entry_id
           WHERE e.kind!='provisional' ORDER BY r.packet_id,e.id"""
    ):
        packet_members.setdefault(row["packet_id"], []).append(row["id"])
    for members in packet_members.values():
        weights.update(combinations(members, 2))
    catalog = {row["id"]: row for row in entries(connection)}
    catalog = {key: value for key, value in catalog.items() if value["kind"] != "provisional"}
    if center is not None and center not in catalog:
        raise ValueError("Choose a named entry")
    if not catalog:
        return {"nodes": [], "edges": [], "center": None, "omitted": 0}
    center = center or max(catalog, key=lambda key: catalog[key]["revisions"])
    order = sorted(catalog, key=lambda key: (key != center,
                   -weights.get(tuple(sorted((key, center))), 0), -catalog[key]["revisions"], key))
    picked = order[:max_nodes]
    chosen = set(picked)
    return {"center": center, "omitted": len(catalog) - len(picked),
            "nodes": [{k: catalog[key][k] for k in ("id", "title", "kind", "revisions")} for key in picked],
            "edges": [{"a": a, "b": b, "packets": count} for (a, b), count in sorted(weights.items())
                      if a in chosen and b in chosen]}


def source_rows(connection, batch="", source_class=""):
    return [dict(row) for row in connection.execute(
        """SELECT s.*,count(p.id) AS passages FROM sources s LEFT JOIN passages p ON p.source_id=s.id
           WHERE (?='' OR batch_id=?) AND (?='' OR source_class=?)
           GROUP BY s.id ORDER BY batch_id,path""", (batch, batch, source_class, source_class)
    )]


def source_backlinks(connection, source_id, first=1, last=2147483647):
    return [dict(row) for row in connection.execute(
        """SELECT DISTINCT e.id,e.title,r.id AS revision FROM entries e
           JOIN entry_revisions r ON r.entry_id=e.id JOIN context_packets p ON p.id=r.packet_id
           JOIN json_tree(p.document) j ON j.type='object'
           WHERE e.kind!='provisional'
             AND json_extract(p.document,j.fullkey || '.source_id')=?
             AND json_extract(p.document,j.fullkey || '.first')<=?
             AND json_extract(p.document,j.fullkey || '.last')>=?
           ORDER BY e.title,r.id""", (source_id, last, first)
    )]


def batches(connection):
    return [json.loads(row["receipt_json"]) for row in connection.execute(
        "SELECT receipt_json FROM batches ORDER BY rowid DESC"
    )]


def coverage(connection):
    counts = Counter()
    for row in connection.execute(
        "SELECT json_extract(document,'$.coverage.status') AS status,count(*) AS total FROM context_packets GROUP BY status"
    ):
        counts[row["status"] or "unknown"] = row["total"]
    return {"stats": stats(connection), "packet_status": dict(counts),
            "batches": batches(connection), "sources": source_rows(connection)}


def synthesis(connection):
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hypotheses'"
    ).fetchone()
    if not exists:
        return []
    return [dict(row) for row in connection.execute(
        """SELECT h.id,h.revision,h.statement,h.protocol,q.status,q.reason,
                  (SELECT status FROM synthesis_results r
                   WHERE r.hypothesis_id=h.id AND r.revision=h.revision ORDER BY r.generation DESC LIMIT 1) AS outcome
           FROM hypotheses h JOIN synthesis_queue q ON q.hypothesis_id=h.id AND q.revision=h.revision
           ORDER BY h.id"""
    )]



def packet(connection, digest):
    row = connection.execute("SELECT document FROM context_packets WHERE id=?", (digest,)).fetchone()
    if row is None:
        raise ValueError("Unknown context packet")
    placements = [dict(record) for record in connection.execute(
        """SELECT e.id,e.title,e.kind,r.id AS revision,r.placement FROM entry_revisions r
           JOIN entries e ON e.id=r.entry_id WHERE r.packet_id=? ORDER BY e.kind='provisional',e.title""",
        (digest,),
    )]
    return {"id": digest, "packet": json.loads(row["document"]), "placements": placements}
