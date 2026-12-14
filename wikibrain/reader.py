"""Private loopback reader and structured context API."""

import argparse
import base64
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import closing
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from . import explorer, portal, portal_data
from .entries import citation, encode, entry_view, install
from .intake import database, hash_file, object_path
from .legacy_reader import MEDIA_TYPES


ASSETS = {
    "/assets/portal.css": ("portal.css", "text/css; charset=utf-8"),
    "/assets/article.js": ("article.js", "text/javascript; charset=utf-8"),
    "/assets/article.css": ("article.css", "text/css; charset=utf-8"),
    "/assets/explorer.js": ("explorer.js", "text/javascript; charset=utf-8"),
    "/assets/explorer.css": ("explorer.css", "text/css; charset=utf-8"),
    "/assets/portal.js": ("portal.js", "text/javascript; charset=utf-8"),
    "/assets/art/wordmark.webp": ("art/wordmark.webp", "image/webp"),
    "/assets/art/liquid.jpeg": ("art/liquid.jpeg", "image/jpeg"),
    "/assets/art/stacked-wordmark.jpeg": ("art/stacked-wordmark.jpeg", "image/jpeg"),
    "/assets/art/roster.png": ("art/roster.png", "image/png"),
    "/assets/art/cold-white.png": ("art/cold-white.png", "image/png"),
    "/assets/art/cut-it-clean.png": ("art/cut-it-clean.png", "image/png"),
}


def search(connection, phrase):
    if not phrase.strip():
        raise ValueError("Search phrase cannot be empty")
    match = '"' + phrase.replace('"', '""') + '"'
    return [dict(row) for row in connection.execute(
        """SELECT s.batch_id,s.id AS source_id,s.path,s.sha256,p.line_number,p.text
           FROM passage_fts f JOIN passages p ON p.id=f.rowid
           JOIN sources s ON s.id=p.source_id
           WHERE passage_fts MATCH ? ORDER BY rank,p.id""", (match,),
    )]


def context(connection, entry, revision=None, after=0, budget=65536):
    view = entry_view(connection, entry, revision)
    if not 1024 <= budget <= 2_000_000:
        raise ValueError("Context budget must be between 1,024 and 2,000,000 UTF-8 bytes")
    if after and after not in [item["revision"] for item in view["history"]]:
        raise ValueError("Cursor does not belong to this entry revision")
    records = [item for item in view["history"] if item["revision"] > after]
    result = {key: value for key, value in view.items() if key != "history"}
    result.update(records=[], next=None)
    used = 512 + len(encode(result).encode())
    for item in records:
        size = len(encode(item).encode()) + 1
        if used + size > budget:
            if not result["records"]:
                raise ValueError(f"Increase the byte budget to read revision {item['revision']}")
            result["next"] = f"/v1/context?entry={quote(entry)}&revision={view['revision']}&after={after}&budget={budget}"
            break
        used += size
        result["records"].append(item)
        after = item["revision"]
    return result


def return_path(value):
    if not isinstance(value, str) or not value.startswith("/") or value.startswith("//"):
        return "/"
    if len(value) > 2048 or "\\" in value or any(ord(char) < 32 or ord(char) == 127 for char in value):
        return "/"
    try:
        url = urlsplit(value)
    except ValueError:
        return "/"
    if url.netloc or url.scheme or url.path == "/login":
        return "/"
    return quote(value, safe="/?&=%:#-._~!$()*+,;@[]")


