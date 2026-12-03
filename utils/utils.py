import json
from collections.abc import Collection
from datetime import date
from pathlib import Path

import gspread

from libraries.decorators import retry_with_backoff
from libraries.logger import get_logger
from utils.email_util import send_email_with_image
from utils.secrets_util import secret_or_env

logger = get_logger(__name__)


def _get_gspread_client():
    creds_value = secret_or_env("GOOGLE_CREDENTIALS_JSON")
    if not creds_value:
        return None
    if creds_value.strip().startswith("{"):
        return gspread.service_account_from_dict(json.loads(creds_value))
    return gspread.service_account(filename=creds_value)


@retry_with_backoff(
    max_retries=3,
    base_delay=3.0,
    max_delay=30.0,
    exceptions=(gspread.exceptions.APIError,),
)
def post_to_sheets(weg, saj, solis, growatt):
    sheet_id = secret_or_env("GOOGLE_SHEET_ID")
    if not sheet_id:
        logger.info("GOOGLE_SHEET_ID not set - Sheets post skipped")
        return

    gc = _get_gspread_client()
    if gc is None:
        logger.info("GOOGLE_CREDENTIALS_JSON not set - Sheets post skipped")
        return

    ws = gc.open_by_key(sheet_id).sheet1
    today_str = date.today().strftime("%d/%m/%Y")

    all_rows = ws.get_all_values()
    data_rows = all_rows[1:]  # skip header

    if data_rows and data_rows[-1][0] == today_str:
        row_num = len(all_rows)  # overwrite last row
        logger.info("Today's row already exists - overwriting row %d", row_num)
    else:
        row_num = len(all_rows) + 1  # append new row
        logger.info("Appending new row %d for %s", row_num, today_str)

    # Write A:C (date, weg, formula) and G:I (saj, solis, growatt). D:F stay empty.
    formula = f"=G{row_num}+H{row_num}+I{row_num}"
    ws.update(
        f"A{row_num}:C{row_num}", [[today_str, weg, formula]], value_input_option="USER_ENTERED"
    )
    ws.update(f"G{row_num}:I{row_num}", [[saj, solis, growatt]])
    logger.info("Posted to Google Sheets row %d", row_num)


def _normalize_production(value: str | None) -> str:
    return "0" if value == "--" else value or "0"


INVERTER2_SOURCES = ("saj", "solis", "growatt")


def _subject(weg_production: str, inversor2: float, failed: Collection[str]) -> str:
    weg = "FAILED" if "weg" in failed else f"{weg_production} kWh"
    subject = f"Weg: {weg}, II: {inversor2} kWh"
    if any(name in failed for name in INVERTER2_SOURCES):
        subject += " (partial)"
    if failed:
        subject = f"⚠ {', '.join(name.upper() for name in failed)} failed - {subject}"
    return subject


def _notes_block(notes: dict[str, str]) -> str:
    active_notes = [(name, n.strip()) for name, n in notes.items() if n.strip()]
    if not active_notes:
        return ""
    return "\nDeveloper Notes:\n" + "\n".join(f"  {name}: {n}" for name, n in active_notes) + "\n"


ProductionInfo = tuple[str, str, Path | None, str]  # production, title, screenshot, notes


def _shown_production(name: str, production: str, failed: Collection[str]) -> str:
    if name in failed:
        return "FAILED"
    return production if name == "weg" else _normalize_production(production)


def _email_content(
    infos: dict[str, ProductionInfo], failed: Collection[str]
) -> tuple[str, str, list[Path]]:
    shown = {name: _shown_production(name, info[0], failed) for name, info in infos.items()}
    inversor2 = round(
        sum(float(shown[name]) for name in INVERTER2_SOURCES if name not in failed), 2
    )
    shots = [shot for name in ("weg", "saj", "solis") if (shot := infos[name][2])]
    body = (
        f"WEG production (kWh): {shown['weg']}\n"
        f"Saj production (kWh): {shown['saj']}\n"
        f"Solis production (kWh): {shown['solis']}\n"
        f"Growatt production (kWh): {shown['growatt']}\n"
        + "".join(f"Screenshot: {shot.name} (attached)\n" for shot in shots)
        + _notes_block({name: info[3] for name, info in infos.items()})
    )
    return _subject(infos["weg"][0], inversor2, failed), body, shots


def send_generated_energy_email(
    weg_info: ProductionInfo,
    saj_info: ProductionInfo,
    solis_info: ProductionInfo,
    growatt_info: ProductionInfo,
    failed: Collection[str] = (),
):
    """Email the day's production. Sources named in `failed` show as FAILED, are left out
    of the inverter II total, and attach their error screenshot when one was taken."""
    to_addr = secret_or_env("EMAIL_TO")
    logger.info("Sending emails to %s", to_addr)
    if not to_addr:
        logger.info("EMAIL_TO not set - email skipped")
        return
    smtp_user = secret_or_env("SMTP_USER")
    smtp_password = secret_or_env("SMTP_PASSWORD")
    if not smtp_user or not smtp_password:
        logger.info("SMTP_USER or SMTP_PASSWORD not set - email skipped")
        return
    infos = {"weg": weg_info, "saj": saj_info, "solis": solis_info, "growatt": growatt_info}
    subject, body, shots = _email_content(infos, failed)
    recipients = [addr.strip() for addr in to_addr.split(",") if addr.strip()]
    for recipient in recipients:
        logger.info("Sending email to %s", recipient)
        send_email_with_image(
            to_addr=recipient,
            subject=subject,
            body=body,
            image_path=shots,
            smtp_host=secret_or_env("SMTP_HOST"),
            smtp_port=int(secret_or_env("SMTP_PORT") or "587"),
            smtp_user=smtp_user,
            smtp_password=smtp_password,
            from_addr=secret_or_env("EMAIL_FROM") or smtp_user,
        )
        logger.info("Email sent to %s", recipient)


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    post_to_sheets(weg=555.99, saj=555, solis=555, growatt=555)
