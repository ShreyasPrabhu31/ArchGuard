"""Logging configuration for ArchGuard.

Every ArchGuard logger is a child of the "archguard" package logger, which
owns the single handler. Module loggers carry no level or handler of their
own, so set_log_level() on the package logger controls all of them at once.

Logs go to stderr, keeping stdout free for actual results - e.g. so the
CLI's output can be piped or redirected without log lines mixed in.
"""

import logging
import sys
from typing import Optional

PACKAGE_LOGGER_NAME = "archguard"
DEFAULT_LEVEL = logging.INFO

# Define color codes for terminal output
_COLORS = {
    "DEBUG": "\033[36m",      # Cyan
    "INFO": "\033[32m",       # Green
    "WARNING": "\033[33m",    # Yellow
    "ERROR": "\033[31m",      # Red
    "CRITICAL": "\033[35m",   # Magenta
    "RESET": "\033[0m",       # Reset
}


class ColoredFormatter(logging.Formatter):
    """Custom formatter with optional colors for terminal output."""

    def __init__(self, use_color: bool = True, fmt: Optional[str] = None):
        """Initialize ColoredFormatter.

        Args:
            use_color: Whether to use colored output
            fmt: Custom format string
        """
        self.use_color = use_color
        if fmt is None:
            fmt = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        super().__init__(fmt)

    def format(self, record: logging.LogRecord) -> str:
        """Format a log record.

        Args:
            record: The log record to format

        Returns:
            Formatted log message
        """
        if self.use_color and record.levelname in _COLORS:
            levelname_color = (
                f"{_COLORS[record.levelname]}{record.levelname}{_COLORS['RESET']}"
            )
            record.levelname = levelname_color

        return super().format(record)


def _configure_package_logger() -> logging.Logger:
    """Attach the one shared handler to the package logger (only once).

    propagate is off so an application that also configures the root
    logger doesn't print every ArchGuard message twice.
    """
    package_logger = logging.getLogger(PACKAGE_LOGGER_NAME)
    if not package_logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(ColoredFormatter(use_color=sys.stderr.isatty()))
        package_logger.addHandler(handler)
        package_logger.setLevel(DEFAULT_LEVEL)
        package_logger.propagate = False
    return package_logger


def get_logger(name: str, level: Optional[int] = None) -> logging.Logger:
    """Get a logger for an ArchGuard module.

    Args:
        name: Logger name (typically __name__, so it nests under "archguard")
        level: Optional per-logger level override. Leave unset so the
            logger follows set_log_level().

    Returns:
        Logger instance
    """
    _configure_package_logger()
    logger = logging.getLogger(name)
    if level is not None:
        logger.setLevel(level)
    return logger


def set_log_level(level: int) -> None:
    """Set log level for all ArchGuard loggers.

    Args:
        level: Logging level to set (e.g., logging.DEBUG, logging.WARNING)
    """
    _configure_package_logger().setLevel(level)
