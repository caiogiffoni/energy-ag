import functools
import random
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from libraries.logger import get_logger
from utils.secrets_util import secret_or_env

logger = get_logger(__name__)


def retry_on_timeout(retries: int = 2, base_timeout: int = 60_000, timeout_multiplier: float = 2.0):
    """Retries on Playwright TimeoutError (and failed `expect` assertions, which raise
    AssertionError on timeout), passing an increasing `timeout` kwarg each attempt."""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(self, page, *args, **kwargs):
            timeout = base_timeout
            for attempt in range(retries + 1):
                logger.info("Attempt %d/%d with timeout %dms", attempt + 1, retries + 1, timeout)
                try:
                    return fn(self, page, *args, timeout=timeout, **kwargs)
                except (PlaywrightTimeoutError, AssertionError):
                    if attempt == retries:
                        raise
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    name = type(self).__name__.lower()
                    out = Path(secret_or_env("ROBOT_ARTIFACTS", "output"))
                    out.mkdir(parents=True, exist_ok=True)
                    retry_shot = out / f"{name}_timeout_attempt{attempt + 1}_{timestamp}.png"
                    page.screenshot(path=retry_shot, full_page=True)
                    timeout = int(timeout * timeout_multiplier)
                    logger.warning(
                        "Attempt %d/%d timed out - screenshot saved to %s - retrying with %dms",
                        attempt + 1,
                        retries + 1,
                        retry_shot,
                        timeout,
                    )

        return wrapper

    return decorator


def retry_with_backoff(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    exceptions: tuple[type[Exception], ...] = (Exception,),
):
    """Retries on specified exceptions with exponential backoff and full jitter.

    Args:
        max_retries: Number of retry attempts after the first failure.
        base_delay: Initial backoff delay in seconds.
        max_delay: Maximum backoff cap in seconds.
        exceptions: Tuple of exception classes that should trigger a retry.
    """

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            for attempt in range(max_retries + 1):
                try:
                    return fn(*args, **kwargs)
                except exceptions as e:
                    if attempt == max_retries:
                        raise
                    delay = min(base_delay * (2**attempt), max_delay)
                    sleep_time = random.uniform(0, delay)
                    logger.warning(
                        "%s attempt %d/%d failed: %s - retrying in %.2fs",
                        fn.__name__,
                        attempt + 1,
                        max_retries + 1,
                        e,
                        sleep_time,
                    )
                    time.sleep(sleep_time)

        return wrapper

    return decorator


class ScraperError(Exception):
    """A browser scraper failed. `screenshot` shows the page at the moment it failed."""

    def __init__(self, message: str, screenshot: Path):
        super().__init__(message)
        self.screenshot = screenshot


def screenshot_on_error(name: str):
    """Decorator for Playwright scraper methods with signature (self, page, ...).
    Takes a full-page screenshot into output/ on any unhandled exception and raises a
    ScraperError carrying its path, chained to the original exception.
    """

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(self, page, *args, **kwargs):
            try:
                return fn(self, page, *args, **kwargs)
            except Exception as e:
                out = Path(secret_or_env("ROBOT_ARTIFACTS", "output"))
                out.mkdir(parents=True, exist_ok=True)
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                error_shot = out / f"{name}_error_{timestamp}.png"
                page.screenshot(path=error_shot, full_page=True)
                logger.error("%s scraper failed - error screenshot saved to %s", name, error_shot)
                raise ScraperError(str(e), error_shot) from e

        return wrapper

    return decorator
