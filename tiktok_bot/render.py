"""9:16-Video: schnelle Stimme, harte Schnitte, Zoom, Wackler, aufploppende Untertitel, Soundeffekte."""
import math
import subprocess
import sys
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
TEXT_W, CX, CY = 860, 510, 820  # rechts und unten liegt die TikTok-Bedienung
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
# Hintergrund oben, unten, Akzent (RGB)
PALETTES = [
    ((16, 24, 40), (40, 20, 80), (255, 212, 59)),
    ((6, 40, 42), (10, 14, 32), (94, 234, 212)),
    ((50, 12, 36), (14, 10, 30), (252, 165, 165)),
    ((8, 30, 70), (4, 8, 20), (125, 211, 252)),
]
STYLES = ("network", "grid", "bubbles")
SHOT_SECONDS = 1.3  # so oft wird mindestens geschnitten
RATE = 22050        # Abtastrate der Soundeffekte


def chunks(text: str, size: int = 3) -> list[str]:
    words = text.split()
    out = [words[i:i + size] for i in range(0, len(words), size)]
    if len(out) > 1 and len(out[-1]) == 1:  # kein einzelnes Wort am Ende
        last = out.pop()
        out[-1] += last
    return [" ".join(c) for c in out]


@lru_cache(maxsize=256)
def caption(text: str, active: int, size: int, accent: tuple) -> np.ndarray:
    """RGBA-Bild eines Untertitels; das Wort `active` steckt in einem farbigen Kasten."""
    words = text.split()
    while True:  # Schrift verkleinern, bis auch das längste Wort passt
        font = ImageFont.truetype(FONT, size)
        if size <= 40 or max(font.getlength(w) for w in words) <= TEXT_W - 40:
            break
        size -= 6
    space = font.getlength(" ")
    lines, line, width = [], [], 0.0
    for i, word in enumerate(words):
        length = font.getlength(word)
        if line and width + space + length > TEXT_W - 40:
            lines.append((line, width))
            line, width = [], 0.0
        width += length + (space if line else 0)
        line.append((i, word, length))
    lines.append((line, width))

    step = int(size * 1.4)
    img = Image.new("RGBA", (TEXT_W + 40, step * len(lines) + 40))
    draw = ImageDraw.Draw(img)
    y = 20
    for line, width in lines:
        x = (img.width - width) / 2
        for i, word, length in line:
            if i == active:
                draw.rounded_rectangle((x - 16, y - 4, x + length + 16, y + size * 1.25),
                                       22, fill=(*accent, 255))
                draw.text((x, y), word, font=font, fill=(10, 10, 20, 255))
            else:
                draw.text((x, y), word, font=font, fill="white", stroke_width=6,
                          stroke_fill="black")
            x += length + space
        y += step
    return np.array(img)


