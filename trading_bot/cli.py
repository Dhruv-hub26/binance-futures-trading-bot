#!/usr/bin/env python3
"""
cli.py
──────
Entry point for the Binance Futures Testnet Trading Bot.

Two interaction modes
─────────────────────
1. **Interactive Mode** (no arguments / ``--interactive`` flag):
   Launches a guided, menu-driven terminal wizard powered by `questionary`
   and `rich`. Zero prior knowledge of CLI flags required.

2. **Direct Command Mode** (arguments supplied):
   Fully typed Click commands for scripting, CI/CD pipelines, and power users.

Available commands
──────────────────
  cli.py place-order   -- Place MARKET / LIMIT / STOP_LIMIT orders
  cli.py open-orders   -- List open orders
  cli.py account       -- Show account balance summary
  cli.py ping          -- Check testnet connectivity
  cli.py server-time   -- Show server time and local clock drift
  cli.py cancel-order  -- Cancel an open order by ID
  cli.py interactive   -- Launch the interactive wizard menu

Usage examples (Direct mode)
────────────────────────────
  # Market BUY
  python cli.py place-order --symbol BTCUSDT --side BUY --type MARKET --quantity 0.01

  # Limit SELL
  python cli.py place-order --symbol ETHUSDT --side SELL --type LIMIT --quantity 0.5 --price 3200.00

  # Stop-Limit BUY
  python cli.py place-order --symbol BTCUSDT --side BUY --type STOP_LIMIT \\
      --quantity 0.01 --price 69500 --stop-price 69000

  # Pass credentials inline (not recommended — prefer env vars)
  python cli.py --api-key YOUR_KEY --api-secret YOUR_SECRET place-order ...

Environment variables
─────────────────────
  BINANCE_API_KEY      Testnet API key
  BINANCE_API_SECRET   Testnet API secret
"""

from __future__ import annotations

import sys
import os
from pathlib import Path
from typing import Any

import click
import questionary
from questionary import Style as QStyle
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm
from rich.rule import Rule
from rich.table import Table
from rich.text import Text
from rich import box
from tabulate import tabulate

# Load .env if present (non-fatal if python-dotenv is available)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from bot.client import BinanceTestnetClient
from bot.logging_config import get_logger
from bot.orders import (
    OrderError,
    OrderResult,
    place_limit_order,
    place_market_order,
    place_stop_limit_order,
    place_order,
)
from bot.validators import (
    CredentialError,
    ValidationError,
    build_order_params,
    VALID_SIDES,
    VALID_ORDER_TYPES,
    VALID_TIME_IN_FORCE,
)

logger = get_logger(__name__)
console = Console()

# ──────────────────────────────────────────────────────────────────────────────
# Rich styling helpers
# ──────────────────────────────────────────────────────────────────────────────

QUESTIONARY_STYLE = QStyle(
    [
        ("qmark", "fg:#f5c518 bold"),
        ("question", "bold"),
        ("answer", "fg:#00d7af bold"),
        ("pointer", "fg:#f5c518 bold"),
        ("highlighted", "fg:#f5c518 bold"),
        ("selected", "fg:#00d7af"),
        ("separator", "fg:#6c6c6c"),
        ("instruction", "fg:#6c6c6c"),
        ("text", ""),
        ("disabled", "fg:#858585 italic"),
    ]
)

BANNER = r"""
[bold yellow]
 ____  _____  _   _    _    _   _  ____ _____   ____   ___ _____
| __ )| ____|| \ | |  / \  | \ | |/ ___| ____| | __ ) / _ \_   _|
|  _ \|  _|  |  \| | / _ \ |  \| | |   |  _|   |  _ \| | | || |
| |_) | |___ | |\  |/ ___ \| |\  | |___| |___  | |_) | |_| || |
|____/|_____||_| \_/_/   \_\_| \_|\____|_____| |____/ \___/ |_|
[/bold yellow]
[dim]Binance Futures USDT-M Testnet Trading Bot[/dim]
"""


def _print_banner() -> None:
    console.print(BANNER)
    console.print(Rule(style="yellow"))
    console.print()


