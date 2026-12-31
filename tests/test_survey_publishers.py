"""民間の調査は、商用で使えると確かめた発行元だけ（2026-12-22 オーナー）。"""

import csv
import shutil

import pytest

from koten.config import DEFAULT_CONFIG_DIR
from koten.db import AI_CHECKER, DELEGATED_CHECKER, STATS_COLUMNS, StatsError, connect, load_stats
from koten.media.prepare import _data_lines
from koten.publish_kit.kit import build_description
from koten.script.placeholders import Resolver
from koten.sources.check import EVIDENCE_SKIP, LEAD_SKIP, merge_checks, page_items, stat_key
from koten.sources.locate import link_private
from koten.survey_publishers import (
    PUBLISHERS_FILE,
    PublisherError,
    cite,
    load_publishers,
    office,
    publisher_problems,
)
from tests.test_publish_kit import CHAPTERS, _kit, _manifest

WORKS = "https://www.works-i.com/surveys/item/260604_teikan2025.pdf"
PEW = (
    "https://www.pewresearch.org/global/2021/11/18/"
    "what-makes-life-meaningful-views-from-17-advanced-economies/"
)
ROW = {
    "stat_id": "works_growth",
    "theme": "学び・成長",
    "label": "仕事を通じて成長していると答えた人の割合",
    "value": "30.1",
    "unit": "%",
    "survey": "リクルートワークス研究所「全国就業実態パネル調査」",
    "year": "2025",
    "url": WORKS,
    "publisher": "リクルートワークス研究所",
    "where": "3ページ",
}


@pytest.fixture
def conf(tmp_path):
    d = tmp_path / "config"
    d.mkdir()
    for name in ("themes.yaml", "blocked_keywords.yaml", PUBLISHERS_FILE):
        shutil.copy(DEFAULT_CONFIG_DIR / name, d / name)
    with (d / "stats.csv").open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerow([*STATS_COLUMNS, "where", "note"])
    return d


def _drafts(**over):
    return {"made": "2026-12-22", "stats": [{**ROW, **over}], "findings": [], "leads": []}


def _rows(conf):
    with (conf / "stats.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_real_ledger_uses_only_public_or_permitted_publishers():
    pubs = load_publishers(DEFAULT_CONFIG_DIR)
    assert pubs is not None and pubs.items
    with (DEFAULT_CONFIG_DIR / "stats.csv").open(encoding="utf-8", newline="") as f:
        assert publisher_problems(list(csv.DictReader(f)), pubs) == []


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({}, ""),
        ({"url": "https://www.mhlw.go.jp/a.pdf", "survey": "労働安全衛生調査"}, ""),
        ({"url": "https://unknown.example.jp/a"}, "発行元の一覧"),
        ({"url": "https://www.works-i.com.example.jp/a"}, "発行元の一覧"),
        ({"url": "https://notgo.jp/a"}, "発行元の一覧"),
        ({"url": "https://career-research.mynavi.jp/a", "survey": "マイナビ"}, "商用で使えない"),
        ({"url": "https://www.dlri.co.jp/a"}, "分からない"),
        ({"survey": "全国就業実態パネル調査"}, "発行元（リクルートワークス研究所）を入れる"),
        ({"url": PEW, "survey": "Pew Research Center の調査"}, ""),
        ({"url": "https://www.pewresearch.org/x/", "survey": "Pew Research Center"}, "cites"),
    ],
)
def test_who_may_be_quoted(over, why):
    got = load_publishers(DEFAULT_CONFIG_DIR).refusal({**ROW, **over})
    assert (why in got) if why else got == ""


def test_a_publisher_that_refuses_ai_is_read_by_people_only(conf):
    path = conf / PUBLISHERS_FILE
    path.write_text(path.read_text("utf-8").replace("reader: claude", "reader: owner"), "utf-8")
    pubs = load_publishers(conf)
    assert pubs.refusal(ROW) == ""  # 人が読んで書いた行は使える
    assert "人だけが読む" in pubs.refusal(ROW, by_claude=True)
    res = merge_checks(_drafts(), {}, conf, accept_rest=True)
    assert "人だけが読む" in res.skipped[0] and _rows(conf) == []


