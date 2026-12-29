"""音楽のコマンド（koten music …）と、聞き比べのページ（koten.review.music_page）。"""

import os
import shutil
import subprocess
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import load_settings
from koten.db import connect
from koten.media.episode_music import chosen, save_choice
from koten.media.model import (
    MANIFEST,
    ChapterTiming,
    SegmentTiming,
    Sentence,
    VoiceManifest,
    exports_dir,
    media_dir,
)
from koten.music import load_music, songs_mark, write_music
from koten.render.music import RATE
from koten.review import music_page as mp
from koten.runlock import hold, lock_path
from tests.test_music import song

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg がありません")


class Env:
    def __init__(self, tmp_path: Path):
        self.hdd = tmp_path / "HDD" / "koten"
        self.hdd.mkdir(parents=True)
        self.downloads = tmp_path / "Downloads"
        self.downloads.mkdir()
        self.bgm = self.hdd / "media" / "bgm"
        self.path = tmp_path / "config" / "settings.toml"
        self.path.parent.mkdir()
        self.path.write_text(
            f'[paths]\nhdd_root = "{self.hdd}"\nssd_root = "{tmp_path / "ssd"}"\n'
            f'bgm_dir = "{self.bgm}"\n',
            "utf-8",
        )
        # これが無いと、load_settings は本物の config を使う（本物の一覧に書いてしまう）
        (self.path.parent / "sources.yaml").write_text("{}\n", "utf-8")
        self.s = load_settings(self.path)
        assert self.s.config_dir == self.path.parent
        self.conn = connect(self.s.ssd_root)

    def run(self, *args: str, keys: str = ""):
        res = CliRunner().invoke(app, ["music", *args, "--settings", str(self.path)], input=keys)
        assert res.exception is None or isinstance(res.exception, SystemExit), res.exception
        return res

    def add(self, keys: str = ""):
        return self.run("add", "--from", str(self.downloads), keys=keys)

    def songs(self):
        return load_music(self.path.parent)

    def episode(self, eid: str, day: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO episodes(episode_id, format, worry_ids, state, created_at) "
                "VALUES (?, 'S', '[]', 'script_done', ?)",
                (eid, day),
            )


@pytest.fixture
def env(tmp_path, monkeypatch):
    # 長さだけは、短い音でも 3 分と答える（長い曲を作ると遅いので）
    monkeypatch.setattr("koten.render.music.song_seconds", lambda p: 180.0)
    return Env(tmp_path)


def _mp3(folder: Path, name: str, freq: int = 440, sec: float = 1, library: bool = True) -> Path:
    tags = ["-metadata", "album=YouTube Audio Library"] if library else []
    path = folder / name
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine={freq}:d={sec}", *tags,
         str(path)],
        check=True,
    )  # fmt: skip
    return path


# --- 曲を入れる ----------------------------------------------------------------


def _two_songs(env) -> None:
    now = datetime.now().timestamp()
    for i, name in enumerate(["Rain - A.mp3", "Night - B.mp3"]):
        os.utime(_mp3(env.downloads, name, 300 + 50 * i), (now - 60 + i,) * 2)


def test_add_all_with_one_answer(env):
    _two_songs(env)
    # Enter だけでは「はい」にならない。全角の数字でもよい
    res = env.add("\n１\n")
    assert res.exit_code == 0, res.output
    assert "1・2 番の曲は、どれも、" in res.output and "1 か 0 か q を打って" in res.output
    assert "「ダウンロード」フォルダを見ます" in res.output and "入れなかった曲" not in res.output
    assert "2 曲を入れました（一覧の曲は、合わせて 2 曲）" in res.output
    assert [(s.n, s.title, s.artist, s.file, s.use) for s in env.songs()] == [
        (1, "Rain", "A", "001.mp3", ""),
        (2, "Night", "B", "002.mp3", ""),
    ]
    assert (env.bgm / "002.mp3").exists() and (env.downloads / "Night - B.mp3").exists()
    # 同じ 1 行をもう一度貼っても、何も尋ねずに終わる
    again = env.add()
    assert again.exit_code == 0 and "もう入っています：1 番「Rain」" in again.output
    assert "0 曲を入れました" in again.output and len(env.songs()) == 2


