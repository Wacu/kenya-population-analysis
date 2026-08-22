"""Shared helpers: logging setup and small utilities."""
import logging


def get_logger(name, log_path):
    """Return a logger writing to both console and a validation log file.

    Args:
        name: logger name. Calling this twice with the same name returns the
            same logger rather than adding a second set of handlers.
        log_path: Path to the log file. Its folder is created if missing.

    Returns:
        A logging.Logger at INFO level, writing to the console and appending to
        the log file.
    """

    # Make sure the logs folder exists before the file handler opens a file in it.
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    # A notebook can call this twice with the same name. Without this check the
    # second call adds a second pair of handlers and every message prints twice.
    if logger.handlers:
        return logger

    # Same format for both destinations, so the console and the log file match.
    log_format = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Destination 1, the log file. Append mode keeps the history across runs.
    file_handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    file_handler.setFormatter(log_format)
    logger.addHandler(file_handler)

    # Destination 2, the console, so you can watch a long run as it goes.
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(log_format)
    logger.addHandler(console_handler)

    return logger


def human_size(n_bytes):
    """Turn a byte count into something readable, for example 1.6 MB.

    Args:
        n_bytes: size in bytes.

    Returns:
        String with one decimal place and a unit, for example "306.6 MB".
    """

    for unit in ["B", "KB", "MB", "GB"]:
        # Once the number is under 1024 we are in the right unit, so stop here.
        if n_bytes < 1024:
            return f"{n_bytes:.1f} {unit}"
        n_bytes = n_bytes / 1024

    return f"{n_bytes:.1f} TB"
