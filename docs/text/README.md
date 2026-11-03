# Text & sentiment pipeline (Jade)

Turns public text about crypto (news, regulator/exchange/developer announcements,
Musk and Trump posts) into cleaned, traceable records with relevance, targets and
automated sentiment. Results are stored in MongoDB and exported as daily features
to join with the crypto/financial data (00:00 UTC daily boundary).

> Sentiment labels are **automated** (a local model and earlier classifiers) and
> **not validated against human labels**. Pipeline checks show processing
> consistency, not accuracy. Findings using them are exploratory associations.

## 1. Setup (once)

```bash
conda create -n bd-sentiment python=3.12 -y
conda activate bd-sentiment
python -m pip install -r docs/text/requirements-text.txt
```

MongoDB 8 must run locally (`mongod --config /opt/homebrew/etc/mongod.conf --fork`).
The local model (Phi-3.5-mini, MIT licence, about 2.2 GB) downloads automatically
on first use. The pilot model file `sentiment_pilot/artifacts/sentiment_baseline.joblib`
(SHA-256 `c774d9b7…`) is not in Git; get it from the team drive.

## 2. Inputs: the starting point (`data/input/`)

| File | What it holds | Rows |
|---|---|---|
| `social_musk_x_2023_2025.csv` | Elon Musk X posts (third-party archive cmj/elontweets) | 69,909 |
| `social_trump_truthsocial_2023_2025.csv` | Donald Trump Truth Social posts (stiles archive) | 25,520 |
| `social_trump_truthsocial_cnn_copy_2025.csv` | Newer copy, used only to fill 2025 | 6,229 |
| `social_trump_trumpstruth_crosscheck_2023_2024.csv` | trumpstruth.org copies (coverage check; quoted text kept apart) | 20,720 |
| `news_newsbtc_2023_2024.csv`, `news_newsbtc_2025.csv` | NewsBTC articles: headline and excerpt (all API pages) | 14,918 + 13,865 |
| `news_ars_technica_2023_2025.csv` | Ars Technica company and crypto articles (sitemap census) | 1,788 |
| `news_pilot_page_metadata.csv` | Publication metadata for the 176 pilot headlines | 176 |
| `official_documents_2023_2025.csv` | SEC, CFTC, Kraken, Ethereum Foundation, Vitalik Buterin, Bitcoin Core | 2,820 |
| `input_manifest.csv` | Rows, SHA-256 and origin of every input file | – |
| `sentiment_pilot/data/approved_labels.csv` | 177 company-headline pilot labels: the team hand-labelled a sample first, then AI drafts for all 177 were approved by Jade (see `sentiment_pilot/README.md`) | 177 |

Check the inputs are unchanged: `python src/run_text_pipeline.py inputs check`.
Raw downloads (archives and pages) are not in Git; `collect_expansion.py`,
`news_ars.py`, `news_metadata.py` and `crosscheck_trumpstruth.py` show how they
were collected. The repository is private; the CSVs contain third-party text for
research use.

## 3. Run (from the BD-Project folder)

```bash
python src/run_text_pipeline.py manifest
python src/run_text_pipeline.py documents --replace
python src/run_text_pipeline.py relevance-v2
python src/run_text_pipeline.py sentiment
python src/run_text_pipeline.py exports
python src/run_text_pipeline.py expansion-docs
python src/run_text_pipeline.py llm-local run --priority-max 1
python src/run_text_pipeline.py llm-local write
python src/run_text_pipeline.py expansion-out exports
python src/run_text_pipeline.py expansion-out social
python src/run_text_pipeline.py mongo-load
python src/run_text_pipeline.py mongo-verify
python src/run_text_pipeline.py expansion-out mongo-load
python src/run_text_pipeline.py expansion-out mongo-verify
python src/run_text_pipeline.py handover-export
python src/run_text_pipeline.py mongo-queries
python -m pytest tests -q
```

`llm-local run` takes hours and is resumable: a cached label is never recomputed.
Without `--priority-max 1` it also labels the 9,026 price-commentary pairs (about
6–8 h on an 8 GB Mac; keep the Mac awake).

## 4. Outputs

- **MongoDB** database `bd_text_pipeline` at `mongodb://127.0.0.1:27017`:
  - `documents` / `documents_holdout_2025`: posts and the news pilot.
  - `expansion_documents` / `expansion_documents_holdout_2025`: NewsBTC and official sources.
  - `document_targets`, `annotations` (all labels, with method and version), `news_metadata_observations`, `source_manifests`, `ingestion_runs`.
