"""例え話の人物の台帳と選び方（koten.plan.persona。2026-12-20 オーナー 質問3「はい」）。"""

from __future__ import annotations

import copy

import pytest
import yaml

from koten.config import DEFAULT_CONFIG_DIR
from koten.plan.persona import (
    PERSONAS_FILE,
    RECENT_BLOCK,
    PersonaError,
    choose_persona,
    load_personas,
    persona_line,
)

LEDGER = load_personas(DEFAULT_CONFIG_DIR)
BY_ID = {p["id"]: p for p in LEDGER}


def write_ledger(tmp_path, rows):
    (tmp_path / PERSONAS_FILE).write_text(
        yaml.safe_dump({"personas": rows}, allow_unicode=True), "utf-8"
    )
    return tmp_path


def edited(**over):
    """台帳の写しの 1 行目（P01）を書き換えたもの。"""
    rows = copy.deepcopy(LEDGER)
    rows[0].update(over)
    return rows


def test_the_ledger_itself_loads():
    assert len(LEDGER) == 13
    assert [p["id"] for p in LEDGER] == [f"P{i:02d}" for i in range(1, 14)]
    assert all(p["name"] == "Aさん" for p in LEDGER)  # 2026-12-28 オーナー
    # 年代と仕事は、隣と続かない
    for a, b in zip(LEDGER, LEDGER[1:], strict=False):
        assert a["age"] != b["age"] and a["job"] != b["job"], (a["id"], b["id"])


@pytest.mark.parametrize(
    ("rows", "word"),
    [
        (edited(stage="入社3年目で、一人で暮らしている"), "数の言葉"),
        (edited(scenes=["朝の道", "夜の１２時のコンビニ"]), "数の言葉"),
        (edited(stage="働きはじめて数年で、一人で暮らしている"), "「数年」"),
        (edited(stage="何年も一人で暮らしている"), "「何年」"),
        (edited(job="倉庫で何人もの人を束ねる係"), "「何人」"),
        (edited(id="P02"), "id が重なっている"),
        (edited(name="森さん"), "ローマ字の大文字一文字＋さん"),
        (edited(name="A"), "ローマ字の大文字一文字＋さん"),
        (edited(job="病院の看護師"), "「看護師」"),
        (edited(job="市役所の窓口係"), "「役所」"),
        (edited(job="銀行の窓口係"), "「銀行」"),
        (edited(scenes=["夜のコンビニ"]), "scenes は 2〜4 個"),
        (edited(scenes="夜のコンビニ"), "scenes は 2〜4 個"),
        (edited(stage=""), "stage は空でない"),
        (edited(hobby="釣り"), "知らない鍵（hobby）"),
    ],
)
def test_bad_rows_are_refused(tmp_path, rows, word):
    with pytest.raises(PersonaError) as e:
        load_personas(write_ledger(tmp_path, rows))
    assert PERSONAS_FILE in str(e.value) and word in str(e.value)
    assert "\n" not in str(e.value)  # 何がだめかの 1 行


def test_missing_item_and_missing_file(tmp_path):
    rows = copy.deepcopy(LEDGER)
    del rows[0]["age"]
    with pytest.raises(PersonaError, match="P01：項目が無い（age）"):
        load_personas(write_ledger(tmp_path, rows))
    with pytest.raises(PersonaError, match="が無い"):
        load_personas(tmp_path / "none")


def test_id_may_have_digits_but_no_other_value():
    """id は鍵なので数字を持つ（P01）。ほかの値と場面は数字を持たない。"""
    assert all(any(c.isdigit() for c in p["id"]) for p in LEDGER)


def test_first_choice_is_p01():
    p = choose_persona(LEDGER, [])
    assert p == BY_ID["P01"] and p is not BY_ID["P01"]  # 台帳の行の写し
    assert choose_persona(LEDGER, [None, None])["id"] == "P01"  # 人物の無い企画だけ


