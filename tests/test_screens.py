"""ChatGPT の画面の絵と、その上に重ねる確かめた文字（koten.visuals.screens・koten scenes put）。

2026-12-29 オーナー「質問3:はい」：絵だけを ChatGPT に描いてもらい、文字はプログラムで重ねる。
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT
from koten.media.model import (
    SegmentTiming,
    Sentence,
    ThumbSpec,
    VoiceManifest,
    split_sentences,
)
from koten.media.screen_brief import build_screens
from koten.visuals import screens as sr
from koten.visuals.drawn import read_rgb
from koten.visuals.listener import cat_corners
from koten.visuals.pictures import (
    PicturesError,
    PictureSet,
    accept_pictures,
    estimate_timing,
    pictures_dir,
    renew,
    same_place,
    split_narration,
)
from koten.visuals.pictures_page import accept_answers, pictures_page
from tests.s_fixture import settings_in
from tests.test_drawn import drawing
from tests.test_render import needs_ffmpeg
from tests.test_screen_brief import LINES, SPECS, line, long
from tests.test_visuals import chromium  # noqa: F401  fixture

EID = "E20261228-01"
ART = (940, 200, 1340, 740)  # 1536×864 の絵の中の、描いた物（左の端は 61%）
INK = "#eee7d8"
REWRITTEN = long("書き直した語り", 60) + long("続き", 60)  # 前の語りより短く、画面が 1 枚減る
TEMPLATES = REPO_ROOT / "templates"


def listed(folder: Path, lines=LINES) -> sr.ScreenSet:
    """画面 5 枚：1 昔の言葉・2 語りだけ・3 章の題と数字・4 章の題だけ・5 答え。"""
    timing = estimate_timing(lines, EID)
    pictures = sr.screen_pictures(build_screens(timing, SPECS), cat_corners(timing))
    specs = {x.seg_id: x for x in SPECS}
    thumbs = [ThumbSpec("worry", "やり切れない")]
    place = sr.screens_dir(folder, EID)
    return sr.ScreenSet(EID, "2026-12-29", place, pictures, "Aさん", specs, thumbs)


def art(path: Path, box=ART, ink: str = INK) -> Path:
    return drawing(path, art=box, ground=sr.GROUND, ink=ink)


def drawn(folder: Path, lines=LINES) -> sr.ScreenSet:
    """どの画面にも、ちがう色の絵を置いた一覧。"""
    found = listed(folder, lines)
    renew(None, found)
    for p in found.pictures:
        source = art(folder / "a.png", ink=f"#ee{p.n}{p.n}d8")
        assert sr.put_screen(found, p.n, source)[1] == []
    return found


def voiced(k: float) -> VoiceManifest:
    """見積もりの k 倍の長さの声。"""
    m = estimate_timing(LINES, EID)
    for ch in m.chapters:
        ch.offset, ch.duration = ch.offset * k, ch.duration * k
        for x in [*ch.segments, *(s for seg in ch.segments for s in seg.sentences)]:
            x.start, x.end = x.start * k, x.end * k
    return m


# --- 一覧と、絵の受け取り ---------------------------------------------------------


def test_the_list_is_written_and_read_back(tmp_path):
    found = listed(tmp_path)
    assert [p.layout for p in found.pictures] == ["text", "talk", "text", "title", "text"]
    assert [p.cat for p in found.pictures] == ["left", "left", "right", "left", "left"]
    assert sr.load_screens(tmp_path, EID) is None
    found.save()
    assert sr.load_screens(tmp_path, EID) == found


@needs_ffmpeg
def test_the_same_talk_keeps_its_picture(tmp_path):
    """台本を書き直しても、語りが同じ画面は、受け取った絵とオーナーの「はい」を持ち越す。"""
    old = drawn(tmp_path)
    accept_pictures(old, [1, 2, 3, 4, 5], day="2026-12-29")
    lines = [LINES[0], line("ch0-s2", REWRITTEN), *LINES[2:]]
    new = listed(tmp_path, lines)
    assert [p.layout for p in new.pictures] == ["text", "text", "title", "text"]
    assert renew(sr.load_screens(tmp_path, EID), new) == (3, 2)
    got = sr.load_screens(tmp_path, EID)
    assert [got.checked(p) for p in got.pictures] == [False, True, True, True]
    assert got.issues(got.pictures[0]) == ["まだ描いていない"]
    assert len(list((got.folder / "old").glob("*.png"))) == 2  # 合わなくなった絵は消さない
    # 語りが同じでも、文字の置き方が変われば、別の画面
    title = got.pictures[2]
    assert not same_place(title, replace(title, title_card=""))


@needs_ffmpeg
def test_put_tells_what_the_words_or_the_cat_would_cover(tmp_path):
    found = listed(tmp_path)
    renew(None, found)
    corner = art(tmp_path / "left.png", (20, 700, 1340, 860))
    assert "左下のすみ（黒い猫が座る所）に絵がある" in sr.put_screen(found, 2, corner)[1]
    assert sr.put_screen(found, 3, art(tmp_path / "a.png"))[1] == []
    # 章の題だけの画面は、上を空ける。文字を左に置かないので、絵は左にあってよい
    notes = sr.put_screen(found, 4, art(tmp_path / "b.png", (300, 20, 1240, 740)))[1]
    assert notes == ["上の 2 割（章の題を置く所）に絵がある"]
    # 同じ絵を 2 か所に置くと知らせる
    assert sr.put_screen(found, 5, art(tmp_path / "a.png"))[1] == [
        "画面3 と同じ絵（同じ絵は 1 本の動画で 1 か所だけ）"
    ]
    with pytest.raises(PicturesError, match="画面6 はありません（1〜5）"):
        sr.put_screen(found, 6, corner)
    # 前の絵を置き換えたら知らせる。オーナーが「はい」と言った絵は、消さずに残す
    assert sr.put_screen(found, 5, art(tmp_path / "c.png", ink="#eeccd8"))[1] == [
        "前の絵を置き換えた（番号は合っているか）"
    ]
    accept_pictures(found, [5], day="2026-12-29")
    p = found.pictures[4]
    yes = found.path(p).read_bytes()
    note = "前の絵を置き換えた（オーナーの「はい」は外れる。前の絵は old に残した）"
    assert sr.put_screen(found, 5, art(tmp_path / "d.png", ink="#eeddd8"))[1] == [note]
    assert not found.checked(p)
    assert [x.read_bytes() for x in (found.folder / "old").iterdir()] == [yes]
    # そろえていない絵を、じかに置いても使わない
    shutil.copy(REPO_ROOT / "config/assets/cat/idle.png", found.path(found.pictures[0]))
    assert "scenes put" in found.issues(found.pictures[0])[0]


@needs_ffmpeg
def test_only_checked_pictures_of_the_same_talk_are_used(tmp_path):
    found = drawn(tmp_path)
    accept_pictures(found, [1, 3, 4, 5], day="2026-12-29")
    found.path(found.pictures[4]).unlink()
    ready, why = sr.ready_screens(found, listed(tmp_path))
    assert list(ready) == [1, 3, 4] and ready[3] == found.path(found.pictures[2])
    assert why == ["オーナーがまだ確かめていない：画面2", "まだ描いていない：画面5"]
    # 一覧のあとで台本が変わっても、語りが同じ画面の絵は、番号がずれても使う
    lines = [LINES[0], line("ch0-s2", REWRITTEN), *LINES[2:]]
    ready, why = sr.ready_screens(found, listed(tmp_path, lines))
    assert ready == {2: found.path(found.pictures[2]), 3: found.path(found.pictures[3])}
    # 絵のある画面は、オーナーが見た一覧の番号で言う（いまの台本では 4 番目）
    assert why == ["一覧を作ったあとで語りが変わった：画面1", "まだ描いていない：画面5"]
    assert sr.spans([7, 1, 3, 2]) == "1〜3・7"


# --- 声の時刻 ------------------------------------------------------------------


@pytest.mark.parametrize("k", [1.0, 0.8, 1.3])
def test_screens_follow_the_sentences_of_the_real_voice(tmp_path, k):
    m = voiced(k)
    parts = sr.screen_parts(listed(tmp_path).pictures, m)
    assert [(x.screen.n, x.frame, x.card) for x in parts] == [
        (1, "text", "ch0-s1"),
        (2, "talk", ""),
        (3, "title", "ch1-s1"),  # 章の題 → 短い語りのあいだも題 → 数字
        (3, "text", "ch1-s3"),
        (4, "title", "ch2-s1"),
        (4, "talk", ""),
        (5, "text", "ch2-s3"),
    ]
    seg = {x.seg_id: x for ch in m.chapters for x in ch.segments}
    assert parts[1].start == seg["ch0-s2"].sentences[1].start  # 文の始まりで替わる
    assert parts[3].start == seg["ch1-s3"].start and parts[6].start == seg["ch2-s3"].start
    for ch in m.chapters:  # すき間も重なりも無い
        here = [x for x in parts if x.chapter_id == ch.chapter_id]
        assert (here[0].start, here[-1].end) == (0.0, ch.duration)
        assert all(a.end == b.start for a, b in zip(here, here[1:], strict=False))


def test_sentences_voiced_in_one_piece_are_placed_by_their_letters(tmp_path):
    """読みの句点を増減した段落は、声が 1 つながりになる。画面は、同じ所で切り替わる。"""
    screens, m = listed(tmp_path).pictures, voiced(1.0)
    want = [(p.screen.n, p.frame, p.start) for p in sr.screen_parts(screens, m)]
    talk = m.chapters[0].segments[1]
    whole = Sentence(talk.display, "読み", talk.start, talk.end)
    talk.sentences = [whole]
    got = [(p.screen.n, p.frame, p.start) for p in sr.screen_parts(screens, m)]
    assert [x[:2] for x in got] == [x[:2] for x in want]
    assert [x[2] for x in got] == pytest.approx([x[2] for x in want], abs=0.5)


def test_the_owners_own_words_get_their_own_screens(tmp_path):
    """録った一言は、短ければ前の画面のまま。長ければ、いつも使う場面の絵を当てる。"""
    screens, m = listed(tmp_path).pictures, voiced(1.0)
    whole = sr.screen_parts(screens, m)
    ch = m.chapters[1]
    at, text = ch.duration, "".join(long(x, 100) for x in ("一", "二", "三"))
    for sec, count in ((3.0, 0), (45.0, 3)):
        said = [
            Sentence(x, x, at + sec / 3 * i, at + sec / 3 * (i + 1))
            for i, x in enumerate(split_sentences(text))
        ]
        take = SegmentTiming("ch1-take", "human_take", at, at + sec, text, text, {}, said)
        ch.duration, ch.segments = at + sec, [*ch.segments[:5], take]
        extra = sr.take_screens(m)
        assert [(p.n, p.layout, p.chapter_id) for p in extra] == [(0, "talk", "ch1")] * count
        parts = sr.screen_parts([*screens, *extra], m)
        assert [p.screen.n for p in parts if p.screen.n] == [p.screen.n for p in whole]
        assert [b.start for b in sr.talk_beats(parts, {1, 2, 3, 4, 5})] == [x.start for x in said][
            :count
        ]
        here = [p for p in parts if p.chapter_id == "ch1"]
        assert here[-1].end == ch.duration and here[-1].end - here[-1].start >= sec / 3


def test_a_voice_of_another_script_stops(tmp_path):
    m = estimate_timing([line("ch0-x1", "別の台本の文。")], EID)
    with pytest.raises(PicturesError, match="koten voice"):
        sr.screen_parts(listed(tmp_path).pictures, m)


def test_screens_without_a_picture_are_filled_and_joined(tmp_path):
    m = voiced(1.0)
    m.chapters[0].segments[0].visual["type"] = "quote_card"
    m.chapters[1].segments[2].visual["type"] = "chart"
    parts = sr.screen_parts(listed(tmp_path).pictures, m)
    beats = sr.talk_beats(parts, {3, 4, 5})
    assert [b.text for b in beats] == [listed(tmp_path).pictures[1].text]
    beats = sr.talk_beats(parts, set())
    assert [(b.chapter, b.run) for b in beats] == [("ch0の題", "1"), ("ch2の題", "2")]

    images = ["1.png", "2.mp4", "3-title.png", "3-text.png", "4-title.png", "4-title.png", "5.png"]
    shots = sr.part_shots(parts, images, {3, 4, 5}, m, loops={"2.mp4": (5, 9)})
    assert [x.image for x in shots] == [*images[:5], images[6]]  # 題だけの絵は出したまま
    assert [x.kind for x in shots] == ["quote_card", "scene", "title_card", "chart", "scene"] + [
        "title_card"
    ]
    assert (shots[1].motion, shots[1].loop_from, shots[1].loop_len) == ("play", 5, 9)
    assert shots[4].seg_ids == ["ch2-s1", "ch2-s2"]
    assert shots[4].duration == pytest.approx(parts[5].end)


# --- 重ねた姿 ------------------------------------------------------------------


def _bright(rgb: np.ndarray) -> np.ndarray:
    return rgb.max(axis=2) > 110


@needs_ffmpeg
def test_words_sit_beside_the_drawing(tmp_path, chromium):  # noqa: F811
    found = drawn(tmp_path)
    out = tmp_path / "media"
    warnings: list[str] = []
    files = {p.n: found.path(p) for p in found.pictures}
    got = sr.render_screens(
        found.pictures, files, found.specs, out, templates_dir=TEMPLATES, warnings=warnings
    )
    assert warnings == []
    assert [f"screens/{x}.png" for x in ("01-text", "02-talk", "03-title", "03-text")] == [
        *got.values()
    ][:4]
    left, right = round(ART[0] * 1.25), round(ART[2] * 1.25)
    for (n, frame), rel in got.items():
        rgb = read_rgb(out / rel)
        assert rgb.shape == (1080, 1920, 3)
        assert (rgb[500, left + 100] == rgb[300, right - 100]).all()  # 絵の上に文字は乗らない
        lit = _bright(rgb)
        words = lit.copy()
        words[:, left - 4 : right + 4] = False
        if frame == "talk":
            assert not words.any()
            continue
        ys, xs = np.nonzero(words)
        if n == 4:  # 章の題だけの画面は、上の 2 割の、左右のまん中
            assert ys.max() < 1080 * 0.2 and abs(xs.min() + xs.max() - 1920) < 20
            continue
        assert xs.min() >= sr.SIDE - 4 and xs.max() < left - 20
        assert ys.min() >= 1080 * sr.BAND[0] - 4 and ys.max() <= 1080 * sr.BAND[1] + 4


def test_a_picture_too_far_left_is_reported(tmp_path):
    rgb = np.zeros((864, 1536, 3), np.uint8) + 30
    rgb[200:600, 600:1400] = 240
    assert sr.text_room(rgb) == sr.ROOM_MIN  # これより狭くはしない（絵に重なる。put で知らせる）
    rgb[200:600, 600:1300] = 30
    assert sr.text_room(rgb) == sr.ROOM_MAX


@needs_ffmpeg
def test_commands_from_the_pictures_to_the_owners_yes(tmp_path, settings_file, chromium):  # noqa: F811
    """絵を置く → 並べて見る → ページを作る → 答えを入れる（クラウドでは、回の ID で動かす）。"""
    config = tmp_path / "config"
    config.mkdir()
    shutil.copy(DEFAULT_CONFIG_DIR / "sources.yaml", config)
    settings = settings_in(config, settings_file)

    def run(*args: str):
        res = CliRunner().invoke(app, ["scenes", *args, "--settings", str(settings)])
        return res.exit_code, res.output

    one, two = str(art(tmp_path / "1.png")), str(art(tmp_path / "2.png", ink="#86cff5"))
    code, text = run("put", one, "--episode", EID, "--n", "1")
    assert code == 2 and "scenes brief" in text  # 一覧がまだ無い
    found = listed(config)
    found.save()
    assert run("put", one, "--episode", EID)[0] == 2  # どの画面の絵かが要る
    code, text = run("put", one, two, "--episode", EID, "--n", "3", "--n", "3")
    assert code == 2 and "同じ番号" in text and not found.path(found.pictures[2]).exists()
    code, text = run("put", one, two, "--episode", EID, "--n", "3", "--n", "4")
    assert code == 0 and f"config/screens/{EID} を git add" in text, text
    code, text = run("list", "--episode", EID)
    assert "△  3" in text and "×  1" in text and "確かめた絵 0 枚" in text

    look = tmp_path / "look"
    code, text = run("look", "--episode", EID, "--out", str(look))
    assert code == 0 and "sheet-1.png" in text, text
    assert sorted(x.name for x in (look / "screens").iterdir()) == [
        "03-text.png",
        "03-title.png",
        "04-title.png",
    ]
    page = tmp_path / "page"
    assert run("page", "--episode", EID, "--out", str(page))[0] == 0
    items = json.loads(re.search(r"const ITEMS = (.*);\n", (page / "index.html").read_text())[1])
    assert [x["images"] for x in items] == [
        [],
        [],
        ["screens/03-title.png", "screens/03-text.png"],
        ["screens/04-title.png"],
        [],
    ]
    assert items[2]["name"] == "画面3" and items[0]["issues"] == ["まだ描いていない"]

    answers = tmp_path / "answers.json"
    answers.write_text(
        json.dumps([{"k": items[2]["k"], "v": "ok"}, {"k": items[3]["k"], "v": "ng", "note": "手"}])
    )
    code, text = run("accept", "--episode", EID, "--from", str(answers))
    assert code == 0 and "1 枚に" in text and "画面4：直す　手" in text
    assert f"config/screens/{EID} を git add" in text
    assert "○  3" in run("list", "--episode", EID)[1]

    # Claude が描いた絵の一覧もある回は、どちらの絵かを書くまで動かない（別の絵に印を付けないため）
    pictures = split_narration(estimate_timing(LINES, EID), {x.seg_id: "" for x in SPECS})
    PictureSet(EID, "2026-12-29", pictures_dir(config, EID), pictures, "Aさん").save()
    for args in (["list"], ["accept", "--n", "4"], ["page", "--out", str(page)]):
        code, text = run(*args, "--episode", EID)
        assert code == 2 and "--claude" in text and "--chatgpt" in text
    assert "○  3" in run("list", "--episode", EID, "--chatgpt")[1]
    assert "確かめた絵 0 枚" in run("list", "--episode", EID, "--claude")[1]
    assert run("put", one, "--episode", EID, "--n", "1")[0] == 0  # 受け取るのは ChatGPT の絵だけ


@needs_ffmpeg
def test_an_answer_belongs_to_one_picture_and_one_talk(tmp_path):
    found = drawn(tmp_path)
    p = found.pictures[2]
    answer = {"k": found.mark(p), "v": "ok"}
    assert found.episode_id in pictures_page(found, {p.n: ["screens/03-text.png"]})
    assert accept_answers(found, [answer], day="2026-12-29")[0] == [p]
    assert found.checked(p) and not found.checked(replace(p, text="書き直した語り。"))
    title = found.pictures[3]  # 語りが同じでも、文字の置き方が変われば、別の答え
    assert found.mark(title) != found.mark(replace(title, title_card=""))
    sr.put_screen(found, 3, art(tmp_path / "b.png", ink="#ffffff"))  # 答えたあとで描き直し
    assert accept_answers(found, [answer], day="2026-12-29")[0] == []
    assert not found.checked(p)
