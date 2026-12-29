"""1 本の動画の音楽：曲を選んで残し、動画づくり（koten.render）に渡す（docs/music.md）。

- 選んだ曲は DB の media_usage（kind は music。path は曲のファイルの指紋）に残す。動画を作り直しても
  同じ曲になり、ほかの回は続けて同じ曲を使わない。path が空の行は「この動画は音楽なし」
- 動画に入れた曲は、動画づくりが media/<回>/render/music.json に残す（確認画面と承認の止めが読む）
- 「使う」と決めた曲が 1 つも無ければ、曲は空（動画の音は、語りだけの今までどおり）
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from koten.config import Settings
from koten.music import LARGE, NORMAL, SMALL, Song, file_sha, load_music, pick
from koten.render.music import RECORD, MusicError, Tune
from koten.review.actions import ReviewError

KIND = "music"
NO_MUSIC = ""  # 「この動画は音楽なし」の印（media_usage の path）
PER_EPISODE = 2  # 1 本で使う曲の数
UNDER_DB, STEP_DB = 20.0, 4.0  # settings の [music] が無いとき


def bgm_dir(s: Settings) -> Path:
    raw = str(s.raw["paths"].get("bgm_dir") or "")
    if not raw:
        raise MusicError("曲の置き場所がありません（config/settings.toml の [paths] の bgm_dir）")
    return Path(os.path.expanduser(raw))


def per_episode(s: Settings) -> int:
    return max(1, int(s.section("music").get("per_episode", PER_EPISODE)))


def under_db(conf: Mapping[str, Any], level: str) -> float:
    """語りより何 dB 小さくするか（小さめ・ふつう・大きめ。空はふつう）。"""
    base = float(conf.get("under_db", UNDER_DB))
    step = float(conf.get("step_db", STEP_DB))
    return base + {SMALL: step, NORMAL: 0.0, LARGE: -step}[level or NORMAL]


# --- 選んで残す ----------------------------------------------------------------


def chosen(conn: sqlite3.Connection, episode_id: str) -> list[str] | None:
    """この回に残してある曲の指紋。まだ選んでいなければ None、「音楽なし」と決めた回は []。"""
    rows = conn.execute(
        "SELECT path FROM media_usage WHERE episode_id = ? AND kind = ?", (episode_id, KIND)
    ).fetchall()
    if not rows:
        return None
    return [r[0] for r in rows if r[0] != NO_MUSIC]


def save_choice(conn: sqlite3.Connection, episode_id: str, songs: Sequence[Song]) -> None:
    """この回の曲を残す（空なら「音楽なし」）。"""
    _save(conn, episode_id, [x.sha for x in songs] or [NO_MUSIC])


def _save(conn: sqlite3.Connection, episode_id: str, paths: Sequence[str]) -> None:
    with conn:
        conn.execute(
            "DELETE FROM media_usage WHERE episode_id = ? AND kind = ?", (episode_id, KIND)
        )
        conn.executemany(
            "INSERT INTO media_usage(episode_id, kind, path) VALUES (?, ?, ?)",
            [(episode_id, KIND, p) for p in paths],
        )


def choose_for(conn: sqlite3.Connection, episode_id: str, songs: Sequence[Song]) -> None:
    """オーナーがこの回の曲を決めたとき（空なら「音楽なし」）。承認のあとなら、承認を外す。"""
    row = conn.execute("SELECT state FROM episodes WHERE episode_id = ?", (episode_id,)).fetchone()
    if row is None:
        raise ReviewError(f"{episode_id} という回はありません")
    if row["state"] in ("published", "discarded"):
        raise ReviewError(
            f"{episode_id} は {row['state']} です。公開した動画と取り消した回の曲は変えられません"
        )
    save_choice(conn, episode_id, songs)
    with conn:
        conn.execute(
            "UPDATE episodes SET state = 'rendered', state_msg = ? "
            "WHERE episode_id = ? AND state = 'reviewed'",
            ("音楽を選び直した。動画を作り直して、もう一度確かめて承認する", episode_id),
        )


def take_back(conn: sqlite3.Connection, shas: Collection[str]) -> tuple[list[str], list[str]]:
    """曲を「使わない」にしたか、外したとき：曲の入った承認済みの回の承認を外す。
    （承認を外した回, 曲の入った公開済みの回）を返す。公開した動画は変えられないので、
    知らせるだけ。"""
    marks = ",".join("?" * len(shas))
    rows = conn.execute(
        "SELECT DISTINCT episode_id, state FROM media_usage JOIN episodes USING (episode_id) "
        f"WHERE kind = ? AND state IN ('reviewed', 'published') AND path IN ({marks}) "
        "ORDER BY episode_id",
        (KIND, *shas),
    ).fetchall()
    taken = [r["episode_id"] for r in rows if r["state"] == "reviewed"]
    why = "動画の曲を使わないことにした。動画を作り直して、もう一度確かめて承認する"
    with conn:
        conn.executemany(
            "UPDATE episodes SET state = 'rendered', state_msg = ? WHERE episode_id = ?",
            [(why, eid) for eid in taken],
        )
    return taken, [r["episode_id"] for r in rows if r["state"] == "published"]


def last_used(
    conn: sqlite3.Connection, songs: Sequence[Song], episode_id: str = ""
) -> dict[int, tuple[int, str]]:
    """曲の番号 →（何番目に新しい回で使ったか。0 がいちばん新しい, その回）。
    取り消した回と episode_id の回は数えない。"""
    numbers = {x.sha: x.n for x in songs}
    rows = conn.execute(
        "SELECT m.episode_id, m.path FROM media_usage m JOIN episodes e USING (episode_id) "
        "WHERE m.kind = ? AND m.path != ? AND m.episode_id != ? AND e.state != 'discarded' "
        "ORDER BY e.created_at DESC, m.episode_id DESC",
        (KIND, NO_MUSIC, episode_id),
    ).fetchall()
    order: list[str] = []
    out: dict[int, tuple[int, str]] = {}
    for eid, sha in rows:
        if eid not in order:
            order.append(eid)
        if sha in numbers:
            out.setdefault(numbers[sha], (order.index(eid), eid))
    return out


def songs_for(
    conn: sqlite3.Connection, songs: Sequence[Song], episode_id: str, k: int
) -> list[Song]:
    """この回で流す曲（一覧の順）。残してある曲がどれも使えればそのまま、まだ選んでいないか、
    使えなくなった曲が混ざっていれば選び直して残す。「音楽なし」と決めた回と、使う曲が 1 つも
    無いときは空（残してあった曲は忘れる）。"""
    saved = chosen(conn, episode_id)
    if saved is not None:
        kept = [x for x in songs if x.sha in saved and x.usable]
        if len(kept) == len(saved):
            return kept
    fresh = pick(songs, {n: i for n, (i, _) in last_used(conn, songs, episode_id).items()}, k)
    if fresh or saved:
        _save(conn, episode_id, [x.sha for x in fresh])
    return sorted(fresh, key=lambda x: x.n)


# --- 動画づくりに渡す -----------------------------------------------------------


def tune_of(s: Settings, song: Song, level: str | None = None) -> Tune:
    """一覧の行を、動画づくりに渡す形にする。ファイルが無い・入れ替わったら止める。"""
    path = bgm_dir(s) / song.file
    if not path.is_file():
        raise MusicError(
            f"{song.n} 番の曲「{song.title}」のファイルが、HDD にありません（{path}）。"
            "YouTube の「オーディオ ライブラリ」で同じ曲をダウンロードして、"
            "曲を入れる 1 行（koten music add）をもう一度貼ってください。使わないことにした曲なら、"
            "Claude に伝えてください"
        )
    if file_sha(path) != song.sha:
        raise MusicError(
            f"{song.n} 番の曲「{song.title}」のファイルの中身が、一覧に入れたときと違います"
            f"（{path}）。ターミナルの文字をコピーして、Claude の会話に貼ってください"
        )
    level = (song.level if level is None else level) or NORMAL
    size = under_db(s.section("music"), level)
    return Tune(song.n, song.title, song.artist, path, size, song.sha, level)


def tunes_for(s: Settings, conn: sqlite3.Connection, episode_id: str) -> list[Tune]:
    """この回の動画に流す曲。流さない回は空。"""
    songs = songs_for(conn, load_music(s.config_dir), episode_id, per_episode(s))
    return [tune_of(s, x) for x in songs]


# --- 確認画面と承認 --------------------------------------------------------------


def inside(media: Path) -> dict[str, Any]:
    """完成した動画に入っている音楽の記録（koten.render.music.record）。音楽なしなら空。"""
    path = media / RECORD
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def music_issues(
    conn: sqlite3.Connection, config_dir: Path, episode_id: str, media: Path
) -> tuple[list[str], list[str]]:
    """音楽のことで承認できない理由と、注意。"""
    again = f"koten produce --episode {episode_id} --from render"
    songs = {x.sha: x for x in load_music(config_dir)}
    played = inside(media).get("songs") or []
    blockers, notes = [], []
    for row in played:
        song = songs.get(row["sha"])
        if song is None or not song.usable:
            blockers.append(
                f"動画の音楽に、「使う」と決めていない曲がある：「{row['title']}」（{again}）"
            )
        elif (song.level or NORMAL) != row["level"]:
            notes.append(
                f"音楽「{row['title']}」の大きさを、動画のあとで変えた"
                f"（{row['level']} → {song.level or NORMAL}。入れ直すなら {again}）"
            )
    saved = chosen(conn, episode_id)
    if saved is not None and sorted(saved) != sorted(row["sha"] for row in played):
        if not blockers:
            blockers.append(f"この回で選んだ音楽が、動画に入っていない（{again}）")
    elif saved is None and any(x.usable for x in songs.values()):
        notes.append(
            f"動画に音楽が入っていない（使うと決めた曲はある。入れるなら {again}、"
            f"入れないなら koten music pick --episode {episode_id} --none）"
        )
    return blockers, notes
