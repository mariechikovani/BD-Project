# Method: news and hourly crypto markets (draft, Pat)

## Market data
We use Binance spot candles for BTCUSDT and ETHUSDT at 1-hour and 1-minute resolution, January 2023 to December 2025, from Binance's public monthly archive. Every file is checked against the SHA-256 checksum Binance publishes with it, as in Part 1. We then check that each expected candle appears exactly once, that prices are consistent (low ≤ open, close ≤ high, all prices positive) and that hourly candles match 1-minute candles summed to the hour. [Insert from p1_quality.csv: number of missing candles, largest 1h/1m difference.]

## Timing
A news item published at time *t* is assigned to the first full hour after it, *e* = floor(*t*) + 1 h. Outcomes are measured from the open of hour *e*; controls use only information available at *e*. This rules out look-ahead, but it misses any reaction inside the partial hour between publication and *e*, so our estimates are conservative for very fast reactions.

For each asset and horizon *h* ∈ {1, 4, 24} hours we measure three outcomes:
- the log return from the open of *e* to the close of *e*+*h*−1 (in %);
- log realised volatility, the square root of the sum of squared 1-minute log returns over the window;
- log trading volume over the window.

## Sentiment per hour
Each item uses the sentiment v2 `score` (FinBERT and Twitter-RoBERTa combined, from −1 to +1), the same score as in the final datasets; the two models' separate scores and the positive/neutral/negative label are robustness checks. Items about both assets count for both. For each asset-hour we record whether there was any news (a dummy), and the mean score, pooled and separately by source type (Reddit, Telegram, news, official sources, price commentary).

## Event-study regressions
For each asset, outcome and horizon:

*y*(*e*, *h*) = α + β · news(*e*) + γ · sentiment(*e*) + controls + hour-of-day and day-of-week dummies + ε

Controls: past returns over 1, 4 and 24 hours; realised volatility and volume over the past 24 hours; the latest S&P 500 ETF return and a US-market-open flag (equity series from Avisa). We estimate once with all sources pooled and once with a separate news dummy and sentiment term for each source type in the same regression. Windows overlap, so standard errors are Newey-West with lag = *h*.

**Do-nothing baseline.** Every model is compared with the same model without any news terms (extra R², HAC Wald test that all news terms are zero). Return models are also compared with a zero-return forecast. As a check on direction, we compare how often the sign of sentiment matches the sign of the next return with always guessing the more common direction.

## Granger tests
On hourly series indexed by publication hour, we test in both directions whether net sentiment (sum of item scores) helps predict returns and whether news count helps predict realised volatility, pooled and by source type. Lag length is chosen by AIC up to 24 hours; ADF tests confirm the series are stationary. Granger tests show predictive ordering, not cause.

## Placebo test
We move every news hour to a random day in 2023–2024 at the same hour of day. Items from the same hour move together and keep their labels and source types. We re-estimate every regression on 1,000 such shuffles. The placebo p-value is the share of shuffles with an effect at least as large as the real one. This test needs no assumptions about the error distribution, and it catches effects that come from time-of-day patterns or from the sheer number of news hours rather than from the news content.

## Smallest detectable effect
With 5% significance and 80% power, the smallest effect we would usually detect is 2.80 × its standard error. We report this using both the HAC standard error and the spread of the placebo estimates. A non-significant result is read as "any effect is smaller than the MDE", not as "no effect".

## Development and holdout samples
All modelling choices were made on 2023–2024 only. On [date] the method was frozen: settings, pre-registered primary tests and a hash of every script were stored in `frozen_method.json` (commit [hash]). The code refuses to load 2025 data before the freeze or after any code change. 2025 was then analysed once:
1. the primary tests [list] were re-estimated, with Holm correction across them, and counted as confirmed only if significant with the same sign as in 2023–2024;
2. models fitted on 2023–2024 forecast 2025 returns and were compared with the do-nothing and controls-only forecasts using Diebold–Mariano tests.

All other 2025 estimates are reported as exploratory.

## Limitations
- Assigning news to the next full hour misses reactions within minutes. The intraday study below covers this for the sources with exact timestamps, but not for Reddit, Telegram or news, whose timestamps are too rough or whose posts arrive almost every hour.
- News timestamps are only as accurate as the sources' own.
- The sentiment labels are model output and contain errors, which pulls estimated effects toward zero.
- Many tests are run; only the pre-registered 2025 tests carry confirmatory weight.
- All results describe how news *relates to* market moves, not what causes them.

