"""Step 9: export the project database and test restoring it elsewhere.

1. `mongodump` writes one gzip archive of the project database to
   data/backups/mongodb/<timestamp>/ (git-ignored; record its checksum).
2. `mongorestore` restores that archive into a *separate* test database
   (default: bd_text_pipeline_restore_test). The source database is untouched.
3. Every collection is compared: counts, and a hash over all records sorted by _id.

The test database must not already exist. If it does (from an earlier test),
pass --replace-test-db: this drops only that test database, and only if it
carries the marker this script writes after a successful restore.
"""
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone

from bson import json_util

from . import config
from .mongo_store import _read_dotenv, connect, DEFAULT_URI

TEST_DB = "bd_text_pipeline_restore_test"
MARKER = "_restore_test_marker"


def _uri():
    return os.environ.get("MONGODB_URI") or _read_dotenv().get("MONGODB_URI") or DEFAULT_URI


def collection_fingerprint(coll) -> tuple[int, str]:
    h, n = hashlib.sha256(), 0
    for doc in coll.find({}).sort("_id", 1):
        h.update(json_util.dumps(doc, sort_keys=True).encode())
        n += 1
    return n, h.hexdigest()


def main(argv=None):
    argv = argv or []
    for tool in ("mongodump", "mongorestore"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} not found. Install MongoDB Database Tools.")
    client, src = connect()
    if TEST_DB in client.list_database_names():
        if "--replace-test-db" not in argv:
            raise SystemExit(f"{TEST_DB} already exists; rerun with --replace-test-db to "
                             "drop and recreate that test database only.")
        if MARKER not in client[TEST_DB].list_collection_names():
            raise SystemExit(f"{TEST_DB} exists but has no {MARKER}; refusing to drop it.")
        client.drop_database(TEST_DB)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = config.ROOT / "data/backups/mongodb" / stamp
    out.mkdir(parents=True, exist_ok=False)
    archive = out / f"{src.name}.archive.gz"
    subprocess.run(["mongodump", f"--uri={_uri()}", f"--db={src.name}",
                    f"--archive={archive}", "--gzip", "--quiet"], check=True)
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    subprocess.run(["mongorestore", f"--uri={_uri()}", f"--archive={archive}", "--gzip",
                    f"--nsFrom={src.name}.*", f"--nsTo={TEST_DB}.*", "--quiet"], check=True)
    test = client[TEST_DB]
    rows = []
    for name in sorted(src.list_collection_names()):
        n1, h1 = collection_fingerprint(src[name])
        n2, h2 = collection_fingerprint(test[name])
        idx1 = sorted(str(v["key"]) for v in src[name].index_information().values())
        idx2 = sorted(str(v["key"]) for v in test[name].index_information().values())
        rows.append(dict(collection=name, source_count=n1, restored_count=n2,
                         content_identical=h1 == h2, indexes_identical=idx1 == idx2))
    test[MARKER].insert_one(dict(created_by="text_pipeline.mongo_backup", backup=str(archive),
                                 created_at=datetime.now(timezone.utc)))
    report = dict(backup_file=str(archive.relative_to(config.ROOT)), backup_sha256=sha,
                  backup_bytes=archive.stat().st_size, source_db=src.name, restore_db=TEST_DB,
                  tested_at_utc=stamp, collections=rows,
                  all_ok=all(r["content_identical"] and r["indexes_identical"] for r in rows))
    (out / "restore_test.json").write_text(json.dumps(report, indent=2) + "\n")
    (config.output_dir() / "mongo_restore_test.json").write_text(json.dumps(report, indent=2) + "\n")
    for r in rows:
        print(r)
    print("RESTORE TEST PASSED" if report["all_ok"] else "RESTORE TEST FAILED", archive)
    client.close()
    if not report["all_ok"]:
        raise SystemExit(1)
