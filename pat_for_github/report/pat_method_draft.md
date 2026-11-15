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
Each item carries three labels (FinBERT, CryptoBERT, Phi-3.5), mapped to −1/0/+1. The item score is the majority vote (ties = 0). Items about both assets count for both. For each asset-hour we record whether there was any news (a dummy), and the mean score, pooled and separately by source type (news, official sources, price commentary, crypto posts).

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
- Assigning news to the next full hour misses reactions within minutes.
- News timestamps are only as accurate as the sources' own.
- The sentiment labels are model output and contain errors, which pulls estimated effects toward zero.
- Many tests are run; only the pre-registered 2025 tests carry confirmatory weight.
- All results describe how news *relates to* market moves, not what causes them.
