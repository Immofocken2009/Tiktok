import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load(path: Path | None = None) -> dict:
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
    cfg = yaml.safe_load((path or ROOT / "config.yaml").read_text(encoding="utf-8"))
    if cfg["mode"] not in ("review", "auto"):
        raise ValueError("mode muss 'review' oder 'auto' sein")
    cfg["data_dir"] = Path(cfg.get("data_dir", ROOT / "data"))
    cfg["data_dir"].mkdir(parents=True, exist_ok=True)
    cfg["voice"] = ROOT / cfg["voice"]
    return cfg
