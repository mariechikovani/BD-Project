"""Step 4: reproduce keyword screening v1 and compare a proposed DOGE split.

v1 is the rule in src/screen_social_posts.py (script_version 1.0). The regex is
imported from that file, so this module cannot silently drift from it.

`python src/run_text_pipeline.py screen-v1` does three things:
  1. Re-runs the original script unchanged in a temporary copy of the project
     (pointing at the same raw archives) and compares its outputs with the
     original run in data/processed/social/screen_20261018T190530524543Z/.
  2. Checks that the pipeline's own v1 annotations select the same candidate
     IDs and the same nonmatch audit sample.
  3. Writes a *proposal* (doge_context_v2_proposal) that separates explicit
     Dogecoin, explicit government DOGE and unresolved DOGE matches. It is not
     adopted and does not replace v1.
"""
import csv
import hashlib
import importlib.util
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from . import config, textclean

V1_METHOD = dict(method_id="keyword_screen", method_version="1.0",
                 annotator="src/screen_social_posts.py")


def load_v1_module():
    spec = importlib.util.spec_from_file_location("screen_social_posts_v1", config.SCREEN_V1_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ann_id(*parts):
    return "ann:" + hashlib.sha1("\x1f".join(parts).encode()).hexdigest()[:16]


def v1_terms(text_original: str, regex) -> list[str]:
    return sorted({m.group(0).lower() for m in regex.finditer(textclean.keyword_surface(text_original))})


def screen_v1_annotations(dev_social_docs: list[dict]) -> list[dict]:
    """One rule-based annotation per development social document."""
    v1 = load_v1_module()
    regex = v1.KEYWORDS
    nonmatch_groups = defaultdict(list)
    anns = {}
    actor_label = {"elon_musk": "Elon Musk", "donald_trump": "Donald Trump"}
    for d in dev_social_docs:
        terms = v1_terms(d["text_original"] or "", regex)
        dt = d["timestamp"]["published_at_utc"]
        y, mth = int(dt[:4]), int(dt[5:7])
        quarter = f"{y}Q{(mth - 1) // 3 + 1}"
        a = dict(
            document_id=d["document_id"], target_link_id=None, target_id="crypto_topic",
            task="crypto_keyword_screen", origin="rule", **V1_METHOD,
            label="keyword_candidate" if terms else "no_keyword_match",
            matched_terms=terms, reason="regex match on tag-stripped, entity-decoded text "
                                        "(handles and URLs included)",
            annotated_at=None, annotated_at_note="deterministic rule; see ingestion_runs",
            review_status="not_reviewed", independent=False,
            samples=[], processing_version=config.V1_ANNOTATION_VERSION,
            legacy_observation_id=d["legacy_ids"]["screen_v1_observation_id"])
        a["_id"] = a["annotation_id"] = _ann_id(d["document_id"], a["target_id"], a["task"],
                                                V1_METHOD["method_id"], V1_METHOD["method_version"],
                                                V1_METHOD["annotator"])
        anns[d["document_id"]] = a
        if not terms:
            nonmatch_groups[(actor_label[d["actor"]["actor_id"]], quarter)].append(
                (d["source_record_id"], d["document_id"]))
    # Same sampling procedure as v1: up to 5 per actor-quarter, groups in sorted
    # order, records sorted by post ID string, random.Random(42).
    rng = random.Random(v1.SEED)
    for key in sorted(nonmatch_groups):
        group = sorted(nonmatch_groups[key], key=lambda x: x[0])
        for _, doc_id in rng.sample(group, min(5, len(group))):
            anns[doc_id]["samples"].append("v1_nonmatch_audit")
    return list(anns.values())


# ---------------------------------------------------------------- reproduction
def _ids(path: Path, col="observation_id"):
    with path.open(encoding="utf-8", newline="") as f:
        return [r[col] for r in csv.DictReader(f)]


def rerun_original_script() -> dict:
    """Run the unchanged v1 script against the same archives in a temp project."""
    with tempfile.TemporaryDirectory(prefix="screen_v1_repro_") as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "data/raw/social").mkdir(parents=True)
        shutil.copy2(config.SCREEN_V1_SCRIPT, root / "src/screen_social_posts.py")
        for src in config.SOCIAL_SOURCES.values():
            (root / "data/raw/social" / src["path"].name).symlink_to(src["path"])
        proc = subprocess.run([sys.executable, "-I", str(root / "src/screen_social_posts.py")],
                              capture_output=True, text=True, check=True)
        outs = list((root / "data/processed/social").glob("screen_*"))
        new = outs[0]
        orig = config.SCREEN_V1_ORIGINAL_RUN
        result = dict(stdout=proc.stdout.strip().splitlines(), files={})
        for name in ["keyword_candidates.csv", "nonmatch_audit.csv", "monthly_coverage.csv"]:
            a, b = (orig / name).read_bytes(), (new / name).read_bytes()
            result["files"][name] = dict(byte_identical=a == b,
                                         rows_original=a.count(b"\n"), rows_rerun=b.count(b"\n"))
        mo = json.loads((orig / "screening_manifest.json").read_text())
        mn = json.loads((new / "screening_manifest.json").read_text())
        for m in (mo, mn):
            m.pop("run_utc")
        result["files"]["screening_manifest.json"] = dict(identical_except_run_utc=mo == mn)
    return result


