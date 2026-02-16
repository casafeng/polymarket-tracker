"""
Polymarket CLOB - order book snapshots and real-time updates.
"""

import requests
import json
import time
import threading
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Optional, Set
import websocket
from tracker.config import config
from tracker.logger import get_logger
from tracker.db import session_scope, OrderBookSnapshot, OrderBookUpdate, MarketPrice, Market, Trade

logger = get_logger('ingest.polymarket_clob')

REST_BASE_URL = "https://clob.polymarket.com"
WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"


class PolymarketCLOBIngester:
    """Fetches order book data from Polymarket CLOB."""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'PolymarketTracker/1.0'
        })
        self.ws = None
        self.ws_thread = None
        self.tracked_tokens: Set[str] = set()
        self.invalid_tokens: Set[str] = set()
        self.running = False
    
    def get_tracked_token_ids(self) -> List[str]:
        """Get list of token IDs to monitor (favor recent activity)."""
        max_tokens = int(config.get('clob.max_tracked_tokens', 300))
        recent_hours = int(config.get('clob.recent_trade_hours', 24))
        token_ids: List[str] = []
        seen: Set[str] = set()
        
        with session_scope() as session:
            # 1) Prefer tokens seen in recent trades (most likely still valid).
            cutoff = datetime.utcnow() - timedelta(hours=recent_hours)
            recent_tokens = (
                session.query(Trade.token_id)
                .filter(Trade.timestamp >= cutoff, Trade.token_id.isnot(None), Trade.token_id != '')
                .order_by(Trade.timestamp.desc())
                .limit(max_tokens * 10)
                .all()
            )
            for (token_id,) in recent_tokens:
                token_str = str(token_id)
                if token_str not in seen and token_str not in self.invalid_tokens:
                    seen.add(token_str)
                    token_ids.append(token_str)
                if len(token_ids) >= max_tokens:
                    return token_ids

            # 2) Fallback to active market metadata tokens.
            markets = session.query(Market).filter_by(active=True).all()
            for market in markets:
                try:
                    tokens = json.loads(market.token_ids_json or '[]')
                    if not isinstance(tokens, list):
                        continue
                    for token in tokens:
                        token_str = str(token)
                        if token_str not in seen and token_str not in self.invalid_tokens:
                            seen.add(token_str)
                            token_ids.append(token_str)
                            if len(token_ids) >= max_tokens:
                                return token_ids
                except Exception:
                    continue

        return token_ids
    
    def fetch_order_book(self, token_id: str) -> Optional[Dict]:
        """
        Fetch current order book for a token.
        
        Args:
            token_id: Token ID to fetch book for
        
        Returns:
            Order book dict with 'bids' and 'asks'
        """
        url = f"{REST_BASE_URL}/book"
        params = {'token_id': token_id}
        
        try:
            response = self.session.get(url, params=params, timeout=10)
            if response.status_code == 404:
                # Token likely expired/invalid; don't keep hammering it every cycle.
                self.invalid_tokens.add(token_id)
                logger.debug(f"Order book token not found (404), blacklisting token: {token_id}")
                return None
            response.raise_for_status()
            return response.json()
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch order book for {token_id}: {e}")
            return None
    
    def fetch_price_history(self, market_id: str, interval: str = '1m', fidelity: int = 1) -> List[Dict]:
        """
        Fetch historical prices for a market.
        
        Args:
            market_id: Market condition_id
            interval: Time interval (1m, 5m, 15m, 1h, etc.)
            fidelity: Data fidelity
        
        Returns:
            List of price points
        """
        url = f"{REST_BASE_URL}/prices-history"
        params = {
            'market': market_id,
            'interval': interval,
            'fidelity': fidelity
        }
        
        try:
            response = self.session.get(url, params=params, timeout=15)
            response.raise_for_status()
            data = response.json()
            
            if isinstance(data, list):
                return data
            elif isinstance(data, dict) and 'history' in data:
                return data['history']
            return []
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch price history for {market_id}: {e}")
            return []
    
    def store_order_book_snapshot(self, token_id: str, book_data: Dict):
        """Store order book snapshot in database."""
        try:
            bids = book_data.get('bids', [])
            asks = book_data.get('asks', [])
            
            snapshot = OrderBookSnapshot(
                token_id=token_id,
                timestamp=datetime.utcnow(),
                bids_json=json.dumps(bids),
                asks_json=json.dumps(asks)
            )
            
            with session_scope() as session:
                session.add(snapshot)
        
        except Exception as e:
            logger.error(f"Failed to store order book snapshot: {e}")
    
    def poll_order_books(self):
        """Poll order books for all tracked tokens."""
        token_ids = self.get_tracked_token_ids()
        
        if not token_ids:
            logger.debug("No tracked tokens found")
            return
        
        logger.info(f"Polling order books for {len(token_ids)} tokens")
        
        for token_id in token_ids:
            book_data = self.fetch_order_book(token_id)
            if book_data:
                self.store_order_book_snapshot(token_id, book_data)
            
            # Rate limiting
            time.sleep(0.1)
    
    def backfill_price_history(self):
        """Backfill historical prices for tracked markets."""
        logger.info("Backfilling price history...")
        
        with session_scope() as session:
            markets = session.query(Market).filter_by(active=True).all()
            
            for market in markets:
                history = self.fetch_price_history(market.market_id, interval='15m')
                
                if not history:
                    continue
                
                for data_point in history:
                    try:
                        # Parse timestamp
                        ts = data_point.get('t') or data_point.get('timestamp')
                        if isinstance(ts, (int, float)):
                            timestamp = datetime.fromtimestamp(ts / 1000, tz=timezone.utc)
                        else:
                            timestamp = datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
                        
                        # Get token IDs
                        tokens = json.loads(market.token_ids_json)
                        if not isinstance(tokens, list) or len(tokens) == 0:
                            continue
                        
                        # Store price for first token (assuming binary market)
                        token_id = str(tokens[0])
                        price = float(data_point.get('p') or data_point.get('price', 0))
                        
                        market_price = MarketPrice(
                            token_id=token_id,
                            timestamp=timestamp,
                            price=price
                        )
                        
                        # Check for duplicate
                        existing = session.query(MarketPrice).filter_by(
                            token_id=token_id,
                            timestamp=timestamp
                        ).first()
                        
                        if not existing:
                            session.add(market_price)
                    
                    except Exception as e:
                        logger.debug(f"Failed to parse price data point: {e}")
                
                session.commit()
                logger.info(f"Backfilled prices for market: {market.title[:50]}")
                time.sleep(1)  # Rate limiting
    
    def on_ws_message(self, ws, message):
        """Handle WebSocket message."""
        try:
            data = json.loads(message)
            
            # Extract token_id and timestamp
            token_id = data.get('asset_id') or data.get('token_id')
            if not token_id:
                return
            
            # Store update
            update = OrderBookUpdate(
                token_id=token_id,
                timestamp=datetime.utcnow(),
                update_type=data.get('type', 'book'),
                update_json=message
            )
            
            with session_scope() as session:
                session.add(update)
        
        except Exception as e:
            logger.error(f"Failed to process WebSocket message: {e}")
    
    def on_ws_error(self, ws, error):
        """Handle WebSocket error."""
        logger.error(f"WebSocket error: {error}")
    
    def on_ws_close(self, ws, close_status_code, close_msg):
        """Handle WebSocket close."""
        logger.warning(f"WebSocket closed: {close_status_code} - {close_msg}")
        
        if self.running:
            # Reconnect after delay
            delay = config.websocket_config.get('reconnect_delay', 5)
            logger.info(f"Reconnecting in {delay} seconds...")
            time.sleep(delay)
            self.start_websocket()
    
    def on_ws_open(self, ws):
        """Handle WebSocket open."""
        logger.info("WebSocket connected")
        
        # Subscribe to tracked tokens
        token_ids = list(self.tracked_tokens)
        
        if token_ids:
            subscribe_msg = {
                "auth": {},
                "markets": token_ids,
                "assets_ids": token_ids
            }
            
            ws.send(json.dumps(subscribe_msg))
            logger.info(f"Subscribed to {len(token_ids)} tokens")
    
    def start_websocket(self):
        """Start WebSocket connection."""
        if not self.tracked_tokens:
            logger.warning("No tokens to track, skipping WebSocket")
            return
        
        websocket.enableTrace(False)
        self.ws = websocket.WebSocketApp(
            WS_URL,
            on_open=self.on_ws_open,
            on_message=self.on_ws_message,
            on_error=self.on_ws_error,
            on_close=self.on_ws_close
        )
        
        # Run in separate thread
        self.ws_thread = threading.Thread(target=self.ws.run_forever, daemon=True)
        self.ws_thread.start()
    
    def run_continuous(self):
        """Continuously poll order books and maintain WebSocket."""
        interval = config.polling_intervals.get('orderbook', 30)
        logger.info(f"Starting continuous order book ingestion (interval: {interval}s)")
        
        self.running = True
        
        # Get tracked tokens
        self.tracked_tokens = set(self.get_tracked_token_ids())
        logger.info(f"Tracking up to {len(self.tracked_tokens)} tokens for CLOB")
        
        # Start WebSocket
        self.start_websocket()
        
        while self.running:
            try:
                self.poll_order_books()
                time.sleep(interval)
            
            except KeyboardInterrupt:
                logger.info("Order book ingestion stopped by user")
                self.running = False
                break
            except Exception as e:
                logger.error(f"Error in order book ingestion loop: {e}")
                time.sleep(interval)
        
        # Close WebSocket
        if self.ws:
            self.ws.close()


def run_ingester():
    """Entry point for running the ingester."""
    ingester = PolymarketCLOBIngester()
    ingester.run_continuous()


if __name__ == "__main__":
    run_ingester()
