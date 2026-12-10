import json
import logging
import uuid
from datetime import datetime
from pathlib import Path

from . import backgrounds, db, formats, notify, render, uploadpost
from .config import ROOT
from .llm import Claude

log = logging.getLogger("tiktok_bot")


def caption_of(script: dict) -> str:
    tags = " ".join("#" + t.lstrip("#").replace(" ", "") for t in script["hashtags"][:4])
    credit = f" Videos: {', '.join(script['credits'])}" if script.get("credits") else ""
    return f"{script['caption']}{credit} {tags}".strip()


def collect(con) -> int:
    """Offene Uploads klären und Zahlen der letzten 30 Tage holen."""
    if not uploadpost.configured():
        return 0
    for row in con.execute("SELECT id, request_id FROM videos WHERE status = 'uploading'").fetchall():
        try:
            state = uploadpost.status(row["request_id"])
        except Exception as error:
            log.warning("Status für Video %s nicht abrufbar: %s", row["id"], error)
            continue
        if uploadpost.tiktok_result(state).get("success"):
            _mark_posted(con, row["id"])
        elif state.get("status") in ("completed", "failed", "not_found"):
            db.update(con, row["id"], status="failed", note=json.dumps(state)[:500])

    count = 0
    rows = con.execute(
        "SELECT id, request_id FROM videos WHERE status = 'posted' "
        "AND posted >= datetime('now', '-30 days')"
    ).fetchall()
    for row in rows:
        try:
            data = uploadpost.metrics(row["request_id"])
        except Exception as error:
            log.warning("Zahlen für Video %s nicht abrufbar: %s", row["id"], error)
            continue
        if data:
            db.update(con, row["id"], metrics=json.dumps(data))
            count += 1
    return count


def _mark_posted(con, video_id: int) -> None:
    db.update(con, video_id, status="posted",
              posted=con.execute("SELECT datetime('now')").fetchone()[0])


def publish(cfg: dict, con, video_id: int) -> None:
    row = db.get(con, video_id)
    if row is None or row["status"] != "review":
        raise SystemExit(f"Video {video_id} wartet nicht auf Freigabe.")
    if not uploadpost.configured():
        raise SystemExit("UPLOAD_POST_API_KEY und UPLOAD_POST_USER fehlen in .env")
    request_id = uuid.uuid4().hex
    # Vor dem Upload speichern: bricht er ab, wird nie ein zweites Mal gesendet
    db.update(con, video_id, status="uploading", request_id=request_id)
    uploadpost.upload(Path(row["path"]), caption_of(json.loads(row["script"])),
                      cfg["privacy_level"], request_id)
    result = uploadpost.wait(request_id)
    if result:
        _mark_posted(con, video_id)
        notify.send(f"Gepostet: {row['title']}")
    elif result is False:
        db.update(con, video_id, status="failed")
        notify.send(f"TikTok hat den Upload abgelehnt: {row['title']}")
    else:
        notify.send(f"Upload noch offen, wird beim nächsten Lauf geprüft: {row['title']}")


# erlaubte Dauer in Sekunden; "lang" liegt über einer Minute (Voraussetzung für Creator Rewards)
LIMITS = {"lang": (61, 95)}


def produce(cfg: dict, claude, script: dict, path: Path) -> list[str]:
    """Rendern und ansehen lassen. Fällt es durch, zweiter Versuch ohne fremdes Material."""
    seed = datetime.now().toordinal()
    music = sorted((ROOT / "assets" / "music").glob("*.mp3"))
    problems: list[str] = []
    for sources in (None, ["blender"]):
        clips, credits = backgrounds.pick_shots(len(script["segments"]), script.get("visuals", []),
                                                cfg, seed, sources)
        render.render(script["segments"], cfg["voice"], path, variant=seed, backgrounds=clips, speed=cfg.get("speed", 1.25), speaker=cfg.get("speaker"), beat=cfg.get("beat", True),
                      music=music[seed % len(music)] if music else None,
                      headline=script.get("headline") or script["title"],
                      cards=[v.get("card") for v in script.get("visuals", [])],
                      style=script.get("variant", {}).get("style", "hektisch"))
        script["credits"] = credits
        sheet = path.with_suffix(".jpg")
        render.contact_sheet(path, sheet, render.duration(path))
        check = claude.visual_check(sheet)
        if check["ok"]:
            return []
        problems = check["problems"]
        log.warning("Sichtprüfung: %s", "; ".join(problems))
    return problems


def run(cfg: dict, con, claude: Claude | None = None, force: bool = False) -> None:
    collect(con)
    if db.done_today(con) and not force:
        log.info("Für heute gibt es schon ein Video.")
        return
    claude = claude or Claude(cfg["model"], cfg.get("claude_bin", "claude"))
    name = formats.choose(con, list(cfg["formats"]), cfg["explore_share"])
    fmt = f"{name}: {cfg['formats'][name]}"
    variant = {key: formats.pick_variant(con, key, cfg.get(key, default), options, cfg["explore_share"])
               for key, default, options in (("length", "kurz", ("kurz", "lang")),
                                             ("style", "hektisch", ("hektisch", "ruhig")))}
    low, high = LIMITS.get(variant["length"], (cfg["min_seconds"], cfg["max_seconds"]))
    research = claude.research(cfg["topic"], cfg["language"], fmt, db.recent_titles(con))

    problems: list[str] = []
    for attempt in range(cfg["script_attempts"]):
        script = claude.script(research, cfg["language"], fmt, problems, variant["length"])
        if not script["segments"] or not script["sources"]:
            problems = ["Skript ohne Text oder ohne Quellen"]
            continue
        review = claude.review(script)
        script["variant"] = variant
        if not review["ok"]:
            problems = review["problems"]
            continue
        path = cfg["data_dir"] / "videos" / f"{datetime.now():%Y%m%d-%H%M%S}.mp4"
        flaws = produce(cfg, claude, script, path)
        seconds = render.duration(path)
        if not low <= seconds <= high:
            problems = [f"Video ist {seconds:.0f} s lang, erlaubt sind "
                        f"{low} bis {high} s"]
            continue
        video_id = db.add(con, "review", name, script, path, note="; ".join(flaws))
        if cfg["mode"] == "auto" and not flaws:
            publish(cfg, con, video_id)
        else:
            hint = f" Bildprüfung: {'; '.join(flaws)}" if flaws else ""
            notify.send(f"Video {video_id} wartet auf Freigabe: {script['title']} ({path}){hint}")
        return

    db.add(con, "rejected", name, script, None, note="; ".join(problems))
    notify.send(f"Heute kein Video, Prüfung nicht bestanden: {'; '.join(problems)}")
