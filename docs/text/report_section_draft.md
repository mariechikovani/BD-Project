# Draft report section: news and social-media text data (Jade)

*Draft for the midterm report, revised 2026-10-31 (processing version 1.1.0).
Figures come from the outputs named in `docs/text/README.md`.*

## Purpose

This component prepares public text to be compared with daily Bitcoin and
Ethereum returns, volume and volatility. It keeps three categories apart:
company news about Apple, Microsoft and Nvidia (financial context); explicitly
crypto-related statements and news; and unrelated or unresolved records kept
for audit. The analyses are observational: an association between text and
later prices would not show that the text caused the movement, and evaluated
sentiment labels would not by themselves show that sentiment predicts returns.

## Sources and accessible population

**Social media.** Two third-party archives: Elon Musk's X posts
(github.com/cmj/elontweets; 108,634 records) and Donald Trump's Truth Social
posts (github.com/stiles/trump-truth-social-archive; 29,469 records), both
matching the checksums recorded at download. For 2023–2024 they hold 42,016
Musk and 20,492 Trump posts. These are the records each archive holds, not a
verified complete history of either account.

We cross-checked the Trump archive for 2023–2024 against trumpstruth.org, an
index collected separately from the same platform: it uses its own media
storage and none of the broken characters in our file. All 20,492 of our posts
appear there with publication times within one second. trumpstruth.org holds
179 posts we lack: 171 it marks as removed from the platform, and 8 not
removed, all with blank text. The latter are confirmed omissions within the
checked period. Both sources show lower monthly totals in Nov–Dec 2024. Two
archives that both collect from Truth Social can agree and still miss the same
posts, so this agreement supports, but does not prove, coverage. The cause of
the lower totals remains uncertain.

For 2025, kept separately for the final evaluation, our file has no posts from
November 2025 to March 2026. That is an observed zero-record interval in that
file. A newer copy of the same archive (CNN-hosted, retrieved 2026-10-31)
supplies 1,201 further 2025 posts. These are confirmed omissions for the
records it supplies, but this does not show that 2025 coverage is complete. The
two copies are merged by post ID. Where 523 shared 2025 posts differ in
characters or punctuation, both versions are kept and the originally
downloaded one is the primary record.

**News.** The pilot is 177 company-headline observations (176 articles, 168
story groups) from The Guardian and Ars Technica. The pilot workbook records a
stratified design whose strata total 628 article–company observations. The
original candidate pool file has not been recovered, and the earlier figure of
668 is not reproduced.

A larger news population was collected systematically and kept separate from
the pilot. From Ars Technica's own sitemaps we listed 12,071 article URLs for
2023–2025. Pages were pre-selected by company, product or crypto words in the
URL, and 1,788 pages were fetched politely, with every raw page and its
retrieval time saved. Articles were eligible when the headline names Apple,
Microsoft or Nvidia (company news) or contains an explicit crypto term in the
headline or standfirst (crypto news). For 2023–2024 this gives 792 eligible
unique articles: 703 article–company observations (Apple 403, Microsoft 237,
Nvidia 63) and 99 crypto articles. 2025 is stored separately. The population
is the sitemap-discovered articles that passed these documented rules, not
all Ars reporting.

Pre-selection recovered 93 of the 95 pilot Ars articles. A seeded random
audit of 180 non-selected URLs found no eligible article, but its exact 95%
upper bound still allows around 200 missed articles per year. Partner stories
republished by Ars (e.g. 47 from the Financial Times) are flagged with their
original publisher. The Guardian collection is ready but awaits an API key.

## Collection, cleaning and storage

A manifest records each file's checksum, size, record count, date range and
duplicate IDs. Each record becomes a standardised document with a stable ID,
its exact original text and full original record, and a separately cleaned
text: byte sequences are repaired only where they decode validly, and HTML is
decoded, with every change logged. Each document also carries its UTC
publication time and precision, its period, and flags. A repost ending in "…"
is flagged as *suspected* truncation, not confirmed truncation. The
cross-check found that many Trump posts in our file lack the text of the post
they quote or repost. That is missing context, and there is no evidence the
post itself was cut. Engagement counts are kept but marked unusable as
predictors, because when they were measured is unknown.

