"""Strategy engine for BTC undervalued trading."""
import asyncio
import json
import time
import logging
from typing import Dict, List, Optional, Set
from pathlib import Path

from .config import get_config
from .models import (
    Outcome, OrderStatus, TradeResult,
    MarketWindow, RealOrder, Trade, TradingMetrics, HealthStatus
)
from .market_tracker import get_market_tracker
from .real_trading_client import get_trading_client
from .auto_claim import get_auto_claim_service

logger = logging.getLogger(__name__)


def is_in_entry_window(countdown: int, config) -> bool:
    """Check if countdown is within valid entry window (20:30 to 15:30)."""
    return config.entry_window_end <= countdown <= config.entry_window_start


def should_cancel_orders(countdown: int, config) -> bool:
    """Check if we should cancel unfilled orders (countdown < 15:30)."""
    return countdown < config.entry_window_end


class TradingEngine:
    """Main trading engine for BTC undervalued strategy."""
    
    def __init__(self):
        self._config = get_config()
        self._orders: Dict[str, RealOrder] = {}
        self._trades: List[Trade] = []
        self._processed_markets: Set[str] = set()
        self._running: bool = False
        self._loop_task: Optional[asyncio.Task] = None
        self._start_time: Optional[float] = None
        self._trades_this_hour: List[float] = []  # Timestamps of trades in last hour
        self._last_health_log: float = 0
        
        # Load persisted trades if they exist
        self._load_trades()
    
    @property
    def is_running(self) -> bool:
        return self._running
    
    @property
    def is_dry_run(self) -> bool:
        return self._config.dry_run_mode
    
    async def start(self) -> bool:
        """Start the trading engine."""
        if self._running:
            return True
        
        # Initialize trading client
        trading_client = get_trading_client()
        if not await trading_client.initialize():
            logger.error("[ENGINE] Failed to initialize trading client")
            return False
        
        # Start auto-claim service
        auto_claim = get_auto_claim_service()
        await auto_claim.start()
        
        self._running = True
        self._start_time = time.time()
        self._loop_task = asyncio.create_task(self._run_loop())
        
        mode_str = "DRY RUN" if self._config.dry_run_mode else "REAL TRADING"
        logger.info(f"[ENGINE] Started in {mode_str} mode")
        
        return True
    
    async def stop(self) -> None:
        """Stop the trading engine."""
        self._running = False
        
        # Cancel open orders
        await self._cancel_all_open_orders()
        
        # Stop auto-claim service
        auto_claim = get_auto_claim_service()
        await auto_claim.stop()
        
        # Cancel loop task
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        
        # Save trades
        self._save_trades()
        
        logger.info("[ENGINE] Stopped")
    
    async def _run_loop(self) -> None:
        """Main trading loop."""
        tracker = get_market_tracker()
        trading_client = get_trading_client()
        
        while self._running:
            try:
                await tracker.refresh()
                
                t1 = tracker.get_t1_market()
                if not t1:
                    # No market available - health check
                    self._log_standby_status()
                    await asyncio.sleep(10)
                    continue
                
                countdown = t1.countdown_to_active()
                logger.info(f"[BTC] Market: {t1.slug}, countdown: {countdown:.1f}s")
                
                # Check entry window for new orders
                if is_in_entry_window(countdown, self._config):
                    await self._check_entry_conditions(t1, trading_client)
                else:
                    logger.debug(f"[DEBUG] Not in window: {countdown:.1f}s")
                
                # Check for fills on open orders (ALWAYS)
                await self._check_order_fills(trading_client, t1)
                
                # Cancel unfilled orders when entry window closes
                if should_cancel_orders(countdown, self._config):
                    await self._cancel_unfilled_orders(t1.slug)
                
                # Check for trade resolutions
                await self._check_resolutions(tracker)
                
                await asyncio.sleep(2)
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"[ENGINE] Error: {e}")
                await asyncio.sleep(5)
    
    def _log_standby_status(self) -> None:
        """Log standby status during market gaps."""
        now = time.time()
        if now - self._last_health_log >= self._config.health_check_interval:
            logger.info("[HEALTH] Waiting for next BTC market... (standby mode)")
            self._last_health_log = now
    
    async def _check_entry_conditions(self, market: MarketWindow, trading_client) -> None:
        """Check entry conditions for undervalued strategy."""
        # Check if already processed this market
        if market.slug in self._processed_markets:
            logger.info(f"[DEBUG] Skipping {market.slug}: Already processed")
            return
        
        # Check entry window based on config
        countdown = market.start_time - time.time()
        # logger.info(f"[DEBUG] {market.slug} Start: {market.start_time}, Now: {time.time()}, Countdown: {countdown}")
        
        if not is_in_entry_window(countdown, self._config):
            # Outside valid entry window
            logger.debug(f"[DEBUG] Skipping {market.slug}: Outside window ({countdown:.1f}s)")
            return

        logger.info(f"[DEBUG] Checking {market.slug} (Countdown: {countdown:.1f}s)")


        # Check trade limits
        if not self._can_place_trade():
            logger.warning("[ENGINE] Trade limit reached for this hour")
            return
        
        # Get prices
        up_price, down_price = await trading_client.get_book_prices(
            market.up_token_id,
            market.down_token_id
        )
        
        if up_price is None or down_price is None:
            logger.warning(f"[BTC] No prices for {market.slug}")
            return
        
        logger.info(f"[BTC] {market.slug} UP=${up_price:.2f}, DOWN=${down_price:.2f}")
        
        # Check undervalued condition
        # Only place ONE order per market - pick the cheaper outcome if both are undervalued
        threshold = self._config.undervalued_threshold
        
        up_undervalued = up_price <= threshold
        down_undervalued = down_price <= threshold
        
        if up_undervalued and down_undervalued:
            # Both are undervalued - pick the cheaper one (or UP on tie)
            if up_price <= down_price:
                await self._place_order(market, Outcome.UP, up_price, trading_client)
            else:
                await self._place_order(market, Outcome.DOWN, down_price, trading_client)
            self._processed_markets.add(market.slug)
        elif up_undervalued:
            await self._place_order(market, Outcome.UP, up_price, trading_client)
            self._processed_markets.add(market.slug)
        elif down_undervalued:
            await self._place_order(market, Outcome.DOWN, down_price, trading_client)
            self._processed_markets.add(market.slug)
    
    def _can_place_trade(self) -> bool:
        """Check if we can place more trades (rate limiting)."""
        now = time.time()
        one_hour_ago = now - 3600
        
        # Remove old timestamps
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
            is_dry_run=self._config.dry_run_mode,
        )
        
        # Place the order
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
            logger.info(f"📝 [BTC] ORDER PLACED: {outcome.value} @ ${price:.2f} x {self._config.order_size}")
        else:
            logger.error(f"[BTC] Failed to place order: {order.error_message}")
    
    async def _check_order_fills(self, trading_client, market: Optional[MarketWindow] = None) -> None:
        """Check if open orders have been filled."""
        for order in list(self._orders.values()):
            if order.status != OrderStatus.OPEN:
                continue
            
            if trading_client.is_dry_run:
                # In dry run, we need the current market to simulate prices
                if not market or order.market_slug != market.slug:
                    continue
                    
                # Check if price is favorable for simulated fill
                up_price, down_price = await trading_client.get_book_prices(
                    market.up_token_id, market.down_token_id
                )
                current_price = up_price if order.outcome == Outcome.UP else down_price
                if current_price and await trading_client.simulate_fill(order, current_price):
                    trade = Trade.from_order(order)
                    self._trades.append(trade)
                    logger.info(f"💰 [BTC] FILLED: {order.outcome.value} @ ${order.price:.2f}")
            else:
                # Real trading: check order status from API for ALL open orders
                # regardless of whether they are for the current market
                status = await trading_client.get_order_status(order.polymarket_order_id)
                if status:
                    # Check for various filled states (case-insensitive)
                    s = status.get("status", "").lower()
                    if s in ["filled", "matched"]:
                        order.fill(order.size)
                        trade = Trade.from_order(order)
                        self._trades.append(trade)
                        logger.info(f"💰 [BTC] FILLED: {order.outcome.value} @ ${order.price:.2f}")
                    elif s == "cancelled":
                        order.status = OrderStatus.CANCELLED
                        logger.info(f"❌ [BTC] Order {order.id[:8]} was cancelled on exchange")
    
    async def _cancel_unfilled_orders(self, market_slug: str) -> None:
        """Cancel all unfilled orders for a market."""
        trading_client = get_trading_client()
        
        for order in list(self._orders.values()):
            if order.status != OrderStatus.OPEN:
                continue
            if order.market_slug != market_slug:
                continue
            
            await trading_client.cancel_order(order)
            logger.info(f"❌ [BTC] CANCELLED: {order.outcome.value} @ ${order.price:.2f}")
    
    async def _cancel_all_open_orders(self) -> None:
        """Cancel all open orders."""
        trading_client = get_trading_client()
        
        for order in list(self._orders.values()):
            if order.status == OrderStatus.OPEN:
                await trading_client.cancel_order(order)
    
    async def _check_resolutions(self, tracker) -> None:
        """Check for resolved markets and update trades."""
        now = int(time.time())
        auto_claim = get_auto_claim_service()
        
        for trade in self._trades:
            if trade.result != TradeResult.PENDING:
                continue
            
            # Check if market has ended
            if now <= trade.market_start_time + 900:
                continue
            
            # Fetch resolution
            winning_outcome = await tracker.fetch_market_resolution(trade.market_slug)
            
            if winning_outcome:
                trade.resolve(winning_outcome)
                emoji = "✅" if trade.result == TradeResult.WIN else "❌"
                logger.info(f"{emoji} [BTC] RESOLVED: {trade.result.value.upper()} P&L=${trade.pnl:.2f}")
                
                # Try to claim if won
                if trade.result == TradeResult.WIN:
                    await auto_claim.claim_trade(trade)
                
                # Save trades after resolution
                self._save_trades()
    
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
                for t in data.get("trades", []):
                    trade = Trade(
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
                        is_dry_run=t.get("is_dry_run", True),
                        claimed=t.get("claimed", False),
                    )
                    self._trades.append(trade)
                logger.info(f"[ENGINE] Loaded {len(self._trades)} trades from file")
        except Exception as e:
            logger.warning(f"[ENGINE] Failed to load trades: {e}")
    
    def _save_trades(self) -> None:
        """Save trades to file."""
        if not self._config.save_trades_to_file:
            return
        
        trades_path = Path(__file__).parent.parent / self._config.trades_file
        trades_path.parent.mkdir(exist_ok=True)
        
        try:
            with open(trades_path, 'w') as f:
                json.dump({
                    "trades": [t.to_dict() for t in self._trades],
                    "saved_at": time.time(),
                }, f, indent=2)
        except Exception as e:
            logger.warning(f"[ENGINE] Failed to save trades: {e}")
    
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
        """Calculate trading metrics."""
        metrics = TradingMetrics()
        
        for trade in self._trades:
            metrics.total_trades += 1
            metrics.total_invested += trade.invested
            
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
        t1 = tracker.get_t1_market()
        
        status = HealthStatus(
            is_running=self._running,
            is_dry_run=self._config.dry_run_mode,
            current_market=t1.slug if t1 else None,
            countdown=t1.countdown_to_active() if t1 else None,
            last_trade_time=self._trades[-1].entry_time if self._trades else None,
            trades_this_hour=len(self._trades_this_hour),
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
        tracker = get_market_tracker()
        
        # Calculate uptime
        uptime_seconds = 0
        if self._running and self._start_time:
            uptime_seconds = int(time.time() - self._start_time)
        
        return {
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
            "markets": tracker.get_status(),
            "config": {
                "threshold": self._config.undervalued_threshold,
                "order_size": self._config.order_size,
                "max_trades_per_hour": self._config.max_trades_per_hour,
            },
        }


# Global instance
_engine: Optional[TradingEngine] = None


def get_trading_engine() -> TradingEngine:
    """Get the global trading engine."""
    global _engine
    if _engine is None:
        _engine = TradingEngine()
    return _engine
