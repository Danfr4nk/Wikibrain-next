"""Plan, resume, and replay offline or explicitly authorized Jev cross-checks."""

import argparse
import json
import math
import os
import re
from collections import Counter
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .corpus import snapshot
from .entries import encode, fingerprint, install, populate
from .intake import database
from .timing import timing

MODEL = "jev-1.14.0"
URL = "https://api.typesafe.ai/v1/systemone"
PAIR_QUESTIONS = {
    "same_event": "Does `candidate` describe the same occurrence as `anchor`?",
    "related": "Is there a meaningful relationship between `candidate` and `anchor`?",
    "relevant": "Does `candidate` add context relevant to understanding `anchor`?",
    "contemporaneous": "Was the observation in `candidate` made around the event time described in `anchor`?",
    "material": "Does `candidate` illuminate the immediate setting of the occurrence in `anchor`?",
    "differs": "Does `candidate` make an assertion incompatible with `anchor` about the same occurrence?",
}
PLACEMENTS = {
    "direct": "The entry is directly about the detail.",
    "indirect": "The detail adds useful context about the entry's subject indirectly.",
    "unrelated": "The detail does not belong on this entry.",
    "unresolved": "Relevance cannot be decided with the given evidence.",
}


def noul(question):
    return {"type": "noul", "instructions": question}


def choice(question, criteria):
    return {"type": "choice", "instructions": question, "criteria": criteria}


def quote_state(passage):
    state = {"id": str(passage["passage_id"]), "text": passage["text"]}
    if passage.get("annotations"):
        state["source_annotations"] = passage["annotations"]
    return state


def pair_request(anchor, candidate):
    return {"model": MODEL,
            "state": {"anchor": quote_state(anchor), "candidate": quote_state(candidate)},
            "questions": {key: noul({"question": question, "evidence": "Assess the quoted records as evidence."})
                          for key, question in PAIR_QUESTIONS.items()}}


def placement_request(anchor, evidence, entry):
    return {
        "model": MODEL,
        "state": {"anchor": quote_state(anchor), "evidence": [quote_state(row) for row in evidence],
                  "entry": {k: entry[k] for k in ("entry_id", "title", "kind")}},
        "questions": {
            "placement": choice("How does the detail in `anchor` belong on `entry` in this context?", PLACEMENTS)
        },
    }


def plan(connection, anchor_id, approved_candidates=None, placements=(), detail_fields=None,
         annotations=None, window_minutes=360):
    """Capture full expected coverage and the exact approved-subset request bodies."""
    if type(window_minutes) is not int or not 0 <= window_minutes <= 525600:
        raise ValueError("Window must be between zero and 525600 minutes")
    annotations = {} if annotations is None else annotations
    install(connection, "jev")
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        inventory = snapshot(connection)
        rows = {p["passage_id"]: p for p in inventory["passages"]}
        if anchor_id not in rows:
            raise ValueError("Anchor passage does not exist")
        annotated_ids = {str(pid) for pid in rows}
        if annotations.keys() - annotated_ids:
            raise ValueError("Annotations refer to unknown passage IDs")
        anchor = rows.pop(anchor_id)
        if str(anchor_id) in annotations:
            anchor = {**anchor, "annotations": annotations[str(anchor_id)]}
        allowed = set(rows) if approved_candidates is None else set(approved_candidates)
        if not allowed <= rows.keys():
            raise ValueError("Candidate IDs must be distinct from the anchor and exist in the snapshot")
        sources = {row["source_id"]: row for row in inventory["sources"]}
        expected = Counter(row["source_class"] for row in rows.values())
        candidates = [{**rows[pid], "annotations": annotations.get(str(pid), {})} for pid in sorted(allowed)]
        tasks = [{"candidate": row, "request": pair_request(anchor, row),
                  "window": timing(anchor.get("annotations", {}), row["annotations"], window_minutes)}
                 for row in candidates]
        # Prioritize temporal neighbors while keeping every authorized comparison.
        priority = {"during": 0, "before": 1, "after": 1, "unknown": 2, "outside": 3}
        tasks.sort(key=lambda task: (priority[task["window"]], task["candidate"]["passage_id"]))
        placement_tasks = [{"entry": entry, "request": placement_request(anchor, candidates, entry)}
                           for entry in placements]
        body = {
            "snapshot": inventory["id"], "anchor": anchor, "tasks": tasks, "placement_tasks": placement_tasks,
            "expected": dict(expected), "withheld": dict(Counter(rows[pid]["source_class"] for pid in rows.keys() - allowed)),
            "uncovered_sources": [row for row in sources.values() if row["extraction_status"] != "text_spans_indexed"],
            "detail_fields": detail_fields or {}, "window_minutes": window_minutes,
        }
        plan_id = fingerprint(body)
        connection.execute("INSERT OR IGNORE INTO jev_plans VALUES (?,?)", (plan_id, encode(body)))
    return plan_id


