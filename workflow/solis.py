import re
from pathlib import Path
from time import sleep

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from libraries.decorators import screenshot_on_error
from libraries.logger import get_logger
from utils.secrets_util import secret_or_env

logger = get_logger(__name__)


class Solis:
    def __init__(self):
        self.url = secret_or_env("SOLIS_URL")
        self.login = secret_or_env("SOLIS_LOGIN")
        self.password = secret_or_env("SOLIS_PASSWORD")
        self.station = secret_or_env("SOLIS_STATION")

    @screenshot_on_error("solis")
    def get_production(self, page) -> tuple[str, str, Path, str]:
        logger.info("Navigating to %s", self.url)
        page.goto(self.url, wait_until="domcontentloaded")

        logger.info("Logging in")
        username = page.get_by_role("textbox", name="Username/Email")
        username.wait_for(state="visible", timeout=60000)
        username.fill(self.login or "")
        page.get_by_role("textbox", name="Password").fill(self.password or "")
        page.locator(
            ".el-checkbox.el-checkbox--default.el-tooltip__trigger > .el-checkbox__input > .el-checkbox__inner"
        ).click()
        page.get_by_role("button", name="Login").click()

        logger.info("Waiting for dashboard")
        daily = page.locator("div").filter(has_text=re.compile(r"^Daily Yield$")).first
        expect(daily).to_be_visible(timeout=60000)
        notes = ""
        # check if pop up is live. remove this later
        # got_it = page.locator("button.el-button.el-button--default.el-button--small", has_text="Got it")
        # if got_it.is_visible():
        #     got_it.click()
        # else:
        #     notes += "No popup found\n"

        with page.expect_popup() as page1_info:
            page.locator("div").filter(has_text=re.compile(rf"^{re.escape(self.station)}$")).nth(
                1
            ).click()
        new_page = page1_info.value

        # Read the value directly instead of waiting on a chart (the old #echartsDay chart was
        # removed in Oct 2026): Operating Data pane first, KPI paragraph ("44.1kWh" above
        # "Daily Yield") as fallback.
        date_pane_value = (
            new_page.locator(".energy-analysis-item.date-pane")
            .filter(has_text=re.compile(r"Daily Yield"))
            .locator(".date-num span")
        )
        kpi_value = new_page.locator(
            "xpath=//p[normalize-space()='Daily Yield']/preceding-sibling::p[1]"
        )
        value_locator = date_pane_value.or_(kpi_value).first
        expect(value_locator).to_be_visible(timeout=60000)
        # Wait for the cloud value to finish loading (it may briefly show "--").
        expect(value_locator).not_to_have_text("--", timeout=30000)
        raw = value_locator.inner_text()
        match = re.search(r"[\d.,]+", raw)
        if not match:
            raise ValueError(f"Could not parse Solis daily yield from {raw!r}")
        solis_production = match.group()
        logger.info("Solis production: %s kWh", solis_production)

        out = Path(secret_or_env("ROBOT_ARTIFACTS", "output"))
        out.mkdir(parents=True, exist_ok=True)
        shot = out / "solis_energy_data.png"
        chart = new_page.locator(".station-echarts").filter(has_text=re.compile(r"Daily Yield"))
        try:
            chart.wait_for(state="visible", timeout=10000)
            sleep(5)
            chart.screenshot(path=shot, timeout=15000)
        except PlaywrightTimeoutError:
            new_page.screenshot(path=shot, full_page=True)
            logger.warning("Daily chart not available - saved full-page screenshot instead")
            notes += "Daily chart not available - full-page screenshot used\n"
        logger.info("Screenshot saved to %s", shot)

        return solis_production, solis_production, shot, notes


if __name__ == "__main__":
    import os

    from dotenv import load_dotenv
    from playwright.sync_api import sync_playwright

    load_dotenv()
    headless = os.environ.get("HEADLESS", "true").lower() != "false"
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page()
        solis = Solis()
        solis.get_production(page)
