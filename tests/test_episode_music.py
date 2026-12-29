"""1 本の動画の音楽（koten.media.episode_music）：曲を選んで残す・動画に入れる・承認の止め。"""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from koten.config import load_settings
from koten.db import connect
from koten.media import episode_music as em
from koten.media import produce
from koten.media.model import SHOTS, ShotList
from koten.music import MUSIC_FILE, Song, choose, file_sha, load_music, write_music
from koten.render.music import RECORD, MusicError, Tune
from koten.review.actions import ReviewError
from tests.test_music import song
from tests.test_placeholders_s import _targets_by_tier, s_env  # noqa: F401
from tests.test_produce_s import s_produce  # noqa: F401


@pytest.fixture
def conn(tmp_path) -> sqlite3.Connection:
    c = connect(tmp_path / "ssd")
    for i, state in enumerate(["reviewed", "discarded", "reviewed", "planned"], start=1):
        c.execute(
            "INSERT INTO episodes(episode_id, format, worry_ids, state, created_at) "
            "VALUES (?, 'S', '[]', ?, ?)",
            (f"E{i}", state, f"2026-12-{i:02d}"),
        )
    c.commit()
    return c


def yes(*numbers: int) -> list[Song]:
    return [song(n, use="はい") for n in numbers]


# --- 選んで残す ----------------------------------------------------------------


def test_the_choice_is_kept_and_the_next_video_uses_other_songs(conn):
    songs = yes(1, 2, 3)
    first = em.songs_for(conn, songs, "E1", 2)
    assert [x.n for x in first] == [1, 2]
    # E2 は取り消した回なので、使ったことに数えない
    em.save_choice(conn, "E2", [songs[2]])
    assert [x.n for x in em.songs_for(conn, songs, "E3", 2)] == [1, 3]
    # 作り直しても、同じ曲
    assert em.songs_for(conn, songs, "E1", 2) == first
    assert [x.n for x in em.songs_for(conn, songs, "E4", 1)] == [2]  # いちばん前に使った曲


def test_a_song_that_is_no_longer_used_is_replaced(conn):
    songs = yes(1, 2, 3)
    em.songs_for(conn, songs, "E1", 2)
    dropped = choose(songs, use=[], drop=[1])
    assert [x.n for x in em.songs_for(conn, dropped, "E1", 2)] == [2, 3]
    assert em.chosen(conn, "E1") == [songs[1].sha, songs[2].sha]


def test_when_every_song_is_dropped_the_video_goes_back_to_the_voice_only(conn, tmp_path):
    songs = yes(1, 2)
    em.songs_for(conn, songs, "E1", 2)
    dropped = choose(songs, use=[], drop=[1, 2])
    write_music(tmp_path, dropped)
    (tmp_path / "render").mkdir()
    _record(tmp_path, songs)
    assert len(em.music_issues(conn, tmp_path, "E1", tmp_path)[0]) == 2
    # 作り直すと、残してあった曲を忘れて、音楽なしになる（承認の止めも消える）
    assert em.songs_for(conn, dropped, "E1", 2) == [] and em.chosen(conn, "E1") is None
    _record(tmp_path, [])
    assert em.music_issues(conn, tmp_path, "E1", tmp_path) == ([], [])
    # あとで「使う」に戻せば、また選ぶ
    assert [x.n for x in em.songs_for(conn, songs, "E1", 2)] == [1, 2]


def test_choosing_again_takes_back_the_approval(conn):
    state = lambda eid: conn.execute(  # noqa: E731
        "SELECT state FROM episodes WHERE episode_id = ?", (eid,)
    ).fetchone()[0]
    em.choose_for(conn, "E1", yes(2))
    assert state("E1") == "rendered" and em.chosen(conn, "E1") == [song(2).sha]
    em.choose_for(conn, "E4", [])  # まだ動画を作っていない回は、状態を変えない
    assert state("E4") == "planned" and em.chosen(conn, "E4") == []
    conn.execute("UPDATE episodes SET state = 'published' WHERE episode_id = 'E3'")
    for eid, message in (("E2", "変えられません"), ("E3", "変えられません"), ("E9", "ありません")):
        with pytest.raises(ReviewError, match=message):
            em.choose_for(conn, eid, yes(1))
        assert em.chosen(conn, eid) is None


