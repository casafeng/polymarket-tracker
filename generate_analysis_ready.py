#!/usr/bin/env python3
"""
Generate analysis-ready CSV by joining trades with nearest asset spot prices
and computing forward returns (1m, 5m, 15m).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd


DB_PATH = Path("tracker.db")
OUTPUT_CSV = Path("analysis_ready.csv")


def load_trades(conn: sqlite3.Connection) -> pd.DataFrame:
    query = """
        SELECT
            datetime(t.timestamp) AS trade_time,
            t.timestamp AS trade_timestamp_raw,
            CASE
                WHEN t.market_id LIKE 'BTC_%' THEN 'BTC'
                WHEN t.market_id LIKE 'ETH_%' THEN 'ETH'
                WHEN t.market_id LIKE 'SOL_%' THEN 'SOL'
                WHEN t.market_id LIKE 'XRP_%' THEN 'XRP'
                ELSE 'UNKNOWN'
            END AS asset,
            t.market_id,
            COALESCE(m.title, 'Unknown Market') AS market_question,
            t.side,
            t.size,
            t.price AS trade_price,
            t.transaction_hash
        FROM trades t
        LEFT JOIN markets m
          ON m.market_id = CASE
            WHEN instr(t.market_id, '_') > 0 THEN substr(t.market_id, instr(t.market_id, '_') + 1)
            ELSE t.market_id
          END
        ORDER BY t.timestamp
    """
    return pd.read_sql_query(query, conn, parse_dates=["trade_timestamp_raw"])


def load_prices(conn: sqlite3.Connection) -> pd.DataFrame:
    query = """
        SELECT
            timestamp,
            source,
            CASE
                WHEN source LIKE 'coinbase_%' THEN upper(replace(source, 'coinbase_', ''))
                WHEN source LIKE 'polymarket_rtds_%' THEN upper(replace(source, 'polymarket_rtds_', ''))
                ELSE source
            END AS asset,
            price
        FROM btc_prices
        ORDER BY timestamp
    """
    return pd.read_sql_query(query, conn, parse_dates=["timestamp"])


def add_price_features_for_asset(trades: pd.DataFrame, prices: pd.DataFrame, asset: str) -> pd.DataFrame:
    asset_trades = trades[trades["asset"] == asset].copy()
    if asset_trades.empty:
        return asset_trades

    asset_prices = prices[prices["asset"] == asset].copy()
    if asset_prices.empty:
        # Keep rows but with NA price features
        for col in ["spot_at_trade", "spot_1m_later", "spot_5m_later", "spot_15m_later", "return_1m_pct", "return_5m_pct", "return_15m_pct"]:
            asset_trades[col] = pd.NA
        return asset_trades

    asset_trades = asset_trades.sort_values("trade_timestamp_raw")
    asset_prices = asset_prices.sort_values("timestamp")

    # Nearest spot at trade time within 5s tolerance.
    at_trade = pd.merge_asof(
        asset_trades,
        asset_prices[["timestamp", "price"]],
        left_on="trade_timestamp_raw",
        right_on="timestamp",
        direction="nearest",
        tolerance=pd.Timedelta(seconds=5),
    )
    at_trade = at_trade.rename(columns={"price": "spot_at_trade"})

    # Forward spots via first price at/after t+window.
    for minutes, col in [(1, "spot_1m_later"), (5, "spot_5m_later"), (15, "spot_15m_later")]:
        target_times = at_trade[["trade_timestamp_raw"]].copy()
        target_times["target_time"] = target_times["trade_timestamp_raw"] + pd.Timedelta(minutes=minutes)
        target_times = target_times.reset_index().rename(columns={"index": "_idx"})

        forward = pd.merge_asof(
            target_times.sort_values("target_time"),
            asset_prices[["timestamp", "price"]].sort_values("timestamp"),
            left_on="target_time",
            right_on="timestamp",
            direction="forward",
        )
        at_trade[col] = forward.sort_values("_idx")["price"].values

    # Returns (%), only when both spots exist.
    at_trade["return_1m_pct"] = ((at_trade["spot_1m_later"] - at_trade["spot_at_trade"]) / at_trade["spot_at_trade"]) * 100
    at_trade["return_5m_pct"] = ((at_trade["spot_5m_later"] - at_trade["spot_at_trade"]) / at_trade["spot_at_trade"]) * 100
    at_trade["return_15m_pct"] = ((at_trade["spot_15m_later"] - at_trade["spot_at_trade"]) / at_trade["spot_at_trade"]) * 100

    return at_trade.drop(columns=["timestamp"], errors="ignore")


def generate_analysis_ready() -> pd.DataFrame:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    print("Connecting to database...")
    conn = sqlite3.connect(str(DB_PATH))
    try:
        print("Loading trades...")
        trades = load_trades(conn)
        print("Loading prices...")
        prices = load_prices(conn)
    finally:
        conn.close()

    print(f"Loaded {len(trades)} trades and {len(prices)} price points")

    assets = ["BTC", "ETH", "SOL", "XRP"]
    parts = []
    for asset in assets:
        print(f"Processing {asset}...")
        parts.append(add_price_features_for_asset(trades, prices, asset))

    # Keep any unknown-asset trades without spot features (rare).
    unknown = trades[~trades["asset"].isin(assets)].copy()
    if not unknown.empty:
        for col in ["spot_at_trade", "spot_1m_later", "spot_5m_later", "spot_15m_later", "return_1m_pct", "return_5m_pct", "return_15m_pct"]:
            unknown[col] = pd.NA
        parts.append(unknown)

    result = pd.concat(parts, ignore_index=True).sort_values("trade_timestamp_raw").reset_index(drop=True)

    result = result[
        [
            "trade_time",
            "asset",
            "market_id",
            "market_question",
            "side",
            "size",
            "trade_price",
            "spot_at_trade",
            "spot_1m_later",
            "spot_5m_later",
            "spot_15m_later",
            "return_1m_pct",
            "return_5m_pct",
            "return_15m_pct",
            "transaction_hash",
        ]
    ]

    result.to_csv(OUTPUT_CSV, index=False)

    print(f"\nGenerated {OUTPUT_CSV}")
    print(f"Rows: {len(result)}")
    print(f"Columns: {len(result.columns)}")
    print("Coverage:")
    print(f"  spot_at_trade: {int(result['spot_at_trade'].notna().sum())}")
    print(f"  spot_1m_later: {int(result['spot_1m_later'].notna().sum())}")
    print(f"  spot_5m_later: {int(result['spot_5m_later'].notna().sum())}")
    print(f"  spot_15m_later: {int(result['spot_15m_later'].notna().sum())}")

    return result


if __name__ == "__main__":
    generate_analysis_ready()
