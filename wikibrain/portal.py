"""Server-rendered pages for the private archive, with optional browser tools."""

import html
import json
import re

from .article_design import anatomy, date_of
from urllib.parse import urlencode

from . import portal_data as data
from .entries import citation
from .legacy_reader import markdown_renderer

NAVIGATION = (
    ("Explore", (("/", "⌂", "Overview"), ("/entries", "▤", "All entries"),
                 ("/explore", "✷", "Visual explorer"), ("/timeline", "◷", "Timeline"), ("/graph", "⌘", "Connections"),
                 ("/library", "◇", "Reading list"), ("/artwork", "✦", "Artwork"))),
    ("Workspace", (("/sources", "▧", "Source archive"), ("/evidence", "⇄", "Compare sources"), ("/coverage", "◎", "Coverage"),
                   ("/context", "⌗", "Agent context"), ("/synthesis", "∿", "Synthesis"))),
)
ACCENTS = {"day": "cyan", "event": "cyan", "project": "violet", "topic": "violet", "track": "pink", "music": "pink"}


def esc(value):
    return html.escape(str(value), quote=True)


def link(path, **params):
    return esc(path + ("?" + urlencode(params) if params else ""))


def entry_url(entry, **params):
    return link("/entries/" + entry, **params)


def kind_pill(kind):
    return f'<span class="pill {ACCENTS.get(kind, "neutral")}">{esc(kind.title())}</span>'


def options(items, selected):
    return "".join(f'<option value="{esc(value)}"{" selected" if value == selected else ""}>{esc(label)}</option>'
                   for value, label in items)


def empty(message):
    return f'<p class="empty">{esc(message)}</p>'


def header(label, title, description="", actions=""):
    lead = f'<p class="page-description">{esc(description)}</p>' if description else ""
    return (f'<header class="page-header"><div><p class="eyebrow">{esc(label)}</p><h1>{esc(title)}</h1>{lead}</div>'
            f'<div class="actions">{actions}</div></header>')


def shell(title, content, active="/", phrase="", entry=None):
    side = []
    for label, routes in NAVIGATION:
        links = "".join(
            f'<a href="{url}" class="nav-link{" selected" if active == url else ""}"'
            + (' aria-current="page"' if active == url else "")
            + f'><span class="nav-icon" aria-hidden="true">{icon}</span>{name}</a>'
            for url, icon, name in routes
        )
        side.append(f'<div class="nav-group"><p class="eyebrow">{label}</p>{links}</div>')
    current = next((name for _, routes in NAVIGATION for url, _, name in routes if url == active), "Search")
    entry_attrs = (f' data-entry="{esc(entry["id"])}" data-title="{esc(entry["title"])}"' if entry else "")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · WikiBrain</title>
<link rel="stylesheet" href="/assets/portal.css"><link rel="stylesheet" href="/assets/explorer.css">
<link rel="stylesheet" href="/assets/article.css">
<script src="/assets/portal.js" defer></script><script src="/assets/explorer.js" defer></script>
<script src="/assets/article.js" defer></script></head>
<body{entry_attrs}>
<a class="skip" href="#main">Skip to content</a>
<div class="workspace">
<aside class="sidebar" id="navigation">
<a class="identity" href="/"><span class="mark" aria-hidden="true"><i></i></span>
<span>WikiBrain<small>PRIVATE EDITION</small></span></a>
<nav aria-label="Main navigation">{"".join(side)}</nav>
<div class="side-footer"><span class="status-dot"></span><span>Private workspace</span></div>
</aside>
<div class="stage">
<header class="bar">
<button class="icon-button mobile-nav" type="button" data-nav aria-controls="navigation" aria-expanded="false" aria-label="Open navigation">☰</button>
<div class="crumb"><a href="/">Workspace</a><span aria-hidden="true">/</span><span>{esc(current)}</span></div>
<form class="quick-search" action="/search"><label aria-label="Search WikiBrain"><span aria-hidden="true">⌕</span>
<input name="q" value="{esc(phrase)}" placeholder="Search WikiBrain" required data-quick-search></label><kbd>/</kbd></form>
<button class="icon-button jump-button" type="button" data-command-open aria-label="Open navigation palette" title="Jump to an entry or tool">⌘</button>
<button class="icon-button" type="button" data-theme aria-label="Toggle appearance" title="Toggle appearance">◐</button>
</header>
<main id="main" class="main">{content}</main>
<footer class="footer"><span>WikiBrain</span><span>Private archive · sourced and revisioned</span></footer>
</div></div>
<dialog class="command-dialog" data-command-dialog aria-label="Jump to an entry or tool">
<div class="command-head"><span aria-hidden="true">⌕</span><input aria-label="Jump to an entry or tool" placeholder="Jump to an entry or tool…" data-command-input><kbd>Esc</kbd></div>
<div data-command-results class="command-results"></div></dialog>
<div role="status" class="toast" data-toast hidden></div>
</body></html>"""


def chip_link(label, path):
    return f'<a class="chip" href="{path}">{esc(label)} <span aria-hidden="true">→</span></a>'


def entry_card(row):
    excerpt = row["intro"] or ""
    if len(excerpt) > 228:
        excerpt = excerpt[:225].rsplit(" ", 1)[0] + "…"
    return (f'<article class="entry-card"><div class="card-top">{kind_pill(row["kind"])}'
            f'<span class="metadata">{row["revisions"]} records</span></div>'
            f'<h3><a href="{entry_url(row["id"])}">{esc(row["title"])}</a></h3><p>{esc(excerpt)}</p>'
            f'<a class="card-arrow" href="{entry_url(row["id"])}" aria-label="{esc(row["title"])}">→</a></article>')


def graph_component(graph, hero=False):
    if not graph["nodes"]:
        return empty("Connections appear after named entries share records.")
    value = esc(json.dumps(graph, ensure_ascii=False, separators=(",", ":")))
    classes = "graph-window hero-graph" if hero else "graph-window"
    if hero:
        nodes = {row["id"]: row for row in graph["nodes"]}
        title = nodes[graph["center"]]["title"]
        caption = f'<a class="graph-anchor" href="{entry_url(graph["center"])}">◇ &nbsp; {esc(title)}</a>'
    else:
        caption = ""
    return (f'<div class="{classes}" data-graph="{value}"><canvas aria-hidden="true"></canvas>'
            f'<div class="graph-labels" aria-label="Connected entries"></div>{caption}</div>')


def home(connection):
    breakdown = data.stats(connection)
    named = [row for row in data.entries(connection, order="recent") if row["kind"] != "provisional"]
    highlight_keys = ("great-reread", "cold-white", "moises-chord-charts")
    by_key = {row["id"]: row for row in named}
    featured = [by_key[key] for key in highlight_keys if key in by_key]
    if len(featured) < 3:
        featured.extend(row for row in named if row not in featured and len(featured) < 3)
    observation = data.timeline(connection, "event")
    seen = set()
    activity = []
    for rec in reversed(observation):
        if rec["packet_id"] in seen or rec["placement"] != "direct":
            continue
        seen.add(rec["packet_id"])
        activity.append(rec)
        if len(activity) == 4:
            break
    stats = "".join(f'<a class="metric" href="{url}"><strong>{breakdown[key]:,}</strong><span>{label}</span></a>'
                    for key, label, url in (("entries","Named entries","/entries"),("sources","Source files","/sources"),
                                            ("passages","Indexed passages","/sources"),("packets","Context packets","/coverage")))
    activities = "".join(
        f'<a class="activity-row" href="{entry_url(row["entry_id"], revision=row["revision"])}">'
        f'<time>{esc(row["date"][:10])}</time><span><strong>{esc(row["detail"].get("heading") or row["title"])}</strong>'
        f'<small>{esc(row["title"])}</small></span><span class="arrow">→</span></a>' for row in activity
    )
    artwork_link = entry_url("cold-white") if "cold-white" in by_key else "/artwork"
    hero = f"""<section class="hero" data-reactive-hero>
