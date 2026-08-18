import logging
from datetime import date

import pytest
import requests

from utils import secrets_util
from workflow.growatt import Growatt


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


@pytest.fixture(autouse=True)
def no_vault(monkeypatch):
    monkeypatch.setattr(secrets_util, "_load_vault_secret", lambda: None)


@pytest.fixture(autouse=True)
def growatt_env(monkeypatch):
    monkeypatch.setenv("GROWATT_URL", "https://example.invalid/api")
    monkeypatch.setenv("GROWATT_TOKEN", "tok123")
    monkeypatch.setenv("GROWATT_SN", "SN123")
    monkeypatch.setenv("GROWATT_TYPE", "inverter")


def test_get_production_parses_response_and_posts_expected_payload(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, data=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["data"] = data
        return FakeResponse({"data": {"datas": [{"eacToday": 10.567}]}})

    monkeypatch.setattr("workflow.growatt.requests.post", fake_post)

    result = Growatt().get_production()

    expected = round(10.567, 2)
    assert result == (expected, "", "", "")
    assert isinstance(result[0], float)

    assert captured["url"] == "https://example.invalid/api"
    assert captured["headers"]["token"] == "tok123"
    assert captured["data"]["deviceSn"] == "SN123"
    assert captured["data"]["deviceType"] == "inverter"
    assert captured["data"]["date"] == date.today().strftime("%Y-%m-%d")


def test_get_production_logs_url(monkeypatch, caplog):
    def fake_post(url, headers=None, data=None):
        return FakeResponse({"data": {"datas": [{"eacToday": 1.0}]}})

    monkeypatch.setattr("workflow.growatt.requests.post", fake_post)

    with caplog.at_level(logging.INFO):
        Growatt().get_production()

    assert "https://example.invalid/api" in caplog.text


def test_get_production_retries_on_failure_then_succeeds(monkeypatch, caplog):
    monkeypatch.setattr("libraries.decorators.time.sleep", lambda _s: None)
    monkeypatch.setattr("libraries.decorators.random.uniform", lambda _a, _b: 0.0)
    attempts = []

    def fake_post(url, headers=None, data=None):
        attempts.append(len(attempts))
        if len(attempts) < 3:
            raise requests.ConnectionError("transient")
        return FakeResponse({"data": {"datas": [{"eacToday": 7.89}]}})

    monkeypatch.setattr("workflow.growatt.requests.post", fake_post)

    with caplog.at_level(logging.WARNING):
        result = Growatt().get_production()

    assert result[0] == round(7.89, 2)
    assert len(attempts) == 3
    assert "transient" in caplog.text


def test_get_production_raises_after_exhausting_retries(monkeypatch):
    monkeypatch.setattr("libraries.decorators.time.sleep", lambda _s: None)
    monkeypatch.setattr("libraries.decorators.random.uniform", lambda _a, _b: 0.0)

    def fake_post(url, headers=None, data=None):
        raise requests.Timeout("persistent")

    monkeypatch.setattr("workflow.growatt.requests.post", fake_post)

    with pytest.raises(requests.Timeout, match="persistent"):
        Growatt().get_production()


def test_get_production_retries_on_http_error_then_succeeds(monkeypatch, caplog):
    monkeypatch.setattr("libraries.decorators.time.sleep", lambda _s: None)
    monkeypatch.setattr("libraries.decorators.random.uniform", lambda _a, _b: 0.0)
    attempts = []

    def fake_post(url, headers=None, data=None):
        attempts.append(len(attempts))
        if len(attempts) < 2:
            return FakeResponse({}, status_code=503)
        return FakeResponse({"data": {"datas": [{"eacToday": 5.55}]}})

    monkeypatch.setattr("workflow.growatt.requests.post", fake_post)

    with caplog.at_level(logging.WARNING):
        result = Growatt().get_production()

    assert result[0] == round(5.55, 2)
    assert len(attempts) == 2