def _print_success(result: OrderResult) -> None:
    """Display a rich table summarising a successful order."""
    table = Table(
        title=f"✔  Order Submitted — {result.symbol}",
        box=box.ROUNDED,
        border_style="green",
        show_header=True,
        header_style="bold green",
    )
    table.add_column("Field", style="bold", no_wrap=True)
    table.add_column("Value", style="cyan")

    for key, value in result.summary_dict().items():
        table.add_row(key, value)

    console.print()
    console.print(table)
    console.print()


def _print_error(title: str, message: str) -> None:
    console.print(
        Panel(
            f"[bold red]{message}[/bold red]",
            title=f"[red]✗ {title}[/red]",
            border_style="red",
            expand=False,
        )
    )


def _print_warning(message: str) -> None:
    console.print(f"[bold yellow]⚠  {message}[/bold yellow]")


def _print_info(message: str) -> None:
    console.print(f"[dim]ℹ  {message}[/dim]")


def _get_client(api_key: str | None, api_secret: str | None) -> BinanceTestnetClient | None:
    """Build client; on error, print and return None."""
    try:
        return BinanceTestnetClient(api_key=api_key, api_secret=api_secret)
    except CredentialError as exc:
        _print_error("Credential Error", str(exc))
        logger.error("Credential error: %s", str(exc))
        return None


# ──────────────────────────────────────────────────────────────────────────────
# Click root group
# ──────────────────────────────────────────────────────────────────────────────

@click.group(
    context_settings={"help_option_names": ["-h", "--help"], "max_content_width": 100},
    invoke_without_command=True,
)
@click.option(
    "--api-key",
    envvar="BINANCE_API_KEY",
    default=None,
    metavar="KEY",
    help="Binance Testnet API key. Defaults to BINANCE_API_KEY env var.",
)
@click.option(
    "--api-secret",
    envvar="BINANCE_API_SECRET",
    default=None,
    metavar="SECRET",
    help="Binance Testnet API secret. Defaults to BINANCE_API_SECRET env var.",
)
@click.pass_context
def cli(ctx: click.Context, api_key: str | None, api_secret: str | None) -> None:
    """
    \b
    Binance Futures USDT-M Testnet Trading Bot
    ──────────────────────────────────────────
    Run without a subcommand to launch the interactive wizard.
    Pass --help after any subcommand for detailed usage.
    """
    # Store credentials in Click context for sub-commands
    ctx.ensure_object(dict)
    ctx.obj["api_key"] = api_key
    ctx.obj["api_secret"] = api_secret

    # If invoked without a subcommand, launch the interactive wizard
    if ctx.invoked_subcommand is None:
        _print_banner()
        ctx.invoke(interactive)


# ──────────────────────────────────────────────────────────────────────────────
# place-order command
# ──────────────────────────────────────────────────────────────────────────────

