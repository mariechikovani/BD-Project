CREATE TABLE assets (
    asset_id SERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL UNIQUE,
    asset_name VARCHAR(100),
    asset_type VARCHAR(20) NOT NULL
);

INSERT INTO assets (symbol, asset_name, asset_type)
VALUES
    ('BTC', 'Bitcoin', 'crypto'),
    ('ETH', 'Ethereum', 'crypto'),
    ('AAPL', 'Apple', 'equity'),
    ('MSFT', 'Microsoft', 'equity'),
    ('NVDA', 'NVIDIA', 'equity'),
    ('SPY', 'SPDR S&P 500 ETF Trust', 'benchmark');