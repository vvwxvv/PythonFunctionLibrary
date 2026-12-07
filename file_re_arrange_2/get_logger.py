"""
fc_logger.py
------------
Minimal structured logger factory.
Import `get_logger` wherever you need a named logger with console + optional
file output.  All loggers share the same format so output is consistent
across the package.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

_FMT = logging.Formatter(
    "%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


def get_logger(
    name: str,
    level: int = logging.INFO,
    log_file: Optional[Path] = None,
) -> logging.Logger:
    """
    Return a logger with a stdout StreamHandler (and optional FileHandler).
    Calling this multiple times with the same *name* replaces existing handlers
    so the logger is always in the requested state.
    """
    logger = logging.getLogger(name)
    logger.handlers.clear()
    logger.propagate = False

    _add_handler(logger, logging.StreamHandler(sys.stdout))

    if log_file:
        _add_handler(logger, logging.FileHandler(log_file, encoding="utf-8"))

    logger.setLevel(level)
    return logger


def _add_handler(logger: logging.Logger, handler: logging.Handler) -> None:
    handler.setFormatter(_FMT)
    logger.addHandler(handler)