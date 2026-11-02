-- ============================================================
-- PostgreSQL Relational Schema
-- ============================================================


-- ============================================================
-- 1. ASSETS
-- Master list of all equities, crypto assets and benchmarks
-- ============================================================

CREATE TABLE IF NOT EXISTS assets (
    asset_id SERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL UNIQUE,
    asset_name VARCHAR(100),
    asset_type VARCHAR(20) NOT NULL,

    CHECK (asset_type IN ('crypto', 'equity', 'benchmark'))
);


INSERT INTO assets (symbol, asset_name, asset_type)
VALUES
    ('BTC',  'Bitcoin',                'crypto'),
    ('ETH',  'Ethereum',               'crypto'),
    ('AAPL', 'Apple',                  'equity'),
    ('MSFT', 'Microsoft',              'equity'),
    ('NVDA', 'NVIDIA',                 'equity'),
    ('SPY',  'SPDR S&P 500 ETF Trust', 'benchmark')
ON CONFLICT (symbol) DO NOTHING;


-- ============================================================
-- 2. EQUITY OBSERVATIONS
-- Raw cleaned daily equity market observations
-- ============================================================

CREATE TABLE IF NOT EXISTS equity_observations (
    equity_observation_id BIGSERIAL PRIMARY KEY,

    asset_id INTEGER NOT NULL
        REFERENCES assets(asset_id),

    session_date DATE NOT NULL,

    open_price NUMERIC(20, 8) NOT NULL,
    high_price NUMERIC(20, 8) NOT NULL,
    low_price NUMERIC(20, 8) NOT NULL,
    close_price NUMERIC(20, 8) NOT NULL,
    adjusted_close NUMERIC(20, 8) NOT NULL,

    volume BIGINT NOT NULL,

    dividends NUMERIC(20, 8) NOT NULL DEFAULT 0,
    stock_splits NUMERIC(20, 8) NOT NULL DEFAULT 0,

    source VARCHAR(100) NOT NULL
        DEFAULT 'Yahoo Finance via yfinance',

    source_file VARCHAR(255),

    UNIQUE (asset_id, session_date),

    CHECK (open_price > 0),
    CHECK (high_price > 0),
    CHECK (low_price > 0),
    CHECK (close_price > 0),
    CHECK (adjusted_close > 0),
    CHECK (volume >= 0),

    CHECK (high_price >= low_price),
    CHECK (high_price >= open_price),
    CHECK (high_price >= close_price),
    CHECK (low_price <= open_price),
    CHECK (low_price <= close_price)
);

-- ============================================================
-- 3. EQUITY FEATURES
-- Daily equity predictors derived from cleaned market data
-- ============================================================

CREATE TABLE IF NOT EXISTS equity_features (
    asset_id INTEGER NOT NULL,
    session_date DATE NOT NULL,

    daily_return DOUBLE PRECISION,
    volatility_20d DOUBLE PRECISION,

    available_at_utc TIMESTAMPTZ NOT NULL,

    PRIMARY KEY (asset_id, session_date),

    FOREIGN KEY (asset_id, session_date)
        REFERENCES equity_observations (asset_id, session_date)
);

-- ============================================================
-- 4. CRYPTO OBSERVATIONS
-- Cleaned BTC and ETH daily Binance candles
-- ============================================================

