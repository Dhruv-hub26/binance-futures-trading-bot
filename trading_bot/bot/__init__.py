"""
bot/__init__.py
───────────────
Package initialiser for the `bot` module.

Imports only what external consumers of the package need — specifically the
client class and order placement functions. The logging system is configured
lazily on first use via `get_logger()`.
"""

from bot.client import BinanceTestnetClient
from bot.orders import (
    OrderError,
    OrderResult,
    place_limit_order,
    place_market_order,
    place_order,
    place_stop_limit_order,
)
from bot.validators import (
    CredentialError,
    OrderParams,
    ValidationError,
    build_order_params,
    validate_credentials,
)

__all__: list[str] = [
    # Client
    "BinanceTestnetClient",
    # Orders
    "OrderError",
    "OrderResult",
    "place_order",
    "place_market_order",
    "place_limit_order",
    "place_stop_limit_order",
    # Validators
    "CredentialError",
    "OrderParams",
    "ValidationError",
    "build_order_params",
    "validate_credentials",
]
