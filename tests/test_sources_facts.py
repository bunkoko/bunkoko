"""AI が確かめた背景の事実と、確かめのページの「事実」のカード（koten.sources.fact_cards）。"""

from __future__ import annotations

import csv
import json
import shutil
import time
from types import SimpleNamespace

import pytest

from koten.config import DEFAULT_CONFIG_DIR
from koten.db import AI_CHECKER, HUMAN_CHECKER
from koten.facts.model import Fact
from koten.facts.store import FACT_COLUMNS, SOURCE_COLUMNS, ai_checked, read_curated
from koten.sources.check import (
    SourcesError,
    build_page,
    collect_drafts,
    fact_key,
    merge_checks,
    normalize_drafts,
    page_items,
    todo_drafts,
)
from koten.sources.fact_cards import fact_items, fact_todo_rows

HEADER_FACTS = ",".join(FACT_COLUMNS) + "\n"
HEADER_SRC = ",".join(SOURCE_COLUMNS) + "\n"

BOOK = {
    "kind": "book",
    "role": "confirm",
    "title": "架空の伝記",
    "url": "",
    "locator": "架空書房、12ページ",
    "excerpt": "",
    "license": "事実のみ（文は自前）",
    "credit": "",
}
FACT = {
    "fact_id": "F-dazai-born",
    "subject_type": "person",
    "subject_id": "aozora:person:000035",
    "scope": "person",
    "kind": "life_event",
    "text_ja": "太宰治は、1909年に青森県で生まれました。",
    "slots": {"person": "太宰治", "year": "1909", "place": "青森県"},
    "date": "1909",
    "sensitive": "none",
    "interest": 2,
    "links": [],
    "sources": [BOOK],
    "check_note": "年は本の12ページで見た",
}


def _drafts(*facts):
    """read_drafts が返す形（部分は全部ある）。"""
    empty = {p: [] for p in ("stats", "findings", "leads", "series", "senjin", "short")}
    return {"made": "2026-12-10", **empty, "facts": list(facts or [FACT])}


def _at(day="2026-12-11"):
    return int(time.mktime(time.strptime(day + " 12:00", "%Y-%m-%d %H:%M")) * 1000)


