# Binance Futures USDT-M Testnet Trading Bot

A **production-grade, enterprise-structured Python trading bot** that interacts
with the [Binance Futures USDT-M Testnet](https://testnet.binancefuture.com).
Supports **MARKET**, **LIMIT**, and **STOP_LIMIT** orders through both a rich
interactive terminal wizard and a scriptable CLI interface.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Prerequisites](#prerequisites)
3. [Installation](#installation)
4. [Environment Variables](#environment-variables)
5. [Obtaining Testnet API Credentials](#obtaining-testnet-api-credentials)
6. [Running the Bot](#running-the-bot)
   - [Interactive Mode](#interactive-mode)
   - [Direct Command Mode](#direct-command-mode)
7. [CLI Command Reference](#cli-command-reference)
8. [Runnable Examples](#runnable-examples)
9. [Logging](#logging)
10. [Float Precision Assumptions](#float-precision-assumptions)
11. [Error Handling](#error-handling)
12. [Project Structure](#project-structure)
13. [Testing](#testing)
14. [Disclaimer](#disclaimer)

---

## Architecture Overview

```
trading_bot/
├── requirements.txt          # All Python dependencies
├── README.md                 # This file
├── cli.py                    # Click-based entry point (interactive + command mode)
└── bot/
    ├── __init__.py           # Package public API
    ├── client.py             # BinanceTestnetClient (SDK + httpx dual layer)
    ├── orders.py             # Order orchestration, OrderResult, error mapping
    ├── validators.py         # Pydantic v2 models, strict validation, credential checks
    └── logging_config.py     # Dual-output logger (Rich console + JSON file)
```

### Layer responsibilities

| Layer | File | Responsibility |
|---|---|---|
| **CLI** | `cli.py` | Click commands + questionary interactive wizard |
| **Orders** | `bot/orders.py` | Dispatch, response parsing, Binance error mapping |
| **Client** | `bot/client.py` | HTTP sessions, HMAC signing, retries, SDK wrapping |
| **Validators** | `bot/validators.py` | Pre-flight validation, `OrderParams` Pydantic model |
| **Logging** | `bot/logging_config.py` | Structured JSON file log + Rich console output |

---

## Prerequisites

| Requirement | Minimum Version |
|---|---|
| Python | **3.10+** |
| pip | 22+ |
| Internet access to `testnet.binancefuture.com` | — |

---

## Installation

```bash
# 1. Clone or download the project
cd trading_bot

# 2. (Recommended) Create an isolated virtual environment
python3 -m venv .venv
source .venv/bin/activate       # macOS / Linux
# .venv\Scripts\activate        # Windows

# 3. Install all dependencies
pip install -r requirements.txt
```

---

## Environment Variables

Set the following environment variables **before** running any command.
The bot will refuse to connect without valid credentials.

```bash
export BINANCE_API_KEY="your_testnet_api_key_here"
export BINANCE_API_SECRET="your_testnet_api_secret_here"
```

### Persistent configuration with `.env`

Create a `.env` file in the `trading_bot/` directory:

```dotenv
# trading_bot/.env
BINANCE_API_KEY=your_testnet_api_key_here
BINANCE_API_SECRET=your_testnet_api_secret_here
```

The bot uses `python-dotenv` to load this file automatically at startup.

> **Security note**: Never commit your `.env` file or credentials to version
> control. Add `.env` to your `.gitignore`.

---

## Obtaining Testnet API Credentials

1. Visit [https://testnet.binancefuture.com](https://testnet.binancefuture.com)
2. Log in with your GitHub account (no real funds required).
3. Navigate to **API Management** in the top-right menu.
4. Click **Create API Key** and copy both the key and secret immediately
   (the secret is shown only once).
5. The testnet account is pre-funded with paper USDT for testing.

> **Important**: Testnet keys are **separate** from production Binance keys.
> Do **not** use your real Binance API credentials here.

---

## Running the Bot

### Interactive Mode

Run the script without arguments to launch the guided terminal wizard:

```bash
python cli.py
```

The wizard will:
1. Collect credentials (if not set via env vars or `.env`).
2. Ping the testnet to verify connectivity.
3. Present a navigable menu:
   - 📈 Place an Order
   - 📋 View Open Orders
   - 💰 View Account Balance
   - ❌ Cancel an Order
   - 🏓 Ping Testnet
   - 🕐 Server Time & Clock Drift
   - 🚪 Exit

### Direct Command Mode

Pass a subcommand and flags for scripting or power users:

```bash
python cli.py [OPTIONS] COMMAND [ARGS]
```

Global options (apply before the subcommand):

| Flag | Env Var | Description |
|---|---|---|
| `--api-key KEY` | `BINANCE_API_KEY` | Testnet API key |
| `--api-secret SECRET` | `BINANCE_API_SECRET` | Testnet API secret |

---

## CLI Command Reference

### `place-order`

```
python cli.py place-order [OPTIONS]
```

| Option | Required | Default | Description |
|---|---|---|---|
| `--symbol / -s` | ✅ | — | Symbol e.g. `BTCUSDT` |
| `--side` | ✅ | — | `BUY` or `SELL` |
| `--type` | ✅ | — | `MARKET`, `LIMIT`, or `STOP_LIMIT` |
| `--quantity / -q` | ✅ | — | Quantity in base asset units |
| `--price / -p` | ⚠️ LIMIT/SL | — | Limit price |
| `--stop-price` | ⚠️ STOP_LIMIT | — | Trigger price |
| `--tif` | ❌ | `GTC` | Time-in-Force: `GTC`, `IOC`, `FOK`, `GTX` |
| `--reduce-only` | ❌ | false | Only reduce an existing position |
| `--client-order-id` | ❌ | — | Custom order identifier |
| `--dry-run` | ❌ | false | Validate params without submitting |

### `open-orders`

```
python cli.py open-orders [--symbol BTCUSDT]
```

Lists all open futures orders. Optionally filter by symbol.

### `account`

```
python cli.py account
```

Displays wallet balance, margin summary, and per-asset breakdown.

### `ping`

```
python cli.py ping
```

Checks connectivity to `testnet.binancefuture.com`.

### `server-time`

```
python cli.py server-time
```

Shows server timestamp and local clock drift. Warns if drift > 1000 ms.

### `cancel-order`

```
python cli.py cancel-order --symbol BTCUSDT --order-id 12345678
```

Cancels an open order by its `orderId`.

### `interactive`

```
python cli.py interactive
```

Explicitly launches the interactive wizard (same as running without arguments).

---

## Runnable Examples

### MARKET BUY — Buy 0.01 BTC at market price

```bash
python cli.py place-order \
  --symbol BTCUSDT \
  --side BUY \
  --type MARKET \
  --quantity 0.001
```

### MARKET SELL — Sell 0.001 BTC at market price

```bash
python cli.py place-order \
  --symbol BTCUSDT \
  --side SELL \
  --type MARKET \
  --quantity 0.001
```

### LIMIT BUY — Buy 0.01 ETH at $3,000 limit, Good Till Cancel

```bash
python cli.py place-order \
  --symbol ETHUSDT \
  --side BUY \
  --type LIMIT \
  --quantity 0.01 \
  --price 3000.00 \
  --tif GTC
```

### LIMIT SELL — Sell 0.01 ETH at $3,800 limit, Immediate or Cancel

```bash
python cli.py place-order \
  --symbol ETHUSDT \
  --side SELL \
  --type LIMIT \
  --quantity 0.01 \
  --price 3800.00 \
  --tif IOC
```

### STOP_LIMIT BUY — Buy 0.001 BTC; trigger at $68,000, execute at $68,500 limit

```bash
python cli.py place-order \
  --symbol BTCUSDT \
  --side BUY \
  --type STOP_LIMIT \
  --quantity 0.001 \
  --stop-price 68000 \
  --price 68500 \
  --tif GTC
```

### STOP_LIMIT SELL — Protective stop; trigger at $65,000, limit at $64,800

```bash
python cli.py place-order \
  --symbol BTCUSDT \
  --side SELL \
  --type STOP_LIMIT \
  --quantity 0.001 \
  --stop-price 65000 \
  --price 64800 \
  --tif GTC
```

### DRY RUN — Validate without submitting

```bash
python cli.py place-order \
  --symbol BTCUSDT \
  --side BUY \
  --type LIMIT \
  --quantity 0.001 \
  --price 67000 \
  --dry-run
```

### View open orders

```bash
python cli.py open-orders --symbol BTCUSDT
```

### Cancel an order

```bash
python cli.py cancel-order --symbol BTCUSDT --order-id 4611686018429623899
```

### Pass credentials inline (not recommended)

```bash
python cli.py \
  --api-key YOUR_TESTNET_KEY \
  --api-secret YOUR_TESTNET_SECRET \
  place-order --symbol BTCUSDT --side BUY --type MARKET --quantity 0.001
```

---

## Logging

The bot produces **two simultaneous log outputs**:

### Console (Rich)

Colour-coded, human-readable output at `INFO` level and above.
Displayed directly in the terminal using the `rich` library.

```
[09:15:22] INFO  BinanceTestnetClient initialised.
[09:15:23] INFO  ✔ Order Executed — BTCUSDT BUY MARKET
[09:15:23] INFO  Open orders fetched.
```

### File (`trading_bot.log`)

JSON-structured, `DEBUG` level (full verbosity), auto-rotating at **10 MB** with
5 backups retained.

```json
{
  "timestamp": "2025-01-15T09:15:23.412000+00:00",
  "level": "DEBUG",
  "logger": "trading_bot.bot.orders",
  "module": "orders",
  "function": "place_order",
  "line": 147,
  "message": "→ API REQUEST",
  "http_method": "POST",
  "endpoint": "/fapi/v1/order",
  "payload": {
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "quantity": "0.001",
    "timestamp": "1736935123412",
    "signature": "a1b2c3***REDACTED***f4e5"
  }
}
```

> **API key redaction**: Any string ≥ 60 characters (matching the Binance key
> format) is automatically replaced with `<first6>***REDACTED***<last4>` before
> writing to any log output.

---

## Float Precision Assumptions

Binance Futures enforces strict precision rules per symbol, defined by:

| Filter | Description |
|---|---|
| `LOT_SIZE` | Constrains `quantity` — defines `minQty`, `maxQty`, `stepSize` |
| `PRICE_FILTER` | Constrains `price` — defines `minPrice`, `maxPrice`, `tickSize` |
| `MIN_NOTIONAL` | Minimum order value in USDT (usually $5–$10) |

### This bot's approach

- All numeric values are handled internally as `decimal.Decimal` to avoid
  IEEE-754 floating-point rounding errors (e.g. `0.1 + 0.2 ≠ 0.3` in float).
- Before submission, values are serialised with `.normalize()` which strips
  trailing zeros: `Decimal("1.50000").normalize()` → `"1.5"`.
- The bot does **not** auto-snap quantities or prices to `stepSize`/`tickSize`.
  If Binance returns a `-1111 Too many decimal places` error, you must manually
  round your input to comply with the symbol's filters.
- Use `python cli.py --symbol BTCUSDT exchange-info` or the Binance Futures
  API at `/fapi/v1/exchangeInfo` to inspect filters for your symbol.

**Recommended practice**: always check the symbol's `stepSize` and `tickSize`
from the exchange info before submitting orders programmatically.

---

## Error Handling

The bot surfaces clean error messages for all known failure modes:

| Scenario | Binance Code | Bot Message |
|---|---|---|
| Insufficient margin | `-2019` | "Insufficient margin balance to place this order." |
| Invalid symbol | `-1121` | "Invalid symbol. Verify the symbol exists on Binance Futures Testnet." |
| Too many decimal places | `-1111` | "Too many decimal places in quantity or price. Check LOT_SIZE and PRICE_FILTER." |
| Invalid API key | `-2015` | "Invalid API key, IP, or permissions." |
| Order below minimum notional | `-4061` | "Order's notional value must be greater than the minimum." |
| Network timeout | — | Retried up to 3× with exponential backoff; then raises cleanly. |
| Missing credentials | — | "BINANCE_API_KEY is not set..." with env var guidance. |

---

## Project Structure

```
trading_bot/
├── requirements.txt
├── README.md
├── cli.py                     # Click CLI entry point + interactive wizard
├── trading_bot.log            # Auto-created on first run (JSON, rotating)
└── bot/
    ├── __init__.py            # Package exports
    ├── client.py              # BinanceTestnetClient
    ├── orders.py              # place_order, OrderResult, OrderError
    ├── validators.py          # OrderParams (Pydantic), build_order_params
    └── logging_config.py      # get_logger, JsonFormatter, sanitize_payload
```

---

## Testing

Run a quick smoke-test without submitting any order:

```bash
# 1. Check connectivity
python cli.py ping

# 2. View server time
python cli.py server-time

# 3. View account balances
python cli.py account

# 4. Dry-run a LIMIT order (validates but does NOT submit)
python cli.py place-order \
  --symbol BTCUSDT --side BUY --type LIMIT \
  --quantity 0.001 --price 60000 --dry-run
```

For unit tests, use `pytest` and mock `BinanceTestnetClient.place_order_via_sdk`
to avoid real network calls during CI:

```python
from unittest.mock import patch, MagicMock
from bot.orders import place_market_order
from bot.client import BinanceTestnetClient

def test_place_market_order_success():
    mock_response = {
        "orderId": 123, "clientOrderId": "test", "symbol": "BTCUSDT",
        "side": "BUY", "type": "MARKET", "status": "FILLED",
        "price": "0", "stopPrice": "0", "origQty": "0.001",
        "executedQty": "0.001", "avgPrice": "67123.45", "timeInForce": "GTC",
    }
    with patch.object(BinanceTestnetClient, "place_order_via_sdk", return_value=mock_response):
        client = MagicMock(spec=BinanceTestnetClient)
        client.place_order_via_sdk.return_value = mock_response
        result = place_market_order(client, "BTCUSDT", "BUY", "0.001")
        assert result.status == "FILLED"
        assert result.symbol == "BTCUSDT"
```

---

## Disclaimer

> This software is provided **for educational and testing purposes only**.
> It interacts exclusively with the **Binance Futures Testnet**, which uses
> simulated balances with no real monetary value.
>
> **Do not** use production API keys with this bot. The authors accept no
> liability for financial losses arising from misuse, bugs, or misconfiguration.
> Always test thoroughly on the testnet before considering any real-money
> deployment. Trading cryptocurrency futures carries substantial risk of loss.
