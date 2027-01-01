"""1回分の動画づくりの段（koten voice・visuals・render・kit・review・produce の中身）。

段ごとに HDD の media/<回>/ に結果を残し、次の段はそれを読む（途中からやり直せる）。
回の状態：script_done → voiced（音声）→ rendered（動画と G7）→ reviewed（人の承認）。
注意（承認は止めないもの）は media/<回>/warnings.json に段ごとに残し、確認画面に出す。
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from koten.config import REPO_ROOT, Settings
from koten.llm import ChatLLM, make_llm
from koten.media.model import (
    MANIFEST,
    SHOTS,
    CardSpec,
    ReviewBundle,
    Sentence,
    ShotList,
    VoiceManifest,
    exports_dir,
    media_dir,
)
from koten.media.prepare import (
    card_specs,
    chapter_ranges,
    kit_input,
    prepare_lines,
    s_chapter_ranges,
    used_ids,
    uses_estat_api,
)
from koten.media.s_screens import s_card_specs
from koten.review.actions import voice_decided
from koten.stats.estat import ESTAT_API_CREDIT
from koten.why import is_why
from koten.why.source import people_line

if TYPE_CHECKING:
    from koten.media.model import Line
    from koten.media.screen_brief import Screen
    from koten.visuals.pictures import PictureSet
    from koten.visuals.scenes import Scene
    from koten.visuals.screens import Part, ScreenPicture, ScreenSet
    from koten.visuals.shots import Beat

TEMPLATES = REPO_ROOT / "templates"
PHOTO_EPISODES = 5  # 同じ写真は直近5回で使わない（SPEC §8.10）
VOICE_STATES = {"script_done", "voiced", "rendered", "reviewed"}
NO_SCRIPT = {"planned", "error"}  # 台本が無いか、書き直す前の台本だけが残っている
# 画面・組み立て・キットは、音声のあと（voiced 以降）だけ。差し戻した回・取り消した回では動かさない
AFTER_VOICE = {"voiced", "rendered", "reviewed"}
# 不合格なら承認できないゲート。G3 の「人の確認へ」・G6・視聴の確かめは注意にとどめる（SPEC §8.8）
BLOCKING_GATES = ("schema", "G1", "G2", "G4", "G5", "G7")
WARNINGS = "warnings.json"
THUMBS = "kit/thumbs.json"


class ProduceError(RuntimeError):
    pass


@dataclass
class Episode:
    episode_id: str
    state: str
    script: dict[str, Any]
    verification: dict[str, Any]
    data: Any  # koten.script.data.EpisodeData
    resolver: Any  # koten.script.placeholders.Resolver


def _take_decided(take: dict[str, Any]) -> bool:
    return bool(take.get("text") or take.get("audio_path") or take.get("skip"))


def load_episode(
    conn: sqlite3.Connection, ssd_root: Path, episode_id: str, config_dir: Path | None = None
) -> Episode:
    """回を読む。config_dir を渡すと、形式 S の回は短い言い方・先人・的の台帳も読む。"""
    from koten.plan.persona import PersonaError
    from koten.plan.targets import TargetsError
    from koten.sayings import SayingsError
    from koten.script import gates
    from koten.script.data import EpisodeData
    from koten.senjin import SenjinError
    from koten.shortlines import ShortLinesError

    row = conn.execute(
        "SELECT state, script_json, verification_json, human_take FROM episodes "
        "WHERE episode_id = ?",
        (episode_id,),
    ).fetchone()
    if row is None:
        raise ProduceError(f"{episode_id} という回はありません")
    if not row["script_json"]:
        raise ProduceError(f"{episode_id} の台本がありません（koten script が先）")
    script = json.loads(row["script_json"])
    # koten script --force は台本の人の一言を空にするので、決めてあれば列から戻す
    saved = json.loads(row["human_take"]) if row["human_take"] else {}
    take = script.get("human_take") or {}
    if not _take_decided(take) and isinstance(saved, dict) and _take_decided(saved):
        script["human_take"] = {**take, **saved}
    try:
        data = EpisodeData.load(conn, ssd_root, episode_id, config_dir=config_dir)
    except TargetsError as e:
        if config_dir is None:
            raise ProduceError(f"台帳を読めない：{e}") from e
        raise ProduceError(ledger_read_error(config_dir, e)) from e
    except (ShortLinesError, SenjinError, SayingsError, PersonaError) as e:
        raise ProduceError(f"台帳を読めない：{e}") from e
    return Episode(
        episode_id,
        row["state"],
        script,
        json.loads(row["verification_json"] or "{}"),
        data,
        gates.resolver_for(data, script),
    )


def s_ledger_problems(ep: Episode) -> list[str]:
    """形式 S の回で、確かめた短い言い方が足りない理由（直し方つき）。A〜D は無い。"""
    if ep.script.get("format") != "S":
        return []
    from koten.script.s_run import short_problems

    return short_problems(ep.data)


def _require_ledgers(ep: Episode) -> None:
    if problems := s_ledger_problems(ep):
        raise ProduceError(f"{ep.episode_id} の台帳に問題があります：{'／'.join(problems)}")


def _require(ep: Episode, states: set[str], what: str) -> None:
    if ep.state not in states:
        raise ProduceError(
            f"{ep.episode_id} は {ep.state} です。{what}は音声のあとで作ります"
            f"（uv run koten produce --episode {ep.episode_id}）"
        )


def _set_state(
    conn: sqlite3.Connection, episode_id: str, state: str, msg: str, **cols: Any
) -> None:
    sets = "".join(f", {k} = ?" for k in cols)
    with conn:
        conn.execute(
            f"UPDATE episodes SET state = ?, state_msg = ?{sets} WHERE episode_id = ?",
            (state, msg, *cols.values(), episode_id),
        )


def _save_warnings(media: Path, step: str, warnings: list[str]) -> None:
    path = media / WARNINGS
    data = json.loads(path.read_text("utf-8")) if path.exists() else {}
    data[step] = warnings
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")


def load_warnings(media: Path) -> list[str]:
    path = media / WARNINGS
    if not path.exists():
        return []
    return [w for ws in json.loads(path.read_text("utf-8")).values() for w in ws]


def photos_dir(s: Settings) -> Path:
    return Path(os.path.expanduser(s.raw["paths"].get("photos_dir", "")))


def dictionary_words(conn: sqlite3.Connection, ep: Episode) -> list[tuple[str, str]]:
    """読み上げの辞書に入れる語：この回の一節と名言の、作品名と著者・訳者の名前（書誌に読みがあるもの）。

    旧字体の名前（芥川龍之介）は、読み上げで新字体（芥川竜之介）に直した形でも引けるよう両方入れる。
    """
    from koten.voice.reading import modernize

    ids = used_ids(ep.script, ep.resolver.numbers)
    words: dict[str, str] = {}

    def add(surface: str, yomi: str) -> None:
        for form in dict.fromkeys([surface, modernize(surface)]):
            words.setdefault(form, yomi)

    found = [ep.resolver.candidates.get(cid) or {} for cid in ids["quotes"]]
    rows = [(c.get("work_id"), c.get("author_ids"), c.get("translator_ids")) for c in found]
    # 名言：作品の名前と、言葉を言った人の名前を、すぐ次の段落で読む
    said = [ep.resolver.sayings[m] for m in ids["sayings"] if m in ep.resolver.sayings]
    rows += [(m.work_id, [m.person_id] if m.person_id else [], []) for m in said]
    for work_id, authors, translators in rows:
        w = conn.execute(
            "SELECT title, title_yomi FROM works_meta WHERE work_id = ?", (work_id,)
        ).fetchone()
        if w and w["title"] and w["title_yomi"]:
            add(w["title"], w["title_yomi"])
        for pid in [*(authors or []), *(translators or [])]:
            p = conn.execute(
                "SELECT name, name_yomi FROM persons WHERE person_id = ?", (pid,)
            ).fetchone()
            if p and p["name"] and p["name_yomi"]:
                add(p["name"], p["name_yomi"])
    return sorted(words.items())


# --- 音声 ---------------------------------------------------------------------


def spoken_lines(s: Settings, ep: Episode) -> list[Line]:
    """読み上げる段落の並び（読みの直しと、数字の画面の長さを入れたもの）。"""
    from koten.voice.reading import load_overrides, load_word_readings

    return prepare_lines(
        ep.script,
        ep.resolver,
        load_overrides(s.config_dir / "readings.csv"),
        load_word_readings(s.config_dir / "reading_words.csv"),
        number_hold=float(s.section("video").get("number_screen_sec", 8)),
    )


def _who(ep: Episode) -> str:
    """例え話の人物（AI に渡す「名前・仕事・…」）。"""
    plan = ep.data.plan or {}
    persona = plan.get("persona") or {}
    about = [str(persona[k]) for k in ("name", "job", "stage") if persona.get(k)]
    if others := people_line(plan.get("people") or {}):
        about.append(f"ほかに出てくる人：{others}")
    return "・".join(about)


def _s_script(s: Settings, conn: sqlite3.Connection, episode_id: str) -> Episode:
    """台本のできた、形式 S の回（声を作る前でもよい）。"""
    ep = load_episode(conn, s.ssd_root, episode_id, s.config_dir)
    if ep.state not in VOICE_STATES:
        raise ProduceError(f"{episode_id} は {ep.state}。台本（script_done）のあとで作ります")
    if ep.script.get("format") != "S":
        raise ProduceError(f"{episode_id} は形式 S の回ではありません（絵は形式 S の回だけ）")
    _require_ledgers(ep)
    return ep


def plan_pictures(
    s: Settings, conn: sqlite3.Connection, episode_id: str, *, day: str
) -> tuple[PictureSet, int, int]:
    """台本の、画面に文字の出ない語りを区切って、描く絵の一覧（config/pictures/<回>）を書く。

    声を作る前でもよい（区切りは文の切れ目で決め、秒は字数からの見積もり）。（一覧・前の一覧から
    持ち越した絵の数・語りが変わって old に移した絵の数）を返す。
    """
    from koten.visuals import pictures as pc

    ep = _s_script(s, conn, episode_id)
    cards = {x.seg_id: "" for x in s_card_specs(ep.script, ep.resolver)}
    timing = pc.estimate_timing(spoken_lines(s, ep), episode_id)
    new = pc.PictureSet(
        episode_id,
        day,
        pc.pictures_dir(s.config_dir, episode_id),
        pc.split_narration(timing, cards),
        _who(ep),
    )
    try:
        kept, left = pc.renew(pc.load_pictures(s.config_dir, episode_id), new)
    except pc.PicturesError as e:
        raise ProduceError(str(e)) from e
    return new, kept, left


def plan_screens(s: Settings, ep: Episode, *, day: str) -> tuple[list[Screen], ScreenSet]:
    """台本の順の画面と、その絵の一覧（まだ描いていない）。AI は使わない。同じ台本なら、いつ作っても
    同じ区切りになる（時刻は、本物の声ではなく、画面の文の字数からの見積もり。あとから変わる読みと、
    一覧を作ったあとで録る人の一言は、数えない）。"""
    from koten.media.screen_brief import build_screens
    from koten.media.thumbs import read_thumbs, thumb_words
    from koten.visuals.listener import cat_corners
    from koten.visuals.pictures import estimate_timing
    from koten.visuals.screens import ScreenSet, screen_pictures, screens_dir

    specs = s_card_specs(ep.script, ep.resolver)
    lines = [x for x in spoken_lines(s, ep) if x.kind != "human_take"]
    script = [replace(x, reading=x.display) for x in lines]
    timing = estimate_timing(script, ep.episode_id)
    screens = build_screens(timing, specs)
    listed = ScreenSet(
        ep.episode_id,
        day,
        screens_dir(s.config_dir, ep.episode_id),
        screen_pictures(screens, cat_corners(timing)),
        _who(ep),
        {x.seg_id: x for x in specs},
        thumb_words(ep.script, ep.data.plan, ep.resolver, read_thumbs(s.config_dir), []),
    )
    return screens, listed


@dataclass(frozen=True)
class Brief:
    """画面ごとに入れる要素の一覧（koten scenes brief）。"""

    text: str  # ChatGPT に渡す文
    problems: list[str]
    kept: int  # 前の一覧から持ち越した絵の数
    left: int  # 語りが変わって old に移した絵の数
    todo: list[int]  # まだ絵の無い画面の番号
    written: list[int]  # AI が場面を書いた画面の番号（ほかの場面は、前の一覧のまま）


def screen_brief(
    s: Settings,
    conn: sqlite3.Connection,
    episode_id: str,
    *,
    day: str,
    before: str = "",
    force: bool = False,
    llm: Any = None,
) -> Brief:
    """画面ごとに入れる要素の一覧を書き、プログラムが読む形を config/screens/<回> に置く。

    before は、前に書いた一覧。台本が変わっていなければ、AI を呼ばずにそのまま返す（オーナーが
    ChatGPT に渡した一覧の番号と絵を、ずらさないため）。台本が変わっていれば止まり、force なら
    書き直す。場面の空いた画面が残る一覧と、「おまかせ」の画面がいまの決まりと違う一覧も書き直す。
    書き直しても、語りが同じ画面の場面と、くり返し出る人の姿は変えない。AI が 1 枚も書けなければ、
    何も書かずに止める。
    """
    from koten.media import screen_brief as sb
    from koten.visuals.pictures import PicturesError, renew
    from koten.visuals.screens import load_screens, spans

    ep = _s_script(s, conn, episode_id)
    screens, listed = plan_screens(s, ep, day=day)
    try:
        old = load_screens(s.config_dir, episode_id)
    except PicturesError as e:
        raise ProduceError(str(e)) from e
    if before and not force and not sb.same_screens(before, screens):
        raise ProduceError(
            "前に書いた画面の一覧が、いまの台本と合いません（先に git pull で受け取った絵をそろえ、"
            "書き直すときは --force。語りが変わらない画面は、場面と絵と「はい」を持ち越します）"
        )
    persona = _who(ep)
    sb.leave_open(screens, ep.script, persona.split("・")[0])
    fresh = force or not before or sb.UNWRITTEN in before or not sb.same_open(before, screens)
    people = old.looks if old else {}
    problems: list[str] = []
    told: list[Screen] = []
    if fresh:
        sb.keep_scenes(before, screens)
        told = [x for x in screens if not x.scene]
    if told or (fresh and not people):
        conf = s.section("llm.scenes")
        if llm is None and not conf:
            raise ProduceError("AI の設定（settings の [llm.scenes]）がありません")
        drawn = old and any(not old.issues(p) for p in old.pictures)
        people, problems = sb.describe(
            screens,
            llm=llm or make_llm(conf),
            prompts_dir=TEMPLATES.parent / "prompts",
            persona=persona,
            source=sb.story_source(ep.data),
            looks=people if before or drawn else {},  # 残した場面と受け取った絵の人と、同じ姿で頼む
        )
        if told and not any(x.scene for x in told):
            raise ProduceError(f"AI が画面の場面を書けず、一覧は書いていません（{problems[0]}）")
    listed.looks = people
    kept, left = renew(old, listed)
    todo = [p.n for p in listed.pictures if listed.issues(p)]
    if fresh:
        note = f"新しく頼むのは画面{spans(todo)} だけ。" if todo else "新しく頼む画面は無い。"
        text = sb.to_markdown(
            ep.resolver.resolve(ep.script.get("title") or episode_id),
            screens,
            head=(TEMPLATES / sb.HEAD_FILE).read_text("utf-8"),
            day=day,
            people=people,
            note=f"{note}ほかの画面は、前に受け取った絵を使う。" if kept else "",
        )
    return Brief(text if fresh else before, problems, kept, left, todo, [x.n for x in told])


def thumb_brief(s: Settings, conn: sqlite3.Connection, episode_id: str, *, day: str) -> str:
    """サムネイルの絵を ChatGPT に頼む指示文のページ。悩みの無い回は空。AI は使わない。

    この回の絵をもう受け取っていれば（config/screens/<回>/thumb_*.png）、その絵を練り直す文にする。"""
    from koten.media import thumbs as th
    from koten.visuals.drawn import SCREENS_DIR

    ep = load_episode(conn, s.ssd_root, episode_id, s.config_dir)
    worry, feel = th.thumb_worry(ep.data.plan or {}, th.read_thumbs(s.config_dir))
    if not worry:
        return ""
    if ep.state in NO_SCRIPT:
        raise ProduceError(f"{episode_id} は {ep.state}。台本（script_done）のあとで作ります")
    head = (TEMPLATES / th.PROMPT_FILE).read_text("utf-8")
    old = th.thumb_pictures(s.config_dir, episode_id)
    script = th.script_text(spoken_lines(s, ep))
    prompt = th.thumb_prompt(head, worry, feel, script, again=bool(old))
    return th.thumb_markdown(
        worry,
        prompt,
        day=day,
        old=[f"config/{SCREENS_DIR}/{episode_id}/{p.name}" for p in old],
    )


def _ready_to_read(s: Settings, conn: sqlite3.Connection, episode_id: str) -> Episode:
    """声を作れる回（台本のあと。台帳に問題が無い）。"""
    ep = load_episode(conn, s.ssd_root, episode_id, s.config_dir)
    if ep.state not in VOICE_STATES:
        raise ProduceError(f"{episode_id} は {ep.state}。台本（script_done）のあとで作ります")
    _require_ledgers(ep)
    return ep


def _read_aloud(
    s: Settings,
    conn: sqlite3.Connection,
    ep: Episode,
    out: Path,
    client: Any,
    listener_client: Any,
    log: Callable[[str], None],
) -> tuple[VoiceManifest, dict[str, Any]]:
    """台本を VOICEVOX で読み、out の voice/ に書く。使った声（段の種類 → クライアント）も返す。"""
    from koten.script.s_listener import LISTENER_KIND
    from koten.voice.synth import synthesize
    from koten.voice.voicevox import VoiceError, VoicevoxClient

    conf = s.section("voicevox")
    lines = spoken_lines(s, ep)
    if client is None:
        client = VoicevoxClient(
            conf.get("endpoint", "http://127.0.0.1:50021"), int(conf["speaker_id"])
        )
    if any(x.kind == LISTENER_KIND for x in lines):
        if "listener_speaker_id" not in conf:
            raise ProduceError(
                "台本に聞き手の猫の段があります。settings の [voicevox] に"
                " listener_speaker_id（猫使ビィ＝58）を書いてください"
            )
        if listener_client is None:  # 猫の声は別のクライアント（audio_query と synthesis が対）
            listener_client = VoicevoxClient(
                conf.get("endpoint", "http://127.0.0.1:50021"),
                int(conf["listener_speaker_id"]),
                setting="listener_speaker_id",
            )
        try:  # 猫の声がエンジンに入っているか、合成の前に確かめる（同じ手元のエンジン）
            has_cat_voice = listener_client.has_speaker(listener_client.speaker_id)
        except (VoiceError, AttributeError):
            has_cat_voice = True  # 確かめられないときは合成に任せる（そこで詳しい文が出る）
        if not has_cat_voice:
            raise ProduceError(
                f"settings の [voicevox] listener_speaker_id（{listener_client.speaker_id}）の声が"
                "VOICEVOX に入っていません。猫使ビィ（58）を入れるか、番号を確かめてください"
            )
    else:
        listener_client = None
    added = client.register_words(dictionary_words(conn, ep), log=log)  # 辞書はエンジンに 1 度だけ
    if added:
        log(f"読み上げの辞書に {added} 語を足しました（作品名・人名の読み）")
    manifest = synthesize(
        lines,
        out,
        client,
        listener_client=listener_client,
        episode_id=ep.episode_id,
        speed_scale=float(conf.get("speed_scale", 1.0)),
        pause_sentence=float(conf.get("pause_sentence", 0.25)),
        pause_segment=float(conf.get("pause_segment", 0.6)),
        pause_chapter=float(conf.get("pause_chapter", 1.2)),
        log=log,
    )
    return manifest, {LISTENER_KIND: listener_client, "": client}


def step_voice(
    s: Settings,
    conn: sqlite3.Connection,
    episode_id: str,
    *,
    client: Any = None,
    listener_client: Any = None,
    log: Callable[[str], None] = print,
) -> VoiceManifest:
    ep = _ready_to_read(s, conn, episode_id)
    media = media_dir(s.require_hdd(), episode_id)  # HDD を先に確かめる（辞書を変える前に）
    manifest, _ = _read_aloud(s, conn, ep, media, client, listener_client, log)
    note = "" if voice_decided(ep.script.get("human_take") or {}) else "（人の一言なし）"
    _set_state(
        conn,
        episode_id,
        "voiced",
        f"音声 {_mmss(manifest.total_sec)}{note}",
        duration_sec=manifest.total_sec,
    )
    return manifest


# --- 画面 ---------------------------------------------------------------------


def recent_photos(conn: sqlite3.Connection, episode_id: str, n: int = PHOTO_EPISODES) -> set[str]:
    """直近 n 回（この回を除く、取り消していない回）で使った写真（photos_dir からの相対パス）。

    数えるのは画面を作った回（写真を使わずに色の画面で作った回も、印 kind='visuals' で数える）。
    写真を使った回だけを数えると、写真が尽きたあと窓が進まず、ずっと写真が使えなくなる。
    """
    rows = conn.execute(
        "SELECT episode_id FROM episodes WHERE episode_id != ? AND state != 'discarded' "
        "AND episode_id IN (SELECT DISTINCT episode_id FROM media_usage "
        "WHERE kind IN ('photo', 'visuals')) "
        "ORDER BY created_at DESC, episode_id DESC LIMIT ?",
        (episode_id, n),
    ).fetchall()
    ids = [r[0] for r in rows]
    if not ids:
        return set()
    marks = ",".join("?" for _ in ids)
    return {
        r[0]
        for r in conn.execute(
            f"SELECT path FROM media_usage WHERE kind = 'photo' AND episode_id IN ({marks})", ids
        )
    }


def photo_window(s: Settings) -> int:
    """同じ写真を使わない回の数（settings の recency.photo_episodes。既定5）。"""
    return int(s.section("recency").get("photo_episodes", PHOTO_EPISODES))


def cat_images(s: Settings) -> dict[str, Path]:
    """聞き手の猫の絵：姿 → ファイル（settings の [listener] cat_dir の idle.png など。相対パスは
    リポジトリの頭から）。黙っている姿（idle）が無ければ {}（ほかの姿だけでは座らせられない）。"""
    from koten.visuals.listener import IDLE, POSES

    name = str(s.section("listener").get("cat_dir") or "").strip()
    if not name:
        return {}
    folder = Path(name)
    folder = folder if folder.is_absolute() else TEMPLATES.parent / folder
    found = {pose: folder / f"{pose}.png" for pose in POSES if (folder / f"{pose}.png").is_file()}
    return found if IDLE in found else {}


def _has_cat(manifest: VoiceManifest) -> bool:
    return any(seg.kind == "listener" for ch in manifest.chapters for seg in ch.segments)


def _add_listener(
    s: Settings,
    script: dict[str, Any],
    titles: set[str],
    on_art: set[str],
    manifest: VoiceManifest,
    shots: ShotList,
    media: Path,
    warnings: list[str],
    log: Callable[[str], None],
) -> None:
    """聞き手の猫がいる回：どの画面にも猫を座らせ、話すあいだは吹き出しを出す（shots の overlays
    を埋め、overlays/ に重ね絵を作る）。猫の絵が無ければ、話すあいだの名札つきの吹き出しだけに
    して、画面の注意に書く（承認は止めない）。
    猫の絵のフォルダに動きの絵（motion.json）があれば、たまにしっぽを振り、たまに歩く。
    titles は章の題の段落。猫は題の上の線に座るが、ChatGPT の絵に題を重ねた画面（on_art の段落）は、
    線が無いので、ほかの画面と同じ隅に座る。"""
    from koten.visuals.cards import render_overlays
    from koten.visuals.cat_motion import MOTION_FILE, add_motion, render_motion
    from koten.visuals.listener import place_cat

    cats = cat_images(s)
    if not cats:
        warnings.append(
            "猫の絵がまだありません（settings の [listener] cat_dir）。吹き出しだけを重ねました"
        )
    frames = place_cat(
        shots,
        manifest,
        title_cards=titles - on_art,
        slots={
            seg["seg_id"]: seg["slot"]
            for ch in script["chapters"]
            for seg in ch["segments"]
            if seg.get("slot")
        },
        idle=bool(cats),
    )
    motion = next(iter(cats.values())).with_name(MOTION_FILE) if cats else None
    clips: list[str] = []
    if frames and motion is not None and motion.is_file():
        more, clips = add_motion(shots, manifest, title_cards=titles)
        frames += [f for f in more if f not in frames]
    out = render_overlays(
        frames,
        media,
        cats=cats,
        width=shots.width,
        height=shots.height,
        templates_dir=TEMPLATES,
        warnings=warnings,
        log=log,
    )
    if motion is not None:
        size = {"width": shots.width, "height": shots.height}
        render_motion(clips, media, motion=motion, **size, log=log)
    log(f"猫の重ね絵 {len(out)} 枚")


def _plain_screen(media: Path, size: dict[str, int], log: Callable[[str], None]) -> str:
    """色だけの画面（当てる絵が 1 枚も無いとき）。media からの相対パス。"""
    from koten.visuals.cards import render_cards

    spec = CardSpec(seg_id="plain", type="title_card", title="")
    plain = render_cards(
        [spec],
        media,
        width=size["width"],
        height=size["height"],
        templates_dir=TEMPLATES,
        log=log,
    )
    return plain["plain"]


def _scene_shots(
    s: Settings,
    ep: Episode,
    manifest: VoiceManifest,
    cards: dict[str, str],
    media: Path,
    size: dict[str, int],
    llm: ChatLLM | None,
    warnings: list[str],
    log: Callable[[str], None],
) -> ShotList:
    """形式 S：文字の出ない語りに、語りに合う場面の絵を当てる（写真は使わない）。

    その台本のために描いた絵（koten.visuals.pictures）があれば、それを使う。無い回は、いつも使う
    場面の絵（koten.visuals.scenes の台帳）から AI が選ぶ。
    """
    from koten.visuals import pictures as pc
    from koten.visuals import scenes as sc
    from koten.visuals.shots import build_scene_shots, narration_beats

    try:
        drawn = pc.load_pictures(s.config_dir, ep.episode_id)
    except pc.PicturesError as e:
        raise ProduceError(str(e)) from e
    usable = _usable_scenes(s, ep)
    if drawn is not None:
        good, why = pc.usable_pictures(drawn, manifest)
        if why:
            warnings.append(
                f"語りの画面：この台本のために描いた絵 {len(drawn.pictures)} 枚のうち"
                f" {len(drawn.pictures) - len(good)} 枚は使えません（{'、'.join(why)}）。"
                "前後の絵を続けるか、いつも使う場面の絵を当てました"
            )
        if good:
            beats, got = pc.place_pictures(drawn, good, manifest, cards)
            if extra := pc.unlisted(drawn, beats):
                warnings.append(
                    f"語りの画面：絵の一覧に無い語りが {len(extra)} か所あります"
                    f"（{'、'.join(f'「{b.text[:20]}…」' for b in extra)}）。いつも使う場面の絵を"
                    "当てました。uv run koten scenes todo --episode latest で一覧を作り直せます"
                )
            ids = sc.fill_gaps(beats, got, usable)
            _warn_bare(ids, warnings)
            paths = {p.name: drawn.path(p) for p in good}
            log(f"この台本のために描いた絵 {len(good)} 枚・語りの区切り {len(beats)} か所")
            images, loops = _scene_files(ids, usable, paths, media, size, log)
            shown = [images[i] for i in ids]
            return build_scene_shots(manifest, cards, shown, **size, beats=beats, loops=loops)
    beats = narration_beats(manifest, cards)
    ids = _pick_scenes(s, ep, beats, usable, media, llm, warnings, log)
    images, loops = _scene_files(ids, usable, {}, media, size, log)
    shown = [images[i] for i in ids]
    return build_scene_shots(manifest, cards, shown, **size, beats=beats, loops=loops)


def _usable_scenes(s: Settings, ep: Episode) -> list[Scene]:
    """いつも使う場面の絵のうち、オーナーが確かめた、この回の人物に使えるもの。"""
    from koten.visuals.scenes import ScenesError, load_scenes, usable_scenes

    persona = (ep.data.plan or {}).get("persona") or {}
    try:
        return usable_scenes(load_scenes(s.config_dir, TEMPLATES), str(persona.get("id") or ""))
    except ScenesError as e:
        raise ProduceError(str(e)) from e


def _pick_scenes(
    s: Settings,
    ep: Episode,
    beats: list[Beat],
    usable: list[Scene],
    media: Path,
    llm: ChatLLM | None,
    warnings: list[str],
    log: Callable[[str], None],
) -> list[str]:
    """語りの区切りごとに、いつも使う場面の絵を AI に選ばせる。選んだ結果は、次も使い回す。"""
    from koten.visuals import scenes as sc

    if not beats:
        return []
    if not usable:
        warnings.append(
            f"語りの画面に出す場面の絵で、オーナーが確かめたもの（config/{sc.SCENES_FILE}）が"
            "ありません。色だけの画面で作りました"
        )
        return [sc.PLAIN] * len(beats)
    if llm is None and (conf := s.section("llm.scenes")):
        llm = make_llm(conf)
    who = _who(ep)
    key = sc.choice_key(beats, usable, who, getattr(llm, "name", ""))
    ids = sc.load_choice(media, key)
    if ids is None:
        got = sc.choose_scenes(
            beats, usable, llm=llm, prompts_dir=TEMPLATES.parent / "prompts", persona=who, log=log
        )
        ids = got.ids
        if got.filled:
            warnings.append(
                f"語りの画面：{len(beats)} か所のうち {got.filled} か所は、AI の選んだ絵を"
                "使えなかったので、前後の絵を続けるか、どの語りにも合う絵を当てました"
                f"（{'／'.join(got.issues)}）"
                + ("" if got.answered else "。uv run koten visuals で選び直せます")
            )
        else:
            warnings.extend(f"語りの画面：{x}" for x in got.issues)
        if got.answered:
            sc.save_choice(media, key, ids)
    _warn_bare(ids, warnings)
    log(f"場面の絵 {len(set(ids))} 種類・語りの区切り {len(beats)} か所")
    return ids


def _warn_bare(ids: list[str], warnings: list[str]) -> None:
    from koten.visuals.scenes import PLAIN

    if bare := ids.count(PLAIN):
        warnings.append(
            f"語りの画面：まだ出ていない場面の絵が足りず、{len(ids)} か所のうち {bare} か所は"
            "色だけの画面です（同じ絵は 1 本の動画で 1 か所だけ）。場面の絵を足してください"
        )


def _scene_files(
    ids: list[str],
    usable: list[Scene],
    drawn: dict[str, Path],
    media: Path,
    size: dict[str, int],
    log: Callable[[str], None],
) -> tuple[dict[str, str], dict[str, tuple[int, int]]]:
    """決めた絵（いつも使う絵の名前か、drawn の名前）を画像か短い動画にする。

    （絵の名前 → 画像の相対パス, 動く絵の相対パス → くり返しの始めのコマとコマの数）を返す。"""
    from koten.visuals import scenes as sc
    from koten.visuals.cards import render_scenes
    from koten.visuals.moving import read_motion, render_moving

    paths = {x.scene_id: x.path for x in usable} | drawn
    paths = {k: v for k, v in paths.items() if k in set(ids)}
    moving = {k: v for k, v in paths.items() if read_motion(v.read_text("utf-8")) is not None}
    still = {k: v for k, v in paths.items() if k not in moving}
    images = render_scenes(still, media, width=size["width"], height=size["height"])
    clips = render_moving(moving, media, **size, log=log)
    images |= {k: c.path for k, c in clips.items()}
    if sc.PLAIN in ids:
        images[sc.PLAIN] = _plain_screen(media, size, log)
    return images, {c.path: (c.loop_from, c.loop_len) for c in clips.values()}


def _ready_screens(
    s: Settings, ep: Episode, warnings: list[str]
) -> tuple[list[ScreenPicture], dict[int, Path]]:
    """いまの台本の画面と、オーナーが確かめた ChatGPT の絵（画面の番号 → 絵）。

    画面の一覧（koten scenes brief）をまだ書いていない回は、どちらも空。"""
    from koten.visuals.pictures import PicturesError, load_pictures
    from koten.visuals.screens import load_screens, ready_screens

    try:
        listed = load_screens(s.config_dir, ep.episode_id)
        drawn = load_pictures(s.config_dir, ep.episode_id)
    except PicturesError as e:
        raise ProduceError(str(e)) from e
    if listed is None:
        return [], {}
    now = plan_screens(s, ep, day=listed.made)[1]
    ready, why = ready_screens(listed, now)
    if why:
        rest = len(now.pictures) - len(ready)
        warnings.append(
            f"画面 {len(now.pictures)} 枚のうち {rest} 枚は、ChatGPT の絵なしで作りました"
            f"（{'／'.join(why)}）"
        )
    unused = sum(drawn.checked(p) for p in drawn.pictures) if ready and drawn else 0
    if unused:
        warnings.append(
            f"ChatGPT の絵がある回なので、Claude が描いた「はい」の絵 {unused} 枚は使っていません"
        )
    return now.pictures, ready


def _screen_shots(
    s: Settings,
    ep: Episode,
    manifest: VoiceManifest,
    specs: list[CardSpec],
    screens: list[ScreenPicture],
    ready: dict[int, Path],
    cards: dict[str, str],
    media: Path,
    size: dict[str, int],
    llm: ChatLLM | None,
    warnings: list[str],
    log: Callable[[str], None],
) -> ShotList:
    """形式 S：ChatGPT の絵に、確かめた文字を重ねた画面（koten.visuals.screens）。

    絵の無い画面は、文字のある所は cards（文字だけの画面）、語りだけの所はいつも使う場面の絵。"""
    from koten.visuals.pictures import PicturesError
    from koten.visuals.screens import (
        part_shots,
        render_screens,
        screen_parts,
        take_screens,
        talk_beats,
    )

    try:
        parts = screen_parts([*screens, *take_screens(manifest)], manifest)
    except PicturesError as e:
        raise ProduceError(str(e)) from e
    art = render_screens(
        [x for x in screens if x.n in ready],
        ready,
        {x.seg_id: x for x in specs},
        media,
        width=size["width"],
        height=size["height"],
        templates_dir=TEMPLATES,
        warnings=warnings,
        log=log,
    )
    log(f"ChatGPT の絵 {len(ready)} 枚に文字を重ねた画面 {len(art)} 枚")
    usable = _usable_scenes(s, ep)
    ids = _pick_scenes(s, ep, talk_beats(parts, ready), usable, media, llm, warnings, log)
    files, loops = _scene_files(ids, usable, {}, media, size, log)
    talk = iter(ids)

    def image(part: Part) -> str:
        if part.screen.n in ready:
            return art[part.screen.n, part.shown]
        return cards[part.card] if part.card else files[next(talk)]

    images = [image(x) for x in parts]
    shots = part_shots(parts, images, ready, manifest, loops=loops)
    return ShotList(ep.episode_id, **size, shots=shots)


def _photo_shots(
    s: Settings,
    conn: sqlite3.Connection,
    manifest: VoiceManifest,
    cards: dict[str, str],
    media: Path,
    size: dict[str, int],
    warnings: list[str],
    log: Callable[[str], None],
) -> ShotList:
    """形式 A〜D：写真の段落に自分の写真を当てる。"""
    from koten.visuals.photos import PhotoError, list_photos, pick_photos, prepare_photo
    from koten.visuals.shots import build_shots

    width, height, fps = size["width"], size["height"], size["fps"]
    folder = photos_dir(s)
    window = photo_window(s)
    all_photos = list_photos(folder) if folder.exists() else []
    # 要る枚数は、実際のショットの数で数える（写真の段落をまとめて区切るので、秒数の割り算とは違う）
    need = sum(
        x.kind == "photo"
        for x in build_shots(manifest, cards, ["_"], width=width, height=height, fps=fps).shots
    )
    # 1回で写真を使い切らないよう、1回に使う写真は全体の (窓+1) 分の1まで
    # （足りなければ回の中で使い回す）
    cap = max(1, len(all_photos) // (window + 1))
    picked = pick_photos(
        all_photos,
        recent_photos(conn, manifest.episode_id, window),
        min(need, cap),
        manifest.episode_id,
        folder,
    )
    # 新しいフォルダに作ってから入れ替える（途中で止まっても、前の写真と shots.json は残る）
    new_dir, old_dir = media / "photos.new", media / "photos"
    if new_dir.exists():
        shutil.rmtree(new_dir)
    new_dir.mkdir(parents=True)
    rels: list[str] = []
    used: list[Path] = []
    seen: dict[Path, str] = {}
    for src in picked:
        if src in seen:
            continue
        rel = f"photos/p{len(seen) + 1:03d}.jpg"
        try:
            prepare_photo(src, new_dir / Path(rel).name, width, height)
        except PhotoError as e:
            warnings.append(f"写真を使えませんでした：{e}")
            continue
        seen[src] = rel
        used.append(src)
    rels = list(seen.values())
    if old_dir.exists():
        shutil.rmtree(old_dir)
    new_dir.rename(old_dir)
    if not rels:
        # 自分の写真が無い・全部直近の回で使った：色だけの画像で作る（確認画面で注意を出す）
        rels = [_plain_screen(media, size, log)]
        warnings.append(
            f"使える自分の写真がありません（{folder}。直近{window}回で使った写真は使わない）。"
            "色だけの画面で作りました"
        )
    shots = build_shots(manifest, cards, rels, width=width, height=height, fps=fps)
    shown = {x.image for x in shots.shots}
    shots.photos_used = sorted(
        src.relative_to(folder).as_posix() for src, rel in seen.items() if rel in shown
    )
    log(f"写真 {len(seen)} 枚")
    return shots


def step_visuals(
    s: Settings,
    conn: sqlite3.Connection,
    episode_id: str,
    *,
    llm: ChatLLM | None = None,
    log: Callable[[str], None] = print,
) -> ShotList:
    """カードと、文字の出ない語りの画面（形式 S は場面の絵、A〜D は自分の写真）から shots.json。

    llm は場面の絵を選ぶ AI（省くと settings の [llm.scenes]）。"""
    from koten.visuals.cards import render_cards

    ep = load_episode(conn, s.ssd_root, episode_id, s.config_dir)
    _require(ep, AFTER_VOICE, "画面")
    _require_ledgers(ep)
    media = media_dir(s.require_hdd(), episode_id)
    if not (media / MANIFEST).exists():
        raise ProduceError(f"{episode_id} の音声がありません（koten voice が先）")
    manifest = VoiceManifest.load(media / MANIFEST)
    video = s.section("video")
    width, height, fps = int(video["width"]), int(video["height"]), int(video["fps"])
    warnings: list[str] = []
    is_s = ep.script.get("format") == "S"
    specs = (
        s_card_specs(ep.script, ep.resolver, warnings)
        if is_s
        else card_specs(ep.script, ep.resolver)
    )
    screens, ready = _ready_screens(s, ep, warnings) if is_s else ([], {})
    on_art = {x for p in screens if p.n in ready for x in (p.title_card, p.text_card) if x}
    cards = render_cards(
        [x for x in specs if x.seg_id not in on_art],
        media,
        width=width,
        height=height,
        templates_dir=TEMPLATES,
        cat=_has_cat(manifest),
        warnings=warnings,
        log=log,
    )
    log(f"カード {len(cards)} 枚")
    size = {"width": width, "height": height, "fps": fps}
    if ready:
        shots = _screen_shots(
            s, ep, manifest, specs, screens, ready, cards, media, size, llm, warnings, log
        )
    elif is_s:
        shots = _scene_shots(s, ep, manifest, cards, media, size, llm, warnings, log)
    else:
        shots = _photo_shots(s, conn, manifest, cards, media, size, warnings, log)
    if _has_cat(manifest):
        titles = {x.seg_id for x in specs if x.type == "title_card"}
        _add_listener(s, ep.script, titles, on_art, manifest, shots, media, warnings, log)
    shots.save(media / SHOTS)
    with conn:
        conn.execute(
            "DELETE FROM media_usage WHERE episode_id = ? AND kind IN ('photo', 'visuals')",
            (episode_id,),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO media_usage(episode_id, kind, path) VALUES (?, 'photo', ?)",
            [(episode_id, p) for p in shots.photos_used],
        )
        # 画面を作った印（写真が無くても、直近の回の窓を進めるため）
        conn.execute(
            "INSERT OR IGNORE INTO media_usage(episode_id, kind, path) VALUES (?, 'visuals', '')",
            (episode_id,),
        )
    if ep.state != "voiced":
        _set_state(conn, episode_id, "voiced", "画面を作り直した。koten render で動画を作り直す")
    _save_warnings(media, "visuals", warnings)
    log(f"画面の切り替え {len(shots.shots)} 回")
    return shots


# --- 組み立てと G7 --------------------------------------------------------------


def load_formats(s: Settings) -> dict[str, Any]:
    return yaml.safe_load((s.config_dir / "formats.yaml").read_text("utf-8"))["formats"]


def step_render(
    s: Settings, conn: sqlite3.Connection, episode_id: str, *, log: Callable[[str], None] = print
) -> tuple[Path, list[str]]:
    from koten.media.episode_music import tunes_for
    from koten.render.ffmpeg import g7_issues, render_episode

    ep = load_episode(conn, s.ssd_root, episode_id, s.config_dir)
    _require(ep, AFTER_VOICE, "動画")
    media = media_dir(s.require_hdd(), episode_id)
    if not (media / SHOTS).exists():
        raise ProduceError(f"{episode_id} の画面の切り替えがありません（koten visuals が先）")
    if (media / SHOTS).stat().st_mtime < (media / MANIFEST).stat().st_mtime:
        raise ProduceError(
            f"{episode_id} の画面の切り替えが音声より古い（koten visuals からやり直す）"
        )
    manifest = VoiceManifest.load(media / MANIFEST)
    shots = ShotList.load(media / SHOTS)
    video = s.section("video")
    out = render_episode(
        media,
        manifest,
        shots,
        bitrate=str(video.get("bitrate", "8M")),
        music=tunes_for(s, conn, episode_id),
        log=log,
    )
    ep_conf = s.section("episode")
    total = (float(ep_conf.get("min_sec", 600)), float(ep_conf.get("max_sec", 900)))
    verification = dict(ep.verification)
    if ep.script.get("format") == "S":
        # 形式 S：承認を止めるのは全体の長さだけ。章の長さは、台本の段と同じ目安から外れたら注
        # （台本の段も章の長さは注で進む。docs/script_s.md）
        tolerance = float(s.section("script").get("length_tolerance", 0.3))
        issues = g7_issues(manifest, {}, total=total)
        notes = g7_issues(
            manifest, s_chapter_ranges(ep.script, tolerance), total=(0.0, float("inf"))
        )
        verification["G7"] = {
            "ok": not issues,
            "issues": issues,
            "notes": notes,
            "total_sec": manifest.total_sec,
        }
    else:
        issues = g7_issues(manifest, chapter_ranges(ep.script, load_formats(s)), total=total)
        verification["G7"] = {"ok": not issues, "issues": issues, "total_sec": manifest.total_sec}
    _set_state(
        conn,
        episode_id,
        "rendered",
        f"動画 {_mmss(manifest.total_sec)}（G7 {'合格' if not issues else '不合格'}）",
        verification_json=json.dumps(verification, ensure_ascii=False),
        duration_sec=manifest.total_sec,
    )
    return out, issues


# --- 公開用キット ---------------------------------------------------------------


def read_hashtags(config_dir: Path, themes: list[str], fixed: list[str]) -> list[str]:
    """ハッシュタグ：テーマごとの対応表（config/hashtags.csv。人が書く）＋いつも付けるもの。3つまで。"""
    import csv

    path = config_dir / "hashtags.csv"
    tags: list[str] = []
    if path.exists():
        with path.open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if (r.get("theme") or "").strip() in themes and (r.get("hashtag") or "").strip():
                    tag = r["hashtag"].strip()
                    tags.append(tag if tag.startswith("#") else f"#{tag}")
    out: list[str] = []
    for t in [*tags, *fixed]:
        if t not in out:
            out.append(t)
    return out[:3]


def has_listener(script: dict[str, Any]) -> bool:
    """台本に聞き手の猫の段があるか。"""
    return any(
        seg.get("kind") == "listener"
        for ch in script.get("chapters") or []
        for seg in ch.get("segments") or []
    )


def voice_credit_line(s: Settings, script: dict[str, Any]) -> str:
    """説明欄の「音声：」の行。猫の段がある回だけ、猫の声のクレジットを「、」でつなぐ。"""
    credit = (s.section("voicevox").get("credit") or "").strip()
    cat = (s.section("voicevox").get("listener_credit") or "").strip()
    if cat and has_listener(script):
        return f"音声：{credit}、{cat}"
    return f"音声：{credit}"


def listener_credit_blockers(
    s: Settings, script: dict[str, Any], desc: Path, eid: str
) -> list[str]:
    """猫の段がある回の、猫の声のクレジットの確かめ（承認の止め）。"""
    if not has_listener(script):
        return []
    cat = (s.section("voicevox").get("listener_credit") or "").strip()
    if not cat:
        return [
            "猫の声のクレジットが空"
            "（キャラクターの規約を確かめて settings の voicevox.listener_credit に書く）"
        ]
    if desc.exists() and cat not in desc.read_text("utf-8"):
        return [f"説明欄に猫の声のクレジットが無い（koten produce --episode {eid} --from kit）"]
    return []


def _kit(s: Settings, ep: Episode, conn: sqlite3.Connection):
    from koten.ref.store import load_renderings
    from koten.survey_publishers import load_publishers

    conf_kit = s.section("kit")
    credit = (s.section("voicevox").get("credit") or "").strip()
    credits = [voice_credit_line(s, ep.script)] if credit else []
    # e-Stat の API で取った系列を使った回は、API の規約 第7条のクレジット（設計 §5.10・D-039）
    used = used_ids(ep.script, ep.resolver.numbers)["stats"]
    if uses_estat_api(ep.resolver.stats[k] for k in used if k in ep.resolver.stats):
        credits.append(ESTAT_API_CREDIT)
    source_ids = [c["source_id"] for c in ep.resolver.candidates.values() if c.get("source_id")]
    kit = kit_input(
        ep.script,
        ep.resolver,
        fact_sources=ep.data.fact_sources,
        credits=credits,
        hashtags=read_hashtags(
            s.config_dir,
            list(ep.script.get("theme") or []),
            list(conf_kit.get("fixed_hashtags") or []),
        ),
        channel_name=str(conf_kit.get("channel_name") or ""),
        source_renderings=load_renderings(conn, source_ids) if source_ids else {},
        publishers=load_publishers(s.config_dir),
        question=ep.data.plan["question"] if is_why(ep.data.plan) else "",
    )
    return kit


def step_kit(
    s: Settings, conn: sqlite3.Connection, episode_id: str, *, log: Callable[[str], None] = print
) -> dict[str, Any]:
    from koten.media.thumbs import thumb_pictures, thumb_specs
    from koten.publish_kit.kit import write_kit
    from koten.visuals.cards import render_thumbnails

    ep = load_episode(conn, s.ssd_root, episode_id, s.config_dir)
    _require(ep, AFTER_VOICE, "説明欄・字幕")
    _require_ledgers(ep)
    media = media_dir(s.require_hdd(), episode_id)
    if not (media / MANIFEST).exists():
        raise ProduceError(f"{episode_id} の音声がありません（koten voice が先）")
    manifest = VoiceManifest.load(media / MANIFEST)
    paths = write_kit(
        _kit(s, ep, conn), manifest, media, allow_over_limit=ep.script.get("format") == "S"
    )
    warnings: list[str] = []
    if "pinned_comment" in paths:
        warnings.append(
            "説明欄に収まらないので、数字と研究のくわしい説明を固定コメント用の文"
            f"（{paths['pinned_comment']}）に分けました。公開のあとで、この文をコメントに貼って、"
            "いちばん上に固定してください"
        )
    drawn = thumb_pictures(s.config_dir, episode_id)
    specs = thumb_specs(ep.script, ep.data.plan, ep.resolver, s.config_dir, warnings, drawn)
    thumbs = render_thumbnails(specs, media, templates_dir=TEMPLATES, warnings=warnings, log=log)
    (media / THUMBS).write_text(json.dumps(thumbs, ensure_ascii=False), "utf-8")
    _save_warnings(media, "kit", warnings)
    if ep.state == "reviewed":
        _set_state(conn, episode_id, "rendered", "説明欄を作り直した。もう一度確かめて承認する")
    log(f"説明欄・字幕・チャプター・サムネイル {len(thumbs)} 枚")
    return {**paths, "thumbnails": thumbs}


# --- 確認画面 -------------------------------------------------------------------


def blockers_for(
    s: Settings,
    ep: Episode,
    *,
    holds: list[Any],
    media: Path,
    conn: sqlite3.Connection | None = None,
) -> tuple[list[str], list[str]]:
    """承認できない理由と、注意（承認は止めない）。conn を渡すと、音楽の選びも確かめる。"""
    blockers: list[str] = []
    warnings: list[str] = []
    from koten.script import gates

    eid = ep.episode_id
    if ep.state not in ("rendered", "reviewed"):
        blockers.append(f"状態が {ep.state}（動画を作ってから：koten produce --episode {eid}）")
    video = media / "render" / f"{eid}.mp4"
    manifest = media / MANIFEST
    if not video.exists():
        blockers.append("完成した動画がありません")
    elif manifest.exists() and video.stat().st_mtime < max(
        manifest.stat().st_mtime, (media / SHOTS).stat().st_mtime if (media / SHOTS).exists() else 0
    ):
        blockers.append(f"動画が音声・画面より古い（koten produce --episode {eid} --from render）")
    # 公開用キット（説明欄・字幕・チャプター・サムネイル）がそろい、音声より新しいこと
    kit_files = [media / "kit" / n for n in ("description.txt", "subtitles.srt", "chapters.txt")]
    kit_files.append(media / THUMBS)
    missing = [f.name for f in kit_files if not f.exists()]
    if missing:
        blockers.append(
            f"公開用キットが無い（{'・'.join(missing)}。koten produce --episode {eid} --from kit）"
        )
    elif manifest.exists() and min(f.stat().st_mtime for f in kit_files) < manifest.stat().st_mtime:
        blockers.append(f"公開用キットが音声より古い（koten produce --episode {eid} --from kit）")
    from koten.publish_kit.kit import PINNED_FILE, PINNED_LINE, over_limit_message

    if over := over_limit_message(media):
        blockers.append(over)
    desc_file = media / "kit" / "description.txt"
    if (
        desc_file.exists()
        and PINNED_LINE in desc_file.read_text("utf-8")
        and not (media / PINNED_FILE).exists()
    ):
        blockers.append(
            "説明欄に「固定したコメントに書いています」とあるのに、固定コメント用の文が無い"
            f"（koten produce --episode {eid} --from kit）"
        )
    for gate in BLOCKING_GATES:
        result = ep.verification.get(gate)
        if isinstance(result, dict) and result.get("ok") is False:
            issues = "・".join(str(x) for x in (result.get("issues") or [])[:3])
            blockers.append(f"{gate} 不合格{('：' + issues) if issues else ''}")
    g3 = ep.verification.get("G3") or {}
    if g3.get("ok") is False:
        warnings.append(
            "G3：判定役が解説の一部を原文から言えないとしました（人の確認へ）。"
            "台本の該当の章をよく読んでください"
        )
    viewing = ep.verification.get("viewing") or {}
    if viewing.get("ok") is False:
        warnings.append(f"視聴の確かめ：{'・'.join(str(x) for x in viewing.get('issues') or [])}")
    # G6 は今の台帳で数え直す（台本のあとで事実・語釈・研究の文が変わった回も人の確認へ）
    g6_now = gates.g6_review(ep.data, ep.script)
    if (
        ep.script.get("review_required")
        or (ep.verification.get("G6") or {}).get("review_required")
        or g6_now.get("review_required")
    ):
        reasons = "・".join(str(x) for x in (g6_now.get("reasons") or [])[:3])
        warnings.append(
            "G6：人の確認が要る回です（NDL・自前の訳・あとで変わった資料など）。"
            f"中身をよく読んでください{('：' + reasons) if reasons else ''}"
        )
    # 台本のあとで使えなくなった統計・事実・語釈・研究・訳は止める。文が変わっただけなら注意（G6）。
    # 注意は「{ID}：企画のあとで…が変わった（今の…を使う）」の文だけ。問題の文の中の言葉では
    # 分けない（統計の区切りの note は「設問が変わった（今の設問は…）」のようにも書ける。P10）
    for x in (
        ep.data.stat_issues
        + ep.data.fact_issues
        + ep.data.ref_issues
        + ep.data.finding_issues
        + ep.data.reading_issues
    ):
        if x.partition("：")[2].startswith("企画のあとで"):
            warnings.append(f"台本のあとで変わった：{x}")
        else:
            blockers.append(
                f"台本のあとで使えなくなった：{x}（差し戻して koten script で作り直す）"
            )
    # 形式 S：確かめた短い言い方が足りないのは止め。先人・的の変わり・章の長さは注
    blockers += s_ledger_problems(ep)
    if ep.script.get("format") == "S":
        warnings += [f"先人：{x}" for x in ep.data.senjin_issues]
        warnings += [f"名言：{x}" for x in ep.data.saying_issues]
        warnings += [f"的：{x}" for x in ep.data.target_issues]
        warnings += [f"章の長さ：{x}" for x in (ep.verification.get("G7") or {}).get("notes") or []]
    # あらすじ・人物の状況の行の問題。文が変わっただけ（企画のあとで）なら注意、ほかは止め
    for x in ep.data.story_issues:
        if x.partition("：")[2].startswith("企画のあとで"):
            warnings.append(f"台本のあとで変わった：{x}")
        else:
            blockers.append(
                f"台本のあとで使えなくなった：{x}（差し戻して koten script で作り直す）"
            )
    # 統計の答えの注（元の資料に新しい年がある など）は承認を止めない
    warnings += [f"統計の注意：{x}" for x in ep.data.stat_notes]
    # 回で使った統計・研究のうち、オーナーも任せた確かめも元の資料で確かめていない行（AI が確かめた
    # 行）は承認しない。台帳には AI が確かめた行も入れて企画・台本で使い、公開する前に使った分だけ
    # オーナーか任せた確かめが確かめる
    unchecked = unchecked_sources(ep)
    if unchecked:
        blockers.append(
            f"まだ確かめていない統計・研究（オーナーか任せた確かめが要る）：{'・'.join(unchecked)}"
            f"（koten sources todo --episode {eid} で GitHub に入れ、"
            "Claude に確かめのページを頼む）"
        )
    from koten.plan.targets import TargetsError
    from koten.story.thesis import EpisodeChecksError, thesis_ng_note

    try:
        story = unchecked_story(ep, s.config_dir)
        ng = thesis_ng_note(s.config_dir, eid, getattr(ep.data, "plan", None) or {})
    except (TargetsError, EpisodeChecksError) as e:
        raise ProduceError(ledger_read_error(s.config_dir, e)) from e
    if story:
        blockers.append(
            f"人がまだスマホで確かめていない：{'・'.join(story)}"
            f"（koten sources todo --episode {eid} で GitHub に入れ、"
            "Claude に確かめのページを頼む。確かめ済みなら、git pull のあと koten db init・"
            "findings build・facts build・story build で SSD に入れる）"
        )
    if ng:
        blockers.append(
            f"この回の筋に「違う」が押された（{ng}）：台本を作り直す"
            "（筋そのものが違えば企画から：koten plan --question … か物語を選び直す）。"
            f"作り直したら koten sources todo --episode {eid} で「この回の筋」を確かめ直す"
        )
    stale = stale_segments(s, ep, media)
    if stale:
        blockers.append(
            f"音声のあとで、台本に入る文が変わった（{'・'.join(stale[:5])}"
            f"{' ほか' if len(stale) > 5 else ''}。統計や研究の文を直したときなど）："
            f"koten produce --episode {eid} --from voice"
        )
    if holds:
        blockers.append(f"今の本との照合で保留が {len(holds)} 件（koten check status）")
    credit = (s.section("voicevox").get("credit") or "").strip()
    desc = media / "kit" / "description.txt"
    if not credit:
        blockers.append(
            "VOICEVOX のクレジットが空"
            "（キャラクターの規約を確かめて settings の voicevox.credit に書く）"
        )
    elif desc.exists() and credit not in desc.read_text("utf-8"):
        blockers.append(
            f"説明欄に VOICEVOX のクレジットが無い（koten produce --episode {eid} --from kit）"
        )
    blockers += listener_credit_blockers(s, ep.script, desc, eid)
    if estat := estat_credit_blocker(ep, desc):
        blockers.append(estat)
    if conn is not None and video.exists():
        from koten.media.episode_music import music_issues

        stops, notes = music_issues(conn, s.config_dir, eid, media)
        blockers += stops
        warnings += notes
    take = ep.script.get("human_take") or {}
    if not voice_decided(take):
        # 一言が無くても承認できる（2026-12-20 オーナー「最後の一言をない場合でも動画が作成
        # できるようにしておいてほしい」）。文字だけの一言（前の形）は動画に入れない
        extra = "（前に入れた文字だけの一言は、動画に入れていません）" if take.get("text") else ""
        warnings.append(
            f"人の一言は入っていません。入れずに承認できます{extra}。入れるなら "
            f"koten episode take --episode {eid} --audio 録った音 --text 録った言葉"
        )
    return blockers, warnings


def ledger_read_error(config_dir: Path, e: Exception) -> str:
    """的の一覧（coping_targets.yaml）・この回の筋の台帳（episode_checks.csv）が読めないときの、
    ファイルの名前つきの 1 行（承認と確認画面が赤で出す）。"""
    from koten.plan.targets import TARGETS_FILE
    from koten.story.thesis import EPISODE_CHECKS_FILE, EpisodeChecksError

    name = EPISODE_CHECKS_FILE if isinstance(e, EpisodeChecksError) else TARGETS_FILE
    detail = "／".join(x.strip() for x in str(e).splitlines() if x.strip())
    return f"{config_dir / name} を読めません（直してからもう一度）：{detail}"


def estat_credit_blocker(ep: Episode, desc: Path) -> str | None:
    """e-Stat の API の系列を使った回で、説明欄（desc）に API のクレジットの決まった文が無ければ、
    承認できない理由（VOICEVOX のクレジットと同じ。設計 §5.10・D-039）。

    説明欄がまだ無い回は、公開用キットが無いことのほうで止めるので None。"""
    used = used_ids(ep.script, ep.resolver.numbers)["stats"]
    if not uses_estat_api(ep.data.stats[k] for k in used if k in ep.data.stats):
        return None
    if not desc.exists() or ESTAT_API_CREDIT in desc.read_text("utf-8"):
        return None
    return (
        "説明欄に e-Stat の API のクレジットが無い"
        f"（koten produce --episode {ep.episode_id} --from kit）"
    )


def unchecked_sources(ep: Episode) -> list[str]:
    """台本で使った統計・系列・研究のうち、オーナーも任せた確かめも元の資料で確かめていないもの
    （unchecked_parts の stats・series・findings をこの順に）。"""
    parts = unchecked_parts(ep)
    return parts["stats"] + parts["series"] + parts["findings"]


def unchecked_story(ep: Episode, config_dir: Path) -> list[str]:
    """承認を止める「人がまだ確かめていない」行：事実・あらすじ・人物の状況・的・この回の筋の順。
    オーナーの印も任せた確かめ（Claude（オーナーが任せた））も確かめ済みに数える。"""
    parts = unchecked_parts(ep, config_dir)
    out = [f"事実 {fid}" for fid in parts["facts"]]
    out += [f"あらすじ {x['id']}" for x in parts["synopses"]]
    out += [f"人物の状況 {x['id']}" for x in parts["scenes"]]
    out += [f"的 {tid}" for tid in parts["targets"]]
    if parts["thesis"] is not None:
        out.append("この回の筋")
    return out


def unchecked_parts(ep: Episode, config_dir: Path | None = None) -> dict[str, Any]:
    """台本で使った行のうち、まだ確かめていないもの（どれも出てきた順）。koten sources todo が書く。

    - stats：stats.csv の記号で、オーナーも任せた確かめも確かめていない行
    - series：系列の記号（1点・比べる2点）の答えの unchecked（オーナーも任せた確かめも今の中身で
      確かめていない系列の ID。R2-16）
    - keys：その系列ごとの、台本で読む記号（確かめのカードに、その回で読む文を出す）。記号の
      系列（StatKey.ident）が確かめていない系列のときだけ並べる
    - findings：研究の ID で、オーナーも任せた確かめも確かめていないもの（verified でない行）
    - facts：背景の事実の ID（語りと章の画面の文字に出てきたもの）で、AI が確かめた行（人の行と
      自動の事実 A-… は入れない）
    - synopses・scenes：語りのあらすじ・人物の状況の記号の行（used_ids の story）のうち、空でなく、
      オーナーもオーナーが任せた Claude も確かめていない（owner_ok でない）行。
      [{"id", "title", "author"}]・[{"id", "title", "quote"}]（題・作者・一節は企画の候補から）。
      台帳に無い・使えない行は入れない（承認は story_issues が止める）
    - targets（config_dir があるとき）：企画の的（used_target_ids）のうち、checked_ok でない的
      （オーナーか、オーナーが任せた Claude が今の文で確かめた的は入れない。Ruling R4）
    - thesis（config_dir があり、回の筋のある企画で、今の筋が確かめ済みでないとき）：
      {"sha", "lines"}（この回の筋のカード。thesis_card）。ほかは None
    """
    from koten.db import checked
    from koten.facts.store import ai_checked
    from koten.findings import strength_label
    from koten.plan.planner import used_target_ids
    from koten.plan.targets import checked_ok, read_targets
    from koten.stats.keys import parse_key
    from koten.story.thesis import has_thesis, thesis_card, thesis_checked

    used = used_ids(ep.script, ep.resolver.numbers)
    stats: list[str] = []
    series: list[str] = []
    keys: dict[str, list[str]] = {}
    for sid in used["stats"]:
        d = ep.data.stats.get(sid)
        if d is None:
            continue  # 使えなくなった記号は、承認の確かめが別に止める
        k = parse_key(sid)  # 答えがある記号は読める
        if k.kind == "stat":
            if not checked(d):
                stats.append(sid)
            continue
        unchecked = d.get("unchecked") or []
        for rid in unchecked:
            if rid not in series:
                series.append(rid)
        if k.ident in unchecked:
            keys.setdefault(k.ident, []).append(sid)
    findings = [
        fid
        for fid in used["findings"]
        if fid in ep.data.findings and ep.data.findings[fid].get("status") != "verified"
    ]
    ledger_facts = getattr(ep.data, "facts", None) or {}
    facts = [fid for fid in used["facts"] if fid in ledger_facts and ai_checked(ledger_facts[fid])]
    story = getattr(ep.data, "story", None) or {}
    cands = getattr(ep.data, "candidates", None) or {}
    synopses: list[dict[str, str]] = []
    scenes: list[dict[str, str]] = []
    for rid in used["story"]:
        r = story.get(rid)
        if r is None or r.empty or r.owner_ok:
            continue
        if r.part == "synopsis":
            c = next((c for c in cands.values() if c.get("work_id") == r.work_id), {})
            author = "・".join(c.get("author_names") or [])
            synopses.append({"id": rid, "title": c.get("title") or "", "author": author})
        else:
            c = cands.get(r.candidate_id) or {}
            scenes.append(
                {"id": rid, "title": c.get("title") or "", "quote": c.get("quote_text") or ""}
            )
    targets: list[str] = []
    thesis: dict[str, Any] | None = None
    plan = getattr(ep.data, "plan", None) or {}
    if config_dir is not None and has_thesis(plan):
        ts = read_targets(config_dir)
        # 一覧に無い的は確かめようがない（企画から作り直す）。確かめ済みとは数えない
        targets = [
            tid
            for tid in used_target_ids(plan)
            if (t := ts.get(tid)) is None or not checked_ok(t, ts.howto_forms)
        ]
        if not thesis_checked(config_dir, ep.episode_id, plan):
            found = getattr(ep.data, "findings", None) or {}
            card = thesis_card(plan, {fid: strength_label(f) for fid, f in found.items()})
            thesis = {"sha": card.sha, "lines": [list(x) for x in card.lines]}
    return {
        "stats": stats,
        "series": series,
        "keys": keys,
        "findings": findings,
        "facts": facts,
        "synopses": synopses,
        "scenes": scenes,
        "targets": targets,
        "thesis": thesis,
    }


def stale_segments(s: Settings, ep: Episode, media: Path) -> list[str]:
    """音声に入っている文と、今の台帳で差し込み直した文が違う段落（人の一言は除く）。

    統計の数字や研究の一文を、音声を作ったあとで直したときに、古い音声のまま承認しないため。
    段落ごとに差し込み直し、差し込めなくなった段落（短い言い方の行が台帳から外れたなど）も、変わった
    段落に数える（一つの段落のために、ほかの段落の違いを見落とさない）。
    """
    from koten.script.placeholders import UnresolvedPlaceholder

    if not (media / MANIFEST).exists():
        return []
    manifest = VoiceManifest.load(media / MANIFEST)
    now: dict[str, str | None] = {}
    for ch in ep.script["chapters"]:
        for seg in ch["segments"]:
            try:
                now[seg["seg_id"]] = ep.resolver.resolve(seg["text"])
            except (UnresolvedPlaceholder, ValueError):
                now[seg["seg_id"]] = None
    return [
        seg.seg_id
        for ch in manifest.chapters
        for seg in ch.segments
        if seg.kind != "human_take" and seg.seg_id in now and now[seg.seg_id] != seg.display
    ]


def step_review(
    s: Settings,
    conn: sqlite3.Connection,
    episode_id: str,
    *,
    holds: list[Any],
    log: Callable[[str], None] = print,
) -> tuple[Path, list[str]]:
    from koten.media.episode_music import inside
    from koten.publish_kit.kit import ad_break_seconds, chapter_lines
    from koten.review.page import build_review_html
    from koten.script.placeholders import format_source
    from koten.script.run import render
    from koten.voice.reading import text_sha

    ep = load_episode(conn, s.ssd_root, episode_id, s.config_dir)
    hdd = s.require_hdd()
    media = media_dir(hdd, episode_id)
    thesis: list[tuple[str, str]] = []
    if ep.script.get("format") == "S":
        from koten.findings import strength_label
        from koten.script.s_run import render_s
        from koten.story.thesis import has_thesis, thesis_card

        script_lines = render_s(ep.script, ep.data)
        if has_thesis(ep.data.plan):
            strengths = {fid: strength_label(f) for fid, f in ep.data.findings.items()}
            thesis = thesis_card(ep.data.plan, strengths).lines
    else:
        script_lines = render(ep.script, ep.resolver)
    manifest = VoiceManifest.load(media / MANIFEST) if (media / MANIFEST).exists() else None
    kit_dir = media / "kit"
    desc = kit_dir / "description.txt"
    from koten.publish_kit.kit import PINNED_FILE

    pinned = media / PINNED_FILE
    quotes = []
    for ch in manifest.chapters if manifest else []:
        for seg in ch.segments:
            if seg.kind != "quote":
                continue
            ref = (seg.visual or {}).get("ref")
            c = ep.resolver.candidates.get(ref) or {}
            said = ep.resolver.sayings.get(ref)  # 昔の人の言葉（名言）
            quotes.append(
                {
                    "seg_id": seg.seg_id,
                    # 画面に出る原文（古典の一節の訳の段落でも、画面は原文）
                    "display": c.get("quote_text") or seg.display,
                    "reading": seg.reading,
                    # 読みを直すときの key（この回の段落）と、読み上げた文の指紋
                    "key": f"{episode_id}:{seg.seg_id}",
                    "sha": text_sha(seg.display),
                    "source": format_source(c) if c else said.source_ja if said else "",
                    "license": c.get("license") or (said.license if said else ""),
                }
            )
    kit = _kit(s, ep, conn)
    sources = []
    for c in kit.classics:
        head = f"{c.authors}『{c.title}』"
        head += f"（{c.translator}訳）" if c.translator else ""
        head += f"「{c.section}」" if c.section else ""
        text = "　".join(x for x in (head, c.place, c.base_book, c.url, c.label) if x)
        sources.append({"kind": "古典", "text": text, "license": c.license})
    sources += [{"kind": "引用した言葉", "text": t, "license": ""} for t in kit.quoted]
    sources += [{"kind": "調査・データ", "text": t, "license": ""} for t in kit.data_sources]
    sources += [
        {"kind": "背景・昔の資料", "text": t, "license": ""} for t in kit.background_sources
    ]
    blockers, warnings = blockers_for(s, ep, holds=holds, media=media, conn=conn)
    warnings += load_warnings(media)
    thumbs_file = media / THUMBS
    thumbs = (
        [str(media / p) for p in json.loads(thumbs_file.read_text("utf-8"))]
        if thumbs_file.exists()
        else []
    )
    video = media / "render" / f"{episode_id}.mp4"
    audio: list[dict[str, Any]] = []
    if manifest is not None:
        whole = join_voice(media, manifest)
        audio.append(
            {
                "title": "通しで聞く",
                "path": str(whole),
                "sec": manifest.total_sec,
                "lines": transcript(manifest),
            }
        )
        audio += [
            {
                "title": f"{ch.chapter_id} {ch.title}",
                "path": str(media / ch.wav),
                "sec": ch.duration,
            }
            for ch in manifest.chapters
        ]
    bundle = ReviewBundle(
        episode_id=episode_id,
        title=ep.resolver.resolve(ep.script.get("title") or ""),
        state=ep.state,
        script_lines=script_lines,
        quotes=quotes,
        sources=sources,
        gates=ep.verification,
        video=str(video) if video.exists() else None,
        thumbnails=thumbs,
        description=desc.read_text("utf-8") if desc.exists() else "",
        chapters=chapter_lines(manifest) if manifest else [],
        ad_breaks=ad_break_seconds(manifest) if manifest else [],
        warnings=warnings,
        blockers=blockers,
        human_take=ep.script.get("human_take") or {},
        audio=audio,
        thesis=thesis,
        pinned_comment=pinned.read_text("utf-8") if pinned.exists() else "",
        music=inside(media) if video.exists() else {},
    )
    out = exports_dir(hdd, episode_id) / "review.html"
    build_review_html(bundle, out)
    log(f"確認画面：{out}")
    return out, blockers


def step_listen(
    s: Settings,
    conn: sqlite3.Connection,
    episode_id: str,
    *,
    client: Any = None,
    listener_client: Any = None,
    log: Callable[[str], None] = print,
) -> Path:
    """語りの声だけを作り、通しで聞くページを SSD の listen/<回>/ に書いて、ページの場所を返す。

    台本が決まってから画面の絵を頼むまでのあいだに、オーナーが耳で確かめるため。HDD は要らない。
    回の状態は変えない（動画に使う声は、HDD をつないで step_voice で作る）。kana.txt に、エンジンが
    読んだかなを 1 文ずつ書く（聞いてもらう前に、読み違いを文字で探すため）。"""
    from hashlib import sha256

    from koten.review.listen_page import page

    ep = _ready_to_read(s, conn, episode_id)
    out = s.ssd_root / "listen" / episode_id
    manifest, voices = _read_aloud(s, conn, ep, out, client, listener_client, log)
    sound = join_voice(out, manifest)
    kana = [
        f"{x.display}\t{voices.get(seg.kind, voices['']).audio_query(x.reading).get('kana', '')}\n"
        for ch in manifest.chapters
        for seg in ch.segments
        for x in seg.sentences
    ]
    (out / "kana.txt").write_text("".join(kana), "utf-8")
    lines = transcript(manifest)
    html = page(
        ep.resolver.resolve(ep.script.get("title") or "") or episode_id,
        lines,
        sound=sound.relative_to(out).as_posix(),
        seconds=manifest.total_sec,
        key=f"koten-listen-{episode_id}-{sha256(repr(lines).encode()).hexdigest()[:12]}",
        made_at=datetime.now(),
    )
    where = out / "index.html"
    where.write_text(html, "utf-8")
    return where


def transcript(manifest: VoiceManifest) -> list[dict[str, Any]]:
    """通しの音声に合わせた台本：章の頭と、文ごとの時刻（通しの音声の頭から）・画面の文・読み。

    確認画面で、音声を聞きながら今読んでいる文に印を付け、文を押すとそこから聞けるようにする。
    """
    out: list[dict[str, Any]] = []
    for ch in manifest.chapters:
        out.append({"chapter": f"{ch.chapter_id} {ch.title}".strip(), "t0": ch.offset})
        for seg in ch.segments:
            parts = seg.sentences or [
                Sentence(display=seg.display, reading=seg.reading, start=seg.start, end=seg.end)
            ]
            for x in parts:
                out.append(
                    {
                        "t0": round(ch.offset + x.start, 3),
                        "t1": round(ch.offset + x.end, 3),
                        "text": x.display,
                        "reading": x.reading if x.reading != x.display else "",
                        "kind": seg.kind,
                        "seg_id": seg.seg_id,
                    }
                )
    return out


def join_voice(media: Path, manifest: VoiceManifest) -> Path:
    """章ごとの音声をつないだ1本（voice/all.wav）。通しで聞くため。音声より古ければ作り直す。"""
    import wave

    out = media / "voice" / "all.wav"
    src = [media / ch.wav for ch in manifest.chapters]
    newest = max((p.stat().st_mtime for p in src if p.exists()), default=0)
    if out.exists() and out.stat().st_mtime >= newest:
        return out
    tmp = out.with_suffix(".wav.part")
    with wave.open(str(tmp), "wb") as w:
        params = None
        for p in src:
            with wave.open(str(p), "rb") as r:
                if params is None:
                    params = r.getparams()
                    w.setparams(params)
                w.writeframes(r.readframes(r.getnframes()))
    tmp.replace(out)
    return out


def _mmss(sec: float) -> str:
    m, s_ = divmod(int(round(sec)), 60)
    return f"{m}分{s_:02d}秒"
