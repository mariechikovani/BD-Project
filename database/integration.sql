-- ============================================================
-- DAILY INTEGRATION
-- ============================================================

\set ON_ERROR_STOP on

BEGIN;

DO $$
BEGIN
    IF current_database() NOT LIKE 'bd_project_midterm%'
       OR RIGHT(current_database(), 3) = '_v2' THEN
        RAISE EXCEPTION
            'Refusing to apply the midterm integration outside an isolated midterm database';
    END IF;
END;
$$;


-- ============================================================
-- 1. CRYPTO PREDICTION BASE
-- One row per crypto asset and prediction boundary
-- Targets are deliberately NOT included here.
-- ============================================================

CREATE OR REPLACE VIEW crypto_prediction_base AS

SELECT
    co.asset_id AS crypto_asset_id,
    a.symbol AS crypto_asset,

    co.period_end_utc AS prediction_time_utc,

    co.close_price AS crypto_reference_price,
    co.open_price AS crypto_open,
    co.high_price AS crypto_high,
    co.low_price AS crypto_low,

    co.volume_base AS crypto_volume_base,
    co.volume_quote AS crypto_volume_quote,
    co.trade_count AS crypto_trade_count

FROM crypto_observations co

JOIN assets a
    ON co.asset_id = a.asset_id

WHERE a.asset_type = 'crypto'
  AND co.period_end_utc >= TIMESTAMPTZ '2023-01-01 00:00:00+00'
  AND co.period_end_utc <  TIMESTAMPTZ '2026-01-01 00:00:00+00';

-- ============================================================
-- 2. CHECK CRYPTO PREDICTION BASE
-- ============================================================

SELECT
    crypto_asset,
    prediction_time_utc AT TIME ZONE 'UTC'
        AS prediction_time_utc,
    crypto_reference_price
FROM crypto_prediction_base
ORDER BY crypto_asset, prediction_time_utc
LIMIT 10;

-- ============================================================
-- 3. TEST EQUITY AVAILABILITY LOGIC — AAPL ONLY
-- For every crypto prediction boundary, select the most recent
-- AAPL observation that was actually available at that time.
-- ============================================================

SELECT
    cpb.crypto_asset,

    cpb.prediction_time_utc AT TIME ZONE 'UTC'
        AS prediction_time_utc,

    latest_aapl.session_date
        AS aapl_session_date,

    latest_aapl.available_at_utc AT TIME ZONE 'UTC'
        AS aapl_available_at_utc,

    latest_aapl.adjusted_close
        AS aapl_adjusted_close,

    latest_aapl.daily_return
        AS aapl_daily_return,

    latest_aapl.volatility_20d
        AS aapl_volatility_20d,

    (
        (cpb.prediction_time_utc AT TIME ZONE 'UTC')::date
        - latest_aapl.session_date
    ) AS aapl_session_age_days

FROM crypto_prediction_base cpb

LEFT JOIN LATERAL (

    SELECT
        eo.session_date,
        eo.adjusted_close,
        ef.daily_return,
        ef.volatility_20d,
        ef.available_at_utc

    FROM equity_observations eo

    JOIN equity_features ef
        ON eo.asset_id = ef.asset_id
        AND eo.session_date = ef.session_date

    JOIN assets a
        ON eo.asset_id = a.asset_id

    WHERE a.symbol = 'AAPL'

      -- CRITICAL LEAKAGE RULE:
      -- Only information already available by prediction time
      AND ef.available_at_utc <= cpb.prediction_time_utc

    ORDER BY ef.available_at_utc DESC

    LIMIT 1

) latest_aapl ON TRUE

ORDER BY
    cpb.crypto_asset,
    cpb.prediction_time_utc

LIMIT 15;

-- ============================================================
-- 4. INTEGRATED DAILY PREDICTOR VIEW
-- One row per crypto asset + prediction boundary
-- Adds latest AVAILABLE AAPL, MSFT, NVDA and SPY context
-- No future crypto targets are included.
-- ============================================================

CREATE OR REPLACE VIEW integrated_daily_predictors AS