@cli.command("place-order")
@click.option(
    "--symbol", "-s",
    required=True,
    metavar="SYMBOL",
    help="Trading pair symbol, e.g. BTCUSDT.",
)
@click.option(
    "--side",
    required=True,
    type=click.Choice(["BUY", "SELL"], case_sensitive=False),
    help="Order side: BUY or SELL.",
)
@click.option(
    "--type", "order_type",
    required=True,
    type=click.Choice(["MARKET", "LIMIT", "STOP_LIMIT"], case_sensitive=False),
    help="Order type.",
)
@click.option(
    "--quantity", "-q",
    required=True,
    type=str,
    metavar="QTY",
    help="Order quantity in base asset units (e.g. 0.01 for BTC).",
)
@click.option(
    "--price", "-p",
    default=None,
    type=str,
    metavar="PRICE",
    help="Limit price (required for LIMIT and STOP_LIMIT orders).",
)
@click.option(
    "--stop-price",
    default=None,
    type=str,
    metavar="STOP_PRICE",
    help="Stop/trigger price (required for STOP_LIMIT orders).",
)
@click.option(
    "--tif",
    "time_in_force",
    default="GTC",
    type=click.Choice(["GTC", "IOC", "FOK", "GTX"], case_sensitive=False),
    show_default=True,
    help="Time-in-force for LIMIT orders.",
)
@click.option(
    "--reduce-only",
    is_flag=True,
    default=False,
    help="If set, order only reduces an existing position.",
)
@click.option(
    "--client-order-id",
    default=None,
    metavar="CID",
    help="Optional client-supplied order identifier (max 36 chars).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Validate and display the order params WITHOUT submitting.",
)
@click.pass_context
def place_order_cmd(
    ctx: click.Context,
    symbol: str,
    side: str,
    order_type: str,
    quantity: str,
    price: str | None,
    stop_price: str | None,
    time_in_force: str,
    reduce_only: bool,
    client_order_id: str | None,
    dry_run: bool,
) -> None:
    """
    Place a MARKET, LIMIT, or STOP_LIMIT futures order.

    \b
    Examples:
      # Market buy
      python cli.py place-order -s BTCUSDT --side BUY --type MARKET -q 0.01

      # Limit sell
      python cli.py place-order -s ETHUSDT --side SELL --type LIMIT -q 0.5 -p 3200

      # Stop-Limit buy (triggers at 69000, executes at 69500 limit)
      python cli.py place-order -s BTCUSDT --side BUY --type STOP_LIMIT \\
          -q 0.01 --stop-price 69000 -p 69500
    """
    _print_banner()
    api_key: str | None = ctx.obj.get("api_key")
    api_secret: str | None = ctx.obj.get("api_secret")

    # ── 1. Validate params ───────────────────────────────────────────────────
    try:
        params = build_order_params(
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            time_in_force=time_in_force,
            reduce_only=reduce_only,
            client_order_id=client_order_id,
        )
    except ValidationError as exc:
        _print_error("Validation Error", exc.message)
        sys.exit(1)

    # ── 2. Display params table ──────────────────────────────────────────────
    table = Table(
        title="Order Parameters",
        box=box.SIMPLE_HEAVY,
        border_style="yellow",
        header_style="bold yellow",
    )
    table.add_column("Parameter", style="bold")
    table.add_column("Value", style="cyan")
    for k, v in params.to_api_params().items():
        table.add_row(k, v)
    if reduce_only:
        table.add_row("reduceOnly", "true")
    console.print(table)

    if dry_run:
        console.print()
        console.print(
            Panel(
                "[bold yellow]DRY RUN — order NOT submitted.[/bold yellow]\n"
                "Remove --dry-run to submit.",
                border_style="yellow",
                expand=False,
            )
        )
        return

    # ── 3. Confirm submission ────────────────────────────────────────────────
    if not click.confirm(
        f"\n  Submit {params.order_type} {params.side} order for {params.symbol}?",
        default=False,
    ):
        _print_info("Order cancelled by user.")
        return

    # ── 4. Build client & submit ─────────────────────────────────────────────
    client = _get_client(api_key, api_secret)
    if client is None:
        sys.exit(1)

    try:
        with client:
            result = place_order(client, params)
        _print_success(result)
    except OrderError as exc:
        _print_error("Order Failed", exc.user_message)
        if exc.binance_code:
            _print_info(f"Binance error code: {exc.binance_code}")
        logger.error("Order failed: %s (code=%s)", exc.user_message, exc.binance_code)
        sys.exit(1)
    except Exception as exc:
        _print_error("Unexpected Error", str(exc))
        logger.critical("Unexpected CLI error", exc_info=True)
        sys.exit(1)


# ──────────────────────────────────────────────────────────────────────────────
# open-orders command
# ──────────────────────────────────────────────────────────────────────────────

@cli.command("open-orders")
@click.option(
    "--symbol", "-s",
    default=None,
    metavar="SYMBOL",
    help="Filter by symbol (e.g. BTCUSDT). Omit to list all.",
)
@click.pass_context
def open_orders_cmd(ctx: click.Context, symbol: str | None) -> None:
    """List all open futures orders (optionally filtered by symbol)."""
    _print_banner()
    client = _get_client(ctx.obj.get("api_key"), ctx.obj.get("api_secret"))
    if client is None:
        sys.exit(1)

    try:
        with client:
            orders = client.get_open_orders(symbol=symbol)
    except Exception as exc:
        _print_error("Failed to Fetch Orders", str(exc))
        sys.exit(1)

    if not orders:
        console.print("[dim]No open orders found.[/dim]")
        return

    table = Table(
        title=f"Open Orders{' — ' + symbol.upper() if symbol else ''}",
        box=box.ROUNDED,
        border_style="cyan",
        header_style="bold cyan",
    )
    columns = ["orderId", "symbol", "side", "type", "origQty", "price",
               "stopPrice", "status", "timeInForce"]
    for col in columns:
        table.add_column(col, style="cyan" if col in ("orderId",) else "")

    for order in orders:
        table.add_row(*[str(order.get(col, "—")) for col in columns])

    console.print(table)
    console.print(f"[dim]Total: {len(orders)} open order(s)[/dim]")


