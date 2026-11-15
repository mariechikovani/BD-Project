-- Integrated daily dataset v2 with sentiment-v2, Fear & Greed, and Wikipedia features.

CREATE OR REPLACE VIEW integrated_daily_dataset_v2 AS

SELECT
    existing.*,

    sentiment_v2.period AS sentiment_v2_period,
    sentiment_v2.all_n,
    sentiment_v2.all_mean_score,
    sentiment_v2.all_share_positive,
    sentiment_v2.all_share_negative,
    sentiment_v2.news_n,
    sentiment_v2.news_mean_score,
    sentiment_v2.news_share_positive,
    sentiment_v2.news_share_negative,
    sentiment_v2.telegram_n,
    sentiment_v2.telegram_mean_score,
    sentiment_v2.telegram_share_positive,
    sentiment_v2.telegram_share_negative,
    sentiment_v2.reddit_n,
    sentiment_v2.reddit_mean_score,
    sentiment_v2.reddit_share_positive,
    sentiment_v2.reddit_share_negative,
    sentiment_v2.general_n,
    sentiment_v2.general_mean_score,
    sentiment_v2.general_share_positive,
    sentiment_v2.general_share_negative,

    fear_greed.fear_greed,
    fear_greed.fear_greed_label,

    wikipedia.article_title AS wikipedia_article_title,
    wikipedia.pageview_date_utc AS wikipedia_pageview_date_utc,
    wikipedia.page_views AS wikipedia_page_views,
    wikipedia.available_at_utc AS wikipedia_available_at_utc

FROM integrated_daily_dataset existing

LEFT JOIN sentiment_daily_v2 sentiment_v2
    ON sentiment_v2.crypto_asset = existing.crypto_asset
    AND sentiment_v2.prediction_time_utc = existing.prediction_time_utc

LEFT JOIN fear_greed_daily_v2 fear_greed
    ON fear_greed.date_utc =
        (existing.prediction_time_utc AT TIME ZONE 'UTC')::date

LEFT JOIN wikipedia_pageviews_daily_v2 wikipedia
    ON wikipedia.crypto_asset = existing.crypto_asset
    AND wikipedia.available_at_utc = existing.prediction_time_utc;
