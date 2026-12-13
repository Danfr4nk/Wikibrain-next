"""Read models and editorial surfaces for long-form WikiBrain articles."""

from collections import Counter
from datetime import date

def date_of(detail, mode):
    value = ((detail.get("event_start") or detail.get("event_date")) if mode == "event" else detail.get("report_date"))
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def anatomy(view, refs_for):
    placements = Counter()
    event = Counter()
    report = Counter()
    citations = {}
    headings = {}
    connections = Counter()
    partial = 0
    for row in view["history"]:
        packet = row["packet"]
        detail = packet["detail"]
        headings[detail["id"]] = row
        placements[row["placement"]] += 1
        partial += packet["coverage"]["status"] != "complete"
        for mode, counts in (("event", event), ("report", report)):
            value = date_of(detail, mode)
            if value is not None:
                counts[value] += 1
        for ref in refs_for(packet):
            citations[(ref["source_id"], ref["first"], ref["last"])] = ref
        for item in packet["placements"]:
            if item["entry_id"] != view["id"] and item["relation"] in {"direct", "indirect"}:
                connections[item["entry_id"]] += 1
    files = {ref["source_id"]: ref["path"] for ref in citations.values()}
    return dict(placements=placements, citations=citations, files=files, event=event,
                report=report, partial=partial, connections=connections, headings=headings)
