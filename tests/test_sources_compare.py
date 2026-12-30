"""民間の調査の数字を、資料とページごとに並べた見比べのページ（koten.sources.compare）。数と調査は試しの
もの。コマンドは tests/test_why_judge.py（koten why todo → koten sources compare）。"""

from __future__ import annotations

import re

import pytest

from koten.sources.check import SourcesError
from koten.sources.compare import build_compare, groups

REPORT = "https://example.com/report.pdf"
SURVEY = "甲研究所「働き方の調査」"


def item(k, value, where, *, url=REPORT, survey=SURVEY, private=True, year="2026", unit="%"):
    f = {"label": f"{k}と答えた人の割合", "value": value, "unit": unit, "year": year}
    return {
        "k": f"s-{k}",
        "kind": "stat",
        "f": {**f, "survey": survey},
        "url": url,
        "where": where,
        "private": {"care": ""} if private else None,
    }


ITEMS = [
    item("い", "40.5", "41ページの図「変化」の「上司層」の棒。人数は書いていない"),
    item("国", "50", "3ページの表の行", url="https://www.mhlw.go.jp/x.pdf", private=False),
    item("ろ", "27.8", "19ページの表「理由」の1位の行。答えたのは 459 人"),
    item("は", "28.2", "90ページ（PDFの91ページ目）の表の行", url="https://example.com/data.pdf"),
    item(
        "に",
        "5.91",
        "報告書（2026年公開）の41ページの図の2018年の棒",
        survey="前の調査",
        unit="時間",
    ),
    item("ほ", "61.0", "発表のページの「約6割」の節（Q1）", url="https://example.com/news/1/"),
]


def test_groups_by_document_then_page():
    """資料は出てきた順、ページは番号の順。役所の数は入れない。"""
    docs = groups(ITEMS)
    assert [d.url for d in docs] == [REPORT, "https://example.com/data.pdf", ITEMS[-1]["url"]]
    report = docs[0]
    assert report.title == SURVEY  # いちばん多い調査の名前
    assert [p.said for p in report.pages] == ["19 ページ", "41 ページ"]
    assert [[r.item["k"] for r in p.rows] for p in report.pages] == [["s-ろ"], ["s-い", "s-に"]]
    assert report.pages[0].link == f"{REPORT}#page=19"
    assert report.pages[0].rows[0].look == "表「理由」の1位の行"


def test_opens_the_pdf_page_and_plain_web_pages():
    """印刷と PDF で番号が違えば、PDF の番号で開く。番号の無い資料は、そのまま開く。"""
    _, data, news = groups(ITEMS)
    assert data.pages[0].said == "90 ページ（PDF の 91 ページ目）"
    assert data.pages[0].link.endswith("data.pdf#page=91")
    assert (news.pages[0].said, news.pages[0].link) == ("", "https://example.com/news/1/")
    assert news.pages[0].rows[0].look == "発表のページの「約6割」の節（Q1）"


def test_page_shows_every_number_and_escapes_text():
    html = build_compare([*ITEMS, item("<b>へ</b>", "9.6", "39ページの円グラフ")], "なぜ<i>か")
    keys = ["ろ", "&lt;b&gt;へ&lt;/b&gt;", "い", "に", "は", "ほ"]
    assert re.findall(r'data-k="([^"]+)"', html) == [f"s-{k}" for k in keys]
    assert "<b>へ</b>" not in html
    assert "40.5%" in html and "5.91時間" in html and "50%" not in html
    assert "前の調査" in html  # 資料の題とちがう調査の数は、調査の名前も出す
    assert "動画「なぜ&lt;i&gt;か」で使う" in html and "{{" not in html
    assert "<p>動画で使う" in build_compare(ITEMS)  # 題が分からないとき


def test_stops_when_there_is_nothing_to_compare():
    with pytest.raises(SourcesError, match="見比べる民間の調査の数字はありません"):
        build_compare([ITEMS[1]])
