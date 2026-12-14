"""Render migrated wiki markup only within the private reader."""

from collections import defaultdict
from html import escape
import posixpath
from pathlib import PurePosixPath
import re
from urllib.parse import unquote, urlsplit

from .legacy_migration import label_key


MEDIA_TYPES = {".jpg": "image/jpeg", ".webp": "image/webp"}


def parse_wikilink(inline, match, state):
    target, _, label = match["wiki_content"].partition("|")
    state.append_token({"type": "wikilink", "raw": label or target, "attrs": {"target": target.strip()}})
    return match.end()


def wikilinks(md):
    md.inline.register("wikilink", r"\[\[(?P<wiki_content>[^\]\n]+)\]\]", parse_wikilink, before="link")


def section_id(fragment):
    title = re.sub(r"[^\w\- ]", "", unquote(fragment).casefold())
    return "legacy-" + title.strip().replace(" ", "-")


class LegacyLinks:
    def __init__(self, connection):
        self.paths = {}
        self.names = defaultdict(set)
        self.media = {}
        for row in connection.execute(
            """SELECT s.path,l.entry_id,e.title,a.alias FROM legacy_articles l JOIN sources s ON s.id=l.source_id
               JOIN entries e ON e.id=l.entry_id LEFT JOIN entry_aliases a ON a.entry_id=l.entry_id"""
        ):
            self.paths[label_key(row["path"])] = row["entry_id"]
            for name in (PurePosixPath(row["path"]).stem, row["title"], row["alias"]):
                if name:
                    self.names[label_key(name)].add(row["entry_id"])
        for row in connection.execute("SELECT path,id FROM sources WHERE source_class='legacy-asset'"):
            self.media[label_key(row["path"])] = row["id"]

    def resolve(self, origin, target, *, wiki=False, image=False):
        if "\\" in target or any(ord(char) < 32 for char in target):
            return None
        try:
            url = urlsplit(target)
        except ValueError:
            return None
        if url.scheme and url.scheme not in {"http", "https", "mailto"}:
            return None
        path = unquote(url.path)
        fragment = "#" + section_id(url.fragment) if url.fragment else ""
        if not path and fragment and not url.netloc:
            return fragment
        repo, _ = origin.split("/", 1)
        if url.netloc:
            components = path.strip("/").split("/")
            if url.hostname in {"github.com", "raw.githubusercontent.com"} and components[0].casefold() == "danfr4nk":
                repos = {"wikibrain", "wiki-brain", "wikipedia"}
                if len(components) > 2 and components[1].casefold() in repos and "wiki" in components[2:]:
                    repo = components[1].casefold()
                    path = "/" + "/".join(components[components.index("wiki", 2):])
                else:
                    return None if image else target
            else:
                return None if image else (target if url.scheme else None)
        elif url.scheme:
            return target if url.scheme == "mailto" and not image else None
        if path.startswith("/") or path.startswith("wiki/"):
            normalized = posixpath.normpath(repo + "/" + path.lstrip("/"))
        else:
            normalized = posixpath.normpath(posixpath.join(posixpath.dirname(origin), path))
        if not normalized.startswith(repo + "/wiki/"):
            return None
        key = label_key(normalized)
        asset = self.media.get(key)
        if image:
            return f"/legacy/media/{asset}" if asset and PurePosixPath(path).suffix.lower() in MEDIA_TYPES else None
        if asset:
            return f"/sources/{asset}/download"
        key = re.sub(r"\.(?:md|html)$", "", key) + ".md"
        entry = self.paths.get(key)
        if entry is None and (wiki or not path.startswith("/")):
            names = self.names[label_key(PurePosixPath(path).stem)]
            if len(names) == 1:
                entry = next(iter(names))
        return f"/entries/{entry}{fragment}" if entry else None


def markdown_renderer(connection, history):
    if not any(row["packet"]["detail"].get("legacy") for row in history):
        return None
    try:
        import mistune
    except ImportError:
        return None
    links = LegacyLinks(connection)

    class Renderer(mistune.HTMLRenderer):
        def __init__(self, origin):
            super().__init__(escape=True)
            self.origin = origin

        def link(self, text, url, title=None):
            target = links.resolve(self.origin, url)
            return super().link(text, target, title) if target else text

        def wikilink(self, text, target):
            resolved = links.resolve(self.origin, target, wiki=True)
            visible = escape(text)
            return super().link(visible, resolved) if resolved else visible

        def image(self, text, url, title=None):
            target = links.resolve(self.origin, url, image=True)
            return super().image(text, target, title) if target else text

    def render(detail):
        text = detail["text"]
        if detail["format"] == "metadata":
            return '<details class="legacy-page-metadata"><summary>Original front matter</summary><pre>' + escape(text) + '</pre></details>'
        renderer = Renderer(f'{detail["legacy"]["repo"]}/{detail["legacy"]["path"]}')
        markdown = mistune.create_markdown(renderer=renderer, plugins=["table", "strikethrough", wikilinks])
        lead, _, remainder = text.partition("\n")
        if re.match(r"^ {0,3}#{1,6}\s", lead):
            text = remainder
            anchor = f'<span class="legacy-section-anchor" id="{section_id(detail["heading"])}"></span>'
        else:
            anchor = ""
        return f'<div class="legacy-markdown">{anchor}{markdown(text)}</div>'

    return render
