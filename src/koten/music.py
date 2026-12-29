"""音楽の一覧（config/music.csv）：語りの下に小さく流してよい曲（docs/music.md）。

2026-12-29 オーナー「1.はい」（語りの後ろで「オーディオ ライブラリ」の曲を小さく流す仕組み）。

- 使うのは、YouTube の公式の「オーディオ ライブラリ」の「帰属表示が不要」の曲だけ。ほかの音源・
  ほかの決まりの行は、読むときに止める
- 一覧に入るのは、オーナーが Mac で「帰属表示が不要」と確かめた曲だけ（checked_by がオーナー）
- 曲のファイルは HDD（settings の bgm_dir）に置く。GitHub に入れるのは、この一覧だけ。
  一覧を書くのは Mac だけ（クラウドでは書かない。両方で書くと、つなぐときにぶつかる）
- 動画に流すのは、オーナーが聞いて選んだ曲（use が「はい」）だけ。1 曲も無ければ、音楽なし
- sha は曲のファイルの中身の指紋。入れ替わったファイルは使わない
"""

from __future__ import annotations

import csv
import hashlib
import itertools
import re
import shutil
import unicodedata
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

from koten.db import HUMAN_CHECKER

MUSIC_FILE = "music.csv"
SOURCE = "YouTube オーディオ ライブラリ"
LICENSE = "帰属表示が不要"
YES, NO = "はい", "いいえ"
SMALL, NORMAL, LARGE = "小さめ", "ふつう", "大きめ"
LEVELS = (SMALL, NORMAL, LARGE)
MIN_SECONDS = 120  # これより短い曲は入れない（10 分を超える動画で、何度もくり返すことになる）
NEW_DAYS = 14  # 「ダウンロード」フォルダでは、これより新しいファイルだけを見る
# ダウンロードの途中のファイル（Chrome・Safari・Firefox）
UNFINISHED = (".crdownload", ".download", ".part")
UNFINISHED_DAYS = 1  # これより古い途中のファイルは、やめたダウンロードの残り
_SHA = re.compile(r"[0-9a-f]{16}$")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_NUMBER = re.compile(r"\d{3,}$")  # HDD でのファイルの名前（003.mp3）
_COPY = re.compile(r"\s*\(\d+\)$")  # 同じ名前を 2 度ダウンロードしたときの「 (1)」


class MusicLedgerError(ValueError):
    """音楽の一覧が読めない・決まりに合わないとき。"""


@dataclass(frozen=True)
class Song:
    n: int  # 番号（オーナーにもこの番号で見せる）
    title: str
    artist: str
    file: str  # bgm_dir の中のファイルの名前
    sha: str
    seconds: int
    source: str = SOURCE
    license: str = LICENSE
    checked_by: str = ""
    checked_at: str = ""
    use: str = ""  # 空（まだ決めていない）・はい・いいえ
    level: str = ""  # 小さめ・ふつう・大きめ（空はふつう）
    note: str = ""

    @property
    def usable(self) -> bool:
        """動画に流してよいか。"""
        return self.use == YES


COLUMNS = tuple(f.name for f in fields(Song))


def load_music(config_dir: Path) -> list[Song]:
    """一覧を読む（ファイルが無ければ空）。決まりに合わない行があれば止める。"""
    path = config_dir / MUSIC_FILE
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if missing := [c for c in COLUMNS if c not in (reader.fieldnames or [])]:
            raise MusicLedgerError(f"config/{MUSIC_FILE} に列がありません：{'・'.join(missing)}")
        songs = [_song(row, line) for line, row in enumerate(reader, start=2)]
    numbers = [s.n for s in songs]
    if twice := sorted({n for n in numbers if numbers.count(n) > 1}):
        raise MusicLedgerError(f"config/{MUSIC_FILE} に同じ番号があります：{twice}")
    return songs


def _song(row: Mapping[str, str | None], line: int) -> Song:
    where = f"config/{MUSIC_FILE} の {line} 行目"
    v = {c: (row.get(c) or "").strip() for c in COLUMNS}
    if not v["n"].isdigit() or int(v["n"]) < 1:
        raise MusicLedgerError(f"{where}：番号（n）は 1 から始まる数で書く")
    if not v["title"] or not v["file"] or Path(v["file"]).name != v["file"]:
        raise MusicLedgerError(f"{where}：曲名（title）とファイルの名前（file）を書く")
    if not _SHA.match(v["sha"]) or not v["seconds"].isdigit():
        raise MusicLedgerError(f"{where}：ファイルの指紋（sha）か長さ（seconds）が正しくない")
    if v["source"] != SOURCE or v["license"] != LICENSE:
        raise MusicLedgerError(
            f"{where}：使えるのは「{SOURCE}」の「{LICENSE}」の曲だけ"
            f"（この行は「{v['source']}」「{v['license']}」）"
        )
    if v["checked_by"] != HUMAN_CHECKER or not _DAY.match(v["checked_at"]):
        raise MusicLedgerError(f"{where}：オーナーが「{LICENSE}」を確かめた印がない")
    if v["use"] not in ("", YES, NO) or v["level"] not in ("", *LEVELS):
        raise MusicLedgerError(
            f"{where}：use は「{YES}」「{NO}」か空、level は{'・'.join(LEVELS)}か空で書く"
        )
    return Song(**{**v, "n": int(v["n"]), "seconds": int(v["seconds"])})