def test_a_song_put_aside_takes_back_the_approval(conn):
    """使わないことにした曲の入った、承認済みの動画の承認を外す。公開した動画は知らせるだけ。"""
    for eid in ("E1", "E2", "E3", "E4"):
        em.save_choice(conn, eid, yes(1, 2))
    conn.execute("UPDATE episodes SET state = 'published' WHERE episode_id = 'E3'")
    assert em.take_back(conn, [song(9).sha]) == ([], [])
    assert em.take_back(conn, [song(2).sha, song(9).sha]) == (["E1"], ["E3"])
    states = dict(conn.execute("SELECT episode_id, state FROM episodes").fetchall())
    assert states == {"E1": "rendered", "E2": "discarded", "E3": "published", "E4": "planned"}


def test_no_songs_means_no_music_and_nothing_is_written(conn):
    assert em.songs_for(conn, [], "E1", 2) == []
    assert em.songs_for(conn, [song(1), song(2, use="いいえ")], "E1", 2) == []
    assert em.chosen(conn, "E1") is None


def test_none_is_kept(conn):
    em.save_choice(conn, "E1", [])
    assert em.chosen(conn, "E1") == []
    assert em.songs_for(conn, yes(1, 2), "E1", 2) == []
    assert em.last_used(conn, yes(1, 2)) == {}


def test_last_used_counts_the_newest_video_first(conn):
    songs = yes(1, 2)
    em.save_choice(conn, "E1", songs)
    em.save_choice(conn, "E3", [songs[1]])
    assert em.last_used(conn, songs) == {1: (1, "E1"), 2: (0, "E3")}
    assert em.last_used(conn, songs, "E3") == {1: (0, "E1"), 2: (0, "E1")}


def test_levels_change_the_size_by_the_step():
    conf = {"under_db": 20, "step_db": 4}
    assert [em.under_db(conf, x) for x in ("小さめ", "ふつう", "", "大きめ")] == [24, 20, 20, 16]


# --- 確認画面と承認 --------------------------------------------------------------


def _record(media: Path, songs: list[Song]) -> None:
    """動画づくりが残す、動画に入れた音楽の記録。"""
    path = media / RECORD
    if not songs:
        path.unlink(missing_ok=True)
        return
    rows = [
        {"n": x.n, "title": x.title, "artist": x.artist, "sha": x.sha, "level": x.level or "ふつう"}
        for x in songs
    ]
    plays = [{"n": x.n, "start": 100.0 * i, "end": 100.0 * i + 99} for i, x in enumerate(songs)]
    path.write_text(json.dumps({"songs": rows, "plays": plays, "quiet": [[95.0, 99.5]]}), "utf-8")


def test_approval_stops(conn, tmp_path):
    config, media = tmp_path / "config", tmp_path / "media"
    config.mkdir()
    (media / "render").mkdir(parents=True)

    def issues():
        return em.music_issues(conn, config, "E1", media)

    assert issues() == ([], [])  # 一覧が無ければ、何も言わない
    songs = [song(1, use="はい"), song(2, use="はい"), song(3)]
    write_music(config, songs)
    stops, notes = issues()
    assert stops == [] and "music pick --episode E1 --none" in notes[0]

    em.save_choice(conn, "E1", songs[:2])
    stops, notes = issues()
    assert "この回で選んだ音楽が、動画に入っていない" in stops[0] and "--from render" in stops[0]
    _record(media, songs[:2])
    assert issues() == ([], [])

    write_music(config, choose(songs, use=[1], drop=[2], level="小さめ"))
    stops, notes = issues()
    assert len(stops) == 1 and "「曲2」" in stops[0] and "使う" in stops[0]
    assert "「曲1」の大きさ" in notes[0]

    em.save_choice(conn, "E1", [])  # 音楽なしに決めたのに、動画に曲がある
    write_music(config, songs)
    assert "選んだ音楽が、動画に入っていない" in issues()[0][0]
    _record(media, [])
    assert issues() == ([], []) and em.inside(media) == {}


# --- 動画に入れる ---------------------------------------------------------------


def _library(s, names: dict[int, int]) -> None:
    """bgm_dir に ffmpeg で作った曲（番号 → 高さ）を置き、「使う」の一覧を書く。"""
    folder = em.bgm_dir(s)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, freq in names.items():
        path = folder / f"曲{n} - 作者.mp3"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine={freq}:d=30", "-b:a", "128k",
             str(path)],
            check=True,
        )  # fmt: skip
        rows.append(song(n, use="はい", sha=file_sha(path), seconds=30))
    write_music(s.config_dir, rows)


def _with_bgm(p, tmp_path: Path):
    text = p.s.path.read_text("utf-8")
    p.s.path.write_text(
        text.replace("[paths]\n", f'[paths]\nbgm_dir = "{tmp_path / "bgm"}"\n', 1), "utf-8"
    )
    p.s = load_settings(p.s.path)
    return p


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg がありません")


