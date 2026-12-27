"""
OMEGA structured logging — one place for consistent, machine-friendly logs.
"""

import logging
import sys
from functools import lru_cache

from config import Config

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def _setup() -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(_FORMAT))
    root = logging.getLogger("omega")
    root.addHandler(handler)
    level = logging.getLevelName(Config.LOG_LEVEL.upper())
    if not isinstance(level, int):
        level = logging.WARNING
    root.setLevel(logging.DEBUG if Config.VERBOSITY == "debug" else max(logging.WARNING, level))
    root.propagate = False


_setup()


@lru_cache(maxsize=None)
def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"omega.{name}")


class EngineLog:
    """Structured helper for logging LLM round trips."""

    def __init__(self, logger: logging.Logger):
        self.logger = logger

    def request(self, model: str, temperature: float, messages: int, tokens_est: int) -> None:
        self.logger.debug(
            "request model=%s temperature=%s messages=%d est_tokens=%d",
            model, temperature, messages, tokens_est,
        )

    def response(self, model: str, success: bool, latency_ms: int, tokens_est: int) -> None:
        self.logger.info(
            "response model=%s success=%s latency_ms=%d est_tokens=%d",
            model, success, latency_ms, tokens_est,
        )

    def error(self, model: str, exc: Exception, latency_ms: int) -> None:
        self.logger.error("error model=%s type=%s latency_ms=%d detail=%s",
                          model, type(exc).__name__, latency_ms, exc)