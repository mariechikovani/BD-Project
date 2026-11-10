"""Read the archive files exactly as stored."""
import csv
import hashlib
import json
from pathlib import Path

from . import timeutils


def sha256_file(path: Path) -> tuple[str, int]:
    h, size = hashlib.sha256(), 0
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def read_records(source: dict) -> list[dict]:
    path = Path(source["path"])
    if source["format"] == "csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            if "media" in r and r["media"].startswith("["):
                r["media"] = json.loads(r["media"])
            for k in ("replies_count", "reblogs_count", "favourites_count"):
                if k in r:
                    r[k] = int(r[k]) if r[k].lstrip("-").isdigit() else (None if r[k] == "" else r[k])
    elif source["format"] == "json":
        rows = json.loads(path.read_bytes())
        if not isinstance(rows, list):
            raise ValueError(f"Expected a JSON list in {path.name}")
    else:
        raise ValueError(f"Unknown format {source['format']}")
    return [dict(source_row=i, record=r) for i, r in enumerate(rows, 1)]


FIELD_MAP = {
    "x": dict(id="Id", ts="Date", text="Text", url="Url", parse=timeutils.parse_musk),
    "truthsocial": dict(id="id", ts="created_at", text="content", url="url",
                        parse=timeutils.parse_iso_utc),
}


def core_fields(platform: str, record: dict) -> dict:
    m = FIELD_MAP[platform]
    rid = record.get(m["id"])
    return dict(
        source_record_id=None if rid is None else str(rid),
        timestamp_original=record.get(m["ts"]),
        text_original=record.get(m["text"]),
        source_url=record.get(m["url"]),
        parse=m["parse"],
    )
