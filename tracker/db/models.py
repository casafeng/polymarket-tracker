"""
Database models for the Polymarket tracker system.
"""

from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, Text, Index,
    UniqueConstraint, func
)
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()


class Trader(Base):
    """Tracked Polymarket trader."""
    __tablename__ = 'traders'
    
    wallet = Column(String(42), primary_key=True)
    display_name = Column(String(255))
    profile_image = Column(String(512))
    bio = Column(Text)
    last_seen = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    def __repr__(self):
        return f"<Trader(wallet={self.wallet}, name={self.display_name})>"


class Market(Base):
    """Polymarket market metadata."""
    __tablename__ = 'markets'
    
    market_id = Column(String(128), primary_key=True)  # condition_id
    slug = Column(String(255), index=True)
    title = Column(Text)
    outcomes_json = Column(Text)  # JSON string
    token_ids_json = Column(Text)  # JSON string
    tags_json = Column(Text)  # JSON string
    active = Column(Boolean, default=True)
    end_date = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    def __repr__(self):
        return f"<Market(market_id={self.market_id}, title={self.title})>"


class Trade(Base):
    """Polymarket trade record."""
    __tablename__ = 'trades'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    wallet = Column(String(42), index=True, nullable=False)
    market_id = Column(String(128), index=True)
    token_id = Column(String(128), index=True)
    side = Column(String(10))  # BUY or SELL
    size = Column(Float)
    price = Column(Float)
    timestamp = Column(DateTime, index=True, nullable=False)
    transaction_hash = Column(String(66), unique=True, nullable=True)
    raw_json = Column(Text)  # Store complete API response
    created_at = Column(DateTime, default=datetime.utcnow)
    
    __table_args__ = (
        Index('idx_wallet_timestamp', 'wallet', 'timestamp'),
        Index('idx_token_timestamp', 'token_id', 'timestamp'),
    )
    
    def __repr__(self):
        return f"<Trade(wallet={self.wallet}, side={self.side}, price={self.price})>"


class OrderBookSnapshot(Base):
    """Order book snapshot at a point in time."""
    __tablename__ = 'orderbook_snapshots'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    token_id = Column(String(128), index=True, nullable=False)
    timestamp = Column(DateTime, index=True, nullable=False)
    bids_json = Column(Text)  # JSON: [[price, size], ...]
    asks_json = Column(Text)  # JSON: [[price, size], ...]
    
    __table_args__ = (
        Index('idx_token_timestamp_snap', 'token_id', 'timestamp'),
    )
    
    def __repr__(self):
        return f"<OrderBookSnapshot(token_id={self.token_id}, timestamp={self.timestamp})>"


class OrderBookUpdate(Base):
    """Real-time order book update from WebSocket."""
    __tablename__ = 'orderbook_updates'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    token_id = Column(String(128), index=True, nullable=False)
    timestamp = Column(DateTime, index=True, nullable=False)
    update_type = Column(String(20))  # 'book', 'trade', etc.
    update_json = Column(Text)  # Full update message
    
    def __repr__(self):
        return f"<OrderBookUpdate(token_id={self.token_id}, type={self.update_type})>"


class MarketPrice(Base):
    """Market token price history."""
    __tablename__ = 'market_prices'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    token_id = Column(String(128), index=True, nullable=False)
    timestamp = Column(DateTime, index=True, nullable=False)
    price = Column(Float, nullable=False)
    
    __table_args__ = (
        UniqueConstraint('token_id', 'timestamp', name='uix_token_timestamp'),
    )
    
    def __repr__(self):
        return f"<MarketPrice(token_id={self.token_id}, price={self.price})>"


class BTCPrice(Base):
    """BTC spot price data."""
    __tablename__ = 'btc_prices'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(50), index=True, nullable=False)  # 'polymarket_rtds', 'coinbase'
    timestamp = Column(DateTime, index=True, nullable=False)
    price = Column(Float, nullable=False)
    volume = Column(Float, nullable=True)
    
    __table_args__ = (
        UniqueConstraint('source', 'timestamp', name='uix_source_timestamp'),
    )
    
    def __repr__(self):
        return f"<BTCPrice(source={self.source}, price={self.price}, timestamp={self.timestamp})>"


class ExternalEvent(Base):
    """External event data (news, macro indicators)."""
    __tablename__ = 'external_events'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(50), index=True, nullable=False)  # 'gdelt', 'fred'
    event_type = Column(String(100))  # 'news', 'macro_indicator'
    timestamp = Column(DateTime, index=True, nullable=False)
    title = Column(Text)
    url = Column(String(512))
    meta_json = Column(Text)  # Additional metadata
    created_at = Column(DateTime, default=datetime.utcnow)
    
    __table_args__ = (
        Index('idx_source_timestamp', 'source', 'timestamp'),
    )
    
    def __repr__(self):
        return f"<ExternalEvent(source={self.source}, title={self.title})>"
