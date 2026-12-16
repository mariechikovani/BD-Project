# Text & sentiment pipeline

Turns crypto news, official announcements and Musk/Trump posts into cleaned
records with automated sentiment labels. Results are stored in MongoDB and
exported as daily features for the 00:00 UTC prediction boundary.

## 1. Setup

```bash
conda create -n bd-sentiment python=3.12 -y
conda activate bd-sentiment
python -m pip install -r docs/text/requirements-text.txt
```

Start MongoDB 8 locally: `mongod --config /opt/homebrew/etc/mongod.conf --fork`.
The local model (Phi-3.5-mini) downloads on first use. Get
`sentiment_pilot/artifacts/sentiment_baseline.joblib` from the team drive.

## 2. Inputs (`data/input/`)

| File | What it holds | Rows |
|---|---|---|
| `social_musk_x_2023_2025.csv` | Elon Musk X posts (archive cmj/elontweets) | 69,909 |
| `social_trump_truthsocial_2023_2025.csv` | Donald Trump Truth Social posts (stiles archive) | 25,520 |
| `social_trump_truthsocial_cnn_copy_2025.csv` | Newer copy, used only for 2025 | 6,229 |
| `social_trump_trumpstruth_crosscheck_2023_2024.csv` | trumpstruth.org copies (coverage check) | 20,720 |
| `news_newsbtc_2023_2024.csv`, `news_newsbtc_2025.csv` | NewsBTC headlines and excerpts | 14,918 + 13,865 |
| `news_ars_technica_2023_2025.csv` | Ars Technica company and crypto articles | 1,788 |
| `news_pilot_page_metadata.csv` | Publication metadata for the pilot headlines | 176 |
| `official_documents_2023_2025.csv` | SEC, CFTC, Kraken, Ethereum Foundation, Vitalik Buterin, Bitcoin Core | 2,820 |
| `input_manifest.csv` | Rows and SHA-256 of every input file | – |
| `sentiment_pilot/data/approved_labels.csv` | Company-headline pilot labels (see `sentiment_pilot/README.md`) | 177 |

Check the inputs are unchanged: `python src/run_text_pipeline.py inputs check`.
Raw downloads are not in Git; the collection scripts are in `src/text_pipeline/`.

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
python src/run_text_pipeline.py weekly-text
python -m pytest tests -q
```

## 4. Outputs

- **MongoDB:** database `bd_text_pipeline` at `mongodb://127.0.0.1:27017`.
- **Daily features:**
  - `data/processed/text/text-expansion-1.0/exports/daily_text_features_expansion.csv` (news and official sources)
  - `data/processed/text/text-pipeline-1.1.0/exports/daily_social_crypto_features.csv` (Musk/Trump)
- **Weekly and bi-weekly features:** `data/processed/text/text-expansion-1.0/exports/weekly_text_features.csv` and `biweekly_text_features.csv`, one row per BTC/ETH and Monday boundary, built by summing the daily counts. Labelled text covers 2023–24; 2025 rows are marked `not_labelled_in_midterm`.
- **Tables for PostgreSQL:** `data/output/handover/sentiment_handover.zip`
- **Human validation sample:** `data/review/`

Boundary t counts text published in [t − 1 day, t). 2025 is the holdout year.
Days with no text are left empty, not counted as neutral.

## Sentiment v2 (hourly)

The fields of every final sentiment file (`data/processed/text/sentiment-v2/`) are defined in the
rows of `docs/text/data_dictionary.csv` whose first column starts with `sentiment-v2/`. The other rows
describe the midterm files and are kept for the midterm handover.

```bash
python src/run_text_pipeline.py telegram collect
python src/run_text_pipeline.py reddit collect
python src/run_text_pipeline.py hourly-prices
python src/run_text_pipeline.py sentiment-v2 news
python src/run_text_pipeline.py sentiment-v2 social
python src/run_text_pipeline.py sentiment-v2 telegram
python src/run_text_pipeline.py sentiment-v2 reddit
python src/run_text_pipeline.py sentiment-v2-validate
python src/run_text_pipeline.py sentiment-v2-public
python src/run_text_pipeline.py sentiment-v2-fng
python src/run_text_pipeline.py sentiment-v2-hourly
python src/run_text_pipeline.py sentiment-v2-daily
python src/run_text_pipeline.py whale-hourly
python src/run_text_pipeline.py sentiment-v2-periods
python src/run_text_pipeline.py coverage-calendar
python src/run_text_pipeline.py parquet-lake
python src/run_text_pipeline.py sentiment-v2-mongo load
python src/run_text_pipeline.py sentiment-v2-mongo queries
python src/run_text_pipeline.py sentiment-v2-effects development
python src/run_text_pipeline.py sentiment-v2-effects holdout
python src/run_text_pipeline.py sentiment-v2-charts
```

Outputs are in `data/processed/text/sentiment-v2/`. `score` is the average of FinBERT and
Twitter-RoBERTa. CryptoBERT was tested and dropped: it rated almost every text as positive and
matched real price moves far less well. Telegram messages that name no coin are left out. Reddit posts from
r/Bitcoin and r/btc count as BTC, r/ethereum and r/ethfinance as ETH; r/CryptoCurrency and r/CryptoMarkets
posts are kept only if they name BTC or ETH.
Whale Alert transfers are counted per hour (not scored), from $50M up, the alert size used since April 2024.
`sentiment-v2-periods` adds the weekly and bi-weekly versions (`sentiment_weekly.csv`, `sentiment_biweekly.csv`):
the same tone and volume per channel over the 7 or 14 days before each Monday boundary, with Whale Alert
totals and the Fear & Greed mean, last value and change. The final datasets that combine these with prices,
equity and futures are described in the root `README.md`.

## 5. MongoDB

- **Open:** MongoDB Compass, connect to `mongodb://127.0.0.1:27017`, database `bd_text_pipeline`.
- **Example queries:** `docs/text/mongodb_queries.js`, or `python src/run_text_pipeline.py mongo-queries`.
- **Backup:** `bd_text_pipeline_v2.archive.gz` (128 MB, too large for Git), attached to the GitHub release
  [`database-backups-v2`](https://github.com/mariechikovani/BD-Project/releases/tag/database-backups-v2). It holds the Part 1
  collections and the sentiment v2 collections (`v2_texts`, `v2_sentiment_hourly`, `v2_sentiment_daily`,
  `v2_hourly_prices`, `v2_whale_alerts`, `v2_whale_hourly`, `v2_fear_greed`, `v2_validation`).
- **Back up:**
  ```bash
  mongodump --db=bd_text_pipeline --archive=bd_text_pipeline_v2.archive.gz --gzip
  ```
- **Restore into a new database name:**
  ```bash
  mongorestore --archive=bd_text_pipeline_v2.archive.gz --gzip --nsFrom='bd_text_pipeline.*' --nsTo='bd_text_copy.*'
  ```

## 6. Join keys

- `boundary_utc` matches the daily prediction date (00:00 UTC);
- `target` is `BTC`, `ETH` or `crypto_general`;
- `document_id` links the record-level tables.

Use only `modelling_period = development` rows for 2023–24 modelling. 2025 rows are the reserved holdout.

## 7. Key numbers (2023–24)

- BTC news on 699 of 730 days; ETH news on 664.
- 7,026 labels: positive 2,947, neutral 2,141, negative 1,864, unclear 74.
- 44 explicit crypto posts by Musk/Trump.
- Not done yet: human validation, labels for 9,026 price-commentary pairs, 2025 labels.
