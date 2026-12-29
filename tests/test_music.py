"""音楽の一覧（koten.music）：読む・入れる・使う曲を決める・1 本の動画の曲を選ぶ。"""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

from koten.config import DEFAULT_CONFIG_DIR
from koten.music import (
    LICENSE,
    MUSIC_FILE,
    SOURCE,
    MusicLedgerError,
    Song,
    add_songs,
    choose,
    file_sha,
    load_music,
    look_for_songs,
    pick,
    remove,
    title_artist,
    write_music,
)


def song(n: int, **kw) -> Song:
    base = Song(
        n=n,
        title=f"曲{n}",
        artist="作者",
        file=f"曲{n} - 作者.mp3",
        sha=f"{n:016x}",
        seconds=180,
        checked_by="オーナー",
        checked_at="2026-12-30",
    )
    return replace(base, **kw)


def test_round_trip(tmp_path):
    assert load_music(tmp_path) == []  # ファイルが無ければ空
    rows = [song(1, use="はい", level="小さめ"), song(2, title='A, "B"', note="メモ")]
    write_music(tmp_path, rows)
    assert load_music(tmp_path) == rows


def test_the_real_list_keeps_the_rules():
    load_music(DEFAULT_CONFIG_DIR)  # オーナーが Mac で書いた一覧。決まりに合わなければ止まる


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"source": "Suno"}, "使えるのは"),
        ({"license": "帰属表示が必要"}, "使えるのは"),
        ({"checked_by": "Claude（オーナーが任せた）"}, "確かめた印"),
        ({"checked_by": ""}, "確かめた印"),
        ({"file": "../外の曲.mp3"}, "ファイルの名前"),
        ({"sha": "zz"}, "指紋"),
        ({"use": "たぶん"}, "use は"),
        ({"level": "最大"}, "level は"),
        ({"n": 0}, "番号"),
    ],
)
def test_rows_that_break_the_rules_stop(tmp_path, change, message):
    write_music(tmp_path, [song(1), replace(song(2), **change)])
    with pytest.raises(MusicLedgerError, match=message) as e:
        load_music(tmp_path)
    assert "3 行目" in str(e.value)


def test_same_number_twice_stops(tmp_path):
    write_music(tmp_path, [song(1), song(1, title="別の曲")])
    with pytest.raises(MusicLedgerError, match="同じ番号"):
        load_music(tmp_path)


def test_missing_column_is_named(tmp_path):
    (tmp_path / MUSIC_FILE).write_text("n,title\n1,曲\n", "utf-8")
    with pytest.raises(MusicLedgerError, match="artist"):
        load_music(tmp_path)


def test_only_the_library_songs_without_credit():
    assert SOURCE == "YouTube オーディオ ライブラリ" and LICENSE == "帰属表示が不要"


@pytest.mark.parametrize(
    ("name", "want"),
    [
        ("Allemande - Wahneta Meixsell.mp3", ("Allemande", "Wahneta Meixsell")),
        ("Slow - Quiet - The Band.mp3", ("Slow - Quiet", "The Band")),
        ("Allemande - Wahneta Meixsell (1).mp3", ("Allemande", "Wahneta Meixsell")),
        ("Rain.mp3", ("Rain", "")),
        ("Rain (2).mp3", ("Rain", "")),
        ("Sonata No-14.mp3", ("Sonata No-14", "")),
        ("か\u3099く - 作者.mp3", ("がく", "作者")),  # Mac の、濁点を分けた書き方
        (" - 作者だけ.mp3", ("- 作者だけ", "")),
    ],
)
def test_title_and_artist_from_the_file_name(name, want):
    assert title_artist(name) == want


DAY = 86400


def _put(folder, name: str, data: str, days_ago: float = 0.0):
    path = folder / name
    path.write_bytes(data.encode())
    os.utime(path, (NOW - days_ago * DAY,) * 2)
    return path


NOW = 1_800_000_000.0