# ──────────────────────────────────────────────────────────────────────────────
# account command
# ──────────────────────────────────────────────────────────────────────────────

@cli.command("account")
@click.pass_context
def account_cmd(ctx: click.Context) -> None:
    """Show futures account balance summary."""
    _print_banner()
    client = _get_client(ctx.obj.get("api_key"), ctx.obj.get("api_secret"))
    if client is None:
        sys.exit(1)

    try:
        with client:
            info = client.get_account_info()
    except Exception as exc:
        _print_error("Failed to Fetch Account Info", str(exc))
        sys.exit(1)

    # ── Summary panel ─────────────────────────────────────────────────────────
    summary_fields = {
        "Total Wallet Balance (USDT)": info.get("totalWalletBalance", "—"),
        "Available Balance (USDT)": info.get("availableBalance", "—"),
        "Total Unrealized PnL": info.get("totalUnrealizedProfit", "—"),
        "Total Margin Balance": info.get("totalMarginBalance", "—"),
        "Total Position Initial Margin": info.get("totalPositionInitialMargin", "—"),
        "Total Open Order Margin": info.get("totalOpenOrderInitialMargin", "—"),
        "Can Trade": str(info.get("canTrade", "—")),
        "Can Deposit": str(info.get("canDeposit", "—")),
    }

    table = Table(
        title="Account Summary",
        box=box.ROUNDED,
        border_style="green",
        header_style="bold green",
    )
    table.add_column("Metric", style="bold")
    table.add_column("Value", style="bright_green")
    for k, v in summary_fields.items():
        table.add_row(k, str(v))
    console.print(table)

    # ── Non-zero asset balances ───────────────────────────────────────────────
    assets = [
        a for a in info.get("assets", [])
        if float(a.get("walletBalance", "0")) > 0
    ]
    if assets:
        asset_table = Table(
            title="Asset Balances",
            box=box.SIMPLE,
            border_style="dim",
        )
        asset_table.add_column("Asset")
        asset_table.add_column("Wallet Balance")
        asset_table.add_column("Unrealized PnL")
        asset_table.add_column("Margin Balance")
        for a in assets:
            asset_table.add_row(
                a.get("asset", ""),
                a.get("walletBalance", "0"),
                a.get("unrealizedProfit", "0"),
                a.get("marginBalance", "0"),
            )
        console.print(asset_table)


# ──────────────────────────────────────────────────────────────────────────────
# ping command
# ──────────────────────────────────────────────────────────────────────────────

@cli.command("ping")
@click.pass_context
def ping_cmd(ctx: click.Context) -> None:
    """Check connectivity to the Binance Futures Testnet."""
    _print_banner()
    client = _get_client(ctx.obj.get("api_key"), ctx.obj.get("api_secret"))
    if client is None:
        sys.exit(1)
    with client:
        ok = client.ping()
    if ok:
        console.print("[bold green]✔  Testnet is reachable.[/bold green]")
    else:
        console.print("[bold red]✗  Testnet is NOT reachable.[/bold red]")
        sys.exit(1)


# ──────────────────────────────────────────────────────────────────────────────
# server-time command
# ──────────────────────────────────────────────────────────────────────────────

@cli.command("server-time")
@click.pass_context
def server_time_cmd(ctx: click.Context) -> None:
    """Show Binance Futures Testnet server time and local clock drift."""
    _print_banner()
    client = _get_client(ctx.obj.get("api_key"), ctx.obj.get("api_secret"))
    if client is None:
        sys.exit(1)
    with client:
        server_ts = client.get_server_time()

    from datetime import datetime, timezone
    import time

    server_dt = datetime.fromtimestamp(server_ts / 1000, tz=timezone.utc)
    local_ts = int(time.time() * 1000)
    drift = abs(server_ts - local_ts)

    table = Table(box=box.SIMPLE, border_style="dim")
    table.add_column("Field", style="bold")
    table.add_column("Value", style="cyan")
    table.add_row("Server Time (UTC)", server_dt.isoformat())
    table.add_row("Server Timestamp (ms)", str(server_ts))
    table.add_row("Local Timestamp (ms)", str(local_ts))
    table.add_row("Clock Drift (ms)", str(drift))
    console.print(table)

    if drift > 1000:
        _print_warning(
            f"Clock drift is {drift}ms — sync your system clock to avoid "
            "timestamp errors (Binance rejects requests >1000ms off)."
        )


