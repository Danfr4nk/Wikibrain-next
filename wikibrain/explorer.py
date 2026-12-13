"""Metadata and interface for exploring archive records visually."""

import json

from . import portal
from . import portal_data as data


def index(connection):
    nodes = [{key: row[key] for key in ("id", "title", "kind", "latest")}
             for row in data.entries(connection) if row["kind"] != "provisional"]
    records = {}
    for row in connection.execute(
        """SELECT r.packet_id,r.entry_id,r.id,r.placement,p.document
           FROM entry_revisions r JOIN entries e ON e.id=r.entry_id
           JOIN context_packets p ON p.id=r.packet_id
           WHERE e.kind!='provisional' ORDER BY r.placement!='direct',r.id"""
    ):
        packet = json.loads(row["document"])
        detail = packet["detail"]
        record = records.setdefault(row["packet_id"], {
            "id": row["packet_id"], "title": detail.get("heading") or detail["id"],
            "event": detail.get("event_start") or detail.get("event_date"),
            "report": detail.get("report_date"), "coverage": packet["coverage"]["status"],
            "entry": row["entry_id"], "revision": row["id"], "entries": [],
        })
        record["entries"].append(row["entry_id"])
    return {"nodes": nodes, "records": list(records.values())}


def page(mode):
    if mode not in {"timeline", "paths", "collection"}:
        raise ValueError("Unknown visual explorer view")
    tabs = "".join(
        f'<a href="{portal.link("/explore", view=key)}" data-explore-tab="{key}"'
        + (' aria-current="page"' if key == mode else "")
        + f'>{label}</a>'
        for key, label in (("timeline", "Time slider"), ("paths", "Trace a path"), ("collection", "Context collection"))
    )
    body = f"""
<div data-explorer data-mode="{mode}">
<nav class="tabs explorer-tabs" aria-label="Explorer views">{tabs}</nav>
<div data-explorer-error role="alert" hidden></div>
<section data-explore-view="timeline" {"hidden" if mode != "timeline" else ""}>
<div class="explore-toolbar"><div class="actions">
<button class="button" type="button" data-time-prev aria-label="Previous date">←</button>
<button class="button primary-action" type="button" data-time-play>Play</button>
<button class="button" type="button" data-time-next aria-label="Next date">→</button></div>
<label>Filter by entry <select data-time-filter><option value="">All entries</option></select></label></div>
<div data-time-view class="time-board panel">
<div class="time-display"><div><p class="eyebrow">SELECTED DATE</p><p class="time-date" data-time-date>Loading…</p></div>
<div class="time-legend"><span class="legend-event">Event date</span><span class="legend-report">Report date</span></div></div>
<div class="time-bars" data-time-bars aria-label="Recorded dates"></div>
<label class="scrubber"><span>Scrub through dates</span><input data-time-range type="range" min="0" max="0" value="0"></label>
</div><div class="workspace-panels time-lanes"><section class="panel padded"><h2>Events</h2><div data-time-lane="event"></div></section>
<section class="panel padded"><h2>Reports</h2><div data-time-lane="report"></div></section></div>
</section>
<section data-explore-view="paths" {"hidden" if mode != "paths" else ""}>
<div class="explore-toolbar"><div class="actions"><label>From <select data-path-from></select></label>
<label>To <select data-path-to></select></label>
<button class="button primary-action" type="button" data-path-run>Trace</button></div>
<div class="actions"><button class="button" type="button" data-path-flip>Swap</button>
<button class="button" type="button" data-path-pin disabled>Collect path records</button></div></div>
<div class="panel path-panel"><div class="path-effects" aria-hidden="true"></div>
<div data-path-status aria-live="polite">Loading entries…</div><div class="path-stops" data-path-stops></div></div>
<div class="path-evidence" data-path-evidence></div>
</section>
<section data-explore-view="collection" {"hidden" if mode != "collection" else ""}>
<div class="explore-toolbar"><div class="actions"><label>Add records from <select data-collection-entry></select></label>
<button type="button" class="button" data-collection-add>Add entry</button></div>
<button type="button" class="button" data-collection-clear>Clear collection</button></div>
<div class="collection-layout"><section class="panel padded"><h2>Collected records <span data-collection-count>0</span></h2>
<div data-collection-list></div></section>
<section class="panel padded collection-export"><h2>Agent context</h2>
<label>Question or task<textarea data-context-task rows="3" placeholder="What should the agent investigate?"></textarea></label>
<div class="actions"><button class="button primary-action" data-context-copy type="button">Copy context</button>
<button class="button" data-context-download type="button">Download JSON</button></div>
<p role="status" data-context-status></p></section></div>
</section></div>"""
    return portal.shell("Visual explorer", portal.header("WIKIBRAIN", "Visual explorer") + body, "/explore")
