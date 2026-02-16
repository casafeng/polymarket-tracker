#!/usr/bin/env python3
"""
Analyze trading data using OpenRouter API with open-source models.
Usage:
  export OPENROUTER_API_KEY="sk-or-v1-..."
  python analyze_with_llm.py
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "meta-llama/llama-3.1-70b-instruct"

PROMPT_FILE = Path("LLM_ANALYSIS_PROMPT.md")
DATA_FILE = Path("analysis_ready.csv")
OUTPUT_FILE = Path("llm_analysis_report.md")


def load_analysis_prompt() -> str:
    if not PROMPT_FILE.exists():
        print(f"Error: {PROMPT_FILE} not found")
        sys.exit(1)
    return PROMPT_FILE.read_text(encoding="utf-8")


def load_data_summary() -> tuple[str, pd.DataFrame]:
    if not DATA_FILE.exists():
        print(f"Error: {DATA_FILE} not found. Run generate_analysis_ready.py first.")
        sys.exit(1)

    df = pd.read_csv(DATA_FILE)
    total_trades = len(df)
    asset_counts = df["asset"].value_counts().to_dict() if "asset" in df else {}
    side_counts = df["side"].value_counts().to_dict() if "side" in df else {}

    avg_buy = df[df["side"] == "BUY"]["trade_price"].mean() if "side" in df and "trade_price" in df else float("nan")
    avg_sell = df[df["side"] == "SELL"]["trade_price"].mean() if "side" in df and "trade_price" in df else float("nan")

    returns_1m = df["return_1m_pct"].dropna() if "return_1m_pct" in df else pd.Series(dtype=float)
    returns_5m = df["return_5m_pct"].dropna() if "return_5m_pct" in df else pd.Series(dtype=float)
    returns_15m = df["return_15m_pct"].dropna() if "return_15m_pct" in df else pd.Series(dtype=float)

    buy_df = df[(df.get("side") == "BUY") & df.get("return_1m_pct").notna()] if "return_1m_pct" in df else pd.DataFrame()
    sell_df = df[(df.get("side") == "SELL") & df.get("return_1m_pct").notna()] if "return_1m_pct" in df else pd.DataFrame()

    sample_cols = [c for c in ["trade_time", "asset", "side", "trade_price", "spot_at_trade", "return_1m_pct"] if c in df.columns]
    sample_text = df[sample_cols].head(5).to_string(index=False) if sample_cols else "No sample columns available"

    summary = f"""
# Dataset Summary

## Basic Statistics
- Total Trades: {total_trades:,}
- Date Range: {df['trade_time'].min() if 'trade_time' in df else 'N/A'} to {df['trade_time'].max() if 'trade_time' in df else 'N/A'}
- Assets Traded: {asset_counts}
- Trade Direction: {side_counts}

## Entry/Exit Probabilities
- Average BUY Price: {avg_buy:.4f}
- Average SELL Price: {avg_sell:.4f}
- Buy/Sell Spread: {abs(avg_sell - avg_buy):.4f}

## Forward Returns Coverage
- 1-minute returns: {len(returns_1m):,} trades ({(len(returns_1m)/total_trades*100 if total_trades else 0):.1f}%)
- 5-minute returns: {len(returns_5m):,} trades ({(len(returns_5m)/total_trades*100 if total_trades else 0):.1f}%)
- 15-minute returns: {len(returns_15m):,} trades ({(len(returns_15m)/total_trades*100 if total_trades else 0):.1f}%)

## Performance Metrics
- 1m Returns: mean={returns_1m.mean():.4f}%, std={returns_1m.std():.4f}%
- 5m Returns: mean={returns_5m.mean():.4f}%, std={returns_5m.std():.4f}%
- 15m Returns: mean={returns_15m.mean():.4f}%, std={returns_15m.std():.4f}%

## Directional Bias
- BUY trades with 1m data: {len(buy_df):,} | avg 1m return: {buy_df['return_1m_pct'].mean() if not buy_df.empty else float('nan'):.4f}%
- SELL trades with 1m data: {len(sell_df):,} | avg 1m return: {sell_df['return_1m_pct'].mean() if not sell_df.empty else float('nan'):.4f}%

## Sample Trades (First 5)
{sample_text}

## Data Quality
- Trades with spot at trade: {int(df['spot_at_trade'].notna().sum()) if 'spot_at_trade' in df else 0:,}
- Trades with 1m forward: {int(df['spot_1m_later'].notna().sum()) if 'spot_1m_later' in df else 0:,}
- Trades with 15m forward: {int(df['spot_15m_later'].notna().sum()) if 'spot_15m_later' in df else 0:,}
"""
    return summary, df


def analyze_with_openrouter(model: str, timeout_s: int) -> str | None:
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        print("Error: OPENROUTER_API_KEY is not set")
        print("Get one at https://openrouter.ai/keys and export it in your shell")
        return None

    prompt_template = load_analysis_prompt()
    data_summary, df = load_data_summary()

    full_prompt = f"""{prompt_template}

---

{data_summary}

---

Instructions:
Use this dataset to deliver a data-driven strategy analysis covering:
1. Entry/exit probability patterns
2. Timing and execution behavior
3. Per-asset behavior (BTC/ETH/SOL/XRP)
4. Profitability estimation and caveats
5. Strategy classification and confidence
"""

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Title": "Polymarket Trader Analysis",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": full_prompt}],
        "max_tokens": 8000,
        "temperature": 0.3,
    }

    print(f"Analyzing with model: {model}")
    print(f"Dataset rows: {len(df):,}")
    print(f"Prompt length: {len(full_prompt):,} chars")

    try:
        response = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=timeout_s)
    except requests.exceptions.Timeout:
        print(f"Error: request timed out after {timeout_s}s")
        return None
    except Exception as exc:
        print(f"Error sending request: {exc}")
        return None

    if response.status_code != 200:
        print(f"Error: HTTP {response.status_code}")
        print(response.text)
        return None

    data = response.json()
    try:
        analysis = data["choices"][0]["message"]["content"]
    except Exception:
        print("Error: unexpected response format")
        print(data)
        return None

    OUTPUT_FILE.write_text(
        "\n".join(
            [
                "# Polymarket Trading Strategy Analysis",
                "",
                "**Trader**: degennn101 (0xd22fe754ca07773654455b56b4b7cbb236191cdd)",
                f"**Model**: {model}",
                f"**Generated**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                f"**Dataset**: {len(df):,} rows from analysis_ready.csv",
                "",
                "---",
                "",
                analysis,
            ]
        ),
        encoding="utf-8",
    )

    print(f"Done. Wrote {OUTPUT_FILE}")
    return analysis


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze polymarket dataset with OpenRouter LLM")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="OpenRouter model id")
    parser.add_argument("--timeout", type=int, default=180, help="HTTP timeout seconds")
    args = parser.parse_args()

    analysis = analyze_with_openrouter(args.model, args.timeout)
    if analysis is None:
        sys.exit(1)


if __name__ == "__main__":
    main()
