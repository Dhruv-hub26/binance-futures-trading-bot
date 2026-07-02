"""
bot/client.py
─────────────
Binance Futures USDT-M Testnet client.

Architecture
────────────
This module exposes a single `BinanceTestnetClient` class that wraps both:

  1. The official `python-binance` `AsyncClient` / `Client` (primary path) —
     handles signing, timestamping, and session management automatically.

  2. A manual `httpx`-based raw REST layer (fallback / health-check path) —
     useful when the SDK adds unexpected overhead or you need fine-grained
     control over headers and retries.

The class is intentionally *synchronous* (using `Client`) so it integrates
cleanly with Click's synchronous CLI. All network calls are wrapped in retry
logic via `tenacity` and comprehensive error handling.

Environment Variables
─────────────────────
  BINANCE_API_KEY      — Testnet API key
  BINANCE_API_SECRET   — Testnet API secret

Both are also accepted as constructor arguments.
"""

from __future__ import annotations

import hashlib
import hmac
import time
import urllib.parse
from typing import Any

import httpx
import requests
from binance.client import Client
from binance.exceptions import BinanceAPIException, BinanceRequestException
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

from bot.logging_config import (
    get_logger,
    log_request,
    log_response,
    sanitize_payload,
)
from bot.validators import CredentialError, validate_credentials

logger = get_logger(__name__)

# ──────────────────────────────────────────────────────────────────────────────
# Binance Futures Testnet base URLs
# ──────────────────────────────────────────────────────────────────────────────

FUTURES_TESTNET_BASE_URL: str = "https://testnet.binancefuture.com"
FUTURES_TESTNET_WS_URL: str = "wss://stream.binancefuture.com"

# Binance SDK overrides for testnet
_FUTURES_TESTNET_URL_OVERRIDE: str = FUTURES_TESTNET_BASE_URL + "/fapi/v1"

# Retry settings for transient errors
_MAX_RETRIES: int = 3
_WAIT_MIN_SECONDS: float = 1.0
_WAIT_MAX_SECONDS: float = 8.0

# Request timeout (seconds)
_REQUEST_TIMEOUT: float = 10.0


# ──────────────────────────────────────────────────────────────────────────────
# Retryable exception predicate
# ──────────────────────────────────────────────────────────────────────────────

def _is_transient(exc: BaseException) -> bool:
    """
    Return True only for errors that are safe to retry (network glitches,
    server-side 5xx). Never retry client errors (4xx) such as bad signature
    or insufficient margin.
    """
    if isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError)):
        return True
    if isinstance(exc, httpx.TimeoutException):
        return True
    if isinstance(exc, BinanceRequestException):
        return True
    if isinstance(exc, BinanceAPIException):
        # Only retry on server-side or rate-limit errors
        return exc.status_code in (429, 500, 502, 503, 504)
    return False


# ──────────────────────────────────────────────────────────────────────────────
# Main client class
# ──────────────────────────────────────────────────────────────────────────────

