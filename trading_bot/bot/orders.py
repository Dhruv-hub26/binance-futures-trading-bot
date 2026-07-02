"""
bot/orders.py
─────────────
High-level order placement orchestration for the Binance Futures Trading Bot.

Responsibilities
────────────────
  • Accept validated `OrderParams` and dispatch them to the appropriate
    `BinanceTestnetClient` method.
  • Parse and normalise the raw Binance response into a typed `OrderResult`.
  • Log every execution event (orderId, status, executedQty, avgPrice).
  • Handle order-type–specific logic (MARKET, LIMIT, STOP_LIMIT) in one place.

Design decisions:
  • `OrderResult` is a Pydantic model — easy to serialise, display, or store.
  • Errors from the client are re-raised with a descriptive context message so
    the CLI can present a clean user-facing failure without raw stack traces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from binance.exceptions import BinanceAPIException

from bot.client import BinanceTestnetClient
from bot.logging_config import get_logger, log_order_execution
from bot.validators import OrderParams, ValidationError

logger = get_logger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Result dataclass
# ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class OrderResult:
    """
    Immutable representation of a successfully submitted order.

    All fields are populated from the raw Binance response. String fields
    that represent numbers are stored as `Decimal` for precision safety.

    Attributes
    ----------
    order_id : int
        Exchange-assigned order identifier.
    client_order_id : str
        Client-supplied or exchange-generated string identifier.
    symbol : str
        Trading pair symbol (e.g. "BTCUSDT").
    side : str
        "BUY" or "SELL".
    order_type : str
        "MARKET", "LIMIT", or "STOP" (as returned by Binance).
    status : str
        Order status e.g. "NEW", "FILLED", "PARTIALLY_FILLED".
    price : Decimal
        Limit price (0 for MARKET orders).
    stop_price : Decimal
        Stop trigger price (0 if not applicable).
    orig_qty : Decimal
        Original requested quantity.
    executed_qty : Decimal
        Quantity that has been executed so far.
    avg_price : Decimal
        Volume-weighted average fill price (0 for NEW/unfilled orders).
    time_in_force : str
        e.g. "GTC", "IOC".
    raw : dict
        The unmodified Binance response payload for full introspection.
    """

    order_id: int
    client_order_id: str
    symbol: str
    side: str
    order_type: str
    status: str
    price: Decimal
    stop_price: Decimal
    orig_qty: Decimal
    executed_qty: Decimal
    avg_price: Decimal
    time_in_force: str
    raw: dict[str, Any] = field(repr=False)

    @classmethod
    def from_api_response(cls, resp: dict[str, Any]) -> "OrderResult":
        """
        Parse a raw Binance futures order response into an `OrderResult`.

        Handles missing / empty string fields gracefully by defaulting to '0'.
        """
        def _d(key: str) -> Decimal:
            v = resp.get(key, "0") or "0"
            try:
                return Decimal(str(v))
            except Exception:
                return Decimal("0")

        return cls(
            order_id=int(resp.get("orderId", 0)),
            client_order_id=str(resp.get("clientOrderId", "")),
            symbol=str(resp.get("symbol", "")),
            side=str(resp.get("side", "")),
            order_type=str(resp.get("type", "")),
            status=str(resp.get("status", "")),
            price=_d("price"),
            stop_price=_d("stopPrice"),
            orig_qty=_d("origQty"),
            executed_qty=_d("executedQty"),
            avg_price=_d("avgPrice"),
            time_in_force=str(resp.get("timeInForce", "")),
            raw=resp,
        )

    def summary_dict(self) -> dict[str, str]:
        """Return a flat dict of key display fields for tabular output."""
        return {
            "Order ID": str(self.order_id),
            "Client Order ID": self.client_order_id,
            "Symbol": self.symbol,
            "Side": self.side,
            "Type": self.order_type,
            "Status": self.status,
            "Orig Qty": str(self.orig_qty.normalize()),
            "Executed Qty": str(self.executed_qty.normalize()),
            "Avg Price": str(self.avg_price.normalize()),
            "Limit Price": str(self.price.normalize()),
            "Stop Price": str(self.stop_price.normalize()),
            "Time in Force": self.time_in_force,
        }


# ──────────────────────────────────────────────────────────────────────────────
# Order placement functions
# ──────────────────────────────────────────────────────────────────────────────

class OrderError(RuntimeError):
    """
    Raised when the order placement pipeline encounters a recoverable error.

    Attributes
    ----------
    binance_code : int | None
        Binance error code (e.g. -2019 = insufficient margin). None for
        non-Binance errors.
    user_message : str
        Clean, human-readable description for CLI display.
    """

    def __init__(
        self,
        user_message: str,
        binance_code: int | None = None,
        original: BaseException | None = None,
    ) -> None:
        self.user_message = user_message
        self.binance_code = binance_code
        self.original = original
        super().__init__(user_message)


def _map_binance_error(exc: BinanceAPIException) -> OrderError:
    """
    Translate a `BinanceAPIException` into a friendly `OrderError`.

    Reference: https://binance-docs.github.io/apidocs/futures/en/#error-codes
    """
    code_messages: dict[int, str] = {
        -1000: "Unknown server error. Please try again.",
        -1001: "Disconnected. Check your network connection.",
        -1008: "Server is overloaded. Please try again shortly.",
        -1100: "Illegal characters in a parameter — check symbol/quantity/price.",
        -1111: "Too many decimal places in quantity or price. Check LOT_SIZE and PRICE_FILTER.",
        -1116: "Invalid order type. Use MARKET, LIMIT, or STOP.",
        -1117: "Invalid side. Must be BUY or SELL.",
        -1121: "Invalid symbol. Verify the symbol exists on Binance Futures Testnet.",
        -2010: "Order would immediately trigger. Adjust price or stop price.",
        -2014: "API key format is invalid.",
        -2015: "Invalid API key, IP, or permissions.",
        -2019: "Insufficient margin balance to place this order.",
        -4003: "Quantity is below the minimum allowed for this symbol.",
        -4004: "Quantity exceeds the maximum allowed for this symbol.",
        -4008: "Price is below the minimum allowed for this symbol.",
        -4009: "Price exceeds the maximum allowed for this symbol.",
        -4014: "Price does not comply with tick size filter.",
        -4061: "Order's notional value must be greater than the minimum.",
    }
    friendly = code_messages.get(
        exc.code,
        f"Binance API Error [{exc.code}]: {exc.message}",
    )
    return OrderError(
        user_message=friendly,
        binance_code=exc.code,
        original=exc,
    )


def place_order(
    client: BinanceTestnetClient,
    params: OrderParams,
) -> OrderResult:
    """
    Submit an order to Binance Futures Testnet and return the result.

    This is the **single entry point** for all order types. It:
      1. Converts `OrderParams` to API-ready parameters.
      2. Dispatches to `client.place_order_via_sdk`.
      3. Parses the response into an `OrderResult`.
      4. Logs execution details.

    Parameters
    ----------
    client : BinanceTestnetClient
        An initialised, connected client.
    params : OrderParams
        Fully validated order parameters.

    Returns
    -------
    OrderResult
        Parsed, typed representation of the submitted order.

    Raises
    ------
    OrderError
        For any Binance API error or network failure, with a human-readable
        message and optional Binance error code.
    """
    api_params = params.to_api_params()

    logger.info(
        "Submitting %s %s order for %s @ %s (qty=%s).",
        params.order_type,
        params.side,
        params.symbol,
        str(params.price.normalize()) if params.price else "MARKET",
        str(params.quantity.normalize()),
        extra={
            "symbol": params.symbol,
            "side": params.side,
            "order_type": params.order_type,
        },
    )

    try:
        raw_response: dict[str, Any] = client.place_order_via_sdk(**api_params)

    except BinanceAPIException as exc:
        order_error = _map_binance_error(exc)
        logger.error(
            "Order rejected by exchange: %s",
            order_error.user_message,
            extra={"binance_code": exc.code},
        )
        raise order_error from exc

    except Exception as exc:
        msg = f"Unexpected error while placing order: {type(exc).__name__}: {exc}"
        logger.error(msg, exc_info=True)
        raise OrderError(user_message=msg, original=exc) from exc

    result = OrderResult.from_api_response(raw_response)

    log_order_execution(
        logger=logger,
        order_id=result.order_id,
        symbol=result.symbol,
        side=result.side,
        order_type=result.order_type,
        status=result.status,
        executed_qty=str(result.executed_qty),
        avg_price=str(result.avg_price),
    )

    return result


# ──────────────────────────────────────────────────────────────────────────────
# Convenience typed wrappers
# ──────────────────────────────────────────────────────────────────────────────

def place_market_order(
    client: BinanceTestnetClient,
    symbol: str,
    side: str,
    quantity: str | float,
    reduce_only: bool = False,
) -> OrderResult:
    """
    Submit a MARKET order.

    Parameters
    ----------
    client : BinanceTestnetClient
    symbol : str   e.g. "BTCUSDT"
    side : str     "BUY" or "SELL"
    quantity : str | float   Number of contracts.
    reduce_only : bool   If True, only reduces an existing position.

    Returns
    -------
    OrderResult
    """
    from bot.validators import build_order_params  # avoid circular import at module level

    params = build_order_params(
        symbol=symbol,
        side=side,
        order_type="MARKET",
        quantity=quantity,
        reduce_only=reduce_only,
    )
    return place_order(client, params)


def place_limit_order(
    client: BinanceTestnetClient,
    symbol: str,
    side: str,
    quantity: str | float,
    price: str | float,
    time_in_force: str = "GTC",
    reduce_only: bool = False,
) -> OrderResult:
    """
    Submit a LIMIT order.

    Parameters
    ----------
    client : BinanceTestnetClient
    symbol : str
    side : str          "BUY" or "SELL"
    quantity : str | float
    price : str | float  Limit price.
    time_in_force : str  Defaults to "GTC".
    reduce_only : bool

    Returns
    -------
    OrderResult
    """
    from bot.validators import build_order_params

    params = build_order_params(
        symbol=symbol,
        side=side,
        order_type="LIMIT",
        quantity=quantity,
        price=price,
        time_in_force=time_in_force,
        reduce_only=reduce_only,
    )
    return place_order(client, params)


def place_stop_limit_order(
    client: BinanceTestnetClient,
    symbol: str,
    side: str,
    quantity: str | float,
    price: str | float,
    stop_price: str | float,
    time_in_force: str = "GTC",
    reduce_only: bool = False,
) -> OrderResult:
    """
    Submit a STOP_LIMIT (Stop-Limit) order.

    On Binance Futures the `type=STOP` order places a stop-limit order:
      • `stopPrice` — the trigger price at which the order activates.
      • `price`     — the limit price at which the order executes once triggered.

    Parameters
    ----------
    client : BinanceTestnetClient
    symbol : str
    side : str             "BUY" or "SELL"
    quantity : str | float
    price : str | float    Limit execution price (must differ from stop_price).
    stop_price : str | float  Trigger price.
    time_in_force : str    Defaults to "GTC".
    reduce_only : bool

    Returns
    -------
    OrderResult
    """
    from bot.validators import build_order_params

    params = build_order_params(
        symbol=symbol,
        side=side,
        order_type="STOP_LIMIT",
        quantity=quantity,
        price=price,
        stop_price=stop_price,
        time_in_force=time_in_force,
        reduce_only=reduce_only,
    )
    return place_order(client, params)
