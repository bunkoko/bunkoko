"""形式 S の語りの画面に出す場面の絵（koten.visuals.scenes・shots の narration_beats）。"""

from __future__ import annotations

import json
import shutil
from xml.etree import ElementTree

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT, load_settings
from koten.llm import LLMError
from koten.media.model import ChapterTiming, SegmentTiming, Sentence, VoiceManifest
from koten.plan.persona import load_personas
from koten.visuals.scenes import (
    ScenesError,
    accept_scenes,
    choice_issues,
    choice_key,
    choose_scenes,
    load_choice,
    load_scenes,
    save_choice,
    usable_scenes,
)
from koten.visuals.shots import build_scene_shots, narration_beats

TEMPLATES = REPO_ROOT / "templates"
PROMPTS = REPO_ROOT / "prompts"
SIZE = {"width": 320, "height": 180, "fps": 10}


class FakeLLM:
    name = "fake"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.users: list[str] = []

    def complete(self, system, user, schema=None):
        self.users.append(user)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def answer(*ids):
    return json.dumps({"scenes": [{"n": i, "id": x} for i, x in enumerate(ids, 1)]})


def seg(sid, start, end, times=(), kind="narration"):
    sents = [Sentence(f"{sid}の文{i}。", "", t, t + 1) for i, t in enumerate(times)]
    return SegmentTiming(sid, kind, start, end, f"{sid}の語り。", "", {}, sents)


def manifest(*segs, duration=60.0):
    ch = ChapterTiming("ch0", "", "章の題", "voice/ch0.wav", 0.0, duration, list(segs))
    return VoiceManifest("E1", 3, 1.0, "0", 24000, [ch])


@pytest.fixture
def approved(tmp_path):
    """すべての絵に、オーナーが確かめた印を付けた台帳の写し。"""
    shutil.copy(DEFAULT_CONFIG_DIR / "narration_scenes.csv", tmp_path)
    ids = [x.scene_id for x in load_scenes(tmp_path, TEMPLATES)]
    accept_scenes(tmp_path, TEMPLATES, ids, day="2026-12-27")
    return load_scenes(tmp_path, TEMPLATES)


# --- 台帳と絵 -----------------------------------------------------------------


def test_repo_ledger_matches_the_pictures():
    scenes = load_scenes(DEFAULT_CONFIG_DIR, TEMPLATES)
    files = {p.stem for p in (TEMPLATES / "narration").glob("*.svg")}
    assert {x.scene_id for x in scenes} == files
    people = {p["id"] for p in load_personas(DEFAULT_CONFIG_DIR)}
    assert all(set(x.only) <= people for x in scenes)
    assert sum(x.neutral for x in scenes) >= 4  # AI が選べないときに順に当てる絵


def test_pictures_are_plain_drawings():
    """文字・写真・外の読み込みが無く、画面いっぱいの大きさ。"""
    for path in (TEMPLATES / "narration").glob("*.svg"):
        text = path.read_text("utf-8")
        root = ElementTree.fromstring(text)
        assert root.get("viewBox") == "0 0 1920 1080", path.name
        tags = {el.tag.rpartition("}")[2] for el in root.iter()}
        assert not tags & {"text", "image", "script", "foreignObject", "animate"}, path.name
        assert "href" not in text, path.name


def test_only_pictures_the_owner_checked_are_used(tmp_path):
    config, templates = tmp_path / "config", tmp_path / "templates"
    config.mkdir()
    shutil.copytree(TEMPLATES / "narration", templates / "narration")
    shutil.copy(DEFAULT_CONFIG_DIR / "narration_scenes.csv", config)
    text = (config / "narration_scenes.csv").read_text("utf-8")
    head, *rows = text.splitlines()
    bare = [",".join(r.split(",")[:5]) + ",,," for r in rows]
    (config / "narration_scenes.csv").write_text("\n".join([head, *bare]) + "\n", "utf-8")
    assert usable_scenes(load_scenes(config, templates)) == []
    accept_scenes(config, templates, ["walk_morning", "care"], day="2026-12-27")
    got = load_scenes(config, templates)
    assert [x.scene_id for x in usable_scenes(got)] == ["walk_morning"]
    assert [x.scene_id for x in usable_scenes(got, "P06")] == ["walk_morning", "care"]
    # 描き直した絵は、もう一度確かめるまで使わない
    svg = templates / "narration" / "walk_morning.svg"
    svg.write_text(svg.read_text("utf-8") + "\n", "utf-8")
    assert usable_scenes(load_scenes(config, templates)) == []


