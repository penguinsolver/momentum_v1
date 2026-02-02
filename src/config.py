"""Configuration management for real trading bot V2 - Multi-Asset."""
import os
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List

from dotenv import load_dotenv


# Supported assets
SUPPORTED_ASSETS = ["BTC", "XRP"]


@dataclass
class Config:
    """Application configuration."""
    
    # Required credentials
    private_key: str = ""
    wallet_address: str = ""
    
    # Multi-asset settings
    enabled_assets: List[str] = field(default_factory=lambda: ["BTC", "XRP"])
    
    # Trading settings (shared across all assets)
    momentum_threshold: float = 0.52
    order_size: int = 5
    
    # Entry window timing (in seconds before market start)
    # Window: 5m30s (330s) to 0m30s (30s) before START
    entry_window_start: int = 330    # 5 minutes 30 seconds
    entry_window_end: int = 30       # 0 minutes 30 seconds
    
    # Safety settings
    dry_run_mode: bool = True
    max_trades_per_hour: int = 10  # Per asset
    min_balance_threshold: float = 10.0
    
    # Dashboard settings
    dashboard_port: int = 8004
    
    # Auto-claim settings
    auto_claim_interval: int = 60
    auto_claim_max_retries: int = 3
    
    # Health check settings
    health_check_interval: int = 300
    
    # Logging
    log_level: str = "INFO"
    save_trades_to_file: bool = True
    trades_file: str = "data/trades.json"
    
    # API URLs
    gamma_api_url: str = "https://gamma-api.polymarket.com"
    clob_api_url: str = "https://clob.polymarket.com"
    
    # Chain settings
    chain_id: int = 137  # Polygon Mainnet
    
    # Proxy settings
    proxy_address: Optional[str] = None  # Address of Proxy/Builder wallet (optional)
    
    @classmethod
    def from_env(cls) -> "Config":
        """Load config from environment variables."""
        env_path = Path(__file__).parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
        
        # Parse enabled assets
        enabled_assets_str = os.getenv("ENABLED_ASSETS", "BTC,XRP")
        enabled_assets = [a.strip().upper() for a in enabled_assets_str.split(",")]
        # Filter to only supported assets
        enabled_assets = [a for a in enabled_assets if a in SUPPORTED_ASSETS]
        if not enabled_assets:
            enabled_assets = ["BTC", "XRP"]
        
        return cls(
            # Required credentials
            private_key=os.getenv("PRIVATE_KEY", ""),
            wallet_address=os.getenv("WALLET_ADDRESS", ""),
            
            # Multi-asset settings
            enabled_assets=enabled_assets,
            
            # Trading settings
            momentum_threshold=float(os.getenv("MOMENTUM_THRESHOLD", "0.52")),
            order_size=int(os.getenv("ORDER_SIZE_SHARES", "5")),
            entry_window_start=int(os.getenv("ENTRY_WINDOW_START", "330")),
            entry_window_end=int(os.getenv("ENTRY_WINDOW_END", "30")),
            
            # Safety settings
            dry_run_mode=os.getenv("DRY_RUN_MODE", "true").lower() == "true",
            max_trades_per_hour=int(os.getenv("MAX_TRADES_PER_HOUR", "10")),
            min_balance_threshold=float(os.getenv("MIN_BALANCE_THRESHOLD", "10.0")),
            
            # Dashboard settings
            dashboard_port=int(os.getenv("DASHBOARD_PORT", "8004")),
            
            # Auto-claim settings
            auto_claim_interval=int(os.getenv("AUTO_CLAIM_INTERVAL", "60")),
            auto_claim_max_retries=int(os.getenv("AUTO_CLAIM_MAX_RETRIES", "3")),
            
            # Health check settings
            health_check_interval=int(os.getenv("HEALTH_CHECK_INTERVAL", "300")),
            
            # Logging
            log_level=os.getenv("LOG_LEVEL", "INFO"),
            save_trades_to_file=os.getenv("SAVE_TRADES_TO_FILE", "true").lower() == "true",
            trades_file=os.getenv("TRADES_FILE", "data/trades.json"),
            
            # API URLs
            gamma_api_url=os.getenv("GAMMA_API_URL", "https://gamma-api.polymarket.com"),
            clob_api_url=os.getenv("CLOB_API_URL", "https://clob.polymarket.com"),
            
            # Chain settings
            chain_id=int(os.getenv("CHAIN_ID", "137")),
            
            # Proxy settings
            proxy_address=os.getenv("POLYMARKET_PROXY_ADDRESS"),
        )
    
    def is_valid(self) -> tuple[bool, list[str]]:
        """Check if configuration is valid."""
        errors = []
        
        if not self.private_key:
            errors.append("PRIVATE_KEY is required")
        elif len(self.private_key.replace("0x", "")) != 64:
            errors.append("PRIVATE_KEY must be 64 hex characters")
        
        if not self.wallet_address:
            errors.append("WALLET_ADDRESS is required")
        elif not self.wallet_address.startswith("0x") or len(self.wallet_address) != 42:
            errors.append("WALLET_ADDRESS must be 42 characters starting with 0x")
        
        return len(errors) == 0, errors
    
    def get_polymarket_portfolio_url(self) -> str:
        """Get URL to Polymarket portfolio page."""
        return f"https://polymarket.com/portfolio?wallet={self.wallet_address}"
    
    def get_polymarket_positions_url(self) -> str:
        """Get URL to Polymarket positions page."""
        return f"https://polymarket.com/portfolio?wallet={self.wallet_address}"


# Global config instance
_config: Optional[Config] = None


def get_config() -> Config:
    """Get the global config instance."""
    global _config
    if _config is None:
        _config = Config.from_env()
    return _config


def setup_logging() -> None:
    """Configure logging based on config."""
    config = get_config()
    
    # Create logs directory if needed
    logs_dir = Path(__file__).parent.parent / "logs"
    logs_dir.mkdir(exist_ok=True)
    
    # Configure root logger
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)
    
    logging.basicConfig(
        level=log_level,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(logs_dir / "trading.log")
        ]
    )