def test_add_one_by_one_and_stop(env):
    _two_songs(env)
    stopped = env.add("0\n1\nq\n")
    assert stopped.exit_code == 1 and "何も変わっていません" in stopped.output
    assert env.songs() == [] and not any(env.bgm.iterdir())
    res = env.add("いいえ\n0\nはい\n")
    assert res.exit_code == 0, res.output
    assert [(s.n, s.title) for s in env.songs()] == [(2, "Night")]  # 見せた番号のまま
    # 断った曲は、残しておくと次にまた尋ねるので、名前を出して移してもらう。オーナーの
    # 録音などが混ざっていることもあるので、「ゴミ箱に」とだけは言わない
    assert "入れなかった曲：「Rain」。" in res.output
    assert "いるファイルはほかのフォルダに" in res.output


def test_a_file_without_the_library_mark_is_asked_alone(env):
    _mp3(env.downloads, "Mine.mp3", library=False)
    res = env.add("0\n")
    assert "「オーディオ ライブラリ」の曲だと分かる情報がありません" in res.output
    assert "作者の名前は、ファイルの名前に無い" in res.output
    assert res.exit_code == 2 and "曲がまだ 1 曲もありません" in res.output


def test_add_stops_kindly_when_it_cannot_look(env, monkeypatch):
    def refuse(*a, **k):
        raise PermissionError("Operation not permitted")

    monkeypatch.setattr("koten.music.look_for_songs", refuse)
    res = env.add()
    assert res.exit_code == 2 and "プライバシーとセキュリティ" in res.output

    shutil.rmtree(env.hdd.parent)
    res = env.add()
    assert res.exit_code == 2 and "Finder に HDD の名前が出てから" in res.output
    assert not (env.path.parent / "music.csv").exists()


# --- 聞き比べる ----------------------------------------------------------------


def _manifest(eid: str = "E20261217-01") -> VoiceManifest:
    """3 章・150 秒。2 章の真ん中が引用の言葉（69〜79 秒）。"""
    plan = [
        [("narration", 0, 20), ("narration", 20.6, 34)],
        [("narration", 0, 15), ("narration", 15.6, 33), ("quote", 34, 44), ("narration", 44.6, 58)],
        [("narration", 0, 18), ("narration", 18.6, 30), ("narration", 30.6, 53.8)],
    ]
    chapters, offset = [], 0.0
    for i, (paras, duration) in enumerate(zip(plan, (35.0, 60.0, 55.0), strict=True)):
        segs = [
            SegmentTiming(f"ch{i}-s{k}", kind, a, b, "あ", "あ", {}, [Sentence("あ", "あ", a, b)])
            for k, (kind, a, b) in enumerate(paras)
        ]
        chapters.append(ChapterTiming(f"ch{i}", "", "", f"voice/ch{i}.wav", offset, duration, segs))
        offset += duration
    return VoiceManifest(eid, 13, 1.4, "0.25.0", 24000, chapters)


