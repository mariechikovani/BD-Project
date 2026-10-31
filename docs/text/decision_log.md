# Decision log: text pipeline

Three kinds of entry are kept apart:
**Agreed earlier** (project rules before this work), **Approved by Jade**
(explicit approval, with date) and **Recommendation – pending** (not in effect).

## Agreed earlier

| # | Rule |
|---|---|
| A1 | Study period 2023–2025; development 2023-01-01 to 2024-12-31; 2025 reserved for final evaluation. 2025 outcomes are never used to choose sources, keywords, methods or thresholds. |
| A2 | Daily prediction boundary 00:00 UTC; text for boundary t must be in [t − 1 day, t); a record exactly at t belongs to the next boundary. |
| A3 | Crypto targets (1, 7, 30 days) are outcomes only and are not changed by this component. |
| A4 | Raw archives are preserved unchanged and not committed; third-party archives are not presented as complete or first-party. |
| A5 | The 177 news labels are AI-generated and bulk-approved, not independent human ground truth. |
| A6 | Engagement counts reflect archive collection time and are not historical predictors. |
| A7 | Keyword screening v1 (`src/screen_social_posts.py`, seed 42) is the baseline; it identifies review candidates, not relevance. |

## Approved by Jade (2026-10-31)

| # | Decision |
|---|---|
| J1 | Work continues on branch `sentiment-news-social`. |
| J2 | Use the existing local MongoDB, kept on 127.0.0.1; install only needed packages into `bd-sentiment`. |
| J3 | Date-only records stay in storage but are excluded from timestamp-dependent features. No midnight, timezone or D+1/D+2 rule is applied. Any delayed-inclusion rule would be a separately approved sensitivity analysis. |
| J4 | Retrieve publication metadata for the 176 pilot articles. Keep the pilot headline/date; store page metadata separately with retrieval time; record historical-version uncertainty. |
| J5 | Free research and small feasibility collections are allowed. Substantial collection and adoption of any new publisher, actor, platform or official-source category need approval. |
| J6 | 2025 may be collected and stored separately. |
| J7 | Do not rerun the sentiment training scripts until the output-directory fix is approved. |

## Approved by Jade (2026-10-31, second checkpoint)

| # | Decision |
|---|---|
| J8 | Store page publication times for all 176 pilot articles, with provenance (`publication_time_source`, `historical_wording_verified = false`). The 175 date-consistent articles may appear in an **exploratory** daily-news export, kept identifiable and never described as free from historical-information leakage. The mismatched article keeps both dates and stays excluded from timing features. |
| J9 | DOGE/relevance screening v2 is a **review-routing tool**, not final relevance labels. Handle-only mentions are neither treated as definitely government-related nor excluded. v1 is kept. |
| J10 | Adopt the CNN-hosted Trump feed as a separately versioned **2025-only** input, merged by post ID without double-counting; changed texts kept as variants; selection rule recorded. Nov 2025–Mar 2026 in the old file is an observed zero-record interval, confirmed as an omission only where another credible source supplies the posts. |
| J11 | Systematic 2023–2024 trumpstruth.org cross-check, at a reasonable request rate. |
| J12 | Continue the larger news collection, kept separate from the pilot. Jade is willing to create a Guardian developer key (setup in `guardian_setup.md`). |
| J13 | Apply the sentiment-pilot fix (separate output folders, matching preprocessing, recorded experiment type) without retraining or touching saved results. |
| J14 | Do not change Homebrew trust settings; do not start a second `mongod`. |
| J15 | Goal: an expanded systematic news dataset and social sentiment evaluated against independent double human ratings. The labelling workload needs approval before the review files are generated. |

## Approved by Jade (2026-10-31, third checkpoint)

| # | Decision |
|---|---|
| J16 | AI/model-generated sentiment may be used for the midterm; independent human validation is deferred to later work. The calibration and review files are kept, and the human-labelling workflow is paused. |
| J17 | No paid API and no model downloads for the midterm. Company news: the existing headline classifier. Social posts: VADER as **overall-text polarity** only, never described as target-specific or as BTC/ETH sentiment. |
| J18 | Required report statement: "Sentiment annotations were generated automatically and were not independently validated against human labels for the midterm. Pipeline checks establish processing consistency, not semantic accuracy. Any financial findings using these annotations are exploratory." |

## Implementation choices made under those approvals

| # | Choice | Why |
|---|---|---|
| I1 | `document_id` = `<platform>:<source ID>`; news = `news:<article_id>` | Stable across reruns and archive versions; IDs stay strings. |
| I2 | For duplicate IDs inside an archive, the first row is the document and later rows are kept as `duplicate_rows`. | Nothing is deleted; all 83 cases are outside the study period. |
| I3 | Reply/repost status is a labelled text heuristic. | The archives have no structured reply/repost fields. |
| I4 | 2025 documents go to a separate file and collection (`documents_holdout_2025`); no annotations are created for them. | J6, A1. |
| I5 | Annotations are insert-only; a changed rule needs a new `method_version`. | Keeps annotation history. |
| I6 | MongoDB started by running `mongod` with its existing config instead of `brew services`. | Homebrew asked to trust the `mongodb/brew` tap, which is a security setting left to Jade. |
| I7a | Newer Trump archive copies are stored under `data/raw/social/versions/` and compared; the original remains the processing input. | Not adopted without approval (J5). |

| I8 | Ars Technica is collected through its own sitemaps (all 122 post sitemaps, 12,071 article URLs for 2023–2025), because its WordPress API answered 403 and we don't work around blocks. URL pre-selection uses company/product/crypto words; eligibility needs the company name in the headline (company news) or an explicit crypto term in the headline or description (crypto news). A seeded random audit of 180 non-selected URLs measures misses. | Systematic and reproducible without an account. |
| I9 | Processing version 1.1.0 in a new folder; 1.0.0 outputs are kept. Annotations created by 1.0.0 keep their tag, so the insert-only history in MongoDB stays consistent. | No overwriting. |
| I10 | Truncation is "suspected" (repost ending in "…"); `truncation_confirmed` stays empty unless a source comparison or documentation confirms it. | Language correction (J-request 7). |
| I11 | Provisional sentiment (M0 transfer, M1 VADER) is stored with `review_status = provisional_unvalidated` and exported only in a separately named file. | Not to be used as validated features. |

## Recommendations – pending (not in effect)

| # | Recommendation | Status |
|---|---|---|
| ~~P1~~ | DOGE context split (`doge_context_v2_proposal.csv`): explicit Dogecoin / explicit government wording / `@DOGE`-handle-only / token-only unresolved. | Approved as routing only (J9). |
| ~~P2~~ | CNN-hosted Trump feed for 2025 | Approved (J10). |
| ~~P3~~ | trumpstruth.org cross-check | Approved and run (J11). |
| ~~P4~~ | Sentiment pilot fix | Approved and applied (J13). |
| ~~P5~~ | News page timestamps | Approved as exploratory only (J8). |
| P6 | Provisional export columns. | Awaiting teammate B. |
| P7 | Human-labelling workload (`review_design.md`: calibration first, then weekend or full option) | Paused for the midterm (J16); files kept. |
| P8 | LLM target-specific annotation (`llm_annotate.py`, dry-run only, nothing sent) | Declined for the midterm (J17); future work. |
| P9 | Whether the 8 non-removed posts found only in trumpstruth.org are added to the development data as confirmed omissions. | Awaiting decision. |
