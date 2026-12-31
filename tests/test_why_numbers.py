"""「なぜ」の回の声で読む数：式の計算と、丸めた言い方がもとの数と合うかの確かめ。"""

from __future__ import annotations

from fractions import Fraction

import pytest

from koten.why.numbers import (
    NumberError,
    assumptions,
    compute,
    exact_text,
    kanji_number,
    ledger_keys,
    read_numbers,
    say_problem,
)

STATS = {
    "hours@2018": {"value": "167.5"},
    "hours@2025": {"value": "160.5"},
    "people": {"value": "1,398"},
    "none": {"value": ""},
}
RAW = {
    "cut": {"calc": "[hours@2018] - [hours@2025]", "unit": "時間", "digits": 1, "say": "七時間"},
    "days": {"assume": 20, "unit": "日", "say": "二十日", "why": "ひと月に 20 日働くと置いた"},
    "cut_day": {"calc": "cut * 60 / days", "unit": "分", "say": "およそ二十分"},
    "cut_year": {"calc": "cut * 12", "unit": "時間", "say": "およそ八十時間"},
}


@pytest.mark.parametrize(
    ("text", "value"),
    [("二十", 20), ("八十", 80), ("百", 100), ("十五", 15), ("二百五十", 250), ("五万", 50000)]
    + [("七", 7), ("20", 20), ("6.9", Fraction("6.9"))],
)
def test_kanji_number(text, value):
    assert kanji_number(text) == value


def test_an_estimate_is_calculated_from_the_ledger_and_the_assumptions():
    numbers = read_numbers(RAW)
    assert compute("cut_day", numbers, STATS) == 21
    assert compute("cut_year", numbers, STATS) == 84
    assert ledger_keys("cut_day", numbers) == ["hours@2018", "hours@2025"]
    assert assumptions("cut_day", numbers) == ["days"]
    assert exact_text(numbers["cut"], compute("cut", numbers, STATS)) == "7.0時間"
    assert exact_text(numbers["cut_day"], compute("cut_day", numbers, STATS)) == "21分"
    assert compute("n", read_numbers({"n": {"calc": "[people] / 100"}}), STATS) == Fraction("13.98")


@pytest.mark.parametrize(
    ("calc", "why"),
    [
        ("[hours@2018] / 20", "20 は、置いた仮定"),
        ("[gone] * 60", "この回の統計にない"),
        ("[none] * 60", "1 つの数ではない"),
        ("[hours@2018] ** 60", "四則とかっこだけ"),
        ("[hours@2018] +", "式を読めない"),
        ("loop * 60", "ひと回り"),
        ("other * 60", "numbers に無い"),
        ("[hours@2018] / ([hours@2018] - [hours@2018])", "0 で割っている"),
    ],
)
def test_a_calculation_that_cannot_be_trusted_stops(calc, why):
    with pytest.raises(NumberError, match=why):
        compute("loop", read_numbers({"loop": {"calc": calc}}), STATS)


def test_broken_rows_are_reported_together():
    raw = {"A": {"calc": "1"}, "b": {"calc": "1", "assume": 2}, "c": {"assume": 2}, "d": {"x": 1}}
    with pytest.raises(NumberError) as e:
        read_numbers(raw)
    text = str(e.value)
    assert all(x in text for x in ("A：鍵は", "b：calc", "c：置いた仮定には why", "d：使えない欄"))


@pytest.mark.parametrize(
    ("say", "value", "unit"),
    [
        ("百人に七人ほど", "6.9", "%"),
        ("百人のうち十三人ほど", "12.9", "%"),
        ("五人のうち一人", "20.2", "%"),
        ("四人ほど", "4.2", "%"),
        ("四割", "40.5", "%"),
        ("四割あまり", "43.4", "%"),
        ("五人に一人ほど", "19.2", "%"),
        ("六割", "61.2", "%"),
        ("半分", "50", "%"),
        ("半分ほど", "0.532", ""),
        ("四分の一", "25.0", "%"),
        ("四分の一ほど", "0.27", ""),
        ("およそ三分の二", "68.5", "%"),
        ("三分の一近く", "31.0", "%"),
        ("三分の一あまり", "36.0", "%"),
        ("五分くらい", "5.28", "分"),
        ("およそ二十分", "21", "分"),
        ("二十分", "21", "分"),
        ("十日分", "10.5", "日"),
        ("七時間", "7.0", "時間"),
        ("三割近く", "28.2", "%"),
        ("五十歳近く", "49.5", "歳"),
        ("十七人ほど", "16.9", "人"),
        ("1.5倍ほど", "1.54", "倍"),
    ],
)
def test_spoken_words_that_match_the_number(say, value, unit):
    assert say_problem(say, Fraction(value), unit) == ""


@pytest.mark.parametrize(
    ("say", "value", "unit", "why"),
    [
        ("四割", "43.4", "%", "合わない"),
        ("四割あまり", "40.0", "%", "合わない"),
        ("五割近く", "50.1", "%", "合わない"),
        ("およそ三十分", "21", "分", "合わない"),
        ("二十時間", "21", "分", "単位"),
        ("四割", "7", "時間", "単位"),
        ("半分", "7", "時間", "単位"),
        ("四分の一", "5.4", "分", "単位"),
        ("四分の一", "28.0", "%", "合わない"),
        ("四分の一ほど", "31.0", "%", "合わない"),
        ("十五分の", "15", "分", "確かめられる言い方ではない"),
        ("五十歳近く", "50.5", "歳", "合わない"),
        ("五十歳近く", "49.5", "年", "単位"),
        ("たくさん", "7", "時間", "確かめられる言い方ではない"),
    ],
)
def test_spoken_words_that_do_not_match_the_number(say, value, unit, why):
    assert why in say_problem(say, Fraction(value), unit)


# --- 記号 {{num:}}・{{val:}} ---------------------------------------------------


def _resolver(raw=RAW, stats=STATS):
    from koten.script.placeholders import Resolver

    return Resolver({}, stats, {}, numbers=read_numbers(raw))


def test_symbols_give_the_spoken_words_and_the_exact_value():
    r = _resolver()
    text = "ひと月に{{num:cut}}。一日に{{num:cut_day}}。"
    assert r.resolve(text) == "ひと月に七時間。一日におよそ二十分。"
    assert r.resolve("{{val:cut}} × 60分 ÷ {{val:days}} ＝ {{val:cut_day}}") == (
        "7.0時間 × 60分 ÷ 20日 ＝ 21分"
    )


def test_symbols_stop_when_the_ledger_changed():
    from koten.script.placeholders import UnresolvedPlaceholder

    r = _resolver(stats={**STATS, "hours@2025": {"value": "150.0"}})
    assert r.resolve("{{val:cut}}") == "17.5時間"
    with pytest.raises(UnresolvedPlaceholder, match="合わない"):
        r.resolve("{{num:cut}}")
    with pytest.raises(UnresolvedPlaceholder, match="numbers に無い"):
        r.resolve("{{num:gone}}")
    with pytest.raises(UnresolvedPlaceholder, match="say"):
        _resolver({"x": {"calc": "[hours@2018] / 10"}}).resolve("{{num:x}}")
