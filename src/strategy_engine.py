"""Strategy engine for multi-asset undervalued trading V2."""
import asyncio
import json
import time
import logging
from typing import Dict, List, Optional, Set
from pathlib import Path

from .config import get_config
from .models import (
    Outcome, OrderStatus, TradeResult,
    MarketWindow, RealOrder, Trade, TradingMetrics, CombinedTradingMetrics, HealthStatus
)
from .market_tracker import get_market_tracker
from .real_trading_client import get_trading_client
from .auto_claim import get_auto_claim_service

logger = logging.getLogger(__name__)


def is_in_entry_window(countdown: int, config) -> bool:
    """Check if countdown is within valid entry window."""
    return config.entry_window_end <= countdown <= config.entry_window_start


def should_cancel_orders(countdown: int, config) -> bool:
    """Check if we should cancel unfilled orders."""
    return countdown < config.entry_window_end


class AssetTradingEngine:
    """Trading engine for a single asset."""
    
    def __init__(self, asset: str):
        self._asset = asset
        self._config = get_config()
        self._orders: Dict[str, RealOrder] = {}
        self._trades: List[Trade] = []
        self._processed_markets: Set[str] = set()
        self._running: bool = False
        self._loop_task: Optional[asyncio.Task] = None
        self._start_time: Optional[float] = None
        self._trades_this_hour: List[float] = []
        self._last_health_log: float = 0
    
    @property
    def asset(self) -> str:
        return self._asset
    
    @property
    def is_running(self) -> bool:
        return self._running
    
    @property
    def is_dry_run(self) -> bool:
        return self._config.dry_run_mode
    
    async def start(self) -> bool:
        """Start the trading engine for this asset."""
        if self._running:
            return True
        
        self._running = True
        self._start_time = time.time()
        self._loop_task = asyncio.create_task(self._run_loop())
        
        mode_str = "DRY RUN" if self._config.dry_run_mode else "REAL TRADING"
        logger.info(f"[{self._asset}] Engine started in {mode_str} mode")
        
        return True
    
    async def stop(self) -> None:
        """Stop the trading engine for this asset."""
        self._running = False
        
        # Cancel open orders
        await self._cancel_all_open_orders()
        
        # Cancel loop task
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        
        logger.info(f"[{self._asset}] Engine stopped")
    
    async def _run_loop(self) -> None:
        """Main trading loop for this asset."""
        tracker = get_market_tracker()
        trading_client = get_trading_client()
        
        while self._running:
            try:
                asset_tracker = tracker.get_tracker(self._asset)
                if not asset_tracker:
                    await asyncio.sleep(10)
                    continue
                
                await asset_tracker.refresh()
                
                t1 = asset_tracker.get_t1_market()
                if not t1:
                    self._log_standby_status()
                    await asyncio.sleep(10)
                    continue
                
                countdown = t1.countdown_to_active()
                logger.info(f"[{self._asset}] Market: {t1.slug}, countdown: {countdown:.1f}s")
                
                # Check entry window for new orders
                if is_in_entry_window(countdown, self._config):
                    await self._check_entry_conditions(t1, trading_client)
                
                # Check for fills on open orders
                await self._check_order_fills(trading_client, t1)
                
                # Cancel unfilled orders when entry window closes
                if should_cancel_orders(countdown, self._config):
                    await self._cancel_unfilled_orders(t1.slug)
                
                # Check for trade resolutions
                await self._check_resolutions(asset_tracker)
                
                await asyncio.sleep(2)
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"[{self._asset}] Engine error: {e}")
                await asyncio.sleep(5)
    
    def _log_standby_status(self) -> None:
        """Log standby status during market gaps."""
        now = time.time()
        if now - self._last_health_log >= self._config.health_check_interval:
            logger.info(f"[HEALTH] Waiting for next {self._asset} market... (standby mode)")
            self._last_health_log = now
    
    async def _check_entry_conditions(self, market: MarketWindow, trading_client) -> None:
        """Check entry conditions for undervalued strategy."""
        if market.slug in self._processed_markets:
            return
        
        countdown = market.start_time - time.time()
        if not is_in_entry_window(countdown, self._config):
            return
        
        if not self._can_place_trade():
            logger.warning(f"[{self._asset}] Trade limit reached for this hour")
            return
        
        # Get prices
        up_price, down_price = await trading_client.get_book_prices(
            market.up_token_id,
            market.down_token_id
        )
        
        if up_price is None or down_price is None:
            logger.warning(f"[{self._asset}] No prices for {market.slug}")
            return
        
        logger.info(f"[{self._asset}] {market.slug} UP=${up_price:.2f}, DOWN=${down_price:.2f}")
        
        # Check momentum condition
        threshold = self._config.momentum_threshold
        
        up_momentum = up_price >= threshold
        down_momentum = down_price >= threshold
        
        if up_momentum and down_momentum:
            # If both have momentum (unlikely given sum ~1), pick the higher one or random?
            # With threshold > 0.5, only one can be true.
            if up_price >= down_price:
                await self._place_order(market, Outcome.UP, up_price, trading_client)
            else:
                await self._place_order(market, Outcome.DOWN, down_price, trading_client)
            self._processed_markets.add(market.slug)
        elif up_momentum:
            await self._place_order(market, Outcome.UP, up_price, trading_client)
            self._processed_markets.add(market.slug)
        elif down_momentum:
            await self._place_order(market, Outcome.DOWN, down_price, trading_client)
            self._processed_markets.add(market.slug)
    
    def _can_place_trade(self) -> bool:
        """Check if we can place more trades (rate limiting)."""
        now = time.time()
        one_hour_ago = now - 3600
        self._trades_this_hour = [t for t in self._trades_this_hour if t > one_hour_ago]
        return len(self._trades_this_hour) < self._config.max_trades_per_hour
    
    async def _place_order(self, market: MarketWindow, outcome: Outcome, 
                          price: float, trading_client) -> None:
        """Place an order for the undervalued strategy."""
        token_id = market.up_token_id if outcome == Outcome.UP else market.down_token_id
        
        order = RealOrder.create(
            market_slug=market.slug,
            condition_id=market.condition_id,
            token_id=token_id,
            outcome=outcome,
            price=price,
            size=self._config.order_size,
            market_start_time=market.start_time,
            asset=self._asset,
            is_dry_run=self._config.dry_run_mode,
        )
        
        order_id = await trading_client.place_limit_order(
            token_id=token_id,
            side="BUY",
            price=price,
            size=self._config.order_size,
            order=order,
        )
        
        if order_id:
            self._orders[order.id] = order
            self._trades_this_hour.append(time.time())
            logger.info(f"📝 [{self._asset}] ORDER PLACED: {outcome.value} @ ${price:.2f} x {self._config.order_size}")
        else:
            logger.error(f"[{self._asset}] Failed to place order: {order.error_message}")
    
    async def _check_order_fills(self, trading_client, market: Optional[MarketWindow] = None) -> None:
        """Check if open orders have been filled."""
        for order in list(self._orders.values()):
            if order.status != OrderStatus.OPEN:
                continue
            
            if trading_client.is_dry_run:
                if not market or order.market_slug != market.slug:
                    continue
                
                up_price, down_price = await trading_client.get_book_prices(
                    market.up_token_id, market.down_token_id
                )
                current_price = up_price if order.outcome == Outcome.UP else down_price
                if current_price and await trading_client.simulate_fill(order, current_price):
                    trade = Trade.from_order(order)
                    self._trades.append(trade)
                    logger.info(f"💰 [{self._asset}] FILLED: {order.outcome.value} @ ${order.price:.2f}")
            else:
                status = await trading_client.get_order_status(order.polymarket_order_id)
                if status:
                    s = status.get("status", "").lower()
                    if s in ["filled", "matched"]:
                        order.fill(order.size)
                        trade = Trade.from_order(order)
                        self._trades.append(trade)
                        logger.info(f"💰 [{self._asset}] FILLED: {order.outcome.value} @ ${order.price:.2f}")
                    elif s == "cancelled":
                        order.status = OrderStatus.CANCELLED
                        logger.info(f"❌ [{self._asset}] Order {order.id[:8]} was cancelled on exchange")
    
    async def _cancel_unfilled_orders(self, market_slug: str) -> None:
        """Cancel all unfilled orders for a market."""
        trading_client = get_trading_client()
        
        for order in list(self._orders.values()):
            if order.status != OrderStatus.OPEN:
                continue
            if order.market_slug != market_slug:
                continue
            
            await trading_client.cancel_order(order)
            logger.info(f"❌ [{self._asset}] CANCELLED: {order.outcome.value} @ ${order.price:.2f}")
    
    async def _cancel_all_open_orders(self) -> None:
        """Cancel all open orders."""
        trading_client = get_trading_client()
        
        for order in list(self._orders.values()):
            if order.status == OrderStatus.OPEN:
                await trading_client.cancel_order(order)
    
    async def _check_resolutions(self, asset_tracker) -> None:
        """Check for resolved markets and update trades."""
        now = int(time.time())
        auto_claim = get_auto_claim_service()
        
        for trade in self._trades:
            if trade.result != TradeResult.PENDING:
                continue
            
            if now <= trade.market_start_time + 900:
                continue
            
            winning_outcome = await asset_tracker.fetch_market_resolution(trade.market_slug)
            
            if winning_outcome:
                trade.resolve(winning_outcome)
                emoji = "✅" if trade.result == TradeResult.WIN else "❌"
                logger.info(f"{emoji} [{self._asset}] RESOLVED: {trade.result.value.upper()} P&L=${trade.pnl:.2f}")
                
                if trade.result == TradeResult.WIN:
                    await auto_claim.claim_trade(trade)
    
    def get_orders(self, limit: Optional[int] = None) -> List[RealOrder]:
        """Get orders sorted by created_at descending."""
        sorted_orders = sorted(self._orders.values(), key=lambda o: o.created_at, reverse=True)
        if limit:
            return sorted_orders[:limit]
        return sorted_orders
    
    def get_trades(self, limit: Optional[int] = None) -> List[Trade]:
        """Get trades sorted by entry_time descending."""
        sorted_trades = sorted(self._trades, key=lambda t: t.entry_time, reverse=True)
        if limit:
            return sorted_trades[:limit]
        return sorted_trades
    
    def get_metrics(self) -> TradingMetrics:
        """Calculate trading metrics for this asset."""
        metrics = TradingMetrics()
        
        for trade in self._trades:
            metrics.total_trades += 1
            metrics.total_invested += trade.invested
            metrics.total_shares += trade.filled_size
            
            if trade.result == TradeResult.WIN:
                metrics.wins += 1
                metrics.total_pnl += trade.pnl
            elif trade.result == TradeResult.LOSS:
                metrics.losses += 1
                metrics.total_pnl += trade.pnl
            else:
                metrics.pending += 1
        
        return metrics
    
    def get_health_status(self) -> HealthStatus:
        """Get current health status."""
        tracker = get_market_tracker()
        asset_tracker = tracker.get_tracker(self._asset)
        t1 = asset_tracker.get_t1_market() if asset_tracker else None
        
        status = HealthStatus(
            is_running=self._running,
            is_dry_run=self._config.dry_run_mode,
            current_market=t1.slug if t1 else None,
            countdown=t1.countdown_to_active() if t1 else None,
            last_trade_time=self._trades[-1].entry_time if self._trades else None,
            trades_this_hour=len(self._trades_this_hour),
            asset=self._asset,
        )
        
        if not self._running:
            status.status_message = "Stopped"
        elif not t1:
            status.status_message = "Waiting for next market..."
        else:
            countdown = t1.countdown_to_active()
            if is_in_entry_window(countdown, self._config):
                status.status_message = "Entry window open - monitoring prices"
            elif countdown > self._config.entry_window_start:
                status.status_message = f"Waiting for entry window ({countdown}s)"
            else:
                status.status_message = "Entry window closed - waiting for resolution"
        
        return status
    
    def get_status(self) -> dict:
        """Get engine status."""
        uptime_seconds = 0
        if self._running and self._start_time:
            uptime_seconds = int(time.time() - self._start_time)
        
        return {
            "asset": self._asset,
            "is_running": self._running,
            "is_dry_run": self._config.dry_run_mode,
            "start_time": self._start_time,
            "uptime_seconds": uptime_seconds,
            "orders_count": len(self._orders),
            "trades_count": len(self._trades),
            "processed_markets": len(self._processed_markets),
            "trades_this_hour": len(self._trades_this_hour),
            "metrics": self.get_metrics().to_dict(),
            "health": self.get_health_status().to_dict(),
        }
    
    def set_trades(self, trades: List[Trade]) -> None:
        """Set trades (used for loading from file)."""
        self._trades = trades