def load_plan(connection, plan_id):
    row = connection.execute("SELECT body FROM jev_plans WHERE id=?", (plan_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown plan")
    body = json.loads(row[0])
    if fingerprint(body) != plan_id:
        raise ValueError("Plan content has changed")
    return body


def probability(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1


def validate_response(request, response):
    if response["model"] != request["model"] or set(response["answers"]) != set(request["questions"]):
        raise ValueError("Jev response model or answer keys differ from request")
    for key, question in request["questions"].items():
        answer = response["answers"][key]
        kind = question["type"]
        if answer["type"] != kind:
            raise ValueError(f"Jev answer type differs for {key}")
        if kind == "noul":
            if not probability(answer["noul"]):
                raise ValueError(f"Invalid Noul probability for {key}")
        else:
            criteria = question["criteria"]
            levels = set(criteria) if kind == "choice" else {str(i) for i in range(len(criteria))}
            probs = answer["probabilities"]
            if (set(probs) != levels or not all(probability(p) for p in probs.values()) or
                    not math.isclose(sum(probs.values()), 1, abs_tol=0.02) or
                    not probability(answer["confidence"])):
                raise ValueError(f"Invalid distribution or confidence for {key}")
            if kind == "choice" and answer["choice"] not in levels:
                raise ValueError(f"Invalid Choice result for {key}")
            if kind == "score" and (type(answer["score"]) not in (int, float) or
                                    not 0 <= answer["score"] <= len(criteria) - 1 or set(answer["legend"]) != levels):
                raise ValueError(f"Invalid Score result for {key}")
    usage = response["usage"]
    if any(type(usage[key]) is not int or usage[key] < 0 for key in ("input_tokens", "output_tokens")):
        raise ValueError("Invalid token usage")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def live_transport(key):
    opener = build_opener(NoRedirect())

    def send(body):
        raw = encode(body).encode()
        if len(raw) > 24000:
            raise ValueError("Request outside conservative local byte limit; replan with smaller cited spans")
        request = Request(URL, data=raw, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        }, method="POST")
        try:
            with opener.open(request, timeout=25) as response:
                raw_reply = response.read(4 * 1024 * 1024 + 1)
                if len(raw_reply) > 4 * 1024 * 1024:
                    raise RuntimeError("TypeSafe response exceeds local size limit")
                return raw_reply.decode("utf-8")
        except HTTPError as error:
            status = error.code
            error.close()
            raise RuntimeError(f"TypeSafe returned HTTP {status}") from None
        except (URLError, TimeoutError, OSError):
            raise RuntimeError("TypeSafe network request failed") from None
    return send


def execute_offline(connection, plan_id, transport, limit=None):
    """Transport is injected for synthetic tests. Results survive interrupted runs."""
    if limit is not None and limit < 0:
        raise ValueError("Request limit cannot be negative")
    body = load_plan(connection, plan_id)
    failures = []
    attempted = cached = succeeded = 0
    for task in body["tasks"] + body["placement_tasks"]:
        request = task["request"]
        request_id = fingerprint(request)
        if connection.execute("SELECT 1 FROM jev_responses WHERE request_id=?", (request_id,)).fetchone():
            cached += 1
            continue
        if limit is not None and attempted >= limit:
            continue
        attempted += 1
        try:
            raw = transport(request)
            response = json.loads(raw)
            validate_response(request, response)
            with connection:
                connection.execute("INSERT OR IGNORE INTO jev_responses VALUES (?,?,?,?)",
                                   (request_id, response["model"], encode(request), raw))
            succeeded += 1
        except (OSError, KeyError, ValueError, RuntimeError, TypeError) as error:
            failure = str(error)
            with connection:
                connection.execute("INSERT INTO jev_attempts(plan_id,request_id,failure) VALUES (?,?,?)",
                                   (plan_id, request_id, failure))
            failures.append({"request_id": request_id, "error": failure})
    return {"attempted": attempted, "succeeded": succeeded, "cached": cached, "failures": failures}


def execute_live(connection, plan_id, approved_plan, key, limit=None):
    if plan_id != approved_plan or not re.fullmatch(r"[0-9a-f]{64}", approved_plan):
        raise ValueError("Live inference requires the exact approved plan SHA-256")
    if not key:
        raise ValueError("Set the server-side TYPESAFE_API_KEY")
    if limit is not None and limit < 0:
        raise ValueError("Request limit cannot be negative")
    body = load_plan(connection, plan_id)
    requests = [(fingerprint(task["request"]), task["request"])
                for task in body["tasks"] + body["placement_tasks"]]
    if len({request_id for request_id, _ in requests}) != len(requests):
        raise ValueError("Approved plan has duplicate request bodies")
    if any(len(encode(request).encode()) > 24000 for _, request in requests):
        raise ValueError("Approved plan contains an oversized request")
    install(connection, "jev")
    send = live_transport(key)
    attempted = 0
    for request_id, request in requests:
        if limit is not None and attempted >= limit:
            break
        # A reservation is consumed before I/O. A timeout or crash cannot
        # cause a second unauthorized submission on a later invocation.
        with connection:
            claimed = connection.execute(
                """INSERT OR IGNORE INTO jev_live_deliveries(plan_id,request_id,status)
                   VALUES (?,?,'reserved')""", (plan_id, request_id),
            ).rowcount
        if not claimed:
            continue
        attempted += 1
        raw = None
        try:
            received = send(request)
            if key in received:
                raise RuntimeError("TypeSafe response contained the server credential")
            raw = received
            response = json.loads(raw)
            validate_response(request, response)
        except (OSError, KeyError, ValueError, RuntimeError, TypeError) as error:
            # Validation errors can include response-controlled data. Limit
            # persisted error text to our fixed field labels and HTTP codes.
            message = str(error)
            safe_runtime_error = (
                message in {"TypeSafe network request failed", "TypeSafe response exceeds local size limit",
                            "TypeSafe response contained the server credential"} or
                re.fullmatch(r"TypeSafe returned HTTP [0-9]{3}", message)
            )
            failure = message if isinstance(error, RuntimeError) and safe_runtime_error else "Invalid TypeSafe response"
            with connection:
                connection.execute(
                    """UPDATE jev_live_deliveries SET status='failed',raw_response=?,failure=?
                       WHERE plan_id=? AND request_id=?""", (raw, failure, plan_id, request_id),
                )
            continue
        with connection:
            connection.execute(
                """UPDATE jev_live_deliveries SET status='succeeded',raw_response=?
                   WHERE plan_id=? AND request_id=?""", (raw, plan_id, request_id),
            )
            connection.execute(
                """INSERT INTO jev_responses VALUES (?,?,?,?)
                   ON CONFLICT(request_id) DO UPDATE SET model=excluded.model,
                       request=excluded.request,raw_response=excluded.raw_response""",
                (request_id, response["model"], encode(request), raw),
            )
    report = live_status(connection, plan_id)
    return {"attempted_this_invocation": attempted, **report}


def live_status(connection, plan_id):
    body = load_plan(connection, plan_id)
    install(connection, "jev")
    report = []
    failures = []
    for task in body["tasks"] + body["placement_tasks"]:
        request_id = fingerprint(task["request"])
        row = connection.execute(
            """SELECT status,failure FROM jev_live_deliveries
               WHERE plan_id=? AND request_id=?""", (plan_id, request_id),
        ).fetchone()
        status = row["status"] if row else "unsubmitted"
        report.append({"request_id": request_id, "status": status})
        if status in {"failed", "reserved"}:
            failures.append({"request_id": request_id,
                             "error": row["failure"] or "Delivery outcome unknown; reservation consumed"})
    return {"plan_sha256": plan_id, "planned_requests": len(report),
            "consumed_deliveries": sum(row["status"] != "unsubmitted" for row in report),
            "succeeded": sum(row["status"] == "succeeded" for row in report),
            "requests": report, "failures": failures}


def reference(row):
    return {"source_id": row["source_id"], "first": row["line_number"], "last": row["line_number"]}


def assemble(connection, plan_id, policy):
    """Apply pilot-calibrated policy to cached answers without inference."""
    if set(policy) != {"include", "review", "placement"} or not all(probability(v) for v in policy.values()):
        raise ValueError("Supply include, review, and placement probability thresholds")
    if policy["review"] >= policy["include"]:
        raise ValueError("Review threshold must be below include threshold")
    body = load_plan(connection, plan_id)
    anchor = body["anchor"]
    checked = Counter()
    windows = {"before": [], "during": [], "after": []}
    locations = []
    pending = []
    evidence = []
    placements = []

    def lookup(task):
        digest = fingerprint(task["request"])
        response = connection.execute("SELECT raw_response FROM jev_responses WHERE request_id=?", (digest,)).fetchone()
        if response is None:
            failure = connection.execute(
                """SELECT failure FROM jev_attempts WHERE plan_id=? AND request_id=? ORDER BY id DESC LIMIT 1""",
                (plan_id, digest),
            ).fetchone()
            pending.append({"request_id": digest, "candidate": task["candidate"]["passage_id"] if "candidate" in task
                            else task["entry"]["entry_id"], "last_failure": failure[0] if failure else None})
            return None
        return json.loads(response[0])["answers"]

    for task in body["tasks"]:
        row = task["candidate"]
        answers = lookup(task)
        if answers is None:
            continue
        checked[row["source_class"]] += 1
        values = {key: answers[key]["noul"] for key in PAIR_QUESTIONS}
        signals = {key: values[key] for key in ("same_event", "related", "relevant", "differs")}
        signals["contemporaneous_and_material"] = min(values["contemporaneous"], values["material"])
        window = task["window"]
        observation = {"text": row["text"], "citation": reference(row), "window": window,
                       "source_class": row["source_class"], "annotations": row["annotations"]}
        if window in windows:
            windows[window].append(observation)
        if row["annotations"].get("location") and (window in windows or
                                                   max(signals.values()) >= policy["review"]):
            locations.append(observation)
        if max(signals.values()) >= policy["review"]:
            tags = [key for key, value in signals.items() if value >= policy["include"]]
            evidence.append({"relation": ", ".join(tags) if tags else "unresolved relationship",
                             **observation, "judgments": values})
    for task in body["placement_tasks"]:
        answers = lookup(task)
        entry = task["entry"]
        relation = "unresolved"
        if answers is not None:
            answer = answers["placement"]
            if answer["probabilities"][answer["choice"]] >= policy["placement"]:
                relation = answer["choice"]
        if relation != "unrelated":
            placements.append({**entry, "relation": relation})
    partial = pending or body["withheld"] or body["uncovered_sources"]
    detail = {**anchor.get("annotations", {}), **body["detail_fields"], "id": body["detail_fields"].get("id", f"passage-{anchor['passage_id']}"),
              "text": body["detail_fields"].get("text", anchor["text"]), "citations": [reference(anchor)]}
    return {"detail": detail, "evidence": evidence, "placements": placements,
            "time_windows": windows, "locations": locations,
            "coverage": {"status": "partial" if partial else "complete", "snapshot": body["snapshot"],
                         "expected": body["expected"], "checked": dict(checked), "withheld": body["withheld"],
                         "uncovered_sources": body["uncovered_sources"], "pending": pending,
                         "plan": plan_id, "policy": policy}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    planner = sub.add_parser("plan")
    planner.add_argument("anchor", type=int)
    planner.add_argument("--candidate", type=int, action="append")
    planner.add_argument("--placement-catalog", type=Path)

    planner.add_argument("--detail-fields", type=Path)
    planner.add_argument("--annotations", type=Path)
    planner.add_argument("--window-minutes", type=int, default=360)
    live = sub.add_parser("execute-live")
    live.add_argument("plan")
    live.add_argument("--approved-plan-sha256", required=True)
    live.add_argument("--limit", type=int)
    show = sub.add_parser("show-plan")
    show.add_argument("plan")
    packet = sub.add_parser("packet")
    packet.add_argument("plan")
    packet.add_argument("--policy", type=Path, required=True)
    packet.add_argument("--populate", action="store_true")
    args = parser.parse_args()
    if not (args.state / "archive.sqlite3").is_file():
        parser.error("Archive has not been initialized")
    try:
        with closing(database(args.state)) as connection:
            if args.command == "plan":
                entries = json.loads(args.placement_catalog.read_text()) if args.placement_catalog else []
                fields = json.loads(args.detail_fields.read_text()) if args.detail_fields else {}
                annotations = json.loads(args.annotations.read_text()) if args.annotations else None
                result = {"plan_sha256": plan(connection, args.anchor, args.candidate, entries, fields,
                                              annotations, args.window_minutes)}
            elif args.command == "show-plan":
                result = load_plan(connection, args.plan)
            elif args.command == "execute-live":
                result = execute_live(connection, args.plan, args.approved_plan_sha256,
                                      os.getenv("TYPESAFE_API_KEY"), args.limit)
            else:
                result = assemble(connection, args.plan, json.loads(args.policy.read_text()))
                if args.populate:
                    result["packet_id"] = populate(connection, result)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result.get("failures")))


if __name__ == "__main__":
    raise SystemExit(main())