# ──────────────────────────────────────────────────────────────────────────────
# cancel-order command
# ──────────────────────────────────────────────────────────────────────────────

@cli.command("cancel-order")
@click.option("--symbol", "-s", required=True, help="Symbol, e.g. BTCUSDT.")
@click.option("--order-id", "-o", required=True, type=int, help="Order ID to cancel.")
@click.pass_context
def cancel_order_cmd(ctx: click.Context, symbol: str, order_id: int) -> None:
    """Cancel an open futures order by its order ID."""
    _print_banner()
    client = _get_client(ctx.obj.get("api_key"), ctx.obj.get("api_secret"))
    if client is None:
        sys.exit(1)

    if not click.confirm(
        f"  Cancel order {order_id} on {symbol.upper()}?", default=False
    ):
        _print_info("Cancellation aborted by user.")
        return

    try:
        with client:
            result = client.cancel_order(symbol=symbol, order_id=order_id)
    except Exception as exc:
        _print_error("Cancellation Failed", str(exc))
        sys.exit(1)

    table = Table(title="Order Cancelled", box=box.ROUNDED, border_style="yellow")
    table.add_column("Field", style="bold")
    table.add_column("Value", style="yellow")
    for key in ("orderId", "symbol", "side", "type", "status", "origQty"):
        table.add_row(key, str(result.get(key, "—")))
    console.print(table)


# ──────────────────────────────────────────────────────────────────────────────
# Interactive wizard
# ──────────────────────────────────────────────────────────────────────────────

