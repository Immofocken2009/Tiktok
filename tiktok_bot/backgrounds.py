"""Bildquellen: eigene Clips, Pexels-Stockvideos, vorgerenderte Blender-Szenen."""
import hashlib
import json
import logging
import os
import random
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import cv2
import requests

from .config import ROOT

log = logging.getLogger("tiktok_bot")
DEFAULT_SOURCES = ["clips", "pexels", "pixabay", "nasa", "blender"]
SCENES = ("tunnel", "cubes", "network", "waves")
COLORS = {"gold": "1,0.55,0.03", "tuerkis": "0.03,0.75,0.6", "blau": "0.05,0.3,1",
          "pink": "1,0.06,0.35"}
MAX_BYTES = 200 * 1024 * 1024
SPACE_WORDS = {"space", "moon", "mars", "planet", "planets", "rocket", "astronaut", "satellite",
               "galaxy", "stars", "sun", "nasa", "apollo", "orbit", "earth", "telescope"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv"}


def library_dir(cfg: dict) -> Path:
    return cfg["data_dir"] / "backgrounds"


def bloom(image):
    """Leuchtkanten: nur helle Stellen weichzeichnen und addieren."""
    small = cv2.resize(image, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(cv2.subtract(small, (90, 90, 90, 0)), (0, 0), 5)
    return cv2.add(image, cv2.resize(small, (image.shape[1], image.shape[0])))


def build_library(cfg: dict, only_scene: str | None = None) -> None:
    """Dauert auf der CPU lange, ist aber nur einmal nötig."""
    blender = cfg.get("blender_bin", "blender")
    script = Path(__file__).with_name("blender_scene.py")
    target = library_dir(cfg)
    target.mkdir(parents=True, exist_ok=True)
    for number, scene in enumerate(SCENES):
        if only_scene and scene != only_scene:
            continue
        for color_name, color in COLORS.items():
            out = target / f"{scene}-{color_name}.mp4"
            if out.exists():
                continue
            log.info("Rendere %s ...", out.name)
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run(
                    [blender, "-b", "--factory-startup", "--python-exit-code", "1",
                     "-P", str(script), "--", "--scene", scene, "--color", color,
                     "--seed", str(number + 1), "--out", tmp,
                     "--samples", str(cfg.get("blender_samples", 12))],
                    check=True, stdout=subprocess.DEVNULL,
                )
                for png in Path(tmp).glob("*.png"):
                    cv2.imwrite(str(png), bloom(cv2.imread(str(png))))
                part = out.with_suffix(".part.mp4")  # halbe Dateien nie als fertig zählen
                subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-framerate", "30", "-i", f"{tmp}/%04d.png",
                     "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", str(part)], check=True)
                part.rename(out)


def own_clip(query: str, rng: random.Random) -> Path | None:
    """Eigene Datei, deren Name ein Suchwort enthält, z. B. 'smartphone-chip.mp4'."""
    words = [w for w in query.lower().split() if len(w) > 2]
    hits = [p for p in (ROOT / "assets" / "clips").iterdir()
            if p.suffix.lower() in VIDEO_SUFFIXES and any(w in p.stem.lower() for w in words)]
    return rng.choice(sorted(hits)) if hits else None


def download(url: str, path: Path, params: dict | None = None) -> bool:
    """Lädt in den Zwischenspeicher; zu große Dateien werden verworfen."""
    if path.exists():
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    size = 0
    with requests.get(url, params=params, stream=True, timeout=120) as response:
        response.raise_for_status()
        with part.open("wb") as handle:
            for block in response.iter_content(1 << 20):
                size += len(block)
                if size > MAX_BYTES:
                    part.unlink()
                    return False
                handle.write(block)
    part.rename(path)
    return True


def pexels(query: str, cfg: dict, rng: random.Random) -> tuple[Path, str] | None:
    key = os.environ.get("PEXELS_API_KEY")
    if not key or not query:
        return None
    try:
        response = requests.get("https://api.pexels.com/v1/videos/search",
                                headers={"Authorization": key}, timeout=30,
                                params={"query": query, "orientation": "portrait", "per_page": 8})
        response.raise_for_status()
        videos = response.json().get("videos", [])
        rng.shuffle(videos)
        for video in videos:
            files = [f for f in video.get("video_files", [])
                     if f.get("file_type") == "video/mp4" and 1280 <= (f.get("height") or 0) <= 2560]
            if not files:
                continue
            best = min(files, key=lambda f: abs(f["height"] - 1920))
            path = cfg["data_dir"] / "cache" / f"pexels-{int(video['id'])}.mp4"
            if download(best["link"], path):
                name = video.get("user", {}).get("name", "")
                return path, f"{name} (Pexels)" if name else "Pexels"
    except (requests.RequestException, ValueError, KeyError) as error:
        log.warning("Pexels nicht nutzbar: %s", type(error).__name__)
    return None