def test_accept_unknown_scene_writes_nothing(tmp_path):
    shutil.copy(DEFAULT_CONFIG_DIR / "narration_scenes.csv", tmp_path)
    before = (tmp_path / "narration_scenes.csv").read_text("utf-8")
    with pytest.raises(ScenesError, match="nai"):
        accept_scenes(tmp_path, TEMPLATES, ["dusk", "nai"], day="2026-12-27")
    assert (tmp_path / "narration_scenes.csv").read_text("utf-8") == before


def test_scenes_commands(settings_file):
    # sources.yaml が隣に無いと、本物の config の台帳に書いてしまう（koten.config.load_settings）
    config = settings_file.parent
    for name in ("sources.yaml", "narration_scenes.csv"):
        shutil.copy(DEFAULT_CONFIG_DIR / name, config)
    assert load_settings(settings_file).config_dir == config
    real = (DEFAULT_CONFIG_DIR / "narration_scenes.csv").read_bytes()

    def run(*args):
        return CliRunner().invoke(app, ["scenes", *args, "--settings", str(settings_file)])

    assert run("accept").exit_code == 2
    assert run("accept", "--id", "dusk").exit_code == 0
    assert "○ dusk" in run("list").output
    assert run("accept", "--all").exit_code == 0
    assert "△" not in run("list").output
    assert (DEFAULT_CONFIG_DIR / "narration_scenes.csv").read_bytes() == real


# --- 語りの区切りと切り替え -----------------------------------------------------


def test_beats_change_at_sentences_and_last_at_least_five_seconds():
    m = manifest(
        seg("s1", 0.3, 8, kind="transition"),
        seg("s2", 10, 24, (10, 12, 16, 21)),
        seg("s3", 25, 40, (25, 33, 38)),
        duration=41.0,
    )
    beats = narration_beats(m, {"s1": "cards/s1.png"})
    assert [(b.start, b.end) for b in beats] == [(10, 16), (16, 21), (21, 33), (33, 41)]
    assert "".join(b.text for b in beats) == "".join(
        f"{s}の文{i}。" for s, n in (("s2", 4), ("s3", 3)) for i in range(n)
    )


def test_short_narration_after_a_card_keeps_the_card():
    m = manifest(
        seg("s1", 0, 9), seg("s2", 10, 13, (10,)), seg("s3", 14, 20), seg("s4", 21, 39, (21, 30)),
        duration=40.0,
    )  # fmt: skip
    cards = {"s1": "cards/s1.png", "s3": "cards/s3.png"}
    beats = narration_beats(m, cards)
    assert [b.seg_ids for b in beats] == [("s4",), ("s4",)]
    shots = build_scene_shots(m, cards, ["a.png", "b.png"], **SIZE).shots
    assert [(x.image, x.start, x.duration) for x in shots] == [
        ("cards/s1.png", 0.0, 14),
        ("cards/s3.png", 14, 7),
        ("a.png", 21, 9),
        ("b.png", 30, 10),
    ]
    assert all(x.motion == "still" for x in shots)
    assert [x.kind for x in shots[-2:]] == ["scene", "scene"]


