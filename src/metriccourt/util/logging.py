"""Logging helpers for MetricCourt CLI/orchestration glue."""

from __future__ import annotations

import logging
import sys

_DEFAULT_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configure_logging(level: int | str = logging.INFO) -> None:
    """Configure process logging once.

    Side-effect safe: if another layer or a test harness already configured
    handlers, only the root level is adjusted.
    """
    if isinstance(level, str):
        resolved = logging.getLevelName(level.upper())
        level_value = resolved if isinstance(resolved, int) else logging.INFO
    else:
        level_value = level

    root = logging.getLogger()
    if root.handlers:
        root.setLevel(level_value)
        return

    logging.basicConfig(level=level_value, format=_DEFAULT_FORMAT, stream=sys.stderr)


def get_logger(name: str | None = None) -> logging.Logger:
    """Return a MetricCourt logger."""
    return logging.getLogger(name or "metriccourt")
