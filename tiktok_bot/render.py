"""9:16-Video aus Sprechertext: Piper-Stimme, große Untertitel, ffmpeg."""
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
PALETTES = [("#101828", "#ffd43b"), ("#1b1035", "#5eead4"), ("#0b2b26", "#fca5a5")]


def chunks(text: str, size: int = 4) -> list[str]:
    words = text.split()
    out = [words[i:i + size] for i in range(0, len(words), size)]
    if len(out) > 1 and len(out[-1]) == 1:  # kein einzelnes Wort am Ende
        last = out.pop()
        out[-1] += last
    return [" ".join(c) for c in out]


def _wrap(draw, text, font, max_width):
    lines = [""]
    for word in text.split():
        trial = f"{lines[-1]} {word}".strip()
        if lines[-1] and draw.textlength(trial, font=font) > max_width:
            lines.append(word)
        else:
            lines[-1] = trial
    return lines


def frame(text: str, hook: bool, progress: float, palette: tuple[str, str]) -> Image.Image:
    background, accent = palette
    img = Image.new("RGB", (W, H), background)
    draw = ImageDraw.Draw(img)
    size = 108 if hook else 92
    while True:  # Schrift verkleinern, bis auch lange Wörter passen
        font = ImageFont.truetype(FONT, size)
        lines = _wrap(draw, text, font, 860)
        if size <= 40 or all(draw.textlength(line, font=font) <= 860 for line in lines):
            break
        size -= 6
    y = 820 - len(lines) * size * 0.65
    for line in lines:
        draw.text((W / 2 - 30, y), line, font=font, anchor="ma",
                  fill=accent if hook else "white", stroke_width=4, stroke_fill="black")
        y += size * 1.3
    draw.rounded_rectangle((100, 1380, 100 + max(20, 820 * progress), 1400), 10, fill=accent)
    return img


def speak(text: str, voice: Path, out: Path) -> float:
    subprocess.run([sys.executable, "-m", "piper", "-m", str(voice), "-f", str(out)],
                   input=text, text=True, check=True, capture_output=True)
    with wave.open(str(out)) as wav:
        return wav.getnframes() / wav.getframerate()


def render(segments: list[str], voice: Path, out: Path, variant: int = 0) -> None:
    if not voice.exists():
        raise FileNotFoundError(f"Stimme fehlt: {voice} (siehe README)")
    palette = PALETTES[variant % len(PALETTES)]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        audio_list, frame_list = [], []
        total = sum(len(s) for s in segments)
        done = 0
        for i, segment in enumerate(segments):
            wav = tmp / f"a{i}.wav"
            seconds = speak(segment, voice, wav)
            audio_list.append(f"file '{wav}'")
            parts = chunks(segment)
            chars = sum(len(p) for p in parts)
            for j, part in enumerate(parts):
                done += len(part)
                png = tmp / f"f{i}_{j}.png"
                frame(part, i == 0, min(1.0, done / total), palette).save(png)
                frame_list += [f"file '{png}'", f"duration {seconds * len(part) / chars:.3f}"]
        frame_list.append(frame_list[-2])  # concat braucht das letzte Bild doppelt
        (tmp / "audio.txt").write_text("\n".join(audio_list))
        (tmp / "frames.txt").write_text("\n".join(frame_list))
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error",
             "-f", "concat", "-safe", "0", "-i", str(tmp / "frames.txt"),
             "-f", "concat", "-safe", "0", "-i", str(tmp / "audio.txt"),
             "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
             "-c:a", "aac", "-ar", "44100", "-b:a", "128k", "-shortest",
             "-movflags", "+faststart", str(out)],
            check=True,
        )


def duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(result.stdout)
