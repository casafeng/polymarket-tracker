"""
Generate analysis reports and visualizations.
"""

import json
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend
import matplotlib.pyplot as plt
import seaborn as sns
import pandas as pd
from pathlib import Path
from typing import Dict, List
from tracker.analysis.features import FeatureEngine
from tracker.analysis.strategy_models import StrategyInference
from tracker.logger import get_logger

logger = get_logger('analysis.reports')

# Set style
sns.set_style('whitegrid')
plt.rcParams['figure.figsize'] = (12, 6)


class ReportGenerator:
    """Generate analysis reports and visualizations."""
    
    def __init__(self, output_dir: str = "reports"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
    
    def generate_trader_report(self, wallet: str) -> str:
        """
        Generate comprehensive trader report.
        
        Args:
            wallet: Trader wallet address
        
        Returns:
            Path to generated report directory
        """
        logger.info(f"Generating report for trader: {wallet}")
        
        trader_dir = self.output_dir / wallet[:10]
        trader_dir.mkdir(exist_ok=True)
        
        # Generate features
        feature_engine = FeatureEngine(wallet)
        feature_report = feature_engine.generate_feature_report()
        
        # Save feature report as JSON
        with open(trader_dir / 'features.json', 'w') as f:
            json.dump(feature_report, f, indent=2, default=str)

        # Generate per-asset reports
        asset_reports = {}
        for asset in ['BTC', 'ETH', 'SOL', 'XRP']:
            asset_report = feature_engine.analyze_by_asset(asset)
            asset_reports[asset] = asset_report
            with open(trader_dir / f'{asset}_analysis.json', 'w') as f:
                json.dump(asset_report, f, indent=2, default=str)

        with open(trader_dir / 'asset_reports.json', 'w') as f:
            json.dump(asset_reports, f, indent=2, default=str)
        
        # Generate strategy inference
        strategy_inference = StrategyInference(wallet)
        strategy_report = strategy_inference.generate_strategy_report()
        
        # Save strategy report as JSON
        with open(trader_dir / 'strategy.json', 'w') as f:
            json.dump(strategy_report, f, indent=2, default=str)
        
        # Generate visualizations
        self.generate_visualizations(wallet, feature_report, trader_dir)
        
        logger.info(f"Report generated at: {trader_dir}")
        return str(trader_dir)
    
    def generate_visualizations(self, wallet: str, feature_report: Dict, output_dir: Path):
        """Generate visualization plots."""
        
        # 1. Temporal activity heatmap
        try:
            temporal = feature_report.get('temporal_features', {})
            hour_dist = temporal.get('hour_distribution', {})
            
            if hour_dist:
                hours = list(range(24))
                counts = [hour_dist.get(h, 0) for h in hours]
                
                plt.figure(figsize=(12, 4))
                plt.bar(hours, counts, color='steelblue')
                plt.xlabel('Hour of Day (UTC)')
                plt.ylabel('Number of Trades')
                plt.title(f'Trading Activity by Hour - {wallet[:10]}')
                plt.xticks(hours)
                plt.tight_layout()
                plt.savefig(output_dir / 'activity_by_hour.png', dpi=150)
                plt.close()
        except Exception as e:
            logger.error(f"Failed to generate hour chart: {e}")
        
        # 2. Day of week distribution
        try:
            day_dist = temporal.get('day_of_week_distribution', {})
            
            if day_dist:
                days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
                counts = [day_dist.get(i, 0) for i in range(7)]
                
                plt.figure(figsize=(10, 4))
                plt.bar(days, counts, color='coral')
                plt.xlabel('Day of Week')
                plt.ylabel('Number of Trades')
                plt.title(f'Trading Activity by Day - {wallet[:10]}')
                plt.tight_layout()
                plt.savefig(output_dir / 'activity_by_day.png', dpi=150)
                plt.close()
        except Exception as e:
            logger.error(f"Failed to generate day chart: {e}")
        
        # 3. Reaction features scatter plot
        try:
            reaction_features = feature_report.get('reaction_features', [])
            
            if reaction_features and len(reaction_features) > 0:
                df = pd.DataFrame(reaction_features)
                df['side_color'] = df['side'].map({'BUY': 'green', 'SELL': 'red', 'buy': 'green', 'sell': 'red'})
                
                if 'btc_return_15m' in df.columns and not df['btc_return_15m'].isna().all():
                    plt.figure(figsize=(12, 6))
                    
                    for side in ['BUY', 'SELL', 'buy', 'sell']:
                        subset = df[df['side'].str.upper() == side.upper()]
                        if not subset.empty and 'btc_return_15m' in subset.columns:
                            color = 'green' if side.upper() == 'BUY' else 'red'
                            plt.scatter(
                                range(len(subset)),
                                subset['btc_return_15m'] * 100,
                                c=color,
                                label=side.upper(),
                                alpha=0.6
                            )
                    
                    plt.axhline(0, color='black', linestyle='--', linewidth=0.5)
                    plt.xlabel('Trade Index')
                    plt.ylabel('BTC 15m Forward Return (%)')
                    plt.title(f'Trade Performance - {wallet[:10]}')
                    plt.legend()
                    plt.tight_layout()
                    plt.savefig(output_dir / 'trade_performance.png', dpi=150)
                    plt.close()
        except Exception as e:
            logger.error(f"Failed to generate performance chart: {e}")
    
    def generate_summary_csv(self, wallet: str) -> str:
        """Generate CSV summary of trader metrics."""
        trader_dir = self.output_dir / wallet[:10]
        
        # Load strategy report
        strategy_file = trader_dir / 'strategy.json'
        if not strategy_file.exists():
            logger.warning(f"Strategy report not found for {wallet}")
            return ""
        
        with open(strategy_file, 'r') as f:
            strategy_report = json.load(f)
        
        # Extract key metrics
        classification = strategy_report.get('classification', {})
        
        summary_data = {
            'wallet': wallet,
            'strategy': classification.get('strategy', 'unknown'),
            'confidence': classification.get('confidence', 0),
            'total_trades': classification.get('total_trades_analyzed', 0),
            'forward_corr_1m': classification.get('metrics', {}).get('forward_correlation_1m', 0),
            'forward_corr_5m': classification.get('metrics', {}).get('forward_correlation_5m', 0),
            'forward_corr_15m': classification.get('metrics', {}).get('forward_correlation_15m', 0)
        }
        
        # Save as CSV
        df = pd.DataFrame([summary_data])
        csv_path = trader_dir / 'summary.csv'
        df.to_csv(csv_path, index=False)
        
        logger.info(f"Summary CSV saved: {csv_path}")
        return str(csv_path)


def generate_all_reports(wallets: List[str]) -> List[str]:
    """
    Generate reports for all specified wallets.
    
    Args:
        wallets: List of wallet addresses
    
    Returns:
        List of report directory paths
    """
    generator = ReportGenerator()
    report_paths = []
    
    for wallet in wallets:
        try:
            path = generator.generate_trader_report(wallet)
            generator.generate_summary_csv(wallet)
            report_paths.append(path)
        except Exception as e:
            logger.error(f"Failed to generate report for {wallet}: {e}")
    
    return report_paths


if __name__ == "__main__":
    from tracker.config import config
    
    wallets = [t['wallet'] for t in config.traders]
    generate_all_reports(wallets)