<div class="hero-field" aria-hidden="true"><span></span><span></span><span></span></div>
<div class="hero-copy"><p class="eyebrow"><span class="signal"></span> DAN FRANK’S PERSONAL ENCYCLOPEDIA</p>
<h1 aria-label="WikiBrain"><span class="gel-wiki">Wiki</span><span class="gel-brain">Brain</span></h1>
<p>Search the archive, follow its timelines, or trace an entry back to the source.</p>
<form class="hero-search" action="/search"><label><span aria-hidden="true">⌕</span>
<input name="q" aria-label="Search the archive" placeholder="Search the archive…" autocomplete="off" data-hero-input required></label>
<button type="submit">Search <span aria-hidden="true">→</span></button></form>
<div class="hero-results" data-hero-results hidden></div>
<div class="hero-links"><a href="/explore">Open visual explorer</a><span aria-hidden="true"></span><a href="/timeline">Explore the timeline</a></div></div>
<a class="hero-art" href="{artwork_link}" aria-label="Explore Cold White">
<img src="/assets/art/cold-white.png" alt="Cold White cover with the SNOB SQUAD pizza mascot in an icy liquid orbit"
width="1254" height="1254" fetchpriority="high">
<span class="hero-orbit" aria-hidden="true"></span><span class="hero-orbit orbit-two" aria-hidden="true"></span>
<span class="hero-art-link">Cold White <span aria-hidden="true">→</span></span></a>
<div class="cover-controls" aria-label="Artwork controls"><button type="button" class="cover-expand" data-cover-open title="Open cover viewer">⤢ <span>Cover viewer</span></button></div>
<div class="color-controls" aria-label="Hero lighting">
<button type="button" data-hero-tone="mix" aria-label="Iridescent lighting" aria-pressed="true"></button>
<button type="button" data-hero-tone="ice" aria-label="Icy lighting" aria-pressed="false"></button>
<button type="button" data-hero-tone="pink" aria-label="Magenta lighting" aria-pressed="false"></button></div>
</section>
<dialog class="cover-studio" aria-label="SNOB SQUAD cover viewer" data-cover-studio>
<div class="cover-studio-bar"><p class="eyebrow">SNOB SQUAD</p>
<form method="dialog"><button class="icon-button" aria-label="Close cover viewer">×</button></form></div>
<div class="studio-art" data-studio-art><img src="/assets/art/cold-white.png" width="1254" height="1254"
 alt="Cold White cover featuring the SNOB SQUAD pizza mascot" data-studio-image loading="lazy"></div>
<div class="cover-studio-controls"><button type="button" class="button secondary" data-cover-select="0" aria-pressed="true">Cold White</button>
<button type="button" class="button secondary" data-cover-select="1" aria-pressed="false">Cut It Clean</button>
<a class="button secondary" href="/artwork">Artwork gallery →</a></div></dialog>"""
    release = """<section class="panel home-player" data-home-player>
