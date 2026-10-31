# Sentiment method for the midterm

> **Sentiment annotations were generated automatically and were not
> independently validated against human labels for the midterm. Pipeline
> checks establish processing consistency, not semantic accuracy. Any
> financial findings using these annotations are exploratory.**

Decided by Jade on 2026-10-31: no paid API and no model downloads for the
midterm. Independent human validation is future work; the calibration and
review files are kept (`review_design.md`) and the labelling workflow is paused.

## Methods used

| | Company news | Social posts |
|---|---|---|
| Method ID | `headline_classifier` | `vader_overall_polarity` |
| Version | `baseline-2026-10-15` (saved model, read-only, not retrained) | `vaderSentiment-3.3.2\|t0.05` |
| What it measures | Sentiment toward the named company in the headline, as learned from the pilot labels | **Overall tone of the post's text.** Not sentiment toward BTC, ETH or any target |
| Input | `Target company: <Apple\|Microsoft\|Nvidia>. Headline: <headline>`, exactly as in training | The post's archived text, cleaned. For quotes and replies this is the actor's own comment (quoted posts are never included); for a pure repost it is the reposted account's words |
| Labels | positive / negative / neutral / unclear, as predicted | compound ≥ 0.05 → positive; ≤ −0.05 → negative; otherwise neutral; no text → `not_processed_no_text` |
| Applied to | Every company-news article–target link (pilot and systematic collection, kept apart by `population`) | Every development post with a crypto cue (196; relevance v2.1 routes 1–6) |
| Daily features use | Systematic collection, by ticker (`daily_news_systematic.csv`); pilot separately (`daily_news_pilot.csv`) | Posts routed `explicit_crypto_text` only (44): **36 actor's own/comment text** and **8 pure reposts**, counted in separate `own_text_*` and `reposted_text_*` columns. DOGE-government and unresolved routes are counted separately and get no polarity |
| Run-time checks | Model SHA-256 must be `c774d9b7…2f3`; training-input SHA-256 `1079b76d…2e2`; text format, label set and `preprocessing = original` must match, otherwise the step stops. The masked model (`dd300e74…`) and the starter-ZIP model (`ebe1db0a…`) are rejected | Installed vaderSentiment must be 3.3.2 |

## Known limitations

- **Headline classifier.** It was trained on 177 headlines whose labels were
  AI-generated and bulk-approved, not independent human labels. Its
  cross-validated agreement with those labels was about 0.47 accuracy and 0.39
  macro-F1 (most-frequent baseline 0.42 / 0.15). On the pilot itself its
  predictions are in-sample. It agrees with the pilot labels on 177 of 177
  pilot rows, including the 93 systematic article–company pairs that are also
  pilot pairs. That is perfect in-sample agreement; it is not proof of generalisation, and not necessarily proof of memorisation. Those pairs are flagged
  `pair_in_classifier_training`, and 2 more systematic observations whose
  headline was seen with a different company are flagged
  `headline_in_classifier_training`. It cannot read
  sarcasm, negation scope or which company an event favours.
- **Reposts.** A pure repost's polarity describes another account's words.
  It is kept in `reposted_text_*` columns and must not be reported as the
  actor's own sentiment. Repost choice may signal endorsement, but the text
  was not written by the actor.
- **VADER.** It is a general-purpose dictionary of word scores. It doesn't know
  the target, so a post praising Bitcoin while attacking a politician can
  score negative. It reads emojis and capitals but not irony. Its scores must
  not be read as BTC- or ETH-specific sentiment.
- **Relevance** for social posts is rule-based routing (v2.1), not reviewed.
  Ambiguous targets, pure reposts (`authorship = repost_of_other_account`),
  missing context and suspected truncation are flagged per post and counted
  per day.
- **No accuracy or F1** is reported for these annotations, because there is no
  independent reference set. The pilot scores above describe agreement with
  AI-assisted labels and are reported separately.
- Earlier exploratory runs (the headline model transferred to posts, and VADER
  labelled as target sentiment) remain in MongoDB as history but are not used
  in any export.

## Not used (future work)

`src/text_pipeline/llm_annotate.py` implements target-specific annotation
with a Claude model through the batch API (structured JSON output, cached by
input hash). It was only dry-run locally. No request was sent, and nothing
was uploaded.
