# Polymarket Real Trading Bot V1

Real trading bot for Polymarket BTC 15-minute markets using the undervalued strategy.

## Quick Start

```bash
# 1. Install dependencies
pip install -e .

# 2. Copy .env.example to .env and fill in your credentials
cp .env.example .env

# 3. Verify configuration
python verify_config.py

# 4. Run the dashboard
python -m web.api
```

Open http://localhost:8004 in your browser.

## Features

- **BTC Only**: Trades only BTC 15-minute prediction markets
- **Undervalued Strategy**: Buys when price ≤ $0.48
- **Fixed Order Size**: 5 shares per trade (~$2.50)
- **Auto-Claim**: Automatically redeems winning positions
- **Dashboard**: Real-time monitoring on port 8004
- **Safety Features**: Dry run mode, balance threshold, rate limiting

## Documentation

- [ROADMAP.md](ROADMAP.md) - Complete setup guide
- [.env.example](.env.example) - Configuration template

## Safety

⚠️ **DRY_RUN_MODE is enabled by default** - no real trades until you explicitly disable it.