SELECT
    cpb.*,

    -- AAPL
    eq.aapl_session_date,
    eq.aapl_adjusted_close,
    eq.aapl_daily_return,
    eq.aapl_volatility_20d,
    eq.aapl_session_age_days,

    -- MSFT
    eq.msft_session_date,
    eq.msft_adjusted_close,
    eq.msft_daily_return,
    eq.msft_volatility_20d,
    eq.msft_session_age_days,

    -- NVDA
    eq.nvda_session_date,
    eq.nvda_adjusted_close,
    eq.nvda_daily_return,
    eq.nvda_volatility_20d,
    eq.nvda_session_age_days,

    -- SPY
    eq.spy_session_date,
    eq.spy_adjusted_close,
    eq.spy_daily_return,
    eq.spy_volatility_20d,
    eq.spy_session_age_days

FROM crypto_prediction_base cpb

LEFT JOIN LATERAL (

    SELECT

        -- AAPL
        MAX(session_date) FILTER (WHERE symbol = 'AAPL')
            AS aapl_session_date,

        MAX(adjusted_close) FILTER (WHERE symbol = 'AAPL')
            AS aapl_adjusted_close,

        MAX(daily_return) FILTER (WHERE symbol = 'AAPL')
            AS aapl_daily_return,

        MAX(volatility_20d) FILTER (WHERE symbol = 'AAPL')
            AS aapl_volatility_20d,

        MAX(
            (cpb.prediction_time_utc AT TIME ZONE 'UTC')::date - session_date
        ) FILTER (WHERE symbol = 'AAPL')
            AS aapl_session_age_days,


        -- MSFT
        MAX(session_date) FILTER (WHERE symbol = 'MSFT')
            AS msft_session_date,

        MAX(adjusted_close) FILTER (WHERE symbol = 'MSFT')
            AS msft_adjusted_close,

        MAX(daily_return) FILTER (WHERE symbol = 'MSFT')
            AS msft_daily_return,

        MAX(volatility_20d) FILTER (WHERE symbol = 'MSFT')
            AS msft_volatility_20d,

        MAX(
            (cpb.prediction_time_utc AT TIME ZONE 'UTC')::date - session_date
        ) FILTER (WHERE symbol = 'MSFT')
            AS msft_session_age_days,


        -- NVDA
        MAX(session_date) FILTER (WHERE symbol = 'NVDA')
            AS nvda_session_date,

        MAX(adjusted_close) FILTER (WHERE symbol = 'NVDA')
            AS nvda_adjusted_close,

        MAX(daily_return) FILTER (WHERE symbol = 'NVDA')
            AS nvda_daily_return,

        MAX(volatility_20d) FILTER (WHERE symbol = 'NVDA')
            AS nvda_volatility_20d,

        MAX(
            (cpb.prediction_time_utc AT TIME ZONE 'UTC')::date - session_date
        ) FILTER (WHERE symbol = 'NVDA')
            AS nvda_session_age_days,


        -- SPY
        MAX(session_date) FILTER (WHERE symbol = 'SPY')
            AS spy_session_date,

        MAX(adjusted_close) FILTER (WHERE symbol = 'SPY')
            AS spy_adjusted_close,

        MAX(daily_return) FILTER (WHERE symbol = 'SPY')
            AS spy_daily_return,

        MAX(volatility_20d) FILTER (WHERE symbol = 'SPY')
            AS spy_volatility_20d,

        MAX(
            (cpb.prediction_time_utc AT TIME ZONE 'UTC')::date - session_date
        ) FILTER (WHERE symbol = 'SPY')
            AS spy_session_age_days

    FROM (

        SELECT DISTINCT ON (a.symbol)

            a.symbol,
            eo.session_date,
            eo.adjusted_close,
            ef.daily_return,
            ef.volatility_20d,
            ef.available_at_utc

        FROM equity_observations eo

        JOIN equity_features ef
            ON eo.asset_id = ef.asset_id
            AND eo.session_date = ef.session_date

        JOIN assets a
            ON eo.asset_id = a.asset_id

        WHERE a.symbol IN ('AAPL', 'MSFT', 'NVDA', 'SPY')

          AND ef.available_at_utc <= cpb.prediction_time_utc

        ORDER BY
            a.symbol,
            ef.available_at_utc DESC

    ) latest_equity

) eq ON TRUE;

-- ============================================================
-- 5. CHECK INTEGRATED DAILY PREDICTOR VIEW
-- ============================================================

