"""M6：台本と DB から説明欄の材料を作る（koten.media.prepare.kit_input・chapter_ranges）。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from koten.config import DEFAULT_CONFIG_DIR
from koten.media import produce
from koten.media.model import VoiceManifest
from koten.media.prepare import (
    NOTICE_ADVICE,
    NOTICE_ALWAYS,
    NOTICE_CHART,
    NOTICE_DATA,
    NOTICE_DATA_FINDINGS,
    NOTICE_DATA_STATS,
    NOTICE_REFS,
    card_specs,
    chapter_ranges,
    data_notice,
    kit_input,
    promise_line,
    uses_estat_api,
)
from koten.publish_kit.kit import DESCRIPTION_MAX, PINNED_LINE, build_description
from koten.script.placeholders import Resolver
from koten.script.s_marks import endpoints
from koten.stats.estat import ESTAT_API_CREDIT
from koten.stats.keys import parse_key, series_entry
from koten.stats.series import parse_points, parse_series, read_series_rows
from koten.vague import pointing_phrases, vague_phrases
from koten.visuals.cards import stat_source
from tests.stat_keys_fixture import point_row, series_row
from tests.test_placeholders_s import _targets_by_tier, planned, s_env  # noqa: F401
from tests.test_script_s import run

CAND = {
    "candidate_id": "aozora:001#1/q1",
    "work_id": "aozora:001",
    "title": "比べる心",
    "author_names": ["甲"],
    "section": "一",
    "quote_text": "一節の本文。",
    "license": "PD_JP",
    "base_book": "底本の本",
    "url": "https://www.aozora.gr.jp/cards/001/card1.html",
}
CANON = {
    "candidate_id": "canon:lunyu:1.1",
    "work_id": "canon:lunyu",
    "title": "論語",
    "author_names": ["孔子"],
    "section": "学而 1",
    "quote_text": "學而時習之",
    "license": "PD_JP",
    "base_book": "",
    "url": "",
    "source_id": "J-lunyu-1",
}


def _script(**kw):
    return {
        "episode_id": "E1",
        "format": "A",
        "title": "{{title:aozora:001#1/q1}}で考える",
        "comment_prompt": kw.get(
            "question", "{{author:aozora:001#1/q1}}の言葉を、どう読みますか。"
        ),
        "chapters": [
            {
                "chapter_id": "ch0",
                "role": "opening",
                "title": "はじめに",
                "segments": [
                    {
                        "seg_id": "ch0-s1",
                        "kind": "narration",
                        "text": "語りの文。二つ目。三つ目。",
                        "visual": {"type": "photo", "ref": None},
                    },
                ],
            },
            {
                "chapter_id": "ch2",
                "role": "classic",
                "title": "一節",
                "segments": [
                    {
                        "seg_id": "ch2-s1",
                        "kind": "quote",
                        "text": "{{quote:aozora:001#1/q1}}",
                        "visual": {"type": "quote_card", "ref": "aozora:001#1/q1"},
                    },
                    {
                        "seg_id": "ch2-s2",
                        "kind": "quote",
                        "text": "{{quote:canon:lunyu:1.1}}",
                        "visual": {"type": "quote_card", "ref": "canon:lunyu:1.1"},
                        "translation": {"ref": "S-lunyu-1.1-1", "kind": "shiyaku", "label": "試訳"},
                    },
                    {
                        "seg_id": "ch2-s3",
                        "kind": "narration",
                        "text": "背景の語り。",
                        "visual": {"type": "photo", "ref": None},
                        "facts": ["F1"],
                        "refs": ["J-genkai-1"],
                        "findings": ["R1"],
                    },
                ],
            },
        ],
    }


def _resolver():
    return Resolver(
        {CAND["candidate_id"]: CAND, CANON["candidate_id"]: CANON},
        {},
        {"W0001": "同期の昇進を素直に喜べない"},
        refs={
            "J-genkai-1": {
                "ref_id": "R-genkai",
                "ref_title": "言海",
                "ref_pub_year": "1891",
                "ref_credit": "国立国会図書館デジタルコレクション『言海』",
                "ref_pid": "123",
                "locator": "第3巻 45コマ",
                "text": "語釈",
            }
        },
        findings={
            "R1": {
                "source_label": "ミシガン大学の調査（2019年）",
                "citation": "Smith, J. (2019). Title. Journal, 12(3), 45-67. https://doi.org/10.1/x",
            }
        },
    )


def test_kit_sources_carry_credits_licenses_and_citations():
    kit = kit_input(
        _script(),
        _resolver(),
        fact_sources={
            "F1": [
                {
                    "role": "confirm",
                    "kind": "aozora_csv",
                    "title": "作家別作品一覧",
                    "url": "https://www.aozora.gr.jp/index_pages/person1.html",
                    "locator": "",
                    "license": "CC BY 4.0",
                    "credit": "青空文庫 作家別作品一覧",
                },
                {
                    "role": "lead",
                    "kind": "wikipedia",
                    "title": "ウィキペディア",
                    "url": "https://ja.wikipedia.org/x",
                    "license": "CC BY-SA 4.0",
                    "credit": "",
                },
            ]
        },
        credits=["音声：VOICEVOX:テスト"],
        hashtags=["#古典"],
        source_renderings={
            "J-lunyu-1": {
                "ref_credit": "國譯漢文大成",
                "locator": "1巻 3頁",
                "ref_url": "",
                "ref_pid": "999",
            }
        },
    )
    # 問いかけ・タイトルの記号は差し込む
    assert kit.question == "甲の言葉を、どう読みますか。" and kit.title == "『比べる心』で考える"
    by_title = {c.title: c for c in kit.classics}
    assert by_title["比べる心"].base_book == "底本の本"
    # 古典の一節：画面の原文の版と URL（国会図書館の pid）
    assert by_title["論語"].base_book == "國譯漢文大成　1巻 3頁"
    assert (
        by_title["論語"].url == "https://dl.ndl.go.jp/pid/999" and by_title["論語"].label == "試訳"
    )
    # 研究は書誌、事実の出典は CC BY のクレジットとライセンス（ウィキペディアは出さない）
    assert kit.data_sources == [
        "Smith, J. (2019). Title. Journal, 12(3), 45-67. https://doi.org/10.1/x"
    ]
    assert any("青空文庫 作家別作品一覧" in x and "CC BY 4.0" in x for x in kit.background_sources)
    assert not any("wikipedia" in x for x in kit.background_sources)
    # 語釈：クレジットと国会図書館の URL
    assert any(
        x.startswith("国立国会図書館デジタルコレクション『言海』") and "dl.ndl.go.jp/pid/123" in x
        for x in kit.background_sources
    )


def test_chapter_ranges_add_ref_seconds_like_the_planner():
    script = _script()
    formats = {
        "A": {
            "chapters": [
                {"role": "opening", "target_sec": [30, 60]},
                {"role": "classic", "target_sec": [90, 160], "fact_sec": [20, 30]},
            ]
        }
    }
    r = chapter_ranges(script, formats)
    # 事実（fact_sec）と語釈（def_sec が無ければ 20〜30 秒）と研究（1件 60 秒）の分だけ上の端を
    # 広げる。下の端はそのまま
    assert r == {"ch0": (30.0, 60.0), "ch2": (90.0, 280.0)}
    # 研究の章（形式A）は、もともと研究を読む章なので足さない
    script["chapters"][1]["role"] = "research"
    formats["A"]["chapters"].append({"role": "research", "target_sec": [45, 90]})
    assert chapter_ranges(script, formats)["ch2"] == (45.0, 120.0)  # 語釈の 30 秒だけ


def test_prepare_lines_reading_overrides_are_scoped_and_tied_to_text():
    from koten.media.prepare import prepare_lines
    from koten.voice.reading import text_sha

    script = _script()
    script["chapters"][0]["segments"][0]["text"] = "ぐん〳〵進む。"  # 語りでも踊り字を開く
    resolver = _resolver()
    lines = {x.seg_id: x for x in prepare_lines(script, resolver)}
    assert (
        lines["ch0-s1"].reading == "ぐんぐん進む。" and lines["ch0-s1"].display == "ぐん〳〵進む。"
    )
    assert lines["ch2-s1"].chapter_title == "一節"

    # 回の段落の key は、その回だけに効く
    mine = prepare_lines(script, resolver, {"E1:ch2-s1": "いっせつのほんぶん。"})
    other = prepare_lines({**script, "episode_id": "E2"}, resolver, {"E1:ch2-s1": "いっせつ。"})
    assert {x.seg_id: x for x in mine}["ch2-s1"].reading == "いっせつのほんぶん。"
    assert {x.seg_id: x for x in other}["ch2-s1"].reading == "一節の本文。"

    # 候補の ID の key：sha が今の画面の文と合うときだけ
    good = {f"aozora:001#1/q1@{text_sha('一節の本文。')}": "あう。"}
    stale = {"aozora:001#1/q1@00000000": "ちがう。"}
    assert {x.seg_id: x for x in prepare_lines(script, resolver, good)}[
        "ch2-s1"
    ].reading == "あう。"
    assert {x.seg_id: x for x in prepare_lines(script, resolver, stale)}["ch2-s1"].reading == (
        "一節の本文。"
    )


def test_prepare_lines_word_readings_fix_words_but_not_whole_overrides():
    from koten.media.prepare import prepare_lines

    script = _script()
    script["chapters"][0]["segments"][0]["text"] = "高さに層むと、また奔って来て乗る。"
    words = [("奔って", "はしって"), ("層む", "かさむ")]
    lines = {x.seg_id: x for x in prepare_lines(script, _resolver(), None, words)}
    assert lines["ch0-s1"].reading == "高さにかさむと、またはしって来て乗る。"
    assert lines["ch0-s1"].display == "高さに層むと、また奔って来て乗る。"  # 画面は原文のまま
    # 人が段落の読みを丸ごと直した段落は、その読みのまま
    whole = {"E1:ch0-s1": "たかさにそうむと。"}
    lines = {x.seg_id: x for x in prepare_lines(script, _resolver(), whole, words)}
    assert lines["ch0-s1"].reading == "たかさにそうむと。"


# --- 系列の記号の説明欄・カード・e-Stat のクレジット（段2・設計 §5.10） -----------------------

OLD = {
    "stat_id": "old_stat",
    "label": "仕事の量を挙げた人の割合",
    "value": "39.5",
    "unit": "%",
    "survey": "労働安全衛生調査",
    "year": "2025",
    "url": "https://www.mhlw.go.jp/toukei/list/49-23.html",
}
# 社会・人口統計体系（API の系列。年度）
HOURS = {
    "label": "1日に仕事をした時間の平均",
    "unit": "分",
    "survey": "社会・人口統計体系",
    "publisher": "総務省",
    "period_kind": "年度",
    "source_kind": "estat_api",
    "url": "https://www.e-stat.go.jp/dbview?sid=0000010113",
}
HOURS_POINTS = {"1986": "444", "1991": "431", "1996": "", "2021": "387"}
HOURS_LINE = "「社会・人口統計体系」（総務省）1986年度・2021年度　https://www.e-stat.go.jp/dbview?sid=0000010113"
HOURS_MADE = "「社会・人口統計体系」（総務省）を加工して作成"


def series_answer(key: str, points: dict[str, str], **cells: Any) -> dict[str, Any]:
    """系列の記号の答え（koten.stats.keys.series_entry が作る、Task 1 の答えの形）。

    points は {年: 文字}（空の文字は印）。cells は台帳の行の欄（書かない欄は series_row の
    既定）。"""
    k = parse_key(key)
    s = parse_series([series_row(series_id=k.ident, **cells)])[0]
    pts = parse_points([point_row(k.ident, y, v) for y, v in points.items()])
    d, why = series_entry(k, s, pts, owner_ok=False, trend_ok=False, stale=False)
    assert d is not None, why
    return d


def _stat_seg(seg_id: str, key: str) -> dict[str, Any]:
    return {
        "seg_id": seg_id,
        "kind": "stat",
        "text": f"{{{{stat:{key}}}}}",
        "visual": {"type": "chart", "ref": key},
    }


def _narr_seg(seg_id: str, text: str) -> dict[str, Any]:
    return {"seg_id": seg_id, "kind": "narration", "text": text, "visual": {"type": "photo"}}


def _screen_text(key: str) -> str:
    ends = endpoints(key)
    if ends:
        e1, e2 = ends
        return (
            f"{{{{stat_name:{e2}}}}}　{{{{stat_value:{e1}}}}}（{{{{stat_year:{e1}}}}}）"
            f"→ {{{{stat_value:{e2}}}}}（{{{{stat_year:{e2}}}}}）"
        )
    return f"{{{{stat_name:{key}}}}}　{{{{stat_value:{key}}}}}（{{{{stat_year:{key}}}}}）"


def _series_script(*segments: dict[str, Any]) -> dict[str, Any]:
    """一節の段落（説明欄に要る古典）と、統計の段落 segments の台本。"""
    quote = {
        "seg_id": "ch1-s0",
        "kind": "quote",
        "text": "{{quote:aozora:001#1/q1}}",
        "visual": {"type": "quote_card", "ref": "aozora:001#1/q1"},
    }
    chapter = {"chapter_id": "ch1", "role": "stats_now", "title": "今の数", "segments": []}
    chapter["segments"] = [quote, *segments]
    # 画面の文字の層：グラフの段落（visual が chart）に、その統計の数字の項目を 1 つ（形式 S は、
    # 画面の文字の層から実際に描くグラフで「加工して作成」を決める）
    chapter["screen"] = [
        {"seg_id": seg["seg_id"], "kind": "stat", "text": _screen_text(seg["visual"]["ref"])}
        for seg in segments
        if (seg.get("visual") or {}).get("type") == "chart"
    ]
    return {"episode_id": "E1", "format": "S", "title": "仕事の時間", "chapters": [chapter]}


def _series_resolver(stats: dict[str, dict[str, Any]]) -> Resolver:
    return Resolver({CAND["candidate_id"]: CAND}, stats, {"W0001": "仕事の時間が長い"})


def test_kit_lists_each_series_once_with_the_years_read():  # Review Focus 4
    compare = series_answer("hours_fy@1986~2021", HOURS_POINTS, **HOURS)
    point = series_answer("hours_fy@2021", HOURS_POINTS, **HOURS)
    assert compare["kind"] == "compare" and compare["uses_api"] and point["kind"] == "point"
    script = _series_script(
        _stat_seg("ch1-s1", "hours_fy@1986~2021"),
        _narr_seg("ch1-s2", "いまは{{stat:hours_fy@2021}}。"),
    )
    resolver = _series_resolver({"hours_fy@1986~2021": compare, "hours_fy@2021": point})
    kit = kit_input(script, resolver, fact_sources={}, credits=[], hashtags=[])
    # 系列ごとに1行（使った期を年の順に「・」で、重ねない）。グラフに使った系列は、そのあとに
    # 「加工して作成」（D-039）
    assert kit.data_sources == [HOURS_LINE, HOURS_MADE]
    assert NOTICE_CHART in kit.notices
    # 助言ではない旨は、どの回の注意書きにも入る（2026-12-20 オーナー 質問1。作り方の節から移した）
    assert kit.notices[:2] == [NOTICE_ALWAYS, NOTICE_ADVICE]
    assert stat_source(
        {"survey": "社会・人口統計体系", "year": "2021", "period_label": "2021年度"}
    ) == ("出典：社会・人口統計体系（2021年度）")


def test_kit_puts_the_made_lines_after_every_series_line():
    leave = {"2015": "47.6", "2025": "66.9"}
    paid = dict(unit="%", label="年次有給休暇の取得率", survey="就労条件総合調査")
    stats = {
        "old_stat": OLD,
        "paid_leave@2015~2025": series_answer(
            "paid_leave@2015~2025", leave, **paid, publisher="厚生労働省"
        ),
        "hours_fy@2021": series_answer("hours_fy@2021", HOURS_POINTS, **HOURS),
        "hours_fy@1986": series_answer("hours_fy@1986", HOURS_POINTS, **HOURS),
    }
    script = _series_script(
        _stat_seg("ch1-s1", "old_stat"),
        _stat_seg("ch1-s2", "paid_leave@2015~2025"),
        _narr_seg("ch1-s3", "{{stat:hours_fy@2021}}と{{stat:hours_fy@1986}}。"),
    )
    kit = kit_input(script, _series_resolver(stats), fact_sources={}, credits=[], hashtags=[])
    paid_url = "https://www.e-stat.go.jp/stat-search/files?toukei=00000000"  # series_row の既定
    assert kit.data_sources == [
        "労働安全衛生調査（厚生労働省、2025年）　https://www.mhlw.go.jp/toukei/list/49-23.html",
        f"「就労条件総合調査」（厚生労働省）2015年・2025年　{paid_url}",
        HOURS_LINE,  # 語りの 2 つの記号の期を年の順に
        "「就労条件総合調査」（厚生労働省）を加工して作成",  # グラフは paid_leave だけ
    ]


def test_card_specs_choose_the_line_chart_for_compare_keys():
    compare = series_answer("hours_fy@1986~2021", HOURS_POINTS, **HOURS)
    point = series_answer("hours_fy@2021", HOURS_POINTS, **HOURS)
    script = _series_script(
        _stat_seg("ch1-s1", "hours_fy@1986~2021"),
        _stat_seg("ch1-s2", "hours_fy@2021"),
        _stat_seg("ch1-s3", "old_stat"),
    )
    stats = {"hours_fy@1986~2021": compare, "hours_fy@2021": point, "old_stat": OLD}
    by = {c.seg_id: c for c in card_specs(script, _series_resolver(stats))}
    # 比べる2点は折れ線のカード（台本の visual は chart のまま）
    line = by["ch1-s1"]
    assert line.type == "line_chart"
    assert line.stat == {
        "label": "1日に仕事をした時間の平均",
        "unit": "分",
        "survey": "社会・人口統計体系",
        "publisher": "総務省",
        "value1": "444",
        "value2": "387",
        "period_label1": "1986年度",
        "period_label2": "2021年度",
        "year1": "1986",
        "year2": "2021",
        "points": compare["points"],
        "cycle": compare["cycle"],
    }
    assert [p["value"] for p in line.stat["points"]] == ["444", "431", "", "387"]
    # 系列の1点は今の統計のカードに期の言い方を足す。stats.csv の行は今のまま
    assert by["ch1-s2"].type == "chart" and by["ch1-s2"].stat == {
        "label": "1日に仕事をした時間の平均",
        "value": "387",
        "unit": "分",
        "survey": "社会・人口統計体系",
        "year": "2021",
        "period_label": "2021年度",
    }
    assert by["ch1-s3"].type == "chart" and by["ch1-s3"].stat == {
        k: OLD[k] for k in ("label", "value", "unit", "survey", "year")
    }
    assert set(by) == {"ch1-s0", "ch1-s1", "ch1-s2", "ch1-s3"}


def test_card_specs_carry_the_screen_notes_of_series_keys():  # 2026-12-01 オーナー
    # 系列の記号の答えに画面の注（screen_year_notes）があれば、どちらのカードにも渡す
    notes = [{"year": "1996", "note": "沖縄県を除く"},
             {"year": "2011", "note": "ネットでも答えられる", "from": True}]  # fmt: skip
    cells = {**HOURS, "year_notes": notes}
    compare = series_answer("hours_fy@1986~2021", HOURS_POINTS, **cells)
    point = series_answer("hours_fy@2021", HOURS_POINTS, **cells)
    script = _series_script(
        _stat_seg("ch1-s1", "hours_fy@1986~2021"),
        _stat_seg("ch1-s2", "hours_fy@2021"),
        _stat_seg("ch1-s3", "old_stat"),
    )
    stats = {"hours_fy@1986~2021": compare, "hours_fy@2021": point, "old_stat": OLD}
    by = {c.seg_id: c for c in card_specs(script, _series_resolver(stats))}
    # あいだの年の 1 つの年の注（1996）は出さない。from の注は画面だけ（文では言わない）
    want = ["2011年度から、ネットでも答えられる"]
    assert by["ch1-s1"].stat["screen_year_notes"] == want
    assert by["ch1-s2"].stat["screen_year_notes"] == want
    assert "year_notes" not in compare and "year_notes" not in point
    assert "screen_year_notes" not in by["ch1-s3"].stat  # stats.csv の行は今のまま


def _settings(credit: str) -> SimpleNamespace:
    """produce._kit が読む設定だけ（[kit]・[voicevox] と config_dir）。"""
    sections = {"kit": {"channel_name": "古典チャンネル"}, "voicevox": {"credit": credit}}
    return SimpleNamespace(
        section=lambda name: sections.get(name, {}), config_dir=DEFAULT_CONFIG_DIR
    )


def _episode(script: dict[str, Any], stats: dict[str, dict[str, Any]]) -> SimpleNamespace:
    resolver = _series_resolver(stats)
    data = SimpleNamespace(fact_sources={}, stats=stats, plan={})
    return SimpleNamespace(episode_id="E1", script=script, resolver=resolver, data=data)


def test_api_series_bring_the_estat_credit_and_pass_the_number_check():
    # 実の台帳の系列（11 本）を、どれも比べる2点のグラフで使った回
    rows = read_series_rows(DEFAULT_CONFIG_DIR)
    assert len(rows) >= 11
    assert len(rows) < 40, "系列が 40 本を超えた。前の年が印の年 2020 に重なるので数え方を直す"
    stats: dict[str, dict[str, Any]] = {}
    for i, r in enumerate(rows):
        # 系列ごとに前の年を変える（同じ表の系列も別の行になる。印の年 2020 に重ならないよう、
        # 系列が増えても 2020 より前に収まる年から数える）
        y1 = str(1980 + i)
        key = f"{r['series_id']}@{y1}~2025"
        # 台帳の区切り・保留は外し、数は試しのもの（見るのは説明欄の行の長さと数の決まり）
        cells = {k: v for k, v in r.items() if k != "series_id"}
        cells |= {"breaks": "", "joins": "", "status": ""}
        stats[key] = series_answer(key, {y1: "10.5", "2020": "", "2025": "12.5"}, **cells)
    script = _series_script(*(_stat_seg(f"ch1-s{i}", k) for i, k in enumerate(stats, start=1)))
    assert uses_estat_api(stats.values())
    kit = produce._kit(_settings("VOICEVOX:テスト"), _episode(script, stats), None)
    # クレジット：VOICEVOX の次に e-Stat の API の決まった文
    assert kit.credits == ["音声：VOICEVOX:テスト", ESTAT_API_CREDIT]
    made = [x for x in kit.data_sources if x.endswith("を加工して作成")]
    assert len(kit.data_sources) - len(made) == len(rows)
    assert len(made) == len({(r["survey"], r["publisher"]) for r in rows})  # 調査と作成機関の組
    text = build_description(kit, VoiceManifest("E1", 3, 1.0, "0.0.0", 24000))
    assert len(text) <= DESCRIPTION_MAX and ESTAT_API_CREDIT in text
    assert all(f"・{x}" in text for x in kit.data_sources)
    # ファイルの系列だけの回には、e-Stat の API のクレジットを入れない
    files = {k: v for k, v in stats.items() if not v["uses_api"]}
    assert files and not uses_estat_api(files.values())
    script = _series_script(*(_stat_seg(f"ch1-s{i}", k) for i, k in enumerate(files, start=1)))
    kit = produce._kit(_settings("VOICEVOX:テスト"), _episode(script, files), None)
    assert kit.credits == ["音声：VOICEVOX:テスト"]
    # VOICEVOX のクレジットが空でも、e-Stat の文は入る（空は承認のほうで止める）
    script = _series_script(_stat_seg("ch1-s1", "hours_fy@1986~2021"))
    api = {"hours_fy@1986~2021": series_answer("hours_fy@1986~2021", HOURS_POINTS, **HOURS)}
    assert produce._kit(_settings(""), _episode(script, api), None).credits == [ESTAT_API_CREDIT]


def test_approval_needs_the_estat_credit(tmp_path):
    key = "hours_fy@1986~2021"
    ep = _episode(
        _series_script(_stat_seg("ch1-s1", key)),
        {key: series_answer(key, HOURS_POINTS, **HOURS)},
    )
    file_key = "paid_leave@2015~2025"
    ep_file_only = _episode(
        _series_script(_stat_seg("ch1-s1", file_key)),
        {
            file_key: series_answer(
                file_key, {"2015": "47.6", "2025": "66.9"}, survey="就労条件総合調査"
            )
        },
    )
    desc_with, desc_without = tmp_path / "with.txt", tmp_path / "without.txt"
    desc_with.write_text(f"説明欄\n\n音声：VOICEVOX:テスト\n{ESTAT_API_CREDIT}\n", "utf-8")
    desc_without.write_text("説明欄\n\n音声：VOICEVOX:テスト\n", "utf-8")
    assert produce.estat_credit_blocker(ep, desc_without) == (
        "説明欄に e-Stat の API のクレジットが無い（koten produce --episode E1 --from kit）"
    )
    assert produce.estat_credit_blocker(ep, desc_with) is None
    assert produce.estat_credit_blocker(ep_file_only, desc_without) is None
    # 説明欄がまだ無い回は、公開用キットが無いことのほうで止める
    assert produce.estat_credit_blocker(ep, tmp_path / "none.txt") is None


def test_used_ids_count_the_s_marks():
    """形式 S の記号（統計の名前・数・年・動き・出典、研究の短い一文）も、使った統計・研究に数える。
    段落の findings が無くても、語りの研究の記号から数える。"""
    from koten.media.prepare import used_ids

    text = (
        "{{stat_name:a@2018~2025}}は、{{stat_year:a@2018}}の{{stat_value:a@2018}}から、"
        "{{stat_year:a@2025}}には{{stat_value:a@2025}}に{{stat_move:a@2018~2025}}。"
        "{{stat_src:b@2025}}。{{finding_src:FN-1}}の研究によると、{{finding_say:FN-1}}"
        "{{senjin_name:SJ-1}}は、{{senjin_who:SJ-1}}{{senjin:SJ-1}}"
    )
    script = {"chapters": [{"title": "見出し", "segments": [_narr_seg("ch1-s1", text)]}]}
    ids = used_ids(script)
    assert ids["stats"] == ["a@2018~2025", "a@2018", "a@2025", "b@2025"]
    assert ids["findings"] == ["FN-1"]
    assert ids["senjin"] == ["SJ-1"]


def test_used_ids_count_the_stats_shown_only_on_screen():
    """形式 S で、語りが数を読まずに画面に出す統計も数える（承認の前の確かめ・出典・クレジットの
    もと）。数えないと、確かめていない統計が画面に出る。"""
    from koten.media.prepare import used_ids

    seg = _narr_seg("ch1-s1", "{{stat_name:a@2025}}は{{stat_value:a@2025}}だ。")
    screen = [
        {"seg_id": "ch1-s1", "kind": "stat", "text": "{{stat_name:b@2025}}　{{stat_value:b@2025}}"},
        {"seg_id": "ch1-s1", "kind": "source", "text": "出典：{{stat_src:c@2018~2025}}"},
    ]
    script = {"chapters": [{"title": "見出し", "segments": [seg], "screen": screen}]}
    assert used_ids(script)["stats"] == ["a@2025", "b@2025", "c@2018~2025"]


def test_used_ids_count_the_rows_behind_a_calculation():
    """「なぜ」の回の計算した数（{{num:…}}・{{val:…}}）は、式のもとの統計を数える。数えないと、
    計算だけに使った、確かめていない統計が承認を通る。"""
    from koten.media.prepare import used_ids
    from koten.why.numbers import read_numbers

    numbers = read_numbers(
        {
            "cut": {"calc": "[a_2011] - [a_2021]", "unit": "分", "digits": 1, "say": "四分"},
            "days": {"assume": 5, "unit": "日", "why": "週に働く日の数を置いた"},
            "day": {"calc": "(cut + [b_2021]) / days", "unit": "分", "digits": 1},
        }
    )
    seg = _narr_seg("ch1-s1", "十年で{{num:cut}}減った。")
    screen = [{"seg_id": "ch1-s1", "kind": "stat", "text": "一日に　{{val:day}}"}]
    script = {"chapters": [{"title": "見出し", "segments": [seg], "screen": screen}]}
    assert used_ids(script, numbers)["stats"] == ["a_2011", "a_2021", "b_2021"]


def test_number_hold_only_for_s_stat_screens():
    from koten.media.prepare import prepare_lines

    script = _script()
    ch = script["chapters"][1]  # 3 段落ある章
    sid = [s["seg_id"] for s in ch["segments"]]
    ch["screen"] = [
        {"seg_id": sid[0], "kind": "stat", "text": "{{stat:x}}"},
        {"seg_id": sid[1], "kind": "finding", "text": "{{finding:R1}}"},
    ]
    resolver = _resolver()
    # A〜D：screen があっても（形式 A の台本に screen は無いが）どの段落も 0
    assert {x.hold_sec for x in prepare_lines(script, resolver, number_hold=8.0)} == {0.0}
    script["format"] = "S"
    holds = {x.seg_id: x.hold_sec for x in prepare_lines(script, resolver, number_hold=8.0)}
    assert holds[sid[0]] == 8.0
    assert holds[sid[1]] == 0.0  # 研究だけ
    assert all(v == 0.0 for k, v in holds.items() if k != sid[0])  # 項目の無い段落
    # 秒を渡さなければ何もしない
    assert {x.hold_sec for x in prepare_lines(script, resolver)} == {0.0}


# --- 形式 S：説明欄のくわしい説明とつかみ ---------------------------------------


def test_s_hook_skips_stat_paragraphs():
    script = {
        "episode_id": "E1",
        "format": "S",
        "chapters": [
            {
                "chapter_id": "ch0",
                "role": "opening",
                "title": "はじめに",
                "segments": [
                    _narr_seg("ch0-s1", "{{stat_name:a@2018~2025}}が減った。"),
                    _narr_seg("ch0-s2", "ある会社員の話。次の文。三つ目。"),
                ],
            }
        ],
    }
    kit = kit_input(script, _resolver(), fact_sources={}, credits=[], hashtags=[])
    assert kit.hook == "ある会社員の話。次の文。"


def test_s_details_resolved_without_source_lines(s_env, tmp_path):  # noqa: F811
    from koten.db import connect

    eid = planned(s_env)
    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    ep = produce.load_episode(connect(s_env.ssd_root), s_env.ssd_root, eid, s_env.config_dir)
    raw = ep.script["description"]
    kit = kit_input(ep.script, ep.resolver, fact_sources={}, credits=[], hashtags=[])
    assert kit.details
    assert not any("{{" in x for x in kit.details)
    # 研究ごとに、一文のすぐあとに自分の「調べた人：」と「限界：」の行が付く。同じ文の研究があっても
    # 行を消さない
    claims = [i for i, x in enumerate(raw) if x.startswith("{{finding_src:") and "{{finding:" in x]
    assert len(claims) >= 3
    texts = [x for x in raw if "{{source:" not in x]
    assert len(kit.details) == len(texts)
    for i in claims:
        j = texts.index(raw[i])
        assert kit.details[j] == ep.resolver.resolve(raw[i])
        assert kit.details[j + 1].startswith("調べた人：")
        assert kit.details[j + 1] == ep.resolver.resolve(raw[i + 1])
        assert kit.details[j + 2].startswith("限界：")
        assert kit.details[j + 2] == ep.resolver.resolve(raw[i + 2])
    skipped = [x for x in raw if "{{source:" in x]
    assert skipped, "the fixture should carry a quote source line"
    for line in skipped:
        assert ep.resolver.resolve(line) not in kit.details
    exact = [ep.resolver.resolve(x) for x in raw if x.startswith("{{stat:")]
    assert exact and all(x in kit.details for x in exact)


def test_s_made_lines_follow_the_charts_drawn_from_the_screen_layer():
    """段落の語りが統計の記号で始まらなくても、画面の文字の層で描くグラフの調査には
    「加工して作成」が付く。描かない調査には付かない。"""
    point = series_answer("hours_fy@2021", HOURS_POINTS, **HOURS)
    script = _series_script(
        _narr_seg("ch1-s1", "ここは数字ではない語り。{{stat_name:hours_fy@2021}}の話。")
    )
    script["chapters"][0]["screen"] = [
        {"seg_id": "ch1-s1", "kind": "stat", "text": _screen_text("hours_fy@2021")},
        {"seg_id": "ch1-s1", "kind": "source", "text": "出典：{{stat_src:hours_fy@2021}}"},
    ]
    resolver = _series_resolver({"hours_fy@2021": point})
    kit = kit_input(script, resolver, fact_sources={}, credits=[], hashtags=[])
    assert HOURS_MADE in kit.data_sources
    script["chapters"][0]["screen"] = []  # グラフを描かないなら付けない
    resolver = _series_resolver({"hours_fy@2021": point})
    kit = kit_input(script, resolver, fact_sources={}, credits=[], hashtags=[])
    assert HOURS_MADE not in kit.data_sources


def test_fixed_notices_name_the_sections_not_vague_words():
    """2026-12-20 オーナー「曖昧さを残した文章は説明欄でもそうだが、動画中でも使わないでほしい」。
    決まった注意書きは、指すものを説明欄の見出しの名前で書く。"""
    assert NOTICE_ADVICE == "この動画は、医療・お金・法律・政治について助言するものではありません。"
    for text in (
        NOTICE_ALWAYS,
        NOTICE_ADVICE,
        NOTICE_DATA,
        NOTICE_DATA_STATS,
        NOTICE_DATA_FINDINGS,
        NOTICE_CHART,
        NOTICE_REFS,
        promise_line("仕事が終わらない", stats=True, classics=True),
        promise_line("仕事が終わらない", stats=False, classics=True),
        PINNED_LINE,
    ):
        assert vague_phrases(text) == [], text
        # 前後や置き場所でも指さない（「その」「すぐ下の」など。2026-12-20 オーナー）
        assert pointing_phrases(text, allow_self=True) == [], text
    for text in (NOTICE_DATA, NOTICE_DATA_STATS, NOTICE_DATA_FINDINGS, NOTICE_CHART):
        assert "「▼この動画で使った調査・データ」" in text
    assert "「▼背景と昔の資料の出典」" in NOTICE_REFS


def test_data_notice_says_only_what_the_episode_used():
    assert data_notice(stats=True, findings=True) == NOTICE_DATA
    assert data_notice(stats=True, findings=False) == NOTICE_DATA_STATS
    assert "論文" not in NOTICE_DATA_STATS
    assert data_notice(stats=False, findings=True) == NOTICE_DATA_FINDINGS
    assert "調査の数字" not in NOTICE_DATA_FINDINGS
    assert data_notice(stats=False, findings=False) == ""


def test_promise_puts_the_numbers_first_and_names_the_sections():
    """約束（説明欄の 2 行目）は調査の数字が主で、古典は手がかり。作者の名前で始めない
    （2026-12-20 オーナー「古典や小説は援用する程度」）。"""
    both = promise_line("仕事が終わらない", stats=True, classics=True)
    assert both == (
        "この動画では、「仕事が終わらない」という悩みを、調査の数字と古典の一節をもとに考えます。"
        "使った調査は「▼この動画で使った調査・データ」に、古典は「▼この動画で読んだ古典」に"
        "書いています。"
    )
    only = promise_line("仕事が終わらない", stats=False, classics=True)
    assert "調査" not in only and "「▼この動画で読んだ古典」" in only
    # 「なぜ」の回は、悩みの代わりに回の問い
    why = promise_line("なぜ楽にならないのか", stats=True, classics=True, kind="疑問")
    assert why.startswith("この動画では、「なぜ楽にならないのか」という疑問を、調査の数字と")
    assert promise_line("", stats=True, classics=True) == ""
    assert promise_line("仕事が終わらない", stats=False, classics=False) == ""


def test_the_description_names_the_book_behind_an_old_person(s_env):  # noqa: F811
    """語りで話した昔の人は、元の本・版（訳した人と年）・URL を説明欄に 1 度だけ出す（R5・R7）。"""
    from koten.db import connect

    eid = planned(s_env)
    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    ep = produce.load_episode(connect(s_env.ssd_root), s_env.ssd_root, eid, s_env.config_dir)
    row = ep.resolver.senjin["SJ-m"]
    kit = kit_input(ep.script, ep.resolver, fact_sources={}, credits=[], hashtags=[])
    line = f"{row.source_ja}　{row.edition}　{row.source_url}"
    assert row.source_url.startswith("https://") and kit.background_sources.count(line) == 1


def test_s_kit_notices_and_promise(s_env):  # noqa: F811
    from koten.db import connect

    eid = planned(s_env)
    r, _ = run(s_env, eid)
    assert r.state == "script_done", r.state_msg
    ep = produce.load_episode(connect(s_env.ssd_root), s_env.ssd_root, eid, s_env.config_dir)
    kit = kit_input(ep.script, ep.resolver, fact_sources={}, credits=[], hashtags=[])
    assert kit.promise.startswith("この動画では、「") and "調査の数字と古典の一節" in kit.promise
    for text in (kit.promise, *kit.notices):
        assert vague_phrases(text) == [], text


def test_only_a_recorded_take_goes_into_the_narration():
    """人の一言は、作り手が自分の声で録った wav があるときだけ章の最後に入る。無い回・省く・
    文字だけ（前の形）は入れない（2026-12-20 オーナー：一言が無くても動画は作れるように）。"""
    from koten.media.prepare import prepare_lines

    resolver = _resolver()
    for take, n in (
        ({"chapter_id": "ch0"}, 0),
        ({"chapter_id": "ch0", "skip": True, "audio_path": "voice/human_take.wav"}, 0),
        ({"chapter_id": "ch0", "text": "私もそうでした。"}, 0),
        ({"chapter_id": "ch0", "text": "私も。", "audio_path": "voice/human_take.wav"}, 1),
    ):
        script = _script()
        script["human_take"] = take
        lines = prepare_lines(script, resolver)
        takes = [x for x in lines if x.kind == "human_take"]
        assert len(takes) == n, take
        assert all(x.audio_path == "voice/human_take.wav" for x in takes)


def test_prepare_lines_keeps_listener_segment_as_a_line_without_visual():
    from koten.media.prepare import prepare_lines

    script = _script()
    script["chapters"][0]["segments"].append(
        {"seg_id": "ch0-l1", "kind": "listener", "slot": "open", "text": "えっ、そうなの？"}
    )
    lines = {x.seg_id: x for x in prepare_lines(script, _resolver())}
    cat = lines["ch0-l1"]
    assert (cat.kind, cat.visual, cat.display, cat.hold_sec) == (
        "listener",
        {},
        "えっ、そうなの？",
        0.0,
    )
