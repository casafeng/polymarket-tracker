"""
Crypto price data ingestion - Polymarket RTDS (BTC) and Coinbase multi-asset feed.
"""

import requests
import json
import time
import threading
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict
import websocket
from tracker.config import config
from tracker.logger import get_logger
from tracker.db import session_scope, BTCPrice

logger = get_logger('ingest.btc_prices')

# Polymarket RTDS WebSocket
POLYMARKET_WS_URL = "wss://ws-live-data.polymarket.com"

# Coinbase
COINBASE_WS_URL = "wss://ws-feed.exchange.coinbase.com"
COINBASE_REST_URL = "https://api.exchange.coinbase.com"
COINBASE_PRODUCTS = ["BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD"]


class BTCPriceIngester:
    """Fetches crypto price data from multiple sources."""
    
    def __init__(self):
        self.session = requests.Session()
        self.ws = None
        self.ws_thread = None
        self.running = False
        self.primary_source = config.btc_price_primary
        self.fallback_source = config.get('btc_price_sources.fallback', 'coinbase')
    
    def fetch_coinbase_candles(
        self,
        start: datetime,
        end: datetime,
        granularity: int = 60,
        product_id: str = "BTC-USD",
    ) -> List[Dict]:
        """
        Fetch historical candles from Coinbase.
        
        Args:
            start: Start datetime
            end: End datetime
            granularity: Candle size in seconds (60, 300, 900, etc.)
        
        Returns:
            List of OHLCV candles
        """
        url = f"{COINBASE_REST_URL}/products/{product_id}/candles"
        params = {
            'start': start.isoformat(),
            'end': end.isoformat(),
            'granularity': granularity
        }
        
        try:
            response = self.session.get(url, params=params, timeout=15)
            response.raise_for_status()
            data = response.json()
            
            # Coinbase returns [timestamp, low, high, open, close, volume]
            candles = []
            for candle in data:
                if len(candle) >= 6:
                    candles.append({
                        'timestamp': datetime.fromtimestamp(candle[0], tz=timezone.utc),
                        'open': float(candle[3]),
                        'high': float(candle[2]),
                        'low': float(candle[1]),
                        'close': float(candle[4]),
                        'volume': float(candle[5])
                    })
            
            return candles
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch Coinbase candles: {e}")
            return []
    
    def store_crypto_price(self, source: str, price: float, timestamp: datetime, volume: Optional[float] = None):
        """Store a crypto price point in database."""
        try:
            btc_price = BTCPrice(
                source=source,
                timestamp=timestamp,
                price=price,
                volume=volume
            )
            
            with session_scope() as session:
                # Check for duplicate
                existing = session.query(BTCPrice).filter_by(
                    source=source,
                    timestamp=timestamp
                ).first()
                
                if not existing:
                    session.add(btc_price)
        
        except Exception as e:
            logger.error(f"Failed to store crypto price for {source}: {e}")

    def store_btc_price(self, source: str, price: float, timestamp: datetime, volume: Optional[float] = None):
        """Backward-compatible wrapper."""
        self.store_crypto_price(source, price, timestamp, volume)

    def get_asset_from_product(self, product_id: str) -> Optional[str]:
        """Extract asset symbol from Coinbase product id (e.g. BTC-USD -> BTC)."""
        if not product_id or '-' not in product_id:
            return None
        return product_id.split('-')[0].upper()
    
    def backfill_coinbase_prices(self, days: int = 7):
        """Backfill historical BTC prices from Coinbase."""
        logger.info(f"Backfilling {days} days of BTC price data from Coinbase...")
        
        end = datetime.utcnow()
        start = end - timedelta(days=days)
        
        # Fetch in chunks (max 300 candles per request)
        chunk_duration = timedelta(hours=5)  # 300 minutes
        current_start = start
        
        while current_start < end:
            current_end = min(current_start + chunk_duration, end)
            
            candles = self.fetch_coinbase_candles(current_start, current_end, granularity=60)
            
            for candle in candles:
                self.store_btc_price(
                    source='coinbase',
                    price=candle['close'],
                    timestamp=candle['timestamp'],
                    volume=candle['volume']
                )
            
            logger.info(f"Backfilled {len(candles)} candles from {current_start} to {current_end}")
            current_start = current_end
            time.sleep(0.5)  # Rate limiting
        
        logger.info("Backfill complete")
    
    def on_polymarket_ws_message(self, ws, message):
        """Handle Polymarket RTDS WebSocket message."""
        try:
            data = json.loads(message)
            
            # Look for BTC price update
            if data.get('symbol') == 'BTC' or data.get('asset') == 'BTC':
                price = float(data.get('price', 0))
                
                if price > 0:
                    timestamp = datetime.utcnow()
                    
                    # Parse timestamp if provided
                    ts = data.get('timestamp')
                    if ts:
                        if isinstance(ts, (int, float)):
                            timestamp = datetime.fromtimestamp(ts / 1000, tz=timezone.utc)
                    
                    self.store_crypto_price('polymarket_rtds_btc', price, timestamp)
                    logger.debug(f"BTC price update: ${price:.2f}")
        
        except Exception as e:
            logger.error(f"Failed to process Polymarket WS message: {e}")
    
    def on_coinbase_ws_message(self, ws, message):
        """Handle Coinbase WebSocket message."""
        try:
            data = json.loads(message)
            
            if data.get('type') == 'ticker':
                product_id = data.get('product_id')
                asset = self.get_asset_from_product(product_id)
                if asset not in {'BTC', 'ETH', 'SOL', 'XRP'}:
                    return

                price = float(data.get('price', 0))
                
                if price > 0:
                    # Parse timestamp
                    time_str = data.get('time')
                    if time_str:
                        timestamp = datetime.fromisoformat(time_str.replace('Z', '+00:00'))
                    else:
                        timestamp = datetime.utcnow()
                    
                    self.store_crypto_price(f'coinbase_{asset.lower()}', price, timestamp)
                    logger.debug(f"{asset} price update (Coinbase): ${price:.4f}")
        
        except Exception as e:
            logger.error(f"Failed to process Coinbase WS message: {e}")
    
    def on_ws_error(self, ws, error):
        """Handle WebSocket error."""
        logger.error(f"WebSocket error: {error}")
    
    def on_ws_close(self, ws, close_status_code, close_msg):
        """Handle WebSocket close."""
        logger.warning(f"WebSocket closed: {close_status_code} - {close_msg}")
        
        if self.running:
            delay = config.websocket_config.get('reconnect_delay', 5)
            logger.info(f"Reconnecting in {delay} seconds...")
            time.sleep(delay)
            self.start_websocket()
    
    def on_polymarket_ws_open(self, ws):
        """Handle Polymarket WebSocket open."""
        logger.info("Polymarket RTDS WebSocket connected")
        
        # Subscribe to BTC prices
        subscribe_msg = {
            "type": "subscribe",
            "channel": "crypto_prices_chainlink",
            "params": {
                "symbols": ["BTC"]
            }
        }
        
        ws.send(json.dumps(subscribe_msg))
        logger.info("Subscribed to BTC prices on Polymarket RTDS")
    
    def on_coinbase_ws_open(self, ws):
        """Handle Coinbase WebSocket open."""
        logger.info("Coinbase WebSocket connected")
        
        # Subscribe to multi-asset ticker feed
        subscribe_msg = {
            "type": "subscribe",
            "channels": [
                {
                    "name": "ticker",
                    "product_ids": COINBASE_PRODUCTS
                }
            ]
        }
        
        ws.send(json.dumps(subscribe_msg))
        logger.info(f"Subscribed to Coinbase tickers: {', '.join(COINBASE_PRODUCTS)}")
    
    def start_websocket(self):
        """Start WebSocket connection based on primary source."""
        websocket.enableTrace(False)
        
        if self.primary_source == 'polymarket_rtds':
            self.ws = websocket.WebSocketApp(
                POLYMARKET_WS_URL,
                on_open=self.on_polymarket_ws_open,
                on_message=self.on_polymarket_ws_message,
                on_error=self.on_ws_error,
                on_close=self.on_ws_close
            )
        else:  # coinbase
            self.ws = websocket.WebSocketApp(
                COINBASE_WS_URL,
                on_open=self.on_coinbase_ws_open,
                on_message=self.on_coinbase_ws_message,
                on_error=self.on_ws_error,
                on_close=self.on_ws_close
            )
        
        # Run in separate thread
        self.ws_thread = threading.Thread(target=self.ws.run_forever, daemon=True)
        self.ws_thread.start()
    
    def run_continuous(self):
        """Continuously maintain BTC price WebSocket connection."""
        logger.info(f"Starting BTC price ingestion (primary: {self.primary_source})")
        
        self.running = True
        
        # Start WebSocket
        self.start_websocket()
        
        # Keep thread alive
        try:
            while self.running:
                time.sleep(10)
                
                # Check if WebSocket is still alive
                if self.ws_thread and not self.ws_thread.is_alive():
                    logger.warning("WebSocket thread died, restarting...")
                    self.start_websocket()
        
        except KeyboardInterrupt:
            logger.info("BTC price ingestion stopped by user")
            self.running = False
        
        # Close WebSocket
        if self.ws:
            self.ws.close()


def run_ingester():
    """Entry point for running the ingester."""
    ingester = BTCPriceIngester()
    
    # Backfill historical data
    ingester.backfill_coinbase_prices(days=7)
    
    # Start real-time ingestion
    ingester.run_continuous()


if __name__ == "__main__":
    run_ingester()
