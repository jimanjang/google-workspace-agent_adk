import logging
import os
from typing import Any

# Default logging configuration to keep output consistent across modules.
DEFAULT_LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
DEFAULT_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s - %(message)s"


def setup_logging() -> logging.Logger:
    """
    Initialize root logging once with a shared format/level.

    Subsequent calls become no-ops except for updating the level, allowing
    modules to import and call this without duplicating handlers.
    """
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(level=DEFAULT_LOG_LEVEL, format=DEFAULT_LOG_FORMAT)
    else:
        root_logger.setLevel(DEFAULT_LOG_LEVEL)
    return root_logger


def log_context(**kwargs: Any) -> str:
    """
    Render simple key=value context segments for logs while skipping falsy values.
    """
    parts = [f"{key}={value}" for key, value in kwargs.items() if value not in (None, "")]
    return " ".join(parts)