def _rows(config_dir, name):
    with (config_dir / name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def config_dir(tmp_path):
    d = tmp_path / "config"
    d.mkdir()
    shutil.copy(DEFAULT_CONFIG_DIR / "blocked_keywords.yaml", d / "blocked_keywords.yaml")
    (d / "facts.csv").write_text(HEADER_FACTS, "utf-8")
    (d / "fact_sources.csv").write_text(HEADER_SRC, "utf-8")
    return d


def _write_human_row(config_dir, **over):
    """台帳に、オーナーが確かめた行（F-dazai-born）を1つ書く。"""
    row = {
        **{c: "" for c in FACT_COLUMNS},
        **{k: v for k, v in FACT.items() if k in FACT_COLUMNS},
        "slots": json.dumps(FACT["slots"], ensure_ascii=False),
        "links": "[]",
        "checked_by": HUMAN_CHECKER,
        "checked_at": "2026-12-01",
        **over,
    }
    src = {"fact_id": "F-dazai-born", "seq": 1, **BOOK}
    with (config_dir / "facts.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FACT_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerow(row)
    with (config_dir / "fact_sources.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SOURCE_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerow(src)


def test_ai_fact_merge_writes_ai_rows(config_dir):
    res = merge_checks(_drafts(), {}, config_dir, accept_rest=True)
    facts, sources = read_curated(config_dir, None)
    assert res.facts_ai == ["F-dazai-born"] and res.facts_added == []
    assert facts[0].checked_by == AI_CHECKER and facts[0].checked_at == "2026-12-10"
    assert ai_checked(facts[0])
    assert [(s.fact_id, s.seq, s.locator) for s in sources] == [
        ("F-dazai-born", 1, "架空書房、12ページ")
    ]


def test_without_accept_rest_nothing_is_written_for_unpressed_facts(config_dir):
    res = merge_checks(_drafts(), {}, config_dir)
    assert res.facts_ai == [] and res.unchecked == 1
    assert (config_dir / "facts.csv").read_text("utf-8") == HEADER_FACTS


def test_owner_ok_needs_read_tick_and_writes_owner(config_dir):
    key = fact_key(FACT)
    res = merge_checks(_drafts(), {key: {"v": "ok", "at": _at(), "read": False}}, config_dir)
    assert res.facts_added == [] and (config_dir / "facts.csv").read_text("utf-8") == HEADER_FACTS
    assert any("F-dazai-born" in s and "資料を開いて確かめた印が要る" in s for s in res.skipped)

    res = merge_checks(
        _drafts(), {key: {"v": "ok", "at": _at("2026-12-11"), "read": True}}, config_dir
    )
    assert res.facts_added == ["F-dazai-born"] and res.facts_ai == []
    (row,) = _rows(config_dir, "facts.csv")
    assert row["checked_by"] == HUMAN_CHECKER and row["checked_at"] == "2026-12-11"
    facts, _ = read_curated(config_dir, None)
    assert not ai_checked(facts[0])


def test_owner_ok_turns_an_ai_row_into_an_owner_row(config_dir):
    merge_checks(_drafts(), {}, config_dir, accept_rest=True)
    todo = {"episode_id": "E1", "facts": ["F-dazai-born"]}
    drafts = todo_drafts(_drafts(), todo, config_dir)
    (d,) = drafts["facts"]
    res = merge_checks(drafts, {fact_key(d): {"v": "ok", "at": _at(), "read": True}}, config_dir)
    assert res.facts_added == ["F-dazai-born"]
    (row,) = _rows(config_dir, "facts.csv")
    assert row["checked_by"] == HUMAN_CHECKER
    assert len(_rows(config_dir, "fact_sources.csv")) == 1


def test_owner_ng_removes_the_fact_and_sources(config_dir):
    merge_checks(_drafts(), {}, config_dir, accept_rest=True)
    key = fact_key(FACT)
    res = merge_checks(_drafts(), {key: {"v": "ng", "at": _at()}}, config_dir)
    assert res.facts_removed == ["F-dazai-born"] and res.rejected == []
    assert _rows(config_dir, "facts.csv") == [] and _rows(config_dir, "fact_sources.csv") == []
    # 台帳に無い事実の「違う」は rejected
    res = merge_checks(_drafts(), {key: {"v": "ng", "at": _at()}}, config_dir)
    assert res.rejected == ["F-dazai-born"] and res.facts_removed == []


@pytest.mark.parametrize(
    "url",
    [
        "https://ja.wikipedia.org/wiki/x",
        "https://kotobank.jp/word/x",
        "https://www.wikiwand.com/ja/x",
        "https://www.weblio.jp/content/x",
    ],
)
def test_ai_fact_from_wikipedia_or_kotobank_is_refused(config_dir, url):
    src = {**BOOK, "kind": "web", "url": url, "license": "CC BY-SA 4.0", "credit": "x"}
    with pytest.raises(SourcesError, match="使えない"):
        merge_checks(_drafts({**FACT, "sources": [src]}), {}, config_dir, accept_rest=True)
    assert (config_dir / "facts.csv").read_text("utf-8") == HEADER_FACTS
    assert (config_dir / "fact_sources.csv").read_text("utf-8") == HEADER_SRC


def test_read_curated_refuses_banned_hosts_only_for_ai_rows(tmp_path):
    from koten.facts.store import FactsError

    # 人の行の確かめた出典に kotobank を使っても、AI の行の決まりとは別（kind web なら通る）
    src = {**BOOK, "kind": "web", "url": "https://kotobank.jp/word/x", "license": "事実のみ"}
    for by, ok in ((HUMAN_CHECKER, True), (AI_CHECKER, False)):
        d = tmp_path / by[:2]
        d.mkdir()
        (d / "facts.csv").write_text(HEADER_FACTS, "utf-8")
        (d / "fact_sources.csv").write_text(HEADER_SRC, "utf-8")
        _write_human_row(d, checked_by=by)
        with (d / "fact_sources.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=SOURCE_COLUMNS, lineterminator="\n")
            w.writeheader()
            w.writerow({"fact_id": "F-dazai-born", "seq": 1, **src})
        if ok:
            read_curated(d, None)
        else:
            with pytest.raises(FactsError, match="kotobank.jp は使えない"):
                read_curated(d, None)


def test_ai_fact_excerpt_only_from_pd_or_government(config_dir):
    text = "太宰治 1909年6月19日 青森県北津軽郡金木村に生まれる"
    # 本の文は写せない
    bad = {**BOOK, "excerpt": text}
    with pytest.raises(SourcesError, match="資料の文は写さない"):
        merge_checks(_drafts({**FACT, "sources": [bad]}), {}, config_dir, accept_rest=True)
    # 青空文庫の図書カードと、政府標準利用規約の資料は写してよい
    card = {**BOOK, "kind": "aozora_card", "url": "https://www.aozora.gr.jp/x", "excerpt": text,
            "license": "CC BY 4.0", "credit": "青空文庫"}  # fmt: skip
    gov = {**BOOK, "kind": "web", "url": "https://www.e-stat.go.jp/x", "excerpt": text,
           "license": "政府標準利用規約（第2.0版）", "credit": "政府"}  # fmt: skip
    for src in (card, gov):
        merge_checks(_drafts({**FACT, "sources": [src]}), {}, config_dir, accept_rest=True)
        (s,) = _rows(config_dir, "fact_sources.csv")
        assert s["excerpt"] == text


def test_owner_row_not_overwritten_by_ai(config_dir):
    _write_human_row(config_dir)
    before = (config_dir / "facts.csv").read_text("utf-8")
    changed = {**FACT, "text_ja": "太宰治は、1909年に青森県で生まれた作家です。"}
    res = merge_checks(_drafts(changed), {}, config_dir, accept_rest=True)
    assert res.facts_ai == []
    assert (config_dir / "facts.csv").read_text("utf-8") == before
    # checked_by が AI でない行は、どれも人の行として守る
    _write_human_row(config_dir, checked_by="テスト")
    res = merge_checks(_drafts(changed), {}, config_dir, accept_rest=True)
    assert res.facts_ai == []


def test_ai_row_is_replaced_by_a_newer_ai_draft(config_dir):
    merge_checks(_drafts(), {}, config_dir, accept_rest=True)
    changed = {**FACT, "text_ja": "太宰治は、1909年に青森県で生まれた作家です。"}
    res = merge_checks(_drafts(changed), {}, config_dir, accept_rest=True)
    assert res.facts_ai == ["F-dazai-born"]
    (row,) = _rows(config_dir, "facts.csv")
    assert row["text_ja"] == changed["text_ja"] and len(_rows(config_dir, "fact_sources.csv")) == 1


def test_a_problem_writes_nothing_at_all(config_dir):
    ok = {**FACT, "fact_id": "F-ok"}
    bad = {
        **FACT,
        "fact_id": "F-bad",
        "text_ja": "太宰治は、1909年に青森県で生まれました",
        "sources": [BOOK],
    }
    with pytest.raises(SourcesError, match="facts.csv に問題が出るので書きません"):
        merge_checks(_drafts(ok, bad), {}, config_dir, accept_rest=True)
    assert (config_dir / "facts.csv").read_text("utf-8") == HEADER_FACTS
    assert (config_dir / "fact_sources.csv").read_text("utf-8") == HEADER_SRC


def test_blocked_keyword_in_an_ai_fact_is_refused(config_dir):
    from koten.worries.master import load_blocked_keywords

    word = next(iter(load_blocked_keywords(DEFAULT_CONFIG_DIR).values()))[0]
    text = f"太宰治は、1909年に青森県で{word}について書きました。"
    with pytest.raises(SourcesError, match="除外カテゴリ"):
        merge_checks(_drafts({**FACT, "text_ja": text}), {}, config_dir, accept_rest=True)


def test_fact_card_has_links_and_place_not_copied_text(config_dir):
    book = {**BOOK, "excerpt": "本の文はカードに出さない"}
    web = {**BOOK, "kind": "web", "url": "https://www.city.example.jp/x", "locator": "生誕の項",
           "title": "市の資料", "license": "事実のみ"}  # fmt: skip
    gov = {**BOOK, "kind": "web", "url": "https://www.e-stat.go.jp/x", "title": "政府の資料",
           "excerpt": "政府の文", "license": "政府標準利用規約（第2.0版）"}  # fmt: skip
    (item,) = fact_items([{**FACT, "sources": [book, web, gov]}])
    assert item["kind"] == "fact" and item["id"] == "F-dazai-born"
    assert item["k"] == fact_key(FACT) and item["check_note"] == FACT["check_note"]
    assert item["text"] == FACT["text_ja"] and item["subject"]
    assert [s["title"] for s in item["sources"]] == ["架空の伝記", "市の資料", "政府の資料"]
    assert item["sources"][1]["url"] == "https://www.city.example.jp/x"
    assert item["sources"][1]["locator"] == "生誕の項"
    # 写してよいのは政府の資料だけ
    assert [s["excerpt"] for s in item["sources"]] == ["", "", "政府の文"]
    # ページに載る（page_items の経路）
    assert [x["kind"] for x in page_items(_drafts())] == ["fact"]
    assert "F-dazai-born" in build_page(_drafts())


def test_fact_key_changes_with_the_text():
    assert fact_key(FACT) != fact_key({**FACT, "text_ja": "別の文です。"})
    assert fact_key(FACT) == fact_key({**FACT, "check_note": "メモを変えても同じ"})
    assert fact_key(FACT).startswith("fact-")


def test_drafts_part_is_read_normalized_and_collected(tmp_path):
    p = tmp_path / "2026-12-10-source-drafts.json"
    p.write_text(
        json.dumps({"made": "2026-12-10", "facts": [{**FACT, "fact_id": " F-x "}]}), "utf-8"
    )
    out = collect_drafts([p])
    assert [d["fact_id"] for d in out["facts"]] == ["F-x"]
    assert normalize_drafts({"facts": [{"fact_id": " F-y "}]})["facts"][0]["fact_id"] == "F-y"
    # facts の無い下書きでも読める
    q = tmp_path / "2026-12-11-source-drafts.json"
    q.write_text(json.dumps({"made": "2026-12-11"}), "utf-8")
    assert collect_drafts([q])["facts"] == []


def test_fact_todo_rows_come_from_the_ledger(config_dir):
    merge_checks(_drafts(), {}, config_dir, accept_rest=True)
    (row,) = fact_todo_rows(["F-dazai-born"], config_dir)
    assert row["text_ja"] == FACT["text_ja"] and row["slots"] == FACT["slots"]
    assert row["sources"][0]["locator"] == "架空書房、12ページ"
    with pytest.raises(SourcesError, match="台帳に無い事実があります（F-none）：git pull"):
        fact_todo_rows(["F-none"], config_dir)
    # todo_drafts を通っても同じ（下書きに無くても台帳から出る）
    out = todo_drafts(_drafts(), {"episode_id": "E1", "facts": ["F-dazai-born"]}, config_dir)
    assert [d["fact_id"] for d in out["facts"]] == ["F-dazai-born"]


def test_unchecked_parts_lists_ai_facts_used():
    from koten.media.produce import unchecked_parts

    script = {
        "chapters": [
            {
                "chapter_id": "ch1",
                "segments": [
                    {"seg_id": "a", "kind": "narration", "text": "", "facts": ["F-ai", "F-human"]},
                    {"seg_id": "b", "kind": "narration", "text": "", "facts": ["A-auto-1"]},
                ],
                "screen": [{"text": "{{fact:F-ai-screen.year}}"}],
            }
        ]
    }

    def fact(fid, by):
        return Fact(fid, "person", "p", "person", "life_event", "文。", {"year": "1"},
                    checked_by=by)  # fmt: skip

    data = SimpleNamespace(
        stats={},
        findings={},
        facts={
            "F-ai": fact("F-ai", AI_CHECKER),
            "F-human": fact("F-human", HUMAN_CHECKER),
            "A-auto-1": Fact(
                "A-auto-1",
                "person",
                "p",
                "person",
                "lifespan",
                "文。",
                {},
                origin="auto",
                status="auto",
            ),  # fmt: skip
            "F-ai-screen": fact("F-ai-screen", AI_CHECKER),
        },
    )
    resolver = SimpleNamespace(numbers={})
    parts = unchecked_parts(SimpleNamespace(script=script, data=data, resolver=resolver))
    assert parts["facts"] == ["F-ai", "F-ai-screen"]
