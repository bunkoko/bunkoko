"""いくつかの統計を 1 枚にまとめるグラフ（> 折れ線：・> 増減：）。台本の行から説明欄まで。"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from koten.media.model import CardSpec
from koten.media.prepare import NOTICE_CHART, kit_input
from koten.media.s_screens import s_card_specs
from koten.media.screen_brief import OPEN_KINDS, card_texts
from koten.script.gates import resolver_for
from koten.script.graphs import (
    HEADS,
    change_text,
    graph_problems,
    name_parts,
    parse_graph,
    read_graph,
)
from koten.script.run import schema_errors
from koten.script.writer import ScriptConfig
from koten.stats.series import SERIES_FILE
from koten.visuals import cards as cards_mod
from koten.visuals import screens as sr
from koten.visuals.cards import CardError, card_page
from koten.visuals.graphs import graph_svg
from koten.why.judge import script_text
from koten.why.run import check
from koten.why.source import Item, WhyError, parse_why
from tests.test_visuals import TEMPLATES, chromium  # noqa: F401
from tests.why_fixture import WHY, more_stats, why_config, write_why

TITLE = "平日に仕事をしていた正社員の割合"
LINES = f"{TITLE}　夕方6時＝eve_2011・eve_2016・eve_2021／昼12時半＝noon_2011・noon_2016・noon_2021"
SURVEY = {
    "survey": "社会生活基本調査",
    "url": "https://www.e-stat.go.jp/stat-search/files?stat_infid=000032224352",
    "unit": "%",
}
STATS = {
    f"{name}_{year}": {**SURVEY, "year": str(year), "value": value}
    for name, values in (
        ("eve", {2011: "50.0", 2016: "49.2", 2021: "41.7"}),
        ("noon", {2011: "32.4", 2016: "36.8", 2021: "42.1"}),
    )
    for year, value in values.items()
}
STATS["min_2021"] = {**SURVEY, "year": "2021", "value": "26.1", "unit": "分"}
STATS["word_2021"] = {**SURVEY, "year": "2021", "value": "x"}
STATS["firm_2021"] = {
    **STATS["eve_2021"], "survey": "ある会社の調査", "url": "https://www.works-i.com/x"
}  # fmt: skip


# --- 台本の行 -------------------------------------------------------------------


def test_the_line_has_only_names_and_keys():
    g = parse_graph("lines", LINES)
    assert g.title == TITLE
    assert g.rows == (
        ("夕方6時", ("eve_2011", "eve_2016", "eve_2021")),
        ("昼12時半", ("noon_2011", "noon_2016", "noon_2021")),
    )
    line = HEADS["lines"] + g.line()
    assert line.startswith(
        f"折れ線：{TITLE}　夕方6時 {{{{stat_value:eve_2011}}}}（{{{{stat_year:eve_2011}}}}）→ "
    )
    assert "／昼12時半 {{stat_value:noon_2011}}" in line
    assert read_graph(line) == g  # 台本の JSON の行から、もとの形に戻る
    assert read_graph("計算：何の数か　{{val:x}}") is None
    assert read_graph("増減：何の数か　{{stat_value:x}}") is None  # 名前の無い行は、グラフにしない


@pytest.mark.parametrize(
    "text",
    [
        TITLE,
        "夕方6時＝eve_2011・eve_2021",
        f"{TITLE}　夕方6時＝eve_2011",
        f"{TITLE}　＝eve_2011・eve_2021",
        f"{TITLE}　夕方6時＝50.0%・41.7%",
        f"{TITLE}　夕方6時 {{{{stat_value:eve_2011}}}}",
        f"{TITLE}　夕方6時＝eve_2011・eve_2021／",
    ],
)
def test_a_line_of_another_shape_is_refused(text):
    assert parse_graph("lines", text) is None


@pytest.mark.parametrize(
    ("shape", "text", "message"),
    [
        ("lines", LINES, ""),
        ("change", "2011年から2021年への題　夕方6時＝eve_2011・eve_2021", ""),
        ("lines", "題　甲＝eve_2011・eve_2021／乙＝noon_2011・noon_2016", "年がそろわない"),
        ("lines", "題　甲＝eve_2021・eve_2011", "年の順に並べる"),
        ("lines", "題　甲＝eve_2011・eve_2011", "年の順に並べる"),
        ("lines", "題　甲＝eve_2011・min_2021", "単位が違う（%・分）"),
        ("lines", "題　甲＝eve_2011・word_2021", "数として読めない（word_2021）"),
        ("lines", "題　" + "／".join(f"{x}＝eve_2011・eve_2021" for x in "甲乙丙"), "線は 2 本"),
        ("lines", "題　とても長い名前を付けた線＝eve_2011・eve_2021", "名前が長い"),
        ("change", "題　甲＝eve_2011・eve_2021", "題に、比べる年（2011年・2021年）が無い"),
        ("change", "2011年から2021年へ　甲＝eve_2011・eve_2016・eve_2021", "ID は 2 つずつ"),
        (
            "change",
            "2011年から2021年へ　" + "／".join(f"{x}＝eve_2011・eve_2021" for x in "甲乙丙丁戊己"),
            "棒は 5 本まで",
        ),
        # 改変を認めない発行元があるので、民間の調査の数はグラフにしない
        ("lines", "題　甲＝eve_2011・firm_2021", "役所の調査だけをグラフにする（ある会社の調査"),
        ("lines", "題　甲＝eve_2011・none_2021", ""),  # 一覧に無い ID は、記号の検査が知らせる
    ],
)
def test_a_graph_that_cannot_be_drawn_says_why(shape, text, message):
    found = graph_problems(parse_graph(shape, text), STATS)
    assert len(found) == (1 if message else 0), found
    assert message in "".join(found)


@pytest.mark.parametrize(
    ("first", "last", "text"),
    [
        ("20.7", "26.1", "+5.4分"),
        ("61.6", "57.6", "−4.0分"),
        ("1,398", "1,253", "−145分"),
        ("10", "12.5", "+2.5分"),
        ("41.7", "41.7", "±0.0分"),
    ],
)
def test_the_change_is_counted_from_the_two_values(first, last, text):
    assert change_text(first, last, "分") == text


def test_a_long_name_breaks_before_its_first_number():
    assert name_parts("朝9時まで") == ("朝", "9時まで")
    assert name_parts("9時〜12時") == ("9時〜12時",)
    assert name_parts("夕方5時から") == ("夕方", "5時から")
    assert name_parts("仕事") == ("仕事",)


# --- 線と棒の形 ------------------------------------------------------------------


def points(**years: str) -> list[dict[str, str]]:
    return [{"year": y[1:], "label": f"{y[1:]}年", "value": v} for y, v in years.items()]


SOURCE = "出典：社会生活基本調査（総務省）を加工して作成"
LINE_STAT = {
    "shape": "lines",
    "label": TITLE,
    "unit": "%",
    "rows": [
        {"name": "夕方6時", "points": points(y2011="50.0", y2016="49.2", y2021="41.7")},
        {"name": "昼12時半", "points": points(y2011="32.4", y2016="36.8", y2021="42.1")},
    ],
    "source": SOURCE,
    "notes": [],
}
CHANGE_STAT = {
    "shape": "change",
    "label": "正社員が平日に働いた時間の、2011年から2021年への変わり方（平均）",
    "unit": "分",
    "rows": [
        {"name": name, "points": points(y2011=a, y2021=b)}
        for name, a, b in (
            ("朝9時まで", "61.6", "57.6"),
            ("9時〜12時", "144.7", "141.8"),
            ("昼12時〜1時", "20.7", "26.1"),
            ("1時〜5時", "192.2", "190.0"),
            ("夕方5時から", "108.7", "87.3"),
        )
    ],
    "source": SOURCE,
    "notes": [],
}


def drawn(stat: dict) -> ET.Element:
    return ET.fromstring(graph_svg(stat))


def of(root: ET.Element, tag: str, *names: str) -> list[ET.Element]:
    found = [x for x in root.iter(tag) if set(names) <= set((x.get("class") or "").split())]
    return found


def words(root: ET.Element, *names: str) -> list[str]:
    """文字の並び（小さく書く単位も、続けて 1 つの文にする）。"""
    return ["".join(x.itertext()) for x in of(root, "text", *names)]


def test_lines_follow_the_years_and_start_the_scale_at_zero():
    row = {"name": "甲", "points": points(y2011="50", y2013="25", y2021="40")}
    root = drawn({**LINE_STAT, "rows": [row]})
    (line,) = of(root, "polyline", "line")
    xy = [tuple(map(float, p.split(","))) for p in line.get("points").split()]
    assert (xy[1][0] - xy[0][0]) / (xy[2][0] - xy[0][0]) == pytest.approx(0.2, abs=0.01)
    base = float(of(root, "line", "axis")[0].get("y1"))
    assert (base - xy[1][1]) / (base - xy[0][1]) == pytest.approx(0.5, abs=0.01)
    assert (base - xy[2][1]) / (base - xy[0][1]) == pytest.approx(0.8, abs=0.01)
    assert words(root, "zero") == ["0%"]
    assert words(root, "year") == ["2011年", "2013年", "2021年"]


def test_both_ends_have_a_name_and_a_number_and_the_middle_has_a_dot():
    root = drawn(LINE_STAT)
    assert words(root, "value") == ["50.0%", "41.7%", "32.4%", "42.1%"]
    assert words(root, "name") == ["夕方6時"] * 2 + ["昼12時半"] * 2
    assert len(of(root, "circle", "dot")) == 6
    # 2021 年の 2 つの点は、ほとんど同じ高さ。文字は、上（多いほう）と下に分ける
    heights = [float(x.get("y")) for x in of(root, "text", "value")]
    end = dict(zip(words(root, "value"), heights, strict=True))
    assert end["41.7%"] - end["42.1%"] >= 90
    # 線の色と、数の色は同じ
    assert words(root, "value", "two") == ["32.4%", "42.1%"]
    # あとの線の点に隠れる点は、大きくして、外側に見えるようにする
    size = [float(x.get("r")) for x in of(root, "circle", "dot")]
    assert size[2] > size[5] and size[:2] == size[3:5]


def test_the_middle_has_a_number_on_the_open_side():
    """語りで途中の年の数を言うとき、見る人が画面の数と照らせる（1 本目の 2016 年）。"""
    root = drawn(LINE_STAT)
    assert words(root, "mid") == ["49.2%", "36.8%"]
    assert words(root, "mid", "two") == ["36.8%"]
    dots = [float(x.get("cy")) for x in of(root, "circle", "dot")]
    upper, lower = (float(x.get("y")) for x in of(root, "text", "mid"))
    assert upper < dots[1] - 13 and lower > dots[4] + 13 + 30  # 上の線は点の上、下の線は点の下


def test_middle_numbers_without_room_are_left_out():
    many = {f"y{y}": "10" for y in range(2001, 2022)}
    root = drawn({**LINE_STAT, "rows": [{"name": "甲", "points": points(**many)}]})
    assert words(root, "mid") == []


def test_a_middle_number_keeps_off_the_line_and_the_zero():
    # 谷の点の数は、線の下へ。0 に近くて下に書けない谷には、書かない
    valley = {"name": "甲", "points": points(y2011="50", y2016="20", y2021="50")}
    root = drawn({**LINE_STAT, "rows": [valley]})
    (at,) = (float(x.get("y")) for x in of(root, "text", "mid"))
    assert at > float(of(root, "circle", "dot")[1].get("cy"))
    low = {"name": "甲", "points": points(y2011="50", y2016="1", y2021="50")}
    assert words(drawn({**LINE_STAT, "rows": [low]}), "mid") == []


def test_years_too_close_to_write_are_left_out():
    near = {f"y{y}": "10" for y in (2001, 2020, 2021)}
    root = drawn({**LINE_STAT, "rows": [{"name": "甲", "points": points(**near)}]})
    assert words(root, "year") == ["2001年", "2021年"]


def test_bars_go_up_or_down_from_zero():
    root = drawn(CHANGE_STAT)
    zero = float(of(root, "line", "axis")[0].get("y1"))
    bars = of(root, "rect", "bar")
    assert [("up" in x.get("class")) for x in bars] == [False, False, True, False, False]
    tall = [float(x.get("height")) for x in bars]
    top = [float(x.get("y")) for x in bars]
    assert tall[4] / tall[2] == pytest.approx(21.4 / 5.4, rel=0.01)  # 長さは、差のとおり
    assert top[2] + tall[2] == pytest.approx(zero) and top[4] == pytest.approx(zero)
    assert words(root, "value") == ["−4.0分", "−2.9分", "+5.4分", "−2.2分", "−21.4分"]
    # 名前は、0 の線をはさんで、棒の反対の側
    names = {x.text: float(x.get("y")) for x in of(root, "text", "name")}
    assert names["昼"] > zero > names["夕方"]


def test_names_are_escaped():
    stat = {**LINE_STAT, "rows": [{"name": "<b>&", "points": points(y2011="1", y2021="2")}]}
    svg = graph_svg(stat)
    assert "&lt;b&gt;&amp;" in svg and "<b>" not in svg


def test_a_card_without_numbers_or_a_source_is_not_made():
    template = (TEMPLATES / "graph_card.html").read_text("utf-8")
    page, sizes = card_page(CardSpec("s", "graph_card", stat=LINE_STAT), template)
    assert SOURCE in re.sub("<[^>]+>", "", page) and '<svg class="graph lines"' in page
    assert sizes == cards_mod.SIZES["graph_card"]
    for bad in ({**LINE_STAT, "source": ""}, {**LINE_STAT, "rows": []}):
        with pytest.raises(CardError, match="^s：.*数字か出典"):
            card_page(CardSpec("s", "graph_card", stat=bad), template)


NOTED = {"notes": ["注意：正社員は「正規の職員・従業員」。仕事が休みだった人も入れた平均"]}
FLAT_STAT = {  # 変わらなかった数と、減った数だけの棒
    **CHANGE_STAT,
    "rows": [
        {"name": "仕事", "points": points(y2011="8.0", y2021="8.0")},
        {"name": "通勤", "points": points(y2011="9.0", y2021="7.5")},
    ],
}
READ = """() => {
  const box = e => {
    const b = e.getBoundingClientRect();
    return [b.left, b.top, b.right, b.bottom];
  };
  const size = e => parseFloat(getComputedStyle(e).fontSize);
  const svg = document.querySelector('svg.graph'), scale = svg.getScreenCTM().a;
  const rest = [...document.querySelectorAll('.label, .source, .notes')];
  return {
    units: [...svg.querySelectorAll('.unit')].map(e => size(e) * scale),
    frame: box(document.getElementById('fit')),
    texts: [
      ...[...svg.querySelectorAll('text')].map(e => [e.textContent, size(e) * scale, box(e)]),
      ...rest.filter(e => e.textContent).map(e => [e.textContent, size(e), box(e)]),
    ],
  };
}"""


@pytest.mark.parametrize("room", [0, sr.ROOM_MIN, sr.ROOM_MAX])  # 0 は、文字だけの画面
@pytest.mark.parametrize("stat", [LINE_STAT, CHANGE_STAT, {**CHANGE_STAT, **NOTED}, FLAT_STAT])
def test_the_letters_are_large_and_never_touch(chromium, stat, room):  # noqa: F811
    template = (TEMPLATES / "graph_card.html").read_text("utf-8")
    spec = CardSpec("s", "graph_card", stat=stat)
    style = (
        f"{(TEMPLATES / sr.STYLE).read_text('utf-8')}\n"
        f":root{{--bg:{sr.GROUND};--art:none;--side:{sr.SIDE}px;--room:{room}px}}"
    )
    content, sizes = (
        sr._page(spec, template, style, top=False, over=None) if room else card_page(spec, template)
    )
    with cards_mod._browser() as browser:
        page = cards_mod._new_page(browser, 1920, 1080, cards_mod.DESIGN_HEIGHT)
        _, fitted = cards_mod._shoot(page, content, sizes)
        got = page.evaluate(READ)
    assert fitted
    assert min(got["units"]) >= 24  # 数のあとの小さい単位
    left, top, right, bottom = got["frame"]
    for text, px, box in got["texts"]:
        assert px >= 24, (text, px)
        assert box[0] >= left - 1 and box[2] <= right + 1, (text, box, got["frame"])
        assert box[1] >= top - 1 and box[3] <= bottom + 1, (text, box, got["frame"])
    # 字のまわりの空きを除いた四角どうしが、重ならない
    boxes = [
        (t, (x0, y0 + (y1 - y0) * 0.16, x1, y1 - (y1 - y0) * 0.16))
        for t, _, (x0, y0, x1, y1) in got["texts"]
    ]
    for i, (a, p) in enumerate(boxes):
        for b, q in boxes[i + 1 :]:
            apart = p[2] <= q[0] or q[2] <= p[0] or p[3] <= q[1] or q[3] <= p[1]
            assert apart, (a, b, p, q)


# --- 台本のファイルから、画面・一覧・説明欄まで ------------------------------------------

FIGURE = next(x for x in WHY.splitlines() if x.startswith("> 数字：フルタイム"))
GRAPH = (
    "> 折れ線：フルタイムで働く人のひと月　仕事＝hours_2018・hours_2025／休み＝rest_2018・rest_2025"
)
CHANGE = (
    "> 増減：フルタイムで働く人のひと月の、2018年から2025年への変わり方"
    "　仕事＝hours_2018・hours_2025／休み＝rest_2018・rest_2025"
)
SHORT = ScriptConfig(min_sec=60, max_sec=900)
MADE = "毎月勤労統計調査（厚生労働省）を加工して作成"


@pytest.fixture(scope="module")
def config(tmp_path_factory) -> Path:
    config_dir = why_config(tmp_path_factory.mktemp("graphs"))
    more_stats(config_dir, ("rest_2018", "8.5", "2018"), ("rest_2025", "12.0", "2025"))
    return config_dir


def checked(config: Path, *rows: str):
    write_why(config, WHY.replace(FIGURE, "\n".join(rows), 1))
    return check(config, "test", SHORT)


def paragraph(got, words: str = "毎月勤労") -> tuple[str, list[dict[str, str]]]:
    """words で始まる段落の ID と、画面の行。"""
    for ch in got.script["chapters"]:
        for seg in ch["segments"]:
            if seg["text"].startswith(words):
                return seg["seg_id"], [i for i in ch["screen"] if i["seg_id"] == seg["seg_id"]]
    raise AssertionError(words)


@pytest.mark.parametrize("line", [GRAPH, CHANGE])
def test_a_script_with_a_graph_has_no_problem(config, line):
    got = checked(config, line, "> 注：雇われて働く人の平均")
    assert got.problems == []
    assert schema_errors({**got.script, "episode_id": "E20261230-01"}) == []
    truth = got.data.plan["chapters"][1]["stat_ids"]
    assert {"hours_2018", "hours_2025", "rest_2018", "rest_2025"} <= set(truth)  # 確認する数に入る


def test_the_screen_line_has_marks_and_a_source_that_says_it_was_made_here(config):
    _, rows = paragraph(checked(config, GRAPH, "> 注：雇われて働く人の平均"))
    assert [i["kind"] for i in rows] == ["stat", "note", "source"]
    assert "折れ線：フルタイムで働く人のひと月　仕事 {{stat_value:hours_2018}}" in rows[0]["text"]
    assert rows[2]["text"] == "出典：{{stat_src:hours_2018}}を加工して作成"  # 調査は 1 度だけ


def test_the_card_gets_its_numbers_from_the_ledger(config):
    got = checked(config, CHANGE, "> 注：雇われて働く人の平均")
    sid, _ = paragraph(got)
    r = resolver_for(got.data, got.script)
    spec = {c.seg_id: c for c in s_card_specs(got.script, r)}[sid]
    assert (spec.type, spec.stat["shape"], spec.stat["unit"]) == ("graph_card", "change", "時間")
    assert spec.stat["label"] == "フルタイムで働く人のひと月の、2018年から2025年への変わり方"
    assert spec.stat["rows"][1] == {
        "name": "休み",
        "points": [
            {"year": "2018", "label": "2018年", "value": "8.5"},
            {"year": "2025", "label": "2025年", "value": "12.0"},
        ],
    }
    assert spec.stat["source"] == f"出典：{MADE}" and spec.stat["notes"] == ["雇われて働く人の平均"]
    kind, texts = card_texts(spec)
    assert kind in OPEN_KINDS  # 場面は ChatGPT に任せる
    assert texts == [
        "フルタイムで働く人のひと月の、2018年から2025年への変わり方",
        "仕事：−7.0時間（167.5時間 → 160.5時間）",
        "休み：+3.5時間（8.5時間 → 12.0時間）",
        f"出典：{MADE}",
        "雇われて働く人の平均",
    ]


def test_the_notes_of_the_years_come_with_the_graph(tmp_path):
    """数え方が変わった年の断りは、書かなくても画面に出る（> グラフ：と同じ）。"""
    config = why_config(tmp_path)
    path = config / SERIES_FILE
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    note = {"year": "2020", "note": "全国でネットでも答えられる", "from": True}
    rows[0]["year_notes"] = json.dumps([note], ensure_ascii=False)
    with path.open("w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    got = checked(config, "> 折れ線：長く働いた人の割合　働く人＝lfs_x@2018・lfs_x@2025")
    sid, shown = paragraph(got)
    assert [i["kind"] for i in shown] == ["stat", "note", "source"]
    assert "2020年から、全国でネットでも答えられる" in shown[1]["text"]
    spec = {c.seg_id: c for c in s_card_specs(got.script, resolver_for(got.data, got.script))}[sid]
    assert spec.stat["notes"] == [shown[1]["text"]]


def test_the_list_for_chatgpt_has_every_number_of_the_lines():
    kind, texts = card_texts(CardSpec("s", "graph_card", stat=LINE_STAT))
    assert kind == "昔と今の数字"
    assert texts == [
        TITLE,
        "夕方6時：50.0%（2011年）→ 49.2%（2016年）→ 41.7%（2021年）",
        "昼12時半：32.4%（2011年）→ 36.8%（2016年）→ 42.1%（2021年）",
        SOURCE,
    ]


def test_the_judge_reads_the_numbers(config):
    got = checked(config, GRAPH)
    text = script_text(got.why, resolver_for(got.data, got.script))
    assert "画面：折れ線：フルタイムで働く人のひと月　仕事 〔167.5時間〕（〔2018年〕）→" in text


def test_the_description_says_the_graph_was_made_here(config):
    def kit(got):
        r = resolver_for(got.data, got.script)
        return kit_input(got.script, r, fact_sources={}, credits=[], hashtags=[])

    before = kit(checked(config, FIGURE))
    assert MADE not in before.data_sources
    after = kit(checked(config, GRAPH))
    assert after.data_sources.count(MADE) == 1 and NOTICE_CHART in after.notices
    assert any("167.5時間" in x and "160.5時間" in x for x in after.details)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        (GRAPH.replace("rest_2025", "rest_2030"), "rest_2030"),
        (GRAPH.replace("rest_2025", "hours_2018"), "年の順に並べる"),
        (GRAPH.replace("・rest_2025", "・rest_2018"), "年の順に並べる"),
        (GRAPH.replace("仕事＝", "三割の仕事＝"), "「三割」を直接書いている"),
        (GRAPH.replace("フルタイムで働く人の", "その人たちの"), "前後を指す言い方（その）"),
        (GRAPH + "\n" + FIGURE, "グラフの段落に、注のほかの画面の文字を付けない"),
        (GRAPH + "\n" + CHANGE, "グラフの段落に、注のほかの画面の文字を付けない"),
        (CHANGE.replace("2018年から2025年への", ""), "題に、比べる年（2018年・2025年）が無い"),
    ],
)
def test_a_wrong_graph_is_found(config, line, message):
    assert message in "\n".join(checked(config, *line.split("\n")).problems)


def test_a_line_that_cannot_be_read_says_how_to_write_it():
    assert Item("lines", GRAPH.removeprefix("> 折れ線：")) in (
        parse_why("t", WHY.replace(FIGURE, GRAPH, 1)).chapters[1].paras[2].items
    )
    for line in (
        "折れ線：働いた時間　{{stat_value:hours_2018}}",
        "増減：働いた時間　仕事＝hours_2018",
    ):
        with pytest.raises(WhyError, match="何の数か　名前＝統計の ID・統計の ID／名前＝"):
            parse_why("t", WHY.replace(FIGURE, f"> {line}", 1))


def test_a_graph_card_can_be_kept_in_the_picture_list():
    """一覧のファイルに残した文字（JSON）から、同じカードに戻る。"""
    spec = CardSpec("s", "graph_card", stat=LINE_STAT)
    found = sr.ScreenSet("E20261231-01", "2026-12-31", Path("x"), specs={"s": spec})
    kept = json.loads(json.dumps(found.to_dict()))
    assert sr.ScreenSet.from_dict(kept, Path("x")).specs["s"] == spec