def write_music(config_dir: Path, songs: Iterable[Song]) -> None:
    path = config_dir / MUSIC_FILE
    tmp = path.with_suffix(".csv.part")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows({c: getattr(s, c) for c in COLUMNS} for s in songs)
    tmp.replace(path)


# --- 曲を入れる ----------------------------------------------------------------


@dataclass(frozen=True)
class NewSong:
    n: int  # 一覧に入ったときの番号
    path: Path
    sha: str
    title: str
    artist: str
    seconds: int
    marked: bool  # 「オーディオ ライブラリ」のファイルらしい印があるか（手がかり）


@dataclass
class Found:
    """フォルダを見た結果。"""

    new: list[NewSong] = field(default_factory=list)  # 一覧に無い曲（番号の順）
    restored: list[Song] = field(default_factory=list)  # 一覧にあり、HDD に戻したファイル
    known: list[Song] = field(default_factory=list)  # もう一覧にある曲
    short: list[tuple[str, int]] = field(default_factory=list)  # 短すぎる曲（曲名・秒）
    unreadable: list[str] = field(default_factory=list)
    others: int = 0  # 見なかった音のファイル（古いもの・mp3 でないもの）
    unmarked: int = 0  # 曲の置き場所にじかにあって、印の無いファイル（使わない）
    unfinished: int = 0  # ダウンロードの途中のファイル


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()[:16]


def title_artist(file_name: str) -> tuple[str, str]:
    """ダウンロードしたファイルの名前（「曲名 - 作者.mp3」）から、曲名と作者。
    作者が分からなければ空。"""
    stem = _COPY.sub("", unicodedata.normalize("NFC", Path(file_name).stem)).strip()
    title, sep, artist = stem.rpartition(" - ")
    return (title.strip(), artist.strip()) if sep and title.strip() else (stem, "")


def _arrived(path: Path) -> float:
    st = path.stat()
    return max(st.st_mtime, getattr(st, "st_birthtime", 0.0))  # Mac では、ファイルができた時刻も


