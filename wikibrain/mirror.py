"""Create and verify portable archive snapshots and restore to a clean root."""

import argparse
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .intake import hash_file, object_path, sync_directory


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def objects_in(root):
    with closing(readonly(root / "archive.sqlite3")) as connection:
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite snapshot failed integrity check")
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("SQLite snapshot failed foreign key check")
        files = {}
        for digest, size in connection.execute("SELECT DISTINCT sha256,size FROM sources ORDER BY sha256"):
            if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
                raise ValueError("Invalid object digest in SQLite snapshot")
            if digest in files and files[digest] != size:
                raise ValueError("Conflicting object sizes in SQLite snapshot")
            files[digest] = size
    return files


def verify(root, expected):
    size, digest = hash_file(root / "archive.sqlite3")
    if (size, digest) != (expected["database_bytes"], expected["database_sha256"]):
        raise ValueError("SQLite snapshot hash or size mismatch")
    objects = objects_in(root)
    if objects != expected["objects"]:
        raise ValueError("Snapshot index and object inventory differ")
    failures = []
    for digest, size in objects.items():
        try:
            if hash_file(object_path(root, digest)) != (size, digest):
                raise ValueError("Hash or size mismatch")
        except (OSError, ValueError) as error:
            failures.append(f"{digest}: {error}")
    if failures:
        raise ValueError("Object verification failed: " + "; ".join(failures))
    return expected


def copy_objects(source, destination, objects):
    for digest in objects:
        target = object_path(destination, digest)
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(object_path(source, digest), target)
        target.chmod(0o400)


def commit_tree(stage, destination):
    for directory, _, files in os.walk(stage, topdown=False):
        for name in files:
            with (Path(directory) / name).open("rb") as file:
                os.fsync(file.fileno())
        sync_directory(directory)
    # A complete tree becomes visible in one rename.
    if destination.exists() or destination.is_symlink():
        raise ValueError("Destination must be absent")
    stage.rename(destination)
    sync_directory(destination.parent)


def transfer(operation, source, destination):
    source, destination = source.resolve(), destination.resolve()
    if (source.is_relative_to(destination) or destination.is_relative_to(source) or destination.exists()):
        raise ValueError("Use separate source and absent destination directories")
    with tempfile.TemporaryDirectory(prefix=".wiki-transfer-", dir=destination.parent) as working:
        stage = Path(working) / "snapshot"
        stage.mkdir(mode=0o700)
        target_db = stage / "archive.sqlite3"
        if operation == "snapshot":
            with closing(readonly(source / "archive.sqlite3")) as prime, closing(sqlite3.connect(target_db)) as backup:
                prime.backup(backup)
            objects = objects_in(stage)
            size, digest = hash_file(target_db)
            manifest = {"format": 1, "database_bytes": size, "database_sha256": digest, "objects": objects}
        elif operation == "restore":
            manifest = json.loads((source / "mirror-manifest.json").read_text())
            if manifest["format"] != 1:
                raise ValueError("Unsupported mirror manifest format")
            verify(source, manifest)
            shutil.copyfile(source / "archive.sqlite3", target_db)
            objects = manifest["objects"]
        else:
            raise ValueError("Unknown operation")
        target_db.chmod(0o600)
        copy_objects(source, stage, objects)
        verify(stage, manifest)
        (stage / "mirror-manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        commit_tree(stage, destination)
    return {"status": "verified", "operation": operation, **manifest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("snapshot", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        result = transfer(args.operation, args.source, args.destination)
    except (OSError, KeyError, ValueError, sqlite3.Error) as error:
        print(json.dumps({"status": "failed", "error": str(error)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
