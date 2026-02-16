"""
Polymarket Gamma API - market metadata and discovery.
"""

import requests
import time
import json
from datetime import datetime
from typing import List, Dict, Optional
from tracker.config import config
from tracker.logger import get_logger
from tracker.db import session_scope, Market

logger = get_logger('ingest.polymarket_gamma')

BASE_URL = "https://gamma-api.polymarket.com"


class PolymarketGammaIngester:
    """Fetches and updates market metadata from Gamma API."""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'PolymarketTracker/1.0'
        })
    
    def fetch_markets(self, closed: bool = False, limit: int = 100, tag: Optional[str] = None) -> List[Dict]:
        """
        Fetch markets from Gamma API.
        
        Args:
            closed: Include closed markets
            limit: Maximum results
            tag: Filter by tag (e.g., 'Crypto')
        
        Returns:
            List of market objects
        """
        url = f"{BASE_URL}/markets"
        params = {
            'closed': str(closed).lower(),
            'limit': limit
        }
        if tag:
            params['tag'] = tag
        
        try:
            response = self.session.get(url, params=params, timeout=15)
            response.raise_for_status()
            data = response.json()
            
            # Handle various response formats
            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                if 'data' in data:
                    return data['data']
                elif 'markets' in data:
                    return data['markets']
            return []
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch markets: {e}")
            return []
    
    def fetch_market_by_id(self, market_id: str) -> Optional[Dict]:
        """Fetch specific market by condition_id or slug."""
        url = f"{BASE_URL}/markets/{market_id}"
        
        try:
            response = self.session.get(url, timeout=10)
            response.raise_for_status()
            return response.json()
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch market {market_id}: {e}")
            return None
    
    def parse_market(self, market_data: Dict) -> Optional[Market]:
        """Parse API market data into Market model."""
        try:
            # Extract condition_id
            market_id = market_data.get('condition_id') or market_data.get('id')
            if not market_id:
                logger.warning(f"Market missing condition_id: {market_data.get('question', 'unknown')}")
                return None
            
            # Extract end date
            end_date = None
            end_str = market_data.get('end_date_iso') or market_data.get('end_date')
            if end_str:
                try:
                    end_date = datetime.fromisoformat(end_str.replace('Z', '+00:00'))
                except:
                    pass
            
            market = Market(
                market_id=market_id,
                slug=market_data.get('slug', ''),
                title=market_data.get('question', ''),
                outcomes_json=json.dumps(market_data.get('outcomes', [])),
                token_ids_json=json.dumps(market_data.get('tokens', [])),
                tags_json=json.dumps(market_data.get('tags', [])),
                active=market_data.get('active', True),
                end_date=end_date
            )
            return market
        
        except Exception as e:
            logger.error(f"Failed to parse market: {e}")
            return None
    
    def discover_btc_markets(self):
        """Discover and store BTC-related markets."""
        logger.info("Discovering BTC-related markets...")
        
        all_markets = []
        tags = config.market_tags
        
        for tag in tags:
            markets = self.fetch_markets(tag=tag, limit=100)
            all_markets.extend(markets)
        
        # Filter for BTC-related markets
        btc_keywords = ['btc', 'bitcoin', '15 min', '15min', '15-min']
        btc_markets = []
        
        for market_data in all_markets:
            title = market_data.get('question', '').lower()
            if any(keyword in title for keyword in btc_keywords):
                btc_markets.append(market_data)
        
        logger.info(f"Found {len(btc_markets)} BTC-related markets")
        
        # Store in database
        new_count = 0
        updated_count = 0
        
        with session_scope() as session:
            for market_data in btc_markets:
                market = self.parse_market(market_data)
                if not market:
                    continue
                
                existing = session.query(Market).filter_by(market_id=market.market_id).first()
                
                if existing:
                    # Update existing
                    existing.title = market.title
                    existing.outcomes_json = market.outcomes_json
                    existing.token_ids_json = market.token_ids_json
                    existing.tags_json = market.tags_json
                    existing.active = market.active
                    existing.end_date = market.end_date
                    existing.updated_at = datetime.utcnow()
                    updated_count += 1
                else:
                    session.add(market)
                    new_count += 1
        
        logger.info(f"Stored {new_count} new markets, updated {updated_count} existing markets")
    
    def run_continuous(self):
        """Continuously update market metadata."""
        interval = config.polling_intervals.get('market_metadata', 3600)
        logger.info(f"Starting continuous market discovery (interval: {interval}s)")
        
        while True:
            try:
                self.discover_btc_markets()
                time.sleep(interval)
            
            except KeyboardInterrupt:
                logger.info("Market discovery stopped by user")
                break
            except Exception as e:
                logger.error(f"Error in market discovery loop: {e}")
                time.sleep(interval)


def run_ingester():
    """Entry point for running the ingester."""
    ingester = PolymarketGammaIngester()
    ingester.run_continuous()


if __name__ == "__main__":
    run_ingester()