def _look(folder, bgm, songs=(), *, seconds=lambda p: 180, marked=lambda p: True):
    return look_for_songs(folder, bgm, songs, now=NOW, seconds_of=seconds, is_marked=marked)


@pytest.fixture
def folders(tmp_path):
    folder, bgm = tmp_path / "Downloads", tmp_path / "bgm"
    folder.mkdir()
    bgm.mkdir()
    return folder, bgm


def test_new_songs_are_found_and_added_with_the_number_as_the_name(folders):
    folder, bgm = folders
    _put(folder, "Rain - A #1 100%?.mp3", "x", 1)
    _put(folder, "Allemande - Wahneta Meixsell.mp3", "y", 2)
    _put(folder, "Rain - A #1 100%? (1).mp3", "x", 0.5)  # 同じ曲を 2 度ダウンロードした
    got = _look(folder, bgm, [song(1), song(4)])
    assert [(x.n, x.title, x.artist) for x in got.new] == [
        (5, "Allemande", "Wahneta Meixsell"),  # 届いた順。番号は、一覧に入ったときの番号
        (6, "Rain", "A #1 100%?"),
    ]
    rows = add_songs([song(1), song(4)], got.new, bgm, day="2026-12-30")
    assert [(s.n, s.file, s.use, s.checked_by) for s in rows[2:]] == [
        (5, "005.mp3", "", "オーナー"),
        (6, "006.mp3", "", "オーナー"),
    ]
    assert (bgm / "006.mp3").read_text() == "x" and (folder / "Rain - A #1 100%?.mp3").exists()
    # もう一度見ると、もう入っている曲として数える
    again = _look(folder, bgm, rows)
    assert again.new == [] and [s.n for s in again.known] == [5, 6]


def test_the_owners_own_files_on_the_hdd_are_not_overwritten(folders):
    """曲の置き場所には、オーナーが前から持っている曲もある。同じ名前になる番号は飛ばす。
    番号だけの名前のファイルは、曲名が分からないので、尋ねない。"""
    folder, bgm = folders
    _put(folder, "Rain - A.mp3", "x", 2)
    _put(folder, "Night - B.mp3", "y", 1)
    _put(bgm, "001.mp3", "前からある曲", 90)
    _put(bgm, "003.mp3", "前からある曲 2", 90)
    got = _look(folder, bgm)
    assert [(x.n, x.title) for x in got.new] == [(2, "Rain"), (4, "Night")]
    rows = add_songs([], got.new, bgm, day="2026-12-30")
    assert [(s.n, s.file) for s in rows] == [(2, "002.mp3"), (4, "004.mp3")]
    assert (bgm / "001.mp3").read_text("utf-8") == "前からある曲"
    assert (bgm / "003.mp3").read_text("utf-8") == "前からある曲 2"


def test_old_files_and_other_sounds_are_only_counted(folders):
    folder, bgm = folders
    _put(folder, "old.mp3", "a", 15)
    _put(folder, "ボイスメモ.m4a", "b")
    _put(folder, "半分.mp3.crdownload", "c", 0.5)
    _put(folder, "前にやめた.mp3.crdownload", "c", 2)
    _put(folder, ".隠し.mp3", "d")
    _put(folder, "写真.jpg", "e")
    (folder / "フォルダ.mp3").mkdir()
    got = _look(folder, bgm)
    assert (got.new, got.others, got.unfinished) == ([], 3, 1)


def test_short_and_broken_songs_are_not_added(folders):
    folder, bgm = folders
    _put(folder, "短い - A.mp3", "s", 1)
    _put(folder, "ふつう - B.mp3", "n")

    def seconds(p):
        if p.name.startswith("こわれた"):
            raise RuntimeError("読めない")
        return 119 if p.read_text() == "s" else 120

    _put(folder, "こわれた - C.mp3", "z", 2)
    got = _look(folder, bgm, seconds=seconds)
    assert [x.title for x in got.new] == ["ふつう"] and got.new[0].n == 1
    assert got.short == [("短い", 119)] and got.unreadable == ["こわれた"]