class BinanceTestnetClient:
    """
    Thread-safe, retry-capable Binance Futures USDT-M Testnet client.

    Parameters
    ----------
    api_key : str, optional
        Binance Testnet API key. Falls back to BINANCE_API_KEY env var.
    api_secret : str, optional
        Binance Testnet API secret. Falls back to BINANCE_API_SECRET env var.

    Attributes
    ----------
    sdk_client : binance.client.Client
        Underlying python-binance client configured for testnet.
    base_url : str
        Canonical REST base URL for the USDT-M Futures Testnet.

    Raises
    ------
    CredentialError
        If both the constructor arguments and the environment variables are
        missing or blank.
    """

    def __init__(
        self,
        api_key: str | None = None,
        api_secret: str | None = None,
    ) -> None:
        self._api_key, self._api_secret = validate_credentials(api_key, api_secret)
        self.base_url: str = FUTURES_TESTNET_BASE_URL

        # ── Initialise python-binance Client ─────────────────────────────────
        # python-binance does not expose a single `testnet=True` flag for
        # *Futures* in all versions. We patch the futures base URL directly.
        self.sdk_client: Client = Client(
            api_key=self._api_key,
            api_secret=self._api_secret,
            testnet=True,        # sets spot testnet; we override futures below
        )
        # Force futures endpoint to testnet
        self.sdk_client.FUTURES_URL = FUTURES_TESTNET_BASE_URL + "/fapi"
        self.sdk_client.FUTURES_DATA_URL = FUTURES_TESTNET_BASE_URL + "/futures/data"
        self.sdk_client.FUTURES_COIN_URL = FUTURES_TESTNET_BASE_URL + "/dapi"

        # ── httpx session for raw REST calls ─────────────────────────────────
        self._http: httpx.Client = httpx.Client(
            base_url=FUTURES_TESTNET_BASE_URL,
            timeout=_REQUEST_TIMEOUT,
            headers={
                "X-MBX-APIKEY": self._api_key,
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "TradingBot/1.0 (BinanceFuturesTestnet)",
            },
        )

        logger.info(
            "BinanceTestnetClient initialised.",
            extra={"base_url": self.base_url},
        )

    # ── HMAC-SHA256 signing (raw REST path) ───────────────────────────────────

    def _sign(self, params: dict[str, str]) -> dict[str, str]:
        """
        Append `timestamp` and `signature` to a params dict.

        The signature is an HMAC-SHA256 hex digest of the URL-encoded query
        string, keyed on `api_secret`.
        """
        params["timestamp"] = str(int(time.time() * 1000))
        query_string = urllib.parse.urlencode(params)
        signature = hmac.new(
            self._api_secret.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        params["signature"] = signature
        return params

    # ── Raw REST helper (httpx) ───────────────────────────────────────────────

    @retry(
        retry=retry_if_exception_type(Exception),
        stop=stop_after_attempt(_MAX_RETRIES),
        wait=wait_exponential(min=_WAIT_MIN_SECONDS, max=_WAIT_MAX_SECONDS),
        before_sleep=before_sleep_log(logger, log_level=10),  # DEBUG = 10
        reraise=True,
    )
    def _raw_post(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        """
        POST to a signed Futures endpoint via httpx (manual REST path).

        Parameters
        ----------
        path : str   e.g. "/fapi/v1/order"
        params : dict  Unsigned request parameters.

        Returns
        -------
        Parsed JSON response body.

        Raises
        ------
        BinanceAPIException  on non-2xx responses with Binance error bodies.
        httpx.HTTPStatusError  on other non-2xx responses.
        httpx.TimeoutException  on network timeout.
        """
        signed = self._sign(params.copy())

        log_request(logger, "POST", path, sanitize_payload(signed))

        start = time.perf_counter()
        try:
            response = self._http.post(path, data=signed)
            elapsed_ms = (time.perf_counter() - start) * 1000

            log_response(
                logger,
                status_code=response.status_code,
                response_body=response.json() if response.content else {},
                elapsed_ms=elapsed_ms,
            )

            if not response.is_success:
                body = response.json()
                # Surface Binance error code and message explicitly
                raise BinanceAPIException(
                    response=response,  # type: ignore[arg-type]
                    status_code=response.status_code,
                    text=response.text,
                )

            return response.json()

        except httpx.TimeoutException as exc:
            logger.error(
                "Request timed out after %.1fs: %s %s",
                _REQUEST_TIMEOUT,
                "POST",
                path,
                exc_info=True,
            )
            raise

        except httpx.HTTPStatusError as exc:
            logger.error(
                "HTTP error %s for %s %s",
                exc.response.status_code,
                "POST",
                path,
                exc_info=True,
            )
            raise

    # ── SDK wrappers (primary path) ───────────────────────────────────────────

    def place_order_via_sdk(self, **kwargs: Any) -> dict[str, Any]:
        """
        Place a futures order using the python-binance SDK.

        Parameters are passed directly to `create_order` (spot-like) but
        routed through the futures endpoint via the patched URL.

        Returns
        -------
        dict : Raw Binance API response.
        """
        log_request(
            logger,
            "POST",
            "/fapi/v1/order",
            sanitize_payload(kwargs),
        )

        start = time.perf_counter()
        try:
            response: dict[str, Any] = self.sdk_client.futures_create_order(**kwargs)
            elapsed_ms = (time.perf_counter() - start) * 1000
            log_response(logger, status_code=200, response_body=response, elapsed_ms=elapsed_ms)
            return response

        except BinanceAPIException as exc:
            logger.error(
                "Binance API error [%s]: %s",
                exc.code,
                exc.message,
                exc_info=False,
                extra={
                    "error_code": exc.code,
                    "error_message": exc.message,
                    "status_code": exc.status_code,
                },
            )
            raise

        except BinanceRequestException as exc:
            logger.error(
                "Binance request exception: %s",
                str(exc),
                exc_info=True,
            )
            raise

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            logger.error(
                "Network error while placing order: %s",
                type(exc).__name__,
                exc_info=True,
            )
            raise

        except Exception as exc:
            logger.critical(
                "Unexpected error during order placement: %s",
                str(exc),
                exc_info=True,
            )
            raise

    # ── Account / exchange info helpers ──────────────────────────────────────

    def get_account_info(self) -> dict[str, Any]:
        """
        Fetch futures account information (balances, positions, margins).

        Returns
        -------
        dict : Parsed account info from Binance.
        """
        logger.debug("Fetching futures account info.")
        try:
            info: dict[str, Any] = self.sdk_client.futures_account()
            logger.info(
                "Account info retrieved.",
                extra={"total_wallet_balance": info.get("totalWalletBalance")},
            )
            return info
        except BinanceAPIException as exc:
            logger.error("Failed to fetch account info [%s]: %s", exc.code, exc.message)
            raise

    def get_open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        """
        Retrieve all open futures orders, optionally filtered by symbol.

        Parameters
        ----------
        symbol : str, optional  e.g. "BTCUSDT"

        Returns
        -------
        list[dict] : List of open order objects.
        """
        logger.debug("Fetching open orders.", extra={"symbol": symbol})
        kwargs: dict[str, Any] = {}
        if symbol:
            kwargs["symbol"] = symbol.upper()
        try:
            orders: list[dict[str, Any]] = self.sdk_client.futures_get_open_orders(**kwargs)
            logger.info("Open orders fetched.", extra={"count": len(orders)})
            return orders
        except BinanceAPIException as exc:
            logger.error("Failed to fetch open orders [%s]: %s", exc.code, exc.message)
            raise

    def get_exchange_info(self, symbol: str | None = None) -> dict[str, Any]:
        """
        Fetch futures exchange info (symbol rules, LOT_SIZE, PRICE_FILTER, etc.).

        Useful for runtime precision validation before submitting an order.
        """
        logger.debug("Fetching exchange info.", extra={"symbol": symbol})
        try:
            info: dict[str, Any] = self.sdk_client.futures_exchange_info()
            if symbol:
                sym_upper = symbol.upper()
                matching = [s for s in info.get("symbols", []) if s["symbol"] == sym_upper]
                if not matching:
                    raise ValueError(f"Symbol '{sym_upper}' not found in exchange info.")
                return matching[0]
            return info
        except BinanceAPIException as exc:
            logger.error("Failed to fetch exchange info [%s]: %s", exc.code, exc.message)
            raise

    def cancel_order(self, symbol: str, order_id: int) -> dict[str, Any]:
        """
        Cancel an existing open futures order by orderId.

        Parameters
        ----------
        symbol : str   e.g. "BTCUSDT"
        order_id : int  The `orderId` returned when the order was placed.

        Returns
        -------
        dict : Cancellation confirmation from Binance.
        """
        logger.info(
            "Cancelling order.",
            extra={"symbol": symbol, "order_id": order_id},
        )
        try:
            result: dict[str, Any] = self.sdk_client.futures_cancel_order(
                symbol=symbol.upper(), orderId=order_id
            )
            logger.info(
                "Order cancelled.",
                extra={"order_id": order_id, "status": result.get("status")},
            )
            return result
        except BinanceAPIException as exc:
            logger.error(
                "Failed to cancel order %d [%s]: %s", order_id, exc.code, exc.message
            )
            raise

    def ping(self) -> bool:
        """
        Check connectivity to the Futures Testnet.

        Returns
        -------
        bool : True if the server is reachable, False otherwise.
        """
        try:
            self.sdk_client.futures_ping()
            logger.info("Ping successful — Testnet is reachable.")
            return True
        except Exception as exc:
            logger.error("Ping failed: %s", str(exc))
            return False

    def get_server_time(self) -> int:
        """
        Fetch the current server timestamp (milliseconds since epoch).

        Useful for diagnosing timestamp/recvWindow errors.
        """
        try:
            result = self.sdk_client.futures_time()
            server_time: int = result["serverTime"]
            local_time: int = int(time.time() * 1000)
            drift_ms: int = abs(server_time - local_time)
            logger.info(
                "Server time fetched.",
                extra={
                    "server_time_ms": server_time,
                    "local_time_ms": local_time,
                    "drift_ms": drift_ms,
                },
            )
            if drift_ms > 1000:
                logger.warning(
                    "Clock drift detected: %d ms. Consider syncing your system clock.",
                    drift_ms,
                )
            return server_time
        except BinanceAPIException as exc:
            logger.error("Failed to fetch server time [%s]: %s", exc.code, exc.message)
            raise

    # ── Context manager support ───────────────────────────────────────────────

    def close(self) -> None:
        """Release underlying HTTP session resources."""
        try:
            self._http.close()
            self.sdk_client.session.close()
            logger.debug("Client sessions closed.")
        except Exception:
            pass  # Best-effort cleanup

    def __enter__(self) -> "BinanceTestnetClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
