import logging
import os
from typing import Optional

_DEFAULT_LEVEL = os.environ.get("AGENT_LOG_LEVEL", "INFO")


def get_logger(name: str, level: Optional[str] = None) -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        logger.addHandler(handler)
    logger.setLevel(level or _DEFAULT_LEVEL)
    return logger
