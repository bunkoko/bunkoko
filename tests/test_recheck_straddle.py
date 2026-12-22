"""確かめ直しのうち、決算の発表をまたいで 2 日持つ形（S-J7。docs/survivorship.md 8.5 の案 A・8.8 の 63〜67）の試験。作った世界だけを使う。"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot import earnings_premium as EP
from cfdbot import fins_events as F
from cfdbot import recheck as R
from cfdbot import stocks as ST
from cfdbot import stocks_short as H
from cfdbot import survivorship as S
from tests import test_recheck as TR
from tests import test_recheck_events as TE
from tests import test_recheck_small as TS
from tests.test_fins_events import Q1, row


def _st(pairs, drop="") -> pd.DataFrame:
    """決算短信の表（F.statements の形のうち、帳が使う列だけ）: t0・会社の位置・使わない理由。"""
    t0, j = zip(*pairs) if pairs else ((), ())
    return pd.DataFrame({"t0": np.array(t0, dtype=int), "j": np.array(j, dtype=int), "drop": drop})


def _quarterly(days: int, names: int, seed: int = 0, first: int = 70) -> pd.DataFrame:
    """会社ごとに、およそ四半期に 1 回の決算短信（t0 は、会社ごとにずれる）。並びは、会社 → t0。"""
    rng = np.random.default_rng(seed)
    pairs = []
    for j in range(names):
        t = first + int(rng.integers(0, 40))
        while t <= days - 2:
            pairs.append((t, j))
            t += 55 + int(rng.integers(0, 20))
    return _st(pairs)


def _buys(table: np.ndarray) -> list[tuple[int, int]]:
    return sorted((int(t), int(j)) for t, j in zip(*np.nonzero(table)))


def _table(shape, pairs) -> np.ndarray:
    """買う日の表: (t0, 会社) の一覧 → (t0 − 1, 会社) に印。"""
    out = np.zeros(shape, dtype=bool)
    for t0, j in pairs:
        out[t0 - 1, j] = True
    return out


def _bump(w: R.World, pairs, amount: float) -> R.World:
    """決算の日（t0）と次の日の、その株の値動きを amount ずつ足した世界。"""
    ret = {k: v.copy() if isinstance(v, pd.DataFrame) else v for k, v in w.ret.items()}
    for name in ("cc", "cc_div", "cc_raw", "cc_div_raw"):
        v = ret[name].to_numpy(copy=True)
        for t0, j in pairs:
            v[t0:t0 + 2, j] += amount
        ret[name] = pd.DataFrame(v, index=w.index, columns=w.close.columns)
    return replace(w, ret=ret)


# --------------------------------------------------------------------------- 帳（元の J7 と同じ形。8.8 の 64）
def test_the_straddle_book_holds_two_closes_and_splits_equally():
    buy = np.zeros((9, 4), dtype=bool)
    buy[1, 0] = buy[1, 2] = buy[2, 1] = buy[5, 3] = buy[6, 3] = True
    before = buy.copy()
    got = R.straddle_weights(buy)
    want = np.zeros((9, 4))
    want[1, [0, 2]] = 0.5                                                 # 買った日の引けの後: 2 社を半分ずつ
    want[2, [0, 1, 2]] = 1 / 3                                            # 次の日（t0）の引けの後: 前の 2 社と、新しい 1 社
    want[3, 1], want[5, 3], want[6, 3], want[7, 3] = 1.0, 1.0, 1.0, 1.0   # 同じ会社の決算が続いても、重ねて持たない
    np.testing.assert_allclose(got, want)
    ev = pd.DataFrame({"t0": [2, 2, 3, 6, 7], "j": [0, 2, 1, 3, 3]})
    np.testing.assert_allclose(got, EP.weights(ev, buy.shape))            # 元の J7 の重みと同じ
    assert (buy == before).all() and got[8].sum() == 0 and got[0].sum() == 0


def test_the_straddle_arm_is_the_original_two_day_book_when_everyone_is_a_member():
    open_, close = TR.plain(700, 40, 0, start="2009-01-05")
    w = TR.make(open_, close)
    st = _quarterly(700, 40)
    a = R.straddle_arm(w, st, R.eligible(w, w.pit), draws=6, seed=7)
    ev, cc = st[["t0", "j"]], H.parts(open_, close)["cc"]
    orig = EP._pnl(ev, cc)                                               # 元の J7: 等分・往復 0.10%・比べる相手は全銘柄の平均
    start, end = EP._span(ev, w.index)
    keep = (w.index >= start) & (w.index <= end)
    assert a["events"] == len(ev) == int(a["sel"].sum()) > 300 and (a["start"], a["end"]) == (start, end)
    assert _buys(a["sel"]) == _buys(_table(close.shape, zip(ev["t0"], ev["j"]))) and (a["sel"] == a["buy"]).all()
    pd.testing.assert_series_equal(a["pnl"]["d"], orig["d"], check_exact=False, atol=1e-12, check_names=False)
    pd.testing.assert_series_equal(a["pnl"]["gross"], orig["gross"], check_exact=False, atol=1e-12, check_names=False)
    pd.testing.assert_series_equal(a["daily"], orig["d"][keep], check_exact=False, atol=1e-12, check_names=False)
    pd.testing.assert_series_equal(a["d"], ST.month_sum(orig["d"][keep]), check_exact=False, atol=1e-12, check_names=False)
    assert a["real"] == pytest.approx(float(orig["gross"][keep].mean())) and (~keep).sum() > 60          # 期間の外の日は、数えない
    rng = np.random.default_rng(7)
    null = np.array([EP._pnl(ev, cc, 0.0, EP.placebo_t0(ev, w.index, rng))["gross"][keep].mean() for _ in range(6)])
    np.testing.assert_allclose(a["null"], null, atol=1e-12)               # でたらめにずらした帳も、元と同じ
    assert a["placebo"] == float(np.mean(null < a["real"])) and a["null_daily"].shape == (6, 700)
    np.testing.assert_allclose(a["null_daily"][:, keep].mean(axis=1), null, atol=1e-12)
    assert a["elig"].shape == close.shape and a["elig"][1:].all() and not a["elig"][0].any()


def test_only_statements_of_companies_in_the_universe_on_the_buy_day_are_held():
    open_, close = TR.plain(300, 6, 0, start="2009-01-05")
    pit = TR.mask(close, True)
    pit.iloc[:, 0] = False                                                # 会社 0: 対象の外
    pit.iloc[100:, 1] = False                                             # 会社 1: 100 日目から対象の外
    pit.iloc[:100, 2] = False                                             # 会社 2: 100 日目から対象
    w = TR.make(open_, close, pit=pit)
    st = _st([(50, 0), (100, 1), (101, 1), (100, 2), (101, 2), (150, 3), (150, 4), (200, 3)], drop=["", "", "", "", "", "", F.NO_TIME, ""])
    e = R.eligible(w, w.pit)
    a = R.straddle_arm(w, st, e, draws=0)
    assert _buys(a["sel"]) == [(99, 1), (100, 2), (149, 3), (199, 3)] and a["events"] == 4      # 対象は、買う日（t0 の前の日）で見る
    assert a["placebo"] is None and len(a["null"]) == 0 and a["null_daily"].shape == (0, 300)
    r0, b = np.nan_to_num(w.r), R.bench(w.r, e.to_numpy())
    g = a["pnl"]["gross"].to_numpy()
    assert g[100] == pytest.approx(r0[100, 1] - b[100])                   # 会社 1 は、対象から外れた日（t0）も、次の日も持っている
    assert g[101] == pytest.approx(0.5 * (r0[101, 1] + r0[101, 2]) - b[101]) and g[102] == pytest.approx(r0[102, 2] - b[102])
    assert g[103] == 0 and b[100] == pytest.approx(r0[100, 2:].mean())    # 比べる相手は、その日の対象（会社 2〜5）の平均
    assert (a["start"], a["end"]) == (w.index[99], w.index[201]) and a["daily"].index[0] == w.index[99] and a["daily"].index[-1] == w.index[201]
    late = R.straddle_arm(w, st, e, draws=0, start=f"{w.index[100]:%Y-%m-%d}")
    assert _buys(late["sel"]) == [(100, 2), (149, 3), (199, 3)]           # 買う日が、始まりの日ちょうどなら入る
    assert _buys(R.straddle_arm(w, st, e, draws=0, start=f"{w.index[101]:%Y-%m-%d}")["sel"]) == [(149, 3), (199, 3)]
    close2 = close.copy()
    close2.iloc[149, 3] = np.nan                                          # 買う日に値段が無い（売買できない）会社の決算は、持たない
    w2 = TR.make(open_, close2, pit=pit)
    assert _buys(R.straddle_arm(w2, st, R.eligible(w2, w2.pit), draws=0)["sel"]) == [(99, 1), (100, 2), (199, 3)]
    m = int(np.flatnonzero(w.index.month[:-1] != w.index.month[1:])[4])   # ある月の、最後の取引の日
    edge = R.straddle_arm(w, _st([(m + 1, 3), (m + 30, 4)]), e, draws=0)
    assert edge["start"] == w.index[m] and edge["daily"].iloc[0] == 0 and edge["d"].index[0].month == w.index[m + 1].month
    assert len(edge["d"]) == len(R.month_plain(edge["daily"])) - 1        # 買った日は、値動きもコストもまだ無い: その日だけの月は、月の数に入れない（元と同じ）
    none = R.straddle_arm(w, _st([]), e, draws=3)
    assert none["events"] == 0 and len(none["d"]) == 0 and none["placebo"] is None and none["start"] is None and none["end"] is None
    assert np.isnan(none["real"]) and len(none["daily"]) == 0 and not none["sel"].any()


def test_without_dividend_data_statements_bought_on_an_excluded_day_are_left_out():
    open_, close = TR.plain(300, 6, 0, start="2009-01-05")
    w = TR.make(open_, close, dividends=False)
    skip = w.skip
    s = int(np.flatnonzero(skip)[0])                                      # 最初の除く日（3 月の最後の 5 営業日の 1 日目）
    assert skip[s:s + 7].all() and not skip[s - 1] and not skip[s + 29]
    st = _st([(s + 1, 0), (s, 1), (s + 30, 2)])                           # 会社 0: 買う日が除く日。会社 1: t0 が除く日（買う日は、その前の日）
    e = R.eligible(w, w.pit)
    a = R.straddle_arm(w, st, e, draws=0)
    assert _buys(a["buy"]) == [(s - 1, 1), (s, 0), (s + 29, 2)]           # 除く前の表（参考の列で、配当の扱いを替えるときに使う）
    assert _buys(a["sel"]) == [(s - 1, 1), (s + 29, 2)] and a["events"] == 2
    p = a["pnl"]
    assert (p["gross"].to_numpy()[skip] == 0).all() and p["d"].iloc[s] == pytest.approx(-0.5 * R.COST)   # 除く日の値動きは数えないが、コストは引く
    assert p["d"].iloc[s + 2] == pytest.approx(-0.5 * R.COST) and p["gross"].iloc[s + 30] != 0
    assert p["d"].iloc[s + 1] == 0 and p["d"].iloc[s + 3] == 0            # 会社 0 は買っていない（買っていれば、入れ替えのコストが出る）
    pd.testing.assert_frame_equal(p, R.pnl(w.r, R.straddle_weights(_table(close.shape, [(s, 1), (s + 30, 2)])), R.bench(w.r, e.to_numpy()),
                                           R.COST, skip, w.index))
    paid = replace(w, dividends=True)                                     # 配当込みが主なら、除く日は無い
    assert _buys(R.straddle_arm(paid, st, e, draws=0)["sel"]) == _buys(a["buy"])
    assert _buys(R.straddle_book(w, a) > 0) == _buys(R.straddle_weights(a["sel"]) > 0)
    assert _buys(R.straddle_book(paid, a) > 0) == _buys(R.straddle_weights(a["buy"]) > 0)                # 決まりを替えた世界では、その決まりで作り直す


def test_shifted_statements_follow_the_same_rules_on_the_shifted_buy_day(monkeypatch):
    open_, close = TR.plain(300, 6, 0, start="2009-01-05")
    pit = TR.mask(close, True)
    pit.iloc[120:, 1] = False                                             # 会社 1 は、120 日目から対象の外
    w = TR.make(open_, close, pit=pit, dividends=False)
    s = int(np.flatnonzero(w.skip)[0])
    st = _st([(100, 0), (100, 1), (100, 2), (s - 20, 3), (110, 4)])
    e = R.eligible(w, w.pit)
    seen = []

    assert w.skip[s:s + 7].all() and not w.skip[s - 1] and not w.skip[s + 7] and s + 8 < 100
    shifts = [[110, 130, 105, s + 1, 111],                                # 会社 1 は、ずらした先の買う日（129 日目）に対象の外。会社 3 は、買う日（s）が除く日
              [111, 120, 106, s + 7, s],                                  # 会社 1: 買う日（119 日目）は、まだ対象。会社 3: 買う日（s + 6）は、最後の除く日。会社 4: t0 が除く日
              [112, 121, 107, s + 8, 113]]                                # 会社 1: 買う日（120 日目）から対象の外。会社 3: 買う日（s + 7）は、もう除く日ではない

    def shift(ev, index, rng):
        seen.append((ev["t0"].tolist(), ev["j"].tolist(), bool(index.equals(w.index))))
        return np.array(shifts[len(seen) - 1])

    monkeypatch.setattr(R.EP, "placebo_t0", shift)
    a = R.straddle_arm(w, st, e, draws=3)
    order = sorted([(0, 100), (1, 100), (2, 100), (3, s - 20), (4, 110)])
    assert seen == [([t for _, t in order], [j for j, _ in order], True)] * 3           # ずらすのは、帳に入った決算（会社 → t0 の順）
    r0, b = np.nan_to_num(w.r), R.bench(w.r, e.to_numpy())
    for k, pairs in enumerate(([(110, 0), (105, 2), (111, 4)],
                               [(111, 0), (120, 1), (106, 2), (s, 4)],
                               [(112, 0), (107, 2), (s + 8, 3), (113, 4)])):
        want = R._gross(r0, R.straddle_weights(_table(close.shape, pairs)), b, w.skip)[0]
        np.testing.assert_allclose(a["null_daily"][k], want, atol=1e-15)
    assert (a["null_daily"][1][s:s + 2] == 0).all() and r0[s, 4] - b[s] != 0             # ずらした帳でも、除く日の値動きは数えない
    keep = np.asarray((w.index >= a["start"]) & (w.index <= a["end"]))
    np.testing.assert_allclose(a["null"], a["null_daily"][:, keep].mean(axis=1))
    assert a["placebo"] == float(np.mean(a["null"] < a["real"]))
    monkeypatch.setattr(R.EP, "placebo_t0", lambda ev, index, rng: np.array([120, 170]))
    st2 = _st([(150, 0), (160, 2)])
    late = R.straddle_arm(w, st2, e, draws=1, start=f"{w.index[140]:%Y-%m-%d}")
    want = R._gross(r0, R.straddle_weights(_table(close.shape, [(170, 2)])), b, w.skip)[0]   # ずらした先の買う日が、始まりの日より前のものは入れない
    np.testing.assert_allclose(late["null_daily"][0], want, atol=1e-15)
    monkeypatch.setattr(R.EP, "placebo_t0", lambda ev, index, rng: np.array([141, 170]))
    edge = R.straddle_arm(w, st2, e, draws=1, start=f"{w.index[140]:%Y-%m-%d}")
    want = R._gross(r0, R.straddle_weights(_table(close.shape, [(141, 0), (170, 2)])), b, w.skip)[0]   # 始まりの日ちょうどなら入る
    np.testing.assert_allclose(edge["null_daily"][0], want, atol=1e-15)


def test_a_book_of_some_companies_is_compared_with_the_whole_universe(monkeypatch):
    open_, close = TR.plain(400, 30, 0, start="2009-01-05")
    now = pd.DataFrame(np.broadcast_to(np.arange(30)[None, :] >= 12, close.shape).copy(), close.index, close.columns)
    w = TR.make(open_, close, now=now)
    st = _quarterly(400, 30)
    e = R.eligible(w, w.pit).to_numpy()
    sub = R.straddle_arm(w, st, e & ~now.to_numpy(), draws=4, seed=5, bench_elig=e)
    whole = R.straddle_arm(w, st, e, draws=4, seed=5)
    assert not sub["sel"][:, 12:].any() and (sub["sel"][:, :12] == whole["sel"][:, :12]).all() and 0 < sub["events"] < whole["events"]
    assert (sub["elig"] == e).all()                                       # 比べる相手は、対象の全部の平均
    want = R.pnl(w.r, R.straddle_weights(sub["sel"]), R.bench(w.r, e), R.COST, w.skip, w.index)
    pd.testing.assert_frame_equal(sub["pnl"], want)
    other = R.pnl(w.r, R.straddle_weights(sub["sel"]), R.bench(w.r, e & ~now.to_numpy()), R.COST, w.skip, w.index)
    assert not np.allclose(want["gross"], other["gross"])                 # 自分たちの平均と比べれば、違う数になる世界
    assert (sub["start"], sub["end"]) == EP._span(st[st["j"] < 12], w.index)                             # 期間は、この帳の最初の買う日〜最後の売る日
    monkeypatch.setattr(R.EP, "placebo_t0", lambda ev, index, rng: ev["t0"].to_numpy() - 3)
    moved = R.straddle_arm(w, st, e & ~now.to_numpy(), draws=1, seed=5, bench_elig=e)
    pairs = [(t0 - 3, j) for t0, j in zip(st["t0"], st["j"]) if j < 12]
    r0 = np.nan_to_num(w.r)
    np.testing.assert_allclose(moved["null_daily"][0], R._gross(r0, R.straddle_weights(_table(close.shape, pairs)), R.bench(w.r, e), w.skip)[0], atol=1e-15)
    own = R._gross(r0, R.straddle_weights(_table(close.shape, pairs)), R.bench(w.r, e & ~now.to_numpy()), w.skip)[0]
    assert not np.allclose(moved["null_daily"][0], own)                   # ずらした回も、比べる相手は、対象の全部の平均


# --------------------------------------------------------------------------- 2 つの確認・点検（8.8 の 65・66）
def _world(days: int = 900, names: int = 60, seed: int = 0, start: str = "2008-06-02", quiet_tail: int = 0):
    """決算をまたぐ形の世界: 対象は 50 社（前の 10 社は入らない）、今の一覧は後ろの 30 社。

    決算短信は、会社の 7 割が四半期ごとに出す（11:30・15:00・時刻なしが 3 分の 1 ずつ）。quiet_tail ＝ 終わりの、決算短信の無い日数。
    """
    open_, close = TR.plain(days, names, seed, start=start)
    cols = np.arange(names)[None, :]
    frame = lambda on: pd.DataFrame(np.broadcast_to(on, close.shape).copy(), close.index, close.columns)
    w = TR.make(open_, close, pit=frame(cols >= 10), now=frame(cols >= 30))
    t = TS._quarterly(w, seed)
    if quiet_tail:
        t = t[t["date"] < w.index[-quiet_tail]].reset_index(drop=True)
    return w, t, F.statements(F.events(t), w.index, w.close.columns)


def _pairs(st: pd.DataFrame) -> list[tuple[int, int]]:
    used = st[st["drop"] == ""]
    return list(zip(used["t0"].tolist(), used["j"].tolist()))


def test_the_made_up_statements_fill_the_world():
    w, _, st = _world()
    why = st["drop"].value_counts()
    assert len(st) > 500 and why[""] > 300 and why[F.NO_TIME] > 120 and set(why.index) <= {"", F.NO_TIME, F.NO_DAYS, F.TWICE}
    assert st.loc[st["drop"] == "", "after"].sum() > 100 and (~st.loc[st["drop"] == "", "after"]).sum() > 100
    e = R.eligible(w, w.pit).to_numpy()
    a = R.straddle_arm(w, st, e, draws=0)
    assert 250 < a["events"] < why[""] and not a["sel"][:, :10].any() and len(a["d"]) == 37
    assert a["start"] >= pd.Timestamp("2008-07-01") and a["d"].index[0] == pd.Timestamp("2008-09-30")


def test_the_check_on_unused_companies_books_only_companies_outside_todays_list(monkeypatch):
    w, _, st = _world()
    w = _bump(w, _pairs(st), 0.012)
    e = R.eligible(w, w.pit).to_numpy()
    monkeypatch.setattr(R, "J7_MIN_CHECK", 60)
    c = R.straddle_names_check(w, st, e, draws=30)
    sub = R.straddle_arm(w, st, e & ~w.now.to_numpy(), 30, R.SEED + 1, bench_elig=e)
    assert c == {"status": "通る", "events": sub["events"], "months": len(sub["d"]), "mean": float(sub["d"].mean()), "real": sub["real"],
                 "share": sub["placebo"], "minimum": 60}
    assert 60 <= c["events"] < R.straddle_arm(w, st, e, 0)["events"] and c["share"] >= 0.95 and c["mean"] > 0 and not sub["sel"][:, 30:].any()
    monkeypatch.setattr(R, "J7_MIN_CHECK", c["events"] + 1)
    assert R.straddle_names_check(w, st, e, draws=30)["status"] == "判定できない"
    monkeypatch.setattr(R, "J7_MIN_CHECK", c["events"])
    assert R.straddle_names_check(w, st, e, draws=30)["status"] == "通る"     # ちょうど足りれば、判定する
    bad = R.straddle_names_check(_bump(w, _pairs(st), -0.024), st, e, draws=30)
    assert bad["status"] == "通らない" and bad["mean"] < 0
    assert R.straddle_names_check(w, st, e, draws=0) == {**c, "status": "判定できない", "share": None, "minimum": c["events"]}   # 比べていなければ、判定しない
    monkeypatch.setattr(R, "J7_MIN_CHECK", 300)
    for mean, share, n, want in ((0.01, 0.95, 300, "通る"), (0.01, 0.949, 300, "通らない"), (0.0, 1.0, 300, "通らない"), (-0.01, 1.0, 300, "通らない"),
                                 (0.01, 1.0, 299, "判定できない"), (-0.01, 0.0, 299, "判定できない"), (0.01, None, 300, "判定できない")):
        fake = {"events": n, "d": pd.Series([mean, mean, mean]), "real": 0.001, "placebo": share}
        monkeypatch.setattr(R, "straddle_arm", lambda *a, fake=fake, **k: fake)
        got = R.straddle_names_check(w, st, e, draws=5)
        assert got["status"] == want and got["minimum"] == 300 and got["months"] == 3


def test_the_two_checks_become_one_word():
    ok, no, unknown = R.CHECKS
    assert R.both_checks(ok, ok) == ok
    for other in (ok, no, unknown):
        assert R.both_checks(no, other) == no == R.both_checks(other, no)
    assert R.both_checks(ok, unknown) == unknown == R.both_checks(unknown, ok) == R.both_checks(unknown, unknown)


def test_the_inspection_for_a_few_big_hits_follows_the_registered_reading():
    x = np.r_[np.full(249, 0.001), 0.5]                                   # 250 回: 上位 1% は 3 回（2.5 を四捨五入）
    h = R.hit_sign(x)
    assert h["n"] == 250 and h["k"] == 3 and h["mean"] == pytest.approx((0.249 + 0.5) / 250) and h["trim"] == pytest.approx(0.001) and h["sign"] is True
    assert [R.hit_sign(np.full(n, 0.001))["k"] for n in (1, 30, 149, 150, 249, 250, 1000, 1049, 1050)] == [1, 1, 1, 2, 2, 3, 10, 10, 11]
    even = R.hit_sign(np.full(1000, 0.002))
    assert even["trim"] == pytest.approx(0.002) and even["sign"] is False
    loss = R.hit_sign(np.r_[np.full(99, -0.01), 0.5])                     # 全部の平均が 0 以下なら、印は付けない（頼る利益が無い）
    assert loss["mean"] < 0 and loss["trim"] == pytest.approx(-0.01) and loss["sign"] is False
    assert R.hit_sign(np.r_[np.full(99, -1 / 1024), 99 / 1024])["mean"] == 0 and R.hit_sign(np.r_[np.full(99, -1 / 1024), 99 / 1024])["sign"] is False
    half = R.hit_sign(np.r_[np.full(99, 1 / 1024), 101 / 1024])           # 除いた平均が、全部の平均のちょうど半分: 「半分未満」ではない
    assert half["mean"] == 2 / 1024 and half["trim"] == 1 / 1024 and half["sign"] is False
    assert R.hit_sign(np.r_[np.full(99, 1 / 1024), 102 / 1024])["sign"] is True
    rev = R.hit_sign(x[::-1])                                             # 並びには、よらない
    assert rev["k"] == 3 and rev["trim"] == pytest.approx(0.001) and rev["sign"] is True
    one, none = R.hit_sign(np.array([0.01])), R.hit_sign(np.array([]))
    assert one["n"] == 1 and one["k"] == 1 and np.isnan(one["trim"]) and one["sign"] is False             # 除くと 1 回も残らない: 印は付けない
    assert none["n"] == 0 and np.isnan(none["mean"]) and np.isnan(none["trim"]) and none["sign"] is False


def test_the_inspection_reads_the_two_days_of_each_statement_against_the_universe():
    open_, close = TR.plain(300, 6, 0, start="2009-01-05")
    pit = TR.mask(close, True)
    pit.iloc[:, 0] = False
    w = TR.make(open_, close, pit=pit, dividends=False)
    s = int(np.flatnonzero(w.skip)[0])
    st = _st([(50, 0), (100, 1), (s - 1, 2), (s, 3), (150, 4), (150, 5), (s + 1, 5)])   # 会社 2: 次の日が除く日。会社 3: t0 も次の日も除く日。会社 5 の 2 つ目: 買う日が除く日（帳に入らない）
    e = R.eligible(w, w.pit).to_numpy()
    a = R.straddle_arm(w, st, e, draws=0)
    assert int(a["buy"].sum()) == 6 and int(a["sel"].sum()) == 5
    r0, b = np.nan_to_num(w.r), R.bench(w.r, e)
    want = [r0[100, 1] + r0[101, 1] - b[100] - b[101], r0[s - 1, 2] - b[s - 1], 0.0,
            r0[150, 4] + r0[151, 4] - b[150] - b[151], r0[150, 5] + r0[151, 5] - b[150] - b[151]]
    np.testing.assert_allclose(R.straddle_excess(w, a), want, atol=1e-15)  # 帳に入った決算だけ（会社 → 買う日の順）。除く日の値動きは数えない
    got = R.big_hits(w, a)
    assert got == R.hit_sign(R.straddle_excess(w, a)) and got["n"] == 5 and got["k"] == 1 and got["mean"] == pytest.approx(np.mean(want))
    assert got["trim"] == pytest.approx(np.sort(want)[:4].mean())
    assert len(R.straddle_excess(w, R.straddle_arm(w, _st([]), e, draws=0))) == 0


def test_a_block_keeps_a_candidate_out_of_the_money_talk():
    plain = R.outcome("使えそう", "通る", "使えそう")
    o = R.outcome("使えそう", "通る", "使えそう", blocks=("点検で印が出た", "もう 1 つ"))
    assert plain["row"] == o["row"] == "候補" and plain["money"] and not o["money"] and o["text"] == plain["text"] + "。点検で印が出た。もう 1 つ"
    for verdict, check, want in (("まだ判断できない", "通る", "続ける"), ("使えそう", "判定できない", "確認できない")):
        o = R.outcome(verdict, check, "使えそう", blocks=("点検で印が出た",))
        assert o["row"] == want and not o["money"] and o["text"].endswith("。点検で印が出た")
    for verdict, check, control in (("使えない", "通らない", "使えない"), ("使えそう", "通らない", "使えそう"), ("判定できない", "通る", "使えそう")):
        o = R.outcome(verdict, check, control, blocks=("点検で印が出た",))
        assert "点検で印が出た" not in o["text"] and o == R.outcome(verdict, check, control)             # 自分で閉じた行・判定しない行には、足さない
    both = R.outcome("使えそう", "通る", "使えそう", unclipped_mean=-0.01, blocks=("点検で印が出た",))
    assert "切り捨てに頼った利益" in both["text"] and both["text"].endswith("。点検で印が出た") and not both["money"]


# --------------------------------------------------------------------------- 判定（8.8 の 64〜66）
def _loose(monkeypatch, events: int = 200, check: int = 40) -> None:
    """決まりの数を、作った世界に合わせて小さくする。"""
    monkeypatch.setattr(R, "J7_MIN_EVENTS", events)
    monkeypatch.setattr(R, "J7_MIN_CHECK", check)


def test_the_straddle_test_judges_both_versions_with_two_checks_and_an_inspection(monkeypatch):
    _loose(monkeypatch)
    w, t, st = _world(quiet_tail=45)
    w = _bump(w, _pairs(st), 0.012)
    out = R.straddle_test(w, t, 109, draws=20)
    e_pit, e_now = R.eligible(w, w.pit).to_numpy(), R.eligible(w, w.now).to_numpy()
    pit, con = (R.straddle_arm(w, st, e, 20) for e in (e_pit, e_now))
    d, n = pit["d"], len(pit["d"])
    split = f"{d.index[n // 2]:%Y-%m}-01"
    assert n == 37 and out["split"] == split == "2010-03-01" and int((d.index < split).sum()) == 18 and int((d.index >= split).sum()) == 19
    assert out["pit"] == R.verdicts(d, pit["placebo"], 109, split) and out["control"] == R.verdicts(con["d"], con["placebo"], 109, split)
    assert out["pit"]["threshold"] == R.expected_max_z(109) and out["pit"]["mean"] != out["control"]["mean"]
    names = R.straddle_names_check(w, st, e_pit, 20)
    period = R.period_check(pit, w.index, "2008-07-01", "2009-10-01", 40)
    assert out["check"] == {"status": "通る", "parts": {"names": names, "period": period}}
    assert names["status"] == period["status"] == "通る" and period["months"] == 13 and 40 <= period["events"] < pit["events"]
    assert period["events"] == int(pit["sel"][np.asarray(w.index < "2009-10-01")].sum())                 # 数えるのは、買う日がその期間に入る決算
    assert out["hits"] == R.big_hits(w, pit) and out["hits"]["sign"] is False and out["hits"]["n"] == pit["events"]
    month = lambda s: ST.month_sum(s[s.index <= pit["end"]])
    np.testing.assert_equal(out["refs"], R.references(w, pit, weights=R.straddle_book, start=pit["start"], monthly=month))
    assert out["refs"]["unclipped"]["n"] == out["refs"]["last_days"]["n"] == n                           # 参考の列も、最後の売る日まで
    assert out["refs"]["last_days"]["mean"] == pytest.approx(float(d.mean())) and out["refs"]["big"]["held"] == int((R.straddle_weights(pit["sel"]) > 0).sum())
    assert out["facts"] == {"start": pit["start"], "end": pit["end"], "events": pit["events"], "control_events": con["events"], "draws": 20}
    assert pit["end"] < w.index[-30] and con["events"] != pit["events"]
    for key in ("verdict", "verdict_first"):
        assert out["rows"][key] == R.outcome(out["pit"][key], "通る", out["control"][key], unclipped_mean=out["refs"]["unclipped"]["mean"])
    assert out["pit"]["verdict_first"] == "使えそう" and out["rows"]["verdict_first"]["row"] == "候補" and out["rows"]["verdict_first"]["money"]
    assert out["gross"] == pit["real"] and out["d"].equals(d) and out["bias"] == R.bias(con["d"], d) and "first_only" not in out
    flat = R.straddle_test(_world(quiet_tail=45)[0], t, 109, draws=20)    # 何も足さない世界: 発表をまたいでも、利益は無い
    assert flat["pit"]["verdict_first"] == "使えない" and flat["check"]["status"] != "通る" and flat["rows"]["verdict_first"]["closed"]


def test_the_straddle_test_gives_no_numbers_when_statements_or_months_are_too_few(monkeypatch):
    assert (R.J7_MIN_EVENTS, R.J7_MIN_MONTHS, R.J7_MIN_CHECK, R.J7_DRAWS, R.J7_START, R.J7_UNUSED_END) == (1000, 36, 300, 200, "2008-07-01", "2009-10-01")
    w, t, st = _world()
    a = R.straddle_arm(w, st, R.eligible(w, w.pit), draws=0)
    n, m = a["events"], len(a["d"])
    assert n < 1000 and m == 37
    short = {"skipped": f"数が足りない（判定しない。8.8 の 64）: 決算 {n:,} 回・37 か月（最低 1,000 回・36 か月）。成績は出さない・試した数に入れない"}
    assert R.straddle_test(w, t, 109, draws=3) == short
    monkeypatch.setattr(R, "J7_MIN_EVENTS", n)
    assert "skipped" not in R.straddle_test(w, t, 109, draws=3)           # ちょうど足りれば、判定する
    monkeypatch.setattr(R, "J7_MIN_MONTHS", 38)
    assert R.straddle_test(w, t, 109, draws=3) == {"skipped": f"数が足りない（判定しない。8.8 の 64）: 決算 {n:,} 回・37 か月（最低 {n:,} 回・38 か月）。"
                                                              "成績は出さない・試した数に入れない"}
    monkeypatch.setattr(R, "J7_MIN_MONTHS", 37)
    assert "skipped" not in R.straddle_test(w, t, 109, draws=3)
    monkeypatch.setattr(R, "J7_MIN_EVENTS", n + 1)
    assert "skipped" in R.straddle_test(w, t, 109, draws=3)
    nobody = replace(w, pit=TR.mask(w.close))
    assert R.straddle_test(nobody, t, 109, draws=3)["skipped"].startswith("数が足りない（判定しない。8.8 の 64）: 決算 0 回・0 か月（")


def test_a_sign_of_a_few_big_hits_keeps_the_straddle_test_out_of_the_money_talk(monkeypatch):
    _loose(monkeypatch)
    w, t, st = _world()
    w = _bump(w, _pairs(st), 0.012)
    plain = R.straddle_test(w, t, 109, draws=20)
    assert plain["rows"]["verdict_first"]["money"] and "大当たり" not in plain["rows"]["verdict_first"]["text"]
    real = R.big_hits
    monkeypatch.setattr(R, "big_hits", lambda *a: {**real(*a), "sign": True})
    out = R.straddle_test(w, t, 109, draws=20)
    for key in ("verdict", "verdict_first"):
        row = out["rows"][key]
        assert row["row"] == plain["rows"][key]["row"] and not row["money"] and out["pit"][key] == plain["pit"][key]   # 判定は変えない
        assert row["text"] == plain["rows"][key]["text"] + "。" + R.J7_BLOCK and "少額の本番は勧めない" in R.J7_BLOCK and "大当たり頼み" in R.J7_BLOCK
    assert out["hits"]["sign"] is True


def test_the_straddle_test_stands_without_a_control_version(monkeypatch):
    _loose(monkeypatch)
    w, t, st = _world()
    w = replace(_bump(w, _pairs(st), 0.012), now=TR.mask(w.close))        # 今の一覧の会社が 1 社も無い: 対照の版は作れない
    out = R.straddle_test(w, t, 109, draws=20)
    assert out["control"]["verdict_first"] == "判定できない" and out["facts"]["control_events"] == 0 and out["bias"]["n"] == 0
    assert out["pit"]["verdict_first"] == "使えそう" and out["check"]["parts"]["names"]["events"] == out["facts"]["events"]   # 全部が「使っていない会社」


def test_the_straddle_test_reads_the_statements_and_the_universe_by_the_rules(monkeypatch):
    _loose(monkeypatch)
    w, t, st = _world()
    e = R.eligible(w, w.pit).to_numpy()
    base = R.straddle_test(w, t, 109, draws=3)["facts"]
    assert base["events"] == R.straddle_arm(w, st, e, 0)["events"]
    used = st[(st["drop"] == "") & (st["j"] >= 10)].iloc[::30]            # 帳に入る決算短信のいくつかに、3 週間後の「2 つ目」（訂正とみなす開示）を足す
    again = t.merge(used[["code", "date"]], on=["code", "date"]).assign(date=lambda x: x["date"] + pd.Timedelta(days=21), sec=41400.0)
    t2 = pd.concat([t, again], ignore_index=True)
    read = R.straddle_arm(w, F.statements(F.events(t2, corrections=True), w.index, w.close.columns), e, 0)["events"]
    assert len(again) >= 8 and read > base["events"]                      # 訂正も読めば、決算が増える世界
    assert R.straddle_test(w, t2, 109, draws=3)["facts"] == base          # 訂正とみなした開示は、使わない（8.8 の 63）
    open2, close2 = w.open.copy(), w.close.copy()
    gone = st[(st["drop"] == "") & (st["j"] >= 30)].iloc[5::25]           # 対象にも今の一覧にも入っている会社の決算のいくつかで、買う日の値段を無くす
    for t0, j in zip(gone["t0"], gone["j"]):
        open2.iloc[t0 - 1, j] = close2.iloc[t0 - 1, j] = np.nan
    w2 = TR.make(open2, close2, pit=w.pit, now=w.now)
    f2 = R.straddle_test(w2, t, 109, draws=3)["facts"]
    count = lambda member: R.straddle_arm(w2, st, member, 0)["events"]
    assert len(gone) >= 5 and f2["events"] == count(R.eligible(w2, w2.pit)) < count(w2.pit)                # 買う日に売買できない会社の決算は、入れない
    assert f2["control_events"] == count(R.eligible(w2, w2.now)) < count(w2.now)                           # 対照の版も同じ


def test_the_two_halves_of_the_straddle_test_split_the_months_evenly(monkeypatch):
    _loose(monkeypatch)
    monkeypatch.setattr(R, "J7_MIN_MONTHS", 30)
    w, t, _ = _world(quiet_tail=60)                                       # 月の数が偶数（34）になる世界
    out = R.straddle_test(w, t, 109, draws=3)
    d = out["d"]
    assert len(d) == 34 and out["split"] == "2010-02-01" and int((d.index < out["split"]).sum()) == int((d.index >= out["split"]).sum()) == 17


def test_the_two_checks_of_the_straddle_test_are_read_together(monkeypatch):
    _loose(monkeypatch)
    w, t, st = _world()
    w = _bump(w, _pairs(st), 0.012)
    base = R.straddle_test(w, t, 109, draws=20)
    assert base["check"]["parts"]["names"]["status"] == base["check"]["parts"]["period"]["status"] == "通る"
    e = R.eligible(w, w.pit).to_numpy()
    zero = R.straddle_test(w, t, 109, draws=0)                            # 偶然との比べを 1 回もしなければ、どちらの確認も「判定できない」
    pit0 = R.straddle_arm(w, st, e, 0)
    assert zero["check"] == {"status": "判定できない", "parts": {"names": R.straddle_names_check(w, st, e, 0),
                                                              "period": R.period_check(pit0, w.index, "2008-07-01", "2009-10-01", 40)}}
    assert zero["check"]["parts"]["names"]["share"] is None and zero["check"]["parts"]["names"]["status"] == "判定できない" and zero["facts"]["draws"] == 0
    real_names, real_period = R.straddle_names_check, R.period_check
    for one, two, want in (("通る", "通らない", "通らない"), ("通らない", "通る", "通らない"), ("通る", "判定できない", "判定できない"), ("判定できない", "通る", "判定できない")):
        monkeypatch.setattr(R, "straddle_names_check", lambda *a, s=one, **k: {**real_names(*a, **k), "status": s})
        monkeypatch.setattr(R, "period_check", lambda *a, s=two, **k: {**real_period(*a, **k), "status": s})
        out = R.straddle_test(w, t, 109, draws=20)
        assert out["check"]["status"] == want and (out["check"]["parts"]["names"]["status"], out["check"]["parts"]["period"]["status"]) == (one, two)
        for key in ("verdict", "verdict_first"):
            assert out["rows"][key] == R.outcome(out["pit"][key], want, out["control"][key], unclipped_mean=out["refs"]["unclipped"]["mean"])
        assert out["rows"]["verdict_first"]["row"] != base["rows"]["verdict_first"]["row"] == "候補"


def test_the_reference_columns_of_the_straddle_test_keep_the_period_of_its_book(monkeypatch):
    _loose(monkeypatch, events=50, check=10)
    monkeypatch.setattr(R, "J7_MIN_MONTHS", 12)
    w, t, st = _world()
    div = pd.DataFrame({"code": [w.close.columns[40]], "ex_date": [w.index[300]], "amount": [float(w.close.iloc[299, 40]) * 0.01]})
    alt = TR.make(w.open, w.close, pit=w.pit, now=w.now, ret=S.returns(w.open, w.close, w.close, div), dividends=False)   # 配当金のデータはあるが、代わりの主で数える世界
    e = R.eligible(alt, alt.pit).to_numpy()
    _, buy, sel = R.straddle_entries(alt, st, e)
    b0 = int(np.flatnonzero((buy & ~sel).any(axis=1))[0])                 # 買う日が除く日に当たって、入れなかった最初の決算
    monkeypatch.setattr(R, "J7_START", f"{alt.index[b0]:%Y-%m-%d}")       # その日から始める: 配当込みの数え方なら、この決算から帳が始まる
    out = R.straddle_test(alt, t, 109, draws=3)
    pit = R.straddle_arm(alt, st, e, 3)
    assert pit["start"] > alt.index[b0] == pd.Timestamp(R.J7_START) and out["facts"]["start"] == pit["start"]
    month = lambda x: ST.month_sum(x[x.index <= pit["end"]])
    paid = replace(alt, dividends=True)
    want = R.reference_d(alt, pit, rule=paid, weights=R.straddle_book, start=pit["start"], monthly=month)
    early = R.reference_d(alt, pit, rule=paid, weights=R.straddle_book, start=R.J7_START, monthly=month)
    other = out["refs"]["other_dividends"]
    assert other["n"] == len(want) and other["mean"] == pytest.approx(float(want.mean()))                  # 参考の列も、判定の帳の期間（最初の買う日〜最後の売る日）で数える
    assert float(early.mean()) != pytest.approx(float(want.mean()), rel=1e-6)


# --------------------------------------------------------------------------- 通しの計算・報告（8.7 の 8）
def _straddle_study(monkeypatch, amount: float = 0.012):
    """通しの計算の世界（2017-07〜2018-10。対象 90 社・今の一覧は別の 90 社）に、作った決算短信を足す。決まりの数と日付は、この世界に合わせて動かす。"""
    for name, value in (("J7_MIN_EVENTS", 100), ("J7_MIN_MONTHS", 10), ("J7_MIN_CHECK", 20), ("J7_START", "2017-08-01"),
                        ("J7_UNUSED_END", "2018-01-01"), ("J7_UNUSED", "作った期間")):
        monkeypatch.setattr(R, name, value)
    w = TR._study_world()
    t = TS._quarterly(w, 3)
    st = F.statements(F.events(t), w.index, w.close.columns)
    return _bump(w, _pairs(st), amount), t, st


def test_the_study_adds_the_straddle_test_under_plan_a(monkeypatch):
    w, t, _ = _straddle_study(monkeypatch)
    seen, real = [], R.straddle_test

    def spy(*a, **k):
        seen.append((a[2:], k))
        return real(*a, **k)

    monkeypatch.setattr(R, "straddle_test", spy)
    said: list = []
    args = {"scorer": TR._scorer(0.03), "flips": 200, "log": said.append}
    res = R.study(w, 103, 6, "first", True, draws=20, fins=(t, TE.INFO), **args)
    assert list(res["tests"]) == ["S-M2", "S-F1", "S-M2b", "S-E1", "S-J7"] and res["done"][-1] == "S-J7" and any("S-J7" in x for x in said)
    assert seen == [((109, 20), {})]                                      # 線は、計画した最後の数。ずらす回数は、渡した数（決まりの 200 回まで）
    j, want = res["tests"]["S-J7"], real(w, t, 109, 20)
    for key in ("pit", "control", "check", "hits", "refs", "facts", "rows", "bias", "gross", "split"):
        np.testing.assert_equal(j[key], want[key])
    assert j["d"].equals(want["d"]) and set(j) == set(want) and j["split"] != R.SPLIT and R.LABELS["S-J7"] == "決算の発表をまたいで 2 日持つ"
    series = {n: res["tests"][n]["d"] for n in res["done"] if res["tests"][n]["pit"]["n"] >= 3}
    cuts = {n: res["tests"][n]["split"] for n in series}
    assert "S-J7" in series and cuts["S-J7"] == j["split"]
    assert res["chance"] == R.W.chance(sum(res["tests"][n]["pit"]["pass3"] for n in series), R.flip_counts(series, cuts, n=200))
    assert (R.flip_counts(series, cuts, n=200) != R.flip_counts({n: d for n, d in series.items() if n != "S-J7"}, cuts, n=200)).any()   # S-J7 も数に入る
    monkeypatch.setattr(R, "J7_DRAWS", 7)
    monkeypatch.setattr(R, "straddle_test", lambda *a, **k: seen.append((a[2:], k)) or {"skipped": "数が足りない"})
    few = R.study(w, 103, 6, "first", True, draws=20, fins=(t, TE.INFO), **args)
    assert seen[-1] == ((109, 7), {}) and few["tests"]["S-J7"] == {"skipped": "数が足りない"}              # ずらす回数は、決まりの数を超えない
    assert "S-J7" not in few["done"] and few["trials"] == 109 and few["threshold"] == res["threshold"]    # 判定しなくても、線は下げない
    n = len(seen)
    off = R.study(w, 103, 4, "first", False, draws=5, fins=(t, TE.INFO), **args)
    assert off["tests"]["S-J7"] == {"skipped": "8.5 の案 B（足さない）なので、計算しない"} == off["tests"]["S-M2b"] and len(seen) == n
    no = R.study(w, 103, 6, "first", True, draws=5, fins="財務の表を作れなかった理由", **args)
    assert no["tests"]["S-J7"] == {"skipped": "作れない（財務を使えない。8.2 の 6。試した数に入れない）: 財務の表を作れなかった理由"} and len(seen) == n
    assert list(no["tests"]) == ["S-M2", "S-F1", "S-M2b", "S-E1", "S-J7"]
    assert R.study(w, 103, 4, "first", False, draws=5, fins="理由", **args)["tests"]["S-J7"] == off["tests"]["S-J7"]   # 案 B なら、財務が無くても「足さない」
    assert "S-J7" not in R.study(w, 103, 6, "first", True, draws=5, **args)["tests"] and len(seen) == n     # 財務を渡さなければ、数えない
    assert "S-J7" not in R.study(w, 103, 4, "first", False, draws=5, **args)["tests"]                       # 案 B でも同じ


def test_the_report_shows_the_straddle_test_with_its_two_checks_and_its_inspection(monkeypatch):
    w, t, _ = _straddle_study(monkeypatch)
    res = R.study(w, 103, 6, "first", True, scorer=TR._scorer(0.03), draws=20, flips=100, log=TR.quiet, fins=(t, TE.INFO))
    j = res["tests"]["S-J7"]
    text = R.report(res)
    head, one, two, three, _ = text.split("\n## ")
    assert "nan" not in text and "None" not in text and "NaT" not in text
    f = j["facts"]
    assert (f"- S-J7 の判定の期間は {f['start']:%Y-%m-%d}〜{f['end']:%Y-%m-%d}（最初の買う日〜最後の売る日）、前半・後半の境は {j['split'][:7]}（月の数で半分）。"
            f"決算 {f['events']:,} 回（対照の版 {f['control_events']:,} 回）。偶然との比べは、同じ会社・同じ四半期の中で日をずらす 20 回") in head
    assert f["events"] >= 100 and f["control_events"] != f["events"] and "（S-M2・S-F1・S-M2b・S-E1・S-J7）" in head
    cells = [x.strip() for x in next(x for x in one.splitlines() if x.startswith("| S-J7（決算の発表をまたいで 2 日持つ）")).strip("|").split("|")]
    v = j["pit"]
    assert cells[1] == f"**{v['verdict_first']}**" and cells[2] == v["verdict"] and cells[3] == str(v["n"]) and len(cells) == 12
    assert cells[4] == f"{v['mean'] * 100:+.2f}%（{v['mean'] * 1200:+.1f}%）" and cells[9] == f"{v['placebo'] * 100:.1f}%"
    assert cells[10] == j["check"]["status"] and cells[11] == j["control"]["verdict_first"]
    c, h = j["check"], j["hits"]
    names, period = c["parts"]["names"], c["parts"]["period"]
    line = lambda x: (f"決算 {x['events']:,} 回（最低 20）・{x['months']} か月。月の平均 {x['mean'] * 100:+.2f}%（プラスが要る）、"
                      f"コストの前の「帳 − 比べる相手」（1 日あたり）{x['real'] * 100:+.3f}%、でたらめより良い割合 {x['share'] * 100:.1f}%（線 95%）")
    assert f"  - 確認（2 つを 1 つの言葉にしたもの。8.8 の 65）: **{c['status']}**\n" in one
    assert f"    - 使っていない会社（買う日に、今の 490 社に入っていない会社の決算だけの帳）: **{names['status']}** — " + line(names) + "\n" in one
    assert f"    - 使っていない期間（作った期間）: **{period['status']}** — その期間の" + line(period) + "\n" in one
    assert names["events"] >= 20 and period["events"] >= 20 and names["events"] != period["events"] and names["months"] != period["months"]
    sign = (f" — 決算 {h['n']:,} 回の、2 日の「株 − 比べる相手」（コストの前）の平均 {h['mean'] * 100:+.3f}%・"
            f"上位 1%（{h['k']} 回）を除いた平均 {h['trim'] * 100:+.3f}%（除いた平均が、全部の平均の半分未満なら、印あり）\n")
    assert "  - 点検（少数の大当たり頼み。8.8 の 66）: **印なし**" + sign in one and h["sign"] is False and h["k"] >= 1
    assert f"S-J7 {j['gross'] * 100:+.3f}%" in one and "| S-J7 |" in two and "\n- S-J7\n" in three
    assert "今の 490 社に入っていない会社の株だけ" in one and "使っていない期間（2008-07〜2016-09）での確認" in one   # ほかの検証の確認の書き方は、今までのまま
    row_ = j["rows"]["verdict_first"]
    assert f"- **S-J7 → {row_['row']}**: {row_['text']}" in one
    j["hits"] = {**h, "sign": True}
    assert "  - 点検（少数の大当たり頼み。8.8 の 66）: **印あり**" + sign in R.report(res)
    gone = R.report({**res, "tests": {**res["tests"], "S-J7": {"skipped": "8.5 の案 B（足さない）なので、計算しない"}}, "done": res["done"][:-1]})
    assert "- **S-J7（決算の発表をまたいで 2 日持つ）: 計算していない** — 8.5 の案 B（足さない）なので、計算しない" in gone
    assert "S-J7 の判定の期間" not in gone and "| S-J7" not in gone and "点検（少数の大当たり頼み" not in gone


# --------------------------------------------------------------------------- 予行（8.8 の 67。数だけ）
def _straddle_part(lines: list[str]) -> list[str]:
    return lines[lines.index(R.STRADDLE_HEAD) + 1:]


def test_the_rehearsal_counts_the_statements_without_looking_at_prices(tmp_path):
    """TE._fins_files の世界: 決算短信は 13（A・B・D・E・F の 1/10 と 2/6〈F は 3/1〉、B の 3/1 の 2 つ目、B・C の 3/15 の本決算）。

    S-J7 の決算は 4 つ: A（13:00 の開示 → 2/6 が t0、買う日は 2/5）・B（2/6 の 15:00 → 買う日 2/6）・F（3/1 の 15:00 → 買う日 3/1）・B（3/15 の 11:00 → 買う日 3/14）。
    1 月は、まだ一覧が無い。D は 2 月は対象の外。C は、もう売買できない。E は、表に無い。
    """
    root, uni = TE._fins_files(tmp_path)
    lines, warns = R.rehearse(root, universe=uni)
    assert lines.index(R.STRADDLE_HEAD) > lines.index(R.SMALL_HEAD) > lines.index(R.EVENT_HEAD) and "値動きの成績は出さない" in R.STRADDLE_HEAD
    assert _straddle_part(lines) == [
        ("- 決算短信（本決算・第 1〜第 3 四半期）: 13。使わないもの: 訂正とみなした 1・決算期が読めない 0・時刻が無い 0・表に無い会社 2・"
         "前後の取引の日が表に無い 0・同じ会社・同じ日の 2 つ目 0。使えるもの: 10"),
        "- 使える決算短信の開示の時刻: 引けより前 2（その日が、値段に入る最初の日）・引けちょうどから後 8（次の取引の日）。引けは、2024-11-05 の前は 15:00、その日から 15:30",
        ("- S-J7 の決算（買う日に、その時点の対象で売買できる会社。買う日が 2008-07〜）: 4（1,000 以上が要る）。年ごと: 2024 4。"
         "ほかに、買う日が除く日に当たって入れない決算 0（配当金のデータを使えるときは、入る）"),
        "- そのうち、買う日に、今の 490 社に入っていない会社の決算: 1（300 以上が要る）",
        "- 使っていない期間（2008-07〜2009-09）: このデータに、その期間の日は無い（無料の試しでは当たり前）",
        "- 対照（今の 490 社）の決算: 3。期間（最初の買う日〜最後の売る日）: 2024-02-05〜2024-03-18・月の数 2（36 以上が要る。無料の試しでは、届かないのが当たり前）",
    ]
    assert not any("S-J7" in x or "時刻の無い" in x or "決算をまたぐ" in x for x in warns)


def test_the_rehearsal_follows_the_dates_of_the_rules_and_the_excluded_days(tmp_path, monkeypatch):
    fy = "2025-03-31"
    extra = [row("2024-03-26", Q1, fy=fy, fnp=5, code=TE.T_B, time="11:00:00"),      # B: 買う日は 3/25（3 月の最後の 5 営業日 ＝ 除く日）
             row("2024-03-27", Q1, fy=fy, fnp=5, code="10010"),                      # A: 3/27 の 15:00 → t0 は 3/28、買う日は 3/27（除く日）
             row("2024-03-28", Q1, fy=fy, fnp=5, code="130A0"),                      # F: t0 は 3/29（表の最後の日。売る日が無い）
             row("2024-02-26", Q1, fy="2024-12-31", fnp=5, code="10030", time="11:00:00"),   # C: 2 月の一覧には入っているが、2/20 を最後に値段が無い（買う日に売買できない）
             row("2024-03-26", Q1, fy=fy, fnp=5, code="10040", time="11:00:00")]     # D（今の一覧に無い会社）: 買う日は 3/25（除く日）
    root, uni = TE._fins_files(tmp_path, extra=extra)
    part = _straddle_part(R.rehearse(root, universe=uni)[0])
    assert part[0].endswith("決算短信（本決算・第 1〜第 3 四半期）: 18。使わないもの: 訂正とみなした 1・決算期が読めない 0・時刻が無い 0・表に無い会社 2・"
                            "前後の取引の日が表に無い 1・同じ会社・同じ日の 2 つ目 0。使えるもの: 14")
    assert part[1].startswith("- 使える決算短信の開示の時刻: 引けより前 5（") and "引けちょうどから後 9（" in part[1]
    assert ": 4（1,000 以上が要る）。年ごと: 2024 4。ほかに、買う日が除く日に当たって入れない決算 3（" in part[2]
    assert part[3] == "- そのうち、買う日に、今の 490 社に入っていない会社の決算: 1（300 以上が要る）"   # 除く日に当たって入れない D の決算は、ここにも数えない
    assert part[5].startswith("- 対照（今の 490 社）の決算: 3。期間（最初の買う日〜最後の売る日）: 2024-02-05〜2024-03-18・月の数 2（")
    with_c = tmp_path / "universe_c.csv"
    with_c.write_text("ticker\n1001.T\n1002.T\n1003.T\n")              # 今の一覧に C も入れる: 買う日に値段の無い C の決算は、対照にも入らない
    assert _straddle_part(R.rehearse(root, universe=with_c)[0])[5].startswith("- 対照（今の 490 社）の決算: 3。")
    monkeypatch.setattr(R, "J7_START", "2024-02-06")                      # 買う日が、始まりの日より前の決算（A の 2/5）は入れない。始まりの日ちょうど（B の 2/6）は入る
    monkeypatch.setattr(R, "J7_UNUSED_END", "2024-03-02")
    monkeypatch.setattr(R, "J7_UNUSED", "作った期間")
    monkeypatch.setattr(R, "J7_MIN_EVENTS", 3)
    monkeypatch.setattr(R, "J7_MIN_CHECK", 2)
    monkeypatch.setattr(R, "J7_MIN_MONTHS", 5)
    part = _straddle_part(R.rehearse(root, universe=uni)[0])
    assert "買う日が 2024-02〜）: 3（3 以上が要る）。年ごと: 2024 3。" in part[2]
    assert part[3] == "- そのうち、買う日に、今の 490 社に入っていない会社の決算: 1（2 以上が要る）"
    assert part[4] == "- 使っていない期間（作った期間）の決算: 2（2 以上が要る）"          # B（買う日 2/6）と F（買う日 3/1）
    assert part[5].startswith("- 対照（今の 490 社）の決算: 2。期間（最初の買う日〜最後の売る日）: 2024-02-06〜2024-03-18・月の数 2（5 以上が要る。")
    monkeypatch.setattr(R, "J7_UNUSED_END", "2024-03-28")                 # 除く日（3/25〜）に当たって入れない決算は、ここにも数えない（足すのは、B の 3/14 だけ）
    assert _straddle_part(R.rehearse(root, universe=uni)[0])[4] == "- 使っていない期間（作った期間）の決算: 3（2 以上が要る）"
    monkeypatch.setattr(R, "J7_UNUSED_END", "2024-03-01")                 # 終わりの日は入れない
    assert _straddle_part(R.rehearse(root, universe=uni)[0])[4] == "- 使っていない期間（作った期間）の決算: 1（2 以上が要る）"
    monkeypatch.setattr(R, "J7_START", "2024-03-15")                      # 1 つも無いとき
    part = _straddle_part(R.rehearse(root, universe=uni)[0])
    assert "買う日が 2024-03〜）: 0（3 以上が要る）。年ごと: –。" in part[2] and part[5].startswith("- 対照（今の 490 社）の決算: 0。期間（最初の買う日〜最後の売る日）: –・月の数 0（")
    assert part[4] == "- 使っていない期間（作った期間）: このデータに、その期間の日は無い（無料の試しでは当たり前）"   # 始まりの日より前の日しか無い


def test_the_rehearsal_does_not_count_the_month_of_a_first_buy_day_at_a_month_end(tmp_path, monkeypatch):
    first = [row("2024-03-01", Q1, fy="2025-03-31", fnp=5, code="10010", time="11:00:00")]   # A: 3/1 の 11:00 → t0 は 3/1、買う日は 2/29（2 月の最後の取引の日）
    root, uni = TE._fins_files(tmp_path, extra=first)
    monkeypatch.setattr(R, "J7_START", "2024-02-29")
    part = _straddle_part(R.rehearse(root, universe=uni)[0])
    assert "買う日が 2024-02〜）: 3（1,000 以上が要る）。年ごと: 2024 3。" in part[2]           # A（買う日 2/29）・F（3/1）・B（3/14）
    assert part[5].startswith("- 対照（今の 490 社）の決算: 2。期間（最初の買う日〜最後の売る日）: 2024-02-29〜2024-03-18・月の数 1（")   # 買った日だけの 2 月は、月の数に入れない


def test_the_rehearsal_counts_the_months_as_the_book_does():
    open_, close = TR.plain(120, 6, 0, start="2009-01-05")
    w = TR.make(open_, close)
    m = int(np.flatnonzero(w.index.month[:-1] != w.index.month[1:])[2])   # ある月の、最後の取引の日
    t = F.table(pd.DataFrame([row(f"{w.index[m]:%Y-%m-%d}", Q1, fy="2010-03-31", fnp=5, code=w.close.columns[2], time="11:00:00")]).astype(str))
    lines, warns = R.straddle_counts(w, t)
    a = R.straddle_arm(w, F.statements(F.events(t), w.index, w.close.columns), R.eligible(w, w.pit), draws=0)
    assert a["events"] == 1 and (a["start"], a["end"]) == (w.index[m - 1], w.index[m + 1]) and len(a["d"]) == 2   # 売る日は、次の月の最初の取引の日。表は、その後も続く
    assert f"期間（最初の買う日〜最後の売る日）: {w.index[m - 1]:%Y-%m-%d}〜{w.index[m + 1]:%Y-%m-%d}・月の数 2（" in lines[5] and not warns
    assert m + 30 < len(w.index) and w.index[m + 1].month != w.index[m].month


def test_the_rehearsal_warns_when_many_statements_have_no_time(tmp_path, monkeypatch):
    late = [row("2024-03-18", Q1, fy="2025-03-31", fnp=5, code=TE.T_B, time="")]       # 時刻の無い決算短信が 1 つ（残りの 13 のうち）
    root, uni = TE._fins_files(tmp_path / "a", extra=late)
    lines, warns = R.rehearse(root, universe=uni)
    assert "決算短信（本決算・第 1〜第 3 四半期）: 14。使わないもの: 訂正とみなした 1・決算期が読めない 0・時刻が無い 1・" in _straddle_part(lines)[0]
    want = ("⚠ 時刻の無い決算短信が、残りの決算短信（訂正とみなしたもの・決算期の読めないものを除く 13）の 5% より多い: 1"
            "（引けの前か後かが分からず、S-J7 に使えない。8.8 の 63。計算の前に、指令役が見る）")
    assert [x for x in warns if "時刻の無い" in x] == [want]
    monkeypatch.setattr(R, "NO_TIME_MAX", 1 / 13)                         # ちょうどの割合では出さない（線は「より多い」）
    assert (1 / 13) * 13 == 1.0 and not any("時刻の無い" in x for x in R.rehearse(root, universe=uni)[1])
    monkeypatch.setattr(R, "NO_TIME_MAX", 0.0725)                         # 残りの 13 の 7.25% は 0.94（全部の 14 で数えると 1.02 になり、出なくなる）
    assert any("の 7% より多い: 1（" in x for x in R.rehearse(root, universe=uni)[1])
    unread = late + [row("2024-03-18", Q1, fy="", fnp=5, code="10010", time="11:00:00")]   # 決算期の読めない決算短信は、残りに数えない（15 のうち、残りは 13 のまま）
    root, uni = TE._fins_files(tmp_path / "c", extra=unread)
    lines, warns = R.rehearse(root, universe=uni)
    assert "決算短信（本決算・第 1〜第 3 四半期）: 15。使わないもの: 訂正とみなした 1・決算期が読めない 1・時刻が無い 1・" in _straddle_part(lines)[0]
    assert any("を除く 13）の 7% より多い: 1（" in x for x in warns)
    monkeypatch.setattr(R, "NO_TIME_MAX", 0.05)
    root, uni = TE._fins_files(tmp_path / "b", drop=("DiscTime",))        # 時刻の項目が無い: 全部が使えない
    lines, warns = R.rehearse(root, universe=uni)
    part = _straddle_part(lines)
    assert "時刻が無い 12・表に無い会社 0・" in part[0] and part[0].endswith("使えるもの: 0") and "引けより前 0（" in part[1] and "引けちょうどから後 0（" in part[1]
    assert "）: 0（1,000 以上が要る）。年ごと: –。" in part[2] and any("時刻の無い決算短信が、残りの決算短信" in x and "より多い: 12（" in x for x in warns)


def test_the_rehearsal_keeps_the_other_lines_when_the_statements_cannot_be_counted(tmp_path, monkeypatch):
    root, uni = TE._fins_files(tmp_path / "a", drop=("CurFYEn",))         # 財務の表を作れない
    lines, warns = R.rehearse(root, universe=uni)
    assert _straddle_part(lines) == ["- S-J7 の決算は数えない（財務の表を作れなかった。上の ⚠）"] and "延べ 45・会社 3" in "\n".join(lines)
    assert sum("作れない" in x for x in warns) == 1                       # 理由は、予想の引き上げの事象の所に 1 回だけ
    root, uni = TE._fins_files(tmp_path / "b")
    monkeypatch.setattr(R, "straddle_counts", lambda *a: (_ for _ in ()).throw(KeyError("形")))
    lines, warns = R.rehearse(root, universe=uni)
    assert lines[-1] == R.STRADDLE_HEAD and R.SMALL_HEAD in lines and "S-E1 の事象" in "\n".join(lines)     # 思わぬ所で止まっても、ほかの行は残る
    assert any("⚠ 決算をまたぐ形（S-J7）の予行が途中で止まった: KeyError: '形'（test_recheck_straddle.py:" in x for x in warns)