def test_recent_five_are_left_out():
    recent = [BY_ID[i] for i in ("P01", "P02", "P03", "P04", "P05")]
    assert len(recent) == RECENT_BLOCK
    got = choose_persona(LEDGER, recent)
    assert got["id"] not in {p["id"] for p in recent}
    # 6 回より前に使った人は外さない（使ったのが古いものとして後ろに回るだけ）
    older = [BY_ID[i] for i in ("P02", "P03", "P04", "P05", "P07", "P01")]
    # 直前 P02（四十代）と同じ年代の P06 は後ろに回り、P01
    assert choose_persona(LEDGER[:6], older)["id"] == "P01"


def test_same_age_and_job_as_the_last_go_back():
    # 直前が P01（二十代・物流会社の事務員）なら、使ったことの無い二十代の P05 より先に P02
    assert choose_persona(LEDGER, [BY_ID["P01"]])["id"] == "P02"
    # 年代が違う人がいなければ、仕事が違う人を先に
    same_age = [p for p in LEDGER if p["age"] == "二十代"]  # P01・P05・P09
    twin = {**BY_ID["P09"], "id": "P99", "job": BY_ID["P01"]["job"]}
    assert choose_persona([*same_age, twin], [BY_ID["P01"]])["id"] == "P05"
    assert choose_persona([twin, *same_age], [BY_ID["P01"]])["id"] == "P05"


def test_never_used_come_before_old_ones_and_old_before_new():
    # 直前 P06（四十代）。直近 5 回の P06・P09〜P12 を外し、使ったことの無い P04・P05・P07・P08 を
    # 台帳の順で先に（使った P01〜P03 より前）→ P04
    recent = [BY_ID[i] for i in ("P06", "P09", "P10", "P11", "P12", "P01", "P02", "P03")]
    assert choose_persona(LEDGER, recent)["id"] == "P04"
    # どれも使ったことがあるなら、最後に使ったのが古い人（新しい順の後ろ）
    recent = [BY_ID[i] for i in ("P06", "P09", "P10", "P11", "P12", "P07", "P08", "P04")]
    used_all = recent + [BY_ID[i] for i in ("P05", "P03", "P01", "P02")]
    # P07・P08・P04・P05・P03・P01・P02 が候補。直前 P06（四十代）と年代が同じ P02 は後ろ。
    # 残りで最後に使ったのが古いのは P01
    assert choose_persona(LEDGER[:12], used_all)["id"] == "P01"


def test_after_all_of_them_one_is_returned_and_not_the_last():
    recent = []
    for _ in range(30):
        p = choose_persona(LEDGER, recent)
        if recent:
            assert p["id"] != recent[0]["id"]
            assert p["id"] not in {x["id"] for x in recent[:RECENT_BLOCK]}
        recent.insert(0, p)
    assert {p["id"] for p in recent} == set(BY_ID)  # みんな出る


def test_all_left_out_then_only_the_last_is_left_out():
    small = LEDGER[:3]
    recent = [small[1], small[0], small[2]]
    assert choose_persona(small, recent)["id"] != small[1]["id"]
    assert choose_persona(small[:1], [small[0]])["id"] == small[0]["id"]  # 1 人しかいない


def test_none_in_recent_is_fine():
    recent = [None, BY_ID["P01"], None, BY_ID["P02"]]
    p = choose_persona(LEDGER, recent)
    assert p["id"] not in {"P01", "P02"}
    assert p["age"] != BY_ID["P01"]["age"]  # 直前の人は、いちばん新しい人物（P01）


def test_persona_line_has_no_age():
    line = persona_line(BY_ID["P01"])
    assert line == (
        "Aさん（物流会社の事務員。働きはじめて間もなく、一人で暮らしている。"
        "暮らしの場面：自転車で通う朝の道・夜のコンビニ・休みの日のコインランドリー）"
    )
    assert all(p["age"] not in persona_line(p) for p in LEDGER)
    assert "二十代" not in line