def make_server(state, token, port=0, host="127.0.0.1", *, secure_cookie=False, owner_preview=False):
    if not owner_preview and len(token) < 24:
        raise ValueError("Set WIKIBRAIN_READER_TOKEN to a secret of at least 24 characters")
    with closing(database(state)) as connection:
        install(connection, "entries")
    bearer = f"Bearer {token}".encode()
    basic = b"Basic " + base64.b64encode(f"wikibrain:{token}".encode())

    password = token.encode()
    session_key = secrets.token_bytes(32)
    max_age = 12 * 60 * 60

    def session_signature(expiration):
        return hmac.digest(session_key, expiration.encode(), "sha256").hex()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def headers_for(self, status, mime, length):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                             "img-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="WikiBrain"')

        def send_document(self, status, payload, api=False):
            raw = (encode(payload) if api else payload).encode()
            self.headers_for(status, "application/json" if api else "text/html; charset=utf-8", len(raw))
            self.end_headers()
            self.wfile.write(raw)

        def send_asset(self, path):
            name, mime = ASSETS[path]
            raw = (Path(__file__).with_name("assets") / name).read_bytes()
            self.headers_for(200, mime, len(raw))
            self.end_headers()
            self.wfile.write(raw)

        def send_original(self, connection, source_id, *, inline=False):
            row = connection.execute("SELECT path,sha256,size,source_class FROM sources WHERE id=?", (source_id,)).fetchone()
            if row is None:
                raise ValueError("Unknown source")
            path = object_path(state, row["sha256"])
            if hash_file(path) != (row["size"], row["sha256"]):
                raise ValueError("Source failed hash verification")
            filename = Path(row["path"])
            mime = MEDIA_TYPES.get(filename.suffix.lower()) if inline and row["source_class"] == "legacy-asset" else None
            if inline and not mime:
                raise ValueError("Unknown archived image")
            name = quote(filename.name, safe="")
            with path.open("rb") as original:
                self.headers_for(200, mime or "application/octet-stream", row["size"])
                disposition = "inline" if mime else "attachment"
                self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{name}")
                self.end_headers()
                shutil.copyfileobj(original, self.wfile)

        def redirect(self, destination, cookie=None):
            self.headers_for(303, "text/plain; charset=utf-8", 0)
            self.send_header("Location", destination)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()

        def authenticated(self):
            if owner_preview:
                return True
            auth = self.headers.get("Authorization", "").encode()
            if hmac.compare_digest(auth, bearer) or hmac.compare_digest(auth, basic):
                return True
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", "")).get("wikibrain_session")
            except CookieError:
                return False
            if not cookie or not re.fullmatch(r"[0-9]{1,12}\.[0-9a-f]{64}", cookie.value):
                return False
            expiration, submitted = cookie.value.split(".")
            return int(expiration) > time.time() and hmac.compare_digest(session_signature(expiration), submitted)

        def do_POST(self):
            if self.path != "/login":
                self.send_document(404, portal.shell("Page not found", portal.header("REQUEST", "Page not found")))
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError
                values = parse_qs(self.rfile.read(size).decode(), max_num_fields=4)
            except (ValueError, OSError):
                self.send_document(400, portal.login_page("/", error="The sign-in request was invalid."))
                return
            next_page = return_path(values.get("return", ["/"])[0])
            if not hmac.compare_digest(values.get("password", [""])[0].encode(), password):
                self.send_document(403, portal.login_page(next_page, error="That password did not match."))
                return
            expiration = str(int(time.time()) + max_age)
            cookie = (f"wikibrain_session={expiration}.{session_signature(expiration)}; "
                      f"Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}")
            if secure_cookie:
                cookie += "; Secure"
            self.redirect(next_page, cookie)

        def do_GET(self):
            url = urlsplit(self.path)
            path = url.path
            api = path.startswith("/v1/")
            if path in ASSETS:
                self.send_asset(path)
                return
            if path == "/login":
                try:
                    query = parse_qs(url.query, max_num_fields=4)
                except ValueError:
                    query = {}
                next_page = return_path(query.get("return", ["/"])[0])
                if self.authenticated():
                    self.redirect(next_page)
                else:
                    self.send_document(200, portal.login_page(next_page))
                return
            if not self.authenticated():
                if api:
                    self.send_document(401, {"error": "Authentication required"}, api=True)
                else:
                    self.redirect("/login?return=" + quote(return_path(self.path), safe=""))
                return
            parts = path.strip("/").split("/")
            try:
                query = {key: values[0] for key, values in parse_qs(url.query, max_num_fields=30).items()}
                with closing(database(state)) as connection:
                    if len(parts) == 3 and parts[0] == "sources" and parts[-1] == "download":
                        self.send_original(connection, int(parts[1]))
                        return
                    if len(parts) == 3 and parts[:2] == ["legacy", "media"]:
                        self.send_original(connection, int(parts[2]), inline=True)
                        return
                    output = self.route(connection, path, parts, query)
            except (BrokenPipeError, ConnectionResetError):
                return
            except sqlite3.Error:
                message = "Could not read the archive"
                self.send_document(500, {"error": message} if api else
                                   portal.shell("Archive error", portal.header("REQUEST", "Archive error", message)), api)
            except (KeyError, ValueError, OSError) as error:
                message = str(error) if not isinstance(error, KeyError) else "Missing request parameter"
                self.send_document(400, {"error": message} if api else
                                   portal.shell("Request error", portal.header("REQUEST", "Request error", message)), api)
            else:
                self.send_document(200, output, api)

        def route(self, connection, path, parts, query):
            revision = int(query["revision"]) if "revision" in query else None
            if path == "/":
                return portal.home(connection)
            if path == "/explore":
                return explorer.page(query.get("view", "timeline"))
            if path == "/v1/explorer":
                return explorer.index(connection)
            if path == "/artwork":
                return portal.artwork()
            if path == "/entries":
                return portal.catalog(connection, query.get("kind", ""), query.get("sort", "title"))
            if path == "/timeline":
                return portal.timeline_view(connection, query.get("mode", "event"), query.get("since", ""), query.get("until", ""))
            if path == "/graph":
                return portal.graph_view(connection, query.get("center"))
            if path == "/library":
                return portal.library()
            if path == "/coverage":
                return portal.coverage_view(connection)
            if path == "/evidence":
                return portal.evidence_view(connection, query.get("left", ""), query.get("right", ""))
            if path == "/context":
                return portal.context_view(connection, entry_view, query.get("entry"))
            if path == "/synthesis":
                return portal.synthesis_view(connection)
            if path == "/compare":
                identifier, before, after = query["entry"], int(query["before"]), int(query["after"])
                if after < before:
                    raise ValueError("The later revision must follow the earlier revision")
                return portal.compare(entry_view(connection, identifier, before), entry_view(connection, identifier, after))
            if path == "/v1/context":
                if "after" in query and revision is None:
                    raise ValueError("Continuation requires a pinned revision")
                return context(connection, query["entry"], revision, int(query.get("after", "0")),
                               int(query.get("budget", "65536")))
            if len(parts) == 3 and parts[:2] == ["v1", "packets"]:
                return portal_data.packet(connection, parts[2])
            if len(parts) == 2 and parts[0] == "packets":
                return portal.packet_view(portal_data.packet(connection, parts[1]))
            if len(parts) == 3 and parts[:2] == ["v1", "entries"]:
                return entry_view(connection, parts[2], revision)
            if len(parts) == 3 and parts[:2] == ["v1", "batches"]:
                receipt = next((r for r in portal_data.batches(connection) if r["batch_id"] == parts[2]), None)
                if receipt is None:
                    raise ValueError("Unknown batch")
                return receipt
            if len(parts) == 5 and parts[:2] == ["v1", "sources"] and parts[3] == "passages":
                first, _, last = parts[4].partition("-")
                return citation(connection, int(parts[2]), int(first), int(last or first))
            if len(parts) == 2 and parts[0] == "entries":
                return portal.render_entry(connection, entry_view(connection, parts[1], revision),
                                           query.get("view", "article"), revision is not None)
            if len(parts) == 2 and parts[0] == "batches":
                return portal.batch_view(connection, parts[1])
            if path == "/sources":
                return portal.source_index(connection, query.get("batch", ""), query.get("class", ""))
            if len(parts) == 2 and parts[0] == "sources":
                return portal.source_page(connection, int(parts[1]), int(query.get("after", "0")))
            if len(parts) == 3 and parts[0] == "sources" and parts[-1] == "lines":
                first = int(query["first"])
                return portal.source_page(connection, int(parts[1]), span=(first, int(query.get("last", first))))
            if len(parts) == 4 and parts[0] == "sources":
                return portal.source_page(connection, int(parts[1]), span=(int(parts[2]), int(parts[3])))
            if path in {"/search", "/v1/search"}:
                phrase = query.get("q", "")
                passages = search(connection, phrase) if phrase else []
                entries = portal_data.entries(connection, phrase, match_records=path == "/search")
                if path.startswith("/v1/"):
                    return {"entries": [{k: row[k] for k in ("id","title","kind")} for row in entries],
                            "passages": passages}
                return portal.search_view(phrase, entries, passages, query.get("scope", "all"), int(query.get("page", "1")))
            raise ValueError("Unknown route")

    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--secure-cookie", action="store_true")
    parser.add_argument("--cloud-owner-preview", action="store_true",
                        help="Delegate authentication to an owner-only Codex Cloud HTTP preview")
    args = parser.parse_args()
    if not (args.state / "archive.sqlite3").is_file():
        parser.error("Archive has not been initialized")
    with make_server(args.state, os.environ.get("WIKIBRAIN_READER_TOKEN", ""), args.port, args.host,
                     secure_cookie=args.secure_cookie, owner_preview=args.cloud_owner_preview) as server:
        print(f"Private reader listening on {args.host}:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
