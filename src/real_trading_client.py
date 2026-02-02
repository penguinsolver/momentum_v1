"""Real trading client using py-clob-client."""
import asyncio
import logging
from typing import Optional, List, Tuple
from decimal import Decimal

from .config import get_config
from .models import RealOrder, Outcome, OrderStatus
from .rate_limiter import get_rate_limiter

logger = logging.getLogger(__name__)


class RealTradingClient:
    """Client for real trading on Polymarket using py-clob-client.
    
    Supports both real trading and dry-run mode.
    """
    
    def __init__(self):
        self._config = get_config()
        self._rate_limiter = get_rate_limiter()
        self._clob_client = None
        self._initialized = False
        self._dry_run = self._config.dry_run_mode
        self._signature_type = 0  # Default to EOA
    
    async def initialize(self) -> bool:
        """Initialize the CLOB client."""
        if self._initialized:
            return True
        
        if self._dry_run:
            logger.info("[TRADING] Running in DRY RUN mode - no real orders will be placed")
            self._initialized = True
            return True
        
        try:
            # Import here to avoid issues if not installed
            from py_clob_client.client import ClobClient
            from py_clob_client.clob_types import ApiCreds
            
            # Initialize client with private key
            # Initialize client
            client_args = {
                "host": self._config.clob_api_url,
                "key": self._config.private_key,
                "chain_id": self._config.chain_id,
            }
            
            # Add funder if proxy address is configured
            if self._config.proxy_address:
                client_args["funder"] = self._config.proxy_address
                # Default to Proxy (1) or Safe (2) - we'll let detection refine it or default to 2
                client_args["signature_type"] = 2 
                logger.info(f"[TRADING] Usage Proxy/Funder: {self._config.proxy_address}")
            
            self._clob_client = ClobClient(**client_args)
            
            # Derive API credentials
            self._clob_client.set_api_creds(self._clob_client.create_or_derive_api_creds())
            
            # Detect signature type (EOA, Proxy, or Safe)
            # If explicit proxy_address is set, we prioritize that
            self._signature_type = self._detect_signature_type()
            
            # RE-INITIALIZE if detection found a different type or if we need to enforce funder
            # This is critical because ClobClient needs 'funder' set to sign orders correctly
            if self._config.proxy_address and self._signature_type in [1, 2]:
                # Ensure client has the correct signature type and funder
                # (Re-creating client is safest way to ensure args are set)
                client_args["signature_type"] = self._signature_type
                self._clob_client = ClobClient(**client_args)
                self._clob_client.set_api_creds(self._clob_client.create_or_derive_api_creds())
                logger.info(f"[TRADING] Re-initialized client with Signature Type {self._signature_type} and Funder {self._config.proxy_address}")
            
            logger.info("[TRADING] CLOB client initialized successfully")
            self._initialized = True
            return True
            
        except ImportError as e:
            logger.error(f"[TRADING] py-clob-client not installed: {e}")
            logger.error("[TRADING] Run: pip install py-clob-client")
            return False
        except Exception as e:
            logger.error(f"[TRADING] Failed to initialize CLOB client: {e}")
            return False
    def _detect_signature_type(self) -> int:
        """Detect where the user has funds (EOA, Proxy, Safe)."""
        try:
            from py_clob_client.clob_types import BalanceAllowanceParams, AssetType
            
            # Check Gnosis Safe (2), Proxy (1), and EOA (0)
            # Prioritize the one with the highest balance
            candidates = [2, 1, 0]
            max_bal = -1.0
            best_type = 0  # Default to EOA
            
            for sig_type in candidates:
                try:
                    params = BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=sig_type)
                    res = self._clob_client.get_balance_allowance(params=params)
                    bal = float(res.get("balance", "0"))
                    
                    if bal > max_bal:
                        max_bal = bal
                        best_type = sig_type
                except Exception as e:
                    logger.debug(f"[TRADING] Failed to check sig type {sig_type}: {e}")
            
            balance_usdc = max_bal / 1_000_000
            logger.info(f"[TRADING] Detected best signature type: {best_type} (Balance: ${balance_usdc:,.2f})")
            return best_type
            
        except Exception as e:
            logger.warning(f"[TRADING] Error detecting signature type: {e}")
            return 0  # Default to EOA on error
    
    async def get_book_prices(self, up_token_id: str, down_token_id: str) -> Tuple[Optional[float], Optional[float]]:
        """Get best bid prices for UP and DOWN tokens."""
        await self._rate_limiter.acquire("book")
        
        up_price = await self._get_best_bid(up_token_id)
        down_price = await self._get_best_bid(down_token_id)
        
        return up_price, down_price
    
    async def _get_best_bid(self, token_id: str) -> Optional[float]:
        """Get the best bid price for a token."""
        try:
            import httpx
            
            async with httpx.AsyncClient(timeout=10.0) as client:
                url = f"{self._config.clob_api_url}/book"
                response = await client.get(url, params={"token_id": token_id})
                response.raise_for_status()
                data = response.json()
                
                bids = data.get("bids", [])
                if bids:
                    best_bid = max(float(b["price"]) for b in bids)
                    return best_bid
                return None
                
        except Exception as e:
            logger.warning(f"[TRADING] Error fetching best bid for {token_id[:20]}...: {e}")
            return None
    
    async def place_limit_order(
        self,
        token_id: str,
        side: str,
        price: float,
        size: int,
        order: RealOrder
    ) -> Optional[str]:
        """Place a limit order on Polymarket.
        
        Args:
            token_id: The token to buy/sell
            side: "BUY" or "SELL"
            price: Limit price
            size: Number of shares
            order: Order object to update with result
            
        Returns:
            Order ID if successful, None if failed
        """
        await self._rate_limiter.acquire("order")
        
        if self._dry_run:
            # Simulate order in dry run mode
            order.polymarket_order_id = f"DRY_RUN_{order.id[:8]}"
            order.status = OrderStatus.OPEN
            logger.info(f"[DRY RUN] Would place order: {side} {size} @ ${price:.2f}")
            return order.polymarket_order_id
        
        if not self._clob_client:
            logger.error("[TRADING] CLOB client not initialized")
            order.status = OrderStatus.CANCELLED
            order.error_message = "Client not initialized"
            return None
        
        try:
            from py_clob_client.order_builder.constants import BUY, SELL
            from py_clob_client.clob_types import OrderArgs
            
            # Build order
            order_args = OrderArgs(
                token_id=token_id,
                price=price,
                size=size,
                side=BUY if side.upper() == "BUY" else SELL,
            )
            
            # Create and sign the order
            signed_order = self._clob_client.create_order(order_args)
            
            # Submit the order
            response = self._clob_client.post_order(signed_order)
            
            if response and response.get("orderID"):
                order.polymarket_order_id = response["orderID"]
                order.status = OrderStatus.OPEN
                logger.info(f"[TRADING] Order placed: {order.polymarket_order_id}")
                return order.polymarket_order_id
            else:
                order.status = OrderStatus.CANCELLED
                order.error_message = str(response)
                logger.error(f"[TRADING] Order rejected: {response}")
                return None
                
        except Exception as e:
            order.status = OrderStatus.CANCELLED
            order.error_message = str(e)
            logger.error(f"[TRADING] Failed to place order: {e}")
            return None
    
    async def cancel_order(self, order: RealOrder) -> bool:
        """Cancel an open order.
        
        Returns:
            True if cancelled successfully
        """
        await self._rate_limiter.acquire("order")
        
        if self._dry_run:
            order.status = OrderStatus.CANCELLED
            logger.info(f"[DRY RUN] Would cancel order: {order.polymarket_order_id}")
            return True
        
        if not self._clob_client or not order.polymarket_order_id:
            order.status = OrderStatus.CANCELLED
            return False
        
        try:
            response = self._clob_client.cancel(order.polymarket_order_id)
            order.status = OrderStatus.CANCELLED
            logger.info(f"[TRADING] Order cancelled: {order.polymarket_order_id}")
            return True
        except Exception as e:
            logger.error(f"[TRADING] Failed to cancel order: {e}")
            return False
    
    async def get_order_status(self, order_id: str) -> Optional[dict]:
        """Get order status from Polymarket."""
        await self._rate_limiter.acquire("general")
        
        if self._dry_run:
            return {"status": "open", "filled": 0}
        
        if not self._clob_client:
            return None
        
        try:
            return self._clob_client.get_order(order_id)
        except Exception as e:
            logger.warning(f"[TRADING] Failed to get order status: {e}")
            return None
    
    async def get_balance(self) -> float:
        """Get USDC balance from Polymarket."""
        await self._rate_limiter.acquire("general")
        
        if self._dry_run:
            return 50.0
        
        if not self._clob_client:
            logger.warning("[TRADING] get_balance called but CLOB client is None")
            return 0.0
            
        try:
            # Use the CLOB client to get balance
            from py_clob_client.clob_types import BalanceAllowanceParams, AssetType
            
            params = BalanceAllowanceParams(asset_type=AssetType.COLLATERAL, signature_type=self._signature_type)
            # logger.info("Fetching balance from CLOB...")
            res = self._clob_client.get_balance_allowance(params=params)
            logger.info(f"Balance response type: {type(res)}")
            logger.info(f"Balance response raw: {res}")
            
            balance_raw = res.get("balance", "0")
            val = float(balance_raw) / 1_000_000
            logger.info(f"Parsed balance: {val}")
            return val
            
        except Exception as e:
            logger.warning(f"[TRADING] Failed to get balance via CLOB client: {e}")
        
        return 0.0
    
    async def get_positions(self) -> List[dict]:
        """Get current open positions."""
        await self._rate_limiter.acquire("general")
        
        if self._dry_run:
            return []
        
        try:
            import httpx
            
            async with httpx.AsyncClient(timeout=15.0) as client:
                url = "https://data-api.polymarket.com/positions"
                params = {"user": self._config.wallet_address}
                response = await client.get(url, params=params)
                
                if response.status_code == 200:
                    return response.json()
                return []
                
        except Exception as e:
            logger.warning(f"[TRADING] Failed to get positions: {e}")
            return []
    
    async def simulate_fill(self, order: RealOrder, current_price: float) -> bool:
        """Simulate order fill for dry run mode.
        
        In dry run mode, we simulate fills probabilistically when price is favorable.
        """
        if not self._dry_run:
            return False
        
        if order.status != OrderStatus.OPEN:
            return False
        
        # In dry run, fill if current price <= limit price (for buys)
        if current_price <= order.price:
            order.fill(order.size)
            logger.info(f"[DRY RUN] Order filled: {order.outcome.value} @ ${order.price:.2f}")
            return True
        
        return False
    
    @property
    def is_dry_run(self) -> bool:
        return self._dry_run
    
    @property
    def is_initialized(self) -> bool:
        return self._initialized
        
    @property
    def signature_type(self) -> int:
        return self._signature_type


# Global instance
_trading_client: Optional[RealTradingClient] = None


def get_trading_client() -> RealTradingClient:
    """Get the global trading client."""
    global _trading_client
    if _trading_client is None:
        _trading_client = RealTradingClient()
    return _trading_client
