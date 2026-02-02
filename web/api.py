"""FastAPI backend for the real trading dashboard V2 - Multi-Asset."""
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
    await tracker.refresh_all()
    print(f"Market tracker initialized for assets: {get_config().enabled_assets}")
    
    # Initialize trading client
    client = get_trading_client()
    await client.initialize()
    print("Trading client initialized")
    
    yield
    
    # Cleanup
    engine = get_trading_engine()
    await engine.stop_all()
    await tracker.close()


app = FastAPI(title="Polymarket Momentum Bot V3 - Multi-Asset", lifespan=lifespan)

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
    
    balance = await trading_client.get_balance()
    
    return {
        "engine": engine.get_status(),
        "balance": balance,
        "timestamp": time.time(),
    }


@app.post("/api/start")
async def start_all():
    """Start all trading engines."""
    engine = get_trading_engine()
    success = await engine.start_all()
    
    if success:
        return {"success": True, "message": "All engines started"}
    else:
        return JSONResponse(
            {"success": False, "message": "Failed to start engines"},
            status_code=500
        )


@app.post("/api/stop")
async def stop_all():
    """Stop all trading engines."""
    engine = get_trading_engine()
    await engine.stop_all()
    return {"success": True, "message": "All engines stopped"}


@app.post("/api/start/{asset}")
async def start_asset(asset: str):
    """Start trading engine for a specific asset."""
    asset = asset.upper()
    engine = get_trading_engine()
    
    if asset not in get_config().enabled_assets:
        return JSONResponse(
            {"success": False, "message": f"Asset {asset} not enabled"},
            status_code=400
        )
    
    success = await engine.start(asset)
    
    if success:
        return {"success": True, "message": f"{asset} engine started"}
    else:
        return JSONResponse(
            {"success": False, "message": f"Failed to start {asset} engine"},
            status_code=500
        )


@app.post("/api/stop/{asset}")
async def stop_asset(asset: str):
    """Stop trading engine for a specific asset."""
    asset = asset.upper()
    engine = get_trading_engine()
    
    await engine.stop(asset)
    return {"success": True, "message": f"{asset} engine stopped"}


# ==================== TRADING DATA API ====================

@app.get("/api/orders")
async def get_orders(asset: Optional[str] = Query(None), limit: Optional[int] = Query(None)):
    """Get orders with optional asset filter and limit."""
    engine = get_trading_engine()
    asset_upper = asset.upper() if asset else None
    orders = engine.get_orders(asset_upper, limit)
    return {
        "orders": [o.to_dict() for o in orders],
        "total": len(engine.get_orders(asset_upper)),
    }


@app.get("/api/trades")
async def get_trades(asset: Optional[str] = Query(None), limit: Optional[int] = Query(None)):
    """Get trades with optional asset filter and limit."""
    engine = get_trading_engine()
    asset_upper = asset.upper() if asset else None
    trades = engine.get_trades(asset_upper, limit)
    return {
        "trades": [t.to_dict() for t in trades],
        "total": len(engine.get_trades(asset_upper)),
    }


@app.get("/api/trades/{asset}")
async def get_trades_for_asset(asset: str, limit: Optional[int] = Query(None)):
    """Get trades for a specific asset."""
    asset = asset.upper()
    engine = get_trading_engine()
    trades = engine.get_trades(asset, limit)
    return {
        "trades": [t.to_dict() for t in trades],
        "total": len(engine.get_trades(asset)),
        "asset": asset,
    }


@app.get("/api/metrics")
async def get_metrics():
    """Get trading metrics (combined and per-asset)."""
    engine = get_trading_engine()
    trading_client = get_trading_client()
    
    balance = await trading_client.get_balance()
    combined_metrics = engine.get_combined_metrics()
    
    return {
        "metrics": combined_metrics.to_dict(),
        "balance": balance,
        "total_value": balance + combined_metrics.total_invested,
    }


@app.get("/api/markets")
async def get_markets():
    """Get current market data for all assets."""
    tracker = get_market_tracker()
    await tracker.refresh_all()
    return tracker.get_status()