News articles in the pilot carry only a date. Their current pages give precise
publication times for all 176. For 175 the page date equals the pilot date,
and these appear only in an explicitly exploratory daily export. A matching
date does not independently verify the timestamp, and a current headline does
not verify the original wording. 170 pages show a modification time after
publication, but a modification time does not show that the headline changed.
The one mismatch is a WIRED article listed under Ars Technica; it keeps both
dates and is excluded from timing features.

Documents, company and topic links, annotations, page metadata, manifests and
load logs are stored in a local MongoDB database. We chose a document store
because posts, articles and metadata observations differ in structure, and
each keeps its original record. Loads are rerunnable without duplicates, and
annotations are insert-only, so earlier decisions are never overwritten.
Automated reconciliation confirms that counts agree from raw file to processed
file to database. A dump restored into a separate database matched exactly.
These checks show that the pipeline is internally consistent. They do not
verify that the external sources are accurate or complete.

## Relevance screening

The original keyword screen (v1) was rerun unchanged and reproduced its
outputs byte for byte (157 review candidates). A broader routing screen (v2)
was applied to all 62,508 development posts. It keeps every v1 candidate,
adds 39 posts, and sends 196 posts with any crypto cue to human review. Of the
111 posts that matched v1 only through "doge", 7 contain explicit wording about
the government department, 77 mention only the `@DOGE` account (kept
unresolved), 26 contain the bare token, and 1 has "doge" only inside a link.
Archive records processed are not relevant events: only 44 posts contain
explicit crypto wording in their own text.

## Sentiment (midterm)

**Sentiment annotations were generated automatically and were not
independently validated against human labels for the midterm. Pipeline checks
establish processing consistency, not semantic accuracy. Any financial
findings using these annotations are exploratory.**

**Company news** is scored with the existing headline classifier (TF-IDF and
logistic regression), applied unchanged to all 880 company-news observations.
That classifier learned from 177 AI-generated, bulk-approved labels. Against
those labels it scored about 0.47 accuracy and 0.39 macro-F1 in grouped
cross-validation (most-frequent baseline 0.42 and 0.15). These figures are
agreement with AI-assisted labels, not accuracy, and they say nothing about
crypto prediction. On the 703 systematic observations it labelled 281
negative, 324 neutral, 54 positive and 44 unclear. Predictions on pilot
articles are in-sample: on the 93 article–company pairs shared with the
pilot, it agrees with the pilot labels 93 of 93 times (177 of 177 across the
whole pilot). That is perfect in-sample agreement. It is not proof of
generalisation, and not necessarily proof of memorisation. Those pairs are
flagged.

The systematic news (`daily_news_systematic.csv`) and the pilot
(`daily_news_pilot.csv`) are exported separately. Daily files run to the
boundary 2025-01-01. That date is a 2025 prediction date and is marked for
exclusion from development modelling.

**Social posts** have no target-specific method in the midterm. VADER gives
the overall tone of a post's text (196 posts with a crypto cue). Daily
features use only the 44 posts with explicit crypto wording: 36 in the
actor's own or comment text, and 8 pure reposts. Reposts are counted
separately, because their polarity describes another account's words, not
the actor's own sentiment. None of these scores are sentiment toward Bitcoin,
Ethereum or any other target. Ambiguous targets, missing context and
suspected truncation are flagged, and daily features report every
denominator. Days without eligible text show
"no records observed", never zero sentiment.

No accuracy or F1 is reported for these annotations because no independent
reference labels exist. A blind, double-rated human review (with a
calibration round) is prepared but deferred to later work.

## Implemented versus planned

Implemented and checked: manifests, standardisation, cleaning, v1
reproduction, v2.1 routing, the trumpstruth.org cross-check, the 2025 version
merge, the Ars Technica collection, model sentiment and polarity annotations,
MongoDB storage (31 reconciliation checks, restore test) and daily exports
(8 aggregation and timing checks). Not done: Guardian collection (awaiting a
key), human validation, target-specific social sentiment, event records
linking documents to one statement, the agreed export schema with teammate B,
and the financial join.