def look_for_songs(
    folder: Path,
    bgm: Path,
    songs: Sequence[Song],
    *,
    now: float,
    seconds_of: Callable[[Path], float],
    is_marked: Callable[[Path], bool],
) -> Found:
    """folder（ふつうは「ダウンロード」）に新しく届いた mp3 と、曲の置き場所 bgm にじかに置かれた
    mp3 から、一覧に無い曲を探す。一覧にあってファイルだけ無い曲は、bgm に戻す。

    フォルダは iterdir で見る（glob は、Mac が見せるのを断ったときも、空と答える）。"""
    found = Found()
    by_sha = {s.sha: s for s in songs}
    paths: list[Path] = []
    for p in sorted(folder.iterdir()):
        suffix = p.suffix.lower()
        if p.name.startswith("."):
            continue
        if suffix in UNFINISHED:
            found.unfinished += now - _arrived(p) <= UNFINISHED_DAYS * 86400
        elif suffix == ".mp3" and p.is_file() and now - _arrived(p) <= NEW_DAYS * 86400:
            paths.append(p)
        elif suffix in (".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".aiff"):
            found.others += 1
    paths.sort(key=lambda p: (_arrived(p), p.name))
    # 番号だけの名前は、前に入れた曲の残り（曲名が分からないので、尋ねない）
    placed = [
        p
        for p in (sorted(bgm.iterdir()) if bgm.is_dir() and bgm != folder else ())
        if p.suffix.lower() == ".mp3" and not p.name.startswith(".") and not _NUMBER.match(p.stem)
    ]
    seen: set[str] = set()
    numbers = free_numbers(songs, bgm)
    for p in [*paths, *placed]:
        title, artist = title_artist(p.name)
        try:
            sha, seconds = file_sha(p), round(seconds_of(p))
        except Exception:  # 1 つが読めなくても、ほかの曲は入れる
            found.unreadable.append(title)
            continue
        if sha in seen:
            continue
        seen.add(sha)
        if song := by_sha.get(sha):
            if not (bgm / song.file).is_file():
                copy_song(p, bgm / song.file, sha)
                found.restored.append(song)
            elif p not in placed:
                found.known.append(song)
            continue
        marked = is_marked(p)
        if p in placed and not marked:
            found.unmarked += 1
            continue
        if seconds < MIN_SECONDS:
            found.short.append((title, seconds))
            continue
        found.new.append(NewSong(next(numbers), p, sha, title, artist, seconds, marked))
    return found


def _file_name(n: int) -> str:
    return f"{n:03d}.mp3"


def free_numbers(songs: Sequence[Song], bgm: Path) -> Iterator[int]:
    """新しい曲に付ける番号。HDD に同じ名前のファイルがある番号は飛ばす（オーナーが前から置いている
    曲を、上書きしないため）。"""
    for n in itertools.count(max((s.n for s in songs), default=0) + 1):
        if not (bgm / _file_name(n)).exists():
            yield n


def copy_song(src: Path, dest: Path, sha: str) -> None:
    """曲を写す（途中で止まっても、半分のファイルを残さない）。元のファイルは消さない。"""
    tmp = dest.with_name(dest.name + ".part")
    shutil.copyfile(src, tmp)
    if file_sha(tmp) != sha:
        tmp.unlink()
        raise OSError(f"{src.name} を写せませんでした")
    tmp.replace(dest)


def add_songs(songs: Sequence[Song], new: Sequence[NewSong], bgm: Path, *, day: str) -> list[Song]:
    """オーナーが「帰属表示が不要」と確かめた曲を bgm に写し、一覧に足した並び。

    HDD でのファイルの名前は番号（003.mp3）。曲名の記号や、同じ名前のちがう曲に困らないように。"""
    out = list(songs)
    for x in new:
        name = _file_name(x.n)
        copy_song(x.path, bgm / name, x.sha)
        out.append(
            Song(
                n=x.n,
                title=x.title,
                artist=x.artist,
                file=name,
                sha=x.sha,
                seconds=x.seconds,
                checked_by=HUMAN_CHECKER,
                checked_at=day,
            )
        )
    return out


# --- 使う曲を決める ------------------------------------------------------------


def _check_numbers(songs: Sequence[Song], numbers: Iterable[int]) -> None:
    if missing := sorted(set(numbers) - {s.n for s in songs}):
        raise MusicLedgerError(f"一覧に無い番号です：{'・'.join(map(str, missing))}")


def songs_mark(songs: Iterable[Song]) -> str:
    """番号と曲の組み合わせの目印。聞き比べのページを作ったあとに、同じ番号が別の曲になったことに
    気づくため（外した曲の番号は、次に入れる曲が使う）。"""
    text = "\n".join(f"{s.n}:{s.sha}" for s in sorted(songs, key=lambda s: s.n))
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def choose(
    songs: Sequence[Song],
    *,
    use: Collection[int],
    drop: Collection[int] = (),
    level: str = NORMAL,
) -> list[Song]:
    """オーナーが聞いて決めた結果を書いた並び。use は使う番号、drop は使わない番号、level は
    use の曲の大きさ。どちらにも無い番号は、前のまま。"""
    _check_numbers(songs, [*use, *drop])
    if both := sorted(set(use) & set(drop)):
        raise MusicLedgerError(
            f"「使う」と「使わない」の両方にあります：{'・'.join(map(str, both))}"
        )
    if level not in LEVELS:
        raise MusicLedgerError(f"大きさは{'・'.join(LEVELS)}のどれかで書く（「{level}」）")
    out = []
    for s in songs:
        if s.n in use:
            s = replace(s, use=YES, level=level)
        elif s.n in drop:
            s = replace(s, use=NO)
        out.append(s)
    return out


def remove(songs: Sequence[Song], numbers: Collection[int]) -> tuple[list[Song], list[Song]]:
    """まちがえて入れた曲を除いた並びと、除いた曲。"""
    _check_numbers(songs, numbers)
    return [s for s in songs if s.n not in numbers], [s for s in songs if s.n in numbers]


def pick(songs: Sequence[Song], last_used: Mapping[int, int], k: int) -> list[Song]:
    """1 本の動画で流す曲：使ってよい曲のうち、ほかの回で使ってから長くたったものから k 曲。

    last_used は番号 → 何番目に新しい回で使ったか（0 がいちばん新しい回）。使っていない曲が先、
    同じなら一覧の順。"""
    ready = [s for s in songs if s.usable]
    ready.sort(key=lambda s: (-last_used[s.n] if s.n in last_used else -(10**9), s.n))
    return ready[:k]
