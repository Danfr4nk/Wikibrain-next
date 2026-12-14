"""Convert verified legacy wiki Markdown into private review entries."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
from tempfile import TemporaryDirectory
import unicodedata

from .entries import encode, install, populate_many
from .intake import EXCLUDED, audit_receipt, database, index_batch, object_path, register_batch

ARTICLE = "legacy-article"
ASSET = "legacy-asset"
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
MAX_RECORD = 15000


def safe_slug(value):
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:95] or "article"


def label_key(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def front_matter(lines):
    if not lines or lines[0].strip() != "---":
        return 0, {}
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() in {"---", "..."}), None)
    if end is None:
        return 0, {}
    raw = "\n".join(lines[1:end])
    try:
        import yaml

        data = yaml.safe_load(raw)
        return end + 1, data if isinstance(data, dict) else {}
    except ImportError:
        pass
    except yaml.YAMLError:
        pass
    simple = {}
    for line in lines[1:end]:
        match = re.fullmatch(r"(title|page_type|type):\s*(.*)", line)
        if match:
            simple[match[1]] = match[2].strip("'\"")
    return end + 1, simple


def normalized_metadata(value):
    if isinstance(value, dict):
        return {str(key): normalized_metadata(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [normalized_metadata(item) for item in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float) and value == value and abs(value) != float("inf"):
        return value
    return str(value)


def legacy_kind(metadata, path):
    kind = metadata.get("page_type")
    if not isinstance(kind, str) or not kind.strip():
        return "legacy"
    kind = safe_slug(kind)
    if kind == "entity":
        group = PurePosixPath(path).parts[2]
        return {"people": "person", "places": "place"}.get(group, kind)
    return kind


def split_blocks(lines, metadata_end):
    cuts = [(0, "Legacy page metadata", "metadata")] if metadata_end else []
    fence = None
    for index in range(metadata_end, len(lines)):
        line = lines[index]
        hit = FENCE.match(line)
        if hit:
            marker, suffix = hit.groups()
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not suffix.strip():
                fence = None
            continue
        title = HEADING.match(line) if fence is None else None
        if title:
            cuts.append((index, title[1], "markdown"))
    if metadata_end < len(lines) and all(index != metadata_end for index, _, _ in cuts):
        cuts.append((metadata_end, "Article text", "markdown"))
    cuts.sort()
    for i, (start, title, mode) in enumerate(cuts):
        stop = cuts[i + 1][0] if i + 1 < len(cuts) else len(lines)
        first = start
        part = 1
        while first < stop:
            last = first
            length = 0
            paragraph_break = None
            while last < stop and (length + len(lines[last]) <= MAX_RECORD or last == first):
                length += len(lines[last]) + 1
                last += 1
                if not lines[last - 1].strip():
                    paragraph_break = last
            if last < stop and paragraph_break and paragraph_break > first + (last - first) // 2:
                last = paragraph_break
            text = "\n".join(lines[first:last])
            if text.strip():
                yield first + 1, last, title if part == 1 else f"{title} (continued)", mode, text
                part += 1
            first = last


def origin_path(item):
    repo = item["repo"]
    path = item["path"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,70}", repo) or not path.startswith("wiki/"):
        raise ValueError("Expected a legacy wiki tree member")
    if any(part in {"", ".", ".."} for part in path.split("/")) or "\\" in path:
        raise ValueError("Unsafe legacy path")
    if not re.fullmatch(r"[0-9a-f]{40}", item["commit"]) or not re.fullmatch(r"[0-9a-f]{40}", item["git_blob"]):
        raise ValueError("Invalid Git source coordinates")
    return f"{repo}/{path}"


def archive(state, inventory, objects):
    if any(row["status"] == "failed" for row in inventory["assets_and_candidates"]):
        raise ValueError("Acquisition has unresolved file errors")
    items = [row for row in inventory["assets_and_candidates"] if row["status"] == "verified"]
    files = {}
    by_path = {}
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(dir=state) as temp:
        staged = {}
        for index, item in enumerate(items):
            key = origin_path(item)
            if key in files or EXCLUDED.search(key) or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"]):
                raise ValueError("Duplicate, excluded, or invalid archive member")
            src = objects / item["git_blob"][:2] / item["git_blob"]
            if src.is_symlink():
                raise ValueError(f"Expected a regular acquisition object for {key}")
            raw = src.read_bytes()
            if len(raw) != item["size"] or hashlib.sha256(raw).hexdigest() != item["sha256"]:
                raise ValueError(f"Acquisition digest mismatch for {key}")
            header = f"blob {len(raw)}\0".encode()
            if hashlib.sha1(header + raw).hexdigest() != item["git_blob"]:
                raise ValueError(f"Git blob digest mismatch for {key}")
            if key.lower().endswith((".md", ".html")) and EXCLUDED.search(raw.decode("utf-8-sig")):
                raise ValueError(f"Exclude restricted legacy material before archive: {key}")
            target = Path(temp) / str(index)
            target.write_bytes(raw)
            staged[key] = target
            by_path[key] = item
            files[key] = dict(path=key, bytes=item["size"], sha256=item["sha256"],
                              source_class=ARTICLE if key.lower().endswith(".md") else ASSET,
                              origin=f"Legacy Git {item['repo']} @ {item['commit']} · {item['path']}")
        manifest = {"scope": "legacy-editorial", "batch_id": "legacy-" + inventory["pins"]["wikibrain"][:12],
                    "files": list(files.values())}
        receipt = register_batch(state, encode(manifest).encode(), manifest, files, staged, {})
    if receipt["status"] == "rejected":
        raise ValueError(receipt["failures"])
    checked = audit_receipt(state, receipt, "archive_verified")
    if checked["status"] != "archive_verified":
        raise ValueError(checked["failures"])
    return index_batch(state, manifest["batch_id"]), by_path


def convert(connection, state, receipt, inventory):
    install(connection, "entries")
    install(connection, "legacy")
    before = {row["id"]: dict(row) for row in connection.execute("SELECT * FROM entries")}
    by_title = defaultdict(list)
    for entry in before.values():
        if entry["kind"] != "provisional":
            by_title[label_key(entry["title"])].append(entry)
    consumed = set()
    claimed = set(before)
    mapping = []
    packets = []
    for item in receipt["files"]:
        if item["source_class"] != ARTICLE:
            continue
        path = item["path"]
        legacy = inventory[path]
        if item["extraction"] != "text_spans_indexed":
            raise ValueError(f"Legacy article extraction is incomplete: {path}")
        source = object_path(state, item["sha256"])
        lines = source.read_text(encoding="utf-8-sig").removesuffix("\n").split("\n")
        if len(lines) != item["lines_read"] and not (lines == [""] and item["lines_read"] == 0):
            raise ValueError(f"Legacy line count changed: {path}")
        end, metadata = front_matter(lines)
        name = metadata.get("title")
        sections = list(split_blocks(lines, end))
        if not isinstance(name, str) or not name.strip():
            name = next((match[1] for line in lines[end:] if (match := re.match(r"^#\s+(.+)$", line))), None)
        name = name or PurePosixPath(path).stem.replace("-", " ").replace("_", " ")
        name = " ".join(name.split())
        if not sections:
            mapping.append({"path": path, "status": "archived_empty"})
            continue
        slug = safe_slug(PurePosixPath(path).stem)
        known = [entry for entry in by_title[label_key(name)] if entry["id"] not in consumed]
        if slug in before and label_key(before[slug]["title"]) == label_key(name) and slug not in consumed:
            known = [before[slug]]
        # Replaying the same snapshot reuses its original assignment.
        previous = connection.execute(
            "SELECT entry_id,action FROM legacy_articles WHERE source_id=?", (item["source_id"],)
        ).fetchone()
        if previous:
            entry, action = before[previous["entry_id"]], previous["action"]
        elif len(known) == 1:
            entry, action = known[0], "matched_existing"
        else:
            if slug in claimed:
                slug = slug + "-" + hashlib.sha256(path.encode()).hexdigest()[:12]
            entry, action = {"id": slug, "title": name, "kind": legacy_kind(metadata, path)}, "new_entry"
        claimed.add(entry["id"])
        consumed.add(entry["id"])
        aliases = metadata.get("aliases", [])
        if isinstance(aliases, str):
            aliases = [aliases]
        if not isinstance(aliases, list):
            aliases = []
        aliases = [alias.strip() for alias in aliases if isinstance(alias, str) and alias.strip()]
        if name != entry["title"]:
            aliases.append(name)
        for first, last, heading, mode, text in sections:
            detail = {"id": f"legacy-{legacy['git_blob']}-{first}", "heading": heading,
                      "text": text, "legacy": {key: legacy[key] for key in ("repo", "commit", "path", "git_blob")},
                      "format": mode, "citations": [{"source_id": item["source_id"], "first": first, "last": last}]}
            if mode == "metadata":
                detail["legacy"]["front_matter"] = normalized_metadata(metadata)
            packets.append({"detail": detail, "evidence": [], "coverage": {"status": "partial",
                            "method": "Preserved legacy text; source-level review pending"},
                            "placements": [{"entry_id": entry["id"], "title": entry["title"],
                                            "kind": entry["kind"], "relation": "direct", "aliases": aliases}]})
        covered = {number for first, last, _, _, _ in sections for number in range(first, last + 1)}
        if any(line.strip() and i not in covered for i, line in enumerate(lines, 1)):
            raise ValueError(f"Translation dropped original text: {path}")
        mapping.append({"path": path, "status": "translated", "source_id": item["source_id"], "entry": entry["id"],
                        "action": action, "sections": len(sections), "git_blob": legacy["git_blob"],
                        "sha256": item["sha256"]})
    packet_ids = populate_many(connection, packets, record_review=False)
    with connection:
        connection.executemany(
            """INSERT OR IGNORE INTO legacy_articles (source_id,entry_id,action)
               VALUES (:source_id,:entry,:action)""",
            [row for row in mapping if row["status"] == "translated"],
        )
    return mapping, packet_ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--objects", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    inventory = json.loads(args.inventory.read_text())
    receipt, rows = archive(args.state, inventory, args.objects)
    with closing(database(args.state)) as connection:
        mapping, packets = convert(connection, args.state, receipt, rows)
    result = {
        "source_pins": inventory["pins"],
        "classification": "Private migration review",
        "counts": dict(Counter(row.get("action", row["status"]) for row in mapping)),
        "archived_objects": receipt["archived_files"], "archived_bytes": receipt["archived_bytes"],
        "article_passages_indexed": receipt["passages_indexed"],
        "translated_sections": len(packets),
        "excluded": [row for row in inventory["assets_and_candidates"] if row["status"] == "excluded"],
        "archived_attachments": [row for row in receipt["files"] if row["source_class"] == ASSET],
        "articles": mapping,
    }
    args.report.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k not in {"excluded", "archived_attachments", "articles"}}, indent=2))


if __name__ == "__main__":
    main()
