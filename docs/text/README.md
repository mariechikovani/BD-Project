# News and social-media text pipeline

Owner: Jade (News, Social Media and Sentiment Lead). Processing version
`text-pipeline-1.1.0`, 2026-10-31.

> **Sentiment annotations were generated automatically and were not
> independently validated against human labels for the midterm. Pipeline
> checks establish processing consistency, not semantic accuracy. Any
> financial findings using these annotations are exploratory.**

## Status

| Component | Status |
|---|---|
| Source manifests, checksums, archive versions | Done; both original archives match recorded checksums |
| Standardised documents 2023–2024 (64,007) and separate 2025 store (34,587) | Done; rebuild is deterministic |
| Cleaning and quality flags | Done; unit-tested |
| Screening v1 reproduction | Byte-identical to the 2026-10-18 run |
| Relevance routing v2.1 (all 62,508 development posts) | Done; review routing, **not** final relevance labels |
| Trump cross-check vs trumpstruth.org (2023–2024) | Done |
| Trump 2025: CNN-hosted copy merged by ID | Done (+1,201 posts); 2025 coverage still not shown complete |
| Expanded news: Ars Technica sitemap collection 2023–2025 | Done (1,788 pages; 0 unresolved failures) |
| Guardian collection | Code ready; **not collected** (needs Jade's free key, `guardian_setup.md`) |
| Company-news sentiment (headline classifier) | Applied; not validated |
| Social overall-text polarity (VADER) | Applied to 196 cue posts; not target-specific; not validated |
| MongoDB load, reconciliation (31 checks), dump/restore test | Done; all passed |
| Daily exports + export validation (18 checks + 1 information line) | Done; column names provisional pending teammate B |
| Human review | Calibration round ready; **paused** for the midterm |
| Events (one statement → many documents) | Schema only; none defined |
| Financial join | Not done; no agreed PostgreSQL schema |

## Pipeline

```mermaid
flowchart LR
  A[Musk CSV / Trump JSON<br/>original archives] --> M[manifest]
  V[CNN Trump copy<br/>2025 only] --> M
  N[News pilot 177 rows] --> M
  S[Ars sitemaps<br/>12,071 URLs] --> P[pre-selection<br/>+ random audit] --> F[1,788 pages<br/>fetched]
  M --> D[standardised documents<br/>clean + flags]
  F --> D
  T[trumpstruth.org RSS] --> X[cross-check<br/>+ context versions]
  X --> D
  D --> R1[screen v1] & R2[routing v2.1] & E[news eligibility]
  D --> SM[headline classifier / VADER]
  R1 & R2 & E & SM --> DB[(MongoDB<br/>bd_text_pipeline)]
  DB --> CK[reconciliation<br/>+ restore test]
  D --> EX[daily exports<br/>+ validation]
```

## Collection and coverage (actual counts)

### Social media (development 2023-01-01 to 2024-12-31 UTC)

| Source | Archive records | 2023 | 2024 | 2025 (separate) | Notes |
|---|---|---|---|---|---|
| Musk, X (cmj/elontweets) | 108,634 (108,551 unique IDs) | 13,141 | 28,875 | 27,893 | 83 repeated IDs, all 2026; no media or quote fields |
| Trump, Truth Social (stiles archive) | 29,469 | 9,905 | 10,587 | 5,028 + 1,201 from the CNN copy = 6,229 | Observed zero-record interval Nov 2025–Mar 2026 in the original file |

"Archive records" are what each third-party archive holds, not a verified
complete account history.

**Trump cross-check (trumpstruth.org, 105 requests, 0 failed).**
- All 20,492 of our 2023–2024 posts are present, with publication times within 1 s.
- trumpstruth.org lists 179 posts we lack: 171 that *it marks* "removed" (not
  verified by us) and 8 blank-text posts it doesn't mark removed. Those 8 are
  confirmed omissions in the checked period.
- For 4,893 posts, trumpstruth.org also carries quoted or reposted text that
  our archive lacks. It is stored separately and never attributed to Trump.

Both sources collect from Truth Social through apparently separate pipelines
(different media storage, encoding and quote handling). Their agreement is
therefore not independent proof of completeness. The lower Nov–Dec 2024 totals
appear in both, and their cause remains uncertain.

### News

| Population | Unit | 2023–2024 | 2025 (separate) |
|---|---|---|---|
| Pilot (Guardian 80 + Ars 96 articles) | article–company observations | 177 (176 articles) | – |
| Ars Technica systematic collection | sitemap URLs discovered | 8,368 | 3,703 |
| | pages fetched (pre-selected 1,608 + random audit 180) | 1,323 | 465 |
| | eligible unique articles | **792** (693 company, 96 crypto, 3 both) | 465 fetched / 272 eligible |
| | article–company observations | **703** (AAPL 403, MSFT 237, NVDA 63) | 242 |
| | of which also in the pilot | 93 articles | – |
| | republished partner stories among eligible | 72 (FT 47, WIRED 23, Inside Climate News 2) | – |

**Definition.** The Ars population is the *sitemap-discovered Ars Technica
article URLs that passed the documented URL pre-selection and headline
eligibility rules*. It is not all Ars reporting.

**Selection rules.** URL pre-selection uses company names plus product words
(iPhone, Windows, GeForce…) and explicit crypto terms. Eligibility requires
the company name in the headline (company news), or an explicit crypto term in
the headline or standfirst (crypto news).

**Misses.**
- Pre-selection caught 93 of the 95 pilot Ars articles. The 2 misses had
  company names in the headline but not in the URL slug.
- A seeded random audit (seed 20261031; 60 non-selected URLs per year from
  10,463) found 0 eligible articles. That gives exact 95% upper bounds of
  about 218 (2023), 209 (2024) and 197 (2025) missed articles. Misses are
  therefore possible but not observed.

**Partner stories.** Publisher, original publisher (`republished_from`) and
syndication status are separate fields. Event links between articles covering
the same story are not yet built.

## Annotations and features

| Records | Count |
|---|---|
| Development social posts screened (v1, v2.1) | 62,508 |
| Posts with any crypto cue (routed to review) | 196 |
| Posts with explicit crypto wording in own text | 44 |
| Social posts with VADER overall-text polarity | 196 (features use the 44 explicit posts: 36 own/comment text, 8 pure reposts kept separate) |
| Company-news observations with classifier sentiment | 880 (177 pilot + 703 systematic) |
| Records independently human-labelled | **0** |

Classifier labels on the 703 systematic observations: negative 281, neutral
324, positive 54, unclear 44. Methods, input formats and label mappings are in
`sentiment_method.md`.

Daily exports are in `data/processed/text/text-pipeline-1.1.0/exports/`. The
boundary t is 00:00 UTC, and each row counts text published in [t − 1 day, t).

**The files run through boundary 2025-01-01.** That row covers text from
2024-12-31, but 2025-01-01 is a prediction date in the reserved 2025
evaluation year. Every daily row has a `modelling_period` column, and that
boundary is marked `holdout_2025_exclude_from_development_modelling`. Filter
on `modelling_period == "development"` for development modelling.

- **`daily_news_systematic.csv`, the news handover file.** Systematic Ars collection only, full grid of boundary × target.
  - Coverage status: `articles_observed` / `no_eligible_articles_observed_in_collection`.
  - Classifier counts with their denominator, plus not-processed counts.
  - Training overlap at pair level (`n_pair_in_classifier_training`) and headline level.
  - Exploratory timestamp basis and leakage status.
- **`daily_news_pilot.csv`:** the pilot sample only (not a population), including the pilot's AI/bulk-approved labels.
- **`company_news_observations_systematic.csv`:** all 945 systematic article–company observations (703 for 2023–24 with model labels; 242 for 2025 without sentiment). Each row has:
  - provenance: URL, post ID, publisher and original publisher, syndication status, publication/modification/retrieval times and HTML checksum;
  - the model label, method, model checksum and input hash;
  - `pair_in_classifier_training` / `headline_in_classifier_training`, and the pilot item ID and label where the pair overlaps.
- **`daily_social_crypto_features.csv`:** per actor.
  - Archive coverage status, explicit-crypto posts split into actor's own/comment text and **pure reposts**, ambiguous targets, government-DOGE and unresolved routes.
  - VADER polarity counts, shares and denominators, **separately** for `own_text_*` and `reposted_text_*`.
  - `reposted_text_*` describes another account's words. It is not the actor's own sentiment.
- **Also:** `social_crypto_polarity_records.csv` (with `text_attribution`), `company_news_observations.csv` (pilot), `daily_social_crypto_routing.csv`, `text_documents.csv` (not in Git).
- **`export_validation.json`:** 18 aggregation, timing and overlap checks plus 1 information line, including the 93-pair regression check.

Missing collection and failed or unannotated records are counted separately
and never become zero or neutral sentiment.

## MongoDB (`bd_text_pipeline`, local, 127.0.0.1 only)

| Collection | Records | What one record is |
|---|---|---|
| documents | 64,007 | One 2023–2024 source document (62,508 posts + 176 pilot + 1,323 Ars pages) |
| documents_holdout_2025 | 34,587 | One 2025 document (27,893 + 6,229 posts + 465 Ars pages) |
| document_targets | 1,252 | One document → company/topic link (incl. 2025 Ars links) |
| annotations | 190,832 | One decision by one method version (see below) |
| news_metadata_observations | 176 | One current-page metadata fetch |
| source_manifests | 3 | One input file version |
| ingestion_runs | 5 | One load run |
| events | 0 | – |

Annotations are many per document: v1 screen 62,508; routing v2.0 62,508 (history) and v2.1 62,508;
pilot AI drafts and bulk acceptances 354; news eligibility 1,788; model sentiment/polarity 1,076;
superseded exploratory runs 90. So the annotation count is not a number of posts.
The 158,647 "unchanged" records reported at an earlier checkpoint were the sum
of records across all collections in a repeat load, not unique posts.

Validation run on 2026-10-31: 31/31 reconciliation checks, 18/18 export checks (plus 1 information line),
dump → restore into `bd_text_pipeline_restore_test` identical for all 8
collections, 47/47 unit tests. These show the pipeline is internally
consistent. They don't verify external source accuracy or sentiment accuracy.

### Starting MongoDB

Homebrew refused to start the service with:
`Refusing to load formula mongodb/brew/mongodb-community@8.0 from untrusted tap mongodb/brew`.

That check guards against loading *formula code* (Ruby scripts) from a
third-party tap, and `brew services` needs that code. Starting the
already-installed binary directly runs no formula code. It skips the
service-management layer, but it does **not** resolve or bypass the trust
decision itself: nothing was marked trusted.

The binary was installed from that tap on 2026-03-25. macOS reports it is
signed by "Developer ID Application: MongoDB, Inc. (4XWMY46275)". Whether to
trust the tap is your decision (`brew trust mongodb/brew`).

Start the server only if none is running:

```bash
pgrep -lf "mongod --config" || mongod --config /opt/homebrew/etc/mongod.conf --fork
```

## Reproduce

### 1. Environment

```bash
conda create -n bd-sentiment python=3.12 -y
```
```bash
conda activate bd-sentiment
```
```bash
python -m pip install -r docs/text/requirements-text.txt
```

MongoDB 8.0.20 and the Database Tools 100.14.1 must be installed locally (see
"Starting MongoDB" above).

### 2. Inputs that are not in Git (obtain them, then check checksums)

| File (place at) | Where to get it | SHA-256 that must match |
|---|---|---|
| `data/raw/social/elonmusk-all-tweets.csv` | Jade's original download (copy also in Jade's `~/Downloads`); originally from github.com/cmj/elontweets | `2742866d843ff8417ad150a88c948d07786c43878d77a70d224945611cc6d567` |
| `data/raw/social/truth_archive.json` | Jade's original download (copy also in Jade's `~/Downloads`); originally from github.com/stiles/trump-truth-social-archive | `97a45b0f6756729279a189e0eb606368b0e9c0beb20a5a52868241cf4f6555e3` |
| `data/raw/social/versions/20261031T105138Z_trump_cnn_feed/truth_archive.json` | Jade's copy, or re-download from `ix.cnn.io` (a re-download is a **new version**) | `fec4e62ae51f34fed3857c268157354f71ec44e78e13d27ad2c06e9eeb9f1e26` (see `provenance.json`) |
| `sentiment_pilot/artifacts/sentiment_baseline.joblib` | Jade's local copy only (git-ignored) | `c774d9b7082ce06e3e4611065296edb39e740df7d68e96b5e705bd0ca34892f3` |

