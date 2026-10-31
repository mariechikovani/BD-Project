# Human review design (relevance, target, sentiment)

> **PAUSED (2026-10-31):** independent human validation is deferred to later
> work (decision J16). These files and the generator are kept so the review
> can resume unchanged. No ratings have been collected.

Status 2026-10-31: the **calibration round is ready** (`data/review/calibration_v1/`).
The main review is **not generated**: it waits for Jade's approval of an option.
No human ratings exist yet, and AI output is never used as a rating.

## Sampling frame and groups (all disjoint)

Frame: the 62,508 development-period posts (Musk 42,016; Trump 20,492). Seed `20261101`.

| Group | What it is | How chosen | Population | Inclusion probability |
|---|---|---|---|---|
| CAL | 12 calibration posts | One per category (see below), seed 20261100 | – | Not used for evaluation |
| (excluded) | Posts in the same event group as a calibration post | Removed from all blocks | 3 | – |
| A | Every post with a crypto cue (relevance v2 routes 1–6) | Census | 184 | 1 |
| B1 | Random posts with **no** cue and no risk marker | Stratified by actor × quarter (16 strata) | 60,099 | n_h / N_h (on average 12 / 3,756 ≈ 0.003; exact per stratum in the key) |
| B2 | "Risky" no-cue posts: a crypto-like handle substring (e.g. `@cb_doge`) or a link to a crypto site | Simple random | 2,210 | 100 / 2,210 = 0.045 (full) or 50 / 2,210 (weekend) |
| C | Company-news headlines from the expanded Ars collection, not in the pilot | Random by ticker | After the Ars build | n / N per ticker |

- **A** is where crypto content is expected. It's a census, so it isn't a sample of anything.
- **B1** measures how much relevant content the screen misses in ordinary posts.
- **B2** is deliberately enriched for likely misses. Its hit rate must never be
  read as the archive's natural rate.

B1 and B2 are drawn from separate pools (non-risk and risk), so no post can be
in both. Each item's stratum, N, n, inclusion probability and weight
(N / n) are stored in `private/item_key.csv`.

**Estimating misses for the whole no-cue population.** If p_h is the share of
sampled posts in stratum h that raters judge crypto-related, the estimated
number of missed posts is Σ_h N_h · p_h over the 16 B1 strata plus the B2
stratum. B2 has its own weight (2,210 / n), so the enrichment is corrected.
Results are always reported per group as well. With few or no hits, the
interval is reported (e.g. 0 of 192 in B1 still allows up to about 1.5%).

## Events kept together

Related posts form one group: near-identical text (ignoring repost prefixes,
links and handles, matched on the start or the end of the text), the same
repost/quote parent, or the parent post itself. There are 60,867 groups; 1,249
of them contain several posts, the largest has 32. Groups are assigned to a
split by a seeded hash *before any labels exist*:
- 30% **development**: may be used once to choose a method and fix wording.
- 70% **evaluation**: used once for the final report.

Calibration groups are excluded from both.

## What raters see and answer

Raters see the platform, author, UTC date, the author's own text (cleaned)
and context notes such as "Reply: the post it answers is not shown",
"REPOST: these words may be another account's", "Quotes another post whose
text is not shown", "media attached but not shown" and "may be cut off".
They never see screening routes, block names, AI drafts, model predictions or
prices. Blocks are shuffled together.

**Context policy (same for humans and models):** judge only the author's own
text as archived. Quoted or reposted text from another account, which
trumpstruth.org supplies for 4,893 Trump posts, is stored separately and is
neither shown as the author's words nor attributed to them. A repost is
labelled for what the reposted words say, with `authorship =
repost_of_other_account` kept alongside, so analysis can treat amplification
separately from own statements.

Questions: Q1 crypto-related (yes/no/unclear) → Q2 target → Q3 sentiment toward
that target → Q4 confidence. **Sentiment is evaluated only where the reference
label says relevant = yes and gives a crypto target.** Irrelevant posts get
`not_applicable`, never "neutral".

## From two ratings to one reference label

1. The two original ratings are stored unchanged (`returned/review_R*.xlsx`).
2. Agreement (percent and Cohen's kappa) is calculated from those originals.
3. Where the two disagree, two other teammates, ideally not the original
   raters, see both ratings and the text, and write a final label (or
   `unresolved`) with a short reason in `adjudication.csv`.
4. Reference label = the shared label where the raters agreed, otherwise the
   adjudicated label. `unresolved` items are left out of model scoring and
   counted in the report.
5. Methods are scored against the reference labels **on the evaluation split
   only, once**.

## Calibration round (12 posts, all four people rate all of them)

| ID | Category | Why it's included |
|---|---|---|
| P01 | Explicit Bitcoin | Clear relevance, BTC target |
| P02 | Explicit crypto (general) | Crypto policy, no single coin |
| P03 | NFT trading cards | NFT target, not BTC/ETH |
| P04 | Explicit Dogecoin | DOGE_COIN target |
| P05 | DOGE with government wording | Department, not crypto |
| P06 | `@DOGE` handle only | Unresolved by design |
| P07 | Bare "DOGE" token | Ambiguous |
| P08 | Ambiguous word (SBF) | Context-dependent |
| P09 | Repost with a cue ("official coin") | Repost attribution; coin ≠ crypto |
| P10 | Media only, no text | Must be unclear |
| P11 | Reply with missing context | Must not be over-read |
| P12 | Clearly unrelated | Baseline "no" |

Each workbook has a `timing` sheet for start and finish times and any unclear
instructions. Afterwards: compare answers in a short meeting, revise
`review_instructions.md`, and replace the planning times below with measured
ones.

## Options for the main review (four raters, two ratings per item)

| | Weekend | Full |
|---|---|---|
| A: cue census (target + sentiment questions) | 184 | 184 |
| B1: random non-risk no-cue (per actor × quarter) | 96 (6 each) | 192 (12 each) |
| B2: risky no-cue | 50 | 100 |
| C: Ars company headlines (sentiment) | ≈ 60 (20 per ticker) | ≈ 120 (40 per ticker) |
| **Items** | **≈ 390** | **≈ 596** |
| Ratings in total | ≈ 780 | ≈ 1,192 |
| **Per person** | **≈ 195**: 122 with sentiment questions, 73 relevance-first | **≈ 298**: 152 with sentiment questions, 146 relevance-first |
| Planning time per person | ≈ 1.7 h | ≈ 2.3 h |

"Relevance-first" items (B1, B2) take about 15 seconds; raters answer the
target and sentiment only if they mark the post crypto-related.

**Trade-off:** both options cover every post with a crypto cue, so sentiment
evaluation is the same size in both (limited to the relevant posts among the
184, split 30/70). The weekend option halves the miss audit: with 0 hits, the
upper bound on the miss rate is about 3% instead of about 1.5%, and it halves
the news-headline check, so its per-class sentiment estimates are rougher.
Recommendation: **calibration first, then the weekend option**, extending
toward the full option if the calibration shows the work is faster than
planned.
