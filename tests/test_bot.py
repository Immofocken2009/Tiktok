import json
import random

import pytest

from tiktok_bot import db, formats, pipeline, render, uploadpost

SCRIPT = {"title": "T", "caption": "Text", "hashtags": ["#a", "b c"],
          "segments": ["Eins zwei drei."], "sources": ["https://example.com"]}


@pytest.fixture
def con(tmp_path):
    return db.connect(tmp_path)


def posted(con, fmt, views):
    vid = db.add(con, "posted", fmt, SCRIPT, None)
    con.execute("UPDATE videos SET posted = datetime('now','-3 days') WHERE id = ?", (vid,))
    db.update(con, vid, metrics=json.dumps({"views": views}))


def test_best_format_wins_mostly(con):
    for _ in range(2):
        posted(con, "a", 10_000)
        posted(con, "b", 10)
    rng = random.Random(1)
    picks = [formats.choose(con, ["a", "b", "c"], 0.3, rng) for _ in range(1000)]
    assert 0.65 < picks.count("a") / 1000 < 0.75
    assert "c" in picks


def test_caption():
    assert pipeline.caption_of(SCRIPT) == "Text #a #bc"


def test_chunks_have_no_lonely_word():
    assert render.chunks("a b c d e") == ["a b c d e"]
    assert render.chunks("a b c d e f") == ["a b c d", "e f"]


class FakeClaude:
    def __init__(self, ok):
        self.ok = ok

    def research(self, *a):
        return "r"

    def script(self, *a):
        return SCRIPT

    def review(self, script):
        return {"ok": self.ok, "problems": [] if self.ok else ["falsch"]}


def cfg(tmp_path, mode="review"):
    return {"mode": mode, "data_dir": tmp_path, "voice": tmp_path / "v.onnx", "model": "m",
            "formats": {"a": "x"}, "explore_share": 0.3, "topic": "t", "language": "Deutsch",
            "script_attempts": 2, "min_seconds": 15, "max_seconds": 60,
            "privacy_level": "SELF_ONLY"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for key in ("UPLOAD_POST_API_KEY", "UPLOAD_POST_USER", "DISCORD_WEBHOOK_URL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(render, "render", lambda *a, **k: None)
    monkeypatch.setattr(render, "duration", lambda p: 25.0)


def test_failed_review_never_uploads(con, tmp_path, monkeypatch):
    monkeypatch.setattr(uploadpost, "upload", lambda *a: pytest.fail("Upload"))
    pipeline.run(cfg(tmp_path, "auto"), con, FakeClaude(False))
    assert db.get(con, 1)["status"] == "rejected"


def test_review_mode_waits_and_runs_once_per_day(con, tmp_path):
    for _ in range(2):
        pipeline.run(cfg(tmp_path), con, FakeClaude(True))
    assert [r["status"] for r in con.execute("SELECT status FROM videos")] == ["review"]


def test_broken_upload_is_not_sent_twice(con, tmp_path, monkeypatch):
    monkeypatch.setattr(uploadpost, "configured", lambda: True)

    def boom(*a):
        raise TimeoutError

    monkeypatch.setattr(uploadpost, "upload", boom)
    vid = db.add(con, "review", "a", SCRIPT, tmp_path / "x.mp4")
    with pytest.raises(TimeoutError):
        pipeline.publish(cfg(tmp_path), con, vid)
    assert db.get(con, vid)["status"] == "uploading"
    with pytest.raises(SystemExit):
        pipeline.publish(cfg(tmp_path), con, vid)
