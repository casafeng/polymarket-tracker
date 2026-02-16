"""
External event data ingestion - GDELT news and FRED macroeconomic data.
"""

import requests
import time
import json
from datetime import datetime, timezone
from typing import List, Dict, Optional
from tracker.config import config
from tracker.logger import get_logger
from tracker.db import session_scope, ExternalEvent

logger = get_logger('ingest.external_events')

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
FRED_BASE_URL = "https://api.stlouisfed.org/fred"


class ExternalEventsIngester:
    """Fetches external event data (news and macro indicators)."""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'PolymarketTracker/1.0'
        })
    
    def fetch_gdelt_news(self, query: str = "bitcoin OR btc", max_records: int = 250) -> List[Dict]:
        """
        Fetch news articles from GDELT.
        
        Args:
            query: Search query
            max_records: Maximum number of articles
        
        Returns:
            List of article objects
        """
        if not config.enable_gdelt:
            return []
        
        params = {
            'query': query,
            'mode': 'artlist',
            'maxrecords': max_records,
            'format': 'json',
            'sort': 'DateDesc'
        }
        
        try:
            response = self.session.get(GDELT_URL, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
            
            articles = data.get('articles', [])
            logger.info(f"Fetched {len(articles)} articles from GDELT")
            return articles
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch GDELT news: {e}")
            return []
    
    def fetch_fred_series(self, series_id: str, limit: int = 100) -> List[Dict]:
        """
        Fetch economic data series from FRED.
        
        Args:
            series_id: FRED series ID (e.g., 'CPIAUCSL')
            limit: Maximum number of observations
        
        Returns:
            List of observation objects
        """
        if not config.enable_fred:
            return []
        
        api_key = config.fred_api_key
        if not api_key:
            logger.warning("FRED API key not configured")
            return []
        
        url = f"{FRED_BASE_URL}/series/observations"
        params = {
            'series_id': series_id,
            'api_key': api_key,
            'file_type': 'json',
            'sort_order': 'desc',
            'limit': limit
        }
        
        try:
            response = self.session.get(url, params=params, timeout=15)
            response.raise_for_status()
            data = response.json()
            
            observations = data.get('observations', [])
            logger.info(f"Fetched {len(observations)} observations for {series_id}")
            return observations
        
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch FRED series {series_id}: {e}")
            return []
    
    def store_gdelt_article(self, article: Dict):
        """Store GDELT article in database."""
        try:
            # Parse date
            date_str = article.get('seendate')
            if date_str:
                # Format: YYYYMMDDHHMMSS
                timestamp = datetime.strptime(date_str[:14], '%Y%m%d%H%M%S')
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            else:
                timestamp = datetime.utcnow()
            
            # Extract metadata
            meta = {
                'domain': article.get('domain'),
                'language': article.get('language'),
                'socialimage': article.get('socialimage'),
                'tone': article.get('tone')
            }
            
            event = ExternalEvent(
                source='gdelt',
                event_type='news',
                timestamp=timestamp,
                title=article.get('title', ''),
                url=article.get('url', ''),
                meta_json=json.dumps(meta)
            )
            
            with session_scope() as session:
                # Check for duplicate by URL
                existing = session.query(ExternalEvent).filter_by(
                    source='gdelt',
                    url=event.url
                ).first()
                
                if not existing:
                    session.add(event)
        
        except Exception as e:
            logger.error(f"Failed to store GDELT article: {e}")
    
    def store_fred_observation(self, series_id: str, observation: Dict):
        """Store FRED observation in database."""
        try:
            # Parse date
            date_str = observation.get('date')
            timestamp = datetime.strptime(date_str, '%Y-%m-%d')
            timestamp = timestamp.replace(tzinfo=timezone.utc)
            
            # Extract value
            value = observation.get('value')
            if value == '.':
                return  # Missing data
            
            meta = {
                'series_id': series_id,
                'value': value,
                'realtime_start': observation.get('realtime_start'),
                'realtime_end': observation.get('realtime_end')
            }
            
            event = ExternalEvent(
                source='fred',
                event_type='macro_indicator',
                timestamp=timestamp,
                title=f"{series_id}: {value}",
                url=f"https://fred.stlouisfed.org/series/{series_id}",
                meta_json=json.dumps(meta)
            )
            
            with session_scope() as session:
                # Check for duplicate
                existing = session.query(ExternalEvent).filter_by(
                    source='fred',
                    timestamp=timestamp,
                    title=event.title
                ).first()
                
                if not existing:
                    session.add(event)
        
        except Exception as e:
            logger.error(f"Failed to store FRED observation: {e}")
    
    def ingest_gdelt_news(self):
        """Fetch and store latest GDELT news."""
        if not config.enable_gdelt:
            logger.debug("GDELT ingestion disabled")
            return
        
        logger.info("Fetching GDELT news...")
        articles = self.fetch_gdelt_news()
        
        new_count = 0
        for article in articles:
            # Only store if we have a URL
            if article.get('url'):
                self.store_gdelt_article(article)
                new_count += 1
        
        logger.info(f"Stored {new_count} new GDELT articles")
    
    def ingest_fred_data(self):
        """Fetch and store latest FRED data."""
        if not config.enable_fred:
            logger.debug("FRED ingestion disabled")
            return
        
        series_list = config.fred_series
        if not series_list:
            logger.debug("No FRED series configured")
            return
        
        logger.info(f"Fetching FRED data for {len(series_list)} series...")
        
        for series_id in series_list:
            observations = self.fetch_fred_series(series_id)
            
            for obs in observations:
                self.store_fred_observation(series_id, obs)
            
            time.sleep(0.5)  # Rate limiting
        
        logger.info("FRED data ingestion complete")
    
    def run_continuous(self):
        """Continuously fetch external event data."""
        interval = config.polling_intervals.get('external_events', 300)
        logger.info(f"Starting external events ingestion (interval: {interval}s)")
        
        while True:
            try:
                self.ingest_gdelt_news()
                self.ingest_fred_data()
                
                time.sleep(interval)
            
            except KeyboardInterrupt:
                logger.info("External events ingestion stopped by user")
                break
            except Exception as e:
                logger.error(f"Error in external events ingestion loop: {e}")
                time.sleep(interval)


def run_ingester():
    """Entry point for running the ingester."""
    ingester = ExternalEventsIngester()
    ingester.run_continuous()


if __name__ == "__main__":
    run_ingester()
