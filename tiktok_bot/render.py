"""9:16-Video: Piper-Stimme, animierter Hintergrund, Untertitel mit Wort-Hervorhebung."""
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
        for part in chunks(segment):
            for n, word in enumerate(part.split()):
                out.append((t, i, part, n))
                t += seconds * (len(word) + 1) / weights
        start += seconds
    return out


def speak(text: str, voice: Path, out: Path) -> float:
    subprocess.run([sys.executable, "-m", "piper", "-m", str(voice), "-f", str(out)],
                   input=text, text=True, check=True, capture_output=True)
    with wave.open(str(out)) as wav:
        return wav.getnframes() / wav.getframerate()


def audio_args(music: Path | None) -> list[str]:
    """Lautheit wie bei Social Media üblich; Musik (falls vorhanden) leise darunter."""
    if not music:
        return ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    return ["-stream_loop", "-1", "-i", str(music), "-filter_complex",
            "[2:a]volume=0.12[m];[1:a][m]amix=inputs=2:duration=first:normalize=0,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[a]", "-map", "0:v", "-map", "[a]"]


def render(segments: list[str], voice: Path, out: Path, variant: int = 0,
           backgrounds: list | None = None, music: Path | None = None) -> None:
    if not voice.exists():
        raise FileNotFoundError(f"Stimme fehlt: {voice} (siehe README)")
    out.parent.mkdir(parents=True, exist_ok=True)
    palette = PALETTES[variant % len(PALETTES)]
    accent = palette[2]
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        durations = []
        for i, segment in enumerate(segments):
            durations.append(speak(segment, voice, tmp / f"a{i}.wav"))
        (tmp / "audio.txt").write_text(
            "\n".join(f"file '{tmp / f'a{i}.wav'}'" for i in range(len(segments))))
        total = sum(durations)
        words = timeline(segments, durations)
        background = Background(palette, variant)
        videos = {p: VideoBackground(p) for p in set(backgrounds or []) if p}

        encoder = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
             "-f", "concat", "-safe", "0", "-i", str(tmp / "audio.txt"),
             *audio_args(music),
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-ar", "44100", "-b:a", "128k", "-shortest",
             "-movflags", "+faststart", str(out)],
            stdin=subprocess.PIPE,
        )
        index, chunk_start, segment_start, previous = 0, 0.0, 0.0, (None, None)
        for number in range(math.ceil(total * FPS)):
            t = number / FPS
            while index + 1 < len(words) and words[index + 1][0] <= t:
                index += 1
            start, seg, part, active = words[index]
            if seg != previous[0]:
                segment_start = start
            if (seg, part) != previous:
                chunk_start, previous = start, (seg, part)

            # Jeder Satz bekommt einen anderen Hintergrund
            since = t - segment_start
            source = backgrounds[seg] if backgrounds else None
            if source:
                frame = videos[source].draw(t)
            else:
                frame = background.draw(STYLES[(variant + seg) % len(STYLES)], t)
            if seg and since < 0.2:  # kurzer Blitz beim Szenenwechsel
                frame = cv2.addWeighted(frame, 1.0, np.full_like(frame, accent), 0.35 * (1 - since / 0.2), 0)
            scale = 0.6 + 0.4 * ease_back((t - chunk_start) / 0.22)
            paste(frame, caption(part, active, 116 if seg == 0 else 100, accent), scale, CY)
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