def paste(frame: np.ndarray, sprite: np.ndarray, scale: float, cy: int) -> None:
    if scale != 1:
        sprite = cv2.resize(sprite, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    h, w = sprite.shape[:2]
    x, y = CX - w // 2, cy - h // 2
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    part = sprite[y0 - y:y1 - y, x0 - x:x1 - x]
    alpha = part[..., 3:].astype(np.uint16)
    area = frame[y0:y1, x0:x1]
    area[:] = ((part[..., :3] * alpha + area * (255 - alpha)) // 255).astype(np.uint8)


def gradient(top: tuple, bottom: tuple) -> np.ndarray:
    t = np.linspace(0, 1, H)[:, None]
    column = (np.array(top) * (1 - t) + np.array(bottom) * t).astype(np.uint8)
    return np.repeat(column[:, None, :], W, axis=1)


class Background:
    def __init__(self, palette: tuple, seed: int):
        top, bottom, self.accent = palette
        self.base = gradient(top, bottom)
        rng = np.random.default_rng(seed)
        self.pos = rng.uniform((0, 0), (W, H), (38, 2))
        self.speed = rng.uniform(-45, 45, (38, 2))
        self.radius = rng.uniform(8, 60, 38)
        # Linienfarbe: Akzent, zum Hintergrund hin abgedunkelt
        self.dim = tuple(int(a * 0.35 + b * 0.65) for a, b in zip(self.accent, top))

    def draw(self, style: str, t: float) -> np.ndarray:
        frame = self.base.copy()
        pts = ((self.pos + self.speed * t) % (W, H)).astype(int)
        if style == "network":
            diff = pts[:, None, :] - pts[None, :, :]
            near = np.argwhere(np.triu((diff ** 2).sum(-1) < 300 ** 2, 1))
            for i, j in near:
                cv2.line(frame, tuple(pts[i].tolist()), tuple(pts[j].tolist()), self.dim, 2, cv2.LINE_AA)
            for p in pts:
                cv2.circle(frame, tuple(p.tolist()), 7, self.dim, -1, cv2.LINE_AA)
        elif style == "grid":  # perspektivisches Raster, das auf einen zukommt
            horizon = 1250
            for x in range(-2160, 3241, 270):
                cv2.line(frame, (W // 2, horizon), (x, H), self.dim, 2, cv2.LINE_AA)
            for k in range(10):
                depth = ((k + t * 1.5) % 10) / 10
                y = int(horizon + (H - horizon) * depth ** 2)
                cv2.line(frame, (0, y), (W, y), self.dim, 2, cv2.LINE_AA)
            for p, r in zip(pts, self.radius):
                if p[1] < horizon:
                    cv2.circle(frame, tuple(p.tolist()), int(r / 12) + 1, self.dim, -1, cv2.LINE_AA)
        else:
            for p, r in zip(pts, self.radius):
                cv2.circle(frame, tuple(p.tolist()), int(r * 1.6), self.dim, 4, cv2.LINE_AA)
        return frame


class VideoBackground:
    """Spielt eine Videodatei in Schleife, auf 9:16 zugeschnitten und abgedunkelt."""

    def __init__(self, path: Path):
        self.path = str(path)
        self.capture = cv2.VideoCapture(self.path)
        self.fps = self.capture.get(cv2.CAP_PROP_FPS) or 30
        self.position = -1
        self.image = None

    def draw(self, t: float) -> np.ndarray:
        target = int(t * self.fps)
        while self.position < target:
            ok, raw = self.capture.read()
            if not ok:  # Ende erreicht: von vorn
                self.capture.release()
                self.capture = cv2.VideoCapture(self.path)
                ok, raw = self.capture.read()
                if not ok:
                    raise RuntimeError(f"Video nicht lesbar: {self.path}")
            self.position += 1
            if self.position == target or self.image is None:
                scale = max(W / raw.shape[1], H / raw.shape[0])
                big = cv2.resize(raw, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                y, x = (big.shape[0] - H) // 2, (big.shape[1] - W) // 2
                crop = cv2.convertScaleAbs(big[y:y + H, x:x + W], alpha=0.65)
                self.image = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        return self.image.copy()


def ease_back(t: float) -> float:
    """0 → 1 mit leichtem Überschwingen."""
    t = min(max(t, 0.0), 1.0) - 1
    return 1 + t * t * (2.7 * t + 1.7)


def timeline(segments: list[str], durations: list[float]) -> list[tuple]:
    """(Start, Segment-Nr., Untertitel, Nr. des Worts); Zeiten anteilig nach Wortlänge."""
    out, start = [], 0.0
    for i, (segment, seconds) in enumerate(zip(segments, durations)):
        weights = sum(len(w) + 1 for w in segment.split())
        t = start
        for part in chunks(segment, 2):
            for n, word in enumerate(part.split()):
                out.append((t, i, part, n))
                t += seconds * (len(word) + 1) / weights
        start += seconds
    return out


def trim(path: Path, keep: float = 0.04) -> float:
    """Stille am Anfang und Ende abschneiden, damit die Sätze direkt aufeinander folgen."""
    with wave.open(str(path)) as wav:
        params = wav.getparams()
        data = np.frombuffer(wav.readframes(params.nframes), np.int16)
    loud = np.flatnonzero(np.abs(data.astype(np.int32)) > 400)
    if len(loud):
        pad = int(keep * params.framerate)
        data = data[max(loud[0] - pad, 0):loud[-1] + pad]
        with wave.open(str(path), "wb") as wav:
            wav.setparams(params)
            wav.writeframes(data.tobytes())
    return len(data) / params.framerate


def speak(text: str, voice: Path, out: Path, speed: float = 1.25,
          speaker: int | None = None) -> float:
    subprocess.run([sys.executable, "-m", "piper", "-m", str(voice), "-f", str(out),
                    "--length-scale", f"{1 / speed:.3f}", "--sentence-silence", "0.05",
                    *([] if speaker is None else ["--speaker", str(speaker)])],
                   input=text, text=True, check=True, capture_output=True)
    return trim(out)


def shot_list(durations: list[float], words: list[tuple]) -> list[tuple]:
    """(Start, Segment-Nr., Einstellung im Segment); Schnitte liegen auf Wortanfängen."""
    shots = []
    for start, seg, _, _ in words:
        if not shots or seg != shots[-1][1]:
            shots.append((start, seg, 0))
        elif start - shots[-1][0] >= SHOT_SECONDS:
            if sum(durations[:seg + 1]) - start > 0.5:  # keine Mini-Einstellung am Satzende
                shots.append((start, seg, shots[-1][2] + 1))
    return shots


def sound_effects(cuts: list[tuple], total: float, out: Path) -> None:
    """Selbst erzeugte Effekte: Wusch bei jedem Schnitt, Bass-Schlag bei jedem neuen Satz."""
    track = np.zeros(int(total * RATE) + RATE, np.float32)
    rng = np.random.default_rng(0)
    n = int(0.22 * RATE)
    noise = np.diff(rng.uniform(-1, 1, n + 1))
    whoosh = (noise * np.sin(np.linspace(0, np.pi, n)) ** 3 * 0.16).astype(np.float32)
    x = np.arange(int(0.25 * RATE)) / RATE
    boom = (np.sin(2 * np.pi * (90 * x - 90 * x ** 2)) * np.exp(-x * 14) * 0.4).astype(np.float32)
    for start, _, number in cuts:
        at = int(start * RATE)
        lead = max(at - n // 2, 0)
        track[lead:lead + n] += whoosh
        if number == 0:
            track[at:at + len(boom)] += boom
    with wave.open(str(out), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes((np.clip(track[:int(total * RATE)], -1, 1) * 32767).astype(np.int16).tobytes())


def move(frame: np.ndarray, since: float, shot: int, t: float) -> np.ndarray:
    """Kamera: Zoom-Schlag beim Schnitt, Weiterfahren, Wackeln, jede Einstellung anders."""
    punch = max(0.0, 1 - since / 0.25) ** 2
    base = (1.08, 1.30, 1.16, 1.42)[shot % 4]
    zoom = base + 0.30 * punch + 0.07 * since * (1 if shot % 2 == 0 else -0.4)
    shake = 34 * punch + 4
    angle = (1.8 if shot % 2 else -1.8) * punch + 0.5 * math.sin(t * 5)
    matrix = cv2.getRotationMatrix2D((W / 2, H / 2), angle, max(zoom, 1.08))
    matrix[0, 2] += shake * math.sin(t * 47)
    matrix[1, 2] += shake * math.cos(t * 39)
    return cv2.warpAffine(frame, matrix, (W, H), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_REFLECT)


def glitch(frame: np.ndarray, amount: int) -> None:
    """Farbkanäle gegeneinander verschieben (kurz beim Satzwechsel)."""
    if amount > 0:
        frame[..., 0] = np.roll(frame[..., 0], amount, axis=1)
        frame[..., 2] = np.roll(frame[..., 2], -amount, axis=1)


def speed_lines(frame: np.ndarray, since: float, seed: int, color: tuple) -> None:
    if since >= 0.2:
        return
    rng = np.random.default_rng(seed)
    for angle in rng.uniform(0, 2 * math.pi, 28):
        inner = 520 + since * 2500 + rng.uniform(0, 200)
        points = [(int(W / 2 + math.cos(angle) * r), int(CY + math.sin(angle) * r))
                  for r in (inner, inner + 420)]
        cv2.line(frame, points[0], points[1], color, 5, cv2.LINE_AA)


def tilt(sprite: np.ndarray, angle: float) -> np.ndarray:
    h, w = sprite.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    return cv2.warpAffine(sprite, matrix, (w, h), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))


def audio_args(music: Path | None) -> list[str]:
    """Stimme (1) + Effekte (2) + Musik (3, falls vorhanden), auf Social-Media-Lautheit."""
    inputs, mix, count = [], "[1:a][2:a]", 2
    if music:
        inputs = ["-stream_loop", "-1", "-i", str(music)]
        mix, count = "[3:a]volume=0.12[m];[1:a][2:a][m]", 3
    return [*inputs, "-filter_complex",
            f"{mix}amix=inputs={count}:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]",
            "-map", "0:v", "-map", "[a]"]


def render(segments: list[str], voice: Path, out: Path, variant: int = 0,
           backgrounds: list | None = None, music: Path | None = None,
           speed: float = 1.25, speaker: int | None = None) -> None:
    """backgrounds: je Satz eine Datei, eine Liste von Dateien (wird durchgeschnitten) oder None."""
    if not voice.exists():
        raise FileNotFoundError(f"Stimme fehlt: {voice} (siehe README)")
    out.parent.mkdir(parents=True, exist_ok=True)
    palette = PALETTES[variant % len(PALETTES)]
    accent = palette[2]
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        durations = []
        for i, segment in enumerate(segments):
            durations.append(speak(segment, voice, tmp / f"a{i}.wav", speed, speaker))
        (tmp / "audio.txt").write_text(
            "\n".join(f"file '{tmp / f'a{i}.wav'}'" for i in range(len(segments))))
        total = sum(durations)
        words = timeline(segments, durations)
        background = Background(palette, variant)
        sources = [item if isinstance(item, list) else [item] if item else []
                   for item in (backgrounds or [None] * len(segments))]
        videos = {p: VideoBackground(p) for items in sources for p in items}
        shots = shot_list(durations, words)
        sound_effects(shots, total, tmp / "fx.wav")

        encoder = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
             "-f", "concat", "-safe", "0", "-i", str(tmp / "audio.txt"),
             "-i", str(tmp / "fx.wav"),
             *audio_args(music),
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-ar", "44100", "-b:a", "128k", "-shortest",
             "-movflags", "+faststart", str(out)],
            stdin=subprocess.PIPE,
        )
        index, shot, chunk_start, previous = 0, 0, 0.0, None
        for number in range(math.ceil(total * FPS)):
            t = number / FPS
            while index + 1 < len(words) and words[index + 1][0] <= t:
                index += 1
            while shot + 1 < len(shots) and shots[shot + 1][0] <= t:
                shot += 1
            start, seg, part, active = words[index]
            if (seg, part) != previous:
                chunk_start, previous = start, (seg, part)

            cut, _, in_segment = shots[shot]
            since = t - cut
            items = sources[seg]
            if items:
                frame = videos[items[in_segment % len(items)]].draw(t)
            else:
                frame = background.draw(STYLES[(variant + shot) % len(STYLES)], t * 3)
            frame = move(frame, since, shot, t)
            speed_lines(frame, since, shot, accent)
            if seg and in_segment == 0 and since < 0.15:  # Blitz beim neuen Satz
                frame = cv2.addWeighted(frame, 1.0, np.full_like(frame, accent), 0.5 * (1 - since / 0.15), 0)

            # Wortgruppe knallt rein, jedes neue Wort stößt noch einmal an
            age = t - chunk_start
            scale = 0.45 + 0.55 * ease_back(age / 0.14)
            scale *= 1 + 0.10 * max(0.0, 1 - (t - start) / 0.12)
            lean = (4 if index % 2 else -4) * max(0.35, 1 - age / 0.3)
            sprite = caption(part, active, 150 if seg == 0 else 132, accent)
            paste(frame, tilt(sprite, lean), scale, CY)
            if in_segment == 0:
                glitch(frame, int(28 * max(0.0, 1 - since / 0.18)))
            cv2.rectangle(frame, (0, 0), (max(1, int(W * t / total)), 14), accent, -1)
            try:
                encoder.stdin.write(frame.tobytes())
            except BrokenPipeError:
                break
        try:
            encoder.stdin.close()
        except BrokenPipeError:
            pass
        if encoder.wait() != 0:
            raise RuntimeError("ffmpeg ist fehlgeschlagen")


def contact_sheet(video: Path, out: Path, seconds: float) -> None:
    """Sechs Standbilder in einem Bild, für die Sichtprüfung."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf",
                    f"fps=6/{seconds:.3f},scale=360:-1,tile=3x2", "-frames:v", "1", str(out)],
                   check=True)


def duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(result.stdout)
