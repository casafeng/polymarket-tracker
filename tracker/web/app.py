"""
Flask web dashboard for Polymarket trader tracker.
"""

from flask import Flask, render_template, jsonify, request
import json
from datetime import datetime, timedelta
from pathlib import Path
from tracker.config import config
from tracker.logger import get_logger
from tracker.db import session_scope, Trader, Trade, Market, BTCPrice
from tracker.analysis.reports import ReportGenerator
from sqlalchemy import or_

logger = get_logger('web.app')

app = Flask(__name__)
app.config['JSON_SORT_KEYS'] = False


def btc_price_filter():
    """Filter expression for BTC-only price rows in btc_prices table."""
    return or_(
        BTCPrice.source == 'coinbase',
        BTCPrice.source == 'polymarket_rtds',
        BTCPrice.source == 'coinbase_btc',
        BTCPrice.source == 'polymarket_rtds_btc',
    )


def get_system_status():
    """Get system status and ingestion health."""
    status = {
        'timestamp': datetime.utcnow().isoformat(),
        'database': 'connected',
        'ingesters': {}
    }
    
    with session_scope() as session:
        # Check last trade
        last_trade = session.query(Trade).order_by(Trade.timestamp.desc()).first()
        if last_trade:
            status['ingesters']['trades'] = {
                'last_update': last_trade.timestamp.isoformat(),
                'status': 'active' if (datetime.utcnow() - last_trade.timestamp).seconds < 300 else 'stale'
            }
        
        # Check last BTC price
        last_btc = (
            session.query(BTCPrice)
            .filter(btc_price_filter())
            .order_by(BTCPrice.timestamp.desc())
            .first()
        )
        if last_btc:
            status['ingesters']['btc_prices'] = {
                'last_update': last_btc.timestamp.isoformat(),
                'price': last_btc.price,
                'status': 'active' if (datetime.utcnow() - last_btc.timestamp).seconds < 60 else 'stale'
            }
        
        # Count markets
        market_count = session.query(Market).filter_by(active=True).count()
        status['markets'] = {
            'active_count': market_count
        }
    
    return status


@app.route('/')
def index():
    """Overview page."""
    with session_scope() as session:
        traders = session.query(Trader).all()
        
        trader_list = []
        for trader in traders:
            trade_count = session.query(Trade).filter_by(wallet=trader.wallet).count()
            
            trader_list.append({
                'wallet': trader.wallet,
                'display_name': trader.display_name,
                'trade_count': trade_count,
                'last_seen': trader.last_seen.isoformat() if trader.last_seen else None
            })
    
    status = get_system_status()
    
    return render_template('index.html', traders=trader_list, status=status)


@app.route('/trader/<wallet>')
def trader_detail(wallet):
    """Trader detail page."""
    with session_scope() as session:
        trader = session.query(Trader).filter_by(wallet=wallet).first()
        
        if not trader:
            return "Trader not found", 404
        
        # Get recent trades
        trades = session.query(Trade).filter_by(wallet=wallet).order_by(Trade.timestamp.desc()).limit(100).all()
        
        # Convert to dictionaries INSIDE the session
        trader_dict = {
            'wallet': trader.wallet,
            'display_name': trader.display_name,
            'last_seen': trader.last_seen
        }
        
        trade_list = [{
            'timestamp': t.timestamp.isoformat(),
            'market_id': t.market_id,
            'crypto_asset': t.market_id.split('_')[0] if t.market_id and '_' in t.market_id else '???',
            'side': t.side,
            'size': t.size,
            'price': t.price
        } for t in trades]
    
    # Check for existing reports
    report_dir = Path('reports') / wallet[:10]
    has_report = report_dir.exists() and (report_dir / 'strategy.json').exists()
    
    strategy_data = None
    if has_report:
        with open(report_dir / 'strategy.json', 'r') as f:
            strategy_data = json.load(f)
    
    # Create a simple object to pass to template
    class TraderObj:
        def __init__(self, data):
            self.wallet = data['wallet']
            self.display_name = data['display_name']
            self.last_seen = data['last_seen']
    
    trader_obj = TraderObj(trader_dict)
    
    return render_template(
        'trader_detail.html',
        trader=trader_obj,
        trades=trade_list,
        has_report=has_report,
        strategy=strategy_data
    )


