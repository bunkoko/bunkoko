"""名言の台帳の照らし合わせ（sayings check）・確かめるページ・「はい」の記録。通信はしない。"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from typer.testing import CliRunner

import koten.cli as cli
from koten.cli import app
from koten.ingest.aozora import AozoraWork
from koten.plan.targets import read_targets
from koten.sayings import SayingsError, read_sayings, saying_sha, write_sayings
from koten.sayings_check import check_sources
from koten.sayings_page import accept_answers, jump_url, sayings_page
from tests.s_fixture import config_copy, settings_in
from tests.test_sayings import BODY, quoted, saying

RUN = CliRunner()
SOSEKI = {
    "person_id": "000148",
    "name": "夏目漱石",
    "role": "author",
    "death_date": "1916-12-09",
    "copyright": "なし",
}


def work(**kw) -> AozoraWork:
    base = {
        "work_id": "000776",
        "title": "草枕",
        "subtitle": "",
        "ndc": "NDC 913",
        "kana_type": "新字新仮名",
        "work_copyright": "なし",
        "card_url": "https://www.aozora.gr.jp/cards/000148/card776.html",
        "text_url": "https://www.aozora.gr.jp/cards/000148/files/776_ruby_6020.zip",
        "base_book": "夏目漱石全集3、ちくま文庫、筑摩書房、1987（昭和62）年12月1日",
        "first_pub": "「新小説」1906（明治39）年9月",
        "persons": [SOSEKI],
    }
    return AozoraWork(**{**base, **kw})


def check(row, w=None, body=BODY) -> list[str]:
    return check_sources([row], {w.work_id: w} if w else {}, lambda _: body)


def test_a_row_that_matches_the_book_has_no_problem():
    assert check(saying(), work()) == []
    assert check(quoted()) == []  # 最近の人の言葉は、本文と照らさない（オーナーが見比べる）


@pytest.mark.parametrize(
    ("row", "w", "body", "message"),
    [
        ({}, None, BODY, "一覧に無い作品"),
        ({"text_ja": "とかくこの世は住みにくい。"}, {}, BODY, "一字ずつは見つからない"),
        ({}, {"title": "坊っちゃん"}, BODY, "作品の題が違う"),
        ({"person_id": "aozora:person:000879"}, {}, BODY, "人の番号"),
        ({}, {"first_pub": "1907（明治40）年"}, BODY, "初出が違う"),
        ({"base_book": "漱石全集"}, {}, BODY, "底本が違う"),
        ({"author_ja": "森鴎外"}, {}, BODY, "書いた人が違う"),
        ({"translator_ja": "訳した人"}, {}, BODY, "訳した人が違う"),
        ({"license": "CC0"}, {}, BODY, "権利の判定が違う"),
        ({}, {}, None, "本文のファイルが"),
    ],
)
def test_a_row_that_differs_from_the_list_or_the_book_is_named(row, w, body, message):
    found = check(saying(**row), None if w is None else work(**w), body)
    assert any(message in x and x.startswith("MG-soseki-1：") for x in found), found


def test_a_first_printing_the_list_does_not_have_is_not_a_difference():
    """一覧に初出が書いていない作品（漱石の講演「現代日本の開化」など）は、比べられない。"""
    assert check(saying(), work(first_pub="")) == []
    assert any("初出が違う（一覧は「" in x for x in check(saying(first_pub=""), work()))


def test_the_list_writes_foreign_names_the_other_way_round():
    """一覧は、外国の人の姓と名が逆で、「龍」が「竜」。台帳はふつうの書き方でよい。"""
    for listed, mine in (("カフカフランツ", "フランツ・カフカ"), ("坂本竜馬", "坂本龍馬")):
        w = work(persons=[{**SOSEKI, "name": listed}])
        assert check(saying(author_ja=mine), w) == []


def test_a_protected_translation_is_never_read():
    translator = {**SOSEKI, "role": "translator", "death_date": "1990-01-01", "name": "訳した人"}

    def never(_):
        raise AssertionError("保護中の本文を読んだ")

    found = check_sources([saying()], {"000776": work(persons=[SOSEKI, translator])}, never)
    assert any("権利の判定が違う" in x for x in found)
    assert any("本文は使えない" in x for x in found)


def test_page_shows_the_words_and_the_worry_and_escapes():
    row = saying(note="調べ。例：言葉のあとは</script>こう続ける。")
    html = sayings_page([row], {"work_overload": "仕事の量が多すぎて、毎日やり切れない"})
    assert "とかくに人の世は住みにくい。" in html and "仕事の量が多すぎて、毎日やり切れない" in html
    assert "こう続ける。" in html and "調べ。" not in html
    assert html.count("</script>") == 1  # 差し込んだ文で <script> が閉じない
    assert saying_sha(row) in html
    assert 'memo.addEventListener("input"' in html  # 書き込みは、押し終える前でも残る


def test_recent_words_open_the_official_page_at_the_sentence():
    row = quoted()
    # 引用符と「'」の無い、いちばん長く続いた語で指す（「'」はページによって字が違う）
    assert jump_url(row.source_url, row.original) == (
        "https://example.org/speech#:~:text=see%20the%20whole%20road%20in%20the%20morning%3B%20you"
        "%20only%20see%20it%20in%20the%20evening."
    )
    assert jump_url("https://example.org/a", "a well-known road by the sea").endswith(
        "well%2Dknown%20road%20by%20the%20sea"
    )
    assert jump_url("https://example.org/a", "Don't stop.") == "https://example.org/a"
    html = sayings_page([saying(), row], {})
    assert row.original in html and "see%20the%20whole%20road" in html


def test_recent_words_need_the_mark_of_having_compared():
    row = quoted()
    a = {"k": row.saying_id, "sha": saying_sha(row), "v": "ok"}
    rows, yes, notes = accept_answers([row], [a], day="2026-12-29")
    assert (rows, yes) == ([row], []) and "見比べた印が無い" in notes[0]
    rows, yes, notes = accept_answers([row], [{**a, "read": True}], day="2026-12-29")
    assert rows[0].owner_ok() and yes == [row.saying_id] and notes == []


def test_answers_mark_only_the_rows_said_yes_and_unchanged():
    a, b, c = (saying(i, text_ja=f"{i}番目の言葉は、こう続いていた。") for i in (1, 2, 3))
    old = saying_sha(replace(c, text_ja="前の言葉である。"))
    answers = {
        "MG-soseki-1": {"data": {"k": "MG-soseki-1", "sha": saying_sha(a), "v": "ok"}},
        "MG-soseki-2": {"k": "MG-soseki-2", "sha": saying_sha(b), "v": "ng", "note": "むずかしい"},
        "MG-soseki-3": {"k": "MG-soseki-3", "sha": old, "v": "ok"},
    }
    rows, yes, notes = accept_answers([a, b, c], answers, day="2026-12-28")
    assert yes == ["MG-soseki-1"] and [r.owner_ok() for r in rows] == [True, False, False]
    assert notes == [
        "MG-soseki-2：使わない　むずかしい",
        "MG-soseki-3：答えたあとで直した行なので、もう一度確かめる",
    ]
    with pytest.raises(SayingsError, match="無い行の答え"):
        accept_answers([a], [{"k": "MG-x", "sha": "", "v": "ok"}], day="2026-12-28")


@pytest.fixture
def config(tmp_path, settings_file):
    """写しの config と、それを使う引数。名言の行は 1 つ（出す悩みは本物の的の鍵）。"""
    conf = config_copy(tmp_path)
    ids = [t.target_id for t in read_targets(conf).targets]
    write_sayings(conf, [saying(targets=tuple(ids[:1]), themes=())])
    return conf, ids, ["--settings", str(settings_in(conf, settings_file))]


def test_commands_list_page_and_accept(config, tmp_path):
    conf, ids, st = config
    r = RUN.invoke(app, ["sayings", "list", *st])
    assert r.exit_code == 0 and f"△ MG-soseki-1［{ids[0]}］とかくに人の世は" in r.output, r.output
    r = RUN.invoke(app, ["sayings", "page", "--out", str(tmp_path / "page"), *st])
    assert r.exit_code == 0 and (tmp_path / "page" / "index.html").exists(), r.output
    assert RUN.invoke(app, ["sayings", "accept", *st]).exit_code == 2  # どちらも渡していない
    row = read_sayings(conf, target_ids=ids)[0]
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps([{"k": row.saying_id, "sha": saying_sha(row), "v": "ok"}]))
    r = RUN.invoke(app, ["sayings", "accept", "--from", str(answers), *st])
    assert r.exit_code == 0 and "1 個の言葉に" in r.output, r.output
    assert read_sayings(conf, target_ids=ids)[0].owner_ok()
    assert "○ MG-soseki-1" in RUN.invoke(app, ["sayings", "list", *st]).output
    r = RUN.invoke(app, ["sayings", "accept", "--id", "MG-none", *st])
    assert r.exit_code == 2 and "台帳に無い" in r.output


def test_commands_stop_on_a_broken_ledger_and_say_so_when_empty(config):
    conf, _, st = config
    write_sayings(conf, [])
    r = RUN.invoke(app, ["sayings", "list", *st])
    assert r.exit_code == 0 and "まだありません" in r.output
    write_sayings(conf, [saying(license="")])
    r = RUN.invoke(app, ["sayings", "list", *st])
    assert r.exit_code == 2 and "R1" in r.output


def test_check_command_reports_problems_and_success(config, monkeypatch, tmp_path):
    _, _, st = config

    class Fetched:
        raw_dir = tmp_path

        def fetch(self, url, rel, **kw):
            path = tmp_path / "list.zip"
            path.write_bytes(b"")
            return path, False

    monkeypatch.setattr(cli, "_make_fetcher", lambda s, raw_dir: Fetched())
    monkeypatch.setattr("koten.ingest.aozora.read_work_list", lambda b: {"000776": work()})
    monkeypatch.setattr("koten.sayings_check.work_text", lambda w, f, base: BODY)
    r = RUN.invoke(app, ["sayings", "check", *st])
    assert r.exit_code == 0 and "1 個の言葉が、どれも本文と一字ずつ合い" in r.output, r.output
    monkeypatch.setattr("koten.sayings_check.work_text", lambda w, f, base: "別の本文")
    r = RUN.invoke(app, ["sayings", "check", *st])
    assert r.exit_code == 1 and "一字ずつは見つからない" in r.output
