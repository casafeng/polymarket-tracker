"""
Feature engineering for trader strategy analysis.
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from sqlalchemy import or_
from tracker.db import session_scope, Trade, BTCPrice, MarketPrice, OrderBookSnapshot
from tracker.logger import get_logger

logger = get_logger('analysis.features')


class FeatureEngine:
    """Compute features for trader strategy analysis."""
    
    def __init__(self, wallet: str):
        self.wallet = wallet
        self.trades_df = None
        self.btc_prices_df = None
        self.market_prices_df = None
    
    def load_data(self, crypto_asset: Optional[str] = None):
        """
        Load trader data from database.

        Args:
            crypto_asset: Optional asset filter (BTC, ETH, SOL, XRP).
        """
        logger.info(f"Loading data for wallet: {self.wallet}")
        
        with session_scope() as session:
            # Load trades
            query = session.query(Trade).filter_by(wallet=self.wallet)

            if crypto_asset:
                query = query.filter(Trade.market_id.like(f'{crypto_asset}_%'))
            else:
                query = query.filter(
                    or_(
                        Trade.market_id.like('BTC_%'),
                        Trade.market_id.like('ETH_%'),
                        Trade.market_id.like('SOL_%'),
                        Trade.market_id.like('XRP_%'),
                    )
                )

            trades = query.order_by(Trade.timestamp).all()
            
            if not trades:
                suffix = f" and asset: {crypto_asset}" if crypto_asset else ""
                logger.warning(f"No trades found for wallet: {self.wallet}{suffix}")
                self.trades_df = pd.DataFrame()
                return
            
            trades_data = [{
                'timestamp': t.timestamp,
                'market_id': t.market_id,
                'crypto_asset': t.market_id.split('_')[0] if t.market_id and '_' in t.market_id else None,
                'token_id': t.token_id,
                'side': t.side,
                'size': t.size,
                'price': t.price,
                'transaction_hash': t.transaction_hash
            } for t in trades]
            
            self.trades_df = pd.DataFrame(trades_data)
            if crypto_asset:
                logger.info(f"Loaded {len(self.trades_df)} trades for {crypto_asset}")
            else:
                logger.info(f"Loaded {len(self.trades_df)} trades (all crypto)")
            
            # Load BTC prices only (exclude ETH/SOL/XRP sources)
            btc_prices = (
                session.query(BTCPrice)
                .filter(
                    or_(
                        BTCPrice.source == 'polymarket_rtds',
                        BTCPrice.source == 'coinbase',
                        BTCPrice.source == 'coinbase_btc',
                        BTCPrice.source == 'polymarket_rtds_btc',
                    )
                )
                .order_by(BTCPrice.timestamp)
                .all()
            )
            
            btc_data = [{
                'timestamp': p.timestamp,
                'source': p.source,
                'price': p.price
            } for p in btc_prices]
            
            self.btc_prices_df = pd.DataFrame(btc_data)
            
            # Deduplicate and resample BTC prices
            if not self.btc_prices_df.empty:
                self.btc_prices_df = self.btc_prices_df.drop_duplicates(subset=['timestamp'], keep='last')
                self.btc_prices_df.set_index('timestamp', inplace=True)
                self.btc_prices_df = self.btc_prices_df.sort_index()
                logger.info(f"Loaded {len(self.btc_prices_df)} BTC price points")

    def probability_distribution(self, prices: pd.Series) -> Dict[str, int]:
        """Bin trade prices into probability ranges."""
        if prices is None or prices.empty:
            return {}

        bins = [0, 0.2, 0.4, 0.6, 0.8, 1.0]
        labels = ['0-20%', '20-40%', '40-60%', '60-80%', '80-100%']
        binned = pd.cut(prices, bins=bins, labels=labels, include_lowest=True)
        counts = binned.value_counts().reindex(labels, fill_value=0)
        return {label: int(counts[label]) for label in labels}

    def analyze_round_trips(self, crypto_asset: str) -> List[Dict]:
        """Match BUY -> SELL pairs per market for a rough round-trip estimate."""
        if self.trades_df is None or self.trades_df.empty:
            return []

        asset_trades = self.trades_df[
            self.trades_df['market_id'].str.startswith(f'{crypto_asset}_', na=False)
        ].sort_values('timestamp')

        if asset_trades.empty:
            return []

        round_trips: List[Dict] = []

        for market_id in asset_trades['market_id'].dropna().unique():
            market_trades = asset_trades[asset_trades['market_id'] == market_id].sort_values('timestamp')

            buys = market_trades[market_trades['side'].str.upper() == 'BUY']
            sells = market_trades[market_trades['side'].str.upper() == 'SELL']

            if buys.empty or sells.empty:
                continue

            used_sell_idx = set()
            for _, buy in buys.iterrows():
                candidate_sells = sells[sells['timestamp'] > buy['timestamp']]
                matched = None
                for sell_idx, sell in candidate_sells.iterrows():
                    if sell_idx not in used_sell_idx:
                        matched = (sell_idx, sell)
                        break

                if matched is None:
                    continue

                sell_idx, sell = matched
                used_sell_idx.add(sell_idx)

                size = float(min(buy['size'], sell['size']))
                hold_minutes = (sell['timestamp'] - buy['timestamp']).total_seconds() / 60.0
                profit = (float(sell['price']) - float(buy['price'])) * size

                round_trips.append({
                    'market_id': market_id,
                    'entry_time': buy['timestamp'],
                    'exit_time': sell['timestamp'],
                    'entry_price': float(buy['price']),
                    'exit_price': float(sell['price']),
                    'hold_minutes': hold_minutes,
                    'size': size,
                    'profit': profit,
                })

        return round_trips

    def analyze_by_asset(self, crypto_asset: str) -> Dict:
        """Analyze trading behavior for one crypto asset (BTC/ETH/SOL/XRP)."""
        if self.trades_df is None:
            self.load_data()

        if self.trades_df is None or self.trades_df.empty:
            return {'error': f'No trades found for wallet: {self.wallet}'}

        asset_trades = self.trades_df[
            self.trades_df['market_id'].str.startswith(f'{crypto_asset}_', na=False)
        ].copy()

        if asset_trades.empty:
            return {'error': f'No {crypto_asset} trades found'}

        asset_trades['hour'] = pd.to_datetime(asset_trades['timestamp']).dt.hour
        buy_trades = asset_trades[asset_trades['side'].str.upper() == 'BUY']
        sell_trades = asset_trades[asset_trades['side'].str.upper() == 'SELL']
        round_trips = self.analyze_round_trips(crypto_asset)

        return {
            'asset': crypto_asset,
            'total_trades': int(len(asset_trades)),
            'buy_trades': int(len(buy_trades)),
            'sell_trades': int(len(sell_trades)),
            'avg_buy_price': float(buy_trades['price'].mean()) if not buy_trades.empty else None,
            'avg_sell_price': float(sell_trades['price'].mean()) if not sell_trades.empty else None,
            'avg_buy_size': float(buy_trades['size'].mean()) if not buy_trades.empty else None,
            'avg_sell_size': float(sell_trades['size'].mean()) if not sell_trades.empty else None,
            'trades_by_hour': {str(k): int(v) for k, v in asset_trades['hour'].value_counts().sort_index().to_dict().items()},
            'buy_prob_distribution': self.probability_distribution(buy_trades['price']),
            'sell_prob_distribution': self.probability_distribution(sell_trades['price']),
            'round_trip_count': len(round_trips),
            'round_trip_avg_hold_minutes': float(np.mean([rt['hold_minutes'] for rt in round_trips])) if round_trips else None,
            'round_trip_avg_profit': float(np.mean([rt['profit'] for rt in round_trips])) if round_trips else None,
            'round_trips_sample': round_trips[:100],
        }
    
    def compute_temporal_features(self) -> Dict:
        """Compute time-of-day and day-of-week patterns."""
        if self.trades_df.empty:
            return {}
        
        df = self.trades_df.copy()
        df['hour'] = pd.to_datetime(df['timestamp']).dt.hour
        df['day_of_week'] = pd.to_datetime(df['timestamp']).dt.dayofweek
        
        features = {
            'hour_distribution': df['hour'].value_counts().to_dict(),
            'day_of_week_distribution': df['day_of_week'].value_counts().to_dict(),
            'most_active_hour': int(df['hour'].mode().iloc[0]) if not df['hour'].mode().empty else None,
            'most_active_day': int(df['day_of_week'].mode().iloc[0]) if not df['day_of_week'].mode().empty else None
        }
        
        return features
    
    def compute_holding_periods(self) -> Dict:
        """Estimate holding periods by matching buy/sell pairs."""
        if self.trades_df.empty:
            return {}
        
        df = self.trades_df.copy()
        
        holding_periods = []
        
        # Group by token_id
        for token_id in df['token_id'].unique():
            token_trades = df[df['token_id'] == token_id].sort_values('timestamp')
            
            buys = token_trades[token_trades['side'] == 'BUY']
            sells = token_trades[token_trades['side'] == 'SELL']
            
            # Simple matching: pair first buy with first sell
            min_len = min(len(buys), len(sells))
            
            for i in range(min_len):
                buy_time = buys.iloc[i]['timestamp']
                sell_time = sells.iloc[i]['timestamp']
                
                if sell_time > buy_time:
                    duration = (sell_time - buy_time).total_seconds() / 60  # minutes
                    holding_periods.append(duration)
        
        if holding_periods:
            return {
                'avg_holding_minutes': np.mean(holding_periods),
                'median_holding_minutes': np.median(holding_periods),
                'min_holding_minutes': np.min(holding_periods),
                'max_holding_minutes': np.max(holding_periods)
            }
        else:
            return {'avg_holding_minutes': None}
    
    def compute_reaction_features(self) -> List[Dict]:
        """
        For each trade, compute BTC returns and market probability changes
        in windows [+1m, +5m, +15m] after the trade.
        """
        if self.trades_df.empty or self.btc_prices_df.empty:
            return []
        
        df = self.trades_df.copy()
        features = []
        
        for idx, trade in df.iterrows():
            trade_time = trade['timestamp']
            
            # Get BTC price at trade time (forward fill)
            btc_at_trade = self.btc_prices_df[self.btc_prices_df.index <= trade_time]
            
            if btc_at_trade.empty:
                continue
            
            btc_price_at_trade = btc_at_trade.iloc[-1]['price']
            
            # Compute forward returns
            windows = [1, 5, 15]  # minutes
            btc_returns = {}
            
            for window in windows:
                future_time = trade_time + timedelta(minutes=window)
                btc_future = self.btc_prices_df[
                    (self.btc_prices_df.index >= future_time - timedelta(seconds=30)) &
                    (self.btc_prices_df.index <= future_time + timedelta(seconds=30))
                ]
                
                if not btc_future.empty:
                    btc_future_price = btc_future.iloc[0]['price']
                    btc_return = (btc_future_price - btc_price_at_trade) / btc_price_at_trade
                    btc_returns[f'btc_return_{window}m'] = btc_return
                else:
                    btc_returns[f'btc_return_{window}m'] = None
            
            feature_row = {
                'timestamp': trade_time,
                'side': trade['side'],
                'price': trade['price'],
                'btc_price_at_trade': btc_price_at_trade,
                **btc_returns
            }
            
            features.append(feature_row)
        
        return features
    
    def compute_execution_features(self) -> Dict:
        """Compute execution quality metrics (if order book data available)."""
        # This would require joining trades with order book snapshots
        # For now, return placeholder
        return {
            'has_orderbook_data': False
        }
    
    def compute_regime_features(self) -> Dict:
        """Classify BTC market regimes and trader behavior in each."""
        if self.btc_prices_df.empty or self.trades_df.empty:
            return {}
        
        # Compute BTC returns and volatility
        btc_df = self.btc_prices_df.copy()
        btc_df['returns'] = btc_df['price'].pct_change()
        btc_df['volatility'] = btc_df['returns'].rolling(window=60).std()  # 1-hour rolling
        
        # Define regimes by volatility percentiles
        vol_50 = btc_df['volatility'].quantile(0.5)
        vol_75 = btc_df['volatility'].quantile(0.75)
        
        btc_df['regime'] = 'low_vol'
        btc_df.loc[btc_df['volatility'] > vol_50, 'regime'] = 'medium_vol'
        btc_df.loc[btc_df['volatility'] > vol_75, 'regime'] = 'high_vol'
        
        # Map trades to regimes
        trades_df = self.trades_df.copy()
        trades_df['regime'] = None
        
        for idx, trade in trades_df.iterrows():
            closest_btc = btc_df[btc_df.index <= trade['timestamp']]
            if not closest_btc.empty:
                trades_df.at[idx, 'regime'] = closest_btc.iloc[-1]['regime']
        
        # Count trades by regime
        regime_counts = trades_df['regime'].value_counts().to_dict()
        
        return {
            'trades_by_regime': regime_counts,
            'vol_50_percentile': vol_50,
            'vol_75_percentile': vol_75
        }
    
    def generate_feature_report(self) -> Dict:
        """Generate comprehensive feature report for trader."""
        logger.info(f"Generating feature report for {self.wallet}")
        
        self.load_data()
        
        if self.trades_df.empty:
            return {'error': 'No trades found for trader'}
        
        report = {
            'wallet': self.wallet,
            'total_trades': len(self.trades_df),
            'first_trade': self.trades_df['timestamp'].min().isoformat() if not self.trades_df.empty else None,
            'last_trade': self.trades_df['timestamp'].max().isoformat() if not self.trades_df.empty else None,
            'temporal_features': self.compute_temporal_features(),
            'holding_features': self.compute_holding_periods(),
            'reaction_features': self.compute_reaction_features(),
            'execution_features': self.compute_execution_features(),
            'regime_features': self.compute_regime_features()
        }
        
        return report
