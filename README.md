# BD-Project

## Weekly and bi-weekly evaluation

Run from the repository root, in this order:

```bash
python src/create_crypto_period_targets.py
python src/weekly_financial_features.py
python src/run_text_pipeline.py weekly-text
python src/evaluate_periods.py
```

The last step compares daily, weekly and bi-weekly data and writes its tables and charts to `data/processed/evaluation/`. It needs `pandas`, `scipy`, `statsmodels` and `matplotlib`.

## Final pipeline: volatility targets, weekly and bi-weekly features, purged evaluation

Everything after scoring runs locally in about a minute:

```bash
python src/run_pipeline.py --list        # the task graph
python src/run_pipeline.py               # every local build step, in dependency order
python -m pytest tests
```

The same graph (`src/pipeline_graph.py`) is the Airflow DAG in `airflow/dags/bd_project_pipeline.py`.
`python src/run_pipeline.py --stages collect score build` also downloads and scores; the downloads are
free public files (Binance archive, Yahoo Finance, alternative.me, Wikimedia), no keys needed.

| Step | Script | Output |
|---|---|---|
| Volatility and tail-move targets (daily, weekly, bi-weekly) | `src/create_volatility_targets.py` | `data/processed/crypto/crypto_{daily,weekly,biweekly}_volatility_targets.csv` |
| Binance perpetual futures: funding rate, open interest, long/short and taker ratios | `src/collect_derivatives_data.py`, `src/derivatives_features.py` | `data/processed/derivatives/` |
| Sentiment v2, Fear & Greed and Whale Alert per week and bi-week | `run_text_pipeline.py sentiment-v2-periods` | `data/processed/text/sentiment-v2/sentiment_{weekly,biweekly}.csv` |
| Final datasets (DuckDB ASOF JOIN, sentiment v2 only) | `src/build_final_datasets.py` | `data/integrated/final_{daily,weekly,biweekly}_dataset.csv` (+ `.parquet`) |
| Purged walk-forward evaluation and 2025 holdout | `src/final_evaluation.py`, `src/purged_cv.py` | `data/processed/evaluation/final/` |
| Intraday event windows (5 min to 24 h) around SEC, Kraken, Musk and Trump posts | `src/intraday_event_windows.py` | `data/processed/evaluation/final/event_windows_*.csv` |
| Text coverage calendar | `run_text_pipeline.py coverage-calendar` | `data/processed/text/sentiment-v2/charts/coverage_calendar.png`, `coverage_gaps.csv` |
| Partitioned Parquet lake of scored texts | `run_text_pipeline.py parquet-lake` | `data/lake/` (not in Git) |
| Human validation (Cohen's and Fleiss' kappa) | `run_text_pipeline.py sentiment-v2-agreement` | `data/review/sentiment_v2_check/agreement_*` |

Rules shared by every step:
- Boundaries are 00:00 UTC; weekly and bi-weekly boundaries are Mondays (from 9 and 16 January 2023).
  Row t only uses data stamped before t: texts in [t − L, t), equity sessions available by t,
  futures snapshots before t, and the Fear & Greed value of day D from D + 1.
- `period` is `development` when the target ends by 1 January 2025, `holdout_2025` from 2025 on,
  and `crosses_into_2025` otherwise; those rows are in neither sample.
- All text features are sentiment v2 (FinBERT and Twitter-RoBERTa, scored in batches on the GPU),
  so every channel's tone is on the same scale. The Phi-3.5, TF-IDF pilot and VADER labels from the
  midterm are not used in the final datasets.
- Overlapping targets (7-day returns on daily rows) are validated with purged walk-forward splits:
  training rows whose target window reaches into the test block are dropped, plus an embargo.

Human validation: `python src/run_text_pipeline.py sentiment-v2-agreement --prepare R1 R2 R3 R4` makes one
copy of the 100-item workbook per rater in `data/review/sentiment_v2_check/labels/`; after each rater
fills `Your label`, the same command without `--prepare` reports the kappas.
Result (four raters, 100 news and official items, December 2026): raters agree with each other
(Fleiss' kappa 0.87, pairwise Cohen's kappa 0.81 to 0.95). The model agrees less with the majority
label (91 items with a majority: Cohen's kappa 0.28, accuracy 53%; Spearman 0.54 for the continuous
score). Most misses are texts the raters call neutral that the model scores as positive or negative.
Other label cuts do not change this (`agreement_cuts.csv`), so the ±0.2 cut is kept. The workbooks
hold post text and stay local; the result files are committed.
