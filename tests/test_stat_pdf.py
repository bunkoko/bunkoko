"""国の PDF の図から、年ごとの数を読む系列（source_kind が pdf_file。src/koten/stats/pdf.py）。

図は「年の列ごとに、内訳の数が縦に積み重なり、いちばん上に合計がある」積み上げのグラフ。
本物の PDF は使わず、pdftotext が出す語（文字と位置）の形で作る。"""

from __future__ import annotations

import json

import httpx
import pytest

import koten.cli as cli
from koten.net import Fetcher
from koten.sources.check import page_items, with_series_data
from koten.sources.locate import Word
from koten.stats.pdf import chart_points, pdf_problem
from koten.stats.series import (
    POINTS_COLUMNS,
    POINTS_FILE,
    SERIES_COLUMNS,
    SERIES_FILE,
    SeriesError,
    parse_series,
    read_point_rows,
    selection_change,
    series_problems,
)
from tests.test_stats_cli import env, srow, stats, write_csv  # noqa: F401 - env は fixture

URL = "https://www.mhlw.go.jp/content/000000001.pdf"
SEL = {
    "url": URL,
    "page": 2,
    "title": "大学卒",
    "title_band": [40, 60],
    "year_band": [200, 212],
    "first_year": "1987",
    "value_band": [70, 195],
    "take": "bottom",
}
# 年の見出し → 上から 合計・3 年目・2 年目・1 年目
CHART = {
    "62年": ["28.4", "8.3", "9.1", "11.1"],
    "63年": ["29.3", "8.6", "9.4", "11.4"],
    "１年": ["27.6", "8.0", "9.0", "10.7"],
    "２年": ["9.9", "9.9"],
}


def word(text: str, center: float, top: float) -> Word:
    return Word(text, center - 8, top, center + 8, top + 8, 0)


def chart(columns: dict[str, list[str]] = CHART, title: str = "大学卒") -> list[Word]:
    words = [word(title, 200, 45), word("短大等卒", 200, 10), word("（％）", 20, 45)]
    for i, (label, nums) in enumerate(columns.items()):
        center = 60 + 20 * i
        words.append(word(label, center, 202))
        words += [word(n, center, 80 + 30 * j) for j, n in enumerate(nums)]
    return words


def pdf_row(selector: dict | None = None, **kw) -> dict[str, str]:
    return srow(
        **{
            "series_id": "quit_1y",
            "label": "大学を出て就職した人のうち、1 年以内に辞めた人の割合",
            "survey": "新規学卒就職者の離職状況",
            "publisher": "厚生労働省",
            "table_title": "",
            "source_kind": "pdf_file",
            "selector": json.dumps(SEL if selector is None else selector, ensure_ascii=False),
            "url": URL,
            **kw,
        }
    )


def series(**changes):
    return parse_series([pdf_row({**SEL, **changes})])[0]


def read(words, **changes):
    pts = chart_points(series(**changes), words, fetched_at="2026-12-31T00:00:00", sha="abc")
    return {p.period: p.value for p in pts}


def test_reads_the_lowest_number_of_each_year_column():
    assert read(chart()) == {"1987": "11.1", "1988": "11.4", "1989": "10.7", "1990": "9.9"}


def test_reads_the_highest_number_up_to_the_last_year():
    # 3 年たっていない年の合計は「3 年以内」ではないので、last_year で止める
    assert read(chart(), take="top", last_year="1989") == {
        "1987": "28.4",
        "1988": "29.3",
        "1989": "27.6",
    }


def test_point_keeps_where_it_came_from():
    p = chart_points(series(), chart(), fetched_at="2026-12-31T00:00:00", sha="abc")[0]
    assert (p.series_id, p.src_label, p.fetched_at, p.src_sha) == (
        "quit_1y",
        "大学卒",
        "2026-12-31T00:00:00",
        "abc",
    )


@pytest.mark.parametrize(
    ("columns", "first"),
    [
        ({"31年": ["1.0"], "２年": ["2.0"]}, "2019"),  # 平成31年 → 令和2年
        ({"元年": ["1.0"], "２年": ["2.0"]}, "2019"),  # 令和元年
        ({"2019年": ["1.0"], "2020": ["2.0"]}, "2019"),  # 西暦
        ({"平成31年": ["1.0"], "令和２年": ["2.0"]}, "2019"),
    ],
)
def test_year_labels_can_be_written_in_japanese_eras_or_western_years(columns, first):
    assert read(chart(columns), first_year=first) == {"2019": "1.0", "2020": "2.0"}


def test_stops_when_the_year_labels_do_not_match_the_first_year():
    with pytest.raises(SeriesError, match="年の見出し.*62年.*1988"):
        read(chart(), first_year="1988")


def test_stops_when_a_year_is_missing_from_the_labels():
    gap = {k: v for k, v in CHART.items() if k != "63年"}
    with pytest.raises(SeriesError, match="年の見出し.*1年.*1988"):
        read(chart(gap))


def test_stops_when_another_chart_is_at_that_place():
    with pytest.raises(SeriesError, match="図の題.*大学卒.*高校卒"):
        read(chart(title="高校卒"))


def test_stops_when_a_number_belongs_to_no_year():
    with pytest.raises(SeriesError, match="どの年の列にも入らない.*12.3"):
        read([*chart(), word("12.3", 70, 100)])


def test_axis_numbers_beside_the_columns_are_not_read():
    # 目盛りの 40・20 は、いちばん左の年の列より外にある
    assert read([*chart(), word("40", 40, 75), word("20", 140, 120)]) == read(chart())


def test_stops_when_a_year_has_no_number():
    with pytest.raises(SeriesError, match="1990 年の列に数が無い"):
        read(chart({**CHART, "２年": []}))


