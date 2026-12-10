import json
import random

import pytest

from tiktok_bot import backgrounds, db, formats, llm, pipeline, render, uploadpost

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
    assert render.chunks("a b c d") == ["a b c d"]
    assert render.chunks("a b c d e") == ["a b c", "d e"]


class FakeClaude:
    def __init__(self, ok):
        self.ok = ok

    def research(self, *a):
        return "r"

    def script(self, *a):
        return SCRIPT

    def review(self, script):
        return {"ok": self.ok, "problems": [] if self.ok else ["falsch"]}

    def visual_check(self, sheet):
        return {"ok": True, "problems": []}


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
    monkeypatch.setattr(render, "contact_sheet", lambda *a: None)
    monkeypatch.delenv("PEXELS_API_KEY", raising=False)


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


def fake_claude_binary(tmp_path, reply):
    script = tmp_path / "claude"
    script.write_text(
        "#!/usr/bin/env python3\nimport json, os, sys\nsys.stdin.read()\n"
        f"r = {reply!r}\n"
        "r['result'] = r.get('result') or ('KEY' if os.environ.get('ANTHROPIC_API_KEY') else 'abo')\n"
        "print(json.dumps(r))\n"
    )
    script.chmod(0o755)
    return str(script)


def test_claude_uses_subscription_not_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    binary = fake_claude_binary(tmp_path, {"is_error": False})
    assert llm.Claude("sonnet", binary)._ask("hi") == "abo"


def test_claude_errors_are_raised(tmp_path):
    binary = fake_claude_binary(tmp_path, {"is_error": True, "result": "usage limit reached"})
    with pytest.raises(RuntimeError, match="usage limit"):
        llm.Claude("sonnet", binary)._ask("hi")


def test_failed_picture_check_is_never_auto_posted(con, tmp_path, monkeypatch):
    monkeypatch.setattr(uploadpost, "upload", lambda *a: pytest.fail("Upload"))

    class Blurry(FakeClaude):
        def visual_check(self, sheet):
            return {"ok": False, "problems": ["unlesbar"]}

    pipeline.run(cfg(tmp_path, "auto"), con, Blurry(True))
    row = db.get(con, 1)
    assert row["status"] == "review" and row["note"] == "unlesbar"


def test_picks_matching_blender_scene(tmp_path):
    library = tmp_path / "backgrounds"
    library.mkdir()
    for name in ("tunnel-blau.mp4", "waves-gold.mp4", "cubes-gold.part.mp4"):
        (library / name).touch()
    paths, credits = backgrounds.pick(2, [{"scene": "waves"}, {"scene": "cubes"}],
                                      {"data_dir": tmp_path}, 1, ["blender"])
    assert paths[0].name == "waves-gold.mp4" and not paths[1].name.endswith(".part.mp4")
    assert credits == []


def test_shots_are_irregular_and_on_words():
    text = ["eins zwei drei vier fünf sechs sieben acht " * 4, "neun zehn"]
    words = render.timeline(text, [12.0, 1.0])
    shots = render.shot_list([12.0, 1.0], words, 3)
    starts = {w[0] for w in words}
    assert all(s[0] in starts for s in shots)
    lengths = {round(b[0] - a[0], 1) for a, b in zip(shots, shots[1:])}
    assert len(lengths) >= 3
    assert all(a[3] != b[3] for a, b in zip(shots, shots[1:]))
    assert [s[1] for s in shots if s[2] == 0] == [0, 1]


def test_pixabay_caches_and_hides_key(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("PIXABAY_API_KEY", "testkey123")
    calls = []

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raise_for_status(self): pass
        def iter_content(self, n): return [b"x"]
        def json(self):
            return {"hits": [{"id": 5, "user": "Ada", "videos": {"large": {"url": "u", "height": 1920}}}]}

    def get(url, **kw):
        calls.append(url)
        return Reply()

    monkeypatch.setattr(backgrounds.requests, "get", get)
    config = {"data_dir": tmp_path}
    for _ in range(2):
        path, author = backgrounds.pixabay("phone", config, random.Random(1))
    assert author == "Ada (Pixabay)" and path.read_bytes() == b"x"
    assert calls.count("https://pixabay.com/api/videos/") == 1

    def broken(url, **kw):
        raise backgrounds.requests.ConnectionError("url?key=testkey123")

    monkeypatch.setattr(backgrounds.requests, "get", broken)
    assert backgrounds.pixabay("other", config, random.Random(1)) is None
    assert "testkey123" not in caplog.text


def test_nasa_only_for_space_topics(tmp_path, monkeypatch):
    monkeypatch.setattr(backgrounds.requests, "get", lambda *a, **k: pytest.fail("kein Aufruf erwartet"))
    assert backgrounds.nasa("smartphone chip", {"data_dir": tmp_path}, random.Random(1)) is None


def test_variant_alternates_until_rated(con):
    assert formats.pick_variant(con, "length", "lang", ("kurz", "lang"), 0.3) == "lang"
    db.add(con, "review", "a", {**SCRIPT, "variant": {"length": "kurz"}}, None)
    assert formats.pick_variant(con, "length", "test", ("kurz", "lang"), 0.3) == "lang"


def test_numbers_count_up():
    assert render.count_up("1.000 mal", 0.5) == "500 mal"
    assert render.count_up("2,5 GHz", 0.5) == "2,5 GHz"
    assert render.count_up("1969", 0.5) == "1969"
    assert render.count_up("1000 mal", 1.0) == "1000 mal"