def test_same_picture_in_a_row_is_one_shot_and_cat_lines_are_not_shown_to_the_ai():
    m = manifest(
        seg("s1", 0, 19, (0, 6, 12)), seg("l1", 20, 22, (20,), kind="listener"),
        seg("s2", 23, 39, (23, 31)), duration=40.0,
    )  # fmt: skip
    beats = narration_beats(m, {})
    assert "l1" not in "".join(b.text for b in beats)
    shots = build_scene_shots(m, {}, ["a.png"] * len(beats), **SIZE).shots
    assert len(shots) == 1 and shots[0].duration == 40.0 and shots[0].seg_ids == ["s1", "s2"]
    with pytest.raises(ValueError, match="語りの区切り"):
        build_scene_shots(m, {}, ["a.png"], **SIZE)


# --- 絵の選び ------------------------------------------------------------------


@pytest.fixture
def beats():
    return narration_beats(manifest(seg("s1", 0, 59, (0, 10, 20, 30, 40, 50))), {})


def choose(beats, scenes, llm):
    return choose_scenes(
        beats, scenes, llm=llm, prompts_dir=PROMPTS, persona="森さん", log=lambda _: None
    )


def test_ai_answer_is_used(beats, approved):
    ids = ["walk_morning", "desk_phone", "desk_handed", "store_night", "memo", "leave_work"]
    llm = FakeLLM(answer(*ids))
    got = choose(beats, approved, llm)
    assert got.ids == ids and got.filled == 0 and got.issues == []
    assert "森さん" in llm.users[0] and "s1の文0。" in llm.users[0] and "{" not in llm.users[0]


def test_unknown_name_is_asked_again(beats, approved):
    good = ["walk_morning", "desk_phone", "desk_handed", "store_night", "memo", "leave_work"]
    llm = FakeLLM(answer(*good[:5], "cat_photo"), answer(*good))
    assert choose(beats, approved, llm).ids == good
    assert "cat_photo" in llm.users[1]


def test_same_picture_too_long_is_asked_again(beats, approved):
    long = answer(*["memo"] * 6)
    good = ["walk_morning", "desk_phone", "desk_handed", "store_night", "memo", "leave_work"]
    llm = FakeLLM(long, answer(*good))
    assert choose(beats, approved, llm).ids == good
    assert "60 秒続く" in llm.users[1]
    # 直らなければ、そのまま使って注意に出す
    got = choose(beats, approved, FakeLLM(long, long, long))
    assert got.ids == ["memo"] * 6 and got.filled == 0 and got.issues


def test_too_many_uses_is_an_issue():
    m = manifest(seg("s1", 0, 79, range(0, 80, 10)), duration=80.0)
    b = narration_beats(m, {})
    assert choice_issues(b, ["a", "b"] * 4) == [
        "「a」が 4 つの場面に出る（3 つまで）",
        "「b」が 4 つの場面に出る（3 つまで）",
    ]
    assert choice_issues(b, ["a", "b", "c", "d"] * 2) == []


def test_gaps_get_pictures_that_fit_any_narration(beats, approved):
    neutral = {x.scene_id for x in approved if x.neutral}
    for llm in (None, FakeLLM(LLMError("ログインが切れています")), FakeLLM("よめない", "{}", "[]")):
        got = choose(beats, approved, llm)
        assert got.filled == 6 and set(got.ids) <= neutral and got.issues
        assert all(a != b for a, b in zip(got.ids, got.ids[1:], strict=False))
    partial = json.dumps({"scenes": [{"n": 1, "id": "memo"}, {"n": 3, "id": "talk"}]})
    got = choose(beats, approved, FakeLLM(partial, LLMError("x")))
    assert got.ids[0] == "memo" and got.ids[2] == "talk" and got.filled == 4


def test_choice_is_reused_only_for_the_same_narration(tmp_path, beats, approved):
    key = choice_key(beats, approved, "森さん", "m")
    save_choice(tmp_path, key, ["memo"] * 6)
    assert load_choice(tmp_path, key) == ["memo"] * 6
    assert load_choice(tmp_path, choice_key(beats[1:], approved, "森さん", "m")) is None
    assert load_choice(tmp_path, choice_key(beats, approved[1:], "森さん", "m")) is None
    assert load_choice(tmp_path / "nai", key) is None
