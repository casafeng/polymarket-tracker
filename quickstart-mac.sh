#!/bin/bash
# Quick Start Script for Polymarket Tracker (macOS)

set -e

echo "========================================="
echo "Polymarket Tracker - Quick Start (macOS)"
echo "========================================="
echo ""

# Check Python version
echo "Checking Python installation..."
if ! command -v python3 &> /dev/null; then
    echo "❌ Python 3 not found!"
    echo "Please install Python 3.11+ from:"
    echo "  brew install python@3.11"
    exit 1
fi

PYTHON_VERSION=$(python3 --version | cut -d' ' -f2 | cut -d'.' -f1,2)
echo "✓ Found Python $PYTHON_VERSION"

# Create virtual environment
if [ ! -d "venv" ]; then
    echo ""
    echo "Creating virtual environment..."
    python3 -m venv venv
    echo "✓ Virtual environment created"
else
    echo "✓ Virtual environment already exists"
fi

# Activate virtual environment
echo ""
echo "Activating virtual environment..."
source venv/bin/activate

# Install dependencies
echo ""
echo "Installing dependencies..."
pip install --upgrade pip -q
pip install -r requirements.txt -q
echo "✓ Dependencies installed"

# Initialize database
echo ""
echo "Initializing database..."
if [ ! -f "tracker.db" ]; then
    python -m tracker.db.migrate
    echo "✓ Database initialized"
else
    echo "✓ Database already exists"
fi

# Check configuration
echo ""
echo "Checking configuration..."
if grep -q "0x0000000000000000000000000000000000000000" config.yaml; then
    echo "⚠️  WARNING: You're using the demo wallet address"
    echo "   Edit config.yaml and add real Polymarket wallet addresses"
fi

echo ""
echo "========================================="
echo "Setup Complete!"
echo "========================================="
echo ""
echo "To start the tracker:"
echo "  1. Make sure you've edited config.yaml with your wallet addresses"
echo "  2. Run: python -m tracker.run_all"
echo ""
echo "The dashboard will be available at: http://127.0.0.1:5000"
echo ""
echo "Press Ctrl+C to stop the tracker when running"
echo ""