SELECT
    crypto_asset,

    prediction_time_utc AT TIME ZONE 'UTC'
        AS prediction_time_utc,

    aapl_session_date,
    aapl_session_age_days,

    msft_session_date,
    msft_session_age_days,

    nvda_session_date,
    nvda_session_age_days,

    spy_session_date,
    spy_session_age_days

FROM integrated_daily_predictors

ORDER BY
    crypto_asset,
    prediction_time_utc

LIMIT 15;

-- ============================================================
-- 6. VALIDATE INTEGRATION ROW COUNTS
-- Ensure joins did NOT multiply prediction rows
-- ============================================================

SELECT
    COUNT(*) AS total_integrated_rows
FROM integrated_daily_predictors;


SELECT
    crypto_asset,
    COUNT(*) AS rows_per_asset
FROM integrated_daily_predictors
GROUP BY crypto_asset
ORDER BY crypto_asset;


SELECT
    COUNT(*) AS duplicate_prediction_keys
FROM (
    SELECT
        crypto_asset,
        prediction_time_utc,
        COUNT(*) AS row_count
    FROM integrated_daily_predictors
    GROUP BY
        crypto_asset,
        prediction_time_utc
    HAVING COUNT(*) > 1
) duplicates;

-- ============================================================
-- 7. CHECK MISSING EQUITY CONTEXT
-- ============================================================

SELECT
    COUNT(*) FILTER (WHERE aapl_session_date IS NULL)
        AS missing_aapl,

    COUNT(*) FILTER (WHERE msft_session_date IS NULL)
        AS missing_msft,

    COUNT(*) FILTER (WHERE nvda_session_date IS NULL)
        AS missing_nvda,

    COUNT(*) FILTER (WHERE spy_session_date IS NULL)
        AS missing_spy

FROM integrated_daily_predictors;

-- ============================================================
-- 8. CHECK MAXIMUM EQUITY OBSERVATION AGE
-- ============================================================

SELECT
    MAX(aapl_session_age_days) AS max_aapl_age_days,
    MAX(msft_session_age_days) AS max_msft_age_days,
    MAX(nvda_session_age_days) AS max_nvda_age_days,
    MAX(spy_session_age_days)  AS max_spy_age_days
FROM integrated_daily_predictors;

-- ============================================================
-- SENTIMENT INTEGRATION
-- ============================================================


-- ============================================================
-- 11. AGGREGATE DAILY TARGET-SPECIFIC TEXT FEATURES
-- One row per boundary + BTC/ETH target
-- ============================================================

CREATE OR REPLACE VIEW text_daily_target_aggregated AS

SELECT
    boundary_utc,
    modelling_period,
    target,

    SUM(n_documents) AS target_text_n_documents,

    SUM(sentiment_denominator_scored)
        AS target_text_n_scored,

    SUM(n_positive)
        AS target_text_n_positive,

    SUM(n_negative)
        AS target_text_n_negative,

    SUM(n_neutral)
        AS target_text_n_neutral,

    SUM(n_unclear)
        AS target_text_n_unclear,

    SUM(n_not_processed)
        AS target_text_n_not_processed,

    SUM(n_failed_processing)
        AS target_text_n_failed_processing,

    CASE
        WHEN SUM(sentiment_denominator_scored) > 0
        THEN
            SUM(n_positive)::DOUBLE PRECISION
            / SUM(sentiment_denominator_scored)
        ELSE NULL
    END AS target_text_share_positive,

    CASE
        WHEN SUM(sentiment_denominator_scored) > 0
        THEN
            SUM(n_negative)::DOUBLE PRECISION
            / SUM(sentiment_denominator_scored)
        ELSE NULL
    END AS target_text_share_negative,

    CASE
        WHEN SUM(sentiment_denominator_scored) > 0
        THEN
            (
                SUM(n_positive) - SUM(n_negative)
            )::DOUBLE PRECISION
            / SUM(sentiment_denominator_scored)
        ELSE NULL
    END AS target_text_net_tone

FROM text_daily_features

WHERE target IN ('BTC', 'ETH')

GROUP BY
    boundary_utc,
    modelling_period,
    target;


-- ============================================================
-- 12. AGGREGATE CRYPTO-GENERAL DAILY TEXT FEATURES
-- One market-wide sentiment row per prediction boundary
-- ============================================================

