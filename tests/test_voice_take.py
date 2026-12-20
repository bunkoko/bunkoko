"""人の一言の録音を、動画と同じ音の形式にそろえる。

2026-12-20 オーナー：毎回、自分の声で入れる。
"""

from __future__ import annotations

import math
import shutil
import struct
import wave
from pathlib import Path

import pytest

from koten.voice.take import TAKE_PATH, TakeError, convert_take, resolve_source

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg が無い")


def _stereo_wav(path: Path, *, rate: int = 44100, seconds: float = 1.0) -> Path:
    n = int(rate * seconds)
    frames = b"".join(
        struct.pack("<hh", v, v)
        for v in (int(8000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(n))
    )
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return path


@needs_ffmpeg
def test_convert_take_makes_mono_24k_16bit(tmp_path):
    src = _stereo_wav(tmp_path / "rec.wav")
    media = tmp_path / "media"
    seconds = convert_take(src, media, rate=24000)
    out = media / TAKE_PATH
    with wave.open(str(out), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (24000, 1, 2)
        assert abs(w.getnframes() / 24000 - 1.0) < 0.05
    assert abs(seconds - 1.0) < 0.05
    # 途中のファイルは残らない
    assert sorted(p.name for p in (media / "voice").iterdir()) == ["human_take.wav"]


@needs_ffmpeg
def test_convert_take_can_overwrite_its_own_output(tmp_path):
    media = tmp_path / "media"
    convert_take(_stereo_wav(tmp_path / "rec.wav"), media, rate=24000)
    # 入れ直しで、前にそろえたファイルそのものを渡しても壊れない
    seconds = convert_take(media / TAKE_PATH, media, rate=24000)
    assert abs(seconds - 1.0) < 0.05


@needs_ffmpeg
def test_convert_take_rejects_unreadable_file_and_keeps_old(tmp_path):
    media = tmp_path / "media"
    convert_take(_stereo_wav(tmp_path / "rec.wav"), media, rate=24000)
    before = (media / TAKE_PATH).read_bytes()
    bad = tmp_path / "bad.m4a"
    bad.write_bytes(b"not audio")
    with pytest.raises(TakeError, match="読めません"):
        convert_take(bad, media, rate=24000)
    assert (media / TAKE_PATH).read_bytes() == before
    assert sorted(p.name for p in (media / "voice").iterdir()) == ["human_take.wav"]


def test_convert_take_needs_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(TakeError, match="ffmpeg"):
        convert_take(_stereo_wav(tmp_path / "rec.wav"), tmp_path / "media")


def test_resolve_source_order(tmp_path, monkeypatch):
    media = tmp_path / "media"
    (media / "voice").mkdir(parents=True)
    (media / "voice" / "in_media.m4a").write_bytes(b"x")
    here = tmp_path / "here"
    here.mkdir()
    (here / "rec.m4a").write_bytes(b"x")
    monkeypatch.chdir(here)
    # 絶対パス・今いる場所から・回のフォルダ（media/<回>）からの順に探す
    assert resolve_source(str(here / "rec.m4a"), media) == here / "rec.m4a"
    assert resolve_source("rec.m4a", media) == (here / "rec.m4a").resolve()
    assert resolve_source("voice/in_media.m4a", media) == media / "voice" / "in_media.m4a"
    with pytest.raises(TakeError, match="見つかりません"):
        resolve_source("nothing.m4a", media)


def _episode(ssd: Path, state: str = "rendered") -> str:
    import json

    from koten.db import connect

    conn = connect(ssd)
    script = {"episode_id": "E1", "chapters": [], "human_take": {"chapter_id": "ch5"}}
    conn.execute(
        "INSERT INTO episodes(episode_id, format, worry_ids, state, script_json) "
        "VALUES ('E1', 'S', '[\"W0001\"]', ?, ?)",
        (state, json.dumps(script)),
    )
    conn.commit()
    conn.close()
    return "E1"


@needs_ffmpeg
def test_cli_take_converts_and_sets_the_take(settings_file, tmp_path):
    import json

    from typer.testing import CliRunner

    from koten.cli import app
    from koten.db import connect

    eid = _episode(tmp_path / "ssd")
    rec = _stereo_wav(tmp_path / "rec.wav")
    st = ["--settings", str(settings_file)]
    res = CliRunner().invoke(
        app, ["episode", "take", "--episode", eid, "--audio", str(rec), "--text", "一言", *st]
    )
    assert res.exit_code == 0, res.output
    assert "1.0 秒" in res.output
    out = tmp_path / "hdd" / "koten" / "media" / eid / TAKE_PATH
    with wave.open(str(out)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (24000, 1, 2)
    row = (
        connect(tmp_path / "ssd")
        .execute("SELECT state, human_take FROM episodes WHERE episode_id = ?", (eid,))
        .fetchone()
    )
    assert row["state"] == "script_done"
    assert json.loads(row["human_take"])["audio_path"] == TAKE_PATH


def test_cli_take_needs_audio_and_text(settings_file, tmp_path):
    from typer.testing import CliRunner

    from koten.cli import app

    eid = _episode(tmp_path / "ssd")
    st = ["--settings", str(settings_file)]
    # --audio が無い（省く・文字だけは無くなった）
    res = CliRunner().invoke(app, ["episode", "take", "--episode", eid, "--text", "一言", *st])
    assert res.exit_code != 0
    res = CliRunner().invoke(app, ["episode", "take", "--episode", eid, "--skip", *st])
    assert res.exit_code != 0
    # 言葉が空
    res = CliRunner().invoke(
        app, ["episode", "take", "--episode", eid, "--audio", "x.wav", "--text", " ", *st]
    )
    assert res.exit_code == 2 and "--text" in res.output


def test_cli_take_missing_file_keeps_the_episode(settings_file, tmp_path):
    from typer.testing import CliRunner

    from koten.cli import app
    from koten.db import connect

    eid = _episode(tmp_path / "ssd")
    st = ["--settings", str(settings_file)]
    res = CliRunner().invoke(
        app,
        ["episode", "take", "--episode", eid, "--audio", "/no/such.m4a", "--text", "一言", *st],
    )
    assert res.exit_code == 2 and "見つかりません" in res.output
    row = (
        connect(tmp_path / "ssd")
        .execute("SELECT state, human_take FROM episodes WHERE episode_id = ?", (eid,))
        .fetchone()
    )
    assert row["state"] == "rendered" and row["human_take"] is None
