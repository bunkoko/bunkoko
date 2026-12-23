"""トレンドと株の半年の動き（cfdbot/ax/ushape.py）。docs/arxiv_calc.md 3.5。作った数字だけ。期待する数字は、手か、別に書いた素直な計算で出したもの。"""

import json

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot.ax import ushape as U


def test_the_registered_numbers():
    assert (U.PILLAR_MONTHS, U.INDEX_MONTHS, U.SHIFT, U.MIN_MONTHS, U.SEEN, U.TAIL) == (3, 6, 12, 60, 0.95, 0.2)
    assert U.PILLARS == {"A": "商品のトレンド（今の EA）", "B": "暗号資産のトレンド"}


# --------------------------------------------------------------------------- 月をそろえる
def test_both_windows_end_at_the_same_month():
    m = pd.date_range("2020-01-31", periods=8, freq="ME")
    index = pd.Series([100, 110, 120, 130, 140, 150, 160, 55.0], index=m)
    pillar = pd.Series([1, 2, 4, 8, 16, 32, 64, 128.0], index=m)
    got = U.pairs(pillar, index)
    assert list(got.index) == list(m[6:])
    assert got["x"].tolist() == pytest.approx([160 / 100 - 1, 55 / 110 - 1])
    assert got["y"].tolist() == [16 + 32 + 64, 32 + 64 + 128]


def test_a_month_without_the_pillar_removes_every_window_that_needs_it():
    m = pd.date_range("2020-01-31", periods=12, freq="ME")
    index = pd.Series(np.arange(100.0, 112.0), index=m)
    pillar = pd.Series(1.0, index=m).drop(m[8])
    assert list(U.pairs(pillar, index).index) == [m[6], m[7], m[11]]             # 8 を含む 3 か月は 8・9・10 で終わる
    pillar = pd.Series(1.0, index=m)
    assert list(U.pairs(pillar, index.drop(m[2])).index) == [m[6], m[7], m[9], m[10], m[11]]      # 8 の 6 か月前が無い


# --------------------------------------------------------------------------- 2 次の式
def loop_r2(x, y):
    p = np.polyfit(x, y, 2)
    return 1 - ((y - np.polyval(p, x)) ** 2).sum() / ((y - y.mean()) ** 2).sum(), p[0]


def test_the_fit_is_the_least_squares_parabola():
    g = np.random.default_rng(1)
    x = g.normal(0.05, 0.1, 80)
    for c in (3.0, -3.0):
        y = 0.2 - 0.4 * x + c * x ** 2 + g.normal(0, 0.03, 80)
        got = U.shape(x, y)
        r2, curve = loop_r2(x, y)
        assert got["r2"] == pytest.approx(r2) and got["u"] == (curve > 0) == (c > 0)


def test_luck_counts_every_shift_of_twelve_months_or_more_from_both_ends():
    g = np.random.default_rng(2)
    x, y = g.normal(size=70), g.normal(size=70)
    y = y + 0.1 * x ** 2
    real = loop_r2(x, y)[0]
    others = [loop_r2(np.roll(x, k), y)[0] for k in range(12, 70 - 12 + 1)]
    got = U.shape(x, y)
    assert got["shifts"] == len(others) == 47
    assert got["luck"] == pytest.approx(np.mean([r < real for r in others]))
    assert 0 < got["luck"] < 1


def test_the_three_groups_are_measured_from_the_pillars_own_average_in_its_own_swing():
    x = np.array([5, -9, 1, 2, 3, 4, 9, 0, -8, 8.0])
    y = np.array([0, 3, 0, 0, 0, 0, 1, 0, 5, 1.0])
    s = y.std(ddof=1)                                                           # 平均は 1。悪い 2 つ（−9・−8）の平均 4、良い 2 つ（9・8）の平均 1、残り 0
    assert U.groups(x, y) == pytest.approx([3 / s, -1 / s, 0])