def _voice(media: Path, m: VoiceManifest) -> None:
    (media / "voice").mkdir(parents=True)
    for ch in m.chapters:
        x = np.zeros(round(ch.duration * 24000))
        t = np.arange(len(x)) / 24000
        for seg in ch.segments:
            i = slice(round(seg.start * 24000), round(seg.end * 24000))
            x[i] = 0.2 * np.sin(2 * np.pi * 200 * t[i])
        with wave.open(str(media / ch.wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes((x * 32767).astype("<i2").tobytes())
    m.save(media / MANIFEST)


def _read(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert (w.getframerate(), w.getnchannels()) == (RATE, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2).astype(int)


def test_scenes():
    m = _manifest()
    start, quote = mp.scenes(m)
    assert (start.start, start.end, start.quiet) == (0.0, 68.5, None)  # 60 秒で読んでいる段落まで
    # 引用の言葉の前と後ろに、12 秒より長い語りがある
    assert (quote.start, quote.quiet) == (50.6, (69.0, 79.0)) and quote.end == 93.5
    for ch in m.chapters:
        for seg in ch.segments:
            seg.kind = "narration"
    assert [s.key for s in mp.scenes(m)] == ["start"]


def test_the_page_tells_where_there_is_no_music():
    m = _manifest()

    def html() -> str:
        return mp.page(
            [song(1)],
            mp.scenes(m),
            repo=Path("/x"),
            voice=-21.0,
            per_episode=2,
            made_at=datetime(2026, 12, 30, 9, 5),
            voiced_at=datetime(2026, 12, 17),
        )

    hush = "昔の人や有名な人の言葉を読むあいだは、音楽が消えます。"
    assert f"<p>{hush}</p>" in html()
    m.chapters[0].segments[0].kind = "quote"  # 引用した言葉（0〜20 秒）から始まる動画
    start = "「動画の始め」では、言葉を読み終わる 20 秒ごろから、音楽が流れ始めます。"
    assert f"<p>{hush}{start}</p>" in html()
    for ch in m.chapters:
        for seg in ch.segments:
            seg.kind = "narration"
    assert hush not in html()


def test_try_makes_the_page_with_the_newest_voice(env, monkeypatch):
    monkeypatch.setattr(mp, "OPENING", 15.0)  # 長さの決まりは test_scenes で確かめる
    env.bgm.mkdir(parents=True)
    for n, freq in ((1, 440), (2, 660)):
        _mp3(env.bgm, f"00{n}.mp3", freq, sec=40)
    from koten.music import file_sha

    rows = [
        song(n, file=f"00{n}.mp3", sha=file_sha(env.bgm / f"00{n}.mp3"), title=title)
        for n, title in ((1, "Rain </script><b>"), (2, "夜"))
    ]
    write_music(env.path.parent, [*rows, song(3, use="いいえ"), song(4, file="無い.mp3")])
    env.episode("E20261217-01", "2026-12-17")
    env.episode("E20261229-01", "2026-12-29")  # いちばん新しい回には、まだ声が無い
    media = media_dir(env.hdd, "E20261217-01")
    assert "語りの声がまだありません" in env.run("try", "--no-open").output
    _voice(media, _manifest())
    old = exports_dir(env.hdd, "E20261217-01") / "music"
    old.mkdir(parents=True)
    (old / "start-9-0.wav").write_text("前のページの音", "utf-8")

    res = env.run("try", "--no-open")
    assert res.exit_code == 0, res.output
    assert "4 番の曲「曲4」のファイルが、HDD にありません" in res.output  # ほかの曲は聞ける
    assert "2 番「夜」（2 / 2）" in res.output
    names = {p.name for p in old.iterdir()}
    sounds = {f"{s}-{n}-{k}.wav" for s in ("start", "quote") for n in (1, 2) for k in range(3)}
    assert names == sounds | {
        "start-0.wav", "quote-0.wav", "end-now.wav", "end-rest.wav", "index.html",
    }  # fmt: skip
    assert [p.name for p in old.parent.iterdir()] == ["music"]  # 途中のファイルは残らない

    voice, quiet = _read(old / "quote-0.wav"), slice(round(18.4 * RATE), round(28.4 * RATE))
    for level in range(3):
        mixed = _read(old / f"quote-2-{level}.wav")
        assert len(mixed) == len(voice)
        assert np.array_equal(mixed[quiet], voice[quiet])  # 引用の言葉のあいだは、語りだけ
        assert np.array_equal(mixed[-1], voice[-1])  # 終わりで、音楽をぷつっと切らない
    plain = _read(old / "start-0.wav")
    loud = [np.abs(_read(old / f"start-1-{k}.wav") - plain).max() for k in range(3)]
    assert loud[0] < loud[1] < loud[2]  # 小さめ・ふつう・大きめ
    now, rest = _read(old / "end-now.wav"), _read(old / "end-rest.wav")
    assert len(rest) - len(now) == round(3.8 * RATE)  # 最後の言葉のあと 1.2 秒 → 5 秒

    html = (old / "index.html").read_text("utf-8")
    assert "<b>" not in html.split("</style>")[1].split("<script")[0]
    assert "1 番「Rain &lt;/script&gt;&lt;b&gt;」" in html and html.count("</script>") == 2
    assert "語りの大きさ-" in html
    # 「使わない」と決めた曲は出さず、ファイルの無い曲は、聞くボタンの無い行で出す
    assert "曲3" not in html and "「使わない」と決めた曲（3 番）は、出していません" in html
    assert "4 番「曲4」" in html and html.count(">聞けない<") == 1
    # どれも「使わない」なら、聞き直すために全部出す
    write_music(env.path.parent, [song(3, use="いいえ")])
    again = env.run("try", "--no-open").output
    assert "3 番の曲「曲3」のファイルが、HDD にありません" in again
    assert "音楽を入れないことにしたときは、Claude に" in again


@pytest.mark.parametrize(("shell", "listed"), [("bash", True), ("bash", False), ("zsh", True)])
def test_the_line_from_the_page_commits_only_the_list(env, tmp_path, shell, listed):
    """ページが作る 1 行を、本物の git で動かす（uv は、一覧を書き換えるだけの置き換え）。
    listed が False なら、一覧がまだ GitHub に無いとき。Mac のターミナルは zsh。"""
    if not shutil.which(shell):
        pytest.skip(f"{shell} がありません")
    repo, remote, tools = tmp_path / "ko ten", tmp_path / "remote.git", tmp_path / "bin"
    tools.mkdir()
    (tools / "uv").write_text('#!/bin/sh\necho "$@" > config/music.csv\n', "utf-8")
    (tools / "uv").chmod(0o755)
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com"]
    who = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com"}
    who |= {"GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"}
    subprocess.run([*git, "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run([*git, "init", "-q", str(repo)], check=True)
    (repo / "config").mkdir()
    if listed:
        (repo / "config/music.csv").write_text("前\n", "utf-8")
    (repo / "ほか.txt").write_text("前\n", "utf-8")
    for args in (["add", "."], ["commit", "-qm", "始め"], ["remote", "add", "origin", str(remote)],
                 ["push", "-q", "-u", "origin", "HEAD"]):  # fmt: skip
        subprocess.run([*git, *args], cwd=repo, check=True, env=os.environ | who)
    (repo / "ほか.txt").write_text("直している途中\n", "utf-8")
    subprocess.run([*git, "add", "ほか.txt"], cwd=repo, check=True)

    before, after = mp.command_parts(repo, [song(1), song(2)], -21.34)
    line = f"{before} --use 1 --drop 2 --level ふつう{after}"
    path = {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
    for _ in range(2):  # もう一度貼っても困らない
        r = subprocess.run(
            [shell, "-c", line], cwd=tmp_path, env=os.environ | who | path, capture_output=True,
            text=True,
        )  # fmt: skip
        assert r.returncode == 0 and r.stdout.endswith("終わりました\n"), r.stderr
    log = subprocess.run(
        [*git, "log", "--name-only", "--format=%s", "HEAD"], cwd=remote, capture_output=True,
        text=True, check=True,
    ).stdout.split()  # fmt: skip
    assert log[:2] == ["音楽の曲を選んだ・語りの大きさ-21.3LUFS", "config/music.csv"]
    assert (repo / "config/music.csv").read_text("utf-8").strip() == (
        f"run koten music choose --page {songs_mark([song(2), song(1)])}"
        " --use 1 --drop 2 --level ふつう"
    )


# --- 使う曲を決める ------------------------------------------------------------


def test_choose_list_remove_and_pick(env):
    env.bgm.mkdir(parents=True)
    rows = [song(n, file=f"00{n}.mp3") for n in (1, 2, 3)]
    write_music(env.path.parent, rows)
    for x in rows:
        (env.bgm / x.file).write_text("曲", "utf-8")
    assert env.run("choose").exit_code == 2
    assert "一覧に無い" in env.run("choose", "--use", "9").output
    res = env.run("choose", "--use", "1", "--use", "3", "--drop", "2", "--level", "小さめ")
    assert "動画で使う曲：1 番「曲1」・3 番「曲3」（大きさ：小さめ）" in res.output
    env.episode("E20261230-01", "2026-12-30")

    assert (
        "「使う」と決めた曲ではありません：2 番"
        in env.run("pick", "--episode", "latest", "--song", "2").output
    )
    assert env.run("pick", "--episode", "latest").exit_code == 2
    res = env.run("pick", "--episode", "latest", "--song", "3")
    assert res.exit_code == 0 and chosen(env.conn, "E20261230-01") == [rows[2].sha]
    assert "--from render" in res.output
    out = env.run("list").output
    assert "○ 3 番「曲3」" in out and "最後に使った動画 E20261230-01" in out and "× 2 番" in out
    res = env.run("pick", "--episode", "latest", "--song", "3", "--song", "1")
    assert "1 番「曲1」・3 番「曲3」" in res.output  # 動画で流れる順
    env.run("pick", "--episode", "latest", "--none")
    assert chosen(env.conn, "E20261230-01") == []

    res = env.run("remove", "--n", "2")
    assert res.exit_code == 0 and [s.n for s in env.songs()] == [1, 3]
    assert not (env.bgm / "002.mp3").exists() and (env.bgm / "003.mp3").exists()
    assert "動画で使う曲：なし" in env.run("choose", "--drop", "1", "--drop", "3").output


def test_an_old_page_does_not_choose_another_song(env):
    """外した曲の番号は、次に入れる曲が使う。前に開いたページの 1 行が、別の曲を選ばないように。"""
    write_music(env.path.parent, [song(1), song(2)])
    old = ["--page", songs_mark([song(1), song(2)])]
    write_music(env.path.parent, [song(1), song(2, sha="f" * 16), song(3)])
    res = env.run("choose", *old, "--use", "2", "--drop", "1")
    assert res.exit_code == 2 and "ページをもう一度作る" in res.output
    assert not any(x.use for x in env.songs())
    # 曲が増えただけなら、前に開いたページの 1 行も使える
    write_music(env.path.parent, [song(1), song(2), song(3)])
    assert env.run("choose", *old, "--use", "2", "--drop", "1").exit_code == 0
    assert [x.use for x in env.songs()] == ["いいえ", "はい", ""]


def test_a_song_put_aside_takes_back_the_approval(env):
    env.bgm.mkdir(parents=True)
    rows = [song(n, file=f"00{n}.mp3", use="はい") for n in (1, 2, 3)]
    write_music(env.path.parent, rows)
    for x in rows:
        (env.bgm / x.file).write_text("曲", "utf-8")

    def state(eid: str) -> str:
        return env.conn.execute(
            "SELECT state FROM episodes WHERE episode_id = ?", (eid,)
        ).fetchone()[0]

    for eid, day, to in (("E1", "2026-12-28", "published"), ("E2", "2026-12-30", "reviewed")):
        env.episode(eid, day)
        save_choice(env.conn, eid, rows[:2])
        env.conn.execute("UPDATE episodes SET state = ? WHERE episode_id = ?", (to, eid))
        env.conn.commit()
    # 動画に入っていない曲なら、何も変わらない
    assert "承認" not in env.run("choose", "--use", "1", "--use", "2", "--drop", "3").output
    out = env.run("remove", "--n", "2").output
    assert "承認済みの動画 E2 に" in out and "--episode E2 --from render" in out
    assert "公開した動画 E1 にも" in out
    assert (state("E1"), state("E2")) == ("published", "rendered")
    env.conn.execute("UPDATE episodes SET state = 'reviewed' WHERE episode_id = 'E2'")
    env.conn.commit()
    assert "承認を外しました" in env.run("choose", "--use", "3", "--drop", "1").output
    assert state("E2") == "rendered"


def test_two_terminals_do_not_make_the_same_video(env):
    """同じ回をもう 1 つのターミナルで作っているあいだは、待つように言って止まる。"""
    env.episode("E1", "2026-12-30")
    ask = ["render", "--episode", "latest", "--settings", str(env.path)]
    with hold(lock_path(env.s.ssd_root, "produce-E1")):
        res = CliRunner().invoke(app, ask)
    assert res.exit_code == 1 and "ほかのターミナルで、E1 の動画を作っている途中" in res.output
    assert "ほかのターミナル" not in CliRunner().invoke(app, ask).output  # 終われば動く


def test_a_broken_list_tells_what_to_do(env):
    (env.path.parent / "music.csv").write_text("n,title\n1,曲\n", "utf-8")
    res = env.run("list")
    assert res.exit_code == 2 and "Claude の会話に貼って" in res.output
