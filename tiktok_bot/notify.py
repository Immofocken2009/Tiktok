import logging
import os

import requests

log = logging.getLogger("tiktok_bot")


def send(message: str) -> None:
    log.info(message)
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if url:
        try:
            requests.post(url, json={"content": message[:1900]}, timeout=15).raise_for_status()
        except requests.RequestException:
            log.warning("Discord-Meldung fehlgeschlagen")  # URL nicht loggen