@app.route('/markets')
def markets():
    """Markets list page."""
    with session_scope() as session:
        markets = session.query(Market).filter_by(active=True).order_by(Market.updated_at.desc()).all()
        
        market_list = []
        for market in markets:
            try:
                token_ids = json.loads(market.token_ids_json)
            except:
                token_ids = []
            
            market_list.append({
                'market_id': market.market_id,
                'title': market.title,
                'token_ids': token_ids,
                'end_date': market.end_date.isoformat() if market.end_date else None
            })
    
    return render_template('markets.html', markets=market_list)


@app.route('/diagnostics')
def diagnostics():
    """Diagnostics and health dashboard."""
    status = get_system_status()
    
    with session_scope() as session:
        # Count records
        stats = {
            'total_trades': session.query(Trade).count(),
            'total_traders': session.query(Trader).count(),
            'total_markets': session.query(Market).count(),
            'total_btc_prices': session.query(BTCPrice).count()
        }
        trades_by_asset = {
            'BTC': session.query(Trade).filter(Trade.market_id.like('BTC_%')).count(),
            'ETH': session.query(Trade).filter(Trade.market_id.like('ETH_%')).count(),
            'SOL': session.query(Trade).filter(Trade.market_id.like('SOL_%')).count(),
            'XRP': session.query(Trade).filter(Trade.market_id.like('XRP_%')).count(),
        }
        
        # Recent activity
        recent_trades = session.query(Trade).order_by(Trade.timestamp.desc()).limit(10).all()
        recent_trade_list = [{
            'wallet': t.wallet[:10],
            'timestamp': t.timestamp.isoformat(),
            'side': t.side,
            'price': t.price
        } for t in recent_trades]
    
    return render_template(
        'diagnostics.html',
        status=status,
        stats=stats,
        trades_by_asset=trades_by_asset,
        recent_trades=recent_trade_list
    )


@app.route('/api/status')
def api_status():
    """JSON endpoint for system status."""
    return jsonify(get_system_status())


@app.route('/api/trader/<wallet>/trades')
def api_trader_trades(wallet):
    """JSON endpoint for trader trades."""
    limit = request.args.get('limit', 100, type=int)
    
    with session_scope() as session:
        trades = session.query(Trade).filter_by(wallet=wallet).order_by(Trade.timestamp.desc()).limit(limit).all()
        
        trade_list = [{
            'timestamp': t.timestamp.isoformat(),
            'market_id': t.market_id,
            'token_id': t.token_id,
            'side': t.side,
            'size': t.size,
            'price': t.price,
            'transaction_hash': t.transaction_hash
        } for t in trades]
    
    return jsonify({'trades': trade_list})


@app.route('/api/btc_prices')
def api_btc_prices():
    """JSON endpoint for BTC prices."""
    hours = request.args.get('hours', 24, type=int)
    since = datetime.utcnow() - timedelta(hours=hours)
    
    with session_scope() as session:
        prices = (
            session.query(BTCPrice)
            .filter(btc_price_filter(), BTCPrice.timestamp >= since)
            .order_by(BTCPrice.timestamp)
            .all()
        )
        
        price_list = [{
            'timestamp': p.timestamp.isoformat(),
            'price': p.price,
            'source': p.source
        } for p in prices]
    
    return jsonify({'prices': price_list})


@app.route('/api/generate_report/<wallet>', methods=['POST'])
def api_generate_report(wallet):
    """Generate analysis report for a trader."""
    try:
        generator = ReportGenerator()
        report_path = generator.generate_trader_report(wallet)
        generator.generate_summary_csv(wallet)
        
        return jsonify({
            'success': True,
            'report_path': report_path,
            'message': f'Report generated successfully for {wallet[:10]}'
        })
    except Exception as e:
        logger.error(f"Failed to generate report: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


def run_app():
    """Run Flask application."""
    web_config = config.web_config
    
    host = web_config.get('host', '127.0.0.1')
    port = web_config.get('port', 5000)
    debug = web_config.get('debug', False)
    
    logger.info(f"Starting web server on {host}:{port}")
    app.run(host=host, port=port, debug=debug, use_reloader=False)


if __name__ == '__main__':
    run_app()
