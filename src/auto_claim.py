"""Auto-claim service for collecting winnings."""
import asyncio
import logging
from typing import List, Optional
import time

from .config import get_config
from .models import Trade, TradeResult
from .rate_limiter import get_rate_limiter

logger = logging.getLogger(__name__)


class AutoClaimService:
    """Service for automatically claiming winning positions."""
    
    def __init__(self):
        self._config = get_config()
        self._rate_limiter = get_rate_limiter()
        self._clob_client = None
        self._running = False
        self._claim_task: Optional[asyncio.Task] = None
        self._dry_run = self._config.dry_run_mode
    
    async def initialize(self, clob_client) -> None:
        """Initialize with CLOB client."""
        self._clob_client = clob_client
        
        # Check signature type
        if hasattr(clob_client, 'signature_type'):
            sig_type = clob_client.signature_type
            if sig_type in [1, 2]:  # Proxy or Safe
                logger.warning(f"[AUTO-CLAIM] Auto-claim DISABLED for Signature Type {sig_type} (Safe/Proxy)")
                logger.warning("[AUTO-CLAIM] Programmatic claiming requires multi-sig and is not supported.")
                logger.warning("[AUTO-CLAIM] Please claim winnings MANUALLY on polymarket.com")
                self._running = False
                return

        # Legacy check (should be covered by above, but keeping for safety)
        if not hasattr(clob_client, 'redeem'):
             logger.warning("[AUTO-CLAIM] CLOB client doesn't support redeem method")
    
    async def start(self) -> None:
        """Start the auto-claim background loop."""
        if self._running:
            return
        
        if self._clob_client and hasattr(self._clob_client, 'signature_type'):
            if self._clob_client.signature_type in [1, 2]:
                logger.warning("[AUTO-CLAIM] Service disabled for Safe/Proxy wallet. Sketchy claim skipped.")
                return

        self._running = True
        self._claim_task = asyncio.create_task(self._claim_loop())
        logger.info("[AUTO-CLAIM] Service started")
    
    async def stop(self) -> None:
        """Stop the auto-claim service."""
        self._running = False
        if self._claim_task:
            self._claim_task.cancel()
            try:
                await self._claim_task
            except asyncio.CancelledError:
                pass
        logger.info("[AUTO-CLAIM] Service stopped")
    
    async def _claim_loop(self) -> None:
        """Background loop checking for claimable positions."""
        while self._running:
            try:
                await asyncio.sleep(self._config.auto_claim_interval)
                await self._check_and_claim()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"[AUTO-CLAIM] Error in claim loop: {e}")
                await asyncio.sleep(30)
    
    async def _check_and_claim(self) -> None:
        """Check for claimable positions and claim them."""
        await self._rate_limiter.acquire("claim")
        
        if self._dry_run:
            logger.debug("[AUTO-CLAIM] Dry run mode - skipping claim check")
            return
        
        try:
            # Get redeemable positions from the data API
            claimable = await self._get_claimable_positions()
            
            if not claimable:
                logger.debug("[AUTO-CLAIM] No claimable positions found")
                return
            
            logger.info(f"[AUTO-CLAIM] Found {len(claimable)} claimable position(s)")
            
            for position in claimable:
                await self._claim_position(position)
                
        except Exception as e:
            logger.error(f"[AUTO-CLAIM] Error checking claimable: {e}")
    
    async def _get_claimable_positions(self) -> List[dict]:
        """Get positions that can be claimed (resolved markets)."""
        try:
            import httpx
            
            async with httpx.AsyncClient(timeout=15.0) as client:
                # Check closed positions that haven't been redeemed
                url = "https://data-api.polymarket.com/closed-positions"
                params = {"user": self._config.wallet_address}
                response = await client.get(url, params=params)
                
                if response.status_code != 200:
                    return []
                
                positions = response.json()
                
                # Filter to unredeemed positions
                claimable = [
                    p for p in positions 
                    if not p.get("redeemed", False) and p.get("payout", 0) > 0
                ]
                
                return claimable
                
        except Exception as e:
            logger.warning(f"[AUTO-CLAIM] Error fetching claimable: {e}")
            return []
    
    async def _claim_position(self, position: dict) -> bool:
        """Claim a single position."""
        condition_id = position.get("conditionId")
        payout = position.get("payout", 0)
        
        if not condition_id:
            return False
        
        logger.info(f"[AUTO-CLAIM] Claiming position {condition_id[:20]}... (payout: ${payout:.2f})")
        
        try:
            # The actual claim is done via the CTF contract's redeemPositions
            # py-clob-client should handle this
            if self._clob_client and hasattr(self._clob_client, 'redeem'):
                result = self._clob_client.redeem(condition_id)
                logger.info(f"[AUTO-CLAIM] Claimed successfully: {result}")
                return True
            else:
                logger.warning("[AUTO-CLAIM] CLOB client doesn't support redeem - manual claim may be needed")
                return False
                
        except Exception as e:
            logger.error(f"[AUTO-CLAIM] Failed to claim position: {e}")
            return False
    
    async def claim_trade(self, trade: Trade) -> bool:
        """Claim winnings for a specific trade."""
        if trade.claimed:
            return True
        
        if trade.result != TradeResult.WIN:
            return False
        
        if self._dry_run:
            trade.claimed = True
            logger.info(f"[DRY RUN] Would claim trade {trade.id[:8]}")
            return True
        
        try:
            await self._rate_limiter.acquire("claim")
            
            # Attempt to claim via condition ID
            if self._clob_client and hasattr(self._clob_client, 'redeem'):
                result = self._clob_client.redeem(trade.condition_id)
                trade.claimed = True
                logger.info(f"[AUTO-CLAIM] Trade {trade.id[:8]} claimed: ${trade.pnl:.2f}")
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"[AUTO-CLAIM] Failed to claim trade {trade.id[:8]}: {e}")
            return False


# Global instance
_auto_claim: Optional[AutoClaimService] = None


def get_auto_claim_service() -> AutoClaimService:
    """Get the global auto-claim service."""
    global _auto_claim
    if _auto_claim is None:
        _auto_claim = AutoClaimService()
    return _auto_claim