# --------------------------------------------------------------------------- ファイルから
def write(root, months=150, shift=0.0, scale=1.0, crypto=150, yen=True):
    """株の指数・ドル円・柱の月の系列を、本物と同じ形で置く。商品の柱は、株の半年の動きの 2 乗から作る。"""
    g = np.random.default_rng(3)
    m = pd.date_range("2008-01-31", periods=months + 8, freq="ME")
    days = pd.bdate_range("2008-01-01", m[-1] + pd.Timedelta(days=10))
    at = days.searchsorted(m, side="right") - 1
    step = {t: np.exp(np.cumsum(g.normal(-0.001, 0.05, len(m)))) for t in ("^GSPC", "^N225")}
    last = np.minimum(np.searchsorted(at, np.arange(len(days))), len(m) - 1)     # その月の値を、月の間ずっと置く
    (root / "stocks").mkdir(parents=True)
    pd.DataFrame({t: 1000 * v[last] for t, v in step.items()}, index=[f"{d:%Y-%m-%d} 00:00:00-05:00" for d in days]).to_csv(root / "stocks" / "misc_close.csv")
    rate = 100 * np.exp(np.cumsum(g.normal(0, 0.02, len(m))))
    if yen:
        (root / "wide" / "fred").mkdir(parents=True)
        pd.DataFrame({"observation_date": days.strftime("%Y-%m-%d"), "DEXJPUS": rate[last]}).to_csv(root / "wide" / "fred" / "DEXJPUS.csv", index=False)
    v = pd.Series(step["^GSPC"] * rate, index=m)
    x = (v / v.shift(6) - 1).fillna(0)
    (root / "bundle" / "series").mkdir(parents=True)
    ea = 2 * x ** 2 + g.normal(0, 0.005, len(m))
    c2 = pd.Series(g.normal(0, 0.03, len(m)), index=m)
    for name, s, n in (("EA", ea, months + 8), ("C2", c2, crypto)):
        s = scale * s[-n:] + shift
        pd.DataFrame({"month": s.index.strftime("%Y-%m-%d"), "d": s.to_numpy()}).to_csv(root / "bundle" / "series" / f"{name}.csv", index=False)
    return root


def row(got, pillar, index):
    return next(r for r in got["rows"] if (r["pillar"], r["index"]) == (pillar, index))


def test_a_planted_u_is_seen_and_pure_noise_is_not(tmp_path):
    got = U.compute(write(tmp_path))
    a = row(got, "A", "S&P500（円で見て）")
    assert a["u"] and a["luck"] > 0.95 and a["groups"][0] > a["groups"][1] < 0 < a["groups"][2]
    text = "\n".join(U.lines(got))
    assert "それらしい形が見える" in text and "分からない" in text
    assert len(got["rows"]) == 4 and f"{a['months']}" in text
    json.dumps(got)


def test_the_pillars_first_year_is_used_as_it_was_written_out(tmp_path):
    """束ねる道具を通すと、重さを決めるために、はじめの 12 か月が消える（EA なら 2001 年の下げの分）。書き出した系列を、そのまま使う。"""
    got = U.compute(write(tmp_path, crypto=100))
    a, b = row(got, "A", "日経平均"), row(got, "B", "日経平均")
    last = pd.Timestamp("2008-01-31") + pd.offsets.MonthEnd(157)
    assert (a["start"], a["end"], a["months"]) == ("2008-07", f"{last:%Y-%m}", 158 - 6)          # 株の 6 か月の変化が出せる、最初の月から
    assert (b["start"], b["months"]) == (f"{last - pd.offsets.MonthEnd(97):%Y-%m}", 98)            # 柱の 3 か月めから