@cli.command("interactive")
@click.pass_context
def interactive(ctx: click.Context) -> None:
    """Launch the interactive menu-driven trading wizard."""
    _print_banner()

    api_key: str | None = ctx.obj.get("api_key") if ctx.obj else None
    api_secret: str | None = ctx.obj.get("api_secret") if ctx.obj else None

    # ── Credential collection ─────────────────────────────────────────────────
    if not api_key:
        api_key = os.environ.get("BINANCE_API_KEY", "")
    if not api_secret:
        api_secret = os.environ.get("BINANCE_API_SECRET", "")

    if not api_key:
        api_key = questionary.password(
            "Enter your Binance Testnet API Key:",
            style=QUESTIONARY_STYLE,
        ).ask()

    if not api_secret:
        api_secret = questionary.password(
            "Enter your Binance Testnet API Secret:",
            style=QUESTIONARY_STYLE,
        ).ask()

    if not api_key or not api_secret:
        _print_error("Credential Error", "API Key and Secret are required.")
        sys.exit(1)

    # ── Build client & ping ───────────────────────────────────────────────────
    client = _get_client(api_key, api_secret)
    if client is None:
        sys.exit(1)

    with client:
        if not client.ping():
            _print_warning("Testnet may be unreachable. Proceeding anyway...")

        # ── Main menu loop ────────────────────────────────────────────────────
        while True:
            console.print(Rule(style="dim"))
            action = questionary.select(
                "What would you like to do?",
                choices=[
                    "📈  Place an Order",
                    "📋  View Open Orders",
                    "💰  View Account Balance",
                    "❌  Cancel an Order",
                    "🏓  Ping Testnet",
                    "🕐  Server Time & Clock Drift",
                    "🚪  Exit",
                ],
                style=QUESTIONARY_STYLE,
                use_indicator=True,
            ).ask()

            if action is None or "Exit" in action:
                console.print("\n[dim]Goodbye! Stay profitable. 👋[/dim]\n")
                break

            # ── Place Order ───────────────────────────────────────────────────
            elif "Place an Order" in action:
                _wizard_place_order(client)

            # ── Open Orders ───────────────────────────────────────────────────
            elif "Open Orders" in action:
                symbol_filter = questionary.text(
                    "Filter by symbol? (leave blank for all):",
                    style=QUESTIONARY_STYLE,
                ).ask()
                sym = symbol_filter.strip().upper() if symbol_filter and symbol_filter.strip() else None
                try:
                    orders = client.get_open_orders(symbol=sym)
                    if not orders:
                        _print_info("No open orders.")
                    else:
                        rows = [
                            [
                                o.get("orderId"), o.get("symbol"), o.get("side"),
                                o.get("type"), o.get("origQty"), o.get("price"),
                                o.get("status"),
                            ]
                            for o in orders
                        ]
                        console.print(
                            tabulate(
                                rows,
                                headers=["Order ID", "Symbol", "Side", "Type",
                                         "Qty", "Price", "Status"],
                                tablefmt="rounded_outline",
                            )
                        )
                except Exception as exc:
                    _print_error("Error", str(exc))

            # ── Account ───────────────────────────────────────────────────────
            elif "Account Balance" in action:
                try:
                    info = client.get_account_info()
                    rows = [
                        ["Total Wallet Balance", info.get("totalWalletBalance", "—")],
                        ["Available Balance", info.get("availableBalance", "—")],
                        ["Unrealized PnL", info.get("totalUnrealizedProfit", "—")],
                        ["Margin Balance", info.get("totalMarginBalance", "—")],
                    ]
                    console.print(
                        tabulate(rows, headers=["Metric", "Value (USDT)"],
                                 tablefmt="rounded_outline")
                    )
                except Exception as exc:
                    _print_error("Error", str(exc))

            # ── Cancel Order ──────────────────────────────────────────────────
            elif "Cancel an Order" in action:
                sym = questionary.text("Symbol (e.g. BTCUSDT):", style=QUESTIONARY_STYLE).ask()
                oid_str = questionary.text("Order ID:", style=QUESTIONARY_STYLE).ask()
                if not sym or not oid_str:
                    _print_warning("Symbol and Order ID are required.")
                    continue
                try:
                    oid = int(oid_str.strip())
                    result = client.cancel_order(symbol=sym.strip().upper(), order_id=oid)
                    console.print(f"[green]✔ Order {oid} cancelled. Status: {result.get('status')}[/green]")
                except ValueError:
                    _print_error("Invalid Input", "Order ID must be an integer.")
                except Exception as exc:
                    _print_error("Cancellation Failed", str(exc))

            # ── Ping ──────────────────────────────────────────────────────────
            elif "Ping" in action:
                ok = client.ping()
                if ok:
                    console.print("[bold green]✔  Testnet is reachable.[/bold green]")
                else:
                    console.print("[bold red]✗  Testnet is NOT reachable.[/bold red]")

            # ── Server Time ───────────────────────────────────────────────────
            elif "Server Time" in action:
                try:
                    ts = client.get_server_time()
                    from datetime import datetime, timezone as tz
                    import time as _time
                    dt = datetime.fromtimestamp(ts / 1000, tz=tz.utc)
                    drift = abs(ts - int(_time.time() * 1000))
                    console.print(f"Server Time (UTC): [cyan]{dt.isoformat()}[/cyan]")
                    console.print(f"Clock Drift      : [cyan]{drift} ms[/cyan]")
                    if drift > 1000:
                        _print_warning("High clock drift! Sync your system clock.")
                except Exception as exc:
                    _print_error("Error", str(exc))


