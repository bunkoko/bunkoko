"""サムネイル（koten.media.thumbs・render_thumbnails・templates/thumb.html・config/thumbs.yaml）。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from koten.config import DEFAULT_CONFIG_DIR
from koten.media.model import ThumbSpec
from koten.media.thumbs import plain_text, read_thumbs, thumb_specs
from koten.plan.targets import read_targets
from koten.script.placeholders import Resolver
from koten.shortlines import ShortLine
from koten.visuals.cards import CardError, render_thumbnails, thumb_page
from tests.test_visuals import TEMPLATES, _png_size, chromium  # noqa: F401  fixture

PARTS = {p.stem: p.read_text("utf-8") for p in (TEMPLATES / "thumb").glob("*.svg")}
TPL = (TEMPLATES / "thumb.html").read_text("utf-8")

THESIS = {
    "target_id": "t_mind",
    "target": "終わらない日に、自分を責めてしまう",
    "question_no": 2,
    "question_first": "責めることは、誠実さと同じなのか",
    "work": {"target_id": "t_work", "target": "仕事の量が多すぎて、やり切れない"},
}
CONF = """
scenes: {仕事の量: desk}
lines:
  t_work: {worry: "仕事の量が/多すぎて、/[やり切れない]"}
  t_mind:
    worry: "使わない"
    questions: ["別の問い", "責めることは、/[誠実さ]と/同じなのか"]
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
    # 悩みの言葉は仕事の面の的、問いは回の問い。文は確かめ済みのまま、区切りだけ足す
    assert worry.text == THESIS["work"]["target"] == plain_text(worry.lines)
    assert question.text == THESIS["question_first"] == plain_text(question.lines)


def test_numbers_that_do_not_stand_alone_are_skipped(conf):
    noted = {**_stat("3"), "year_notes": ["2025年は兵庫県を除く"]}
    r = _resolver(
        idx=_stat("94.3", "指数（2020年＝100）"), nolabel=_stat("1"), noted=noted, ok=_stat("2")
    )
    del r.short["stat:nolabel"]
    specs = thumb_specs(_script("idx", "nolabel", "noted", "ok"), {"thesis": THESIS}, r, conf, [])
    assert specs[0].text == "2%"


def test_missing_scene_lines_and_number_are_warned_not_fatal(tmp_path):
    warnings: list[str] = []
    specs = thumb_specs(_script(theme="孤独"), {"thesis": THESIS}, _resolver(), tmp_path, warnings)
    assert [x.kind for x in specs[::2]] == ["worry", "question"]
    assert all(x.scene == "plain" and x.lines == "" and x.text for x in specs)
    assert [w for w in warnings if "場面の絵がまだ無い" in w and "孤独" in w]
    assert len([w for w in warnings if "行の区切り" in w]) == 2
    assert [w for w in warnings if "「数字」のサムネイルは作りません" in w]


def test_changed_target_text_is_never_replaced_by_the_old_lines(conf):
    thesis = {**THESIS, "work": {"target_id": "t_work", "target": "文が変わった"}}
    warnings: list[str] = []
    specs = thumb_specs(_script(), {"thesis": thesis}, _resolver(), conf, warnings)
    assert specs[0].text == "文が変わった" and specs[0].lines == ""
    assert any("文が変わった" in w for w in warnings)


def test_formats_without_a_target_use_the_worry(conf):
    specs = thumb_specs({"theme": ["仕事の量"], "chapters": []}, {}, _resolver(), conf, [])
    assert [(x.kind, x.text) for x in specs] == [("worry", "悩みの元の文")] * 2


def test_real_lines_match_the_checked_texts():
    """config/thumbs.yaml の行は、印を取ると的の一覧の文と同じ。1 行 10 字まで、5 行まで。"""
    conf = read_thumbs(DEFAULT_CONFIG_DIR)
    targets = {t.target_id: t for t in read_targets(DEFAULT_CONFIG_DIR).targets}
    assert set(conf["lines"]) == set(targets)
    for tid, t in targets.items():
        entry = conf["lines"][tid]
        rows = [(entry["worry"], t.target)]
        rows += list(zip(entry["questions"], [q.first for q in t.questions], strict=True))
        for lines, text in rows:
            assert plain_text(lines) == text
            assert len(re.findall(r"\[[^/\[\]]+\]", lines)) == 1, lines
            parts = lines.replace("[", "").replace("]", "").split("/")
            assert len(parts) <= 5 and max(map(len, parts)) <= 10, lines
    # 的のあるテーマは、どれも場面の絵がある（猫だけの絵にならない）
    themes = {x for t in targets.values() for x in t.themes}
    assert themes <= set(conf["scenes"]) and set(conf["scenes"].values()) <= set(PARTS)


def test_thumb_page_marks_and_escapes():
    page = thumb_page(
        ThumbSpec("worry", "a<b、/c", "[a<b]、/c", scene="desk", dark=True), TPL, PARTS
    )
    assert "<span><mark>a&lt;b</mark>、</span><span>c</span>" in page
    assert '<body class="worry dark desk">' in page and "a<b" not in page
    page = thumb_page(ThumbSpec("number", "1時間54分", label="<x>"), TPL, PARTS)
    assert "<mark>1</mark><small>時間</small><mark>54</mark><small>分</small>" in page
    assert "&lt;x&gt;" in page and '<body class="number light plain">' in page
    with pytest.raises(CardError, match="種類「z」"):
        thumb_page(ThumbSpec("z", "x"), TPL, PARTS)
    with pytest.raises(CardError, match="場面の絵がありません"):
        thumb_page(ThumbSpec("worry", "x", scene="moon"), TPL, PARTS)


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
    specs = [
        ThumbSpec(
            "number", "1時間54分", label="夫が家事や育児にかける時間", year="2021年", source="x"
        ),
        ThumbSpec("question", longest, dark=True),
    ]
    warnings: list[str] = []
    out = render_thumbnails(
        specs, tmp_path, templates_dir=TEMPLATES, warnings=warnings, log=lambda _: None
    )
    assert out == ["kit/thumb_1.png", "kit/thumb_2.png"] and warnings == []
    assert all(_png_size(tmp_path / rel) == (1280, 720) for rel in out)
    assert not (kit / "thumb_6.png").exists() and (kit / "description.txt").exists()