def test_a_lost_file_is_put_back(folders):
    folder, bgm = folders
    src = _put(folder, "曲 - A.mp3", "x")
    lost = song(3, file="003.mp3", sha=file_sha(src))
    got = _look(folder, bgm, [lost])
    assert got.restored == [lost] and got.new == [] and got.known == []
    assert (bgm / "003.mp3").read_text() == "x"


def test_songs_put_straight_into_the_hdd_folder_are_found_once(folders):
    folder, bgm = folders
    _put(bgm, "昔の - A.mp3", "x", 90)
    got = _look(folder, bgm)
    assert [x.title for x in got.new] == ["昔の"]
    rows = add_songs([], got.new, bgm, day="2026-12-30")
    again = _look(folder, bgm, rows)
    assert (again.new, again.known, again.restored) == ([], [], [])


def test_only_files_in_downloads_may_lack_the_mark(folders):
    # HDD の曲のフォルダには、前からあった別の曲があるかもしれない。印の無いものは尋ねない
    folder, bgm = folders
    _put(folder, "届いた - A.mp3", "x")
    _put(bgm, "前からある.mp3", "y")
    got = _look(folder, bgm, marked=lambda p: False)
    assert [(x.title, x.marked) for x in got.new] == [("届いた", False)] and got.unmarked == 1


def test_a_refused_folder_is_an_error_not_an_empty_list(folders, monkeypatch):
    folder, bgm = folders

    def refuse(self):
        raise PermissionError("Operation not permitted")

    monkeypatch.setattr(type(folder), "iterdir", refuse)
    with pytest.raises(PermissionError):
        _look(folder, bgm)


def test_file_sha_changes_with_the_content(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"1")
    b.write_bytes(b"2")
    assert len(file_sha(a)) == 16 and file_sha(a) != file_sha(b)


def test_choose_writes_yes_no_and_one_level():
    rows = choose([song(1), song(2), song(3, use="はい")], use=[2], drop=[1], level="小さめ")
    assert [(s.use, s.level) for s in rows] == [("いいえ", ""), ("はい", "小さめ"), ("はい", "")]
    assert [s.n for s in rows if s.usable] == [2, 3]


@pytest.mark.parametrize(
    ("use", "drop", "level", "message"),
    [
        ([9], [], "ふつう", "一覧に無い"),
        ([], [9], "ふつう", "一覧に無い"),
        ([1], [1], "ふつう", "両方"),
        ([1], [], "最大", "大きさは"),
    ],
)
def test_choose_refuses_mistakes(use, drop, level, message):
    with pytest.raises(MusicLedgerError, match=message):
        choose([song(1)], use=use, drop=drop, level=level)


def test_remove():
    left, gone = remove([song(1), song(2)], [2])
    assert ([s.n for s in left], [s.n for s in gone]) == ([1], [2])
    with pytest.raises(MusicLedgerError, match="一覧に無い"):
        remove([song(1)], [2])


def test_pick_prefers_songs_not_used_lately():
    rows = [song(n, use="はい") for n in (1, 2, 3, 4)] + [song(5), song(6, use="いいえ")]
    assert [s.n for s in pick(rows, {}, 2)] == [1, 2]
    # 1・2 はいちばん新しい回、3 はその前の回で使った：まだの 4、次に 3
    assert [s.n for s in pick(rows, {1: 0, 2: 0, 3: 1}, 2)] == [4, 3]
    assert [s.n for s in pick(rows, {1: 0, 2: 0, 3: 1, 4: 2}, 2)] == [4, 3]
    assert pick([song(5)], {}, 2) == []  # 「はい」の曲が無ければ、音楽なし
    assert [s.n for s in pick(rows[:1], {1: 0}, 2)] == [1]  # 1 曲だけなら、続けて使う
