#!/usr/bin/env python3
"""Configuration verification script for Polymarket Real Trading Bot."""
import asyncio
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from src.config import get_config


async def verify_config():
    """Verify configuration and test connections."""
    print("=" * 60)
    print("Polymarket Real Trading Bot V1 - Configuration Verification")
    print("=" * 60)
    print()
    
    config = get_config()
    errors = []
    warnings = []
    
    # Check credentials
    print("[1/5] Checking credentials...")
    is_valid, credential_errors = config.is_valid()
    
    if not is_valid:
        for err in credential_errors:
            errors.append(f"  ❌ {err}")
            print(f"  ❌ {err}")
    else:
        print("  ✅ PRIVATE_KEY format valid")
        print("  ✅ WALLET_ADDRESS format valid")
    
    # Check mode
    print()
    print("[2/5] Checking mode...")
    if config.dry_run_mode:
        print("  ✅ DRY_RUN_MODE is enabled (safe for testing)")
    else:
        warnings.append("  ⚠️ DRY_RUN_MODE is disabled - REAL trades will be placed!")
        print("  ⚠️ DRY_RUN_MODE is disabled - REAL trades will be placed!")
    
    # Check trading settings
    print()
    print("[3/5] Checking trading settings...")
    print(f"  ✅ Threshold: ${config.undervalued_threshold:.2f}")
    print(f"  ✅ Order Size: {config.order_size} shares")
    print(f"  ✅ Max Trades/Hour: {config.max_trades_per_hour}")
    print(f"  ✅ Entry Window: {config.entry_window_start}s to {config.entry_window_end}s")
    
    # Test API connection (only if credentials are valid)
    print()
    print("[4/5] Testing API connection...")
    if is_valid:
        try:
            import httpx
            
            async with httpx.AsyncClient(timeout=10.0) as client:
                # Test gamma API
                response = await client.get(f"{config.gamma_api_url}/events?limit=1")
                if response.status_code == 200:
                    print("  ✅ Gamma API connection successful")
                else:
                    errors.append(f"  ❌ Gamma API returned status {response.status_code}")
                    print(f"  ❌ Gamma API returned status {response.status_code}")
                
                # Test CLOB API
                response = await client.get(f"{config.clob_api_url}/")
                if response.status_code in [200, 404]:  # 404 is ok, just means no path
                    print("  ✅ CLOB API connection successful")
                else:
                    errors.append(f"  ❌ CLOB API returned status {response.status_code}")
                    print(f"  ❌ CLOB API returned status {response.status_code}")
                    
        except Exception as e:
            errors.append(f"  ❌ API connection failed: {e}")
            print(f"  ❌ API connection failed: {e}")
    else:
        print("  ⚠️ Skipped - fix credential errors first")
    
    # Check py-clob-client installation
    print()
    print("[5/5] Checking dependencies...")
    try:
        import py_clob_client
        print("  ✅ py-clob-client installed")
    except ImportError:
        if not config.dry_run_mode:
            errors.append("  ❌ py-clob-client not installed (required for real trading)")
            print("  ❌ py-clob-client not installed")
            print("      Run: pip install py-clob-client")
        else:
            warnings.append("  ⚠️ py-clob-client not installed (ok for dry run)")
            print("  ⚠️ py-clob-client not installed (ok for dry run)")
    
    try:
        import fastapi
        import uvicorn
        print("  ✅ FastAPI and uvicorn installed")
    except ImportError as e:
        errors.append(f"  ❌ Missing dependency: {e}")
        print(f"  ❌ Missing dependency: {e}")
    
    # Summary
    print()
    print("=" * 60)
    print("Summary")
    print("=" * 60)
    
    if errors:
        print()
        print("❌ ERRORS (must fix):")
        for err in errors:
            print(err)
    
    if warnings:
        print()
        print("⚠️ WARNINGS:")
        for warn in warnings:
            print(warn)
    
    if not errors:
        print()
        print("✅ Configuration verified successfully!")
        print()
        print("Next steps:")
        print("  1. Run the dashboard: python -m web.api")
        print(f"  2. Open: http://localhost:{config.dashboard_port}")
        print("  3. Click 'Start' to begin trading")
        if config.dry_run_mode:
            print()
            print("  📝 Note: Running in DRY RUN mode (no real trades)")
            print("  To enable real trading, set DRY_RUN_MODE=false in .env")
    else:
        print()
        print("❌ Please fix the errors above before running the bot.")
        return 1
    
    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(verify_config())
    sys.exit(exit_code)
