-- ============================================================
-- DATABASE VALIDATION
-- ============================================================

\set ON_ERROR_STOP on

BEGIN;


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


-- ============================================================
-- PERIOD INTEGRATION VALIDATION
-- ============================================================

SELECT
    frequency,
    COUNT(*) AS crypto_target_rows
FROM crypto_period_targets
GROUP BY frequency
ORDER BY frequency;

SELECT
    frequency,
    COUNT(*) AS equity_feature_rows
FROM equity_period_features
GROUP BY frequency
ORDER BY frequency;

SELECT
    frequency,
    COUNT(*) AS text_feature_rows
FROM text_period_features
GROUP BY frequency
ORDER BY frequency;

SELECT
    'weekly' AS frequency,
    crypto_asset,
    period,
    COUNT(*) AS rows
FROM integrated_weekly_dataset
GROUP BY crypto_asset, period

UNION ALL

SELECT
    'biweekly',
    crypto_asset,
    period,
    COUNT(*)
FROM integrated_biweekly_dataset
GROUP BY crypto_asset, period

ORDER BY frequency, crypto_asset, period;

SELECT
    frequency,
    COUNT(*) AS unmatched_crypto_rows
FROM (
    SELECT c.frequency
    FROM crypto_period_targets c
    LEFT JOIN equity_period_features e
        ON e.frequency = c.frequency
        AND e.prediction_time_utc = c.prediction_time_utc
    LEFT JOIN text_period_features t
        ON t.frequency = c.frequency
        AND t.asset_id = c.asset_id
        AND t.prediction_time_utc = c.prediction_time_utc
    WHERE e.prediction_time_utc IS NULL
       OR t.asset_id IS NULL
) unmatched
GROUP BY frequency
ORDER BY frequency;

SELECT
    'weekly' AS frequency,
    COUNT(*) AS duplicate_prediction_keys
FROM (
    SELECT crypto_asset, prediction_time_utc
    FROM integrated_weekly_dataset
    GROUP BY crypto_asset, prediction_time_utc
    HAVING COUNT(*) > 1
) duplicates

UNION ALL

SELECT
    'biweekly',
    COUNT(*)
FROM (
    SELECT crypto_asset, prediction_time_utc
    FROM integrated_biweekly_dataset
    GROUP BY crypto_asset, prediction_time_utc
    HAVING COUNT(*) > 1
) duplicates;

DO $$
DECLARE
    frequency_count RECORD;