def _wizard_place_order(client: BinanceTestnetClient) -> None:
    """
    Interactive sub-wizard for placing an order.
    Called from the main interactive loop; receives an already-open client.
    """
    console.print()
    console.print(Rule("Place an Order", style="yellow"))

    # ── Symbol ────────────────────────────────────────────────────────────────
    symbol = questionary.text(
        "Symbol (e.g. BTCUSDT, ETHUSDT):",
        validate=lambda v: (
            True if v.strip().upper().endswith("USDT") and len(v.strip()) > 4
            else "Symbol must end in USDT (e.g. BTCUSDT)"
        ),
        style=QUESTIONARY_STYLE,
    ).ask()
    if not symbol:
        return
    symbol = symbol.strip().upper()

    # ── Side ──────────────────────────────────────────────────────────────────
    side = questionary.select(
        "Order side:",
        choices=["BUY", "SELL"],
        style=QUESTIONARY_STYLE,
    ).ask()
    if not side:
        return

    # ── Order type ────────────────────────────────────────────────────────────
    order_type = questionary.select(
        "Order type:",
        choices=[
            "MARKET  — Execute immediately at best available price",
            "LIMIT   — Execute at a specific price or better",
            "STOP_LIMIT — Trigger at stop price, execute at limit price",
        ],
        style=QUESTIONARY_STYLE,
    ).ask()
    if not order_type:
        return
    order_type = order_type.split()[0]  # Extract "MARKET", "LIMIT", or "STOP_LIMIT"

    # ── Quantity ──────────────────────────────────────────────────────────────
    quantity = questionary.text(
        "Quantity (e.g. 0.01):",
        validate=lambda v: (
            True if _is_positive_float(v)
            else "Quantity must be a positive decimal number"
        ),
        style=QUESTIONARY_STYLE,
    ).ask()
    if not quantity:
        return

    # ── Price (LIMIT / STOP_LIMIT) ────────────────────────────────────────────
    price: str | None = None
    stop_price: str | None = None
    time_in_force = "GTC"

    if order_type in ("LIMIT", "STOP_LIMIT"):
        price = questionary.text(
            "Limit price (e.g. 29500.00):",
            validate=lambda v: (
                True if _is_positive_float(v)
                else "Price must be a positive decimal number"
            ),
            style=QUESTIONARY_STYLE,
        ).ask()
        if not price:
            return

        time_in_force = questionary.select(
            "Time-in-Force:",
            choices=["GTC (Good Till Cancel)", "IOC (Immediate or Cancel)", "FOK (Fill or Kill)"],
            default="GTC (Good Till Cancel)",
            style=QUESTIONARY_STYLE,
        ).ask()
        time_in_force = time_in_force.split()[0] if time_in_force else "GTC"

    if order_type == "STOP_LIMIT":
        stop_price = questionary.text(
            "Stop/trigger price (e.g. 29000.00):",
            validate=lambda v: (
                True if _is_positive_float(v)
                else "Stop price must be a positive decimal number"
            ),
            style=QUESTIONARY_STYLE,
        ).ask()
        if not stop_price:
            return

    # ── Reduce only ───────────────────────────────────────────────────────────
    reduce_only = questionary.confirm(
        "Reduce-only order? (only reduces an existing position)",
        default=False,
        style=QUESTIONARY_STYLE,
    ).ask()

    # ── Summary & confirm ─────────────────────────────────────────────────────
    console.print()
    console.print(Rule("Order Summary", style="cyan"))
    summary = [
        ["Symbol", symbol],
        ["Side", side],
        ["Type", order_type],
        ["Quantity", quantity],
    ]
    if price:
        summary.append(["Limit Price", price])
    if stop_price:
        summary.append(["Stop Price", stop_price])
    summary.append(["Time-in-Force", time_in_force])
    summary.append(["Reduce Only", str(reduce_only)])
    console.print(tabulate(summary, tablefmt="rounded_outline"))
    console.print()

    confirmed = questionary.confirm(
        "Submit this order?",
        default=False,
        style=QUESTIONARY_STYLE,
    ).ask()

    if not confirmed:
        _print_info("Order cancelled by user.")
        return

    # ── Validate & submit ─────────────────────────────────────────────────────
    try:
        params = build_order_params(
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            time_in_force=time_in_force,
            reduce_only=reduce_only or False,
        )
    except ValidationError as exc:
        _print_error("Validation Error", exc.message)
        return

    try:
        result = place_order(client, params)
        _print_success(result)
    except OrderError as exc:
        _print_error("Order Failed", exc.user_message)
        if exc.binance_code:
            _print_info(f"Binance error code: {exc.binance_code}")
    except Exception as exc:
        _print_error("Unexpected Error", str(exc))
        logger.critical("Unexpected error in interactive wizard", exc_info=True)


def _is_positive_float(value: str) -> bool:
    """Return True if `value` can be parsed as a strictly positive float."""
    try:
        return float(value.strip()) > 0
    except (ValueError, AttributeError):
        return False


# ──────────────────────────────────────────────────────────────────────────────
# Entrypoint
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    cli()
