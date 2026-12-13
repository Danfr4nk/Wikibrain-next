"""Preregistered, corpus-pinned tests and revision history."""

import json

from .corpus import snapshot
from .entries import encode, install

DIRECTIONS = {"supports", "challenges", "mixed", "indeterminate"}


def register(connection, hypothesis_id, statement, protocol):
    if not hypothesis_id.strip() or not statement.strip():
        raise ValueError("Hypothesis requires an ID and falsifiable statement")
    for key in ("test", "counterexample", "method"):
        if not isinstance(protocol.get(key), str) or not protocol[key].strip():
            raise ValueError(f"Preregister {key}")
    for key in ("min_support", "max_challenges"):
        if type(protocol.get(key)) is not int or protocol[key] < (1 if key == "min_support" else 0):
            raise ValueError(f"Invalid preregistered {key}")
    install(connection, "entries")
    install(connection, "synthesis")
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute("SELECT max(revision) FROM hypotheses WHERE id=?", (hypothesis_id,)).fetchone()[0]
        revision = 1 if previous is None else previous + 1
        connection.execute("INSERT INTO hypotheses VALUES (?,?,?,?,?)",
                           (hypothesis_id, revision, statement, encode(protocol), previous))
        connection.execute(
            """INSERT INTO synthesis_queue VALUES (?,?,1,'pending','Preregistered')
               ON CONFLICT(hypothesis_id) DO UPDATE SET revision=excluded.revision,
               generation=synthesis_queue.generation+1,status='pending',reason=excluded.reason""",
            (hypothesis_id, revision),
        )
    return revision


def run_test(connection, hypothesis_id, method, judge):
    with connection:
        connection.execute("BEGIN")
        job = connection.execute(
            """SELECT q.*,h.statement,h.protocol FROM synthesis_queue q JOIN hypotheses h
               ON q.hypothesis_id=h.id AND q.revision=h.revision WHERE q.hypothesis_id=?""", (hypothesis_id,)
        ).fetchone()
        if job is None or job["status"] != "pending":
            raise ValueError("Hypothesis has no pending test")
        protocol = json.loads(job["protocol"])
        if method != protocol["method"]:
            raise ValueError("Judge does not match preregistered method")
        corpus = snapshot(connection)
        entry_revisions = []
        for row in connection.execute(
            """SELECT r.id,r.entry_id,p.document FROM entry_revisions r
               JOIN context_packets p ON p.id=r.packet_id ORDER BY r.id"""
        ):
            packet = json.loads(row["document"])
            references = packet["detail"]["citations"] + [item["citation"] for item in packet["evidence"]]
            entry_revisions.append((row["entry_id"], row["id"], references))

    sources = {row["source_id"]: row for row in corpus["sources"]}
    counts = {direction: 0 for direction in sorted(DIRECTIONS)}
    failures = []
    evidence = []
    counted = set()
    for passage in corpus["passages"]:
        try:
            direction = judge(job["statement"], protocol, dict(passage))
            if direction not in DIRECTIONS:
                raise ValueError("Judge returned an unknown direction")
        except (OSError, ValueError, RuntimeError) as error:
            failures.append({"passage_id": passage["passage_id"], "error": str(error)})
            continue
        key = (passage["sha256"], passage["line_number"], direction)
        if key not in counted:
            counts[direction] += 1
            counted.add(key)
        entry_refs = [
            {"entry_id": entry_id, "revision": revision}
            for entry_id, revision, refs in entry_revisions
            if any(ref["source_id"] == passage["source_id"] and
                   ref["first"] <= passage["line_number"] <= ref["last"] for ref in refs)
        ]
        evidence.append({**passage, "path": sources[passage["source_id"]]["path"],
                         "batch_id": sources[passage["source_id"]]["batch_id"],
                         "direction": direction, "entry_revisions": entry_refs})
    uncovered = [row for row in corpus["sources"] if row["extraction_status"] != "text_spans_indexed"]
    outcome = "inconclusive"
    if not failures and not uncovered:
        if counts["challenges"] + counts["mixed"] > protocol["max_challenges"]:
            outcome = "challenged"
        elif counts["supports"] >= protocol["min_support"]:
            outcome = "supported_under_test"
    result = {"hypothesis_id": hypothesis_id, "revision": job["revision"], "generation": job["generation"],
              "statement": job["statement"], "protocol": protocol, "snapshot": corpus["id"],
              "expected_passages": len(corpus["passages"]), "judged_passages": len(evidence),
              "outcome": outcome, "counts": counts, "uncovered_sources": uncovered,
              "failures": failures, "evidence": evidence}
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT INTO synthesis_results(hypothesis_id,revision,generation,snapshot_id,status,result) VALUES (?,?,?,?,?,?)",
            (hypothesis_id, job["revision"], job["generation"], corpus["id"], outcome, encode(result)),
        )
        connection.execute(
            """UPDATE synthesis_queue SET status='done' WHERE hypothesis_id=?
               AND revision=? AND generation=? AND status='pending'""",
            (hypothesis_id, job["revision"], job["generation"]),
        )
    return result


def retire(connection, hypothesis_id, reason):
    if not reason.strip():
        raise ValueError("Record why the hypothesis was retired")
    with connection:
        updated = connection.execute(
            "UPDATE synthesis_queue SET status='retired',reason=? WHERE hypothesis_id=?",
            (reason, hypothesis_id),
        )
        if not updated.rowcount:
            raise ValueError("Unknown hypothesis")
