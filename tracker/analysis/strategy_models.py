"""
Strategy inference models - clustering and classification.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Optional
from sklearn.preprocessing import StandardScaler
from sklearn.cluster import KMeans, DBSCAN
from sklearn.decomposition import PCA
from tracker.analysis.features import FeatureEngine
from tracker.logger import get_logger

logger = get_logger('analysis.strategy_models')


class StrategyInference:
    """Infer trading strategies from trader behavior."""
    
    def __init__(self, wallet: str):
        self.wallet = wallet
        self.feature_engine = FeatureEngine(wallet)
        self.features_df = None
    
    def prepare_features(self):
        """Prepare feature vectors for modeling."""
        logger.info(f"Preparing features for {self.wallet}")
        
        report = self.feature_engine.generate_feature_report()
        
        if 'error' in report:
            logger.warning(report['error'])
            return None
        
        # Extract reaction features
        reaction_features = report.get('reaction_features', [])
        
        if not reaction_features:
            logger.warning("No reaction features available")
            return None
        
        self.features_df = pd.DataFrame(reaction_features)
        
        # Drop rows with missing BTC returns
        self.features_df.dropna(subset=['btc_return_1m', 'btc_return_5m', 'btc_return_15m'], inplace=True)
        
        if self.features_df.empty:
            logger.warning("No complete feature rows after cleaning")
            return None
        
        return self.features_df
    
    def classify_strategy_simple(self) -> Dict:
        """
        Simple rule-based strategy classification.
        
        Returns:
            Strategy classification with confidence scores
        """
        if self.features_df is None or self.features_df.empty:
            return {'strategy': 'unknown', 'reason': 'insufficient data'}
        
        df = self.features_df.copy()
        
        # Analyze correlation between trade direction and future returns
        df['side_numeric'] = df['side'].map({'BUY': 1, 'SELL': -1, 'buy': 1, 'sell': -1})
        
        # Compute correlations
        corr_1m = df['side_numeric'].corr(df['btc_return_1m']) if 'btc_return_1m' in df.columns else 0
        corr_5m = df['side_numeric'].corr(df['btc_return_5m']) if 'btc_return_5m' in df.columns else 0
        corr_15m = df['side_numeric'].corr(df['btc_return_15m']) if 'btc_return_15m' in df.columns else 0
        
        # Momentum indicator: positive correlation means trader buys before price increases
        avg_corr = np.mean([corr_1m, corr_5m, corr_15m])
        
        # Analyze trade timing relative to recent price moves
        # Compute backward returns (did price just move before trade?)
        df['btc_return_lag_1m'] = df['btc_return_1m'].shift(1)
        
        lag_corr = df['side_numeric'].corr(df['btc_return_lag_1m']) if not df['btc_return_lag_1m'].isna().all() else 0
        
        # Strategy classification logic
        strategy = 'unknown'
        confidence = 0.0
        explanation = []
        
        if avg_corr > 0.1:
            strategy = 'predictive_momentum'
            confidence = min(abs(avg_corr), 0.9)
            explanation.append(f"Trades show positive correlation ({avg_corr:.3f}) with future returns, suggesting predictive ability")
        
        elif avg_corr < -0.1:
            strategy = 'contrarian'
            confidence = min(abs(avg_corr), 0.9)
            explanation.append(f"Trades show negative correlation ({avg_corr:.3f}) with future returns, suggesting contrarian or market-making style")
        
        elif lag_corr > 0.15:
            strategy = 'momentum_following'
            confidence = min(abs(lag_corr), 0.9)
            explanation.append(f"Trades follow recent price moves ({lag_corr:.3f} correlation), suggesting momentum following")
        
        elif lag_corr < -0.15:
            strategy = 'mean_reversion'
            confidence = min(abs(lag_corr), 0.9)
            explanation.append(f"Trades oppose recent price moves ({lag_corr:.3f} correlation), suggesting mean reversion")
        
        else:
            strategy = 'noise_trader'
            confidence = 0.5
            explanation.append("No clear correlation pattern detected, possibly noise trading or data insufficient")
        
        return {
            'strategy': strategy,
            'confidence': confidence,
            'metrics': {
                'forward_correlation_1m': corr_1m,
                'forward_correlation_5m': corr_5m,
                'forward_correlation_15m': corr_15m,
                'backward_correlation_1m': lag_corr
            },
            'explanation': ' '.join(explanation),
            'total_trades_analyzed': len(df)
        }
    
    def cluster_trades(self, n_clusters: int = 3) -> Dict:
        """
        Cluster trades by behavior patterns.
        
        Args:
            n_clusters: Number of clusters for K-means
        
        Returns:
            Clustering results
        """
        if self.features_df is None or self.features_df.empty:
            return {'error': 'No features available for clustering'}
        
        df = self.features_df.copy()
        
        # Select numeric features for clustering
        feature_cols = ['btc_return_1m', 'btc_return_5m', 'btc_return_15m', 'price']
        
        X = df[feature_cols].values
        
        # Standardize features
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        
        # K-means clustering
        kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
        df['cluster'] = kmeans.fit_predict(X_scaled)
        
        # Analyze cluster characteristics
        cluster_stats = []
        
        for i in range(n_clusters):
            cluster_data = df[df['cluster'] == i]
            
            stats = {
                'cluster_id': i,
                'size': len(cluster_data),
                'avg_btc_return_1m': cluster_data['btc_return_1m'].mean(),
                'avg_btc_return_5m': cluster_data['btc_return_5m'].mean(),
                'avg_btc_return_15m': cluster_data['btc_return_15m'].mean(),
                'buy_ratio': (cluster_data['side'].str.upper() == 'BUY').sum() / len(cluster_data)
            }
            
            cluster_stats.append(stats)
        
        return {
            'n_clusters': n_clusters,
            'cluster_stats': cluster_stats,
            'total_trades': len(df)
        }
    
    def generate_strategy_report(self) -> Dict:
        """Generate comprehensive strategy inference report."""
        logger.info(f"Generating strategy report for {self.wallet}")
        
        # Prepare features
        if self.prepare_features() is None:
            return {
                'wallet': self.wallet,
                'error': 'Insufficient data for strategy analysis'
            }
        
        # Run classification
        classification = self.classify_strategy_simple()
        
        # Run clustering
        clustering = self.cluster_trades(n_clusters=3)
        
        report = {
            'wallet': self.wallet,
            'classification': classification,
            'clustering': clustering,
            'generated_at': pd.Timestamp.now().isoformat()
        }
        
        return report
