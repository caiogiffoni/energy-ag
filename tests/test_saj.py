import inspect
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from utils import secrets_util
from workflow.saj import Saj

LOGIN_PAGE = Path(__file__).parent / "fixtures" / "saj_login.html"


@pytest.fixture(autouse=True)
def saj_env(monkeypatch, tmp_path):
    monkeypatch.setattr(secrets_util, "_load_vault_secret", lambda: None)
    monkeypatch.setenv("SAJ_URL", LOGIN_PAGE.as_uri())
    monkeypatch.setenv("SAJ_LOGIN", "saj-user")
    monkeypatch.setenv("SAJ_PASSWORD", "saj-pass")
    monkeypatch.setenv("ROBOT_ARTIFACTS", str(tmp_path / "run" / "output"))


@pytest.fixture
def page():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser.new_page()
        browser.close()


def test_get_production_logs_in_on_page_with_unlabelled_inputs(page, tmp_path):
    # Skip the retry/screenshot decorators so a broken selector fails after one attempt, not three
    get_production = inspect.unwrap(Saj.get_production)

    production, _, shot, notes = get_production(Saj(), page, timeout=60_000)

    assert production == "123.4"
    assert shot == tmp_path / "run" / "output" / "saj_energy_data.png"
    assert shot.exists()
    assert "login skipped" not in notes
    assert "attempt 1/3" in notes
