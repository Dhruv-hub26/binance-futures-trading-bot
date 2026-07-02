"""
bot/validators.py
─────────────────
Strict, stateless input validation for the Binance Futures Trading Bot.

All validators raise `ValidationError` (a custom exception) on failure so
that callers can catch a single, well-typed exception and surface a clear
user-facing message without catching broad `Exception`.

Design decisions:
  • Validation is completely decoupled from the network layer — no API calls.
  • Pydantic v2 models are used as the canonical "validated order" dataclass.
    This gives us automatic coercion (str → float), field-level error messages,
    and easy serialisation for the logging layer.
  • Every validation rule has an explicit, human-readable error string so that
    the CLI can display it directly without any further processing.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from bot.logging_config import get_logger

logger = get_logger(__name__)

# ──────────────────────────────────────────────────────────────────────────────
# Domain constants
# ──────────────────────────────────────────────────────────────────────────────

VALID_SIDES: frozenset[str] = frozenset({"BUY", "SELL"})
VALID_ORDER_TYPES: frozenset[str] = frozenset({"MARKET", "LIMIT", "STOP_LIMIT"})
VALID_TIME_IN_FORCE: frozenset[str] = frozenset({"GTC", "IOC", "FOK", "GTX"})

# Binance USDT-M futures symbols always end with USDT
_SYMBOL_PATTERN: re.Pattern[str] = re.compile(r"^[A-Z0-9]{2,20}USDT$")

# Reasonable quantity / price bounds (not exchange-enforced — just sanity)
MIN_QUANTITY: Decimal = Decimal("0.000001")
MAX_QUANTITY: Decimal = Decimal("1_000_000")
MIN_PRICE: Decimal = Decimal("0.000001")
MAX_PRICE: Decimal = Decimal("10_000_000")

# ──────────────────────────────────────────────────────────────────────────────
# Custom exceptions
# ──────────────────────────────────────────────────────────────────────────────

class ValidationError(ValueError):
    """
    Raised whenever user-supplied input fails a pre-flight validation check.

    Attributes
    ----------
    field : str
        The name of the parameter that failed validation.
    message : str
        A human-readable description of the failure.
    """

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        self.message = message
        super().__init__(f"[{field}] {message}")


class CredentialError(RuntimeError):
    """Raised when API credentials are absent or obviously malformed."""

    pass


# ──────────────────────────────────────────────────────────────────────────────
# Validated order model
# ──────────────────────────────────────────────────────────────────────────────

class OrderParams(BaseModel):
    """
    Pydantic model representing a fully-validated, ready-to-submit order.

    All string fields are upper-cased and stripped automatically.
    Numeric fields are coerced to `Decimal` for precision-safe arithmetic.
    """

    model_config = {"arbitrary_types_allowed": True}

    symbol: str
    side: Literal["BUY", "SELL"]
    order_type: Literal["MARKET", "LIMIT", "STOP_LIMIT"]
    quantity: Decimal
    price: Decimal | None = Field(default=None)
    stop_price: Decimal | None = Field(default=None)
    time_in_force: str = Field(default="GTC")
    reduce_only: bool = Field(default=False)
    client_order_id: str | None = Field(default=None)

    # ── Field validators ──────────────────────────────────────────────────────

    @field_validator("symbol", mode="before")
    @classmethod
    def validate_symbol(cls, v: str) -> str:
        v = str(v).strip().upper()
        if not _SYMBOL_PATTERN.match(v):
            raise ValueError(
                f"Symbol '{v}' is invalid. Must match pattern like 'BTCUSDT', "
                "'ETHUSDT', etc. (uppercase, ending in USDT)."
            )
        return v

    @field_validator("side", mode="before")
    @classmethod
    def validate_side(cls, v: str) -> str:
        v = str(v).strip().upper()
        if v not in VALID_SIDES:
            raise ValueError(
                f"Side '{v}' is invalid. Allowed values: {sorted(VALID_SIDES)}."
            )
        return v

    @field_validator("order_type", mode="before")
    @classmethod
    def validate_order_type(cls, v: str) -> str:
        v = str(v).strip().upper()
        if v not in VALID_ORDER_TYPES:
            raise ValueError(
                f"Order type '{v}' is invalid. "
                f"Allowed values: {sorted(VALID_ORDER_TYPES)}."
            )
        return v

    @field_validator("quantity", mode="before")
    @classmethod
    def validate_quantity(cls, v: object) -> Decimal:
        try:
            qty = Decimal(str(v))
        except InvalidOperation:
            raise ValueError(f"Quantity '{v}' is not a valid decimal number.")
        if qty <= 0:
            raise ValueError("Quantity must be a strictly positive number.")
        if qty < MIN_QUANTITY:
            raise ValueError(f"Quantity {qty} is below the minimum ({MIN_QUANTITY}).")
        if qty > MAX_QUANTITY:
            raise ValueError(f"Quantity {qty} exceeds the maximum ({MAX_QUANTITY}).")
        return qty

    @field_validator("price", "stop_price", mode="before")
    @classmethod
    def validate_price_field(cls, v: object) -> Decimal | None:
        if v is None or str(v).strip() == "":
            return None
        try:
            price = Decimal(str(v))
        except InvalidOperation:
            raise ValueError(f"Price value '{v}' is not a valid decimal number.")
        if price <= 0:
            raise ValueError("Price must be a strictly positive number.")
        if price < MIN_PRICE:
            raise ValueError(f"Price {price} is below the minimum ({MIN_PRICE}).")
        if price > MAX_PRICE:
            raise ValueError(f"Price {price} exceeds the maximum ({MAX_PRICE}).")
        return price

    @field_validator("time_in_force", mode="before")
    @classmethod
    def validate_tif(cls, v: str) -> str:
        v = str(v).strip().upper()
        if v not in VALID_TIME_IN_FORCE:
            raise ValueError(
                f"time_in_force '{v}' is invalid. "
                f"Allowed values: {sorted(VALID_TIME_IN_FORCE)}."
            )
        return v

    # ── Cross-field (model-level) validators ──────────────────────────────────

    @model_validator(mode="after")
    def cross_validate_price_requirements(self) -> "OrderParams":
        if self.order_type == "LIMIT":
            if self.price is None:
                raise ValueError(
                    "A LIMIT order requires a 'price' value. "
                    "Please supply --price <value>."
                )
        if self.order_type == "STOP_LIMIT":
            if self.price is None:
                raise ValueError(
                    "A STOP_LIMIT order requires a 'price' (limit price) value."
                )
            if self.stop_price is None:
                raise ValueError(
                    "A STOP_LIMIT order requires a 'stop_price' (trigger price) value."
                )
            if self.stop_price == self.price:
                raise ValueError(
                    "For STOP_LIMIT orders, stop_price and price must differ. "
                    "stop_price is the trigger; price is the execution limit."
                )
        return self

    # ── Serialisation helper ──────────────────────────────────────────────────

    def to_api_params(self) -> dict[str, str]:
        """
        Convert to the exact key=value dict expected by the Binance Futures API.

        Notes
        -----
        • All Decimal values are normalised to remove trailing zeros (e.g.
          '1.50000' → '1.5') before being sent, reducing precision-error risk.
        • `order_type` is remapped to `type` to match the Binance field name.
          For STOP_LIMIT the API expects type=STOP (not STOP_LIMIT).
        """
        # Map our internal order_type to Binance's API value
        binance_type_map = {
            "MARKET": "MARKET",
            "LIMIT": "LIMIT",
            "STOP_LIMIT": "STOP",
        }

        params: dict[str, str] = {
            "symbol": self.symbol,
            "side": self.side,
            "type": binance_type_map[self.order_type],
            "quantity": str(self.quantity.normalize()),
        }

        if self.order_type in ("LIMIT", "STOP_LIMIT"):
            params["timeInForce"] = self.time_in_force
            params["price"] = str(self.price.normalize())  # type: ignore[union-attr]

        if self.order_type == "STOP_LIMIT":
            params["stopPrice"] = str(self.stop_price.normalize())  # type: ignore[union-attr]

        if self.reduce_only:
            params["reduceOnly"] = "true"

        if self.client_order_id:
            params["newClientOrderId"] = self.client_order_id

        return params


# ──────────────────────────────────────────────────────────────────────────────
# Credential validator
# ──────────────────────────────────────────────────────────────────────────────

def validate_credentials(
    api_key: str | None = None,
    api_secret: str | None = None,
) -> tuple[str, str]:
    """
    Validate that API credentials are present.

    Precedence: explicit arguments → environment variables.

    Returns
    -------
    (api_key, api_secret) if both are found and non-empty.

    Raises
    ------
    CredentialError if either credential is missing or blank.
    """
    key = api_key or os.environ.get("BINANCE_API_KEY", "").strip()
    secret = api_secret or os.environ.get("BINANCE_API_SECRET", "").strip()

    if not key:
        raise CredentialError(
            "BINANCE_API_KEY is not set. "
            "Export it as an environment variable or pass --api-key."
        )
    if not secret:
        raise CredentialError(
            "BINANCE_API_SECRET is not set. "
            "Export it as an environment variable or pass --api-secret."
        )

    # Binance API keys are typically 64 characters
    if len(key) < 20:
        logger.warning(
            "API key appears unusually short (%d chars). "
            "Verify it is a valid Binance Futures Testnet key.",
            len(key),
        )

    return key, secret


# ──────────────────────────────────────────────────────────────────────────────
# Public factory function
# ──────────────────────────────────────────────────────────────────────────────

def build_order_params(
    symbol: str,
    side: str,
    order_type: str,
    quantity: str | float,
    price: str | float | None = None,
    stop_price: str | float | None = None,
    time_in_force: str = "GTC",
    reduce_only: bool = False,
    client_order_id: str | None = None,
) -> OrderParams:
    """
    Construct and validate an `OrderParams` instance from raw CLI / user inputs.

    This is the single entry point used by `cli.py` and `orders.py`.

    Raises
    ------
    ValidationError
        Wraps any Pydantic validation error with a user-friendly message and
        the name of the offending field.
    """
    try:
        params = OrderParams(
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
        logger.debug(
            "Order parameters validated successfully.",
            extra={"params": params.model_dump(mode="json")},
        )
        return params

    except Exception as exc:
        # Pydantic raises its own ValidationError; we re-raise as ours for
        # consistent handling upstream.
        raw_message = str(exc)
        logger.warning("Validation failed: %s", raw_message)
        raise ValidationError(field="order_params", message=raw_message) from exc
