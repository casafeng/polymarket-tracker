"""
Main entry point for Polymarket Trader Tracker.
Runs all ingestion services and web dashboard.
"""

import sys
import threading
import time
import signal
import socket
from tracker.config import config
from tracker.logger import logger
from tracker.db import init_db
from tracker.ingest.polymarket_data import PolymarketDataIngester
from tracker.ingest.polymarket_gamma import PolymarketGammaIngester
from tracker.ingest.polymarket_clob import PolymarketCLOBIngester
from tracker.ingest.btc_prices import BTCPriceIngester
from tracker.ingest.external_events import ExternalEventsIngester
from tracker.web.app import run_app


class TrackerOrchestrator:
    """Orchestrates all tracker services."""
    
    def __init__(self):
        self.threads = []
        self.running = True
        self.dead_thread_warnings = set()

    def is_port_available(self, host: str, port: int) -> bool:
        """Check whether host:port is available for binding."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
                return True
            except OSError:
                return False
    
    def signal_handler(self, signum, frame):
        """Handle shutdown signals."""
        logger.info("Shutdown signal received, stopping all services...")
        self.running = False
        sys.exit(0)
    
    def start_ingester(self, ingester_class, name):
        """Start an ingester in a separate thread."""
        def run():
            try:
                logger.info(f"Starting {name}...")
                ingester = ingester_class()
                ingester.run_continuous()
            except Exception as e:
                logger.error(f"Error in {name}: {e}")
        
        thread = threading.Thread(target=run, daemon=True, name=name)
        thread.start()
        self.threads.append(thread)
        logger.info(f"{name} thread started")
    
    def start_web_server(self):
        """Start Flask web server in a separate thread."""
        host = config.web_config.get('host', '127.0.0.1')
        port = config.web_config.get('port', 5000)
        if not self.is_port_available(host, port):
            logger.error(f"Web server not started: {host}:{port} is already in use")
            return

        def run():
            try:
                logger.info("Starting web server...")
                run_app()
            except Exception as e:
                logger.error(f"Error in web server: {e}")
        
        thread = threading.Thread(target=run, daemon=True, name="WebServer")
        thread.start()
        self.threads.append(thread)
        logger.info("Web server thread started")
    
    def run(self):
        """Run all services."""
        # Register signal handlers
        signal.signal(signal.SIGINT, self.signal_handler)
        signal.signal(signal.SIGTERM, self.signal_handler)
        
        logger.info("="*60)
        logger.info("Polymarket Trader Tracker Starting")
        logger.info("="*60)
        
        # Initialize database
        logger.info("Initializing database...")
        init_db()
        
        # Start ingesters
        self.start_ingester(PolymarketDataIngester, "TradeIngester")
        time.sleep(1)  # Stagger startup
        
        self.start_ingester(PolymarketGammaIngester, "MarketIngester")
        time.sleep(1)
        
        self.start_ingester(PolymarketCLOBIngester, "CLOBIngester")
        time.sleep(1)
        
        self.start_ingester(BTCPriceIngester, "BTCPriceIngester")
        time.sleep(1)
        
        # Start external events ingester if enabled
        if config.enable_gdelt or config.enable_fred:
            self.start_ingester(ExternalEventsIngester, "ExternalEventsIngester")
            time.sleep(1)
        
        # Start web server
        self.start_web_server()
        time.sleep(2)
        
        logger.info("="*60)
        logger.info("All services started successfully!")
        logger.info(f"Web dashboard: http://{config.web_config.get('host', '127.0.0.1')}:{config.web_config.get('port', 5000)}")
        logger.info("Press Ctrl+C to stop")
        logger.info("="*60)
        
        # Keep main thread alive
        try:
            while self.running:
                time.sleep(1)
                
                # Check if any critical thread died
                for thread in self.threads:
                    if not thread.is_alive():
                        if thread.name not in self.dead_thread_warnings:
                            logger.warning(f"Thread {thread.name} died unexpectedly")
                            self.dead_thread_warnings.add(thread.name)
        
        except KeyboardInterrupt:
            logger.info("Shutdown initiated by user")
        
        finally:
            logger.info("All services stopped")


def main():
    """Main entry point."""
    orchestrator = TrackerOrchestrator()
    orchestrator.run()


if __name__ == "__main__":
    main()
