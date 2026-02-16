"""
Configuration management for the tracker system.
"""

import os
import yaml
from pathlib import Path
from dotenv import load_dotenv
from typing import Dict, Any, List

# Load environment variables
load_dotenv()


class Config:
    """Application configuration loaded from YAML and environment variables."""
    
    def __init__(self, config_path: str = "config.yaml"):
        self.config_path = Path(config_path)
        self._config: Dict[str, Any] = {}
        self.load()
    
    def load(self):
        """Load configuration from YAML file."""
        if not self.config_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {self.config_path}")
        
        with open(self.config_path, 'r') as f:
            self._config = yaml.safe_load(f)
    
    def get(self, key: str, default=None):
        """Get configuration value by key (supports dot notation)."""
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return default
        return value if value is not None else default
    
    @property
    def traders(self) -> List[Dict[str, str]]:
        """Get list of traders to track."""
        return self.get('traders', [])
    
    @property
    def database_url(self) -> str:
        """Get database connection URL."""
        return self.get('database.url', 'sqlite:///tracker.db')
    
    @property
    def polling_intervals(self) -> Dict[str, int]:
        """Get polling intervals for different data sources."""
        return self.get('polling', {})
    
    @property
    def web_config(self) -> Dict[str, Any]:
        """Get web server configuration."""
        return self.get('web', {})
    
    @property
    def logging_config(self) -> Dict[str, Any]:
        """Get logging configuration."""
        return self.get('logging', {})
    
    @property
    def enable_gdelt(self) -> bool:
        """Check if GDELT news fetching is enabled."""
        return self.get('features.enable_gdelt', False)
    
    @property
    def enable_fred(self) -> bool:
        """Check if FRED data fetching is enabled."""
        return self.get('features.enable_fred', False)
    
    @property
    def fred_api_key(self) -> str:
        """Get FRED API key from environment."""
        return os.getenv('FRED_API_KEY', '')
    
    @property
    def fred_series(self) -> List[str]:
        """Get list of FRED series to track."""
        return self.get('features.fred_series', [])
    
    @property
    def market_tags(self) -> List[str]:
        """Get market tags to filter for."""
        return self.get('markets.tags', ['Crypto', 'Bitcoin'])
    
    @property
    def btc_price_primary(self) -> str:
        """Get primary BTC price source."""
        return self.get('btc_price_sources.primary', 'polymarket_rtds')
    
    @property
    def websocket_config(self) -> Dict[str, Any]:
        """Get WebSocket configuration."""
        return self.get('websocket', {})


# Global config instance
config = Config()