def compare_pipeline_v1(annotations: list[dict]) -> dict:
    orig = config.SCREEN_V1_ORIGINAL_RUN
    orig_cand = set(_ids(orig / "keyword_candidates.csv"))
    orig_audit = set(_ids(orig / "nonmatch_audit.csv"))
    v1 = [a for a in annotations if a["method_id"] == "keyword_screen"]
    new_cand = {a["legacy_observation_id"] for a in v1 if a["label"] == "keyword_candidate"}
    new_audit = {a["legacy_observation_id"] for a in v1 if "v1_nonmatch_audit" in a["samples"]}
    return dict(
        documents_screened=len(v1),
        candidates_original=len(orig_cand), candidates_pipeline=len(new_cand),
        candidates_identical=orig_cand == new_cand,
        candidates_only_in_original=sorted(orig_cand - new_cand),
        candidates_only_in_pipeline=sorted(new_cand - orig_cand),
        audit_original=len(orig_audit), audit_pipeline=len(new_audit),
        audit_identical=orig_audit == new_audit,
    )


# ------------------------------------------------------------ DOGE proposal
DOGE = re.compile(r"\bdoge\b", re.I)
EXPLICIT_COIN = re.compile(r"\bdogecoin\b|\$doge\b|\bdoge\s?coin\b|#dogecoin", re.I)
GOV_WORDING = re.compile(
    r"department\s+of\s+government\s+efficiency|government\s+efficiency|"
    r"\bD\.O\.G\.E\b|\bDOGE\s+(?:team|cuts?|savings|staff|office|website|department)\b", re.I)
GOV_HANDLE = re.compile(r"(?<!\w)@DOGE\b", re.I)
OTHER_CRYPTO = re.compile(r"\b(?:crypto\w*|bitcoin\w*|btc|ethereum|blockchain)\b", re.I)


def doge_context_v2(text_original: str) -> str | None:
    """Proposed (not adopted) context split for records that contain 'doge'.

    A handle alone (@DOGE) is kept apart from explicit wording, because a
    username by itself does not establish what a post is about.
    """
    s = textclean.keyword_surface(text_original or "")
    if not DOGE.search(s) and not EXPLICIT_COIN.search(s):
        return None
    coin, gov = bool(EXPLICIT_COIN.search(s)), bool(GOV_WORDING.search(s))
    if coin and gov:
        return "both_explicit_cues_unresolved"
    if coin:
        return "explicit_dogecoin"
    if gov:
        return "explicit_government_wording"
    if OTHER_CRYPTO.search(s):
        return "doge_with_other_crypto_term_unresolved"
    without_handle = DOGE.search(GOV_HANDLE.sub(" ", s))
    if GOV_HANDLE.search(s) and not without_handle:
        return "government_handle_only_unresolved"
    return "doge_token_only_unresolved"


def main(argv=None):
    out = config.output_dir()
    print("1/3 Re-running the original v1 script in a temporary copy ...")
    rerun = rerun_original_script()
    anns = [json.loads(l) for l in (out / "annotations.jsonl").open(encoding="utf-8")]
    print("2/3 Comparing pipeline v1 annotations with the original outputs ...")
    cmp = compare_pipeline_v1(anns)
    print("3/3 Writing DOGE context proposal (not adopted) ...")
    docs = {}
    for line in (out / "documents_development.jsonl").open(encoding="utf-8"):
        d = json.loads(line)
        if d["doc_type"] == "social_post":
            docs[d["document_id"]] = d
    rows = []
    v1_by_doc = {a["document_id"]: a for a in anns if a["method_id"] == "keyword_screen"}
    for doc_id, d in sorted(docs.items()):
        cat = doge_context_v2(d["text_original"])
        if cat is None:
            continue
        a = v1_by_doc[doc_id]
        rows.append(dict(document_id=doc_id, actor=d["actor"]["name"],
                         published_at_utc=d["timestamp"]["published_at_utc"],
                         v1_label=a["label"], v1_terms="; ".join(a["matched_terms"]),
                         doge_context_v2_proposal=cat,
                         post_type=d["relationship"]["post_type"],
                         text_clean=d["text_clean"]))
    with (out / "doge_context_v2_proposal.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    v1_doge_only = [r for r in rows if r["v1_terms"] == "doge"]
    report = dict(
        original_script_rerun=rerun, pipeline_vs_original=cmp,
        doge_proposal=dict(
            status="proposal_not_adopted",
            records_with_doge_cue=len(rows),
            by_category=dict(Counter(r["doge_context_v2_proposal"] for r in rows)),
            v1_candidates_matching_only_doge=len(v1_doge_only),
            v1_doge_only_by_category=dict(Counter(r["doge_context_v2_proposal"] for r in v1_doge_only)),
        ),
    )
    (out / "screening_v1_reproduction.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2)[:3000])
