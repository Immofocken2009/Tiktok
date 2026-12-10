"""Format-Auswahl: meistens das beste, manchmal etwas anderes."""
import json
import math
import random
from statistics import mean


def score(metrics: dict) -> float:
    views = metrics.get("views", 0)
    watched = metrics.get("full_video_watched_rate", 0.0)
    engaged = metrics.get("comments", 0) + metrics.get("shares", 0)
    return math.log1p(views) + 2 * watched + math.log1p(engaged)


def pick_variant(con, key: str, setting: str, options: tuple, explore_share: float, rng=random) -> str:
    """Länge und Schnittstil: fest eingestellt, oder bei "test" wie die Formate ausprobieren."""
    if setting != "test":
        return setting
    return choose(con, list(options), explore_share, rng, f"json_extract(script, '$.variant.{key}')")


def choose(con, formats: list[str], explore_share: float, rng=random, column: str = "format") -> str:
    # Nur die letzten 60 Tage, damit sich der Geschmack ändern darf
    rows = con.execute(
        f"SELECT {column} AS format, metrics FROM videos WHERE status = 'posted' AND metrics IS NOT NULL "
        "AND posted <= datetime('now', '-2 days') AND posted >= datetime('now', '-60 days')"
    ).fetchall()
    scores: dict[str, list[float]] = {f: [] for f in formats}
    for row in rows:
        if row["format"] in scores:
            scores[row["format"]].append(score(json.loads(row["metrics"])))

    used = {f: 0 for f in formats}
    for row in con.execute(f"SELECT {column} AS format FROM videos WHERE status IN ('posted','review','uploading')"):
        if row["format"] in used:
            used[row["format"]] += 1
    rarest = min(used.values())
    untested = [f for f in formats if used[f] == rarest]

    rated = {f: mean(s) for f, s in scores.items() if len(s) >= 2}
    if not rated:
        return rng.choice(untested)
    best = max(rated, key=rated.get)
    if rng.random() >= explore_share:
        return best
    others = [f for f in formats if f != best]
    return rng.choice([f for f in untested if f != best] or others or [best])