def test_permission_needs_the_terms_that_were_read(conf):
    (conf / PUBLISHERS_FILE).write_text(
        "official: [go.jp]\npublishers:\n  - {name: 甲社, hosts: [a.example], use: ok}\n", "utf-8"
    )
    with pytest.raises(PublisherError, match="terms_url"):
        load_publishers(conf)


def test_claude_draft_enters_as_an_ai_row_and_only_the_owner_confirms(conf):
    res = merge_checks(_drafts(), {}, conf, accept_rest=True)
    assert res.stats_ai == ["works_growth"] and _rows(conf)[0]["checked_by"] == AI_CHECKER
    tap = {stat_key(ROW): {"v": "ok", "at": 1797900000000}}
    res = merge_checks(_drafts(), tap, conf, checker=DELEGATED_CHECKER)
    assert res.skipped == [f"works_growth：{LEAD_SKIP}"]
    assert _rows(conf)[0]["checked_by"] == AI_CHECKER
    merge_checks(_drafts(), tap, conf)
    assert _rows(conf)[0]["checked_by"] == "オーナー"


def test_unlisted_publishers_and_copied_text_stay_out(conf):
    for over, why in (
        ({"url": "https://unknown.example.jp/a"}, "発行元の一覧"),
        ({"evidence": "報告書の文"}, EVIDENCE_SKIP),
    ):
        d = _drafts(**over)
        for checks in ({}, {stat_key(d["stats"][0]): {"v": "ok", "at": 1797900000000}}):
            res = merge_checks(d, checks, conf, accept_rest=True)
            assert why in res.skipped[0] and _rows(conf) == []


def test_db_init_stops_on_an_unlisted_publisher(conf, tmp_path):
    conn = connect(tmp_path / "k.sqlite")
    merge_checks(_drafts(), {}, conf, accept_rest=True)
    assert load_stats(conn, conf / "stats.csv") == 1
    text = (conf / "stats.csv").read_text("utf-8")
    (conf / "stats.csv").write_text(text.replace("www.works-i.com", "x.example.jp"), "utf-8")
    with pytest.raises(StatsError, match="発行元の一覧"):
        load_stats(conn, conf / "stats.csv")


def test_card_shows_the_terms_but_no_picture_or_text(conf):
    d = {**ROW, "img": "img/a.jpg", "zoom": "img/b.jpg", "evidence": "報告書の文"}
    (item,) = page_items({**_drafts(), "stats": [d]}, config_dir=conf)
    assert item["img"] == item["zoom"] == item["evidence"] == ""
    assert item["private"]["publisher"] == "リクルートワークス研究所" and item["private"]["terms"]
    public = {**ROW, "url": "https://www.mhlw.go.jp/a.pdf", "img": "img/a.jpg"}
    (item,) = page_items({**_drafts(), "stats": [public]}, config_dir=conf)
    assert item["private"] is None and item["img"] == "img/a.jpg"


def test_locate_only_links_to_a_private_report():
    d = {**ROW, "page_hint": 3, "img": "img/old.jpg"}
    link_private(d)
    assert d["jump"] == f"{WORKS}#page=3" and d["page"] == 3 and "img" not in d


def test_description_says_private_and_follows_the_citation_form():
    pubs = load_publishers(DEFAULT_CONFIG_DIR)
    pew = {**ROW, "stat_id": "pew", "url": PEW, "survey": "Pew Research Center の国際調査"}
    gov = {**ROW, "stat_id": "gov", "url": "https://www.mhlw.go.jp/a", "survey": "労働安全衛生調査"}
    resolver = Resolver({}, {"works_growth": ROW, "pew": pew, "gov": gov}, {})
    lines = _data_lines({"chapters": []}, resolver, ["works_growth", "pew", "gov"], pubs)
    assert lines[0] == (
        f"民間の調査：リクルートワークス研究所「全国就業実態パネル調査」（2025年）　{WORKS}"
    )
    assert "Washington, D.C. (November 18, 2021)" in lines[1]
    assert "has not reviewed or approved this translation" in lines[2]
    assert lines[3] == "労働安全衛生調査（厚生労働省、2025年）　https://www.mhlw.go.jp/a"
    text = build_description(_kit(data_sources=lines), _manifest(CHAPTERS))
    assert all(x in text for x in lines)