def test_nothing_in_the_result_tells_the_pillars_own_profit(tmp_path):
    """柱の成績を毎月 5% 増やしても、3 倍にしても、出る数字は 1 つも変わらない（docs/bundle.md 4.1）。"""
    a = U.compute(write(tmp_path / "a"))
    b = U.compute(write(tmp_path / "b", shift=0.05, scale=3.0))
    for p, q in zip(a["rows"], b["rows"]):
        assert p.keys() == q.keys() and set(p) == {"pillar", "index", "start", "end", "months", "shifts", "r2", "u", "luck", "groups"}
        assert [p[k] for k in ("months", "start", "end", "u", "luck")] == [q[k] for k in ("months", "start", "end", "u", "luck")]
        assert p["r2"] == pytest.approx(q["r2"]) and p["groups"] == pytest.approx(q["groups"])


def test_a_short_pillar_is_named_and_the_other_still_comes_out(tmp_path):
    got = U.compute(write(tmp_path, crypto=50))
    assert "why" in row(got, "B", "日経平均") and "r2" in row(got, "A", "日経平均")
    text = "\n".join(U.lines(got))
    assert "暗号資産のトレンド" in text and "60 か月に届かない" in text


def test_without_the_yen_rate_the_nikkei_still_comes_out(tmp_path):
    got = U.compute(write(tmp_path, yen=False))
    assert "DEXJPUS" in row(got, "A", "S&P500（円で見て）")["why"] and "r2" in row(got, "A", "日経平均")


def test_missing_files_name_the_command(tmp_path):
    with pytest.raises(A.NotReady, match="data/bundle/series|bundle"):
        U.compute(tmp_path)
    root = write(tmp_path / "x")
    (root / "stocks" / "misc_close.csv").unlink()
    with pytest.raises(A.NotReady, match="stocks --fetch"):
        U.compute(root)


# --------------------------------------------------------------------------- 読み方（計算の前に決めた）
@pytest.mark.parametrize("u, luck, want", [(True, 0.96, "それらしい形が見える"), (True, 0.95, "分からない"), (False, 0.99, "分からない")])
def test_the_reading_rule(u, luck, want):
    got = {"rows": [{"pillar": "A", "index": "日経平均", "start": "2001-01", "end": "2026-11", "months": 300, "shifts": 277, "r2": 0.04, "u": u, "luck": luck, "groups": [0.3, -0.1, 0.0]}]}
    text = U.lines(got)
    assert text[[i for i, t in enumerate(text) if t.startswith("| 商品")][0]].rstrip(" |").endswith(want)
    whole = "\n".join(text)
    assert "株が下げても安心」とは読まない" in whole and "買い" not in whole and "売り" not in whole
    assert "当てはめた線が、下にふくらんだ形" in whole and "儲かったかどうかではない" in whole and "柱が良かった形" not in whole
    assert "逆さ" not in whole and ("U の字ではない" in whole) == (not u)
    if want == "分からない":
        assert "「守りにならないと分かった」という意味でもない" in whole
    else:
        assert "1 組につき 30 回に 1 回ほど" in whole and "10 回に 1 回ほど" in whole


@pytest.mark.parametrize("groups, both", [([0.3, -0.1, 0.2], True), ([0.3, -0.1, 0.0], False), ([0.47, 0.0, -0.46], False), ([0.2, 0.3, 0.4], False), ([-0.1, -0.4, 0.5], False)])
def test_a_one_sided_link_is_not_passed_off_as_a_u(groups, both):
    """まっすぐな関係でも、x² の係数が少しでもプラスなら「U の字」になる。表 2 で両はしが上でなければ、そう書く。"""
    got = {"rows": [{"pillar": "A", "index": "日経平均", "start": "2001-01", "end": "2026-11", "months": 300, "shifts": 277, "r2": 0.11, "u": True, "luck": 0.99, "groups": groups}]}
    whole = "\n".join(U.lines(got))
    assert ("両はしとも上、にはなっていない" in whole) == (not both)
    assert ("自分の平均より上ではない" in whole) == (groups[0] <= 0)
