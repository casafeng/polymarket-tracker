"""
Polymarket Data API ingestion - trades and activity polling.
"""

import requests
import time
import json
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from tracker.config import config
from tracker.logger import get_logger
from tracker.db import session_scope, Trade, Trader, Market

logger = get_logger('ingest.polymarket_data')

BASE_URL = "https://data-api.polymarket.com"


class PolymarketDataIngester:
    """Polls Polymarket Data API for trades and activity."""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'PolymarketTracker/1.0'
        })
        self.last_trade_ids: Dict[str, str] = {}  # wallet -> last trade id
    
    def fetch_trades(self, wallet: str, limit: int = 1000, before: Optional[str] = None) -> List[Dict]:
        """
        Fetch trades for a specific wallet.
        
        Args:
            wallet: Trader's proxy wallet address
            limit: Maximum number of results
            before: Cursor for pagination
        
        Returns:
            List of trade objects
        """
        url = f"{BASE_URL}/trades"
        params = {
            'maker': wallet,
            'limit': limit
        }
        if before:
            params['before'] = before
        
        try:
            response = self.session.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            # Handle both direct list and wrapped response
            if isinstance(data, list):
                return data
            elif isinstance(data, dict) and 'data' in data:
                return data['data']
            else:
                logger.warning(f"Unexpected response format: {type(data)}")
                return []
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch trades for {wallet}: {e}")
            return []
    
    def fetch_activity(self, wallet: str, limit: int = 1000, before: Optional[str] = None) -> List[Dict]:
        """
        Fetch activity for a specific wallet.
        
        Args:
            wallet: User's wallet address
            limit: Maximum number of results
            before: Cursor for pagination
        
        Returns:
            List of activity objects
        """
        url = f"{BASE_URL}/activity"
        params = {
            'user': wallet,
            'limit': limit
        }
        if before:
            params['before'] = before
        
        try:
            response = self.session.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            
            if isinstance(data, list):
                return data
            elif isinstance(data, dict) and 'data' in data:
                return data['data']
            else:
                return []
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch activity for {wallet}: {e}")
            return []

    def parse_trade(self, trade_data: Dict) -> Optional[Trade]:
        """Parse API trade data into Trade model."""
        try:
            # Extract timestamp
            ts_str = trade_data.get('timestamp') or trade_data.get('created_at')
            if ts_str:
                if isinstance(ts_str, str):
                    try:
                        timestamp = datetime.fromisoformat(ts_str.replace('Z', '+00:00'))
                    except:
                        timestamp = datetime.fromtimestamp(float(ts_str), tz=timezone.utc)
                else:
                    timestamp = datetime.fromtimestamp(float(ts_str), tz=timezone.utc)
            else:
                timestamp = datetime.utcnow()
            
            # Determine side (BUY or SELL)
            side = trade_data.get('side', '').upper()
            if not side and 'type' in trade_data:
                side = 'BUY' if trade_data['type'].upper() == 'BUY' else 'SELL'
            
            # Get transaction hash - CRITICAL FIX: use None if empty
            tx_hash = trade_data.get('transaction_hash', '') or trade_data.get('transactionHash', '')
            if not tx_hash:  # If empty string, use None
                tx_hash = None

            # Parse canonical market id from condition id when available.
            condition_id = (
                trade_data.get('conditionId')
                or trade_data.get('condition_id')
                or trade_data.get('market')
                or ''
            )

            # Identify crypto asset from title/question fields.
            crypto_asset = self.identify_crypto_asset(trade_data)
            market_id = condition_id
            if crypto_asset:
                market_id = f"{crypto_asset}_{condition_id}" if condition_id else crypto_asset

            enriched_data = dict(trade_data)
            enriched_data['_extracted_asset'] = crypto_asset
            enriched_data['_condition_id'] = condition_id
            enriched_data['_normalized_market_id'] = market_id
            
            trade = Trade(
                wallet=trade_data.get('maker', '') or trade_data.get('proxyWallet', ''),
                market_id=market_id,
                token_id=trade_data.get('asset_id', '') or trade_data.get('asset', ''),
                side=side,
                size=float(trade_data.get('size', 0)),
                price=float(trade_data.get('price', 0)),
                timestamp=timestamp,
                transaction_hash=tx_hash,  # Now can be None
                raw_json=json.dumps(enriched_data)
            )
            return trade
        
        except Exception as e:
            logger.error(f"Failed to parse trade: {e}, data: {trade_data}")
            return None

    def identify_crypto_asset(self, trade_data: Dict) -> Optional[str]:
        """
        Identify which crypto asset (BTC, ETH, SOL, XRP) this trade is for.
        """
        try:
            search_fields = [
                trade_data.get('question', ''),
                trade_data.get('title', ''),
                trade_data.get('name', ''),
                trade_data.get('marketQuestion', ''),
                trade_data.get('description', ''),
                trade_data.get('eventSlug', ''),
                trade_data.get('slug', ''),
            ]
            search_text = ' '.join(str(field) for field in search_fields).lower()

            if 'bitcoin' in search_text or 'btc' in search_text:
                return 'BTC'
            if 'ethereum' in search_text or 'eth' in search_text:
                return 'ETH'
            if 'solana' in search_text or 'sol' in search_text:
                return 'SOL'
            if 'ripple' in search_text or 'xrp' in search_text:
                return 'XRP'
            return None
        except Exception as e:
            logger.debug(f"Error identifying crypto asset: {e}")
            return None

    def is_crypto_market(self, trade_data: Dict) -> bool:
        """Check if trade appears to be in a tracked crypto market."""
        return self.identify_crypto_asset(trade_data) is not None

    def upsert_market_from_trade(self, session, trade_data: Dict, trade: Trade):
        """Backfill/update market metadata from trade payloads."""
        condition_id = (
            trade_data.get('conditionId')
            or trade_data.get('condition_id')
            or trade_data.get('market')
            or ''
        )
        if not condition_id:
            return

        title = (
            trade_data.get('title')
            or trade_data.get('question')
            or trade_data.get('marketQuestion')
            or trade_data.get('name')
            or condition_id
        )
        asset = self.identify_crypto_asset(trade_data)
        asset_id = trade_data.get('asset_id') or trade_data.get('asset')

        # Handle duplicates already pending in this session (autoflush is disabled).
        pending = next(
            (
                obj for obj in session.new
                if isinstance(obj, Market) and obj.market_id == condition_id
            ),
            None,
        )
        existing = pending or session.query(Market).filter_by(market_id=condition_id).first()
        if existing:
            if title and (not existing.title or len(existing.title) < len(title)):
                existing.title = title
            if asset and asset not in (existing.tags_json or ''):
                try:
                    tags = json.loads(existing.tags_json) if existing.tags_json else []
                    if not isinstance(tags, list):
                        tags = []
                except Exception:
                    tags = []
                if asset not in tags:
                    tags.append(asset)
                    existing.tags_json = json.dumps(tags)
            if asset_id and (not existing.token_ids_json or existing.token_ids_json == '[]'):
                existing.token_ids_json = json.dumps([str(asset_id)])
            existing.updated_at = datetime.utcnow()
            return

        market = Market(
            market_id=condition_id,
            slug=trade_data.get('slug', ''),
            title=title,
            outcomes_json=json.dumps([trade_data.get('outcome')] if trade_data.get('outcome') else []),
            token_ids_json=json.dumps([str(asset_id)] if asset_id else []),
            tags_json=json.dumps([asset] if asset else []),
            active=True,
        )
        session.add(market)

    def ingest_trades_for_wallet(self, wallet: str):
        """Ingest and store trades for a specific wallet."""
        logger.info(f"Fetching trades for wallet: {wallet}")
        
        trades_data = self.fetch_trades(wallet)
        activity_data = self.fetch_activity(wallet)
        activity_trades = [
            item for item in activity_data
            if str(item.get('type', '')).upper() == 'TRADE'
        ]

        # Merge /trades and /activity responses and de-duplicate in-memory.
        # /activity is important for wallets where /trades?maker=... is sparse.
        merged = {}
        for item in trades_data + activity_trades:
            tx_hash = item.get('transaction_hash') or item.get('transactionHash')
            key = tx_hash or (
                f"{item.get('timestamp')}|{item.get('conditionId') or item.get('market')}|"
                f"{item.get('asset') or item.get('asset_id')}|{item.get('side')}|"
                f"{item.get('size')}|{item.get('price')}"
            )
            merged[key] = item
        trades_data = list(merged.values())

        logger.info(
            f"Fetched candidate trades for {wallet}: "
            f"{len(trades_data)} total ({len(activity_trades)} from activity)"
        )

        if not trades_data:
            logger.debug(f"No trades found for {wallet}")
            return
        
        new_trades = 0
        duplicates = 0
        
        with session_scope() as session:
            # Update trader last_seen
            trader = session.query(Trader).filter_by(wallet=wallet).first()
            if trader:
                trader.last_seen = datetime.utcnow()
            
            for trade_data in trades_data:
                if not self.is_crypto_market(trade_data):
                    continue

                trade = self.parse_trade(trade_data)
                if not trade:
                    continue

                # Store trades under the configured tracked wallet so downstream
                # analysis and UI queries are keyed consistently.
                trade.wallet = wallet

                # Keep market metadata table in sync with observed traded markets.
                self.upsert_market_from_trade(session, trade_data, trade)
                
                # Check for duplicate by transaction_hash (only if not None)
                if trade.transaction_hash:
                    existing = session.query(Trade).filter_by(transaction_hash=trade.transaction_hash).first()
                    if existing:
                        duplicates += 1
                        continue
                else:
                    # For trades without tx_hash, use a comprehensive key to avoid false positives.
                    existing = session.query(Trade).filter_by(
                        wallet=trade.wallet,
                        market_id=trade.market_id,
                        token_id=trade.token_id,
                        side=trade.side,
                        timestamp=trade.timestamp,
                        size=trade.size,
                        price=trade.price
                    ).first()
                    if existing:
                        duplicates += 1
                        continue
                
                session.add(trade)
                new_trades += 1
        
        logger.info(f"Ingested {new_trades} new trades for {wallet} ({duplicates} duplicates skipped)")
        
    def run_continuous(self):
        """Continuously poll for trades for all configured traders."""
        interval = config.polling_intervals.get('trades', 60)
        logger.info(f"Starting continuous trade ingestion (interval: {interval}s)")
        
        # Ensure traders are in database
        self.initialize_traders()
        
        while True:
            try:
                for trader_config in config.traders:
                    wallet = trader_config['wallet']
                    self.ingest_trades_for_wallet(wallet)
                
                time.sleep(interval)
            
            except KeyboardInterrupt:
                logger.info("Trade ingestion stopped by user")
                break
            except Exception as e:
                logger.error(f"Error in trade ingestion loop: {e}")
                time.sleep(interval)
    
    def initialize_traders(self):
        """Initialize trader records in database."""
        with session_scope() as session:
            for trader_config in config.traders:
                wallet = trader_config['wallet']
                existing = session.query(Trader).filter_by(wallet=wallet).first()
                
                if not existing:
                    trader = Trader(
                        wallet=wallet,
                        display_name=trader_config.get('name', wallet[:10]),
                        last_seen=datetime.utcnow()
                    )
                    session.add(trader)
                    logger.info(f"Added trader: {wallet}")


def run_ingester():
    """Entry point for running the ingester."""
    ingester = PolymarketDataIngester()
    ingester.run_continuous()


if __name__ == "__main__":
    run_ingester()