CREATE OR REPLACE VIEW text_daily_general_aggregated AS

SELECT
    boundary_utc,
    modelling_period,

    SUM(n_documents)
        AS general_text_n_documents,

    SUM(sentiment_denominator_scored)
        AS general_text_n_scored,

    SUM(n_positive)
        AS general_text_n_positive,

    SUM(n_negative)
        AS general_text_n_negative,

    SUM(n_neutral)
        AS general_text_n_neutral,

    SUM(n_unclear)
        AS general_text_n_unclear,

    SUM(n_not_processed)
        AS general_text_n_not_processed,

    SUM(n_failed_processing)
        AS general_text_n_failed_processing,

    CASE
        WHEN SUM(sentiment_denominator_scored) > 0
        THEN
            SUM(n_positive)::DOUBLE PRECISION
            / SUM(sentiment_denominator_scored)
        ELSE NULL
    END AS general_text_share_positive,

    CASE
        WHEN SUM(sentiment_denominator_scored) > 0
        THEN
            SUM(n_negative)::DOUBLE PRECISION
            / SUM(sentiment_denominator_scored)
        ELSE NULL
    END AS general_text_share_negative,

    CASE
        WHEN SUM(sentiment_denominator_scored) > 0
        THEN
            (
                SUM(n_positive) - SUM(n_negative)
            )::DOUBLE PRECISION
            / SUM(sentiment_denominator_scored)
        ELSE NULL
    END AS general_text_net_tone

FROM text_daily_features

WHERE target = 'crypto_general'

GROUP BY
    boundary_utc,
    modelling_period;


-- ============================================================
-- 13. PIVOT DAILY SOCIAL FEATURES
-- One row per prediction boundary
-- ============================================================

CREATE OR REPLACE VIEW text_daily_social_aggregated AS

SELECT
    boundary_utc,
    modelling_period,

    MAX(n_posts_in_archive)
        FILTER (WHERE actor_id = 'elon_musk')
        AS musk_n_posts_in_archive,

    MAX(n_explicit_crypto_posts)
        FILTER (WHERE actor_id = 'elon_musk')
        AS musk_n_explicit_crypto_posts,

    MAX(n_explicit_own_or_comment_text)
        FILTER (WHERE actor_id = 'elon_musk')
        AS musk_n_explicit_own_or_comment_text,

    MAX(n_explicit_pure_repost)
        FILTER (WHERE actor_id = 'elon_musk')
        AS musk_n_explicit_pure_repost,

    MAX(n_posts_in_archive)
        FILTER (WHERE actor_id = 'donald_trump')
        AS trump_n_posts_in_archive,

    MAX(n_explicit_crypto_posts)
        FILTER (WHERE actor_id = 'donald_trump')
        AS trump_n_explicit_crypto_posts,

    MAX(n_explicit_own_or_comment_text)
        FILTER (WHERE actor_id = 'donald_trump')
        AS trump_n_explicit_own_or_comment_text,

    MAX(n_explicit_pure_repost)
        FILTER (WHERE actor_id = 'donald_trump')
        AS trump_n_explicit_pure_repost

FROM text_daily_social

GROUP BY
    boundary_utc,
    modelling_period;

-- ============================================================
-- 14. ADD SENTIMENT / TEXT FEATURES TO DAILY PREDICTORS
-- Keeps one row per crypto asset + prediction boundary
-- ============================================================

CREATE OR REPLACE VIEW integrated_daily_predictors_with_text AS