def pixabay(query: str, cfg: dict, rng: random.Random) -> tuple[Path, str] | None:
    key = os.environ.get("PIXABAY_API_KEY")
    if not key or not query:
        return None
    query = query[:100]
    cached = cfg["data_dir"] / "cache" / f"pixabay-{hashlib.sha256(query.encode()).hexdigest()[:16]}.json"
    try:
        # Pixabay verlangt, Suchergebnisse 24 Stunden zwischenzuspeichern
        if cached.exists() and time.time() - cached.stat().st_mtime < 86400:
            hits = json.loads(cached.read_text())
        else:
            response = requests.get("https://pixabay.com/api/videos/", timeout=30,
                                    params={"key": key, "q": query, "per_page": 20,
                                            "safesearch": "true"})
            response.raise_for_status()
            hits = response.json().get("hits", [])
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(hits))
        rng.shuffle(hits)
        for hit in hits:
            files = [f for f in hit.get("videos", {}).values()
                     if f.get("url") and 720 <= (f.get("height") or 0) <= 2560]
            if not files:
                continue
            best = min(files, key=lambda f: abs(f["height"] - 1920))
            path = cfg["data_dir"] / "cache" / f"pixabay-{int(hit['id'])}.mp4"
            if download(best["url"], path):
                name = hit.get("user", "")
                return path, f"{name} (Pixabay)" if name else "Pixabay"
    except (requests.RequestException, ValueError, KeyError) as error:
        # nur den Typ loggen: die Fehlermeldung enthält die Adresse samt Key
        log.warning("Pixabay nicht nutzbar: %s", type(error).__name__)
    return None


def nasa(query: str, cfg: dict, rng: random.Random) -> tuple[Path, str] | None:
    """NASA-Archiv, ohne Key; nur für Weltraumthemen."""
    if not SPACE_WORDS & set(query.lower().split()):
        return None
    try:
        response = requests.get("https://images-api.nasa.gov/search", timeout=30,
                                params={"q": query, "media_type": "video", "page_size": 20})
        response.raise_for_status()
        items = response.json()["collection"]["items"]
        rng.shuffle(items)
        for item in items[:6]:
            data = item["data"][0]
            text = f"{data.get('description', '')} {data.get('secondary_creator', '')}".lower()
            if data.get("copyright") or "©" in text or "copyright" in text:
                continue  # Material von Dritten
            nasa_id = data["nasa_id"]
            manifest = requests.get(f"https://images-api.nasa.gov/asset/{quote(nasa_id)}", timeout=30)
            manifest.raise_for_status()
            links = [x["href"] for x in manifest.json()["collection"]["items"]]
            for suffix in ("~medium.mp4", "~large.mp4", "~mobile.mp4"):
                link = next((x for x in links if x.endswith(suffix)), None)
                if not link:
                    continue
                url = link.replace("http://", "https://").replace(" ", "%20")
                name = hashlib.sha256(nasa_id.encode()).hexdigest()[:16]
                if download(url, cfg["data_dir"] / "cache" / f"nasa-{name}.mp4"):
                    return cfg["data_dir"] / "cache" / f"nasa-{name}.mp4", "NASA"
    except (requests.RequestException, ValueError, KeyError, IndexError) as error:
        log.warning("NASA nicht nutzbar: %s", type(error).__name__)
    return None


STOCK = {"pexels": pexels, "pixabay": pixabay, "nasa": nasa}


def blender_loop(scene: str, cfg: dict, rng: random.Random) -> Path | None:
    library = library_dir(cfg)
    all_loops = sorted(p for p in library.glob("*.mp4") if not p.name.endswith(".part.mp4"))
    matching = [p for p in all_loops if p.name.startswith(f"{scene}-")]
    return rng.choice(matching or all_loops) if all_loops else None


def pick(segments: int, visuals: list[dict], cfg: dict, seed: int,
         sources: list[str] | None = None) -> tuple[list[Path | None], list[str]]:
    """Je Satz die erste verfügbare Quelle; None = animierter 2D-Hintergrund."""
    rng = random.Random(seed)
    sources = cfg.get("visuals", DEFAULT_SOURCES) if sources is None else sources
    paths, credits = [], []
    for i in range(segments):
        visual = visuals[i] if i < len(visuals) else {}
        found = None
        for source in sources:
            if source == "clips":
                found = own_clip(visual.get("query", ""), rng)
            elif source in STOCK:
                result = STOCK[source](visual.get("query", ""), cfg, rng)
                if result:
                    found, author = result
                    if author and author not in credits:
                        credits.append(author)
            elif source == "blender":
                found = blender_loop(visual.get("scene", ""), cfg, rng)
            if found:
                break
        paths.append(found)
    return paths, credits


def pick_shots(segments: int, visuals: list[dict], cfg: dict, seed: int,
               sources: list[str] | None = None, takes: int = 3) -> tuple[list[list[Path]], list[str]]:
    """Je Satz bis zu `takes` verschiedene Clips, zwischen denen geschnitten wird."""
    found: list[list[Path]] = [[] for _ in range(segments)]
    credits: list[str] = []
    order = cfg.get("visuals", DEFAULT_SOURCES) if sources is None else sources
    stock = [x for x in order if x in STOCK]
    for take in range(takes):
        # je Durchgang beginnt eine andere Stock-Quelle, damit sich die Bilder mischen
        turn = iter(stock[take % len(stock):] + stock[:take % len(stock)] if stock else [])
        rotated = [next(turn) if x in STOCK else x for x in order]
        paths, authors = pick(segments, visuals, cfg, seed + 101 * take, rotated)
        for items, path in zip(found, paths):
            if path and path not in items:
                items.append(path)
        credits += [a for a in authors if a not in credits]
    return found, credits
