# Polymarket Analysis Export Package

Generated from local `tracker.db` for wallet `0xd22fe754ca07773654455b56b4b7cbb236191cdd`.

## Files
- `trades_export.csv`
- `prices_export.csv`
- `markets_export.csv`
- `data_summary.json`
- `LLM_ANALYSIS_PROMPT.md`

## Notes
- `trade_price` is Polymarket outcome price (implied probability, 0-1 scale).
- `market_id` in trades is normalized as `ASSET_conditionId`.
- `markets_export.csv` stores raw `conditionId` as `market_id`.
