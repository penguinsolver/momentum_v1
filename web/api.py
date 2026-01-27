"""FastAPI backend for the real trading dashboard."""
import asyncio
import time
import json
import csv
import io
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config import get_config, setup_logging
from src.market_tracker import get_market_tracker
from src.strategy_engine import get_trading_engine
from src.real_trading_client import get_trading_client


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifecycle."""
    setup_logging()
    
    # Initialize market tracker
    tracker = get_market_tracker()
    await tracker.refresh()
    print("Market tracker initialized for BTC")
    
    # Initialize trading client
    client = get_trading_client()
    await client.initialize()
    print("Trading client initialized")
    
    yield
    
    # Cleanup
    engine = get_trading_engine()
    await engine.stop()
    await tracker.close()


app = FastAPI(title="Polymarket Real Trading V1", lifespan=lifespan)

static_dir = Path(__file__).parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")


# ==================== PAGE ROUTES ====================

@app.get("/")
async def index():
    """Main dashboard."""
    return FileResponse(static_dir / "index.html")


# ==================== BOT CONTROL API ====================

@app.get("/api/status")
async def get_status():
    """Get overall system status."""
    engine = get_trading_engine()
    trading_client = get_trading_client()
    
    # Get balance
    balance = await trading_client.get_balance()
    
    portfolio = {
        "usdc_balance": balance,
        "positions_value": 0.0,
    }
    
    return {
        "engine": engine.get_status(),
        "portfolio": portfolio,
        "balance": balance,
        "timestamp": time.time(),
    }


@app.post("/api/start")
async def start_bot():
    """Start the trading bot."""
    engine = get_trading_engine()
    success = await engine.start()
    
    if success:
        return {"success": True, "message": "Bot started"}
    else:
        return JSONResponse(
            {"success": False, "message": "Failed to start bot"},
            status_code=500
        )


@app.post("/api/stop")
async def stop_bot():
    """Stop the trading bot."""
    engine = get_trading_engine()
    await engine.stop()
    return {"success": True, "message": "Bot stopped"}


# ==================== TRADING DATA API ====================

@app.get("/api/orders")
async def get_orders(limit: Optional[int] = Query(None)):
    """Get orders with optional limit."""
    engine = get_trading_engine()
    orders = engine.get_orders(limit)
    return {
        "orders": [o.to_dict() for o in orders],
        "total": len(engine.get_orders()),
    }


@app.get("/api/trades")
async def get_trades(limit: Optional[int] = Query(None)):
    """Get trades with optional limit."""
    engine = get_trading_engine()
    trades = engine.get_trades(limit)
    return {
        "trades": [t.to_dict() for t in trades],
        "total": len(engine.get_trades()),
    }


@app.get("/api/metrics")
async def get_metrics():
    """Get trading metrics."""
    engine = get_trading_engine()
    trading_client = get_trading_client()
    
    balance = await trading_client.get_balance()
    metrics = engine.get_metrics()
    
    return {
        "metrics": metrics.to_dict(),
        "balance": balance,
        "total_value": balance + sum(t.invested for t in engine.get_trades() if t.result.value == "pending"),
    }


@app.get("/api/markets")
async def get_markets():
    """Get current market data."""
    tracker = get_market_tracker()
    await tracker.refresh()
    return tracker.get_status()


@app.get("/api/prices")
async def get_prices():
    """Get current prices for BTC t+1 market."""
    tracker = get_market_tracker()
    await tracker.refresh()
    
    t1 = tracker.get_t1_market()
    if not t1:
        return {"error": "No t+1 market found"}
    
    trading_client = get_trading_client()
    up_price, down_price = await trading_client.get_book_prices(
        t1.up_token_id, t1.down_token_id
    )
    
    config = get_config()
    
    return {
        "market_slug": t1.slug,
        "countdown": t1.countdown_to_active(),
        "up_price": up_price,
        "down_price": down_price,
        "threshold": config.undervalued_threshold,
        "order_size": config.order_size,
    }


@app.get("/api/portfolio")
async def get_portfolio():
    """Get portfolio information with Polymarket links."""
    config = get_config()
    trading_client = get_trading_client()
    
    balance = await trading_client.get_balance()
    positions = await trading_client.get_positions()
    
    return {
        "balance": balance,
        "positions": positions,
        "wallet_address": config.wallet_address,
        "portfolio_url": config.get_polymarket_portfolio_url(),
        "positions_url": config.get_polymarket_positions_url(),
    }


# ==================== EXPORT API ====================

@app.get("/api/export/trades")
async def export_trades(format: str = Query("json")):
    """Export trades as JSON, CSV, or Markdown."""
    engine = get_trading_engine()
    trades = engine.get_trades()
    
    if format.lower() == "csv":
        output = io.StringIO()
        if trades:
            writer = csv.DictWriter(output, fieldnames=trades[0].to_dict().keys())
            writer.writeheader()
            for t in trades:
                writer.writerow(t.to_dict())
        
        content = output.getvalue()
        return PlainTextResponse(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=trades.csv"}
        )
    
    elif format.lower() == "md":
        lines = [
            "# Trade History",
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "| Time | Outcome | Price | Size | Result | P&L |",
            "|------|---------|-------|------|--------|-----|",
        ]
        for t in trades:
            time_str = datetime.fromtimestamp(t.entry_time).strftime("%H:%M:%S")
            pnl_str = f"${t.pnl:.2f}" if t.result.value != "pending" else "Pending"
            lines.append(f"| {time_str} | {t.outcome.value} | ${t.entry_price:.2f} | {t.size} | {t.result.value.upper()} | {pnl_str} |")
        
        metrics = engine.get_metrics()
        lines.extend([
            "",
            "## Summary",
            f"- Total Trades: {metrics.total_trades}",
            f"- Wins: {metrics.wins}",
            f"- Losses: {metrics.losses}",
            f"- Pending: {metrics.pending}",
            f"- Win Rate: {metrics.win_rate:.1f}%",
            f"- Total P&L: ${metrics.total_pnl:.2f}",
            f"- ROI: {metrics.roi:.1f}%",
        ])
        
        content = "\n".join(lines)
        return PlainTextResponse(
            content=content,
            media_type="text/markdown",
            headers={"Content-Disposition": "attachment; filename=trades.md"}
        )
    
    else:  # JSON
        return {
            "trades": [t.to_dict() for t in trades],
            "metrics": engine.get_metrics().to_dict(),
            "exported_at": datetime.now().isoformat(),
        }


@app.get("/api/export/logs")
async def export_logs():
    """Export recent logs."""
    logs_path = Path(__file__).parent.parent / "logs" / "trading.log"
    
    if not logs_path.exists():
        return PlainTextResponse(
            content="No logs available",
            media_type="text/plain"
        )
    
    try:
        with open(logs_path, 'r') as f:
            # Read last 1000 lines
            lines = f.readlines()[-1000:]
            content = "".join(lines)
        
        return PlainTextResponse(
            content=content,
            media_type="text/plain",
            headers={"Content-Disposition": "attachment; filename=trading.log"}
        )
    except Exception as e:
        return PlainTextResponse(
            content=f"Error reading logs: {e}",
            media_type="text/plain"
        )


# ==================== WEBSOCKET ====================

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket for real-time updates."""
    await websocket.accept()
    
    try:
        while True:
            engine = get_trading_engine()
            tracker = get_market_tracker()
            trading_client = get_trading_client()
            
            # Get prices
            t1 = tracker.get_t1_market()
            prices = None
            if t1:
                up_price, down_price = await trading_client.get_book_prices(
                    t1.up_token_id, t1.down_token_id
                )
                prices = {
                    "up": up_price,
                    "down": down_price,
                    "countdown": t1.countdown_to_active(),
                    "market_slug": t1.slug,
                }
            
            # Get balance
            balance = await trading_client.get_balance()
            
            portfolio = {
                "usdc_balance": balance,
                "positions_value": 0.0,  # TODO: Implement positions value
            }
            
            state = {
                "timestamp": time.time(),
                "engine": engine.get_status(),
                "prices": prices,
                "portfolio": portfolio,
                "balance": balance,  # Keep for backward compatibility
                "metrics": engine.get_metrics().to_dict(),
                "health": engine.get_health_status().to_dict(),
                "orders": [o.to_dict() for o in engine.get_orders(limit=10)],
                "trades": [t.to_dict() for t in engine.get_trades(limit=10)],
            }
            
            await websocket.send_json(state)
            await asyncio.sleep(2)
            
    except WebSocketDisconnect:
        pass


if __name__ == "__main__":
    config = get_config()
    print(f"Starting Polymarket Real Trading V1 on port {config.dashboard_port}...")
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=config.dashboard_port)