class MultiAssetTradingEngine:
    """Manages trading engines for multiple assets."""
    
    def __init__(self):
        self._config = get_config()
        self._engines: Dict[str, AssetTradingEngine] = {}
        self._initialized = False
        
        # Initialize engines for enabled assets
        for asset in self._config.enabled_assets:
            self._engines[asset] = AssetTradingEngine(asset)
        
        # Load persisted trades
        self._load_trades()
    
    def get_engine(self, asset: str) -> Optional[AssetTradingEngine]:
        """Get engine for a specific asset."""
        return self._engines.get(asset)
    
    def get_all_engines(self) -> Dict[str, AssetTradingEngine]:
        """Get all asset engines."""
        return self._engines
    
    async def start(self, asset: Optional[str] = None) -> bool:
        """Start one or all trading engines."""
        # Initialize trading client first
        if not self._initialized:
            trading_client = get_trading_client()
            if not await trading_client.initialize():
                logger.error("[ENGINE] Failed to initialize trading client")
                return False
            
            # Start auto-claim service
            auto_claim = get_auto_claim_service()
            await auto_claim.start()
            self._initialized = True
        
        if asset:
            engine = self._engines.get(asset)
            if engine:
                return await engine.start()
            return False
        else:
            # Start all engines
            results = []
            for engine in self._engines.values():
                results.append(await engine.start())
            return all(results)
    
    async def stop(self, asset: Optional[str] = None) -> None:
        """Stop one or all trading engines."""
        if asset:
            engine = self._engines.get(asset)
            if engine:
                await engine.stop()
        else:
            # Stop all engines
            for engine in self._engines.values():
                await engine.stop()
            
            # Stop auto-claim
            auto_claim = get_auto_claim_service()
            await auto_claim.stop()
        
        # Save trades
        self._save_trades()
    
    async def start_all(self) -> bool:
        """Start all trading engines."""
        return await self.start()
    
    async def stop_all(self) -> None:
        """Stop all trading engines."""
        await self.stop()
    
    def is_running(self, asset: Optional[str] = None) -> bool:
        """Check if engine(s) are running."""
        if asset:
            engine = self._engines.get(asset)
            return engine.is_running if engine else False
        return any(e.is_running for e in self._engines.values())
    
    def is_any_running(self) -> bool:
        """Check if any engine is running."""
        return any(e.is_running for e in self._engines.values())
    
    def get_trades(self, asset: Optional[str] = None, limit: Optional[int] = None) -> List[Trade]:
        """Get trades for one or all assets."""
        if asset:
            engine = self._engines.get(asset)
            return engine.get_trades(limit) if engine else []
        
        # Combine all trades, sorted by entry_time descending
        all_trades = []
        for engine in self._engines.values():
            all_trades.extend(engine.get_trades())
        all_trades.sort(key=lambda t: t.entry_time, reverse=True)
        
        if limit:
            return all_trades[:limit]
        return all_trades
    
    def get_orders(self, asset: Optional[str] = None, limit: Optional[int] = None) -> List[RealOrder]:
        """Get orders for one or all assets."""
        if asset:
            engine = self._engines.get(asset)
            return engine.get_orders(limit) if engine else []
        
        # Combine all orders, sorted by created_at descending
        all_orders = []
        for engine in self._engines.values():
            all_orders.extend(engine.get_orders())
        all_orders.sort(key=lambda o: o.created_at, reverse=True)
        
        if limit:
            return all_orders[:limit]
        return all_orders
    
    def get_metrics(self, asset: Optional[str] = None) -> TradingMetrics:
        """Get metrics for a specific asset."""
        if asset:
            engine = self._engines.get(asset)
            return engine.get_metrics() if engine else TradingMetrics()
        
        # Return combined metrics
        combined = TradingMetrics()
        for engine in self._engines.values():
            m = engine.get_metrics()
            combined.total_trades += m.total_trades
            combined.wins += m.wins
            combined.losses += m.losses
            combined.pending += m.pending
            combined.total_pnl += m.total_pnl
            combined.total_invested += m.total_invested
            combined.total_shares += m.total_shares
        return combined
    
    def get_combined_metrics(self) -> CombinedTradingMetrics:
        """Get combined metrics with per-asset breakdown."""
        combined = CombinedTradingMetrics()
        for asset, engine in self._engines.items():
            combined.per_asset[asset] = engine.get_metrics()
        return combined
    
    def get_status(self) -> dict:
        """Get overall engine status."""
        tracker = get_market_tracker()
        
        per_asset = {asset: engine.get_status() for asset, engine in self._engines.items()}
        
        # Calculate combined uptime
        running_engines = [e for e in self._engines.values() if e.is_running]
        combined_uptime = 0
        if running_engines:
            combined_uptime = max(e.get_status()["uptime_seconds"] for e in running_engines)
        
        return {
            "is_running": self.is_any_running(),
            "is_dry_run": self._config.dry_run_mode,
            "uptime_seconds": combined_uptime,
            "enabled_assets": self._config.enabled_assets,
            "per_asset": per_asset,
            "combined_metrics": self.get_combined_metrics().to_dict(),
            "markets": tracker.get_status(),
            "config": {
                "threshold": self._config.momentum_threshold,
                "order_size": self._config.order_size,
                "max_trades_per_hour": self._config.max_trades_per_hour,
            },
        }
    
    def _load_trades(self) -> None:
        """Load trades from file."""
        if not self._config.save_trades_to_file:
            return
        
        trades_path = Path(__file__).parent.parent / self._config.trades_file
        if not trades_path.exists():
            return
        
        try:
            with open(trades_path, 'r') as f:
                data = json.load(f)
                
                # Handle both old format (list) and new format (per-asset dict)
                if isinstance(data.get("trades"), list):
                    # Old format - assign to BTC by default
                    for t in data.get("trades", []):
                        trade = self._parse_trade(t)
                        asset = trade.asset
                        engine = self._engines.get(asset)
                        if engine:
                            engine._trades.append(trade)
                else:
                    # New format - per-asset
                    for asset in self._config.enabled_assets:
                        if asset in data:
                            engine = self._engines.get(asset)
                            if engine:
                                for t in data[asset].get("trades", []):
                                    engine._trades.append(self._parse_trade(t))
                
                total_loaded = sum(len(e.get_trades()) for e in self._engines.values())
                logger.info(f"[ENGINE] Loaded {total_loaded} trades from file")
                
        except Exception as e:
            logger.warning(f"[ENGINE] Failed to load trades: {e}")
    
    def _parse_trade(self, t: dict) -> Trade:
        """Parse a trade from dict."""
        return Trade(
            id=t["id"],
            order_id=t["order_id"],
            market_slug=t["market_slug"],
            condition_id=t.get("condition_id", ""),
            outcome=Outcome(t["outcome"]),
            entry_price=t["entry_price"],
            size=t["size"],
            filled_size=t["filled_size"],
            entry_time=t["entry_time"],
            resolution_time=t.get("resolution_time"),
            result=TradeResult(t["result"]),
            pnl=t["pnl"],
            invested=t.get("invested", 0),
            market_start_time=t.get("market_start_time", 0),
            asset=t.get("asset", "BTC"),
            is_dry_run=t.get("is_dry_run", True),
            claimed=t.get("claimed", False),
        )
    
    def _save_trades(self) -> None:
        """Save trades to file."""
        if not self._config.save_trades_to_file:
            return
        
        trades_path = Path(__file__).parent.parent / self._config.trades_file
        trades_path.parent.mkdir(exist_ok=True)
        
        try:
            data = {
                "saved_at": time.time(),
            }
            
            for asset, engine in self._engines.items():
                data[asset] = {
                    "trades": [t.to_dict() for t in engine.get_trades()]
                }
            
            with open(trades_path, 'w') as f:
                json.dump(data, f, indent=2)
                
        except Exception as e:
            logger.warning(f"[ENGINE] Failed to save trades: {e}")


# Global instance
_engine: Optional[MultiAssetTradingEngine] = None


def get_trading_engine() -> MultiAssetTradingEngine:
    """Get the global multi-asset trading engine."""
    global _engine
    if _engine is None:
        _engine = MultiAssetTradingEngine()
    return _engine
