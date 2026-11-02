"""Command-line entry point for the text pipeline.

Run from the BD-Project folder with the bd-sentiment environment active:

    python src/run_text_pipeline.py manifest     # checksums, counts, duplicates
    python src/run_text_pipeline.py documents    # standardised documents + reports
    python src/run_text_pipeline.py screen-v1    # reproduce screening v1 and compare
    python src/run_text_pipeline.py news-meta    # fetch publication metadata (network)
    python src/run_text_pipeline.py exports      # provisional daily exports
    python src/run_text_pipeline.py mongo-load   # load into local MongoDB
    python src/run_text_pipeline.py mongo-verify # reconcile counts
    python src/run_text_pipeline.py mongo-backup # dump + restore into a test database
    python src/run_text_pipeline.py mongo-queries # example queries (read-only)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

STEPS = {
    "inputs": ("text_pipeline.inputs", "main"),
    "handover-export": ("text_pipeline.handover_export", "main"),
    "manifest": ("text_pipeline.manifest", "main"),
    "documents": ("text_pipeline.documents", "main"),
    "screen-v1": ("text_pipeline.screening", "main"),
    "news-meta": ("text_pipeline.news_metadata", "main"),
    "exports": ("text_pipeline.exports", "main"),
    "ars": ("text_pipeline.news_ars", "main"),
    "guardian": ("text_pipeline.news_guardian", "main"),
    "trumpstruth": ("text_pipeline.crosscheck_trumpstruth", "main"),
    "relevance-v2": ("text_pipeline.relevance_v2", "main"),
    "sentiment": ("text_pipeline.sentiment", "main"),
    "review-sample": ("text_pipeline.review_sample", "main"),
    "evaluate": ("text_pipeline.evaluate_review", "main"),
    "relevance-audit": ("text_pipeline.relevance_audit", "main"),
    "collect": ("text_pipeline.collect_expansion", "main"),
    "llm-bench": ("text_pipeline.llm_benchmark", "main"),
    "llm-local": ("text_pipeline.llm_local_run", "main"),
    "expansion-docs": ("text_pipeline.expansion_documents", "main"),
    "expansion-out": ("text_pipeline.expansion_outputs", "main"),
    "llm": ("text_pipeline.llm_annotate", "main"),
    "mongo-load": ("text_pipeline.mongo_store", "main_load"),
    "mongo-verify": ("text_pipeline.mongo_store", "main_verify"),
    "mongo-backup": ("text_pipeline.mongo_backup", "main"),
    "mongo-queries": ("text_pipeline.mongo_queries", "main"),
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in STEPS:
        print(__doc__)
        sys.exit(2)
    import importlib
    module, func = STEPS[sys.argv[1]]
    getattr(importlib.import_module(module), func)(sys.argv[2:])
