"""Upload-Post-API: https://docs.upload-post.com"""
import os
import time
from pathlib import Path

import requests

BASE = "https://api.upload-post.com/api"


def _headers() -> dict:
    return {"Authorization": f"Apikey {os.environ['UPLOAD_POST_API_KEY']}"}


def configured() -> bool:
    return bool(os.environ.get("UPLOAD_POST_API_KEY") and os.environ.get("UPLOAD_POST_USER"))


def upload(path: Path, caption: str, privacy: str, request_id: str) -> None:
    """Startet den Upload. Wird bei Fehlern bewusst NICHT wiederholt (Doppelpost-Gefahr)."""
    data = {
        "user": os.environ["UPLOAD_POST_USER"],
        "platform[]": "tiktok",
        "title": caption,
        "privacy_level": privacy,
        "post_mode": "DIRECT_POST",
        "is_aigc": "true",  # KI-Skript und synthetische Stimme: kennzeichnen
        "async_upload": "true",
        "request_id": request_id,
    }
    with path.open("rb") as video:
        response = requests.post(
            f"{BASE}/upload", headers={**_headers(), "Idempotency-Key": request_id},
            data=data, files={"video": (path.name, video, "video/mp4")}, timeout=300,
        )
    response.raise_for_status()
    body = response.json()
    if not body.get("success", True):
        raise RuntimeError(f"Upload abgelehnt: {body}")


def tiktok_result(status: dict) -> dict:
    return next((r for r in status.get("results") or [] if r.get("platform") == "tiktok"), {})


def status(request_id: str) -> dict:
    response = requests.get(f"{BASE}/uploadposts/status", headers=_headers(),
                            params={"request_id": request_id}, timeout=30)
    response.raise_for_status()
    return response.json()


def wait(request_id: str, minutes: int = 10) -> bool | None:
    """True = veröffentlicht, False = fehlgeschlagen, None = noch offen."""
    end = time.monotonic() + minutes * 60
    while time.monotonic() < end:
        try:
            state = status(request_id)
        except requests.RequestException:
            state = {}
        if state.get("status") in ("completed", "failed"):
            return state["status"] == "completed" and bool(tiktok_result(state).get("success"))
        time.sleep(10)
    return None


def metrics(request_id: str) -> dict | None:
    response = requests.get(f"{BASE}/uploadposts/post-analytics/{request_id}",
                            headers=_headers(), params={"platform": "tiktok"}, timeout=30)
    response.raise_for_status()
    return response.json().get("platforms", {}).get("tiktok", {}).get("post_metrics")
