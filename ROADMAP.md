# Polymarket Real Trading Bot V1 - Complete Roadmap

> **IMPORTANT**: This is a REAL MONEY trading bot. Follow all steps carefully.

## Table of Contents
1. [Overview](#overview)
2. [Prerequisites Checklist](#prerequisites-checklist)
3. [Phase 1: MetaMask & Wallet Setup](#phase-1-metamask--wallet-setup)
4. [Phase 2: Polymarket Account Setup](#phase-2-polymarket-account-setup)
5. [Phase 3: Fund Your Account](#phase-3-fund-your-account)
6. [Phase 4: API Credentials Setup](#phase-4-api-credentials-setup)
7. [Phase 5: Bot Configuration](#phase-5-bot-configuration)
8. [Phase 6: Running the Bot](#phase-6-running-the-bot)
9. [Guardrails & Safety Features](#guardrails--safety-features)
10. [Troubleshooting](#troubleshooting)

---

## Overview

### What This Bot Does
- Trades BTC 15-minute prediction markets on Polymarket
- Uses the **Undervalued Strategy**: Buys when price ≤ $0.48
- Fixed order size: **5 shares** per trade (~$2.50 per trade at $0.50/share)
- Auto-claims winnings when markets resolve
- Dashboard on port 8004 with real-time monitoring

### Strategy Logic
```
Entry Window: 20:30 to 15:30 countdown (5-minute window)
Entry Condition: UP or DOWN price ≤ $0.48
Order Type: Limit order at current price
Exit: Hold until market resolves (win = $1/share, lose = $0/share)
```

### Expected Performance (Based on Paper Trading)
- Win rate varies by market conditions
- Each winning trade: ~$0.52 profit per share (buy at $0.48, win $1.00)
- Each losing trade: ~$0.48 loss per share
- With 5 shares: Win = +$2.60, Loss = -$2.40

---

## Prerequisites Checklist

Before starting, make sure you have:

- [ ] MetaMask browser extension installed
- [ ] A Polygon-compatible wallet (MetaMask works)
- [ ] Access to USDC (can buy with credit card on Polymarket)
- [ ] Python 3.10+ installed
- [ ] Git installed
- [ ] Basic terminal/command line knowledge

---

## Phase 1: MetaMask & Wallet Setup

### Step 1.1: Install MetaMask (if not already installed)
1. Go to [metamask.io](https://metamask.io)
2. Click "Download" and install the browser extension
3. Create a new wallet OR import an existing one
4. **IMPORTANT**: Write down your 12-word seed phrase and store it safely!

### Step 1.2: Create a Dedicated Trading Wallet (RECOMMENDED)
> ⚠️ We strongly recommend creating a **separate wallet** just for bot trading. This limits risk if the private key is ever compromised.

1. In MetaMask, click your account icon (top right)
2. Click "Create Account" or "Add Account"
3. Name it something like "Polymarket Bot"
4. This creates a new wallet address with a new private key

### Step 1.3: Add Polygon Network to MetaMask
1. In MetaMask, click the network dropdown (usually says "Ethereum Mainnet")
2. Click "Add Network"
3. Choose "Polygon Mainnet" from the list, or add manually:
   - Network Name: `Polygon Mainnet`
   - RPC URL: `https://polygon-rpc.com/`
   - Chain ID: `137`
   - Symbol: `MATIC`
   - Block Explorer: `https://polygonscan.com/`

### Step 1.4: Export Your Private Key
> ⚠️ **SECURITY WARNING**: Your private key gives FULL access to your wallet. Never share it. Never commit it to Git.

1. In MetaMask, click the three dots menu (⋮) next to your account
2. Click "Account Details"
3. Click "Show Private Key"
4. Enter your MetaMask password
5. Copy the private key (starts with `0x` or is a 64-character hex string)
6. **Save this temporarily** - you'll need it for the `.env` file

---

## Phase 2: Polymarket Account Setup

### Step 2.1: Create Polymarket Account
1. Go to [polymarket.com](https://polymarket.com)
2. Click "Sign Up"
3. Choose **"Connect Wallet"** option
4. Select **MetaMask**
5. In MetaMask popup, select your trading wallet and click "Connect"

### Step 2.2: Activate Proxy Wallet
1. After connecting, Polymarket will prompt you to sign a message
2. This creates a "proxy wallet" for gas-free trading
3. Click "Sign" in MetaMask
4. Your Polymarket account is now ready!

### Step 2.3: Get Your Wallet Address
1. Your wallet address is displayed in Polymarket (top right when logged in)
2. It looks like: `0x742d35Cc6634C0532925a3b844Bc454e4438f44e`
3. Copy this address - you'll need it for the dashboard configuration

---

## Phase 3: Fund Your Account

### Option A: Buy USDC Directly on Polymarket (Easiest)
1. Click your profile/wallet on Polymarket
2. Click "Deposit"
3. Choose a payment method:
   - **Credit/Debit Card** (via MoonPay)
   - **Bank Transfer**
   - **Coinbase Pay**
   - **Robinhood Connect**
4. Purchase $50 USDC (or your desired amount)
5. USDC will be deposited automatically

### Option B: Send USDC from Exchange (Coinbase, etc.)
1. On your exchange, buy USDC if you don't have it
2. Withdraw USDC to your MetaMask address
3. **CRITICAL**: Select **Polygon Network** for withdrawal (NOT Ethereum!)
4. Paste your MetaMask wallet address
5. Once received in MetaMask, go to Polymarket → Deposit
6. Enter amount and confirm the transaction

### Option C: Bridge from Ethereum (Advanced)
If you have USDC on Ethereum mainnet:
1. Use [Polygon Bridge](https://wallet.polygon.technology/bridge)
2. Bridge USDC from Ethereum to Polygon
3. Then deposit to Polymarket as in Option B

### Verify Your Balance
- On Polymarket, your balance shows in the top right
- Should display your USDC amount (e.g., "$50.00")

---

## Phase 4: API Credentials Setup

### Step 4.1: Understand What's Needed
The Polymarket API requires authentication using your wallet's private key to generate API credentials. You need:

1. **Private Key**: From MetaMask (Step 1.4)
2. **Wallet Address**: From Polymarket/MetaMask (Step 2.3)

### Step 4.2: Generate API Key and Secret
The `py-clob-client` library will generate these automatically when you run the bot for the first time. However, you can also pre-generate them:

```python
# This happens automatically, but for reference:
from py_clob_client.client import ClobClient

client = ClobClient(
    host="https://clob.polymarket.com",
    key="YOUR_PRIVATE_KEY",  # From MetaMask
    chain_id=137  # Polygon Mainnet
)

# Creates/retrieves API credentials
creds = client.create_or_derive_api_creds()
print(f"API Key: {creds.api_key}")
print(f"API Secret: {creds.api_secret}")
print(f"API Passphrase: {creds.api_passphrase}")
```

### Step 4.3: About API Credentials Storage
- The bot will automatically derive your API credentials from your private key
- These are stored in memory only - never written to disk
- You only need to provide your PRIVATE_KEY in the `.env` file
- The py-clob-client handles the rest

---

## Phase 5: Bot Configuration

### Step 5.1: Create Your .env File
1. Navigate to the bot folder: `polymarket_real_trading_v1`
2. Copy `.env.example` to `.env`
3. Open `.env` in a text editor (Notepad, VS Code, etc.)
4. Fill in your values:

```bash
# Required - Your wallet's private key (from MetaMask)
PRIVATE_KEY=your_private_key_here_without_quotes

# Your wallet address (for dashboard links)
WALLET_ADDRESS=0xYourWalletAddressHere

# Trading settings (pre-configured, adjust if needed)
UNDERVALUED_THRESHOLD=0.48
ORDER_SIZE_SHARES=5
```

### Step 5.2: Verify Your Configuration
After creating the `.env` file, the bot includes a verification script:
```bash
python verify_config.py
```
This will check:
- Private key format is valid
- Can connect to Polymarket API
- Wallet has funds available

---

## Phase 6: Running the Bot

### Step 6.1: Install Dependencies
```bash
cd polymarket_real_trading_v1
pip install -e .
```

### Step 6.2: Start the Bot
```bash
python -m web.api
```

### Step 6.3: Access the Dashboard
Open your browser to: **http://localhost:8004**

Dashboard features:
- ✅ Start/Stop button for the bot
- 📊 Real-time trade monitoring
- 💰 P&L tracking
- 📥 Export logs and trading data
- 🔗 Links to your Polymarket portfolio
- ⏰ Market countdown and status

### Step 6.4: Enable Trading
1. Open the dashboard
2. Review current market status
3. Click "Start Bot" to begin trading
4. Monitor the trades in real-time

---

## Guardrails & Safety Features

### Built-in Protections

| Feature | Description |
|---------|-------------|
| **BTC Only** | Only trades BTC markets, no other coins |
| **Max Order Size** | Fixed at 5 shares (~$2.50 per trade) |
| **Entry Window** | Only places orders 20:30-15:30 before market start |
| **Rate Limiting** | Respects Polymarket API limits |
| **Auto-Cancel** | Cancels unfilled orders after entry window closes |
| **Dry Run Mode** | Optional mode to test without real orders |

### Rate Limits (Built-in)
- Order placement: Max 5 orders/second (well under 50/s limit)
- Book queries: Max 10/second (well under 150/s limit)
- Resolution checks: 1 per minute after market ends
- Auto-claim: 1 check per minute

### Market Gap Handling
When no markets are available (e.g., markets paused):
- Bot enters standby mode
- Logs status every 5 minutes
- Automatically resumes when markets return

### What If Markets Are Paused?
- Polymarket occasionally pauses 15-min markets
- Bot will detect this and wait in standby
- Clear logging shows "Waiting for next market..."
- No action needed from you

---

## Troubleshooting

### Common Issues

#### "No markets found"
- 15-minute markets may be paused
- Bot will automatically retry every 30 seconds
- Check [polymarket.com](https://polymarket.com) to see if BTC markets are active

#### "Insufficient balance"
- Check your Polymarket USDC balance
- Deposit more funds if needed
- Each trade costs ~$2.50 (5 shares × ~$0.50)

#### "API authentication failed"
- Verify your PRIVATE_KEY in `.env`
- Make sure it's the correct wallet that's connected to Polymarket
- Try regenerating API credentials

#### "Order rejected"
- Price may have moved past threshold
- Order will be retried on next opportunity
- Check logs for specific error message

#### Rate limit errors
- Very unlikely with built-in limits
- If it happens, bot will pause and retry

### Getting Help
- Check the logs in the dashboard "Logs" tab
- Export logs for detailed debugging
- Logs are stored in `logs/` folder

---

## Quick Reference

| Item | Value |
|------|-------|
| Dashboard URL | http://localhost:8004 |
| Strategy | Undervalued (≤$0.48) |
| Coin | BTC only |
| Order Size | 5 shares |
| Entry Window | 20:30 to 15:30 countdown |
| Auto-claim | 1 minute after resolution |
| Standby Check | Every 5 minutes |

---

## Next Steps After Setup

1. ✅ Start with the dashboard in **Dry Run Mode** to see how it works
2. ✅ Watch a few market cycles to understand the timing
3. ✅ When comfortable, enable real trading with minimal capital
4. ✅ Monitor closely for the first few hours
5. ✅ Check P&L and adjust strategy if needed

**Good luck with your trading! 🚀**
