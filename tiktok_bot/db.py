import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
  id INTEGER PRIMARY KEY,
  created TEXT NOT NULL DEFAULT (datetime('now')),
  posted TEXT,
  status TEXT NOT NULL,          -- review | uploading | posted | failed | rejected
  format TEXT NOT NULL,
  title TEXT NOT NULL,
  script TEXT NOT NULL,
  path TEXT,
  request_id TEXT,
  metrics TEXT,
  note TEXT
)
"""


def connect(data_dir: Path) -> sqlite3.Connection:
    con = sqlite3.connect(data_dir / "bot.db")
    con.row_factory = sqlite3.Row
    con.execute(SCHEMA)
    return con


def add(con, status: str, fmt: str, script: dict, path: Path | None, note: str = "") -> int:
    with con:
        cur = con.execute(
            "INSERT INTO videos (status, format, title, script, path, note) VALUES (?,?,?,?,?,?)",
            (status, fmt, script["title"], json.dumps(script, ensure_ascii=False),
             str(path) if path else None, note),
        )
    return cur.lastrowid


def update(con, video_id: int, **fields) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)  # Spaltennamen kommen nur aus dem Code
    with con:
        con.execute(f"UPDATE videos SET {cols} WHERE id = ?", (*fields.values(), video_id))


def get(con, video_id: int):
    return con.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()


def recent_titles(con, limit: int = 60) -> list[str]:
    rows = con.execute("SELECT title FROM videos ORDER BY id DESC LIMIT ?", (limit,))
    return [r["title"] for r in rows]


def done_today(con) -> bool:
    """Heute schon gepostet, im Upload oder wartend auf Freigabe?"""
    row = con.execute(
        "SELECT 1 FROM videos WHERE status IN ('review','uploading','posted') "
        "AND date(created, 'localtime') = date('now', 'localtime')"
    ).fetchone()
    return row is not None