def test_official_surveys_name_the_office():
    """国の調査は、作った役所の名前を添える（画面だけで、どこの調査か分かるように）。"""
    mhlw = "https://www.mhlw.go.jp/toukei/x.pdf"
    assert cite("毎月勤労統計調査", mhlw) == "毎月勤労統計調査（厚生労働省）"
    assert cite("毎月勤労統計調査", mhlw, "2018") == "毎月勤労統計調査（厚生労働省、2018年）"
    assert cite("就労条件総合調査（令和7年）", mhlw) == "就労条件総合調査（厚生労働省、令和7年）"
    named = "職場のハラスメントに関する実態調査（令和5年度・厚生労働省委託事業）"
    assert cite(named, mhlw) == named  # もう名前が入っている
    sports = "https://www.mext.go.jp/sports/content/x.pdf"
    assert cite("世論調査", sports) == "世論調査（スポーツ庁）"
    assert cite("世論調査", "https://www.mext.go.jp/content/x.pdf") == "世論調査（文部科学省）"
    assert cite("甲研究所「調査」", WORKS, "2026") == "甲研究所「調査」（2026年）"  # 民間はそのまま
    # e-Stat は、どの役所の調査も載る。場所からは決まらないので、調査の名前で引く
    portal = "https://www.e-stat.go.jp/stat-search/files?stat_infid=000032224352"
    assert cite("社会生活基本調査", portal, "2021") == "社会生活基本調査（総務省、2021年）"
    assert cite("名前を知らない調査", portal) == "名前を知らない調査"
    row = {"value": "160.5", "unit": "時間", "year": "2025", "survey": "雇用動向調査", "url": mhlw}
    shown = Resolver({}, {"a": row}, {}).resolve("{{stat_src:a}}")
    assert shown == "雇用動向調査（厚生労働省）"


def test_every_official_row_of_the_ledger_names_an_office():
    """国の調査の行を足したら、役所の名前の表（OFFICES・PORTAL_OFFICES）も足す。"""
    pubs = load_publishers(DEFAULT_CONFIG_DIR)
    with (DEFAULT_CONFIG_DIR / "stats.csv").open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if pubs.is_official(r["url"])]
    assert not {(r["survey"], r["url"]) for r in rows if not office(r["url"], r["survey"])}


def test_line_research_is_credited_in_its_own_words():
    pubs = load_publishers(DEFAULT_CONFIG_DIR)
    url = "https://lineresearch-platform.blog.jp/archives/1.html"
    row = {**ROW, "url": url, "survey": "LINEリサーチ「生成AIの利用」"}
    lines = _data_lines({"chapters": []}, Resolver({}, {"a": row}, {}), ["a"], pubs)
    assert url in lines[0] and lines[1] == "出典：LINEリサーチ"


def test_mail_association_permits_only_the_2026_survey():
    pubs = load_publishers(DEFAULT_CONFIG_DIR)
    name = "一般社団法人日本ビジネスメール協会「ビジネスメール実態調査2026」"
    url = "https://businessmail.or.jp/research/2026-result/"
    assert pubs.refusal({"url": url, "survey": name}, by_claude=True) == ""
    # 2025年より前の調査は、協会が商用の引用を認めていない
    assert pubs.refusal({"url": url.replace("2026", "2025"), "survey": name})
    row = {**ROW, "url": url, "survey": name}
    lines = _data_lines({"chapters": []}, Resolver({}, {"a": row}, {}), ["a"], pubs)
    assert name in lines[0] and url in lines[0]  # 名前とリンクの両方が要る
