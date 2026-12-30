"""説明欄の「数字と研究のくわしい説明」：頭の同じ統計を 1 行にまとめる（koten.media.details）。

数・調査は試しのもの（実の台帳の数ではない）。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from koten.media.details import detail_lines, join_stats
from koten.media.prepare import kit_input
from koten.script.placeholders import Resolver, format_stat
from tests.test_sayings import saying

WHO = "フルタイムで働く人（5人以上の職場で、パートの人を除く）が、"
BOSS = "10人以上の勤め先で部下のいる上司のうち、"


def row(label: str, value: str, year: str, survey: str = "毎月の調査", unit: str = "時間"):
    return {"label": label, "value": value, "unit": unit, "survey": survey, "year": year}


STATS = {
    "hours_18": row(f"{WHO}働いた時間", "167.5", "2018"),
    "hours_25": row(f"{WHO}働いた時間", "160.5", "2025"),
    "days_18": row(f"{WHO}仕事に出た日の数", "20.0", "2018", unit="日"),
    "days_25": row(f"{WHO}仕事に出た日の数", "19.2", "2025", unit="日"),
    "no_slack": row(
        f"{BOSS}「余裕がなくなった」と答えた人の割合", "43.4", "2026", "上司の調査", "%"
    ),
    "no_help": row(f"{BOSS}「手助けを躊躇う」と答えた人の割合", "19.2", "2026", "上司の調査", "%"),
    "sleep_18": row("仕事がある日の眠る時間", "5.91", "2018", "眠りの調査"),
    "sleep_26": row("仕事がある日の眠る時間", "6.18", "2026", "働き方の調査"),
    "alone": row("ほかの話の割合", "50", "2026", "べつの調査", "%"),
}


def lines(*raw: str) -> list[str]:
    made = [f"{{{{stat:{x}}}}}" if x in STATS else x for x in raw]
    return detail_lines(made, Resolver({}, STATS, {}))


def test_one_statistic_reads_as_before():
    assert lines("alone") == [format_stat(STATS["alone"])]
    assert lines("hours_18", "alone")[0] == format_stat(STATS["hours_18"])


def test_the_people_asked_are_written_once():
    assert lines("hours_18", "hours_25", "days_18", "days_25") == [
        f"{WHO}働いた時間は、2018年が167.5時間、2025年が160.5時間。"
        "仕事に出た日の数は、2018年が20.0日、2025年が19.2日（毎月の調査）"
    ]
    # 調査も年も同じなら、年は終わりに 1 度だけ。かぎかっこの中の言葉は切らない
    assert lines("no_slack", "no_help") == [
        f"{BOSS}「余裕がなくなった」と答えた人の割合は43.4%、"
        "「手助けを躊躇う」と答えた人の割合は19.2%（上司の調査、2026年）"
    ]


def test_the_same_question_in_two_surveys_keeps_both_names():
    assert lines("sleep_18", "sleep_26") == [
        "仕事がある日の眠る時間は、2018年が5.91時間（眠りの調査）、2026年が6.18時間（働き方の調査）"
    ]


def test_a_note_stays_with_its_statistic():
    """注のある統計は、離れた所の統計とまとめない（注がどの数の話か分からなくなるため）。"""
    note = "注意：国の数え方が途中で変わった"
    got = lines("hours_18", "alone", "hours_25", note)
    assert got == [*lines("hours_18"), *lines("alone"), *lines("hours_25"), note]
    # 同じ所に並んだ統計は、注があってもまとめる
    assert lines("hours_18", "hours_25", note) == [*lines("hours_18", "hours_25"), note]
    # 注の付いた行には、あとから別の数を足さない
    got = lines("no_slack", note, "alone", "no_help")
    assert got == [*lines("no_slack"), note, *lines("alone"), *lines("no_help")]
    # どちらのあとにも注が無ければ、離れていても始めの行に入る
    got = lines("no_slack", "alone", "no_help")
    assert got == [*lines("no_slack", "no_help"), *lines("alone")]


def test_nothing_is_lost():
    text = "\n".join(lines(*STATS))
    for r in STATS.values():
        for part in (r["value"] + r["unit"], r["survey"], r["year"]):
            assert part in text
    assert text.count(WHO) == text.count(BOSS) == 1


@pytest.mark.parametrize(
    "labels",
    [
        ("短い頭、その一", "短い頭、その二"),  # まとめても短くならない
        (
            "まったく別の人たちに聞いた、長い名前の数字の一",
            "ほかの人たちに聞いた、長い名前の数字の二",
        ),
    ],
)
def test_statistics_about_different_people_stay_apart(labels):
    rows = {f"k{i}": row(x, "1", "2026", unit="%") for i, x in enumerate(labels)}
    raw = [f"{{{{stat:{k}}}}}" for k in rows]
    assert detail_lines(raw, Resolver({}, rows, {})) == [format_stat(r) for r in rows.values()]


def test_series_answers_are_not_joined():
    """系列の答え（kind のある行）は、年ごとの注や基準を持つので、そのまま出す。"""
    point = STATS["hours_18"] | {"kind": "point", "period_label": "2018年"}
    got = detail_lines(["{{stat:p}}", "{{stat:q}}"], Resolver({}, {"p": point, "q": point}, {}))
    assert got == [format_stat(point)] * 2
    assert join_stats([STATS["alone"]]) == format_stat(STATS["alone"])


def test_words_from_one_work_share_a_line():
    """同じ作品の言葉を三つ引いた回は、「▼この動画で読んだ古典」に作品を 1 度だけ書く。"""
    one = saying()
    rows = [
        replace(one, saying_id=f"MG-x-{i}", source_where=where)
        for i, where in enumerate(("なかほど", "終わり近く", "なかほど"))
    ]
    other = replace(one, saying_id="MG-y", source_title="別の本", source_where="はじめ")
    said = {m.saying_id: m for m in (*rows, other)}
    segs = [
        {
            "seg_id": f"ch0-s{i}",
            "kind": "quote",
            "text": f"{{{{saying:{k}}}}}",
            "visual": {"type": "quote_card", "ref": k},
        }
        for i, k in enumerate(said)
    ]
    script = {
        "episode_id": "E1",
        "format": "S",
        "chapters": [{"chapter_id": "ch0", "role": "opening", "title": "始め", "segments": segs}],
    }
    resolver = Resolver({}, {}, {}, sayings=said)
    kit = kit_input(script, resolver, fact_sources={}, credits=[], hashtags=[])
    assert [(c.title, c.place) for c in kit.classics] == [
        (one.source_title, "なかほど・終わり近く"),
        ("別の本", "はじめ"),
    ]
