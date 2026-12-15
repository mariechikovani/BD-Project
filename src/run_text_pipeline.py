"""Run one step of the text pipeline:

    python src/run_text_pipeline.py <step>

The steps and their order are in docs/text/README.md.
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
    "trumpstruth": ("text_pipeline.crosscheck_trumpstruth", "main"),
    "reddit": ("text_pipeline.collect_reddit", "main"),
    "telegram": ("text_pipeline.collect_telegram", "main"),
    "relevance-v2": ("text_pipeline.relevance_v2", "main"),
    "sentiment": ("text_pipeline.sentiment", "main"),
    "sentiment-v2": ("text_pipeline.sentiment_v2", "main"),
    "hourly-prices": ("text_pipeline.hourly_prices", "main"),
    "sentiment-v2-validate": ("text_pipeline.sentiment_v2_validate", "main"),
    "sentiment-v2-hourly": ("text_pipeline.sentiment_v2_hourly", "main"),
    "sentiment-v2-daily": ("text_pipeline.sentiment_v2_daily", "main"),
    "sentiment-v2-periods": ("text_pipeline.sentiment_v2_periods", "main"),
    "coverage-calendar": ("text_pipeline.coverage_calendar", "main"),
    "sentiment-v2-agreement": ("text_pipeline.sentiment_v2_agreement", "main"),
    "parquet-lake": ("text_pipeline.parquet_lake", "main"),
    "sentiment-v2-mongo": ("text_pipeline.sentiment_v2_mongo", "main"),
    "sentiment-v2-effects": ("text_pipeline.sentiment_v2_effects", "main"),
    "sentiment-v2-charts": ("text_pipeline.sentiment_v2_charts", "main"),
    "whale-hourly": ("text_pipeline.whale_alert", "main"),
    "sentiment-v2-public": ("text_pipeline.sentiment_v2_public", "main"),
    "sentiment-v2-fng": ("text_pipeline.sentiment_v2_fng", "main"),
    "review-sample": ("text_pipeline.review_sample", "main"),
    "evaluate": ("text_pipeline.evaluate_review", "main"),
    "relevance-audit": ("text_pipeline.relevance_audit", "main"),
    "collect": ("text_pipeline.collect_expansion", "main"),
    "llm-bench": ("text_pipeline.llm_benchmark", "main"),
    "llm-local": ("text_pipeline.llm_local_run", "main"),
    "expansion-docs": ("text_pipeline.expansion_documents", "main"),
    "expansion-out": ("text_pipeline.expansion_outputs", "main"),
    "mongo-load": ("text_pipeline.mongo_store", "main_load"),
    "mongo-verify": ("text_pipeline.mongo_store", "main_verify"),
    "mongo-backup": ("text_pipeline.mongo_backup", "main"),
    "mongo-queries": ("text_pipeline.mongo_queries", "main"),
    "weekly-text": ("text_pipeline.weekly_text_features", "main"),
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in STEPS:
        print(__doc__)
        sys.exit(2)
    import importlib
    module, func = STEPS[sys.argv[1]]
    getattr(importlib.import_module(module), func)(sys.argv[2:])