Check them all:

```bash
shasum -a 256 data/raw/social/elonmusk-all-tweets.csv data/raw/social/truth_archive.json sentiment_pilot/artifacts/sentiment_baseline.joblib
```

Downloading the archives again from upstream today gives **different files**.
The current GitHub/S3 Trump copy has 29,409 records, not 29,469. Treat any
re-download as a new archive version, not as the original. Upstream copies
are not the same model or data, so in particular:
- `Sentiment_GitHub_Starter.zip` contains a **different** model file
  (`ebe1db0a…`). It is the wrong model.
- `artifacts_masked/sentiment_baseline.joblib` (`dd300e74…`) is the masked
  experiment, not the baseline.

`python src/run_text_pipeline.py sentiment` refuses to run unless the model
checksum, training-data checksum (`1079b76d…`, the committed
`approved_labels.csv`), text format and label set all match.
Retraining with `train.py` is **not** a substitute: it may not reproduce the
same file, and the check would then reject it.

Article HTML (`data/raw/news/…`), Trump cross-check responses
(`data/raw/crosscheck/…`) and processed `.jsonl` files are also not in Git.
Rebuild them with the commands below. A fresh fetch gives today's pages, so
counts and timestamps may differ from the 2026-10-31 run.

### 3. Run the pipeline (from `BD-Project`)

