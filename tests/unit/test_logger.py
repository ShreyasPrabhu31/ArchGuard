"""Unit tests for ArchGuard's logging configuration."""

import logging

import pytest

from archguard.common.logger import (
    DEFAULT_LEVEL,
    PACKAGE_LOGGER_NAME,
    ColoredFormatter,
    get_logger,
    set_log_level,
)


@pytest.fixture(autouse=True)
def restore_default_level():
    yield
    set_log_level(DEFAULT_LEVEL)


class TestLogger:
    def test_set_log_level_controls_module_loggers(self):
        """Regression: module loggers used to pin their own INFO level, so
        set_log_level() (and therefore the CLI's -v flag) changed nothing."""
        module_logger = get_logger("archguard.some_module")

        set_log_level(logging.DEBUG)
        assert module_logger.getEffectiveLevel() == logging.DEBUG

        set_log_level(logging.ERROR)
        assert module_logger.getEffectiveLevel() == logging.ERROR

    def test_single_shared_handler(self):
        """Module loggers don't get their own handlers - one handler on the
        package logger, so output isn't duplicated."""
        module_logger = get_logger("archguard.another_module")
        get_logger("archguard.yet_another_module")  # must not add a second handler

        # pytest attaches its own capture handlers here too, so count only ours
        own_handlers = [
            h for h in logging.getLogger(PACKAGE_LOGGER_NAME).handlers
            if isinstance(h.formatter, ColoredFormatter)
        ]
        assert module_logger.handlers == []
        assert len(own_handlers) == 1

    def test_explicit_level_override_still_supported(self):
        module_logger = get_logger("archguard.overridden_module", level=logging.ERROR)
        set_log_level(logging.DEBUG)

        assert module_logger.getEffectiveLevel() == logging.ERROR

        module_logger.setLevel(logging.NOTSET)  # don't leak into other tests

    def test_library_default_level_is_info(self):
        assert logging.getLogger(PACKAGE_LOGGER_NAME).level == DEFAULT_LEVEL == logging.INFO
