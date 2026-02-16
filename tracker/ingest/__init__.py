"""
Data ingestion modules for Polymarket tracker.
"""

from tracker.ingest.polymarket_data import PolymarketDataIngester
from tracker.ingest.polymarket_gamma import PolymarketGammaIngester
from tracker.ingest.polymarket_clob import PolymarketCLOBIngester
from tracker.ingest.btc_prices import BTCPriceIngester
from tracker.ingest.external_events import ExternalEventsIngester

__all__ = [
    'PolymarketDataIngester',
    'PolymarketGammaIngester',
    'PolymarketCLOBIngester',
    'BTCPriceIngester',
    'ExternalEventsIngester'
]