<div class="player-head"><div><p class="eyebrow">ARCHIVE PLAYBACK</p><h2>Move through time</h2></div>
<div class="actions"><button type="button" class="button" data-time-prev aria-label="Previous date">←</button>
<button type="button" class="button primary-action" data-time-play>Play</button>
<button type="button" class="button" data-time-next aria-label="Next date">→</button></div></div>
<div class="home-scrubber"><p class="time-date" data-time-date>Loading…</p>
<label class="scrubber"><span>Scrub through dates</span><input data-time-range type="range" min="0" max="0" value="0"></label></div>
<div class="time-bars home-time-bars" data-time-bars aria-label="Recorded dates"></div>
<div class="home-time-picks" data-home-time-picks></div>
<div class="player-foot"><a href="/explore">Full time slider →</a><button class="button text-button" type="button" data-motion-toggle aria-pressed="false">Pause motion</button></div>
</section>"""
    latest_marks = "".join(
        f'<a href="{entry_url(row["entry_id"], revision=row["revision"])}#revision-{row["revision"]}">'
        f'<time>{esc(row["date"][:10])}</time>{esc(row["detail"].get("heading") or row["title"])}</a>'
        for row in activity
    )
    strip = (f'<div class="archive-strip"><div class="strip-label">Timeline highlights</div><div class="strip-window">'
             f'<div class="strip-flow"><div>{latest_marks}</div><div aria-hidden="true" inert>{latest_marks}</div></div></div></div>'
             if latest_marks else "")
    body = (f'{hero}<div class="metrics" data-counter-metrics>{stats}</div>{strip}{release}<section class="section">'
            '<div class="section-heading"><div><p class="eyebrow">ENCYCLOPEDIA</p><h2>Featured entries</h2></div>'
            '<a class="text-action" href="/entries">Browse all entries <span aria-hidden="true">→</span></a></div>'
            f'<div class="entry-grid">{"".join(entry_card(row) for row in featured) or empty("No named entries yet.")}</div></section>'
            '<div class="home-columns"><section class="section"><div class="section-heading"><div><p class="eyebrow">CHRONOLOGY</p>'
            '<h2>From the timeline</h2></div><a class="text-action" href="/timeline">View timeline <span aria-hidden="true">→</span></a></div>'
            f'<div class="panel activity">{activities or empty("No dated records yet.")}</div></section>'
            '<section class="section"><div class="section-heading"><h2>Connections</h2>'
            '<a class="text-action" href="/graph">Open map <span aria-hidden="true">→</span></a></div>'
            f'<div class="home-graph">{graph_component(data.graph(connection, max_nodes=8))}</div></section></div>'
            '<section class="art-banner"><div><h2>SNOB SQUAD artwork</h2>'
            '<a class="text-action" href="/artwork">Browse covers and the mascot roster <span aria-hidden="true">→</span></a></div>'
            '<img src="/assets/art/wordmark.webp" alt="SNOB SQUAD horizontal wordmark" width="2736" height="912" loading="lazy"></section>')
    return shell("Overview", body)


def catalog(connection, kind, sort):
    rows = data.entries(connection, kind=kind, order=sort)
    types = sorted({row["kind"] for row in data.entries(connection) if row["kind"] != "provisional"})
    cards = [entry_card(row) for row in rows if row["kind"] != "provisional" or kind == "provisional"]
    filters = (f'<form class="filters" action="/entries"><label>Type<select name="kind">'
               f'{options([("", "All named types"), *[(k,k.title()) for k in types], ("provisional","Provisional")], kind)}</select></label>'
               f'<label>Sort<select name="sort">{options([("title","Title"),("recent","Latest revision")], sort)}</select></label>'
               '<button class="button secondary">Apply filters</button></form>')
    return shell("All entries", header("ENCYCLOPEDIA", "All entries", f"{len(cards)} entries in this view.") +
                 filters + f'<div class="entry-grid">{"".join(cards) or empty("No entries match these filters.")}</div>', "/entries")


def source_link(ref):
    locator = f'{ref["path"]} · lines {ref["first"]}–{ref["last"]}'
    return f'<a href="/sources/{ref["source_id"]}/{ref["first"]}/{ref["last"]}">{esc(locator)}</a>'


def cited_source(ref):
    rows = "".join(f'<li value="{row["line_number"]}"><span>{esc(row["text"])}</span></li>'
                   for row in ref["passages"])
    return f'<figure><figcaption>{source_link(ref)}</figcaption><ol class="source-lines">{rows}</ol></figure>'


def refs_for(packet):
    return (packet["detail"]["citations"] + [item["citation"] for item in packet["evidence"]] +
            [item["citation"] for items in packet["time_windows"].values() for item in items] +
            [item["citation"] for item in packet["locations"]])


def packet_block(row, packet=None, show_packet_link=True, article=False, render_markup=None):
    packet = packet or row["packet"]
    detail = packet["detail"]
    refs = "".join(f'<li>{source_link(ref)}</li>' for ref in detail["citations"])
    evidence = "".join(
        f'<li><strong>{esc(item["relation"])}</strong> · {esc(item["text"])}{cited_source(item["citation"])}</li>'
        for item in packet["evidence"]
    )
    extra = []
    for label, items in [*packet["time_windows"].items(), ("location", packet["locations"])]:
        if items:
            observations = "".join(f'<li>{esc(item["text"])}{cited_source(item["citation"])}</li>' for item in items)
            extra.append(f'<h4>{esc(label.title())}</h4><ul>{observations}</ul>')
    revision = row["revision"]
    heading = detail.get("heading") or f"Revision {revision}"
    times = " · ".join(f"{label.replace('_', ' ').title()} {detail[label]}"
                       for label in ("event_date", "event_start", "event_end", "report_date") if detail.get(label))
    correction = f'<p class="notice">Corrects {esc(detail["corrects"])}</p>' if detail.get("corrects") else ""
    context = f'<h4>Cross-references</h4><ul>{evidence}</ul>' if evidence else ""
    coverage = packet["coverage"]
    status = str(coverage["status"]).title()
    method = f' · {esc(coverage["method"])}' if coverage.get("method") else ""
    packet_url = f'/packets/{row["packet_id"]}'
    provenance = (f'<a href="{packet_url}">Inspect context packet</a>' if show_packet_link else
                  f'Packet SHA-256 <code>{esc(row["packet_id"])}</code>')
    lead_link = ""
    row_attrs = ""
    if article:
        first = detail["citations"][0]
        source_path = f'/sources/{first["source_id"]}/{first["first"]}/{first["last"]}'
        api_path = f'/v1/sources/{first["source_id"]}/passages/{first["first"]}-{first["last"]}'
        lead_link = (f'<a href="{source_path}" data-evidence-peek="{api_path}" class="peek-link">'
                     'Peek at source <span aria-hidden="true">→</span></a>')
        row_attrs = (f' data-article-record data-placing="{esc(row["placement"])}"'
                     f' data-event-date="{esc(date_of(detail, "event") or "")}"'
                     f' data-report-date="{esc(date_of(detail, "report") or "")}"')
    body = (render_markup(detail) if render_markup and detail.get("legacy") else
            f'<p class="article-text">{esc(detail["text"])}</p>')
    return (f'<section class="packet" id="revision-{revision}"{row_attrs}><p class="metadata">{esc(times)}</p>'
            f'<h2>{esc(heading)}</h2>{body}{correction}'
            f'<details class="evidence"><summary>Sources and context <span>{len(refs_for(packet))}</span></summary>'
            f'<ul>{refs}</ul>{context}{"".join(extra)}'
            f'<p class="metadata">{esc(status)} cross-check{method} · {esc(row["placement"].title())} placement</p>'
            f'<p class="metadata">{provenance}</p></details><div class="packet-actions">{lead_link}'
            f'<button type="button" class="packet-collect" data-collect="{esc(row["packet_id"])}">＋ Collect for agent context</button></div></section>')


def related_list(view):
    related = {}
    for row in view["history"]:
        for placement in row["packet"]["placements"]:
            if placement["entry_id"] != view["id"] and placement["relation"] in {"direct", "indirect"}:
                related[placement["entry_id"]] = placement["title"]
    return related


def record_date_map(profile):
    event, report = profile["event"], profile["report"]
    days = sorted(set(event) | set(report))
    if not days:
        return ""
    cap = max(*event.values(), *report.values(), 1)
    cards = []
    multiple_years = len({day[:4] for day in days}) > 1
    for day in days:
        e, r = event[day], report[day]
        label = day if multiple_years else day[5:]
        cards.append(
            f'<div class="date-stack"><time datetime="{day}">{label}</time><div>'
            f'<button type="button" data-map-date="{day}" data-map-mode="event" data-density="{e / cap:.3f}"'
            f' aria-label="{day}, {e} {"event" if e == 1 else "events"}" aria-pressed="false"{" disabled" if not e else ""}>{e}</button>'
            f'<button type="button" data-map-date="{day}" data-map-mode="report" data-density="{r / cap:.3f}"'
            f' aria-label="{day}, {r} {"report" if r == 1 else "reports"}" aria-pressed="false"{" disabled" if not r else ""}>{r}</button></div></div>'
        )
    return ('<section class="article-map panel"><div class="article-map-head"><h2>Date map</h2>'
            '<div><span class="event-label">Events</span><span class="report-label">Reports</span></div></div>'
            f'<div class="article-date-rail">{"".join(cards)}</div></section>')


def article_header(view, profile, actions, pinned):
    count = len(view["history"])
    metrics = "".join(
        f'<div><strong>{value}</strong><span>{label}</span></div>' for value, label in (
            (count, "Records"), (len(profile["files"]), "Source files"), (len(profile["citations"]), "Cited ranges")
        )
    )
    status = (f'<a class="article-coverage" href="/coverage">{profile["partial"]} records with a partial cross-check</a>'
              if profile["partial"] else "")
    revision = view["revision"]
    rev = (f'<a href="{entry_url(view["id"])}">Pinned revision {revision} · Latest</a>'
           if pinned else f'<a href="{entry_url(view["id"], view="history")}">Revision {revision}</a>')
    if view["id"] == "cold-white":
        # The original supplied cover is creative reference artwork for this track.
        side = ('<figure class="article-cover"><img src="/assets/art/cold-white.png" width="1254" height="1254"'
                ' alt="Cold White track artwork with the SNOB SQUAD pizza mascot" fetchpriority="high">'
                '<figcaption>SNOB SQUAD cover</figcaption></figure>')
    else:
        nodes = "".join(f'<i data-orbit-number="{i}" class="{"shared" if row["placement"] == "indirect" else "direct"}"></i>'
                        for i, row in enumerate(view["history"][:16]))
        side = f'<div class="article-orbits" aria-hidden="true"><span></span><span></span><div>{nodes}</div></div>'
    return (f'<header class="article-mast kind-{esc(view["kind"])}" data-article-mast>'
            '<span class="article-gleam" aria-hidden="true"></span><div class="mast-copy">'
            f'<p class="eyebrow">{esc(view["kind"].upper())} <span aria-hidden="true">/</span> {rev}</p>'
            f'<h1>{esc(view["title"])}</h1><div class="mast-counts">{metrics}</div><div class="actions">{actions}</div></div>'
            f'{side}</header>' + (f'<p class="article-verification">◌ {status}</p>' if status else ""))


def article_body(view, profile, related, render_markup=None):
    history = view["history"]
    insight = view.get("editorial")
    if insight and not all(key in profile["headings"] for key in insight[2]):
        insight = None
    if insight:
        label, summary, keys = insight
        cited = "".join(f'<li><a href="#revision-{profile["headings"][key]["revision"]}">'
                        f'{esc(profile["headings"][key]["packet"]["detail"]["heading"])}</a></li>' for key in keys)
        short = (f'<section class="article-readback panel"><div><p class="eyebrow">FROM THE RECORD</p>'
                 f'<h2>{esc(label)}</h2><p>{esc(summary)}</p></div><ul aria-label="Summary references">{cited}</ul></section>')
    else:
        short = ""
    outline = "".join(
        f'<li data-outline-row="{row["revision"]}"><a href="#revision-{row["revision"]}">'
        f'{esc(row["packet"]["detail"].get("heading") or "Revision " + str(row["revision"]))}</a></li>'
        for row in history
    )
    related_links = "".join(
        f'<li>{chip_link(related[key], entry_url(key))}<small>{count} shared</small></li>'
        for key, count in profile["connections"].most_common() if key in related
    )
    sidebar = ('<aside class="article-aside"><div class="panel" data-article-outline><h2>In this article</h2>'
               f'<ol>{outline}</ol></div>' + (f'<div class="panel"><h2>Related entries</h2><ul>{related_links}</ul></div>'
                                               if related_links else "") + '</aside>')
    filters = ""
    if len(profile["placements"]) > 1:
        filters = '<button type="button" data-place-filter="all" aria-pressed="true">All records</button>'
        for key, label in (("direct", "Direct"), ("indirect", "Shared")):
            if profile["placements"][key]:
                filters += (f'<button type="button" data-place-filter="{key}" aria-pressed="false">'
                            f'{label} <small>{profile["placements"][key]}</small></button>')
    packets = " ".join(row["packet_id"] for row in history)
    options_html = "".join(
        f'<option value="revision-{row["revision"]}">{esc(row["packet"]["detail"].get("heading") or "Revision " + str(row["revision"]))}</option>'
        for row in history
    )
    jumps = (f'<label class="mobile-record-jump">Jump to record<select data-mobile-record-jump>'
             f'<option value="">Choose a section</option>{options_html}</select></label>' if len(history) > 1 else "")
    controls = (f'{jumps}<div class="article-record-controls"><div class="article-filter" aria-label="Filter record placement">{filters}</div>'
                f'<button class="button secondary" type="button" data-collect-article="{esc(packets)}">＋ Collect article</button>'
                '<button class="button secondary" type="button" data-focus-article aria-pressed="false">Focus reading</button></div>'
                '<p class="article-filter-status" role="status" data-article-filter-status></p>')
    records = "".join(packet_block(row, article=True, render_markup=render_markup) for row in history)
    reader = (f'<div class="article-layout"><div class="panel article-panel" data-article-text>{controls}{records}</div>{sidebar}</div>')
    peek = ('<dialog class="evidence-drawer" data-evidence-drawer aria-label="Archived source excerpt">'
            '<div class="drawer-heading"><div><p class="eyebrow">ARCHIVED SOURCE</p><h2 data-evidence-title>Source excerpt</h2></div>'
            '<form method="dialog"><button class="icon-button" aria-label="Close source excerpt">×</button></form></div>'
            '<div data-evidence-body></div><div class="drawer-actions"><a class="button secondary" data-evidence-link href="#">Open source</a>'
            '<button class="button secondary" type="button" data-evidence-copy>Copy citation</button></div></dialog>')
    return ('<div data-article-reader><div class="reader-progress" aria-hidden="true"><span></span></div>'
            f'{short}{record_date_map(profile)}{reader}{peek}</div>')


def render_entry(connection, view, tab, pinned):
    identifier = view["id"]
    valid_views = ("Article", "Sources", "History", "Connections", "Agent context")
    keys = ("article", "sources", "history", "connections", "context")
    if tab not in keys:
        raise ValueError("Unknown article view")
    params = {"revision": view["revision"]} if pinned else {}
    tabs = "".join(f'<a href="{entry_url(identifier, view=k, **params)}"'
                   + (' aria-current="page"' if k == tab else "")
                   + f'>{label}</a>' for k,label in zip(keys,valid_views))
    history = view["history"]
    unique = {(ref["source_id"],ref["first"],ref["last"]): ref
              for row in history for ref in refs_for(row["packet"])}
    related = related_list(view)
    actions = ('<button class="button secondary" data-save type="button" aria-pressed="false">◇ Save entry</button>'
               f'<button class="button secondary" data-copy-url="{entry_url(identifier, revision=view["revision"])}" '
               'type="button">Copy permalink</button>')
    profile = anatomy(view, refs_for)
    out = article_header(view, profile, actions, pinned)
    out += f'<nav aria-label="Entry views" class="tabs">{tabs}</nav>'
    if tab == "article":
        out += article_body(view, profile, related, markdown_renderer(connection, history))
    elif tab == "sources":
        refs = list(unique.values())
        sections = "".join(cited_source(ref) for ref in refs)
        if len(refs) >= 2:
            compare_url = link("/evidence", left=locator(refs[0]), right=locator(refs[1]))
            out += f'<p><a class="button secondary" href="{compare_url}">Compare source passages</a></p>'
        out += f'<div class="panel padded">{sections or empty("This entry has no source references.")}</div>'
    elif tab == "history":
        before = history[-2]["revision"] if len(history) > 1 else history[0]["revision"]
        compare = (f'<a class="button secondary" href="{link("/compare",entry=identifier, before=before,after=view["revision"])}">'
                   'Compare latest revisions</a>')
        rows = "".join(f'<li><a href="{entry_url(identifier,revision=row["revision"])}">Revision {row["revision"]}</a>'
                       f' · {esc(row["packet"]["detail"].get("heading") or row["packet"]["detail"]["id"])}'
                       f' <small>{esc(row["placement"])}</small></li>' for row in reversed(history))
        out += f'<div class="panel padded">{compare}<ol>{rows}</ol></div>'
    elif tab == "connections":
        out += graph_view(connection, identifier, prefix=False)
    else:
        out += context_tools(view)
    return shell(view["title"], out, "/entries", entry=view)


def compare(left, right):
    latest = right["revision"]
    earlier = left["revision"]
    earlier_packets = {r["packet_id"] for r in left["history"]}
    new = [row for row in right["history"] if row["packet_id"] not in earlier_packets]
    back = f'<a class="button secondary" href="{entry_url(right["id"],view="history")}">Revision history</a>'
    selectors = "".join(f'<label>{label}<input type="number" name="{key}" min="1" value="{value}" required></label>'
                        for label,key,value in (("Earlier revision","before",earlier),("Later revision","after",latest)))
    return shell("Compare revisions", header("ENTRY HISTORY", right["title"], f"Revisions {earlier} and {latest} · {len(new)} added records.", back) +
                 f'<form class="filters" action="/compare"><input type="hidden" name="entry" value="{esc(right["id"])}">'
                 f'{selectors}<button class="button secondary">Compare</button></form>'
                 f'<div class="panel padded">{"".join(packet_block(row) for row in new) or empty("No additions between these revisions.")}</div>', "/entries", entry=right)


def graph_view(connection, center=None, prefix=True):
    network = data.graph(connection, center)
    nodes = {row["id"]: row for row in network["nodes"]}
    choices = [(row["id"], row["title"]) for row in data.entries(connection) if row["kind"] != "provisional"]
    selector = (f'<form class="filters" action="/graph"><label>Center entry<select name="center">'
                f'{options(choices, network["center"])}</select></label><button class="button secondary">Center map</button></form>'
                if choices else "")
    graph = f'<div class="panel graph-panel">{graph_component(network)}</div>'
    edges = network["edges"]
    if center:
        edges = [edge for edge in edges if center in (edge["a"], edge["b"])]
    legend = "".join(f'<li><a href="{entry_url(edge["a"])}">{esc(nodes[edge["a"]]["title"])}</a>'
                     f' <span aria-hidden="true">↔</span> <a href="{entry_url(edge["b"])}">{esc(nodes[edge["b"]]["title"])}</a>'
                     f' <small>{edge["packets"]} shared packets</small></li>' for edge in edges)
    notice = (f'<p class="metadata">{network["omitted"]} named entries outside this map view.</p>'
              if network["omitted"] else "")
    out = f'{selector}{graph}{notice}<section class="section"><h2>Shared packets</h2><ul class="relationship-list">{legend}</ul></section>'
    if not prefix:
        return out
    return shell("Connections", header("KNOWLEDGE GRAPH", "Connections", "Each link represents shared source-backed records.") + out, "/graph")


def timeline_view(connection, mode, since, until):
    if mode not in {"event","report"}:
        raise ValueError("Choose event date or report date")
    records = data.timeline(connection, mode, since, until)
    groups = {}
    seen = set()
    for row in records:
        if row["packet_id"] in seen:
            continue
        seen.add(row["packet_id"])
        groups.setdefault(row["date"][:10], []).append(row)
    sections = []
    for day, rows in groups.items():
        items = "".join(f'<li><a href="{entry_url(r["entry_id"], revision=r["revision"])}">'
                        f'{esc(r["detail"].get("heading") or r["title"])}</a>'
                        f'<span>{esc(r["title"])}</span></li>' for r in rows)
        sections.append(f'<section class="timeline-day"><h2><time>{esc(day)}</time></h2><ul>{items}</ul></section>')
    filters = (f'<form class="filters" action="/timeline"><label>Date field<select name="mode">'
               f'{options([("event","Event date"),("report","Report date")],mode)}</select></label>'
               f'<label>From<input type="date" name="since" value="{esc(since)}"></label>'
               f'<label>Through<input type="date" name="until" value="{esc(until)}"></label>'
               '<button class="button secondary">Apply filters</button></form>')
    return shell("Timeline", header("CHRONOLOGY", "Timeline", f"{len(seen)} distinct dated records in this view.") +
                 filters + f'<div class="panel padded">{"".join(sections) or empty("No records in this date range.")}</div>', "/timeline")


def search_view(phrase, entries, passages, scope, page):
    if scope not in {"all","entries","passages"} or page < 1:
        raise ValueError("Invalid search scope or page")
    form = (f'<form class="filters" action="/search"><label class="wide">Search phrase'
            f'<input name="q" value="{esc(phrase)}" required></label><label>Search in<select name="scope">'
            f'{options([("all","Entries and sources"),("entries","Entries"),("passages","Source passages")],scope)}</select></label>'
            '<button class="button secondary">Search</button></form>')
    cards = "".join(entry_card(row) for row in entries if row["kind"] != "provisional") if scope != "passages" else ""
    provisional = [row for row in entries if row["kind"] == "provisional"] if scope != "passages" else []
    limit = 20
    if scope == "entries":
        passages = []
    start = (page - 1) * limit
    excerpts = passages[start:start+limit]
    hits = "".join(f'<li>{source_link({**row,"first":row["line_number"],"last":row["line_number"]})}'
                   f'<p>{esc(row["text"])}</p></li>' for row in excerpts)
    paging = ""
    if page > 1:
        paging += f'<a class="button secondary" href="{link("/search",q=phrase,scope=scope,page=page-1)}">Previous</a>'
    if start + limit < len(passages):
        paging += f'<a class="button secondary" href="{link("/search",q=phrase,scope=scope,page=page+1)}">Next</a>'
    entry_section = f'<h2>Entries</h2><div class="entry-grid">{cards}</div>' if cards else ""
    provisional_links = "".join(f'<li><a href="{entry_url(row["id"])}">{esc(row["title"])}</a></li>' for row in provisional)
    provisional_section = f'<details class="panel padded"><summary>Provisional entries</summary><ul>{provisional_links}</ul></details>' if provisional else ""
    passage_section = (f'<section class="section"><h2>Source passages <small>{len(passages)}</small></h2>'
                       f'<ol class="results panel">{hits}</ol><div class="actions">{paging}</div></section>') if hits or paging else ""
    no_results = empty("No results in this scope.") if not (hits or cards or provisional or paging) else ""
    return shell("Search", header("DISCOVERY", "Search") + form + entry_section + passage_section + provisional_section + no_results,
                 "/search", phrase)


def source_index(connection, batch, source_class):
    rows = data.source_rows(connection,batch,source_class)
    all_rows = data.source_rows(connection)
    classes = sorted({r["source_class"] for r in all_rows})
    batch_values = sorted({r["batch_id"] for r in all_rows})
    form = (f'<form class="filters" action="/sources"><label>Batch<select name="batch">'
            f'{options([("","All batches"), *[(b,b) for b in batch_values]],batch)}</select></label>'
            f'<label>Source class<select name="class">{options([("","All classes"), *[(c,c) for c in classes]],source_class)}</select></label>'
            '<button class="button secondary">Apply filters</button></form>')
    items = "".join(
        f'<tr><td><a href="/sources/{r["id"]}">{esc(r["path"])}</a><small>{esc(r["batch_id"])}</small></td>'
        f'<td>{esc(r["source_class"])}</td><td>{r["size"]:,}</td><td>{r["passages"]:,}</td></tr>' for r in rows)
    return shell("Source archive",header("PRIMARY RECORD", "Source archive", f"{len(rows)} archived files in this view.") +
                 form + table(("File","Class","Bytes","Passages"),items), "/sources")


def table(headers, rows):
    if not rows:
        return empty("No records in this view.")
    labels = "".join(f'<th scope="col">{esc(label)}</th>' for label in headers)
    return f'<div class="panel table-wrap"><table><thead><tr>{labels}</tr></thead><tbody>{rows}</tbody></table></div>'


def source_page(connection, source_id, after=0, span=None):
    if after < 0:
        raise ValueError("Source cursor cannot be negative")
    row = connection.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown source")
    source = dict(row)
    if span:
        first, last = span
        ref = citation(connection, source_id, first, last)
        text = cited_source(ref)
        navigation = f'<a class="button secondary" href="/sources/{source_id}">Browse full source</a>'
        copy = f'<button class="button secondary" data-copy-url="/sources/{source_id}/{first}/{last}" type="button">Copy citation</button>'
    else:
        passages = connection.execute(
            "SELECT line_number,text FROM passages WHERE source_id=? AND line_number>? ORDER BY line_number LIMIT 51",
            (source_id,after),
        ).fetchall()
        first, last = (passages[0]["line_number"], passages[min(49,len(passages)-1)]["line_number"]) if passages else (after + 1, after + 1)
        text = cited_source({"path": source["path"],"source_id":source_id,"first":first,"last":last,
                             "passages":passages[:50]}) if passages else empty("No indexed passages on this page.")
        back = (f'<a class="button secondary" href="/sources/{source_id}">First source page</a>' if after else "")
        next_link = (f'<a class="button secondary" href="?after={last}">Next source passages</a>' if len(passages)>50 else "")
        navigation = back + next_link
        copy = ""
    backlinks = data.source_backlinks(connection,source_id,first,last)
    used = "".join(f'<li><a href="{entry_url(item["id"],revision=item["revision"])}">{esc(item["title"])}</a> '
                   f'<small>Revision {item["revision"]}</small></li>' for item in backlinks)
    actions = f'<a class="button secondary" href="/sources/{source_id}/download">Download original</a>{copy}'
    info = (f'<dl class="digest"><dt>Origin</dt><dd>{esc(source["origin"])}</dd><dt>SHA-256</dt><dd><code>{esc(source["sha256"])}</code></dd>'
            f'<dt>Batch</dt><dd><a href="/batches/{esc(source["batch_id"])}">{esc(source["batch_id"])}</a></dd></dl>')
    jump = (f'<form class="filters" action="/sources/{source_id}/lines"><label>First line<input type="number" name="first" min="1" required></label>'
            '<label>Last line<input type="number" name="last" min="1"></label><button class="button secondary">Go to lines</button></form>')
    return shell(source["path"],header(source["source_class"].upper(),source["path"],f'{source["size"]:,} archived bytes',actions) +
                 info + jump + f'<div class="panel padded">{text}<div class="actions">{navigation}</div></div>'
                 f'<section class="section"><h2>Cited by</h2>{f"<ul>{used}</ul>" if used else empty("No entry citations in these lines.")}</section>',"/sources")


def coverage_view(connection):
    overview = data.coverage(connection)
    statuses = overview["packet_status"]
    counts = [(k.title(),v) for k,v in sorted(statuses.items())]
    counts.append(("Provisional entries",overview["stats"]["provisional"]))
    metrics = "".join(f'<div class="metric"><strong>{total:,}</strong><span>{esc(label)}</span></div>' for label,total in counts)
    batches = "".join(f'<tr><td><a href="/batches/{esc(b["batch_id"])}">{esc(b["batch_id"])}</a></td>'
                      f'<td>{b["archived_files"]:,}</td><td>{b["passages_indexed"]:,}</td>'
                      f'<td>{esc(b["line_indexing"])}</td><td>{len(b["failures"])}</td></tr>' for b in overview["batches"])
    failures = "".join(f'<li><b>{esc(f.get("path") or b["batch_id"])}</b> · {esc(f["error"])}</li>'
                       for b in overview["batches"] for f in b["failures"])
    pending = data.entries(connection,kind="provisional",order="recent")
    review = "".join(f'<li><a href="{entry_url(r["id"])}">{esc(r["title"])}</a></li>' for r in pending)
    return shell("Coverage",header("EVIDENCE STATUS", "Coverage", "Track archive verification and entry cross-check status.") +
                 f'<div class="metrics compact">{metrics}</div><section class="section"><h2>Ingest batches</h2>'
                 f'{table(("Batch","Files","Passages","Extraction","Failures"),batches)}</section>'
                 f'<section class="section"><h2>Recorded failures</h2>{f"<ul>{failures}</ul>" if failures else empty("No failures in the archived batch receipts.")}</section>'
                 f'<section class="section"><h2>Provisional review</h2>{f"<ul>{review}</ul>" if review else empty("No provisional entries.")}</section>', "/coverage")


def batch_view(connection, batch_id):
    receipt = next((row for row in data.batches(connection) if row["batch_id"]==batch_id),None)
    if receipt is None:
        raise ValueError("Unknown batch")
    rows = "".join(f'<tr><td><a href="/sources/{r["source_id"]}">{esc(r["path"])}</a></td>'
                   f'<td>{r["archived_bytes"]:,}</td><td>{r["passages_indexed"]:,}</td>'
                   f'<td><code>{esc(r["archived_sha256"])}</code></td></tr>' for r in receipt["files"])
    failures = "".join(f'<li>{esc(r.get("path") or batch_id)} · {esc(r["error"])}</li>' for r in receipt["failures"])
    action = f'<a class="button secondary" href="/v1/batches/{esc(batch_id)}">Receipt JSON</a>'
    return shell(batch_id,header("INGEST RECEIPT", batch_id, f'{receipt["archived_files"]} files · {receipt["archived_bytes"]:,} archived bytes',action) +
                 f'<p class="metadata">Manifest SHA-256 <code>{esc(receipt["manifest_sha256"])}</code></p>'
                 f'{table(("File","Bytes","Passages","SHA-256"),rows)}'
                 f'<section class="section"><h2>Failures</h2>{f"<ul>{failures}</ul>" if failures else empty("No failures recorded.")}</section>',"/coverage")


def context_tools(entry):
    revision = entry["revision"]
    endpoint = link("/v1/context",entry=entry["id"],revision=revision)
    return (f'<div class="panel padded"><h2>{esc(entry["title"])}</h2><p>Revision {revision} · structured records and source locators</p>'
            f'<form class="filters" action="/v1/context"><input type="hidden" name="entry" value="{esc(entry["id"])}">'
            f'<input type="hidden" name="revision" value="{revision}">'
            '<label>Byte budget<input type="number" name="budget" min="1024" max="2000000" value="65536" required></label>'
            '<button class="button secondary">Open JSON</button></form>'
            f'<div class="actions"><button class="button secondary" type="button" data-copy-url="{endpoint}">Copy pinned API link</button></div>'
            '<p class="metadata">Context returns continuation links when the byte budget is reached.</p></div>')


def context_view(connection, entry_view, selected):
    rows = [r for r in data.entries(connection) if r["kind"] != "provisional"]
    if not rows:
        return shell("Agent context",header("STRUCTURED READBACK","Agent context")+empty("There are no named entries yet."),"/context")
    selected = selected or rows[0]["id"]
    form = (f'<form class="filters" action="/context"><label>Entry<select name="entry">'
            f'{options([(row["id"],row["title"]) for row in rows],selected)}</select></label>'
            '<button class="button secondary">Select entry</button></form>')
    return shell("Agent context",header("STRUCTURED READBACK","Agent context","Build a revision-pinned context request for an entry.") +
                 form + context_tools(entry_view(connection,selected)),"/context")


def library():
    return shell("Reading list",header("LOCAL TO THIS BROWSER","Reading list") +
                 '<div class="workspace-panels"><section class="panel padded"><h2>Saved entries</h2>'
                 '<ul data-library="saved"></ul></section><section class="panel padded"><h2>Recently opened</h2>'
                 '<ul data-library="recent"></ul><button class="button secondary" type="button" data-clear>Clear recent entries</button></section></div>'
                 '<noscript><p>Enable JavaScript to use your reading list.</p></noscript>',"/library")


def synthesis_view(connection):
    rows = data.synthesis(connection)
    rendered = "".join(f'<tr><td>{esc(r["statement"])}</td><td>{r["revision"]}</td>'
                       f'<td>{esc(r["status"])}</td><td>{esc(r["outcome"] or "Pending")}</td></tr>' for r in rows)
    return shell("Synthesis",header("HYPOTHESIS LEDGER","Synthesis","Preregistered tests, revision numbers, and re-test status.") +
                 (table(("Hypothesis","Revision","Queue","Latest outcome"),rendered) if rows
                  else empty("No hypotheses have been registered in this archive.")),"/synthesis")



def locator(ref):
    return f'{ref["source_id"]}:{ref["first"]}-{ref["last"]}'


def parse_locator(connection, value):
    match = re.fullmatch(r"(\d{1,12}):(\d{1,12})(?:-(\d{1,12}))?", value)
    if not match:
        raise ValueError("Use a source ID and line range such as 1:667-671")
    source_id = int(match[1])
    first = int(match[2])
    last = int(match[3] or match[2])
    return citation(connection, source_id, first, last)


def evidence_view(connection, left, right):
    form = (f'<form class="filters" action="/evidence"><label>Left source and lines'
            f'<input name="left" value="{esc(left)}" placeholder="1:667-671" required></label>'
            f'<label>Right source and lines<input name="right" value="{esc(right)}" placeholder="2:9-11" required></label>'
            '<button class="button secondary">Compare passages</button></form>')
    sources = data.source_rows(connection)
    directory = "".join(f'<li><code>{source["id"]}</code> · <a href="/sources/{source["id"]}">'
                        f'{esc(source["path"])}</a></li>' for source in sources)
    helper = f'<details class="panel padded"><summary>Source IDs</summary><ul>{directory}</ul></details>'
    body = ""
    if left and right:
        refs = [parse_locator(connection, value) for value in (left,right)]
        columns = "".join(f'<section class="panel padded"><h2>{side}</h2>{cited_source(ref)}'
                          f'<small>SHA-256 <code>{esc(ref["sha256"])}</code></small></section>'
                          for side,ref in zip(("Left passage","Right passage"),refs))
        body = f'<div class="workspace-panels">{columns}</div>'
    return shell("Compare sources",header("CROSS-CHECK", "Compare sources", "Read exact archived passages side by side.") +
                 form + body + helper,"/evidence")


def packet_view(record):
    packet = record["packet"]
    identifier = record["id"]
    detail = packet["detail"]
    row = {"revision": 0, "packet_id": identifier, "placement": "context packet", "packet": packet}
    items = "".join(f'<li><a href="{entry_url(item["id"],revision=item["revision"])}">{esc(item["title"])}</a> '
                    f'<small>{esc(item["placement"].title())} · revision {item["revision"]}</small></li>'
                    for item in record["placements"])
    pending = packet["coverage"].get("pending", [])
    failures = "".join(f'<li><code>{esc(item["request_id"])}</code> · {esc(item.get("last_failure") or "Pending")}</li>'
                       for item in pending)
    status = packet["coverage"]["status"]
    method = packet["coverage"].get("method","")
    action = f'<a class="button secondary" href="/v1/packets/{identifier}">Packet JSON</a>'
    heading = header("CONTEXT PACKET",detail.get("heading") or detail["id"],str(status).title() + f" cross-check · {method}" if method
                     else str(status).title() + " cross-check",action)
    return shell("Context packet",heading +
                 f'<p class="metadata">SHA-256 <code>{identifier}</code></p><div class="panel padded">'
                 f'{packet_block(row,show_packet_link=False)}</div>'
                 f'<section class="section"><h2>Appears in</h2><ul>{items}</ul></section>'
                 + (f'<section class="section"><h2>Pending judgments</h2><ul>{failures}</ul></section>' if failures else ""),"/coverage")



def login_page(next_page, error=""):
    message = f'<p class="notice" role="alert">{esc(error)}</p>' if error else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · WikiBrain</title>
<link rel="stylesheet" href="/assets/portal.css"></head>
<body class="signin"><main class="panel signin-panel">
<span class="mark" aria-hidden="true"><i></i></span>
<p class="eyebrow">PRIVATE ARCHIVE</p>
<h1>WikiBrain</h1>
<p>Enter the preview password to open the archive.</p>
{message}
<form action="/login" method="post">
<input type="hidden" name="return" value="{esc(next_page)}">
<label for="access-password">Preview password</label>
<input id="access-password" name="password" type="password" autocomplete="current-password" required>
<button class="button" type="submit">Open WikiBrain</button>
</form>
</main></body></html>"""



