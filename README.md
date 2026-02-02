# Polymarket Momentum Bot V3.0 - Multi-Asset

A real trading bot for Polymarket 15-minute BTC and XRP prediction markets using the **Momentum Strategy**.

## Features

- **Multi-Asset Trading**: Trade BTC and XRP markets simultaneously
- **Momentum Strategy**: Buys when price ≥ $0.52 (configurable threshold)
- **Real-Time Dashboard**: Track both assets with combined and per-asset metrics
- **Individual Controls**: Start/stop each asset independently or together
- **Auto-Claim**: Automatically claims winning positions
- **Dry Run Mode**: Test without real funds

## Quick Start

1. **Install dependencies**:
   ```bash
   pip install -e .
   ```

2. **Configure environment**:
   ```bash
   cp .env.example .env
   # Edit .env with your credentials
   ```

3. **Run the dashboard**:
   ```bash
   python -m web.api
   ```

4. **Open the dashboard**: http://localhost:8004

5. **Start trading**: Click "▶ Start All" or start individual assets

## Configuration

Key settings in `.env`:

| Variable | Default | Description |
|----------|---------|-------------|
| `DRY_RUN_MODE` | `true` | Set to `false` for real trading |
| `ENABLED_ASSETS` | `BTC,XRP` | Comma-separated list of assets |
| `MOMENTUM_THRESHOLD` | `0.52` | Buy when price ≥ this |
| `ORDER_SIZE_SHARES` | `5` | Shares per trade |
| `ENTRY_WINDOW_START` | `330` | Entry window start (5m30s before start) |
| `ENTRY_WINDOW_END` | `30` | Entry window end (30s before start) |

## Dashboard

The V3.0 dashboard includes:

- **Combined Metrics**: Total P&L, ROI, Win Rate, Trades, Volume
- **Per-Asset Cards**: BTC and XRP prices, countdown, metrics
- **Separate Trade Tables**: Newest trades first, show all button
- **Controls**: Start All / Stop All + individual asset controls
- **Export**: JSON, CSV, Markdown reports

## Strategy

The bot uses the **Momentum Strategy**:

1. Monitors t+1 markets (next to become active)
2. During entry window (5:30 to 0:30 before market start)
3. If UP or DOWN price ≥ threshold → place limit buy order
4. Order fills at market price
5. Wait for resolution → win $1/share or lose entry price

## Safety

- Start with `DRY_RUN_MODE=true` (no real money)
- Test thoroughly before enabling real trading
- Never share your `PRIVATE_KEY`
- Monitor the dashboard regularly

## Requirements

- Python 3.10+
- Polymarket account with API credentials
- USDC balance on Polygon

## License

MIT
