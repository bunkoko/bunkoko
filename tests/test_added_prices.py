"""朝いちばんの値段で売り買いする数え方の土台（docs/jquants_added.md 1.1・1.2・1.5）の試験。作った値段だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot import jquants as J
from cfdbot import survivorship as S
from cfdbot.added import prices as P
from tests.test_survivorship import A, B, C, Files, bar, world

NAN = float("nan")


def table(columns: dict[str, list]) -> pd.DataFrame:
    n = len(next(iter(columns.values())))
    return pd.DataFrame(columns, index=pd.bdate_range("2024-01-01", periods=n), dtype=float)


def make(open_: dict, close: dict | None = None, **kw) -> P.Prices:
    o = table(open_)
    c = o.copy() if close is None else table(close)
    kw = {k: (table(v) if isinstance(v, dict) else v) for k, v in kw.items()}
    kw.setdefault("raw", c)
    return P.build(o, c, **kw)


def worth(p: P.Prices, b: int, t: int, code: str = "a", sold: bool = False) -> float:
    """b の朝に買った会社の、t の朝の値打ち（買った朝 = 1）。"""
    return float(P.path(p, b, t, np.array([p.codes.get_loc(code)]), stay=np.array([not sold]))[-1, 0])


# --------------------------------------------------------------------------- 朝から朝まで
def test_a_day_runs_from_its_first_price_to_the_next_mornings_first_price():
    p = make({"a": [100, 110, 121, 121]}, {"a": [105, 100, 121, 130]})
    assert worth(p, 0, 1) == pytest.approx(1.10)
    assert worth(p, 0, 2) == pytest.approx(1.21)
    assert worth(p, 1, 3) == pytest.approx(1.10)
    assert worth(p, 0, 4) == pytest.approx(1.30)                    # 最後の日は、次の朝が無いので、昼の分だけ


def test_the_day_part_and_the_night_part_are_each_limited_to_thirty_percent():
    p = make({"a": [100, 300, 300]}, {"a": [200, 300, 300]})         # 昼に 2 倍・夜に 1.5 倍
    assert worth(p, 0, 1) == pytest.approx(1.3 * 1.3)
    free = make({"a": [100, 300, 300]}, {"a": [200, 300, 300]}, clip=None)
    assert worth(free, 0, 1) == pytest.approx(3.0)
    assert int(p.over.sum()) == 2 and int(free.over.sum()) == 2      # 超えた数は、そろえる・そろえないにかかわらず数える


def test_a_day_without_a_price_adds_nothing_and_the_next_price_brings_the_whole_move():
    p = make({"a": [100, NAN, NAN, 90, 90]}, {"a": [100, NAN, NAN, 90, 90]})
    assert [worth(p, 0, t) for t in (1, 2, 3, 4)] == pytest.approx([1.0, 1.0, 0.9, 0.9])


def test_a_company_that_left_the_market_stays_at_its_last_close():
    p = make({"a": [100, 80, NAN, NAN, NAN]}, {"a": [100, 60, NAN, NAN, NAN]})
    assert [worth(p, 0, t) for t in (1, 2, 3, 5)] == pytest.approx([0.8, 0.6, 0.6, 0.6])


def test_a_code_that_comes_back_after_a_long_silence_is_not_the_company_that_was_held():
    gap = [NAN] * (S.GAP + 1)
    p = make({"a": [100, 100, *gap, 500, 600, 700]}, {"a": [100, 90, *gap, 550, 650, 750]})
    n = len(p.index)
    assert worth(p, 0, n) == pytest.approx(0.9)                      # 前の会社は、最後の終値のまま
    assert worth(p, n - 3, n) == pytest.approx(750 / 500)            # 新しい会社は、戻った朝から数える
    short = make({"a": [100, 100, *gap[1:], 110, 110]}, {"a": [100, 90, *gap[1:], 110, 110]})
    assert worth(short, 0, len(short.index)) == pytest.approx(1.1)   # 60 営業日までの空きなら、同じ会社


# --------------------------------------------------------------------------- 配当
def test_a_dividend_goes_to_those_who_held_before_the_ex_day_only():
    days = pd.bdate_range("2024-01-01", periods=4)
    div = pd.DataFrame({"code": ["a"], "ex_date": [days[2]], "amount": [5.0]})
    p = make({"a": [100, 100, 95, 95]}, {"a": [100, 100, 95, 95]}, dividends=div)
    assert worth(p, 1, 2) == pytest.approx(1.0)                      # 権利落ちの前の日の分（夜）に、5 ÷ 100 を足す
    assert worth(p, 2, 3) == pytest.approx(1.0)                      # 権利落ちの朝に買った組は受けない
    assert p.unplaced == 0


def test_a_dividend_uses_the_price_really_traded_before_the_ex_day():
    days = pd.bdate_range("2024-01-01", periods=4)
    div = pd.DataFrame({"code": ["a"], "ex_date": [days[2]], "amount": [10.0]})
    raw = {"a": [1000, 1000, 95, 95]}                                # 後で 1 株が 10 株になった会社。調整後は 100 円
    p = make({"a": [100, 100, 99, 99]}, {"a": [100, 100, 99, 99]}, raw=raw, dividends=div)
    assert worth(p, 1, 2) == pytest.approx(0.99 + 10 / 1000)


def test_a_dividend_after_the_last_price_is_not_paid():
    days = pd.bdate_range("2024-01-01", periods=5)
    div = pd.DataFrame({"code": ["a"], "ex_date": [days[3]], "amount": [5.0]})
    p = make({"a": [100, 100, NAN, NAN, NAN]}, dividends=div)
    assert worth(p, 0, 5) == pytest.approx(1.0) and p.unplaced == 1
    rests = make({"a": [100, 100, 100, NAN, 100]}, dividends=div)    # 権利落ちの日に値段が無いだけなら、受ける
    assert worth(rests, 0, 4) == pytest.approx(1.05) and rests.unplaced == 0


# --------------------------------------------------------------------------- 買えない日・売れない日
LIMIT = {"high": {"a": [100, 130, 130, 130]}, "low": {"a": [100, 130, 120, 130]}, "raw_open": {"a": [100, 130, 130, 130]}}


def test_a_company_stuck_at_the_upper_limit_or_without_a_price_cannot_be_bought():
    p = make({"a": [100, 130, 130, 130], "b": [100, NAN, 100, 100]}, raw=table({"a": [100, 130, 130, 130], "b": [100, NAN, 100, 100]}),
             **{k: {**v, "b": [100, NAN, 100, 100]} for k, v in LIMIT.items()}, up={"a": [0, 1, 1, 0], "b": [0, 0, 0, 0]})
    assert p.can_buy[:, 0].tolist() == [True, False, True, True]     # 1 日じゅう上限のまま（始値・高値・安値・終値が同じで、印がある）
    assert p.can_buy[:, 1].tolist() == [True, False, True, True]


def test_a_company_stuck_at_the_lower_limit_is_sold_at_the_next_ordinary_open():
    same = {"a": [100, 90, 80, 70, 75]}
    p = make({"a": [100, 90, 80, 70, 75]}, high=same, low=same, raw_open=same, down={"a": [0, 1, 1, 0, 0]})
    assert worth(p, 0, 1, sold=True) == pytest.approx(0.7)           # 1 日目の朝も 2 日目の朝も売れず、3 日目の朝に売れた
    assert worth(p, 0, 1, sold=False) == pytest.approx(0.9)          # 続けて持つなら、売らないので、その日の値段でそろえる
    late = P.path(p, 0, 2, np.array([0]), stay=np.array([False]))
    assert late[:, 0].tolist() == pytest.approx([1.0, 0.9, 0.7])     # 動きは、組の最後の日の分に入る


def test_a_company_without_a_price_on_the_selling_day_is_sold_at_the_next_one_or_kept_at_the_last_price():
    p = make({"a": [100, NAN, NAN, 60, 60]}, {"a": [100, NAN, NAN, 60, 60]})
    assert worth(p, 0, 1, sold=True) == pytest.approx(0.7)           # 100 → 60 は −40% だが、夜の分は −30% にそろえる
    gone = make({"a": [100, 90, *[NAN] * 70]}, {"a": [100, 80, *[NAN] * 70]})
    assert worth(gone, 0, 3, sold=True) == pytest.approx(0.8)        # もう値段が付かない: 最後の終値
    far = make({"a": [100, 100, *[NAN] * 60, 50, 50]})
    assert worth(far, 0, 2, sold=True) == pytest.approx(0.7)         # 60 営業日後の朝までなら、その値段


def test_a_company_that_never_trades_again_within_sixty_days_is_not_counted_as_still_held():
    p = make({"a": [100, 100, *[NAN] * 62], "b": [100, 100, *[NAN] * 60, 100, 100]})
    a, b = p.codes.get_loc("a"), p.codes.get_loc("b")
    assert p.lives[1, a] and not p.lives[2, a]
    assert p.lives[2, b]
    back = make({"c": [100, 100, *[NAN] * (S.GAP + 1), 100, 100]})   # 別の会社として戻ってくる分は、数えない
    assert not back.lives[3, 0]


# --------------------------------------------------------------------------- 参考の列のための、別の数え方
def test_the_same_days_can_be_counted_from_close_to_close():
    p = make({"a": [100, 110, 120, 130]}, {"a": [105, 100, 125, 150]}, at="close")
    assert worth(p, 0, 1) == pytest.approx(100 / 105) and worth(p, 0, 3) == pytest.approx(150 / 105)
    days = pd.bdate_range("2024-01-01", periods=4)
    div = pd.DataFrame({"code": ["a"], "ex_date": [days[2]], "amount": [5.0]})
    paid = make({"a": [100, 100, 100, 100]}, dividends=div, at="close")
    assert worth(paid, 1, 2) == pytest.approx(1.05) and worth(paid, 2, 3) == pytest.approx(1.0)


def test_another_company_that_takes_over_the_code_is_left_out_from_close_to_close_too():
    gone = [NAN] * (S.GAP + 1)
    for at in ("open", "close"):
        p = make({"a": [100, 100, *gone, 500, 650]}, {"a": [100, 90, *gone, 600, 700]}, at=at)      # 500 円 → 600 円は、別の会社の、最初の日の昼
        assert [worth(p, 0, t) for t in (2, len(gone) + 2, len(gone) + 3)] == pytest.approx([0.9] * 3), at
        assert worth(p, len(gone) + 2, len(gone) + 3) > 1


def test_the_last_days_before_a_company_leaves_can_be_left_out():
    p = make({"a": [100, 100, 100, 90, 80, 70, 60, 50, NAN, NAN]}, drop_last=5)
    assert worth(p, 0, 10) == pytest.approx(0.9 * 1.0)               # 最後の 5 営業日（90 円の次の日から）の動きを数えない
    alive = make({"a": [100, 100, 100, 90, 80, 70, 60, 50, 50, 50]}, drop_last=5)
    assert worth(alive, 0, 9) == pytest.approx(0.5)                  # 上場をやめていない会社は、そのまま


# --------------------------------------------------------------------------- 日足の、ほかの項目
def bars(root, plan="premium") -> Files:
    w = world(root, plan)
    for day in sorted(w.state["items"]["bars"]):
        if not w.state["items"]["bars"][day]["rows"]:
            continue
        rows = J.read_day(w.root, "bars", day)
        up = [{**r, "UL": "1" if r["Code"] == A and day == "2024-01-10" else "0", "LL": "0", "MktCap": "123" if r["Code"] == A else None}
              for r in rows.to_dict("records")]
        w.put("bars", day, up)
    w.save()
    return w


def test_the_other_columns_are_read_for_the_same_days_and_companies_and_kept(tmp_path, monkeypatch):
    w = bars(tmp_path)
    panel = S.load_panel(w.root, log=None)
    got = P.load_extra(w.root, panel, log=None)
    a, b = panel.close.columns.get_loc(A), panel.close.columns.get_loc(B)
    assert got.high.shape == panel.close.shape
    assert np.nanmax(np.abs(got.high[:, a] - panel.raw.to_numpy()[:, a])) == 0          # 作り物の日足は、高値＝終値
    assert np.nanmax(np.abs(got.low[:, a] - panel.raw_open.to_numpy()[:, a])) == 0
    day = panel.close.index.get_loc(pd.Timestamp("2024-01-10"))
    assert got.up[day, a] and got.up.sum() == 1 and not got.down.any()
    assert got.cap[day, a] == 123e6 and np.isnan(got.cap[day, b])                       # 日足の時価総額は、百万円。円に直して持つ
    assert got.names == {"high": "H", "low": "L", "up": "UL", "down": "LL", "cap": "MktCap"}
    monkeypatch.setattr(J, "read_day", lambda *a, **k: pytest.fail("置いた表を使わずに、読み直している"))
    again = P.load_extra(w.root, panel, log=None)
    assert np.array_equal(again.cap, got.cap, equal_nan=True) and np.array_equal(again.up, got.up) and again.names == got.names
    assert (w.root / "added_bars_premium.npz").exists()


def test_a_missing_market_value_column_is_left_empty_but_a_missing_high_stops(tmp_path):
    w = world(tmp_path)                                                                 # 上限・下限・時価総額の項目が無い
    panel = S.load_panel(w.root, log=None)
    with pytest.raises(J.Stop, match="UL"):                                             # 印が無いと、買えなかった会社を見分けられない
        P.load_extra(w.root, panel, log=None)
    for day in [d for d, e in w.state["items"]["bars"].items() if e["rows"]]:
        w.put("bars", day, [{**r, "UL": "0", "LL": "0"} for r in J.read_day(w.root, "bars", day).to_dict("records")])
    w.save()
    panel = S.load_panel(w.root, log=None)
    got = P.load_extra(w.root, panel, log=None)
    assert got.names["cap"] is None and np.isnan(got.cap).all()


def test_only_the_companies_asked_for_are_kept(tmp_path):
    w = bars(tmp_path)
    panel = S.load_panel(w.root, log=None)
    cut = P.narrow(panel, P.load_extra(w.root, panel, log=None), [A, C])
    assert list(cut[0].close.columns) == [A, C] and cut[1].high.shape == (len(panel.close), 2)
    assert np.array_equal(cut[0].raw[C].to_numpy(), panel.raw[C].to_numpy(), equal_nan=True)


def test_the_prices_come_out_of_the_fetched_files(tmp_path):
    w = bars(tmp_path)
    panel = S.load_panel(w.root, log=None)
    p = P.of(panel, P.load_extra(w.root, panel, log=None))
    a = p.codes.get_loc(A)
    day = p.index.get_loc(pd.Timestamp("2024-01-10"))
    o, c = panel.open[A].to_numpy(), panel.close[A].to_numpy()
    assert P.path(p, day, day + 1, np.array([a]), np.array([True]))[-1, 0] == pytest.approx((c[day] / o[day]) * (o[day + 1] / c[day]))
    assert p.can_buy[day, a]                                          # 上限の印があっても、始値・高値・安値・終値が同じでなければ、買える
    b = p.codes.get_loc(B)                                            # 1 株を 2 株に分けた日をまたいでも、値打ちは半分にならない
    split = p.index.get_loc(pd.Timestamp("2024-02-15"))
    assert P.path(p, split - 1, split + 1, np.array([b]), np.array([True]))[-1, 0] == pytest.approx(1.0, abs=0.01)
    assert bar("2024-01-04", A, 10.0)["C"] == 10.0
