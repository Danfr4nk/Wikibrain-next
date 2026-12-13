"""Validate data allowed into the public edition. No archive access is needed here."""

import json
import re
from datetime import date

from .classification import identifier, term_directory, validate_tags
from .entries import fingerprint

PHONE = re.compile(r"(?:\+?\d[ .(-]*)?(?:\(?\d{3}\)?[ .-]*)\d{3}[ .-]*\d{4}(?!\d)")
ADDRESS = re.compile(r"\b\d{1,6}\s+(?:[A-Za-z0-9.’'-]+\s+){1,5}"
                     r"(?:street|st\.?|avenue|ave\.?|road|rd\.?|drive|dr\.?|lane|ln\.?|"
                     r"boulevard|blvd\.?|court|ct\.?|place|pl\.?)\b", re.I)
FORBIDDEN = re.compile(r"(?i)\b(?:CUMTHREAD3|RAWLOGS)\b|\.private[/\\]|(?:https?://|file://|/workspace/)")
COVERAGE = {"partial", "complete", "provisional"}


def shape(obj, fields):
    if not isinstance(obj, dict) or set(obj) != set(fields.split()):
        raise ValueError("Unexpected fields in the public release")


def public_text(value, *, optional=False):
    if optional and value is None:
        return
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Public text must be nonempty")
    if any(pattern.search(value) for pattern in (PHONE, ADDRESS, FORBIDDEN)):
        raise ValueError("Public release contains a phone, address, raw locator, or excluded material")


def approved_date(value):
    if value is not None and (not isinstance(value, str) or date.fromisoformat(value).isoformat() != value):
        raise ValueError("Dates must be calendar dates")


def validate(release):
    shape(release, "version status articles records terms")
    if type(release["version"]) is not int or release["version"] != 1 or release["status"] not in {"launch", "published"}:
        raise ValueError("Unknown release contract")
    if release["status"] == "launch" and any(release[k] for k in ("articles", "records", "terms")):
        raise ValueError("Launch contains no editorial data")
    for group in ("articles", "records", "terms"):
        if not isinstance(release[group], list):
            raise ValueError("Release collections must be lists")
    for term in release["terms"]:
        shape(term, "id kind label aliases")
        public_text(term["label"])
        for name in term["aliases"]:
            public_text(name)
    directory, _ = term_directory(release["terms"])
    record_ids = set()
    citation_ids = {}
    for record in release["records"]:
        shape(record, "id title text event_date report_date tags coverage citations")
        key = identifier(record["id"])
        if key in record_ids or record["coverage"] not in COVERAGE or not record["citations"]:
            raise ValueError("Duplicate record, missing citation, or invalid cross-check status")
        record_ids.add(key)
        public_text(record["title"])
        public_text(record["text"])
        approved_date(record["event_date"])
        approved_date(record["report_date"])
        for tag in record["tags"]:
            shape(tag, "term role")
        validate_tags(directory, record["tags"])
        for cit in record["citations"]:
            shape(cit, "id label excerpt")
            identity = identifier(cit["id"])
            if identity in citation_ids and citation_ids[identity] != cit:
                raise ValueError("Citation ID has multiple values")
            citation_ids[identity] = cit
            public_text(cit["label"])
            public_text(cit["excerpt"], optional=True)
            if cit["excerpt"] is not None and len(cit["excerpt"]) > 320:
                raise ValueError("Published excerpts are capped at 320 characters")

    articles = set()
    used = set()
    for article in release["articles"]:
        shape(article, "slug title kind revision records")
        slug = identifier(article["slug"])
        if slug in articles or type(article["revision"]) is not int or article["revision"] <= 0:
            raise ValueError("Invalid or repeated article revision")
        articles.add(slug)
        public_text(article["title"])
        identifier(article["kind"])
        keys = article["records"]
        if not isinstance(keys, list) or not keys or len(keys) != len(set(keys)) or set(keys) - record_ids:
            raise ValueError("Invalid article record listing")
        used.update(keys)
    if used != record_ids:
        raise ValueError("Release includes records outside its article allowlist")
    return fingerprint(release)


def read(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    return value, validate(value)
