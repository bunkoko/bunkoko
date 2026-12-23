"""暗号資産の「1 年のふれ」（docs/arxiv_calc.md 3.6）。値段は、どれも作ったもの。"""

import re
from math import sqrt

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot import crypto as C
from cfdbot.ax import cryptoswing as W
from cfdbot.ax import stopline as S

NOW = pd.Timestamp("2022-07-01T00:00:00Z")


def bars(start: str, days: int, seed: int, level: float) -> pd.DataFrame:
    """作った日足（GMO と同じ、朝 6 時〈日本時間〉区切り）。"""
    rng = np.random.default_rng(seed)
    close = level * np.exp(np.cumsum(0.002 * np.sin(np.arange(days) / 40) * 4 + rng.normal(0, 0.02, days)))
    return pd.DataFrame({"time": pd.date_range(pd.Timestamp(f"{start}T21:00:00Z"), periods=days, freq="D"),
                         "open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1.0})


def fill(root, days=(1300, 1300), start="2018-09-05"):
    store = C.PaperStore(root / "crypto")
    for sym, n, seed, level in zip(C.SYMBOLS, days, (1, 2), (3_000_000, 200_000)):
        store.save_klines(sym, bars(start, n, seed, level))
    return root


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    return fill(tmp_path_factory.mktemp("made"))


@pytest.fixture(scope="module")
def got(data):
    return W.compute(data, paths=400, now=NOW)


# --------------------------------------------------------------------------- 毎朝の記録と、同じ決まりか
def seen(monkeypatch, module, call):
    """run_backtest に渡したものを、横から見る。"""
    kept, real = [], C.run_backtest
    monkeypatch.setattr(module, "run_backtest", lambda *a, **k: kept.append((a, k)) or real(*a, **k))
    call()
    monkeypatch.undo()
    return kept[0]


def test_the_account_uses_exactly_what_the_morning_record_uses(data, monkeypatch):
    frames = {s: C.frame(C.PaperStore(data / "crypto").load_klines(s), NOW) for s in C.SYMBOLS}
    (ours, k1), (theirs, k2) = seen(monkeypatch, W, lambda: W.account(frames)), seen(monkeypatch, C, lambda: C.decide(frames, 1_000_000.0))
    assert k1 == k2 == {} and ours[1] == theirs[1] and ours[3] == theirs[3]                      # 銘柄（コスト・金利・証拠金）と、リスクの決まり
    plain = [[{**vars(s), "strategy": (type(s.strategy), s.strategy.params)} for s in x[2]] for x in (ours, theirs)]
    assert plain[0] == plain[1] and len(plain[0]) == 2
    for key in theirs[0]:
        pd.testing.assert_frame_equal(ours[0][key], theirs[0][key])


# --------------------------------------------------------------------------- 数え始め・数え終わり
def test_counting_starts_on_the_first_day_a_position_could_be_held(data):
    frames = {s: C.frame(C.PaperStore(data / "crypto").load_klines(s), NOW) for s in C.SYMBOLS}
    r = W.account(frames)
    # 60 本は、ならし。61 本め（番号 60）の終わりに初めて決めて、62 本め（番号 61）から持てる。日づけは、その足の始まりの、日本時間の日
    assert r.index[0] == pd.Timestamp("2018-09-06") + pd.Timedelta(days=61)
    assert r.index[-1] == pd.Timestamp("2018-09-06") + pd.Timedelta(days=1299)                    # 道具が足す「値の動かない足」は、数えない
    assert len(r) == 1300 - 61


def test_a_day_that_is_not_finished_is_not_read(data):
    frames = {s: C.frame(C.PaperStore(data / "crypto").load_klines(s), pd.Timestamp("2020-01-10T12:00:00Z")) for s in C.SYMBOLS}
    assert W.account(frames).index[-1] == pd.Timestamp("2020-01-09")                             # 1 月 10 日の朝 6 時に始まった足は、まだ終わっていない


def test_later_prices_do_not_change_earlier_days(data):
    store = C.PaperStore(data / "crypto")
    short, full = ({s: C.frame(store.load_klines(s), t) for s in C.SYMBOLS} for t in (pd.Timestamp("2020-06-01T00:00:00Z"), NOW))
    a, b = W.account(short), W.account(full)
    pd.testing.assert_series_equal(a, b.iloc[: len(a)])


# --------------------------------------------------------------------------- ふれ
def test_the_swing_by_hand():
    day = pd.date_range("2020-01-01", periods=4)
    r = pd.Series([0.01, -0.01, 0.03, 0.01], index=day)                                         # 平均 0.01、ずれの 2 乗の和 0.0008 → ばらつき √(0.0008 ÷ 3)
    assert W.swing(r) == pytest.approx(sqrt(0.0008 / 3) * sqrt(365))


def test_years_need_two_hundred_days_and_the_new_year_is_not_mixed():
    index = pd.date_range("2018-06-16", "2021-07-18")                                            # 2018 年は 199 日、2021 年は 199 日
    r = pd.Series(np.where(np.arange(len(index)) % 2, 1.0, -1.0), index=index) * np.where(index.year == 2020, 0.03, 0.01)
    got = W.years(r)
    assert (index.year == 2018).sum() == (index.year == 2021).sum() == 199
    assert list(got) == ["2019", "2020"]
    assert got["2019"] == pytest.approx(0.01 * sqrt(365), rel=0.01) and got["2020"] == pytest.approx(0.03 * sqrt(365), rel=0.01)
    more = pd.Series(0.01, index=pd.date_range("2018-06-15", "2018-12-31"))
    assert len(more) == 200 and list(W.years(more)) == ["2018"]


# --------------------------------------------------------------------------- 全体
def test_compute_gives_swings_and_chances_and_nothing_about_profit(got, data):
    assert set(got) == {"start", "end", "days", "paths", "whole", "years", "top", "reach"}
    frames = {s: C.frame(C.PaperStore(data / "crypto").load_klines(s), NOW) for s in C.SYMBOLS}
    r = W.account(frames).tolist()
    mean = sum(r) / len(r)
    assert got["whole"] == pytest.approx(sqrt(sum((x - mean) ** 2 for x in r) / (len(r) - 1) * 365)) and got["whole"] > 0.01
    assert got["days"] == len(r) and list(got["years"]) == ["2019", "2020", "2021"]
    assert got["top"] == max(got["years"], key=got["years"].get)
    want = S.touch([(0.20, v, s) for v in (got["whole"], got["years"][got["top"]]) for s in (0.0, 0.5)], (3,), 400)
    assert np.asarray(got["reach"]).tolist() == want.reshape(2, 2).tolist()


def test_missing_or_short_prices_say_what_to_do(tmp_path):
    with pytest.raises(A.NotReady, match="crypto paper"):
        W.compute(tmp_path, paths=10, now=NOW)
    with pytest.raises(A.NotReady, match="ETH_JPY.*129"):
        W.compute(fill(tmp_path, days=(400, 129)), paths=10, now=NOW)


def test_without_a_full_year_only_the_whole_period_is_shown(tmp_path):
    got = W.compute(fill(tmp_path, days=(200, 200)), paths=50, now=NOW)
    assert got["years"] == {} and got["top"] is None and np.asarray(got["reach"]).shape == (1, 2)
    assert "200 日以上ある年が、まだ無い" in "\n".join(W.lines(got))


# --------------------------------------------------------------------------- 報告
def made(whole, wild):
    return {"start": "2018-11-05", "end": "2026-12-20", "days": 2900, "paths": 40_000, "whole": 0.07, "years": {"2019": 0.06, "2020": 0.12}, "top": "2020", "reach": np.array([whole, wild])}


def test_the_report_applies_the_two_readings_of_the_first_table():
    text = "\n".join(W.lines(made([0.09, 0.02], [0.60, 0.30])))
    assert "| 全体のふれ | 7.0% | 9% | 2% | 教えてくれる線ではない | 届いたら、おかしいの印になる |" in text       # 9% は 10% より小さい・4.5 倍
    assert "| いちばん大きい年（2020 年）のふれ | 12.0% | 60% | 30% | 10 回に 1 回以上は届く | 印としては弱い |" in text
    assert "ふれの大きさで、読みが変わる" in text
    assert "ふれの大きさで、読みが変わる" not in "\n".join(W.lines(made([0.60, 0.30], [0.90, 0.80])))
    assert "いちばん荒れた 1 年と同じふれが、3 年続くとしたとき" in text and "0.75〜2.3 倍" in text       # docs/crypto.md 8 章の例
    assert "1 本も無かった" not in text and "1 本も無かった" in "\n".join(W.lines(made([0.05, 0.0], [0.60, 0.30])))      # 0% の意味は、0% があるときだけ


def test_the_report_is_plain_japanese_without_profit_or_advice(got):
    text = "\n".join(W.lines(got))
    assert set(re.findall(r"[A-Za-z]+", text)) <= {"BTC", "ETH", "GMO", "docs", "crypto", "md"}
    for word in ("買い", "売り", "シャープ", "ボラティリティ", "中央値", "シミュレーション", "nan", "None", "儲かった", "損益"):
        assert word not in text
    assert text.count("**表 ") == 2 and "線（20%）も、金額も、この表では変えない" in text


def test_the_part_plugs_into_the_study():
    assert [(p.number, p.title, p.item) for p in W.PARTS] == [("6", "暗号資産の「1 年のふれ」", "AX-11（ふれ）")]
    assert W.PARTS[0].compute is W.compute and W.PARTS[0].lines is W.lines