SELECT
    p.*,

    -- ========================================================
    -- TEXT DATASET STATUS
    -- ========================================================

    COALESCE(
        target_text.modelling_period,
        general_text.modelling_period,
        social.modelling_period
    ) AS text_modelling_period,


    -- ========================================================
    -- BTC / ETH TARGET-SPECIFIC TEXT FEATURES
    -- ========================================================

    target_text.target_text_n_documents,
    target_text.target_text_n_scored,
    target_text.target_text_n_positive,
    target_text.target_text_n_negative,
    target_text.target_text_n_neutral,
    target_text.target_text_n_unclear,
    target_text.target_text_n_not_processed,
    target_text.target_text_n_failed_processing,
    target_text.target_text_share_positive,
    target_text.target_text_share_negative,
    target_text.target_text_net_tone,


    -- ========================================================
    -- GENERAL CRYPTO TEXT FEATURES
    -- ========================================================

    general_text.general_text_n_documents,
    general_text.general_text_n_scored,
    general_text.general_text_n_positive,
    general_text.general_text_n_negative,
    general_text.general_text_n_neutral,
    general_text.general_text_n_unclear,
    general_text.general_text_n_not_processed,
    general_text.general_text_n_failed_processing,
    general_text.general_text_share_positive,
    general_text.general_text_share_negative,
    general_text.general_text_net_tone,


    -- ========================================================
    -- ELON MUSK SOCIAL ACTIVITY
    -- ========================================================

    social.musk_n_posts_in_archive,
    social.musk_n_explicit_crypto_posts,
    social.musk_n_explicit_own_or_comment_text,
    social.musk_n_explicit_pure_repost,


    -- ========================================================
    -- DONALD TRUMP SOCIAL ACTIVITY
    -- ========================================================

    social.trump_n_posts_in_archive,
    social.trump_n_explicit_crypto_posts,
    social.trump_n_explicit_own_or_comment_text,
    social.trump_n_explicit_pure_repost

FROM integrated_daily_predictors p

LEFT JOIN text_daily_target_aggregated target_text
    ON target_text.boundary_utc =
        (p.prediction_time_utc AT TIME ZONE 'UTC')::date
    AND target_text.target = p.crypto_asset

LEFT JOIN text_daily_general_aggregated general_text
    ON general_text.boundary_utc =
        (p.prediction_time_utc AT TIME ZONE 'UTC')::date

LEFT JOIN text_daily_social_aggregated social
    ON social.boundary_utc =
        (p.prediction_time_utc AT TIME ZONE 'UTC')::date;

-- ============================================================
-- 15. REBUILD FINAL INTEGRATED DATASET WITH TEXT FEATURES
-- Predictors + sentiment/text + future outcomes
-- ============================================================

DROP VIEW IF EXISTS integrated_daily_dataset;

CREATE VIEW integrated_daily_dataset AS

SELECT
    p.*,

    -- ========================================================
    -- FUTURE OUTCOMES / TARGETS
    -- NOT PREDICTOR VARIABLES
    -- ========================================================

    ct.target_end_1d_utc,
    ct.target_end_7d_utc,
    ct.target_end_30d_utc,

    ct.future_price_1d,
    ct.future_price_7d,
    ct.future_price_30d,

    ct.target_1d,
    ct.target_7d,
    ct.target_30d

FROM integrated_daily_predictors_with_text p

JOIN crypto_targets ct
    ON p.crypto_asset_id = ct.asset_id
    AND p.prediction_time_utc = ct.prediction_time_utc;


-- ============================================================
-- PERIOD INTEGRATION
-- Exact Monday UTC boundary joins; crypto period labels prevail.
-- Future outcomes are added only in the final dataset views.
-- Period, text_coverage, asset identifiers and prediction timestamps
-- are metadata; they are not automatically model features.
-- ============================================================

CREATE OR REPLACE VIEW integrated_weekly_predictors AS

SELECT
    c.asset_id AS crypto_asset_id,
    a.symbol AS crypto_asset,
    c.prediction_time_utc,
    c.period,
    c.n_candles,
    c.reference_price AS crypto_reference_price,
    c.past_return,
    c.realized_volatility,
    c.volume_quote,

    e.aapl_session_date,
    e.aapl_return,
    e.aapl_volatility,
    e.aapl_n_sessions,
    e.msft_session_date,
    e.msft_return,
    e.msft_volatility,
    e.msft_n_sessions,
    e.nvda_session_date,
    e.nvda_return,
    e.nvda_volatility,
    e.nvda_n_sessions,
    e.spy_session_date,
    e.spy_return,
    e.spy_volatility,
    e.spy_n_sessions,

    t.text_coverage,
    t.target_text_n_documents,
    t.target_text_n_scored,
    t.target_text_n_positive,
    t.target_text_n_negative,
    t.target_text_n_neutral,
    t.target_text_n_unclear,
    t.target_text_n_not_processed,
    t.target_text_share_positive,
    t.target_text_share_negative,
    t.target_text_net_tone,
    t.general_text_n_documents,
    t.general_text_n_scored,
    t.general_text_n_positive,
    t.general_text_n_negative,
    t.general_text_n_neutral,
    t.general_text_n_unclear,
    t.general_text_n_not_processed,
    t.general_text_share_positive,
    t.general_text_share_negative,
    t.general_text_net_tone,
    t.musk_n_posts_in_archive,
    t.musk_n_explicit_crypto_posts,
    t.musk_n_explicit_own_or_comment_text,
    t.trump_n_posts_in_archive,
    t.trump_n_explicit_crypto_posts,
    t.trump_n_explicit_own_or_comment_text

