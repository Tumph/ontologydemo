"""
Structured logging configuration.

Configures `structlog` for consistent JSON-formatted logs throughout the
application.  Call `configure_logging()` once at startup (in the lifespan
handler) before any log statements are emitted.

The configuration:
  - Uses structlog's standard processors (timestamp, log level, stack info)
  - Outputs JSON in production (LOG_LEVEL != "debug") for log aggregators
  - Outputs colorised, human-readable output in development (LOG_LEVEL == "debug")
"""

import logging
import sys

import structlog


def configure_logging(log_level: str = "info") -> None:
    """
    Configure structlog and the stdlib `logging` root logger.

    Parameters
    ----------
    log_level:
        One of "debug", "info", "warning", "error", "critical".
        Controls both the stdlib root logger level and the structlog
        renderer (pretty in debug, JSON otherwise).
    """
    level = getattr(logging, log_level.upper(), logging.INFO)
    is_debug = log_level.lower() == "debug"

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: structlog.types.Processor = (
        structlog.dev.ConsoleRenderer(colors=True)
        if is_debug
        else structlog.processors.JSONRenderer()
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(sys.stdout),
        cache_logger_on_first_use=True,
    )

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
    )
