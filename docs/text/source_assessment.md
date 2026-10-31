# Source assessment (research and feasibility, 2026-10-31)

"Collected" means files were actually downloaded and checked. "Identified" means
the source was only researched. Nothing here is adopted into the analytical
scope until Jade approves it.

## Summary

| Source | Gap it addresses | Status | Recommendation |
|---|---|---|---|
| CNN-hosted Trump Truth Social feed | 2025 holdout gap (observed zero-record interval Nov 2025–Mar 2026) | **Collected** and merged by ID for 2025 only (approved) | +1,201 posts; 2025 still not shown complete |
| Final GitHub/S3 copy of the same archive | Version provenance | **Collected** and compared | Keep as provenance evidence only |
| trumpstruth.org RSS | Separately collected check of Trump coverage; post types; quoted context | **Collected** for 2023–2024 (105 requests) | Cross-check only; 8 confirmed omissions not added (pending decision) |
| Ars Technica sitemaps (existing pilot publisher) | Systematic company/crypto news population with precise page timestamps | **Collected** 2026-10-31: 12,071 URLs, 1,788 pages | In use (see README) |
| Guardian Open Platform API | Second publisher for the systematic population | Collector ready; **not collected** | Needs Jade's free key (`guardian_setup.md`) |
| SEC press releases | Official regulator announcements | Identified; feed reachable | Consider after the core pipeline |
| GDELT DOC 2.0 API | Broad news-volume context | Identified | Low priority (metadata only; awkward historical paging) |
| Other Musk archives | Musk completeness | Researched; no better free source found | Keep cmj/elontweets; document limits |

## 1. CNN-hosted Trump feed: `https://ix.cnn.io/data/truth-social/truth_archive.json`

1. **Accessible records:** 37,496 posts, 2022-02-14 to the retrieval date (retrieved 2026-10-31 10:51 UTC; SHA-256 `fec4e62a…`).
2. **Nature:** The same third-party collection as our file (the stiles project, which collects from the Truth Social API), still updated. Posts are Trump's own account, including reposts.
3. **Fields:** Same eight fields as our file; stable post IDs and URLs; millisecond UTC timestamps.
4. **Method:** A single JSON download; no paging. The feed changes over time, so every copy must be stored with its checksum and retrieval time.
5. **Cost / terms:** Free, no account. The repository is CC0-1.0 and "for archival and research purposes".
6. **Gap:** All 29,469 of our records are present. It adds 1,201 posts in 2025 (mainly Nov–Dec 2025) and none for 2023–2024. 558 shared posts (all 2025–26) have changed text: broken characters fixed, but curly quotes also turned into straight quotes. Neither version can be called the original wording.
7. **Recommendation:** Use it as a separately versioned 2025 input (low effort, the comparison code already exists). Do not replace the original file.

## 2. trumpstruth.org RSS (`https://www.trumpstruth.org/feed?start_date=…&end_date=…&limit=…`)

1. **Accessible records:** All of Trump's Truth Social posts according to the site. Date-filtered RSS, up to 500 items per request.
2. **Nature:** An independent index run by Defending Democracy Together, not affiliated with Truth Social. Each item gives the original Truth Social ID and URL, post type (original/repost) and a `removed` flag.
3. **Fields:** Text (HTML), pubDate (UTC offset), originalId, originalUrl, postType, removed, media links. The site says its displayed times are America/New York, while the RSS dates carry +0000. This needs checking.
4. **Method:** Paging by date window. Reproducible if each response is saved with its retrieval time.
5. **Cost / terms:** Free, no account. Redistribution terms are not stated, so ask the operators before sharing copies.
6. **Gap:** Can test coverage of our archive, e.g. the Nov–Dec 2024 dip, and identify removed posts. Feasibility (8–10 Nov 2024): 24 items, all 24 also in our archive.
7. **Recommendation:** Approve a systematic 2023–2024 cross-check (about 20,000 posts, ~50 requests, low effort). It is used only to measure coverage, not to add records without review.

## 3. Guardian Open Platform (content API)

1. **Accessible records:** The full Guardian archive, searchable by query, section and date.
2. **Nature:** First-party publisher records.
3. **Fields:** Stable article IDs, URLs, `webPublicationDate` (precise UTC) and optional fields such as headline, standfirst, body, `firstPublicationDate` and `lastModified`. To be confirmed at registration.
4. **Method:** Paged API queries with neutral company terms (e.g. Apple / Microsoft / Nvidia, 2023–2024); all pages saved.
5. **Cost / terms:** A free developer key requires registering an account. Usage limits and non-commercial terms apply; check them at registration. The key goes in `.env`, never in Git.
6. **Gap:** Gives a documented, reproducible company-news population with precise timestamps, replacing the unrecovered candidate pool. It covers only one publisher.
7. **Recommendation:** Recommended if the original candidate pool cannot be recovered. Medium effort. It needs your approval to create the account and to adopt the source.

## 4. SEC press releases

1. **Accessible:** The newsroom lists all press releases. An RSS feed (`https://www.sec.gov/news/pressreleases.rss`) answered with HTTP 200 and holds recent items only, so history needs the dated newsroom listing.
2. **Nature:** Official first-party regulator announcements.
3. **Fields:** Release number, title, URL and date. Time of day needs checking per page.
4. **Method:** Paged listing; a crypto filter would need agreed neutral rules (approval needed).
5. **Cost / terms:** Free. The SEC asks automated clients to declare a contact in the User-Agent and to limit request rates.
6. **Gap:** A "regulator" actor category, e.g. the spot-bitcoin ETF decision on 10 Jan 2024.
7. **Recommendation:** Optional after the midterm core. Medium effort, mainly in defining eligibility neutrally.

## 5. GDELT DOC 2.0 API

The official GDELT blog says searches cover 1 Jan 2017 to the present, but article-list results only consider the last 3 months of a search window. Historical collection therefore needs many narrow windows. It returns URLs, titles and times, not full text. It is useful only as context on news volume. Low priority.

## 6. Musk

The cmj/elontweets README describes the file as "every available tweet and retweet" but gives no collection method or licence, and hedges another file as "(almost) all". No free, better-documented alternative was found. Recorded limits: no structured reply/quote metadata, no media fields, reposts cut short (1,752 development reposts end in "…"), and long posts appear capped at around 280 characters.

## Sources consulted

- https://github.com/stiles/trump-truth-social-archive
- https://github.com/cmj/elontweets
- https://trumpstruth.org/about
- https://blog.gdeltproject.org/doc-2-0-updates-1-5-year-searching-and-updated-mobile-interface/
- https://www.sec.gov/about/secrss.shtml
- https://factually.co/fact-checks/media/truth-social-export-trump-posts-download-verified-datasets-6cf000
