-- ============================================================
-- DATABASE VALIDATION
-- ============================================================


-- ============================================================
-- 1. EQUITY ROW COUNTS
-- ============================================================

SELECT COUNT(*) AS equity_observation_rows
FROM equity_observations;

SELECT COUNT(*) AS equity_feature_rows
FROM equity_features;


-- ============================================================
-- 2. EQUITY JOIN CHECK
-- ============================================================

SELECT
    a.symbol,
    eo.session_date,
    eo.adjusted_close,
    ef.daily_return,
    ef.volatility_20d,
    ef.available_at_utc AT TIME ZONE 'UTC' AS available_at_utc
FROM equity_observations eo
JOIN equity_features ef
    ON eo.asset_id = ef.asset_id
    AND eo.session_date = ef.session_date
JOIN assets a
    ON eo.asset_id = a.asset_id
ORDER BY a.symbol, eo.session_date
LIMIT 10;

-- ============================================================
-- 3. CRYPTO ROW COUNTS
-- ============================================================

SELECT COUNT(*) AS crypto_observation_rows
FROM crypto_observations;

SELECT COUNT(*) AS crypto_target_rows
FROM crypto_targets;


-- ============================================================
-- 4. CRYPTO JOIN CHECK
-- ============================================================

SELECT
    a.symbol,
    co.period_end_utc AT TIME ZONE 'UTC' AS period_end_utc,
    co.close_price,
    ct.prediction_time_utc AT TIME ZONE 'UTC' AS prediction_time_utc,
    ct.reference_price,
    ct.target_1d,
    ct.target_7d,
    ct.target_30d
FROM crypto_observations co
JOIN crypto_targets ct
    ON co.asset_id = ct.asset_id
    AND co.period_end_utc = ct.prediction_time_utc
JOIN assets a
    ON co.asset_id = a.asset_id
ORDER BY a.symbol, ct.prediction_time_utc
LIMIT 10;

-- ============================================================
-- SENTIMENT / TEXT PIPELINE VALIDATION
-- ============================================================


-- 1. TEXT TABLE ROW COUNTS
SELECT 'text_event_references' AS table_name, COUNT(*) AS rows
FROM text_event_references

UNION ALL

SELECT 'text_event_targets', COUNT(*)
FROM text_event_targets

UNION ALL

SELECT 'text_sentiment_annotations', COUNT(*)
FROM text_sentiment_annotations

UNION ALL

SELECT 'text_daily_features', COUNT(*)
FROM text_daily_features

UNION ALL

SELECT 'text_daily_social', COUNT(*)
FROM text_daily_social;


-- 2. DAILY TEXT FEATURES BY MODELLING PERIOD
SELECT
    modelling_period,
    COUNT(*) AS rows
FROM text_daily_features
GROUP BY modelling_period
ORDER BY modelling_period;


-- 3. DAILY SOCIAL FEATURES BY MODELLING PERIOD
SELECT
    modelling_period,
    COUNT(*) AS rows
FROM text_daily_social
GROUP BY modelling_period
ORDER BY modelling_period;


-- 4. DAILY TEXT FEATURES BY TARGET
SELECT
    target,
    COUNT(*) AS rows
FROM text_daily_features
GROUP BY target
ORDER BY target;


-- 5. CHECK DAILY TEXT DUPLICATES
SELECT COUNT(*) AS duplicate_daily_text_keys
FROM (
    SELECT
        boundary_utc,
        channel,
        actor_type,
        target,
        content_group,
        COUNT(*) AS row_count
    FROM text_daily_features
    GROUP BY
        boundary_utc,
        channel,
        actor_type,
        target,
        content_group
    HAVING COUNT(*) > 1
) duplicates;


-- 6. CHECK DAILY SOCIAL DUPLICATES
SELECT COUNT(*) AS duplicate_daily_social_keys
FROM (
    SELECT
        boundary_utc,
        actor_id,
        COUNT(*) AS row_count
    FROM text_daily_social
    GROUP BY
        boundary_utc,
        actor_id
    HAVING COUNT(*) > 1
) duplicates;