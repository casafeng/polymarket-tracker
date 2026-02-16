# Polymarket Trader Strategy Analysis Request

Analyze trader `degennn101` on Polymarket across BTC/ETH/SOL/XRP prediction markets.

## Files
- `trades_export.csv`: Trade-level data (timestamp, asset, market, side, size, probability price)
- `prices_export.csv`: Spot prices by asset and timestamp
- `markets_export.csv`: Market metadata (title/outcomes/asset)
- `data_summary.json`: Dataset stats and coverage

## Goals
1. Entry/exit probability behavior by asset
2. Position sizing behavior by asset and probability regime
3. Timing behavior within each 15-minute market window
4. Round-trip PnL approximation (BUY -> SELL in same market)
5. Cross-asset coordination/hedging patterns
6. Strategy classification (momentum / mean-reversion / value / market-making / hybrid)

## Required Outputs
- Executive summary with primary strategy hypothesis
- Per-asset evidence tables (BTC/ETH/SOL/XRP)
- Statistical checks (direction vs forward return, sizing vs confidence)
- Round-trip performance summary (count, avg hold time, avg PnL proxy)
- Clear caveats and confidence level