## Reactions within the hour (intraday event study)
The hourly study cannot see what happens in the minutes after a post. For the four sources with exact publication times (SEC press releases and speeches, the Kraken blog, and Elon Musk and Donald Trump posts) we therefore also look at Binance 5-minute candles, checked against Binance's SHA-256 checksums (`src/intraday_event_windows.py`). The reaction is measured from the open of the first 5-minute candle at or after publication, over 5 minutes, 15 minutes, 1 hour, 4 hours and 24 hours, plus the hour before publication as a check.

For each window we compute four statistics:
- **Abnormal return**: the window's log return minus the average return over windows of the same length in the 30 days before.
- **Tone-signed abnormal return**: the abnormal return times +1 for a positive post and −1 for a negative one (neutral posts are left out). It is positive when the price moves the way the post's tone points; without the sign, positive and negative posts cancel out.
- **Abnormal move size**: |return| divided by the median |return| of windows of the same length starting at the same time of day in the 30 days before.
- **Excess move size**: the abnormal move size of the window minus that of the hour before publication. Posts tend to come out on days that are already volatile, so only a move larger than the one just before publication counts as a reaction.

Main results use events from 2023–24 only (for BTC: Kraken 198, SEC 122, Trump 30, Musk 14; ETH also counts the 5 ETH-only Kraken posts); 2025 events are reported separately and were not used to choose any setting. The 5- and 15-minute windows use only timestamps given to the second, because timestamps given only to the minute (51 of the 122 SEC items, mostly on the hour or half hour) can be off by as much as the window itself.

**Placebo.** Each event is moved to the same time of day on a random day 3 to 60 days away, 500 times. Events from the same source on the same day move together, so clusters of posts stay clusters and their overlapping windows are not counted as independent evidence (for BTC, Kraken's 198 posts fall on 164 days and SEC's 122 on 99). The p-value is the share of placebo averages at least as far from the placebo centre as the real one, (k + 1)/501. Because the study runs 40–48 tests per statistic, we also report Holm-corrected p-values.

### Results (2023–24)
- **Bigger moves, but no bigger than just before.** Prices move more than usual after SEC, Kraken and Musk posts (for example 2.3 times the usual 1-hour move for BTC after SEC items, placebo p = 0.01). But the hour *before* SEC posts is just as unusual (2.2 times for BTC, 2.4 for ETH). Compared with that hour, no source is followed by clearly larger moves: the only excess-size results with p < 0.05 are for Musk and ETH (14 posts; 5 minutes to 1 hour) and none survives the Holm correction. The large moves mostly reflect *when* these posts appear (on busy days), not a reaction to them.
- **SEC tone and the next hour.** In the hour after an SEC item, BTC moved 0.20% and ETH 0.25% *against* the item's tone (placebo p = 0.008 and 0.002; Holm 0.31 and 0.08). In 2025 the sign was the same (BTC −0.13%, p = 0.15; ETH −0.29%, p = 0.04). The effect disappears by 4 hours. It is the one direction result consistent across assets and years, but it does not survive the correction for multiple tests, so we report it as a pattern to test, not a finding.
- **Kraken, Trump and Musk.** No direction effect: tone-signed returns are close to zero at every window (all p > 0.2 for Kraken and Trump). Musk and Trump have too few posts to detect anything but very large effects.

## How the two event studies fit together
The hourly study is the main test: it covers every source, controls for past returns, volatility, volume and the equity market, has a placebo and smallest-detectable-effect check, and is the one with pre-registered 2025 tests. The intraday study is narrower — four sources with exact timestamps — but measures from minutes after publication, so it covers the reactions the hourly study cannot see. The two agree:
- The hourly study finds that the pooled sentiment of all items relates positively to BTC returns over 1, 4 and 24 hours (p = 0.015, 0.012, 0.027), driven by Reddit; the sentiment of official sources (Kraken and SEC) is not significant and slightly negative at 1 and 4 hours (BTC −0.07 and −0.11, ETH −0.09 and −0.12). The intraday SEC result points the same way and shows that it is concentrated in the first hour, which partly falls before the next full hour that the hourly study starts from.
- Neither study finds that an official post on its own is followed by unusually large moves once the timing of the post is taken into account.
- The two "1-hour" results are not identical by design: the hourly study measures from the next full hour, the intraday study from the next 5-minute candle.