def test_stops_when_there_is_no_year_label():
    with pytest.raises(SeriesError, match="年の見出しが無い"):
        read(chart(), year_band=[300, 310])


def test_stops_when_the_last_year_is_not_in_the_chart():
    with pytest.raises(SeriesError, match="last_year.*1995"):
        read(chart(), last_year="1995")


def test_words_that_are_not_numbers_are_ignored_in_the_value_band():
    assert read([*chart(), word("（注）", 70, 100)])["1987"] == "11.1"


def problems(selector):
    return series_problems(
        [pdf_row(selector)], [], themes={"仕事"}, legacy_ids=set(), blocked={}, metas={}
    )


def test_ledger_accepts_a_pdf_series_and_names_what_is_wrong():
    assert problems(SEL) == []
    assert problems({**SEL, "last_year": "2023"}) == []
    for change, said in [
        ({"url": "http://example.com/a.pdf"}, "url は https://"),
        ({"page": 0}, "page は 1 以上の整数"),
        ({"page": True}, "page は 1 以上の整数"),
        ({"title": ""}, "title が空"),
        ({"title_band": [60, 40]}, "title_band は"),
        ({"year_band": [1]}, "year_band は"),
        ({"value_band": ["70", 195]}, "value_band は"),
        ({"first_year": "昭和62"}, "first_year は半角 4 桁の年"),
        ({"last_year": "1980"}, "last_year は first_year より後"),
        ({"take": "middle"}, "take は bottom か top"),
        ({"takes": "top"}, "知らない鍵"),
    ]:
        got = problems({**SEL, **change})
        assert len(got) == 1 and said in got[0], (change, got)


def test_changing_the_place_in_the_pdf_needs_a_new_series():
    assert selection_change("pdf_file", SEL, dict(SEL), points=[]) == "same"
    assert selection_change("pdf_file", {**SEL, "take": "top"}, SEL, points=[]) == "different"


def test_only_a_pdf_is_accepted_as_the_source_file():
    assert pdf_problem(b"%PDF-1.7\n...") is None
    assert "HTML" in pdf_problem(b"<!DOCTYPE html><html>404")
    assert "空" in pdf_problem(b"")
    assert "PDF でない" in pdf_problem(b"PK\x03\x04")


@pytest.fixture
def pdf_env(env, monkeypatch):  # noqa: F811 - 取り込んだ fixture
    """PDF の系列 1 つだけの台帳。PDF はどの URL でも同じ中身を返す。"""
    write_csv(env.config / SERIES_FILE, SERIES_COLUMNS, [pdf_row()])
    served = {"body": b"%PDF-1.7 fake"}

    def handler(req: httpx.Request) -> httpx.Response:
        env.seen.append(req)
        return httpx.Response(200, content=served["body"])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(cli, "_make_fetcher", lambda s, raw, _client=None: fetcher(raw, client))
    monkeypatch.setattr("koten.stats.pdf.has_pdftotext", lambda: True)
    monkeypatch.setattr(
        "koten.sources.locate.page_words", lambda path, page: (chart(), 800.0, 600.0)
    )
    env.served = served
    return env


def fetcher(raw_dir, client):
    return Fetcher(raw_dir, user_agent="t (+https://t.invalid)", per_host_per_sec=1000,
                   timeout_sec=5, host_intervals={}, client=client)  # fmt: skip


def test_fetch_writes_the_numbers_read_from_the_pdf(pdf_env):
    r = stats(pdf_env, "fetch")
    assert r.exit_code == 0, r.output
    rows = read_point_rows(pdf_env.config)
    assert [(x["period"], x["value"]) for x in rows] == [
        ("1987", "11.1"), ("1988", "11.4"), ("1989", "10.7"), ("1990", "9.9"),
    ]  # fmt: skip
    assert [str(q.url) for q in pdf_env.seen] == [URL]


def test_fetch_keeps_the_points_where_there_is_no_pdftotext(pdf_env, monkeypatch):
    # Mac に pdftotext が無くても、クラウドが書いた数を消さない
    assert stats(pdf_env, "fetch").exit_code == 0
    before = (pdf_env.config / POINTS_FILE).read_bytes()
    monkeypatch.setattr("koten.stats.pdf.has_pdftotext", lambda: False)
    r = stats(pdf_env, "fetch")
    assert r.exit_code == 0, r.output
    assert "quit_1y：pdftotext が無いので飛ばす" in r.output
    assert (pdf_env.config / POINTS_FILE).read_bytes() == before


def test_fetch_refuses_a_page_that_is_not_a_pdf(pdf_env):
    pdf_env.served["body"] = b"<html>404</html>"
    r = stats(pdf_env, "fetch")
    assert r.exit_code == 1 and "quit_1y" in r.output and "HTML" in r.output
    assert read_point_rows(pdf_env.config) == []


def test_card_says_the_numbers_come_from_the_pdf(pdf_env):
    assert stats(pdf_env, "fetch").exit_code == 0
    row = pdf_row()
    draft = {**row, "themes": ["仕事"], "selector": SEL}
    drafts = {"stats": [], "findings": [], "leads": [], "series": [draft]}
    data = with_series_data(drafts, pdf_env.config)
    card = page_items(data)[0]
    assert card["selector_state"] == "same" and len(card["points"]) == 4
    assert card["link"] == f"{URL}#page=2"
    assert ["元の資料", "PDF の 2 ページの図「大学卒」。年ごとの列の、いちばん下の数"] in card[
        "source"
    ]


def test_points_csv_has_the_usual_columns(pdf_env):
    assert stats(pdf_env, "fetch").exit_code == 0
    assert set(read_point_rows(pdf_env.config)[0]) == set(POINTS_COLUMNS)