@app.get("/api/prices")
async def get_prices():
    """Get current prices for all assets' t+1 markets."""
    tracker = get_market_tracker()
    await tracker.refresh_all()
    
    trading_client = get_trading_client()
    config = get_config()
    
    prices = {}
    for asset in config.enabled_assets:
        asset_tracker = tracker.get_tracker(asset)
        if not asset_tracker:
            continue
        
        t1 = asset_tracker.get_t1_market()
        if not t1:
            prices[asset] = {"error": "No t+1 market found"}
            continue
        
        up_price, down_price = await trading_client.get_book_prices(
            t1.up_token_id, t1.down_token_id
        )
        
        prices[asset] = {
            "market_slug": t1.slug,
            "countdown": t1.countdown_to_active(),
            "up_price": up_price,
            "down_price": down_price,
            "threshold": config.momentum_threshold,
            "order_size": config.order_size,
        }
    
    return prices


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
async def export_trades(asset: Optional[str] = Query(None), format: str = Query("json")):
    """Export trades as JSON, CSV, or Markdown."""
    engine = get_trading_engine()
    asset_upper = asset.upper() if asset else None
    trades = engine.get_trades(asset_upper)
    
    if format.lower() == "csv":
        output = io.StringIO()
        if trades:
            writer = csv.DictWriter(output, fieldnames=trades[0].to_dict().keys())
            writer.writeheader()
            for t in trades:
                writer.writerow(t.to_dict())
        
        content = output.getvalue()
        filename = f"trades_{asset_upper or 'all'}.csv"
        return PlainTextResponse(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    
    elif format.lower() == "md":
        asset_str = f" ({asset_upper})" if asset_upper else ""
        lines = [
            f"# Trade History{asset_str}",
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "| Time | Asset | Outcome | Price | Size | Result | P&L |",
            "|------|-------|---------|-------|------|--------|-----|",
        ]
        for t in trades:
            time_str = datetime.fromtimestamp(t.entry_time).strftime("%H:%M:%S")
            pnl_str = f"${t.pnl:.2f}" if t.result.value != "pending" else "Pending"
            lines.append(f"| {time_str} | {t.asset} | {t.outcome.value} | ${t.entry_price:.2f} | {t.size} | {t.result.value.upper()} | {pnl_str} |")
        
        combined_metrics = engine.get_combined_metrics()
        lines.extend([
            "",
            "## Summary",
            f"- Total Trades: {combined_metrics.total_trades}",
            f"- Wins: {combined_metrics.total_wins}",
            f"- Losses: {combined_metrics.total_losses}",
            f"- Pending: {combined_metrics.total_pending}",
            f"- Win Rate: {combined_metrics.win_rate:.1f}%",
            f"- Total P&L: ${combined_metrics.total_pnl:.2f}",
            f"- Total Volume: ${combined_metrics.total_volume:.2f}",
            f"- ROI: {combined_metrics.roi:.1f}%",
        ])
        
        content = "\n".join(lines)
        filename = f"trades_{asset_upper or 'all'}.md"
        return PlainTextResponse(
            content=content,
            media_type="text/markdown",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    
    else:  # JSON
        return {
            "trades": [t.to_dict() for t in trades],
            "metrics": engine.get_combined_metrics().to_dict(),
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
            config = get_config()
            
            # Get prices for each asset
            assets_data = {}
            for asset in config.enabled_assets:
                asset_tracker = tracker.get_tracker(asset)
                asset_engine = engine.get_engine(asset)
                
                prices = None
                if asset_tracker:
                    t1 = asset_tracker.get_t1_market()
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
                
                assets_data[asset] = {
                    "is_running": asset_engine.is_running if asset_engine else False,
                    "prices": prices,
                    "metrics": asset_engine.get_metrics().to_dict() if asset_engine else {},
                    "health": asset_engine.get_health_status().to_dict() if asset_engine else {},
                    "trades": [t.to_dict() for t in asset_engine.get_trades()] if asset_engine else [],
                    "orders": [o.to_dict() for o in asset_engine.get_orders() if o.status.value == "open"] if asset_engine else [],
                }
            
            # Get balance
            balance = await trading_client.get_balance()
            
            # Combined metrics
            combined_metrics = engine.get_combined_metrics()
            
            state = {
                "timestamp": time.time(),
                "is_running": engine.is_any_running(),
                "is_dry_run": config.dry_run_mode,
                "enabled_assets": config.enabled_assets,
                "assets": assets_data,
                "combined": {
                    "metrics": combined_metrics.to_dict(),
                    "uptime_seconds": engine.get_status()["uptime_seconds"],
                },
                "balance": balance,
                "config": {
                    "threshold": config.momentum_threshold,
                    "order_size": config.order_size,
                    "max_trades_per_hour": config.max_trades_per_hour,
                },
            }
            
            await websocket.send_json(state)
            await asyncio.sleep(2)
            
    except WebSocketDisconnect:
        pass


if __name__ == "__main__":
    config = get_config()
    print(f"Starting Polymarket Momentum Bot V3 on port {config.dashboard_port}...")
    print(f"Enabled assets: {config.enabled_assets}")
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=config.dashboard_port)
