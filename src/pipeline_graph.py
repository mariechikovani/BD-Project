"""The project's task graph, shared by the local runner (src/run_pipeline.py) and the
Airflow DAG (airflow/dags/bd_project_pipeline.py), so both run the same steps in the
same order.

Each task is a command run from the repository root, the tasks it needs first, and a
stage:
- collect: downloads from public sources (needs the internet, no keys);
- score:   runs the FinBERT and Twitter-RoBERTa models (GPU or Apple MPS, batched);
- build:   local processing of files that are already there (minutes on a laptop).

Data moves between tasks as files on disk (CSV for small tables, Parquet for large
ones); MongoDB and PostgreSQL are loaded from those files at the end, but nothing reads
back from a ZIP handover.
"""
from dataclasses import dataclass, field

PY = "python"


@dataclass(frozen=True)
class Task:
    name: str
    command: str
    needs: tuple = field(default_factory=tuple)
    stage: str = "build"


def text(step, *args):
    return " ".join([PY, "src/run_text_pipeline.py", step, *args])


TASKS = [
    # Collection
    Task("collect_crypto", f"{PY} src/collect_crypto_data.py", stage="collect"),
    Task("collect_equity", f"{PY} src/collect_financial_data.py", stage="collect"),
    Task("collect_hourly_prices", text("hourly-prices"), stage="collect"),
    Task("collect_reddit", text("reddit"), stage="collect"),
    Task("collect_telegram", text("telegram"), stage="collect"),
    Task("collect_fear_greed", text("sentiment-v2-fng"), stage="collect"),
    Task("collect_wikipedia", f"{PY} src/collect_wikipedia_pageviews.py", stage="collect"),
    Task("collect_derivatives", f"{PY} src/collect_derivatives_data.py", stage="collect"),
    # Cleaning and targets
    Task("clean_crypto", f"{PY} src/clean_crypto_data.py", ("collect_crypto",)),
    Task("clean_equity", f"{PY} src/clean_financial_data.py", ("collect_equity",)),
    Task("equity_features", f"{PY} src/financial_features.py", ("clean_equity",)),
    Task("crypto_targets", f"{PY} src/create_crypto_targets.py", ("clean_crypto",)),
    Task("crypto_period_targets", f"{PY} src/create_crypto_period_targets.py", ("clean_crypto",)),
    Task("equity_period_features", f"{PY} src/weekly_financial_features.py",
         ("equity_features", "crypto_period_targets")),
    Task("volatility_targets", f"{PY} src/create_volatility_targets.py",
         ("collect_hourly_prices", "crypto_period_targets")),
    Task("derivatives_features", f"{PY} src/derivatives_features.py",
         ("collect_derivatives", "crypto_period_targets")),
    # Text scoring (one batched model run per source)
    Task("score_news", text("sentiment-v2", "news"), stage="score"),
    Task("score_social", text("sentiment-v2", "social"), stage="score"),
    Task("score_telegram", text("sentiment-v2", "telegram"), ("collect_telegram",), stage="score"),
    Task("score_reddit", text("sentiment-v2", "reddit"), ("collect_reddit",), stage="score"),
    Task("whale_hourly", text("whale-hourly"), ("collect_telegram",)),
    Task("sentiment_hourly", text("sentiment-v2-hourly"),
         ("score_news", "score_social", "score_telegram", "score_reddit")),
    Task("sentiment_daily", text("sentiment-v2-daily"), ("sentiment_hourly",)),
    Task("sentiment_periods", text("sentiment-v2-periods"),
         ("sentiment_hourly", "whale_hourly", "collect_fear_greed", "crypto_period_targets")),
    Task("parquet_lake", text("parquet-lake"), ("sentiment_hourly",)),
    Task("coverage_calendar", text("coverage-calendar"), ("sentiment_hourly",)),
    Task("mongo_load", text("sentiment-v2-mongo", "load"), ("sentiment_hourly", "whale_hourly")),
    # Integration and evaluation
    Task("final_datasets", f"{PY} src/build_final_datasets.py",
         ("crypto_targets", "volatility_targets", "equity_features", "equity_period_features",
          "sentiment_periods", "collect_wikipedia", "derivatives_features")),
    Task("final_evaluation", f"{PY} src/final_evaluation.py", ("final_datasets",)),
    Task("event_windows", f"{PY} src/intraday_event_windows.py", ("sentiment_hourly",)),
]

BY_NAME = {t.name: t for t in TASKS}


def order(tasks=TASKS):
    """Topological order; raises on an unknown dependency or a cycle."""
    names = {t.name for t in tasks}
    done, out = set(), []
    pending = list(tasks)
    while pending:
        ready = [t for t in pending if all(n in done or n not in names for n in t.needs)]
        if not ready:
            raise ValueError(f"cycle among {[t.name for t in pending]}")
        for t in ready:
            out.append(t)
            done.add(t.name)
            pending.remove(t)
    for t in tasks:
        for n in t.needs:
            if n not in BY_NAME:
                raise ValueError(f"{t.name} needs unknown task {n}")
    return out


def downstream(start):
    """The tasks that depend, directly or not, on any task in start (start included)."""
    keep = set(start)
    changed = True
    while changed:
        changed = False
        for t in TASKS:
            if t.name not in keep and keep.intersection(t.needs):
                keep.add(t.name)
                changed = True
    return keep
