"""discord.log: one shared handler that appends, so no logger empties the file."""

from logging.handlers import RotatingFileHandler

from butterbot.core import logger as log


def test_every_logger_shares_one_appending_file_handler():
    first = log.setup_logger("LoggerTestA")
    second = log.setup_logger("LoggerTestB")
    files = [
        h
        for h in first.handlers + second.handlers
        if isinstance(h, RotatingFileHandler)
    ]
    assert len(files) == 2 and files[0] is files[1] is log.file_handler()
    assert files[0].mode == "a"
    assert files[0].maxBytes == log.LOG_MAX_BYTES
    assert files[0].backupCount == log.LOG_BACKUPS
