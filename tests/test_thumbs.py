"""サムネイル（koten.media.thumbs・render_thumbnails・templates/thumb.html・config/thumbs.yaml）と、
ChatGPT に絵を頼む指示文（templates/thumb_head.txt・docs/chatgpt_thumbnails.md）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT
from koten.media.model import Line, ThumbSpec
from koten.media.thumbs import (
    plain_text,
    put_thumb,
    read_thumbs,
    script_text,
    thumb_markdown,
    thumb_pictures,
    thumb_prompt,
    thumb_specs,
    thumb_worry,
)
from koten.plan.targets import read_targets
from koten.script.placeholders import Resolver
from koten.shortlines import ShortLine
from koten.visuals.cards import CardError, render_thumbnails, thumb_page
from koten.why.source import read_why
from tests.test_drawn import drawing
from tests.test_visuals import TEMPLATES, _png_size, chromium  # noqa: F401  fixture

PARTS = {p.stem: p.read_text("utf-8") for p in (TEMPLATES / "thumb").glob("*.svg")}
TPL = (TEMPLATES / "thumb.html").read_text("utf-8")
HEAD = (TEMPLATES / "thumb_head.txt").read_text("utf-8")
DOC = (REPO_ROOT / "docs" / "chatgpt_thumbnails.md").read_text("utf-8")

THESIS = {
    "target_id": "t_mind",
    "target": "終わらない日に、自分を責めてしまう",
    "question_no": 2,
    "question_first": "責めることは、誠実さと同じなのか",
    "answer": "要るのは記録だ",
    "work": {
        "target_id": "t_work",
        "target": "仕事の量が多すぎて、やり切れない",
        "question_no": 2,
        "question_first": "どれも同じ丁寧さで仕上げるのか",
        "answer": "どこまでやるかを決める",
    },
}
CONF = """
scenes: {仕事の量: desk}
numbers: {first: "強いストレスの人の/*[{value}]が/『仕事の量』を挙げた"}
targets:
  t_work:
    feel: 減らない量
    worry: "仕事の量が/多すぎて、/*[やり切れない]"
    questions: ["別の問い", "どれも/*[同じ丁寧さ]で/仕上げるのか"]
  t_mind: {worry: "使わない", questions: ["使わない", "使わない"]}