CREATE TABLE IF NOT EXISTS crypto_observations (
    crypto_observation_id BIGSERIAL PRIMARY KEY,

    asset_id INTEGER NOT NULL
        REFERENCES assets(asset_id),

    source_symbol VARCHAR(20) NOT NULL,
    quote_currency VARCHAR(10) NOT NULL,

    candle_open_utc TIMESTAMPTZ NOT NULL,
    period_end_utc TIMESTAMPTZ NOT NULL,
    source_close_time_utc TIMESTAMPTZ NOT NULL,

    open_price NUMERIC(24, 8) NOT NULL,
    high_price NUMERIC(24, 8) NOT NULL,
    low_price NUMERIC(24, 8) NOT NULL,
    close_price NUMERIC(24, 8) NOT NULL,

    volume_base NUMERIC(30, 10) NOT NULL,
    volume_quote NUMERIC(30, 10) NOT NULL,
    trade_count BIGINT NOT NULL,

    source_file VARCHAR(255) NOT NULL,

    UNIQUE (asset_id, candle_open_utc),
    UNIQUE (asset_id, period_end_utc),

    CHECK (quote_currency = 'USDT'),

    CHECK (open_price > 0),
    CHECK (high_price > 0),
    CHECK (low_price > 0),
    CHECK (close_price > 0),

    CHECK (volume_base >= 0),
    CHECK (volume_quote >= 0),
    CHECK (trade_count >= 0),

    CHECK (high_price >= low_price),
    CHECK (high_price >= open_price),
    CHECK (high_price >= close_price),
    CHECK (low_price <= open_price),
    CHECK (low_price <= close_price),

    CHECK (
    EXTRACT(EPOCH FROM (period_end_utc - candle_open_utc)) = 86400
)
);

-- ============================================================
-- 5. CRYPTO TARGETS
-- Future BTC and ETH returns used only as prediction outcomes
-- ============================================================

CREATE TABLE IF NOT EXISTS crypto_targets (
    asset_id INTEGER NOT NULL
        REFERENCES assets(asset_id),

    source_symbol VARCHAR(20) NOT NULL,

    prediction_time_utc TIMESTAMPTZ NOT NULL,

    reference_price NUMERIC(24, 8) NOT NULL,

    target_end_1d_utc TIMESTAMPTZ NOT NULL,
    target_end_7d_utc TIMESTAMPTZ NOT NULL,
    target_end_30d_utc TIMESTAMPTZ NOT NULL,

    future_price_1d NUMERIC(24, 8),
    future_price_7d NUMERIC(24, 8),
    future_price_30d NUMERIC(24, 8),

    target_1d DOUBLE PRECISION,
    target_7d DOUBLE PRECISION,
    target_30d DOUBLE PRECISION,

    PRIMARY KEY (asset_id, prediction_time_utc),

    FOREIGN KEY (asset_id, prediction_time_utc)
        REFERENCES crypto_observations (asset_id, period_end_utc),

    CHECK (reference_price > 0),

    CHECK (
    EXTRACT(EPOCH FROM (
        target_end_1d_utc - prediction_time_utc
    )) = 86400
),

    CHECK (
    EXTRACT(EPOCH FROM (
        target_end_7d_utc - prediction_time_utc
    )) = 604800
),

    CHECK (
    EXTRACT(EPOCH FROM (
        target_end_30d_utc - prediction_time_utc
    )) = 2592000
)
);

-- ============================================================
-- 6. TEXT / EVENT REFERENCES
-- Structured references to news or social-media documents
-- Full text remains in MongoDB
-- ============================================================

CREATE TABLE IF NOT EXISTS text_event_references (
    text_event_id BIGSERIAL PRIMARY KEY,

    mongo_document_id VARCHAR(100) NOT NULL UNIQUE,

    dataset_version VARCHAR(50),

    published_at_utc TIMESTAMPTZ NOT NULL,

    asset_id INTEGER
        REFERENCES assets(asset_id),

    actor VARCHAR(100),
    source VARCHAR(100),

    relevance_status VARCHAR(50),
    exclusion_reason TEXT,

    sentiment_label VARCHAR(30),
    sentiment_score DOUBLE PRECISION,

    validated BOOLEAN NOT NULL DEFAULT FALSE,

    collection_complete BOOLEAN,

    CHECK (
        sentiment_label IS NULL
        OR sentiment_label IN (
            'positive',
            'negative',
            'neutral',
            'unclear'
        )
    )
);