BEGIN
    IF (
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_type = 'BASE TABLE'
    ) <> 13 THEN
        RAISE EXCEPTION 'Midterm schema must contain exactly 13 base tables';
    END IF;

    IF (
        SELECT COUNT(*)
        FROM information_schema.views
        WHERE table_schema = 'public'
    ) <> 11 THEN
        RAISE EXCEPTION 'Midterm schema must contain exactly 11 views';
    END IF;

    IF EXISTS (
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name ~ '_v2$'
        UNION ALL
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'public'
          AND table_name ~ '_v2$'
    ) THEN
        RAISE EXCEPTION 'Part 2 _v2 objects are present in the midterm schema';
    END IF;

    IF (SELECT COUNT(*) FROM integrated_daily_dataset) <> 2192 THEN
        RAISE EXCEPTION 'Daily integrated dataset must contain 2192 rows';
    END IF;
    IF (
        SELECT COUNT(*)
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'integrated_daily_dataset'
    ) <> 70 THEN
        RAISE EXCEPTION 'Daily integrated dataset must contain 70 columns';
    END IF;
    IF EXISTS (
        SELECT crypto_asset
        FROM integrated_daily_dataset
        GROUP BY crypto_asset
        HAVING COUNT(*) <> 1096
        UNION ALL
        SELECT expected_asset
        FROM (VALUES ('BTC'), ('ETH')) AS expected(expected_asset)
        WHERE NOT EXISTS (
            SELECT 1
            FROM integrated_daily_dataset actual
            WHERE actual.crypto_asset = expected.expected_asset
        )
    ) THEN
        RAISE EXCEPTION 'Daily integrated asset counts are incorrect';
    END IF;
    IF EXISTS (
        SELECT crypto_asset, prediction_time_utc
        FROM integrated_daily_dataset
        GROUP BY crypto_asset, prediction_time_utc
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION 'Daily integrated dataset contains duplicate prediction keys';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM integrated_daily_dataset
        WHERE aapl_session_date IS NULL
           OR msft_session_date IS NULL
           OR nvda_session_date IS NULL
           OR spy_session_date IS NULL
           OR target_end_1d_utc IS NULL
           OR target_end_7d_utc IS NULL
           OR target_end_30d_utc IS NULL
           OR future_price_1d IS NULL
           OR future_price_7d IS NULL
           OR future_price_30d IS NULL
           OR target_1d IS NULL
           OR target_7d IS NULL
           OR target_30d IS NULL
    ) THEN
        RAISE EXCEPTION 'Daily integrated dataset has missing equity context or outcomes';
    END IF;

    IF (
        SELECT COUNT(*)
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name IN (
              'integrated_weekly_predictors',
              'integrated_biweekly_predictors'
          )
    ) <> 104 THEN
        RAISE EXCEPTION 'Period predictor views must have 52 columns each';
    END IF;
    IF (
        SELECT COUNT(*)
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name IN (
              'integrated_weekly_dataset',
              'integrated_biweekly_dataset'
          )
    ) <> 110 THEN
        RAISE EXCEPTION 'Period final views must have 55 columns each';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.crypto_period_targets'::regclass
          AND conname = 'crypto_period_targets_volatility_finite_nonnegative_check'
    ) OR NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.crypto_period_targets'::regclass
          AND conname = 'crypto_period_targets_horizon_seconds_check'
    ) OR NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.equity_period_features'::regclass
          AND conname = 'equity_period_features_volatility_finite_nonnegative_check'
    ) OR NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.equity_features'::regclass
          AND conname = 'equity_features_volatility_finite_nonnegative_check'
    ) THEN
        RAISE EXCEPTION 'One or more required finite volatility/horizon constraints are absent';
    END IF;

    IF (
        SELECT COUNT(*)
        FROM crypto_period_targets
        WHERE frequency = 'weekly'
    ) <> 312 OR (
        SELECT COUNT(*)
        FROM crypto_period_targets
        WHERE frequency = 'biweekly'
    ) <> 156 OR (
        SELECT COUNT(*)
        FROM equity_period_features
        WHERE frequency = 'weekly'
    ) <> 156 OR (
        SELECT COUNT(*)
        FROM equity_period_features
        WHERE frequency = 'biweekly'
    ) <> 78 OR (
        SELECT COUNT(*)
        FROM text_period_features
        WHERE frequency = 'weekly'
    ) <> 312 OR (
        SELECT COUNT(*)
        FROM text_period_features
        WHERE frequency = 'biweekly'
    ) <> 156 THEN
        RAISE EXCEPTION 'Period source table counts are incorrect';
    END IF;

    IF (SELECT COUNT(*) FROM integrated_weekly_dataset) <> 312 THEN
        RAISE EXCEPTION 'Weekly integrated row count is not 312';
    END IF;
    IF (SELECT COUNT(*) FROM integrated_biweekly_dataset) <> 156 THEN
        RAISE EXCEPTION 'Bi-weekly integrated row count is not 156';
    END IF;
    IF (SELECT COUNT(*) FROM integrated_daily_dataset) <> 2192 THEN
        RAISE EXCEPTION 'Existing daily integrated row count changed';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM (
            VALUES
                ('weekly', 'BTC', 'development', 103),
                ('weekly', 'BTC', 'holdout_2025', 52),
                ('weekly', 'BTC', 'crosses_into_2025', 1),
                ('weekly', 'ETH', 'development', 103),
                ('weekly', 'ETH', 'holdout_2025', 52),
                ('weekly', 'ETH', 'crosses_into_2025', 1),
                ('biweekly', 'BTC', 'development', 51),
                ('biweekly', 'BTC', 'holdout_2025', 26),
                ('biweekly', 'BTC', 'crosses_into_2025', 1),
                ('biweekly', 'ETH', 'development', 51),
                ('biweekly', 'ETH', 'holdout_2025', 26),
                ('biweekly', 'ETH', 'crosses_into_2025', 1)
        ) expected(frequency, crypto_asset, period, expected_rows)
        LEFT JOIN (
            SELECT 'weekly' AS frequency, crypto_asset, period, COUNT(*) AS row_count
            FROM integrated_weekly_dataset
            GROUP BY crypto_asset, period
            UNION ALL
            SELECT 'biweekly', crypto_asset, period, COUNT(*)
            FROM integrated_biweekly_dataset
            GROUP BY crypto_asset, period
        ) actual
            USING (frequency, crypto_asset, period)
        WHERE COALESCE(actual.row_count, 0) <> expected.expected_rows
    ) THEN
        RAISE EXCEPTION 'Integrated period classification counts are incorrect';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM crypto_period_targets c
        LEFT JOIN equity_period_features e
            ON e.frequency = c.frequency
            AND e.prediction_time_utc = c.prediction_time_utc
        LEFT JOIN text_period_features t
            ON t.frequency = c.frequency
            AND t.asset_id = c.asset_id
            AND t.prediction_time_utc = c.prediction_time_utc
        WHERE e.prediction_time_utc IS NULL
           OR t.asset_id IS NULL
    ) OR EXISTS (
        SELECT 1
        FROM equity_period_features e
        LEFT JOIN crypto_period_targets c
            ON c.frequency = e.frequency
            AND c.prediction_time_utc = e.prediction_time_utc
        WHERE c.prediction_time_utc IS NULL
    ) OR EXISTS (
        SELECT 1
        FROM text_period_features t
        LEFT JOIN crypto_period_targets c
            ON c.frequency = t.frequency
            AND c.asset_id = t.asset_id
            AND c.prediction_time_utc = t.prediction_time_utc
        WHERE c.asset_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Period source keys do not match exactly';
    END IF;

    IF EXISTS (
        SELECT crypto_asset, prediction_time_utc
        FROM integrated_weekly_dataset
        GROUP BY crypto_asset, prediction_time_utc
        HAVING COUNT(*) > 1
        UNION ALL
        SELECT crypto_asset, prediction_time_utc
        FROM integrated_biweekly_dataset
        GROUP BY crypto_asset, prediction_time_utc
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION 'Integrated period datasets contain duplicate keys';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM integrated_weekly_dataset
        WHERE target_end_utc IS NULL OR future_price IS NULL OR target IS NULL
        UNION ALL
        SELECT 1
        FROM integrated_biweekly_dataset
        WHERE target_end_utc IS NULL OR future_price IS NULL OR target IS NULL
    ) THEN
        RAISE EXCEPTION 'A period crypto outcome is missing';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM crypto_period_targets
        WHERE EXTRACT(
            ISODOW FROM prediction_time_utc AT TIME ZONE 'UTC'
        ) <> 1
           OR (prediction_time_utc AT TIME ZONE 'UTC')::TIME <> TIME '00:00:00'
           OR EXTRACT(EPOCH FROM (target_end_utc - prediction_time_utc)) <>
                CASE frequency
                    WHEN 'weekly' THEN 604800
                    WHEN 'biweekly' THEN 1209600
                END
           OR period <> CASE
                WHEN target_end_utc <= TIMESTAMPTZ '2025-01-01 00:00:00+00'
                    THEN 'development'
                WHEN prediction_time_utc < TIMESTAMPTZ '2025-01-01 00:00:00+00'
                    THEN 'crosses_into_2025'
                ELSE 'holdout_2025'
            END
    ) THEN
        RAISE EXCEPTION 'Period prediction boundaries or horizons are invalid';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM equity_period_features
        WHERE aapl_session_date >= (prediction_time_utc AT TIME ZONE 'UTC')::DATE
           OR msft_session_date >= (prediction_time_utc AT TIME ZONE 'UTC')::DATE
           OR nvda_session_date >= (prediction_time_utc AT TIME ZONE 'UTC')::DATE
           OR spy_session_date >= (prediction_time_utc AT TIME ZONE 'UTC')::DATE
           OR period <> CASE
                WHEN prediction_time_utc < TIMESTAMPTZ '2025-01-01 00:00:00+00'
                    THEN 'development'
                ELSE 'holdout_2025'
           END
    ) THEN
        RAISE EXCEPTION 'Equity timing or boundary classification is invalid';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM text_period_features
        WHERE period <> CASE
                WHEN prediction_time_utc < TIMESTAMPTZ '2025-01-01 00:00:00+00'
                    THEN 'development'
                ELSE 'holdout_2025'
            END
           OR (
                text_coverage = 'not_labelled_in_midterm'
                AND (
                    target_text_net_tone IS NOT NULL
                    OR general_text_net_tone IS NOT NULL
                    OR musk_n_posts_in_archive IS NOT NULL
                    OR trump_n_posts_in_archive IS NOT NULL
                )
           )
    ) THEN
        RAISE EXCEPTION 'Text boundary classification or null coverage is invalid';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name IN (
              'integrated_weekly_predictors',
              'integrated_biweekly_predictors'
          )
          AND column_name IN ('target', 'target_end_utc', 'future_price')
    ) THEN
        RAISE EXCEPTION 'A future outcome field leaked into a predictor view';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM integrated_weekly_dataset d
        JOIN crypto_period_targets c
            ON c.frequency = 'weekly'
            AND c.asset_id = d.crypto_asset_id
            AND c.prediction_time_utc = d.prediction_time_utc
        JOIN text_period_features t
            ON t.frequency = c.frequency
            AND t.asset_id = c.asset_id
            AND t.prediction_time_utc = c.prediction_time_utc
        WHERE d.text_coverage IS DISTINCT FROM t.text_coverage
           OR d.target_text_net_tone IS DISTINCT FROM t.target_text_net_tone
    ) OR EXISTS (
        SELECT 1
        FROM integrated_biweekly_dataset d
        JOIN crypto_period_targets c
            ON c.frequency = 'biweekly'
            AND c.asset_id = d.crypto_asset_id
            AND c.prediction_time_utc = d.prediction_time_utc
        JOIN text_period_features t
            ON t.frequency = c.frequency
            AND t.asset_id = c.asset_id
            AND t.prediction_time_utc = c.prediction_time_utc
        WHERE d.text_coverage IS DISTINCT FROM t.text_coverage
           OR d.target_text_net_tone IS DISTINCT FROM t.target_text_net_tone
    ) THEN
        RAISE EXCEPTION 'Integrated views changed text coverage or missing values';
    END IF;

    FOR frequency_count IN
        SELECT frequency, expected_rows
        FROM (VALUES ('weekly', 312), ('biweekly', 156))
            AS counts(frequency, expected_rows)
    LOOP
        IF frequency_count.frequency = 'weekly' THEN
            IF (SELECT COUNT(*) FROM integrated_weekly_predictors)
                <> frequency_count.expected_rows THEN
                RAISE EXCEPTION 'Weekly predictor rows do not match target rows';
            END IF;
        ELSE
            IF (SELECT COUNT(*) FROM integrated_biweekly_predictors)
                <> frequency_count.expected_rows THEN
                RAISE EXCEPTION 'Bi-weekly predictor rows do not match target rows';
            END IF;
        END IF;
    END LOOP;

    RAISE NOTICE 'All automated midterm database validation checks passed.';
END;
$$;

COMMIT;