"""


def _short(short_id: str, say: str) -> ShortLine:
    fields = {f: "" for f in ShortLine.__dataclass_fields__}
    return ShortLine(**{**fields, "short_id": short_id, "say_ja": say})


def _resolver(**stats) -> Resolver:
    short = {f"stat:{k}": _short(f"stat:{k}", f"{k}の短い言い方") for k in stats}
    return Resolver({}, stats, {"W1": "悩みの元の文"}, short=short)


def _stat(value: str, unit: str = "%") -> dict:
    return {"value": value, "unit": unit, "survey": "ある調査", "publisher": "省", "year": 2025}


def _script(*keys: str, theme: str = "仕事の量") -> dict:
    def line(k):
        return f"{{{{stat_name:{k}}}}}　{{{{stat_value:{k}}}}}（{{{{stat_year:{k}}}}}）"

    items = [{"seg_id": "s", "kind": "stat", "text": line(k)} for k in keys]
    head = [{"seg_id": "s", "kind": "thesis", "text": "問い"}]
    return {"theme": [theme], "chapters": [{"screen": head}, {"screen": items}]}


@pytest.fixture
def conf(tmp_path) -> Path:
    (tmp_path / "thumbs.yaml").write_text(CONF, "utf-8")
    return tmp_path


def test_three_leads_on_light_and_dark(conf):
    warnings: list[str] = []
    r = _resolver(first=_stat("39.5"), second=_stat("50"))
    specs = thumb_specs(_script("first", "second"), {"thesis": THESIS}, r, conf, warnings)
    assert [(x.kind, x.dark) for x in specs] == [
        (k, d) for k in ("number", "worry", "question") for d in (False, True)
    ]
    assert {x.scene for x in specs} == {"desk"} and warnings == []
    number, worry, question = specs[::2]
    # 数字：画面に最初に出る数。誰の何の数か・年・出典も台帳から
    assert (number.text, number.label, number.year) == ("39.5%", "firstの短い言い方", "2025年")
    assert number.source == "ある調査（省）"
    # 確かめた言い方がある数字は、台帳の数を入れたその文で出す
    assert number.lines == "強いストレスの人の/*[39.5%]が/『仕事の量』を挙げた"
    # 悩みの言葉も問いも、仕事の面の的から（動画で先に話すほう）。文は確かめ済みのまま
    assert worry.text == THESIS["work"]["target"] == plain_text(worry.lines)
    assert question.text == THESIS["work"]["question_first"] == plain_text(question.lines)
    alone = {k: v for k, v in THESIS.items() if k != "work"}  # 仕事の面の的が無い回
    specs = thumb_specs(_script("first"), {"thesis": alone}, r, conf, warnings)
    assert specs[2].text == THESIS["target"] and specs[4].text == THESIS["question_first"]


def test_a_why_episode_uses_the_words_of_its_file(conf):
    """言葉は、オーナーが選んだ題名と同じ約束をするものを、台本のファイルに書いておく。"""
    plan = {
        "flow": "why",
        "question": "なぜ楽にならないのか",
        "feel": "走りどおしの気分",
        "thumbs": ["早く帰れるのに/*足が[重い]", "*[どこへ消えた]？"],
    }
    warnings: list[str] = []
    specs = thumb_specs(_script("first"), plan, _resolver(first=_stat("1")), conf, warnings)
    assert [(x.kind, x.text, x.dark) for x in specs] == [
        ("question", t, d)
        for t in ("早く帰れるのに足が重い", "どこへ消えた？")
        for d in (False, True)
    ]
    assert warnings == [] and specs[0].lines == plan["thumbs"][0]
    assert thumb_worry(plan, {}) == ("なぜ楽にならないのか", "走りどおしの気分")
    assert thumb_worry({**plan, "feel": ""}, {})[1]  # 書いていなければ、決まった気持ち
    assert thumb_worry({}, {}) == ("", "")


def test_numbers_that_do_not_stand_alone_are_skipped(conf):
    noted = {**_stat("3"), "year_notes": ["2025年は兵庫県を除く"]}
    r = _resolver(
        idx=_stat("94.3", "指数（2020年＝100）"), nolabel=_stat("1"), noted=noted, ok=_stat("2")
    )
    del r.short["stat:nolabel"]
    specs = thumb_specs(_script("idx", "nolabel", "noted", "ok"), {"thesis": THESIS}, r, conf, [])
    assert (specs[0].text, specs[0].lines) == ("2%", "")


def test_drawn_pictures_replace_the_program_scene(conf):
    """ChatGPT の絵があれば、絵ごとに 3 通り。番号の順（10 は 2 のあと）。"""
    folder = conf / "screens" / "E1"
    for n in (10, 2):
        drawing(folder / f"thumb_{n}.png", art=(1000, 60, 1400, 700))
    (folder / "thumb_x.png").write_bytes(b"")
    found = thumb_pictures(conf, "E1")
    assert [p.name for p in found] == ["thumb_2.png", "thumb_10.png"]
    warnings: list[str] = []
    args = (_script("first", theme="孤独"), {"thesis": THESIS}, _resolver(first=_stat("39.5")))
    specs = thumb_specs(*args, conf, warnings, found)
    assert [(x.kind, Path(x.picture).name) for x in specs] == [
        (k, name)
        for name in ("thumb_2.png", "thumb_10.png")
        for k in ("number", "worry", "question")
    ]
    assert warnings == []  # 場面の絵が無いテーマでも、注意は要らない
    assert thumb_pictures(conf, "E2") == []


def test_put_thumb_adds_or_replaces(conf, tmp_path):
    source = drawing(tmp_path / "保存した絵.png", art=(1000, 60, 1400, 700))
    first, notes = put_thumb(conf, "E1", source)
    second, _ = put_thumb(conf, "E1", source)
    again, _ = put_thumb(conf, "E1", source, 1)
    assert [x.name for x in (first, second, again)] == ["thumb_1.png", "thumb_2.png", "thumb_1.png"]
    assert notes == [] and thumb_pictures(conf, "E1") == [first, second]


def test_missing_scene_lines_and_number_are_warned_not_fatal(tmp_path):
    warnings: list[str] = []
    specs = thumb_specs(_script(theme="孤独"), {"thesis": THESIS}, _resolver(), tmp_path, warnings)
    assert [x.kind for x in specs[::2]] == ["worry", "question"]
    assert all(x.scene == "plain" and x.lines == "" and x.text for x in specs)
    assert [w for w in warnings if "場面の絵がまだ無い" in w and "孤独" in w]
    assert len([w for w in warnings if "行の区切り" in w]) == 2
    assert [w for w in warnings if "「数字」のサムネイルは作りません" in w]


def test_changed_target_text_is_never_replaced_by_the_old_lines(conf):
    thesis = {**THESIS, "work": {**THESIS["work"], "target": "文が変わった"}}
    warnings: list[str] = []
    specs = thumb_specs(_script(), {"thesis": thesis}, _resolver(), conf, warnings)
    assert specs[0].text == "文が変わった" and specs[0].lines == ""
    assert any("文が変わった" in w for w in warnings)


def test_formats_without_a_target_use_the_worry(conf):
    specs = thumb_specs({"theme": ["仕事の量"], "chapters": []}, {}, _resolver(), conf, [])
    assert [(x.kind, x.text) for x in specs] == [("worry", "悩みの元の文")] * 2


def _rows(lines: str) -> list[str]:
    return [re.sub(r"[\[\]]", "", x) for x in lines.split("/")]


def test_real_lines_match_the_checked_texts():
    """config/thumbs.yaml の行は、印を取ると的の一覧の文と同じ。大きい行は 1 つで、色の言葉がある。

    1 行 15 字まで・4 行までなら、どの行もスマホの一覧で読める大きさになる。"""
    conf = read_thumbs(DEFAULT_CONFIG_DIR)
    targets = {t.target_id: t for t in read_targets(DEFAULT_CONFIG_DIR).targets}
    assert set(conf["targets"]) == set(targets)
    found = []
    for tid, t in targets.items():
        entry = conf["targets"][tid]
        found += [(entry["worry"], t.target)]
        found += list(zip(entry["questions"], [q.first for q in t.questions], strict=True))
        assert 10 <= len(entry["feel"]) <= 60, tid
    for lines, text in found:
        assert plain_text(lines) == text
    for lines in [x for x, _ in found] + list(conf["numbers"].values()):
        rows = _rows(lines)
        big = [x for x in rows if x.startswith("*")]
        marks = re.findall(r"\[[^/\[\]]+\]", lines)
        assert len(big) == 1 and len(big[0]) <= 11 and len(marks) == 1, lines
        assert plain_text(marks[0]) in big[0] and len(rows) <= 4, lines
        assert max(len(x) for x in rows if x not in big) <= 15, lines
    # 的のあるテーマは、どれも場面の絵がある（猫だけの絵にならない）
    themes = {x for t in targets.values() for x in t.themes}
    assert themes <= set(conf["scenes"]) and set(conf["scenes"].values()) <= set(PARTS)


def test_the_number_phrase_is_the_checked_one():
    """数字の言い方は、確かめの記録で「ok」になった文のまま（縮めない）。"""
    conf = read_thumbs(DEFAULT_CONFIG_DIR)
    assert set(conf["numbers"]) == {"anzen_stress_workload@2025"}
    said = plain_text(conf["numbers"]["anzen_stress_workload@2025"]).replace("{value}", "39.5%")
    record = REPO_ROOT / "docs" / "checks" / "2026-12-20-thumbnail-phrases-short.json"
    rows = {x["id"]: x for x in _dicts(json.loads(record.read_text("utf-8"))) if "id" in x}
    assert rows["U2"]["verdict"] == "ok"
    assert re.sub(r"[／/\s]", "", rows["U2"]["text"]) == said


def _dicts(x):
    if isinstance(x, dict):
        yield x
    for y in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
        yield from _dicts(y)


def test_thumb_page_marks_and_escapes():
    page = thumb_page(
        ThumbSpec("worry", "a<b、/c", "[a<b]、/*c", scene="desk", dark=True), TPL, PARTS
    )
    assert '<span class="row"><mark>a&lt;b</mark>、</span><span class="row big">c</span>' in page
    assert '<body class="worry dark desk">' in page and "a<b" not in page
    page = thumb_page(ThumbSpec("number", "1時間54分", label="<x>"), TPL, PARTS)
    assert "<mark>1</mark><small>時間</small><mark>54</mark><small>分</small>" in page
    assert '<span class="row label">&lt;x&gt;</span>' in page
    assert '<body class="number light plain">' in page
    page = thumb_page(ThumbSpec("question", "a<b"), TPL, PARTS)  # 行の区切りの無い文
    assert '<div class="words free">a&lt;b</div>' in page
    with pytest.raises(CardError, match="種類「z」"):
        thumb_page(ThumbSpec("z", "x"), TPL, PARTS)
    with pytest.raises(CardError, match="場面の絵がありません"):
        thumb_page(ThumbSpec("worry", "x", scene="moon"), TPL, PARTS)


def test_thumb_page_puts_the_words_left_of_the_picture(tmp_path):
    """文字を置く幅は、絵のいちばん左まで。地の明るさは、絵の背景の色で決まる。"""
    light = drawing(tmp_path / "a.png", art=(960, 60, 1400, 700))
    page = thumb_page(ThumbSpec("worry", "x", "*x", picture=str(light)), TPL, PARTS)
    assert '<body class="worry light picture">' in page and "<svg" not in page
    assert '<img class="art" alt="" src="data:image/png;base64,' in page
    assert "--panel: 640px" in page and "--ground: #f2f2f0" in page
    wide = drawing(tmp_path / "b.png", art=(480, 60, 1400, 700), ground="#161616", ink="#ffffff")
    page = thumb_page(ThumbSpec("worry", "x", "*x", picture=str(wide)), TPL, PARTS)
    assert '<body class="worry dark picture">' in page and "--panel: 324px" in page
    with pytest.raises(CardError, match="絵を使えません"):
        thumb_page(ThumbSpec("worry", "x", picture=str(tmp_path / "無い.png")), TPL, PARTS)


# --- ChatGPT に貼る指示文 -------------------------------------------------------


def prompt(conf, again=False):
    return thumb_prompt(
        HEAD, *thumb_worry({"thesis": THESIS}, read_thumbs(conf)), SCRIPT, again=again
    )


def test_prompt_hands_over_the_content_and_leaves_the_scene_open(conf):
    text = prompt(conf)
    # 絵にする悩みは、左に重ねる文字と同じ 1 つ。ほかの悩みと答えは、台本の中にだけある
    assert "・見る人の悩み：仕事の量が多すぎて、やり切れない\n" in text
    assert "・絵で伝えたい気持ち：減らない量\n" in text
    assert THESIS["target"] not in text and THESIS["answer"] not in text
    assert not re.search(r"\{\w+\}|〔", text)
    page = thumb_markdown("題", text, day="2026-12-29")
    assert page.count("```") == 2 and text in page
    for name in re.findall(r"`(docs/[^`]+)`", page):
        assert (REPO_ROOT / name).is_file(), name


SCRIPT = "■ 終わらない日\nおにぎりは、まだ鞄の中だ。\n（台本の終わりの文）"


def test_chatgpt_reads_the_whole_script(conf):
    """2026-12-29 オーナー「台本全部を読ませたい」"""

    def line(ch, kind, text):
        return Line(ch, f"{ch}-s", kind, text, "読み", chapter_title=f"{ch}の題")

    lines = [
        line("ch0", "quote", "はたらけど"),
        line("ch0", "narration", "片づかない日がある。"),
        line("ch1", "transition", "ch1の題"),  # 章の題を読む段落は、二度書かない
        line("ch1", "narration", "数字は39.5%だ。"),
        line("ch1", "listener", "そんなに？"),
    ]
    assert script_text(lines).split("\n") == [
        "■ ch0の題",
        "（引用）はたらけど",
        "片づかない日がある。",
        "■ ch1の題",
        "数字は39.5%だ。",
        "（黒い猫）そんなに？",
    ]
    for again in (False, True):
        text = prompt(conf, again)
        assert f"\n{SCRIPT}\n（台本は、ここまでです）\n" in text
        assert "台本を、初めから終わりまで読む" in text
        assert "絵にする悩みは、「見る人の悩み」の1つだけ" in text  # 左に重ねる文字と、同じ悩み


def test_a_picture_made_before_is_polished_instead_of_starting_over(conf):
    """2026-12-29 オーナー「もう一往復くらい」：前に作った絵がある回は、絵を練り直す文になる。"""
    first, again = prompt(conf), prompt(conf, again=True)
    assert "うまくいったサムネイルの絵です" in first and "前に作った絵" not in first
    assert "この動画のサムネイルとして前に作った絵です" in again and "うまくいった" not in again
    for text in (first, again):  # 進め方の番号は、とばない
        steps = text.split("【進め方】")[-1]
        numbers = [int(x) for x in re.findall(r"^(\d+)\. ", steps, re.M)]
        assert numbers == list(range(1, len(numbers) + 1)) and len(numbers) >= 3
    old = ["config/screens/E1/thumb_1.png", "config/screens/E1/thumb_2.png"]
    page = thumb_markdown("題", again, day="2026-12-29", old=old)
    assert all(f"`{x}`" in page for x in old) and "thumb_success_art" not in page


def test_the_guide_shows_the_same_prompt_and_feelings():
    """docs/chatgpt_thumbnails.md の枠は、ひな型に 1 本目の動画の中身を入れた文。表は設定と同じ。"""
    conf = read_thumbs(DEFAULT_CONFIG_DIR)
    targets = {t.target_id: t for t in read_targets(DEFAULT_CONFIG_DIR).targets}
    first = read_why(DEFAULT_CONFIG_DIR, "overtime")
    script = "（ここに、台本の全文が入る）"
    only_first = [x.removeprefix("〔初〕") for x in HEAD.splitlines() if x.startswith("〔初〕")]
    frames = re.findall(r"```text\n(.*?)\n```", DOC, re.S)
    assert frames == [
        thumb_prompt(HEAD, first.question, first.feel, script, again=True),
        "\n".join(only_first),
    ]
    table = dict(re.findall(r"^\| (.+?) \| (.+?) \|$", DOC, re.M))
    for tid, t in targets.items():
        # 表に載せるのは、オーナーが「はい」と言った悩みだけ
        assert table.get(t.target) == (conf["targets"][tid]["feel"] if t.checked_by else None), tid
    for name in re.findall(r"`(docs/[^`]+\.(?:png|jpg|json))`|\((brand/[^)]+)\)", DOC):
        path = name[0] or f"docs/{name[1]}"
        assert (REPO_ROOT / path).is_file(), path


def test_cat_on_the_floor_sits_instead_of_hanging_its_tail():
    for scene, pose in (("road", "cat_sit"), ("spill", "cat_sit"), ("doors", "cat_loaf")):
        page = thumb_page(ThumbSpec("question", "x", scene=scene), TPL, PARTS)
        assert PARTS[pose] in page, scene


def test_drawing_parts_load_nothing_from_outside():
    scenes = {"desk", "apart", "road", "spill", "doors", "plain"}
    assert set(PARTS) == scenes | {"cat_side", "cat_sleep", "cat_loaf", "cat_sit"}
    for name in scenes - {"desk"}:  # 猫の足もとの場所（desk は絵のまま）
        assert f".{name} .pose {{" in TPL, name
    for name, svg in PARTS.items():
        assert not re.search(r"https?:|href|<script|<style|<image|url\(|\son\w+=", svg), name


def test_render_thumbnails_writes_pngs_and_removes_the_old_ones(tmp_path, chromium):  # noqa: F811
    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "thumb_6.png").write_bytes(b"old")
    (kit / "description.txt").write_text("説明", "utf-8")
    targets = yaml.safe_load((DEFAULT_CONFIG_DIR / "coping_targets.yaml").read_text("utf-8"))
    longest = max((q["first"] for t in targets["targets"] for q in t["questions"]), key=len)
    picture = drawing(tmp_path / "a.png", art=(960, 60, 1400, 700))
    specs = [
        ThumbSpec(
            "number", "1時間54分", label="夫が家事や育児にかける時間", year="2021年", source="x"
        ),
        ThumbSpec("question", longest, dark=True),
        ThumbSpec(
            "worry",
            "やり切れない",
            "仕事の量が多すぎて、毎日/*[やり切れない]",
            picture=str(picture),
        ),
    ]
    warnings: list[str] = []
    out = render_thumbnails(
        specs, tmp_path, templates_dir=TEMPLATES, warnings=warnings, log=lambda _: None
    )
    assert out == [f"kit/thumb_{n}.png" for n in (1, 2, 3)] and warnings == []
    assert all(_png_size(tmp_path / rel) == (1280, 720) for rel in out)
    assert not (kit / "thumb_6.png").exists() and (kit / "description.txt").exists()


def test_small_words_are_warned(tmp_path, chromium):  # noqa: F811
    """絵が左まで広がって、文字がスマホで読めない大きさになったら、注意に出す。"""
    picture = drawing(tmp_path / "a.png", art=(420, 60, 1400, 700))
    spec = ThumbSpec("worry", "x", "仕事の量が多すぎて、毎日/*[やり切れない]", picture=str(picture))
    warnings: list[str] = []
    render_thumbnails(
        [spec], tmp_path, templates_dir=TEMPLATES, warnings=warnings, log=lambda _: None
    )
    assert len(warnings) == 1 and "読みにくい" in warnings[0]