@needs_ffmpeg
def test_a_changed_or_missing_file_stops(tmp_path, s_produce):  # noqa: F811
    p = _with_bgm(s_produce, tmp_path)
    _library(p.s, {1: 440})
    one = load_music(p.s.config_dir)[0]
    path = em.bgm_dir(p.s) / one.file
    assert em.tune_of(p.s, one, "小さめ") == Tune(1, "曲1", "作者", path, 24.0, one.sha, "小さめ")
    assert em.tune_of(p.s, one).under_db == 20.0
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(MusicError, match="中身が"):
        em.tune_of(p.s, one)
    path.unlink()
    with pytest.raises(MusicError, match="HDD にありません"):
        em.tune_of(p.s, one)


@needs_ffmpeg
def test_a_video_with_music(tmp_path, s_produce, monkeypatch):  # noqa: F811
    """曲を選ぶ → 組み立てに渡す → 確認画面 → 承認の止め。

    動画の組み立ては、渡された音楽を残すだけの置き換え（本物は test_render_music.py）。"""
    p = _with_bgm(s_produce, tmp_path)
    log = lambda _: None  # noqa: E731
    produce.step_voice(p.s, p.conn, p.eid, client=p.client(), log=log)
    media, given = p.media(), []
    ShotList(p.eid, 320, 180, 10, []).save(media / SHOTS)

    def fake_render(media, manifest, shots, *, bitrate, music, log):
        given.append(music)
        assert all(t.path.is_file() for t in music)
        out = media / "render" / f"{manifest.episode_id}.mp4"
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(b"mp4")
        by_n = {x.n: x for x in load_music(p.s.config_dir)}
        _record(media, [by_n[t.n] for t in music])
        return out

    def played() -> list[int]:
        return [x["n"] for x in em.inside(media).get("songs", [])]

    monkeypatch.setattr("koten.render.ffmpeg.render_episode", fake_render)
    # 使う曲が無ければ、音楽なし（今までどおり）
    out, _ = produce.step_render(p.s, p.conn, p.eid, log=log)
    assert given == [[]] and played() == [] and em.chosen(p.conn, p.eid) is None
    page, _ = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    assert "この動画に、音楽は入っていません" in page.read_text("utf-8")

    _library(p.s, {1: 440, 2: 660, 3: 880})
    assert produce.step_render(p.s, p.conn, p.eid, log=log)[0] == out
    assert [(t.n, t.under_db) for t in given[-1]] == [(1, 20.0), (2, 20.0)] and played() == [1, 2]
    # 確認画面に曲と、聞いて確かめる所が出る（早い順）
    page, stops = produce.step_review(p.s, p.conn, p.eid, holds=[], log=log)
    html = page.read_text("utf-8")
    assert "1 番「曲1」作者（大きさ：ふつう）" in html
    where = [
        html.index(x) for x in ("01:35 ごろ：引用した", "01:40 ごろ：2 番の曲に", "02:59 ごろ")
    ]
    assert where == sorted(where)
    assert not any("音楽" in x for x in stops)
    # 「使わない」に変えると、承認が止まる
    write_music(p.s.config_dir, choose(load_music(p.s.config_dir), use=[], drop=[1]))
    res = p.cli("episode", "approve", "--episode", p.eid)
    assert res.exit_code == 2 and "「使う」と決めていない曲がある：「曲1」" in res.output
    # 一覧が読めないときも、理由を出して止まる
    ledger = p.s.config_dir / MUSIC_FILE
    good = ledger.read_text("utf-8")
    ledger.write_text(good.replace("帰属表示が不要", "CC BY"), "utf-8")
    res = p.cli("episode", "approve", "--episode", p.eid)
    assert res.exit_code == 2 and "使えるのは「YouTube オーディオ ライブラリ」の" in res.output
    ledger.write_text(good, "utf-8")
    # もう一度組み立てると、使える曲に替わる
    produce.step_render(p.s, p.conn, p.eid, log=log)
    assert played() == [2, 3]
    # 曲のファイルが無ければ、直し方を出して止まる（前の動画は残る）
    (em.bgm_dir(p.s) / "曲2 - 作者.mp3").unlink()
    res = p.cli("render", "--episode", p.eid)
    assert res.exit_code == 1 and "2 番の曲「曲2」のファイルが、HDD にありません" in res.output
    assert "Traceback" not in res.output and out.is_file()
    assert played() == [2, 3]