```bash
python src/run_text_pipeline.py manifest
python src/run_text_pipeline.py ars sitemaps
python src/run_text_pipeline.py ars select
python src/run_text_pipeline.py ars pages
python src/run_text_pipeline.py ars build
python src/run_text_pipeline.py trumpstruth fetch
python src/run_text_pipeline.py trumpstruth compare
python src/run_text_pipeline.py documents --replace
python src/run_text_pipeline.py screen-v1
python src/run_text_pipeline.py relevance-v2
python src/run_text_pipeline.py sentiment
python src/run_text_pipeline.py exports
python src/run_text_pipeline.py mongo-load
python src/run_text_pipeline.py mongo-verify
python src/run_text_pipeline.py mongo-backup --replace-test-db
python -m pytest tests -q
```

`ars pages`, `trumpstruth fetch` and `news-meta` make network requests and
create new dated raw folders. `ars pages` is resumable: rerunning it fetches
only pages that haven't succeeded yet. The step that writes
`data/processed/text/news_metadata/20261031T104755Z/` (`news-meta`) needs to
run only for a fresh metadata observation; the documents step reads that
fixed run (`NEWS_METADATA_RUN` in `config.py`).

### 4. Restore the MongoDB export instead of rebuilding

Backups are in `data/backups/mongodb/<stamp>/bd_text_pipeline.archive.gz`
(local, not in Git; checksum in `restore_test.json` next to it). The latest
tested backup is `20261031T160526Z`. Restore it into a database name that
**does not exist yet**:

```bash
mongorestore --uri=mongodb://127.0.0.1:27017 --archive=data/backups/mongodb/20261031T160526Z/bd_text_pipeline.archive.gz --gzip --nsFrom='bd_text_pipeline.*' --nsTo='bd_text_pipeline.*'
```

To check the restored database, set `MONGODB_DB` to its name and run:

```bash
python src/run_text_pipeline.py mongo-verify
```

Never restore over an existing database.

See also: `sentiment_method.md`, `review_design.md` (paused),
`source_assessment.md`, `guardian_setup.md`, `data_dictionary.csv`,
`decision_log.md`, `report_section_draft.md`.
