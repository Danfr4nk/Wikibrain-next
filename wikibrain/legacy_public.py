"""Prepare a publication snapshot from the approved legacy article migration."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import fcntl
import hashlib
import html
import json
import os
from pathlib import Path
import re
import secrets
import unicodedata
from urllib.parse import unquote

from .classification import normalize
from .entries import entry_view
from .intake import EXCLUDED, database
from .legacy_migration import safe_slug
from .project_public import Preview, replace_json
from .public_release import FORBIDDEN, read, validate


LOCATOR = re.compile(
    r"(?i)(?:https?://|ftp://|file://|mailto:|www\.)[^\s<>\])]+|"
    r"(?<![\w/])(?:/workspace/|\.private[/\\]|(?:\.\.?/)*(?:raw|wiki|kb|legacy|objects)/)[^\s<>\])]+"
)
MARKDOWN_LINK = re.compile(r"!?\[([^\]\n]*)\]\((?:[^()\n]|\([^()\n]*\))*\)")
WIKILINK = re.compile(r"!?\[\[([^\]\n]+)\]\]")
HTML_ELEMENT = re.compile(r"(?s)<!--.*?-->|<[^<>\n]*>")
REDACTED = "[Redacted]"
ARCHIVE_REFERENCE = "[Source reference]"
MASKED_TEXT = "Private details were removed from this section."


def normalized_prose(value):
    value = unicodedata.normalize("NFKC", html.unescape(value))
    # Ignore formatting controls when checking protected words and locators.
    return "".join(char for char in value if unicodedata.category(char) != "Cf")


def protected_pattern(names):
    variants = []
    for name in names:
        words = re.findall(r"\w+", normalize(name))
        if words:
            variants.append(r"[\W_]*".join(map(re.escape, words)))
    return re.compile(r"(?<!\w)(?:" + "|".join(sorted(set(variants), key=len, reverse=True)) + r")(?!\w)", re.I)


class Redactor:
    def __init__(self, names):
        self.protected = protected_pattern([*names, "Bop"])
        self.redactions = Counter()

    def clean(self, text):
        text = normalized_prose(text)
        text = MARKDOWN_LINK.sub(lambda m: m[1], text)
        text = WIKILINK.sub(lambda m: m[1].split("|", 1)[-1], text)
        text = HTML_ELEMENT.sub("", text)
        for label, pattern in (
            ("locators", LOCATOR), ("source_exclusions", EXCLUDED),
            ("protected_names", self.protected), ("release_guards", FORBIDDEN),
        ):
            replacement = REDACTED if label == "protected_names" else ARCHIVE_REFERENCE
            text, count = pattern.subn(replacement, text)
            self.redactions[label] += count
        return text.strip()

    def safe_label(self, text):
        clean = self.clean(text)
        return clean if clean and REDACTED not in clean and ARCHIVE_REFERENCE not in clean else None


class Terms:
    def __init__(self, redactor):
        self.terms = {}
        self.people = defaultdict(set)
        self.redactor = redactor

    def add(self, kind, title, aliases=()):
        title = self.redactor.safe_label(title)
        if not title or not re.search(r"[A-Za-z0-9]", title):
            return None
        key = kind + "-" + safe_slug(title)[:82]
        if key in self.terms and normalize(title) != normalize(self.terms[key]["label"]):
            key += "-" + hashlib.sha256(normalize(title).encode()).hexdigest()[:12]
        term = self.terms.setdefault(key, {"id": key, "kind": kind, "label": title, "aliases": []})
        for alias in aliases:
            cleaned = self.redactor.safe_label(alias)
            if cleaned and normalize(cleaned) != normalize(title) and cleaned not in term["aliases"]:
                term["aliases"].append(cleaned)
        if kind == "person":
            for alias in (term["label"], *term["aliases"]):
                if len(normalize(alias)) >= 3:
                    self.people[normalize(alias)].add(key)
        return key

    def match_people(self, text, pattern):
        if pattern is None:
            return set()
        result = set()
        for hit in pattern.finditer(normalize(text)):
            found = self.people[hit[0]]
            if len(found) == 1:
                result.update(found)
        return result

    def person_pattern(self):
        if not self.people:
            return None
        return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(self.people, key=len, reverse=True))) + r")(?!\w)")


def strings(value):
    if isinstance(value, str):
        return [value]
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def article_specs(db):
    for entry in db.execute("SELECT DISTINCT entry_id FROM legacy_articles ORDER BY entry_id"):
        view = entry_view(db, entry["entry_id"])
        records = [r for r in view["history"] if r["packet"]["detail"].get("legacy")]
        if not records:
            continue
        metadata = next((r["packet"]["detail"]["legacy"].get("front_matter", {})
                         for r in records if r["packet"]["detail"]["format"] == "metadata"), {})
        yield view, records, metadata


def source_narrative(detail, clean):
    text = detail["text"]
    first, _, rest = text.partition("\n")
    if re.match(r"^ {0,3}#{1,6}\s", first):
        text = rest
    text = clean(text)
    return text if re.search(r"\w", text) else MASKED_TEXT


def make_plan(db, publisher, redactor, seeded_terms, previous):
    articles = list(article_specs(db))
    prior_slugs = {tuple(article["records"]): article["slug"] for article in previous["articles"]}
    taxonomy = Terms(redactor)
    for seed in seeded_terms:
        taxonomy.add(seed["kind"], seed["label"], seed["aliases"])
    article_person = {}
    for view, _, metadata in articles:
        if view["kind"] == "person":
            article_person[view["id"]] = taxonomy.add("person", view["title"], strings(metadata.get("aliases")))
    names = taxonomy.person_pattern()
    topic_breakup = taxonomy.add("topic", "Breakup", ["Relationship ending", "Relationship dissolution"])
    slugs = {}
    specs = []
    parts = {}
    for view, rows, metadata in articles:
        entry = view["id"]
        title = redactor.safe_label(view["title"])
        topics = {taxonomy.add("topic", tag.replace("-", " ")) for tag in strings(metadata.get("tags"))}
        topics.discard(None)
        event = taxonomy.add("event", title) if title and view["kind"] == "event" else None
        subject = article_person.get(entry)
        relevant = [row for row in rows if row["packet"]["detail"]["format"] != "metadata"]
        if not relevant:
            relevant = rows[:1]
        keys = []
        for row in relevant:
            key = row["packet_id"]
            detail = row["packet"]["detail"]
            heading = redactor.safe_label(detail["heading"]) or "Article section"
            # Front matter can contain private locators, authorship notes, and internal tags.
            body = (source_narrative(detail, redactor.clean) if detail["format"] != "metadata"
                    else MASKED_TEXT)
            tags = {(topic, "context") for topic in topics}
            for person in taxonomy.match_people(heading + " " + body, names):
                tags.add((person, "mentioned"))
            if subject:
                tags.discard((subject, "mentioned"))
                tags.add((subject, "subject"))
            if event:
                tags.add((event, "direct"))
            if topic_breakup and re.search(r"(?i)\b(?:break[ -]?up|broke up|ended (?:the|their) relationship)\b", heading + " " + body):
                tags.discard((topic_breakup, "context"))
                tags.add((topic_breakup, "direct"))
            ref = detail["citations"][0]
            part = {"title": heading, "text": body, "tags": [{"term": term, "role": role} for term, role in sorted(tags)],
                    "citations": [{"source_id": ref["source_id"], "line": ref["first"],
                                   "label": f"Legacy WikiBrain article · section {len(keys) + 1}", "excerpt": None}]}
            parts[key] = part
            keys.append(key)
        prior = prior_slugs.get(tuple(publisher.opaque("record", key) for key in keys))
        slug = prior if prior and redactor.safe_label(prior.replace("-", " ")) else entry
        if not redactor.safe_label(slug.replace("-", " ")):
            slug = publisher.opaque("entry", entry)
        slugs[entry] = slug
        specs.append({"entry": entry, "revision": view["revision"], "title": title or "Private identity", "records": keys})
    used = {tag["term"] for part in parts.values() for tag in part["tags"]}
    return {"terms": [term for key, term in sorted(taxonomy.terms.items()) if key in used],
            "articles": specs, "records": parts}, slugs


def verify_projection(release, protected):
    # Inspection includes locator fields, search labels, and agent metadata.
    for group in ("records", "articles", "terms"):
        for fields in release[group]:
            value = json.dumps(fields, ensure_ascii=False)
            if protected.search(normalized_prose(unquote(value)).replace("-", " ")):
                raise ValueError(f"Protected publication term remains in {group}")
    return validate(release)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--terms", type=Path)
    parser.add_argument("--previous", type=Path, help="Current release whose article URLs should be retained")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    names = json.loads(os.environ.get("WIKIBRAIN_BLOCKED_NAMES", "[]"))
    if (not isinstance(names, list) or not all(isinstance(name, str) and re.search(r"\w", name) for name in names)
            or (not args.dry_run and not names)):
        parser.error("Set WIKIBRAIN_BLOCKED_NAMES to the approved JSON list of terms to filter")
    seeds = json.loads(args.terms.read_text())["terms"] if args.terms else []
    previous = read(args.previous)[0] if args.previous else {"articles": []}
    redactor = Redactor(names)
    key_path = args.state / "publication-identifier-key"
    ledger_path = args.state / "publication-ledger.json"
    with (args.state / "publication.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not args.dry_run and not key_path.exists():
            key_path.write_text(secrets.token_hex(32))
        key = key_path.read_text() if key_path.exists() else "b3" * 32
        ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
        with closing(database(args.state)) as db:
            publisher = Preview(args.state, db, {"identifier_key": key, "blocked_terms": [*names, "Bop"]}, ledger)
            plan, slugs = make_plan(db, publisher, redactor, seeds, previous)
            release = publisher.compile(plan, public_slugs=slugs)
        snapshot = verify_projection(release, redactor.protected)
        if not args.dry_run:
            replace_json(ledger_path, ledger)
            replace_json(args.output, release)
    report = {"articles": len(release["articles"]), "records": len(release["records"]), "terms": len(release["terms"]),
              "redactions": dict(redactor.redactions), "snapshot": snapshot, "dry_run": args.dry_run}
    replace_json(args.report, report)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