- **Daily features:**
  - `data/processed/text/text-expansion-1.0/exports/daily_text_features_expansion.csv`: news and official, by channel × actor type × target.
  - `data/processed/text/text-pipeline-1.1.0/exports/daily_social_crypto_features.csv`: Musk/Trump.
  - `data/processed/text/text-pipeline-1.1.0/exports/daily_news_systematic.csv`: company news (context only).
- **Handover for the integration teammate:** `data/output/handover/sentiment_handover.zip` (CSV tables + data dictionary; in Git, about 5 MB).
- **Human validation files (paused):** `data/review/`.

**Daily rule:** boundary t counts text published in [t − 1 day, t). From
2025-01-01, `modelling_period = holdout_2025_exclude_from_development_modelling`
marks the reserved test year. Date-only sources (CFTC, Ethereum Foundation,
Vitalik, Bitcoin Core) have no boundary. Missing or unprocessed text is never
counted as neutral; see `n_not_processed` and `coverage_status`.

## 5. MongoDB: open, back up, share

- **Look at it:** open MongoDB Compass, connect to `mongodb://127.0.0.1:27017`, and open `bd_text_pipeline`.
- **Example queries:** `docs/text/mongodb_queries.js` holds 7 read-only queries with their expected results (collection counts, labels by target, current labels, one day's sources, one document's label, a week of daily BTC tone, duplicate check). Run them with `mongosh mongodb://127.0.0.1:27017/bd_text_pipeline docs/text/mongodb_queries.js`, paste them into the Compass shell, or run `python src/run_text_pipeline.py mongo-queries` (results saved to `data/processed/text/mongo_query_results.json`).
- **Why the database file is not in Git:** the backup is 92 MB, close to GitHub's 100 MB file limit, and every rebuild would add another copy to the history. It is on the team drive instead; everything it holds is also in the handover ZIP on `main`.
- **Back up the whole database:**
  ```bash
  mongodump --db=bd_text_pipeline --archive=bd_text_pipeline.archive.gz --gzip
  ```
- **Restore into a new database name** (never over an existing one):
  ```bash
  mongorestore --archive=bd_text_pipeline.archive.gz --gzip --nsFrom='bd_text_pipeline.*' --nsTo='bd_text_copy.*'
  ```

## 6. Handover to the integration teammate

Everything needed for PostgreSQL is on `main`:
- **CSV tables:** `data/output/handover/sentiment_handover.zip` (about 5 MB, SHA-256 `fdfa0ab5…`). Pull `main` and unzip it; no Python or MongoDB needed. Row counts are in `data/output/handover/counts.json`. To rebuild it after pipeline changes, run `python src/run_text_pipeline.py handover-export` and commit the new ZIP. Contents:
  - `text_daily_features.csv`: the main daily signal for news and official sources, by target.
  - `text_daily_social.csv`: Musk/Trump daily counts.
  - `text_documents.csv`, `text_document_targets.csv`, `text_sentiment_annotations.csv`: record-level detail.
  - `data_dictionary.csv`.
- **Optional, via the team drive:** the MongoDB backup (section 5; 92 MB), only if she wants to browse the full database.

**Join keys:**
- `boundary_utc` matches the daily prediction date (00:00 UTC);
- `target` is `BTC`, `ETH` or `crypto_general`;
- `document_id` links the record-level tables.

Use only `modelling_period = development` rows for 2023–24 modelling. 2025 rows are the reserved holdout.

## 7. Key facts and limits

- **2023–24 eligible text:**
  - BTC news on 699 of 730 days; ETH news on 664.
  - 7,026 document–target labels (positive 2,947, neutral 2,141, negative 1,864, unclear 74).
  - Musk/Trump: 44 explicit crypto posts.
- **Not done:**
  - human validation (225-item sample ready);
  - labels for price commentary (9,026 pairs, marked `not_processed`);
  - 2025 labels (method to be frozen first);
  - the Guardian (needs an API key).
- **Biases to keep in mind:**
  - one news outlet dominates;
  - announcements lean positive and enforcement releases lean negative;
  - publication times come from current pages, so historical wording is unverified.
- **Associations only;** no causal or trading claims.
