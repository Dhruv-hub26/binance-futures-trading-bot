"""
bot/logging_config.py
─────────────────────
Structured dual-output logger (file + stream) for the Binance Futures Trading Bot.

Design decisions:
  • Uses Python's standard `logging` module augmented by Rich for coloured
    console output.
  • Writes JSON-structured records to `trading_bot.log` via a custom
    JsonFormatter so that log aggregators (ELK, Datadog, etc.) can ingest
    them without parsing.
  • Automatically redacts any string that matches an API key / secret pattern
    to prevent credential leakage in log files.
  • A single call to `get_logger(__name__)` from any module returns a properly
    configured child logger that inherits all handlers.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.logging import RichHandler

# ──────────────────────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────────────────────

LOG_FILE: Path = Path("trading_bot.log")
LOG_LEVEL: int = logging.DEBUG          # capture everything; handlers filter
MAX_BYTES: int = 10 * 1024 * 1024       # 10 MB per log file
BACKUP_COUNT: int = 5                   # keep last 5 rotated files
ROOT_LOGGER_NAME: str = "trading_bot"

# Regex that roughly matches Binance API keys / secrets (64-char hex strings)
_REDACT_PATTERN: re.Pattern[str] = re.compile(r"[0-9A-Za-z]{60,}")

# ──────────────────────────────────────────────────────────────────────────────
# Redaction helper
# ──────────────────────────────────────────────────────────────────────────────

def _redact(value: str) -> str:
    """Replace the middle portion of a long credential-like string with ***."""
    if len(value) < 60:
        return value
    return value[:6] + "***REDACTED***" + value[-4:]


def sanitize_payload(payload: Any) -> Any:
    """
    Recursively walk a dict / list / string and redact credential-like values.

    This is called before logging any outgoing request payload so that API
    keys and secrets are never written in plain text.
    """
    if isinstance(payload, dict):
        return {k: sanitize_payload(v) for k, v in payload.items()}
    if isinstance(payload, list):
        return [sanitize_payload(item) for item in payload]
    if isinstance(payload, str) and _REDACT_PATTERN.fullmatch(payload):
        return _redact(payload)
    return payload


# ──────────────────────────────────────────────────────────────────────────────
# JSON formatter for file handler
# ──────────────────────────────────────────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    """
    Serialises every log record as a single-line JSON object, including:
      - timestamp  (ISO-8601 UTC)
      - level
      - logger name
      - message
      - extra fields injected via `logging.info("...", extra={...})`
      - exception info (if present)
    """

    _RESERVED: frozenset[str] = frozenset(
        {
            "name", "msg", "args", "levelname", "levelno", "pathname",
            "filename", "module", "exc_info", "exc_text", "stack_info",
            "lineno", "funcName", "created", "msecs", "relativeCreated",
            "thread", "threadName", "processName", "process", "message",
            "taskName",
        }
    )

    def format(self, record: logging.LogRecord) -> str:  # noqa: A003
        record.message = record.getMessage()

        log_object: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.message,
        }

        # Merge any extra= fields
        for key, value in record.__dict__.items():
            if key not in self._RESERVED and not key.startswith("_"):
                log_object[key] = value

        # Append exception traceback if present
        if record.exc_info:
            log_object["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_object, default=str, ensure_ascii=False)


# ──────────────────────────────────────────────────────────────────────────────
# Logger factory
# ──────────────────────────────────────────────────────────────────────────────

_configured: bool = False  # guard against duplicate handler registration


def _configure_root_logger() -> None:
    """
    Attach handlers to the root `trading_bot` logger exactly once.

    Handler 1 – RichHandler (stderr):
        Human-readable, colour-coded output for interactive sessions.
        Level: INFO  (reduces noise in the terminal)

    Handler 2 – RotatingFileHandler (`trading_bot.log`):
        JSON-structured, rotates at 10 MB, keeps 5 backups.
        Level: DEBUG (full verbosity for post-hoc analysis)
    """
    global _configured
    if _configured:
        return

    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.setLevel(LOG_LEVEL)

    # ── Console handler (Rich) ────────────────────────────────────────────────
    console = Console(stderr=True, highlight=False)
    rich_handler = RichHandler(
        console=console,
        show_time=True,
        show_path=False,
        rich_tracebacks=True,
        tracebacks_show_locals=False,
        log_time_format="[%H:%M:%S]",
        markup=True,
    )
    rich_handler.setLevel(logging.INFO)
    rich_handler.setFormatter(
        logging.Formatter(fmt="%(message)s", datefmt="[%H:%M:%S]")
    )
    root.addHandler(rich_handler)

    # ── File handler (JSON, rotating) ─────────────────────────────────────────
    file_handler = RotatingFileHandler(
        filename=str(LOG_FILE),
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(JsonFormatter())
    root.addHandler(file_handler)

    # Prevent propagation to Python's root logger (avoids duplicate output)
    root.propagate = False

    _configured = True


def get_logger(name: str) -> logging.Logger:
    """
    Return a child logger under the `trading_bot` namespace.

    Usage
    -----
    >>> from bot.logging_config import get_logger
    >>> logger = get_logger(__name__)
    >>> logger.info("Order placed", extra={"order_id": 123, "status": "NEW"})
    """
    _configure_root_logger()
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")


# ──────────────────────────────────────────────────────────────────────────────
# Convenience log helpers
# ──────────────────────────────────────────────────────────────────────────────

def log_request(logger: logging.Logger, method: str, endpoint: str, payload: Any) -> None:
    """Log an outgoing API request with sanitized payload."""
    logger.debug(
        "→ API REQUEST",
        extra={
            "http_method": method.upper(),
            "endpoint": endpoint,
            "payload": sanitize_payload(payload),
        },
    )


def log_response(
    logger: logging.Logger,
    status_code: int,
    response_body: Any,
    elapsed_ms: float | None = None,
) -> None:
    """Log an incoming API response."""
    logger.debug(
        "← API RESPONSE",
        extra={
            "status_code": status_code,
            "elapsed_ms": round(elapsed_ms, 2) if elapsed_ms is not None else None,
            "body": response_body,
        },
    )


def log_order_execution(
    logger: logging.Logger,
    order_id: int | str,
    symbol: str,
    side: str,
    order_type: str,
    status: str,
    executed_qty: str | float,
    avg_price: str | float,
) -> None:
    """Log confirmed order execution parameters at INFO level."""
    logger.info(
        f"✔ Order Executed — {symbol} {side} {order_type}",
        extra={
            "order_id": order_id,
            "symbol": symbol,
            "side": side,
            "type": order_type,
            "status": status,
            "executedQty": executed_qty,
            "avgPrice": avg_price,
        },
    )
