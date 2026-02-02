"""Data models for real trading bot V2 - Multi-Asset."""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional, Dict
import time
import uuid
import json


class Outcome(Enum):
    """Market outcome."""
    UP = "Up"
    DOWN = "Down"


class OrderStatus(Enum):
    """Order status."""
    PENDING = "pending"
    OPEN = "open"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class TradeResult(Enum):
    """Trade outcome result."""
    WIN = "win"
    LOSS = "loss"
    PENDING = "pending"


@dataclass
class MarketWindow:
    """A 15-minute market window for any asset."""
    slug: str
    condition_id: str
    up_token_id: str
    down_token_id: str
    start_time: int
    end_time: int
    asset: str = "BTC"  # Asset identifier (BTC, XRP, etc.)
    winner: Optional[Outcome] = None
    
    def countdown_to_active(self) -> int:
        """Seconds until market becomes active."""
        return max(0, self.start_time - int(time.time()))
    
    def countdown_to_end(self) -> int:
        """Seconds until market resolves."""
        return max(0, self.end_time - int(time.time()))
    
    def is_in_entry_window(self, entry_start: int, entry_end: int) -> bool:
        """Check if we're in the entry window."""
        countdown = self.countdown_to_active()
        return entry_end <= countdown <= entry_start
    
    def is_past_entry_window(self, entry_end: int) -> bool:
        """Check if entry window has passed."""
        return self.countdown_to_active() < entry_end
    
    def is_resolved(self) -> bool:
        """Check if market has resolved."""
        return int(time.time()) > self.end_time
    
    def to_dict(self) -> dict:
        return {
            "slug": self.slug,
            "condition_id": self.condition_id,
            "up_token_id": self.up_token_id,
            "down_token_id": self.down_token_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "asset": self.asset,
            "countdown_to_active": self.countdown_to_active(),
            "countdown_to_end": self.countdown_to_end(),
            "winner": self.winner.value if self.winner else None,
        }


@dataclass
class RealOrder:
    """A real trading order on Polymarket."""
    id: str  # Local tracking ID
    polymarket_order_id: Optional[str] = None  # Polymarket's order ID
    market_slug: str = ""
    condition_id: str = ""
    token_id: str = ""
    outcome: Outcome = Outcome.UP
    side: str = "BUY"  # BUY or SELL
    price: float = 0.0
    size: int = 0
    filled_size: int = 0
    status: OrderStatus = OrderStatus.PENDING
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    market_start_time: int = 0
    asset: str = "BTC"  # Asset identifier
    is_dry_run: bool = True
    error_message: Optional[str] = None
    
    @classmethod
    def create(cls, market_slug: str, condition_id: str, token_id: str,
               outcome: Outcome, price: float, size: int,
               market_start_time: int, asset: str = "BTC",
               is_dry_run: bool = True) -> "RealOrder":
        return cls(
            id=str(uuid.uuid4()),
            market_slug=market_slug,
            condition_id=condition_id,
            token_id=token_id,
            outcome=outcome,
            price=price,
            size=size,
            market_start_time=market_start_time,
            asset=asset,
            is_dry_run=is_dry_run,
        )
    
    def fill(self, size: int) -> None:
        """Fill the order."""
        self.filled_size = min(self.size, self.filled_size + size)
        if self.filled_size >= self.size:
            self.status = OrderStatus.FILLED
        else:
            self.status = OrderStatus.PARTIALLY_FILLED
        self.updated_at = time.time()
    
    def cancel(self) -> None:
        """Cancel the order."""
        self.status = OrderStatus.CANCELLED
        self.updated_at = time.time()
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "polymarket_order_id": self.polymarket_order_id,
            "market_slug": self.market_slug,
            "condition_id": self.condition_id,
            "token_id": self.token_id,
            "outcome": self.outcome.value,
            "side": self.side,
            "price": self.price,
            "size": self.size,
            "filled_size": self.filled_size,
            "status": self.status.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "market_start_time": self.market_start_time,
            "asset": self.asset,
            "is_dry_run": self.is_dry_run,
            "error_message": self.error_message,
        }


@dataclass
class Trade:
    """A completed trade with resolution."""
    id: str
    order_id: str
    market_slug: str
    condition_id: str
    outcome: Outcome
    entry_price: float
    size: int
    filled_size: int
    entry_time: float
    resolution_time: Optional[float] = None
    result: TradeResult = TradeResult.PENDING
    pnl: float = 0.0
    invested: float = 0.0
    market_start_time: int = 0
    asset: str = "BTC"  # Asset identifier
    is_dry_run: bool = True
    claimed: bool = False
    
    @classmethod
    def from_order(cls, order: RealOrder) -> "Trade":
        """Create a trade from a filled order."""
        return cls(
            id=str(uuid.uuid4()),
            order_id=order.id,
            market_slug=order.market_slug,
            condition_id=order.condition_id,
            outcome=order.outcome,
            entry_price=order.price,
            size=order.size,
            filled_size=order.filled_size,
            entry_time=order.updated_at,
            invested=order.filled_size * order.price,
            market_start_time=order.market_start_time,
            asset=order.asset,
            is_dry_run=order.is_dry_run,
        )
    
    def resolve(self, winning_outcome: Outcome) -> None:
        """Resolve the trade with the winning outcome."""
        self.resolution_time = time.time()
        if self.outcome == winning_outcome:
            # Win: get $1 per share, profit = filled_size * (1 - price)
            self.pnl = self.filled_size * (1.0 - self.entry_price)
            self.result = TradeResult.WIN
        else:
            # Loss: get $0 per share, loss = filled_size * price
            self.pnl = -self.filled_size * self.entry_price
            self.result = TradeResult.LOSS
    
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "market_slug": self.market_slug,
            "condition_id": self.condition_id,
            "outcome": self.outcome.value,
            "entry_price": self.entry_price,
            "size": self.size,
            "filled_size": self.filled_size,
            "entry_time": self.entry_time,
            "resolution_time": self.resolution_time,
            "result": self.result.value,
            "pnl": round(self.pnl, 4),
            "invested": round(self.invested, 4),
            "market_start_time": self.market_start_time,
            "asset": self.asset,
            "is_dry_run": self.is_dry_run,
            "claimed": self.claimed,
        }