def artwork():
    covers = (
        ("cold-white.png", "Cold White", "Pizza · SS-003", "Icy chrome Cold White cover with pizza mascot", "/entries/cold-white"),
        ("cut-it-clean.png", "Cut It Clean", "Hot Dog · SS-001", "Hot dog with purple headphones on the Cut It Clean cover", None),
    )
    cards = []
    for asset, title, caption, alt, href in covers:
        cover = f'<img src="/assets/art/{asset}" alt="{esc(alt)}" width="1254" height="1254" loading="lazy">'
        title_link = f'<a href="{href}">{esc(title)} →</a>' if href else esc(title)
        cards.append(f'<figure class="panel cover-card">{cover}<figcaption class="padded">'
                     f'<h2>{title_link}</h2><p>{esc(caption)}</p></figcaption></figure>')
    collection = """
<div class="panel art-roster">
  <a href="/assets/art/roster.png"><img src="/assets/art/roster.png" width="1254" height="1254"
     alt="Clean SNOB SQUAD roster of 25 distinct food mascots" loading="lazy"></a>
</div>"""
    identity = """
<div class="artwork-brand">
  <figure class="panel"><img src="/assets/art/stacked-wordmark.jpeg" width="1254" height="1254"
    alt="SNOB SQUAD stacked wordmark" loading="lazy"><figcaption>Stacked wordmark</figcaption></figure>
  <figure class="panel"><img src="/assets/art/liquid.jpeg" width="1536" height="634"
    alt="Iridescent liquid swoosh with hearts, stars and chrome highlights" loading="lazy"><figcaption>Liquid motifs</figcaption></figure>
</div>"""
    return shell("SNOB SQUAD artwork", header("ARTWORK", "SNOB SQUAD",
                 "Cover art, the mascot roster, and the visual references behind the portal.") +
                 f'<div class="cover-grid">{"".join(cards)}</div><section class="section"><h2>Mascot roster</h2>'
                 f'{collection}</section><section class="section"><h2>Visual identity</h2>{identity}</section>', "/artwork")
