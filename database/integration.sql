-- ============================================================
-- DAILY INTEGRATION
-- ============================================================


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
        cpb.prediction_time_utc::date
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
            cpb.prediction_time_utc::date - session_date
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
            cpb.prediction_time_utc::date - session_date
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
            cpb.prediction_time_utc::date - session_date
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
            cpb.prediction_time_utc::date - session_date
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
-- 9. FINAL INTEGRATED DAILY DATASET
-- Predictors + target outcomes
--
-- IMPORTANT:
-- integrated_daily_predictors remains the predictor-only view.
-- Future prices and target returns are attached here only as
-- outcome variables for modelling/evaluation.
-- ============================================================

CREATE OR REPLACE VIEW integrated_daily_dataset AS

SELECT
    p.*,

    -- ========================================================
    -- OUTCOMES / TARGETS
    -- NEVER USE THESE AS PREDICTORS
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

FROM integrated_daily_predictors p

JOIN crypto_targets ct
    ON p.crypto_asset_id = ct.asset_id
    AND p.prediction_time_utc = ct.prediction_time_utc;

-- ============================================================
-- 10. VALIDATE FINAL DATASET
-- ============================================================

SELECT
    COUNT(*) AS final_dataset_rows
FROM integrated_daily_dataset;


SELECT
    crypto_asset,
    COUNT(*) AS rows_per_asset
FROM integrated_daily_dataset
GROUP BY crypto_asset
ORDER BY crypto_asset;


SELECT
    COUNT(*) AS missing_target_rows
FROM integrated_daily_dataset
WHERE target_1d IS NULL
   OR target_7d IS NULL
   OR target_30d IS NULL;