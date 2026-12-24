"""投資信託を持つ日と待つ日を決める番号（29・37）の試験（docs/jquants_added.md 2.4）。作った市場だけを使う。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cfdbot.added import funds as K
from tests import added_market as M

CODES = [M.code(i) for i in range(3)]


def world(index, **tables):
    x = M.flat(index, CODES)
    w = M.world_of(x, x)
    w.more = M.more(**tables)
    return w


def spans(w, plan) -> list[tuple[str, str]]:
    """持っている間（持ち始める朝の日・手放す朝の日）。数え始める日より前は見ない。"""
    on = np.concatenate([[False], plan.hold[plan.first:], [False]]).astype(int)
    day = lambda i: f"{w.index[i]:%Y-%m-%d}" if i < len(w.index) else "終わり"
    return [(day(a + plan.first), day(b + plan.first)) for a, b in zip(np.flatnonzero(np.diff(on) == 1), np.flatnonzero(np.diff(on) == -1), strict=True)]


# --------------------------------------------------------------------------- JM-29
OLD = pd.bdate_range("2008-05-07", "2008-12-30")


def week(monday: str, value, section: str = "TSE1st", pub: str | None = None) -> dict:
    a = pd.Timestamp(monday)
    return {"PubDate": pub or f"{a + pd.Timedelta(days=10):%Y-%m-%d}", "StDate": f"{a:%Y-%m-%d}", "EnDate": f"{a + pd.Timedelta(days=4):%Y-%m-%d}", "Section": section, "FrgnBal": value}


def weeks(start: str, values, **kw) -> list[dict]:
    return [week(f"{a:%Y-%m-%d}", x, **kw) for a, x in zip(pd.date_range(start, periods=len(values), freq="7D"), values, strict=True) if x is not None]


def test_jm29_holds_while_the_last_four_published_weeks_add_up_to_a_purchase():
    values = [10] * 20 + [-31, 0, 0, 0, 5, -5, 0, 0, 0, 1]                            # 2008-04-07 の週から。21 番目の週（08-25〜）の公表は、09-04 の木曜
    w = world(OLD, investors=pd.DataFrame(weeks("2008-04-07", values)))
    plan = K.plan(w, 29)
    assert w.index[plan.first] == pd.Timestamp("2008-06-02") and plan.ticker == "1306.T"
    # 10+10+10−31 ＜ 0（09-05 から現金）… 5 だけになる回（10-03 から）は持つ。5−5 ＝ 0 は現金（10-10 から）。0 が続き、最後の 1（11-07 から）
    assert spans(w, plan) == [("2008-06-02", "2008-09-05"), ("2008-10-03", "2008-10-10"), ("2008-11-07", "終わり")]
    assert [f"{w.index[i]:%m-%d}" for i in plan.changes[:3]] == ["05-09", "05-16", "05-23"] and len(plan.changes) == 27      # 4 週そろってから、公表のたび


def test_jm29_uses_a_correction_from_the_day_it_came_out():
    base = weeks("2008-04-07", [10] * 25)
    late = [week("2008-08-25", -100, pub="2008-09-09")]                                # 08-25 の週（公表 09-04）の直し。火曜の夜
    old = [week("2008-04-07", -1000, pub="2008-09-02")]                               # いちばん新しい 4 週より古い週の直しは、効かない
    again = [week("2008-05-05", 10)] * 2                                             # 年の境目で、同じ行が 2 つ
    w = world(OLD, investors=pd.DataFrame(base + late + old + again))
    plan = K.plan(w, 29)
    assert spans(w, plan) == [("2008-06-02", "2008-09-10"), ("2008-10-03", "終わり")]    # 08-25 の週が、4 週の外に出るまで
    assert len(plan.changes) == 22                                                    # 直しの日は、週の数に入れない


def test_jm29_keeps_the_last_decision_when_a_week_is_missing():
    values = [10] * 20 + [-100, None, None] + [10] * 6
    w = world(OLD, investors=pd.DataFrame(weeks("2008-04-07", values)))
    plan = K.plan(w, 29)
    assert spans(w, plan) == [("2008-06-02", "2008-09-05"), ("2008-10-17", "終わり")]    # −100 の週の後に、4 週分が出そろうまで（10-16 の木曜の夜）


def test_jm29_moves_from_the_first_section_to_prime():
    index = pd.bdate_range("2021-10-01", "2022-07-29")
    old = weeks("2021-10-04", [10] * 26) + weeks("2021-10-04", [-900] * 26, section="TSEMothers") + weeks("2021-10-04", [-900] * 26, section="TokyoNagoya")
    new = weeks("2022-04-04", [10, -45, 10, 10, 10, 10], section="TSEPrime") + weeks("2022-04-04", [900] * 6, section="TSEStandard")
    w = world(index, investors=pd.DataFrame(old + new))
    plan = K.plan(w, 29)
    assert spans(w, plan) == [("2021-12-01", "2022-04-22"), ("2022-05-20", "終わり")]    # 4 週目の公表は 2021-11-04 の夜 → 次の月の始めから


def test_jm29_starts_only_when_four_weeks_are_known():
    w = world(OLD, investors=pd.DataFrame(weeks("2008-06-02", [10] * 12)))
    assert w.index[K.plan(w, 29).first] == pd.Timestamp("2008-08-01")                 # 4 週目の公表は 07-03 の夜
    assert K.plan(world(OLD), 29).first == len(OLD) and not K.plan(world(OLD), 29).hold.any()


# --------------------------------------------------------------------------- JM-37
NEW = pd.bdate_range("2016-06-01", "2018-06-29")
FRIDAYS = [d for d in NEW if d.weekday() == 4 and d >= pd.Timestamp("2016-07-22")]


def chain(day: pd.Timestamp, low: float | str, mid: float | str, under: float = 20000.0) -> list[dict]:
    """1 日分のオプション。使うのは、14 日より先の、いちばん近い限月の、90%（18,000 円）と 100% のプットだけ。"""
    out = []
    for ahead, extra in ((13, 50), (14, 0), (42, 90)):
        ltd = f"{day + pd.Timedelta(days=ahead):%Y-%m-%d}"
        for strike in (16000, 17500, 18000, 19000, 19875, 20250, 22000):
            iv = {18000: low, 19875: mid}.get(strike, 70)
            for side, more in (("1", 0), ("2", 33)):
                code = f"{ahead}{strike}{side}"
                row = {"Date": f"{day:%Y-%m-%d}", "Code": code, "Strike": strike, "PCDiv": side, "LTD": ltd, "UnderPx": under}
                out.append(row | {"EmMrgnTrgDiv": "002", "IV": iv if isinstance(iv, str) else iv + extra + more})
                if ahead == 14 and day.month == 3:                                    # 急に荒れて、計算し直した日は、同じ銘柄に 2 行
                    out.append(row | {"EmMrgnTrgDiv": "001", "IV": 1 if strike == 18000 else 99})
    return out


def options(values: dict[str, tuple]) -> pd.DataFrame:
    return pd.DataFrame([r for d in FRIDAYS for r in chain(d, *values.get(f"{d:%Y-%m-%d}", (25, 20)))])


def test_jm37_holds_the_week_after_an_unusually_large_fear():
    calm = {f"{d:%Y-%m-%d}": (25, 20) for d in FRIDAYS}
    w = world(NEW, options=options(calm | {"2017-08-04": (25.5, 20), "2017-08-18": (30, 20), "2017-08-25": (35, 30), "2018-03-02": (26, 20)}))
    plan = K.plan(w, 37)
    assert w.index[plan.first] == pd.Timestamp("2017-08-07") and plan.ticker == "1321.T"
    assert spans(w, plan) == [("2017-08-07", "2017-08-14"), ("2017-08-21", "2017-08-28"), ("2018-03-05", "2018-03-12")]
    assert plan.first in plan.changes and set(np.diff(plan.changes)[1:]) == {5}


def test_jm37_keeps_the_last_decision_when_a_value_is_missing_or_zero():
    w = world(NEW, options=options({"2017-08-18": (30, 20), "2017-08-25": ("", 20), "2017-09-01": (30, 0), "2017-10-06": ("", 20)}))
    plan = K.plan(w, 37)
    assert spans(w, plan) == [("2017-08-21", "2017-09-11")]
    got = K.fear(w)
    assert np.isnan(got["value"][got.index == w.index.get_loc(pd.Timestamp("2017-08-25"))]).all()


def test_jm37_compares_with_the_middle_of_the_year_before():
    days = [f"{d:%Y-%m-%d}" for d in FRIDAYS]
    rising = {d: (20 + i * 0.1, 20) for i, d in enumerate(days)}                      # ずっと上がれば、いつも、前の 1 年のまん中より大きい
    w = world(NEW, options=options(rising))
    assert spans(w, K.plan(w, 37)) == [("2017-08-07", "終わり")]
    old = {d: (60 if d < "2016-08-12" else 25, 20) for d in days} | {d: (26, 20) for d in days if "2017-08-01" < d}
    w = world(NEW, options=options(old))                                             # 1 年より前の大きな値は、もう数えない
    assert spans(w, K.plan(w, 37))[0][0] == "2017-08-07"
