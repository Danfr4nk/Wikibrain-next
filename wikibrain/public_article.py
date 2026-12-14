"""Render structured, snapshot-bound reading pages for the public edition."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from html import escape
from math import ceil, log1p
import re
from urllib.parse import urlencode

import mistune


PLACEHOLDERS = {
    "Original source material is held in the private archive.",
    "Private details were removed from this section.",
}
REFERENCES = re.compile(r"^(?:sources?(?: and (?:notes|references))?|(?:selected |primary |key )?references?|"
                        r"bibliography|external links|further reading|see also|related(?: entries| pages| articles)?|"
                        r"footnotes|appendix(?: .*)?)(?: \(continued\))?$", re.I)
TABLE = re.compile(r"(?m)^ {0,3}\|?(?:\s*:?-{3,}:?\s*\|)+[\s:|-]*$")
FENCE = re.compile(r"(?m)^ {0,3}(?:```|~~~)")
QUOTATION = re.compile(r"(?m)^ {0,3}>")
LIST = re.compile(r"(?m)^ {0,3}(?:[-*+] |\d+[.)] )")
SENTENCE_BREAK = re.compile(r"[.!?](?:[’”\"])?\s+(?=[A-Z])")
WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.U)
FORMAT_NAMES = {"narrative": "Prose", "list": "Lists", "quote": "Quotes", "table": "Tables",
                "code": "Code", "reference": "Reference", "withheld": "Publication notes"}
FAMILY = {
    "person": "people", "biography": "people", "profile": "people",
    "event": "time", "period": "time", "journey": "time",
    "place": "place",
    "concept": "ideas", "synthesis": "ideas", "summary": "ideas",
    "dataset": "reference", "index": "reference", "registry": "reference",
    "report": "reference", "instrument": "reference", "orientation": "reference",
    "chat": "general", "entity": "general", "entry": "general", "note": "general", "legacy": "general",
}
ART = {
    "people": (0, 0, "Two interlocking iridescent rings"),
    "time": (1, 0, "Glass hourglass reflecting pink and blue light"),
    "place": (2, 0, "Sculptural rock on a reflective violet surface"),
    "ideas": (0, 1, "Loop of iridescent resin"),
    "reference": (1, 1, "Stack of translucent index tiles"),
    "general": (2, 1, "Reflective chrome bubble with iridescent fins"),
}


def esc(value):
    return escape(str(value), quote=True)


def clean_heading(title):
    title = re.sub(r"^\s*#{1,6}\s+|\s+#{1,6}\s*$", "", title.strip())
    return re.sub(r"[*_`]+", "", title).strip() or "Article section"


def plain_text(text):
    text = re.sub(r"(?m)^\s*(?:>|#{1,6}\s+|[-*+]\s+)+", "", text)
    text = re.sub(r"[\*`]", "", text)
    return " ".join(text.split())


def section_formats(title, text):
    if text.strip() in PLACEHOLDERS:
        return ("withheld",)
    flags = []
    if REFERENCES.fullmatch(title):
        flags.append("reference")
    for name, pattern in (("table", TABLE), ("quote", QUOTATION), ("list", LIST), ("code", FENCE)):
        if pattern.search(text):
            flags.append(name)
    return tuple(flags or ["narrative"])


class BodyRenderer(mistune.HTMLRenderer):
    """Public article content supplies markup, never an external destination."""

    def __init__(self, resolve):
        super().__init__(escape=True)
        self.resolve = resolve

    def link(self, text, url, title=None):
        route = self.resolve(url)
        return super().link(text, route, title) if route else text

    def image(self, text, url, title=None):
        return text

    def heading(self, text, level, **attrs):
        return super().heading(text, min(max(level, 3), 6), **attrs)

    def table(self, text):
        table = f"<table>\n{text}</table>\n"
        return '<div class="wb-table" role="region" aria-label="Table" tabindex="0">' + table + "</div>\n"

    def block_code(self, code, info=None):
        language = (info or "").split()[:1]
        label = language[0] if language else "Code"
        return f'<div class="wb-code"><span>{esc(label)}</span>{super().block_code(code, info)}</div>'



def split_dense_prose(_markdown, state):
    """Add visual paragraph breaks to long, plain blocks without editing records."""
    result = []
    for token in state.tokens:
        text = token.get("text", "")
        if token["type"] != "paragraph" or len(text) < 1000 or re.search(r"[<>`*_[\]]", text):
            result.append(token)
            continue
        start = 0
        for stop in (match.end() for match in SENTENCE_BREAK.finditer(text)):
            if stop - start >= 650 and len(text) - stop >= 240:
                result.append({"type": "paragraph", "text": text[start:stop]})
                start = stop
        result.append({"type": "paragraph", "text": text[start:]})
    state.tokens[:] = result


def build_markdown(resolve):
    renderer = BodyRenderer(resolve)
    md = mistune.create_markdown(renderer=renderer, plugins=["table", "strikethrough", "task_lists"])

    def table(_renderer, content):
        return renderer.table(content)

    renderer.register("table", table)
    md.before_render_hooks.append(split_dense_prose)
    return md


@dataclass(frozen=True)
class Section:
    record: dict
    heading: str
    formats: tuple
    words: int

    @property
    def id(self):
        return self.record["id"]

    @property
    def appendix(self):
        return "reference" in self.formats or "withheld" in self.formats


class ArticlePages:
    def __init__(self, site, prefix):
        self.site = site
        self.prefix = prefix
        self.articles = site.articles
        self.terms = site.terms
        self.term_entries = defaultdict(set)
        self.entry_terms = {}
        self.by_kind = defaultdict(list)
        for article in self.articles.values():
            slug = article["slug"]
            self.by_kind[article["kind"]].append(slug)
            terms = {tag["term"] for key in article["records"] for tag in site.records[key]["tags"]}
            self.entry_terms[slug] = terms
            for term in terms:
                self.term_entries[term].add(slug)
        self.markdown = build_markdown(self.resolve_link)

    def route(self, slug):
        return self.site.url(f"{self.prefix}{slug}/")

    def term_route(self, term):
        return self.site.url(f"{self.site.snapshot_dir}terms/{term}.json")

    def resolve_link(self, value):
        if re.fullmatch(r"#(?:record-[a-z0-9-]+|section-index|article-sources|related-articles)", value):
            return value
        slug = value.removeprefix("./").removesuffix(".md").strip("/")
        if slug in self.articles:
            return self.route(slug)
        return None

    def sections(self, article):
        result = []
        for key in article["records"]:
            record = self.site.records[key]
            title = clean_heading(record["title"])
            text = record["text"]
            formats = section_formats(title, text)
            result.append(Section(record, title, formats, 0 if "withheld" in formats else len(WORD.findall(text))))
        return result

    def excerpt(self, sections):
        for s in sections:
            text = s.record["text"].strip()
            if s.appendix or s.formats[0] in {"table", "code"}:
                continue
            for paragraph in re.split(r"\n\s*\n", text):
                if re.match(r"(?m)^(?:\s{0,4}(?:\||>|[-*+] |#|\d+[.)] |~{3}|`{3}))", paragraph):
                    continue
                prose = plain_text(paragraph)
                if len(prose) < 55:
                    continue
                if len(prose) > 295:
                    return prose[:295].rsplit(" ", 1)[0] + "…", s.id
                return prose, s.id
        return None

    def infobox(self, article, sections, citations, minutes, coverage):
        slug = article["slug"]
        family = FAMILY.get(article["kind"], "general")
        x, y, alt = ART[family]
        asset = self.site.url("assets/art/article-atlas.webp")
        caption = "Editorial illustration"
        cls = f"wb-art art-x{x} art-y{y}"
        width, height = 1536, 1024
        family_labels = {"people": "Subjects & profiles", "time": "Chronology", "place": "Places",
                         "ideas": "Ideas & interpretation", "reference": "Reference", "general": "Archive entries"}
        if slug in {"cold-white", "cut-it-clean"}:
            asset = self.site.url(f"assets/art/{slug}.png")
            caption = "SNOB SQUAD cover artwork"
            alt, cls = f"{article['title']} cover artwork", "wb-art wb-art-cover"
            width = height = 1254
        rows = [
            ("Collection", family_labels[family]), ("Article type", article["kind"].capitalize()),
            ("Reading time", f"{minutes:,} min" if minutes else "—"),
            ("Published sections", f"{len(sections):,}"), ("Citations", f"{len(citations):,}"),
        ]
        for field, label in (("event_date", "Event dates"), ("report_date", "Report dates")):
            dates = sorted({s.record[field] for s in sections if s.record[field]})
            if dates:
                rows.append((label, dates[0] if len(dates) == 1 else f"{dates[0]} to {dates[-1]}"))
        rows.append(("Cross-check", next(iter(coverage)).capitalize() if len(coverage) == 1 else "Mixed coverage"))
        fields = "".join(f"<div><dt>{esc(label)}</dt><dd>{esc(value)}</dd></div>" for label, value in rows)
        return (f'<aside class="wb-infobox" aria-label="Article information"><figure>'
                f'<div class="{cls}"><img src="{asset}" width="{width}" height="{height}" alt="{esc(alt)}" '
                f'decoding="async" fetchpriority="high"></div><figcaption>{caption}</figcaption></figure>'
                f'<dl>{fields}</dl></aside>')

    def hero(self, article, sections, citations, minutes, coverage):
        slug = article["slug"]
        base = self.site.snapshot_dir
        json_url = self.site.url(f"{base}articles/{slug}.json")
        md_url = self.site.url(f"{base}articles/{slug}.md")
        stable = self.site.url(f"{base}read/{slug}/")
        note = self.excerpt(sections)
        read = (f'<div class="wb-deck"><p>{esc(note[0])}</p><a href="#{note[1]}">Continue reading ↓</a></div>'
                if note else f'<a href="#{sections[0].id}" class="wb-start">Start reading ↓</a>')
        return (
            f'<header class="wb-hero wb-family-{FAMILY.get(article["kind"], "general")}">'
            f'<div class="wb-hero-copy"><p class="wb-kicker">{esc(article["kind"].capitalize())} '
            f'<span aria-hidden="true">/</span> <a href="{stable}">Revision {article["revision"]}</a></p>'
            f'<h1>{esc(article["title"])}</h1>{read}'
            f'<div class="wb-hero-actions"><a href="{json_url}" class="button secondary">Agent context ↗</a>'
            f'<a href="{md_url}" class="button secondary">Markdown</a>'
            f'<button hidden data-wb-copy="{stable}" type="button" class="button secondary">Copy revision link</button>'
            f'</div></div>{self.infobox(article, sections, citations, minutes, coverage)}</header>'
        )

    def outline(self, sections):
        counts = Counter()
        links = []
        for s in sections:
            counts[s.heading] += 1
            label = esc(s.heading)
            if counts[s.heading] > 1:
                label += f' <small>Part {counts[s.heading]}</small>'
            links.append(f'<li data-wb-outline-row="{s.id}"><a href="#{s.id}" data-wb-outline="{s.id}">{label}</a></li>')
        return (f'<details class="wb-outline panel" id="section-index" open><summary>Contents '
                f'<span>{len(sections)}</span></summary><nav aria-label="Article contents"><ol>{"".join(links)}</ol></nav></details>')

    def section_map(self, sections):
        if len(sections) < 3:
            return ""
        lengths = [s.words for s in sections]
        total = sum(lengths) or 1
        last = max(lengths) or 1
        bars = []
        for n, part in enumerate(sections, 1):
            span = 7 + round(30 * (part.words / last) ** .42)
            size = round(100 * part.words / total, 2)
            text = f"Section {n}: {part.heading}, {part.words:,} words"
            bars.append(f'<a class="wb-map-{part.formats[0]}" style="--bar:{span}px;--weight:{size}" '
                        f'href="#{part.id}" data-wb-map="{part.id}" aria-label="{esc(text)}" title="{esc(text)}"></a>')
        return (f'<section class="wb-map panel"><div><h2>Section map</h2><p>Bar height shows section length.</p></div>'
                f'<nav aria-label="Article section map">{"".join(bars)}</nav></section>')

    def controls(self, sections, coverage):
        formats = {fmt for s in sections for fmt in s.formats}
        opts = "".join(f'<option value="{fmt}">{label}</option>' for fmt, label in FORMAT_NAMES.items() if fmt in formats)
        format_filter = (f'<label>Section type<select data-wb-type><option value="">All types</option>{opts}</select></label>'
                         if len(formats) > 1 else "")
        choices = "".join(f'<option value="{value}">{value.capitalize()}</option>' for value in sorted(coverage))
        coverage_filter = (f'<label>Cross-check<select data-wb-coverage><option value="">Any status</option>{choices}</select></label>'
                           if len(coverage) > 1 else "")
        return (
            '<div class="wb-tools panel" data-wb-tools hidden><div class="wb-controls">'
            '<label class="wb-find">Find in article<input type="search" data-wb-find placeholder="Find a word or phrase"></label>'
            '<div class="wb-find-actions"><button class="button secondary" data-wb-previous aria-label="Previous match" disabled>↑</button>'
            '<button class="button secondary" data-wb-next aria-label="Next match" disabled>↓</button></div>'
            f'{format_filter}{coverage_filter}<div class="wb-reading-controls">'
            '<button class="button secondary" type="button" data-wb-scale aria-label="Change text size">Text size</button>'
            '<button class="button secondary" type="button" data-wb-focus aria-pressed="false">Focus</button>'
            '<button class="button secondary" type="button" data-wb-resume hidden>Resume reading</button>'
            '</div></div><p class="wb-status" data-wb-status role="status"></p></div>'
        )

    def facts(self, coverage):
        if coverage != {"partial"}:
            return ""
        return ('<p class="wb-coverage"><strong>Partial cross-check.</strong> '
                'This article preserves earlier published material. Its underlying sources still need review.</p>')

    def cite_drawer(self):
        return (f'<dialog class="wb-cite-dialog panel" data-wb-dialog aria-labelledby="wb-cite-title">'
                '<header><h2 id="wb-cite-title">Published citation</h2><form method="dialog">'
                '<button class="button secondary" aria-label="Close citation">Close</button></form></header>'
                '<div data-wb-dialog-body></div><p><a href="#article-sources" data-wb-view-references>View references ↓</a></p></dialog>')

    def section_body(self, section):
        raw = section.record["text"]
        if "withheld" in section.formats:
            return f'<p class="wb-withheld">{esc(raw.strip())}</p>'
        lead, _, remainder = raw.partition("\n")
        if re.match(r"^\s*#{1,6}\s+", lead) and clean_heading(lead).casefold() == section.heading.casefold():
            raw = remainder
        return self.markdown(raw)

    def record(self, s, index, sections, citations, mixed_coverage):
        date_fields = []
        for key, label in (("event_date", "Event"), ("report_date", "Report")):
            if s.record[key]:
                iso = s.record[key]
                date_fields.append(f'<span>{label} <time datetime="{iso}">{iso}</time></span>')
        if mixed_coverage:
            date_fields.append(f'<span>{esc(s.record["coverage"].capitalize())} cross-check</span>')
        date = f'<p class="wb-record-meta">{"".join(date_fields)}</p>' if date_fields else ""
        refs = " ".join(f'<a class="wb-cite" href="#cite-{c["id"]}" data-wb-cite="{c["id"]}" '
                        f'aria-label="Citation {citations[c["id"]][0]}">[{citations[c["id"]][0]}]</a>'
                        for c in s.record["citations"])
        controls = (f'<a class="wb-section-link" href="#{s.id}" aria-label="Link to {esc(s.heading)}">§</a>'
                    f'<button hidden class="wb-copy-context" data-wb-context="{s.id}" type="button">Copy section context</button>')
        pair = ""
        if index + 1 == len(sections):
            pair = '<a href="#section-index" class="wb-section-link">Back to contents ↑</a>'
        inner = f'{date}<div class="wb-prose" data-wb-prose>{self.section_body(s)}</div><footer>{refs}{controls}{pair}</footer>'
        attrs = (f'id="{s.id}" data-wb-section data-wb-formats="{" ".join(s.formats)}" '
                 f'data-wb-coverage-value="{s.record["coverage"]}" data-wb-title="{esc(s.heading)}"')
        if s.appendix:
            return (f'<section class="wb-record wb-appendix" {attrs}><details>'
                    f'<summary><h2>{esc(s.heading)}</h2></summary>{inner}</details></section>')
        return f'<section class="wb-record" {attrs}><h2>{esc(s.heading)}</h2>{inner}</section>'

    def citations(self, seen):
        lines = []
        for key, (index, citation, backlinks) in seen.items():
            label = esc(citation["label"])
            excerpt = f'<blockquote>{esc(citation["excerpt"])}</blockquote>' if citation["excerpt"] else ""
            back = " ".join(f'<a href="#{s.id}" aria-label="Back to {esc(s.heading)}">↩ {i}</a>'
                            for i, s in enumerate(backlinks, 1))
            lines.append(f'<li id="cite-{key}" value="{index}"><div data-wb-cite-content><strong>{label}</strong>'
                         f'{excerpt}</div><div class="wb-cite-backrefs">{back}</div></li>')
        return (f'<section class="wb-citations panel" id="article-sources"><h2>References</h2>'
                f'<ol>{"".join(lines)}</ol></section>')

    def related(self, article):
        slug = article["slug"]
        scores = Counter()
        for term in self.entry_terms[slug]:
            group = self.term_entries[term]
            if len(group) < 2 or len(group) > 200:
                continue
            weight = (2.4 if self.terms[term]["kind"] in {"person", "event"} else 1.0) / log1p(len(group))
            for entry in group:
                if entry != slug:
                    scores[entry] += weight
        chosen = sorted(scores, key=lambda entry: (-scores[entry], self.articles[entry]["title"].casefold(), entry))[:6]
        if not chosen:
            return ""
        cards = []
        for entry in chosen:
            other = self.articles[entry]
            shared = sorted(self.entry_terms[entry] & self.entry_terms[slug],
                            key=lambda key: (len(self.term_entries[key]), key))
            labels = ", ".join(self.terms[key]["label"] for key in shared[:3])
            cards.append(f'<li><a href="{self.route(entry)}"><strong>{esc(other["title"])}</strong>'
                         f'<small>{esc(labels)}</small></a></li>')
        return (f'<section class="wb-related panel" id="related-articles"><h2>Related articles</h2>'
                f'<p>Connected by published topics, people, or events.</p><ul>{"".join(cards)}</ul></section>')

    def browse(self, article):
        slugs = self.by_kind[article["kind"]]
        index = slugs.index(article["slug"])
        options = []
        for i, label in ((index - 1, "Previous in category"), (index + 1, "Next in category")):
            if 0 <= i < len(slugs):
                slug = slugs[i]
                options.append(f'<a href="{self.route(slug)}"><small>{label}</small><strong>{esc(self.articles[slug]["title"])}</strong></a>')
        return f'<nav class="wb-neighbors" aria-label="More in this article category">{"".join(options)}</nav>' if options else ""

    def topics(self, article):
        counts = Counter(tag["term"] for key in article["records"] for tag in self.site.records[key]["tags"])
        selected = sorted(counts, key=lambda key: (-counts[key], len(self.term_entries[key]), key))[:8]
        if not selected:
            return ""
        links = []
        for key in selected:
            term = self.terms[key]
            params = urlencode({term["kind"]: key})
            links.append(f'<a href="{self.site.url("explore/?" + params)}">{esc(term["label"])}</a>')
        return f'<nav class="wb-topics" aria-label="Article classifications">{"".join(links)}</nav>'

    def article(self, article):
        sections = self.sections(article)
        coverage = {section.record["coverage"] for section in sections}
        minutes = ceil(sum(s.words for s in sections) / 230)
        cites = {}
        for section in sections:
            for c in section.record["citations"]:
                if c["id"] not in cites:
                    cites[c["id"]] = (len(cites) + 1, c, [])
                cites[c["id"]][2].append(section)
        body = "".join(self.record(s, i, sections, cites, len(coverage) > 1) for i, s in enumerate(sections))
        tools = self.controls(sections, coverage)
        return (
            f'<article class="wb-entry" data-wb-entry="{article["slug"]}" data-wb-snapshot="{self.site.snapshot}">'
            '<div class="wb-progress" aria-hidden="true"><span></span></div>'
            f'{self.hero(article, sections, cites, minutes, coverage)}'
            f'{self.topics(article)}{self.facts(coverage)}'
            f'{self.section_map(sections)}{tools}<div class="wb-reading-grid">'
            f'{self.outline(sections)}<div class="wb-copy"><div class="wb-sections" data-wb-sections>{body}</div>'
            f'{self.citations(cites)}{self.related(article)}{self.browse(article)}</div></div>'
            f'{self.cite_drawer()}<p class="wb-feedback" data-wb-feedback role="status"></p></article>'
        )

    def render(self):
        for article in self.articles.values():
            path = f'{self.prefix}{article["slug"]}/'
            self.site.page(path, article["title"], self.article(article), "entries/", article=True)
