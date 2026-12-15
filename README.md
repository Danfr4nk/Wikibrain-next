# WikiBrain Next

WikiBrain is a source-backed personal encyclopedia. The public edition contains approved article revisions, record-level classifications, and excerpts cleared for the public site. The private workspace contains ingest, original sources, and editorial work.

## Run locally

Python 3.11 or newer with SQLite and FTS5 is required. The public article renderer uses Mistune.

```sh
python3 -m pip install -r requirements-private.txt
python3 -m unittest discover -s tests -v
python3 -m wikibrain.public_site --release public/release.json --output dist
python3 -m http.server 8765 --directory dist --bind 127.0.0.1
```

The private reader uses `python3 -m wikibrain.reader --state /path/to/private-archive` with `WIKIBRAIN_READER_TOKEN` supplied from the server environment. The temporary Cloud owner preview also supports running behind the owner-only gateway. GitHub Pages serves only the separately built static release.

## Agent readback

Give a URL-capable agent the public homepage. Its **Agent context** link and `llms.txt` lead to `agent/manifest.json`. The manifest lists revision-pinned article JSON and Markdown, linked person/event/topic manifests, and record pages with continuation. Alias resolution can return more than one identity. Person, event, and topic filters are intersected on individual records. Reported or disputed contributions remain attributed to the records that report them.

## Editorial release

1. Verify and archive the source files privately. Write records from the evidence, preserving unresolved accounts and separate event and report dates.
2. Review a specific article revision and record set. Create a private approval file, using the fields in `wikibrain/project_public.py`. It selects exact packets and explicitly supplies approved public text, tags, citation labels, and optional single-line excerpts.
3. Run `python3 -m wikibrain.project_public` against the private archive and policy. The policy holds the private pseudonym key and restricted terms. The exporter validates each excerpt against its cited source, uses cumulative excerpt limits on canonical duplicate files, and updates a private publication ledger. Preserve this ledger in backups. The public validator checks archive locators and excluded source classes. The publication policy filters the designated private identity.
4. Commit only the approved projection as `public/release.json` and keep a copy in `public/snapshots/<canonical SHA-256>.json`. Preserve older approved snapshot files so historical citation links keep working. Never commit the private approval, policy, ledger, draft, database, corpus, raw locators or credentials. Actions builds and deploys the static site to GitHub Pages. A launch release intentionally contains no articles.

The current TypeSafe integration requires a separately approved plan and a server-side credential. GitHub Pages has no access to either.

## Convert an older WikiBrain snapshot

Keep the retrieved Git tree, inventory, archive, and reports outside the public checkout. The inventory lists pinned commits by repository slug and the `assets_and_candidates` rows from acquisition. Each admitted row has `status: verified`, `repo`, `commit`, `path`, `git_blob`, `size`, and `sha256`. Use `failed` for unresolved acquisition errors and `excluded` for prohibited files. Store the admitted blobs by Git object ID at `OBJECTS/<first-two-hex>/<git-blob>`.

Run against a private review copy of the archive. The migration preserves Markdown, front matter, citations, and attachments, and marks imported records for source-level review.

```sh
python3 -m pip install -r requirements-private.txt
python3 -m wikibrain.legacy_migration --state REVIEW --inventory INVENTORY.json \
  --objects OBJECTS --report RECEIPT.json
python3 -m wikibrain.legacy_verify --state REVIEW --receipt RECEIPT.json --report VERIFICATION.json
python3 -m wikibrain.reader --state REVIEW
```

The verification command rehashes every object and reads back every original nonblank article line from its migrated revision and citation. The private reader renders the copied Markdown and resolves legacy wiki links and archived images. The editorial release procedure governs public articles separately.

After publication approval, `python3 -m wikibrain.legacy_public` prepares the bulk public projection.
Supply the approved names or codenames to filter in the server environment as the JSON array
`WIKIBRAIN_BLOCKED_NAMES`. Keep the generated release and report in the private workspace
until validation passes. Pass `--previous public/release.json` to retain existing article URLs. The `--dry-run` flag validates the projection and writes only its
counts and fingerprint. It does not save the article payload.