FROM crypto_period_targets c

JOIN assets a
    ON a.asset_id = c.asset_id
    AND a.asset_type = 'crypto'

JOIN equity_period_features e
    ON e.frequency = c.frequency
    AND e.prediction_time_utc = c.prediction_time_utc

JOIN text_period_features t
    ON t.frequency = c.frequency
    AND t.asset_id = c.asset_id
    AND t.prediction_time_utc = c.prediction_time_utc

WHERE c.frequency = 'weekly';


CREATE OR REPLACE VIEW integrated_weekly_dataset AS

SELECT
    p.*,
    c.target_end_utc,
    c.future_price,
    c.target

FROM integrated_weekly_predictors p

JOIN crypto_period_targets c
    ON c.asset_id = p.crypto_asset_id
    AND c.prediction_time_utc = p.prediction_time_utc
    AND c.frequency = 'weekly';


CREATE OR REPLACE VIEW integrated_biweekly_predictors AS

SELECT
    c.asset_id AS crypto_asset_id,
    a.symbol AS crypto_asset,
    c.prediction_time_utc,
    c.period,
    c.n_candles,
    c.reference_price AS crypto_reference_price,
    c.past_return,
    c.realized_volatility,
    c.volume_quote,

    e.aapl_session_date,
    e.aapl_return,
    e.aapl_volatility,
    e.aapl_n_sessions,
    e.msft_session_date,
    e.msft_return,
    e.msft_volatility,
    e.msft_n_sessions,
    e.nvda_session_date,
    e.nvda_return,
    e.nvda_volatility,
    e.nvda_n_sessions,
    e.spy_session_date,
    e.spy_return,
    e.spy_volatility,
    e.spy_n_sessions,

    t.text_coverage,
    t.target_text_n_documents,
    t.target_text_n_scored,
    t.target_text_n_positive,
    t.target_text_n_negative,
    t.target_text_n_neutral,
    t.target_text_n_unclear,
    t.target_text_n_not_processed,
    t.target_text_share_positive,
    t.target_text_share_negative,
    t.target_text_net_tone,
    t.general_text_n_documents,
    t.general_text_n_scored,
    t.general_text_n_positive,
    t.general_text_n_negative,
    t.general_text_n_neutral,
    t.general_text_n_unclear,
    t.general_text_n_not_processed,
    t.general_text_share_positive,
    t.general_text_share_negative,
    t.general_text_net_tone,
    t.musk_n_posts_in_archive,
    t.musk_n_explicit_crypto_posts,
    t.musk_n_explicit_own_or_comment_text,
    t.trump_n_posts_in_archive,
    t.trump_n_explicit_crypto_posts,
    t.trump_n_explicit_own_or_comment_text

FROM crypto_period_targets c

JOIN assets a
    ON a.asset_id = c.asset_id
    AND a.asset_type = 'crypto'

JOIN equity_period_features e
    ON e.frequency = c.frequency
    AND e.prediction_time_utc = c.prediction_time_utc

JOIN text_period_features t
    ON t.frequency = c.frequency
    AND t.asset_id = c.asset_id
    AND t.prediction_time_utc = c.prediction_time_utc

WHERE c.frequency = 'biweekly';


CREATE OR REPLACE VIEW integrated_biweekly_dataset AS

SELECT
    p.*,
    c.target_end_utc,
    c.future_price,
    c.target

FROM integrated_biweekly_predictors p

JOIN crypto_period_targets c
    ON c.asset_id = p.crypto_asset_id
    AND c.prediction_time_utc = p.prediction_time_utc
    AND c.frequency = 'biweekly';

COMMIT;