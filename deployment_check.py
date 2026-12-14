"""Wait for the public Pages edge to serve the portal and agent snapshot."""

import json
import sys
import time
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen


def verify(base, expected=None):
    with urlopen(base, timeout=8) as response:
        html = response.read()
        if b'PUBLIC EDITION' not in html or b'Agent manifest' not in html:
            raise ValueError("Homepage still serves an older build")
    with urlopen(urljoin(base, "llms.txt"), timeout=8) as response:
        if b"Current public manifest" not in response.read():
            raise ValueError("Agent instructions are missing")
    with urlopen(urljoin(base, "agent/manifest.json"), timeout=8) as response:
        manifest = json.load(response)
    if expected is not None and manifest["snapshot"] != expected:
        raise ValueError("Public edge still serves an earlier snapshot")
    if manifest["article_count"]:
        article = manifest["articles"][0]
        article_url = urljoin(base, article["json"])
        if urlsplit(article_url).netloc != urlsplit(base).netloc:
            raise ValueError("Published article points outside the public site")
        with urlopen(article_url, timeout=8) as response:
            sample = json.load(response)
        if sample["slug"] != article["slug"] or not sample["records"]:
            raise ValueError("Published article failed readback")
        with urlopen(urljoin(base, "entries/" + article["slug"] + "/"), timeout=8) as response:
            if b"data-wb-entry=" not in response.read():
                raise ValueError("Public edge still serves the earlier article design")
    pinned_url = urljoin(base, manifest["pinned"])
    if urlsplit(pinned_url).netloc != urlsplit(base).netloc:
        raise ValueError("Pinned manifest leaves the public site")
    with urlopen(pinned_url, timeout=8) as response:
        if json.load(response)["snapshot"] != manifest["snapshot"]:
            raise ValueError("Pinned agent manifest differs from the current snapshot")
    return manifest["snapshot"]


def main():
    base = sys.argv[1]
    expected = sys.argv[2] if len(sys.argv) > 2 else None
    # GitHub's edge can cache the previous build for ten minutes.
    deadline = time.monotonic() + 690
    while True:
        try:
            snapshot = verify(base, expected)
            print(f"Verified public homepage, agent instructions, and snapshot {snapshot}.", flush=True)
            return
        except (KeyError, ValueError, URLError, TimeoutError) as error:
            if time.monotonic() >= deadline:
                raise SystemExit(f"Public verification timed out: {error}") from None
            print(f"Waiting for Pages: {error}", flush=True)
            time.sleep(20)


if __name__ == "__main__":
    main()
