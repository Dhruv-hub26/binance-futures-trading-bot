# binance-futures-trading-bot

A **production-grade, enterprise-structured Python trading bot** that interacts with the [Binance Futures USDT-M Testnet](https://testnet.binancefuture.com). Supports **MARKET**, **LIMIT**, and **STOP_LIMIT** orders through both a rich interactive terminal wizard and a scriptable CLI interface.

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

trading_bot/├── requirements.txt          # All Python dependencies├── README.md                 # This file├── cli.py                    # Click-based entry point (interactive + command mode)└── bot/├── init.py           # Package public API├── client.py             # BinanceTestnetClient (SDK + httpx dual layer)├── orders.py             # Order orchestration, OrderResult, error mapping├── validators.py         # Pydantic v2 models, strict validation, credential checks└── logging_config.py     # Dual-output logger (Rich console + JSON file)
### Layer Responsibilities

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
| Internet Access to `testnet.binancefuture.com` | — |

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
Environment VariablesSet the following environment variables before running any command. The bot will refuse to connect without valid credentials.Bashexport BINANCE_API_KEY="your_testnet_api_key_here"
export BINANCE_API_SECRET="your_testnet_api_secret_here"
Persistent Configuration with .envCreate a .env file in the trading_bot/ directory:Code snippet# trading_bot/.env
BINANCE_API_KEY=your_testnet_api_key_here
BINANCE_API_SECRET=your_testnet_api_secret_here
The bot uses python-dotenv to load this file automatically at startup.Security Note: Never commit your .env file or credentials to version control. Add .env to your .gitignore.Obtaining Testnet API CredentialsVisit https://testnet.binancefuture.comLog in with your GitHub account (no real funds required).Navigate to API Management in the top-right menu.Click Create API Key and copy both the key and secret immediately (the secret is shown only once).The testnet account is pre-funded with paper USDT for testing.Important: Testnet keys are separate from production Binance keys. Do not use your real Binance API credentials here.Running the BotInteractive ModeRun the script without arguments to launch the guided terminal wizard:Bashpython cli.py
The wizard will present a navigable menu to: Place an Order, View Open Orders, View Account Balance, Cancel an Order, or Check Clock Drift.Direct Command ModePass a subcommand and flags for scripting or power users:Bashpython cli.py [OPTIONS] COMMAND [ARGS]
CLI Command Referenceplace-orderpython cli.py place-order [OPTIONS]
OptionRequiredDefaultDescription--symbol / -s✅—Symbol e.g. BTCUSDT--side✅—BUY or SELL--type✅—MARKET, LIMIT, or STOP_LIMIT--quantity / -q✅—Quantity in base asset units--price / -p⚠️ LIMIT/SL—Limit price--stop-price⚠️ STOP_LIMIT—Trigger price--dry-run❌falseValidate params without submittingRunnable ExamplesMARKET BUY — Buy BTC at market priceBashpython cli.py place-order --symbol BTCUSDT --side BUY --type MARKET --quantity 0.001
LIMIT SELL — Sell ETH at $3,800 limitBashpython cli.py place-order --symbol ETHUSDT --side SELL --type LIMIT --quantity 0.01 --price 3800.00
DRY RUN — Validate without submittingBashpython cli.py place-order --symbol BTCUSDT --side BUY --type LIMIT --quantity 0.001 --price 67000 --dry-run
LoggingThe bot produces two simultaneous log outputs:Console (Rich)Colour-coded, human-readable output displayed directly in the terminal using the rich library.File (trading_bot.log)JSON-structured, DEBUG level verbosity, auto-rotating at 10 MB.JSON{
  "timestamp": "2026-07-02T09:15:23.412000+00:00",
  "level": "DEBUG",
  "logger": "trading_bot.bot.orders",
  "payload": {
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "quantity": "0.001",
    "signature": "a1b2c3***REDACTED***f4e5"
  }
}
API Key Redaction: Any string matching production credential standards is automatically masked with ***REDACTED*** before writing to logs.Float Precision AssumptionsAll numeric values are handled internally as decimal.Decimal to avoid floating-point rounding errors.Before submission, values are serialized with .normalize() which strips trailing zeros.The bot does not auto-snap quantities to stepSize. If an exchange precision error occurs, you must adjust the input to comply with LOT_SIZE filters.Error HandlingThe bot surfaces clean error messages for all known failure modes:Insufficient Margin (-2019): Returns a clear "Insufficient margin balance..." message.Invalid Symbol (-1121): Catches invalid symbols instantly.Precision Issues (-1111): Warns user to verify decimals against LOT_SIZE.Project Structuretrading_bot/
├── requirements.txt
├── README.md
├── cli.py                     # Click CLI entry point + interactive wizard
└── bot/
    ├── __init__.py            # Package exports
    ├── client.py              # BinanceTestnetClient
    ├── orders.py              # place_order logic
    ├── validators.py          # OrderParams (Pydantic validation)
    └── logging_config.py      # Structured JsonFormatter
TestingRun a quick smoke-test without submitting any order:Bashpython cli.py ping
python cli.py account


Disclaimer : This software is provided for educational and testing purposes only.
It interacts exclusively with the Binance Futures Testnet, which uses simulated balances with no real monetary value. Do not use production API keys.
