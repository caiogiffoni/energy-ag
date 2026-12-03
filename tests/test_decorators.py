import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from libraries.decorators import (
    ScraperError,
    retry_on_timeout,
    retry_with_backoff,
    screenshot_on_error,
)


class FakePage:
    def __init__(self):
        self.screenshots = []

    def screenshot(self, path, full_page):
        self.screenshots.append(path)


def test_screenshot_on_error_saves_screenshot_and_reraises(monkeypatch, tmp_path):
    monkeypatch.setenv("ROBOT_ARTIFACTS", str(tmp_path))

    class Scraper:
        @screenshot_on_error("testscraper")
        def get_production(self, page):
            raise ValueError("boom")

    page = FakePage()

    with pytest.raises(ScraperError, match="boom"):
        Scraper().get_production(page)

    assert len(page.screenshots) == 1
    saved_path = page.screenshots[0]
    assert saved_path.parent == tmp_path
    assert saved_path.name.startswith("testscraper_error_")
    assert saved_path.suffix == ".png"


def test_screenshot_on_error_raises_scraper_error_with_screenshot_and_cause(monkeypatch, tmp_path):
    monkeypatch.setenv("ROBOT_ARTIFACTS", str(tmp_path))

    class Scraper:
        @screenshot_on_error("testscraper")
        def get_production(self, page):
            raise ValueError("boom")

    page = FakePage()

    with pytest.raises(ScraperError) as exc_info:
        Scraper().get_production(page)

    assert exc_info.value.screenshot == page.screenshots[0]
    assert isinstance(exc_info.value.__cause__, ValueError)


def test_retry_on_timeout_retries_then_succeeds(monkeypatch, tmp_path):
    monkeypatch.setenv("ROBOT_ARTIFACTS", str(tmp_path))
    calls = []

    class Scraper:
        @retry_on_timeout(retries=2, base_timeout=1000, timeout_multiplier=2.0)
        def get_production(self, page, timeout):
            calls.append(timeout)
            if len(calls) < 3:
                raise PlaywrightTimeoutError("timed out")
            return "success"

    page = FakePage()
    result = Scraper().get_production(page)

    assert result == "success"
    assert calls == [1000, 2000, 4000]
    assert len(page.screenshots) == 2  # only the two failed attempts screenshot


def test_retry_on_timeout_raises_after_exhausting_retries(monkeypatch, tmp_path):
    monkeypatch.setenv("ROBOT_ARTIFACTS", str(tmp_path))
    calls = []

    class Scraper:
        @retry_on_timeout(retries=2, base_timeout=1000, timeout_multiplier=2.0)
        def get_production(self, page, timeout):
            calls.append(timeout)
            raise PlaywrightTimeoutError("always times out")

    page = FakePage()

    with pytest.raises(PlaywrightTimeoutError):
        Scraper().get_production(page)

    assert calls == [1000, 2000, 4000]
    assert len(page.screenshots) == 2  # final attempt re-raises without screenshotting


def test_retry_on_timeout_retries_failed_expect_assertions(monkeypatch, tmp_path):
    monkeypatch.setenv("ROBOT_ARTIFACTS", str(tmp_path))
    calls = []

    class Scraper:
        @retry_on_timeout(retries=2, base_timeout=1000, timeout_multiplier=2.0)
        def get_production(self, page, timeout):
            calls.append(timeout)
            if len(calls) < 2:
                raise AssertionError("Locator expected to be visible")
            return "success"

    page = FakePage()

    assert Scraper().get_production(page) == "success"
    assert calls == [1000, 2000]


def test_retry_with_backoff_retries_then_succeeds(monkeypatch, caplog):
    monkeypatch.setattr("libraries.decorators.time.sleep", lambda _s: None)
    monkeypatch.setattr("libraries.decorators.random.uniform", lambda _a, _b: 0.5)
    calls = []

    @retry_with_backoff(max_retries=2, base_delay=1.0, max_delay=5.0, exceptions=(RuntimeError,))
    def flaky():
        calls.append(len(calls))
        if len(calls) < 3:
            raise RuntimeError("transient")
        return "ok"

    with caplog.at_level("WARNING"):
        result = flaky()

    assert result == "ok"
    assert calls == [0, 1, 2]
    assert "transient" in caplog.text
    assert "retrying" in caplog.text


def test_retry_with_backoff_raises_after_exhausting_retries(monkeypatch):
    monkeypatch.setattr("libraries.decorators.time.sleep", lambda _s: None)
    monkeypatch.setattr("libraries.decorators.random.uniform", lambda _a, _b: 0.0)
    calls = []

    @retry_with_backoff(max_retries=2, base_delay=1.0, max_delay=5.0, exceptions=(RuntimeError,))
    def always_fails():
        calls.append(len(calls))
        raise RuntimeError("persistent")

    with pytest.raises(RuntimeError, match="persistent"):
        always_fails()

    assert calls == [0, 1, 2]


def test_retry_with_backoff_does_not_retry_unconfigured_exception(monkeypatch):
    monkeypatch.setattr("libraries.decorators.time.sleep", lambda _s: None)

    @retry_with_backoff(max_retries=2, exceptions=(RuntimeError,))
    def raises_value_error():
        raise ValueError("not retried")

    with pytest.raises(ValueError, match="not retried"):
        raises_value_error()
