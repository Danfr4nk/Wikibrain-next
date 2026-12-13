"""Canonical labels and composable filters for approved archive records."""

import re
import unicodedata
from collections import defaultdict

KINDS = {
    "person": {"subject", "actor", "participant", "speaker", "mentioned", "candidate"},
    "event": {"direct", "context", "reported_factor", "disputed_factor", "candidate"},
    "topic": {"direct", "context", "candidate"},
}
SAFE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,100}")


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def identifier(value):
    if not isinstance(value, str) or not SAFE_ID.fullmatch(value):
        raise ValueError("Invalid stable identifier")
    return value


def term_directory(terms):
    directory = {}
    aliases = defaultdict(set)
    for term in terms:
        term_id = identifier(term["id"])
        if term_id in directory or term["kind"] not in KINDS:
            raise ValueError("Invalid or repeated classification term")
        if not isinstance(term["aliases"], list):
            raise ValueError("Aliases must be a list")
        for name in [term["label"], *term["aliases"]]:
            if not isinstance(name, str) or not normalize(name):
                raise ValueError("Classification names must be nonempty")
            aliases[(term["kind"], normalize(name))].add(term_id)
        directory[term_id] = term
    return directory, aliases


def resolve(aliases, kind, text):
    """Return every exact/alias candidate. The caller disambiguates collisions."""
    return sorted(aliases.get((kind, normalize(text)), ()))


def validate_tags(directory, tags):
    seen = set()
    for tag in tags:
        key = (tag["term"], tag["role"])
        if (tag["term"] not in directory or tag["role"] not in KINDS[directory[tag["term"]]["kind"]]
                or key in seen):
            raise ValueError("Invalid or repeated record classification")
        seen.add(key)


def query(records, requirements, date_field=None, since=None, through=None):
    """AND the requested facets at record level. Limit each facet to its listed roles."""
    selected = []
    for record in records:
        when = record.get(date_field) if date_field else None
        if (since or through) and (not when or since and when < since or through and when > through):
            continue
        by_term = defaultdict(set)
        for tag in record["tags"]:
            by_term[tag["term"]].add(tag["role"])
        if all(by_term[term] and (not roles or by_term[term].intersection(roles)) for term, roles in requirements):
            selected.append(record)
    return sorted(selected, key=lambda record: (record.get("event_date") or record.get("report_date") or "", record["id"]))