@dataclass
class TradingMetrics:
    """Aggregated trading metrics."""
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    pending: int = 0
    total_pnl: float = 0.0
    total_invested: float = 0.0
    total_shares: int = 0
    
    @property
    def win_rate(self) -> float:
        """Win rate as a percentage."""
        completed = self.wins + self.losses
        return (self.wins / completed * 100) if completed > 0 else 0.0
    
    @property
    def avg_price(self) -> float:
        """Average entry price (total invested / total shares)."""
        return (self.total_invested / self.total_shares) if self.total_shares > 0 else 0.0
    
    @property
    def roi(self) -> float:
        """Return on investment as a percentage."""
        return (self.total_pnl / self.total_invested * 100) if self.total_invested > 0 else 0.0
    
    @property
    def total_volume(self) -> float:
        """Total trading volume (same as total_invested)."""
        return self.total_invested
    
    def to_dict(self) -> dict:
        return {
            "total_trades": self.total_trades,
            "wins": self.wins,
            "losses": self.losses,
            "pending": self.pending,
            "win_rate": round(self.win_rate, 1),
            "avg_price": round(self.avg_price, 3),
            "total_pnl": round(self.total_pnl, 2),
            "total_invested": round(self.total_invested, 2),
            "total_volume": round(self.total_volume, 2),
            "roi": round(self.roi, 1),
        }


@dataclass
class CombinedTradingMetrics:
    """Combined trading metrics across all assets."""
    per_asset: Dict[str, TradingMetrics] = field(default_factory=dict)
    
    @property
    def total_trades(self) -> int:
        return sum(m.total_trades for m in self.per_asset.values())
    
    @property
    def total_wins(self) -> int:
        return sum(m.wins for m in self.per_asset.values())
    
    @property
    def total_losses(self) -> int:
        return sum(m.losses for m in self.per_asset.values())
    
    @property
    def total_pending(self) -> int:
        return sum(m.pending for m in self.per_asset.values())
    
    @property
    def total_pnl(self) -> float:
        return sum(m.total_pnl for m in self.per_asset.values())
    
    @property
    def total_invested(self) -> float:
        return sum(m.total_invested for m in self.per_asset.values())
    
    @property
    def total_shares(self) -> int:
        return sum(m.total_shares for m in self.per_asset.values())
    
    @property
    def avg_price(self) -> float:
        return (self.total_invested / self.total_shares) if self.total_shares > 0 else 0.0
    
    @property
    def total_volume(self) -> float:
        return self.total_invested
    
    @property
    def win_rate(self) -> float:
        completed = self.total_wins + self.total_losses
        return (self.total_wins / completed * 100) if completed > 0 else 0.0
    
    @property
    def roi(self) -> float:
        return (self.total_pnl / self.total_invested * 100) if self.total_invested > 0 else 0.0
    
    def to_dict(self) -> dict:
        return {
            "combined": {
                "total_trades": self.total_trades,
                "wins": self.total_wins,
                "losses": self.total_losses,
                "pending": self.total_pending,
                "win_rate": round(self.win_rate, 1),
                "avg_price": round(self.avg_price, 3),
                "total_pnl": round(self.total_pnl, 2),
                "total_invested": round(self.total_invested, 2),
                "total_volume": round(self.total_volume, 2),
                "roi": round(self.roi, 1),
            },
            "per_asset": {asset: m.to_dict() for asset, m in self.per_asset.items()}
        }


@dataclass
class PortfolioSnapshot:
    """Current portfolio state."""
    balance: float = 0.0
    positions_value: float = 0.0
    total_value: float = 0.0
    open_orders: int = 0
    pending_claims: int = 0
    timestamp: float = field(default_factory=time.time)
    
    def to_dict(self) -> dict:
        return {
            "balance": round(self.balance, 2),
            "positions_value": round(self.positions_value, 2),
            "total_value": round(self.total_value, 2),
            "open_orders": self.open_orders,
            "pending_claims": self.pending_claims,
            "timestamp": self.timestamp,
        }


@dataclass  
class HealthStatus:
    """Bot health status."""
    is_running: bool = False
    is_dry_run: bool = True
    current_market: Optional[str] = None
    countdown: Optional[int] = None
    last_trade_time: Optional[float] = None
    trades_this_hour: int = 0
    next_market_in: Optional[int] = None
    status_message: str = "Idle"
    asset: str = "BTC"  # Asset this status is for
    
    def to_dict(self) -> dict:
        return {
            "is_running": self.is_running,
            "is_dry_run": self.is_dry_run,
            "current_market": self.current_market,
            "countdown": self.countdown,
            "last_trade_time": self.last_trade_time,
            "trades_this_hour": self.trades_this_hour,
            "next_market_in": self.next_market_in,
            "status_message": self.status_message,
            "asset": self.asset,
        }
