"""静かな株の束・M2 の寄りぐあい・何も無い日の点検（cfdbot/ax/stocks.py）。docs/arxiv_calc.md 3.7。作った数字だけ。期待する数字は、手か、別に書いた素直な計算で出したもの。"""

import json
import math

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot.agents.collector import COLUMNS
from cfdbot.ax import stocks as X


def test_the_registered_numbers():
    assert (X.QUIET, X.WINDOW, X.VALID) == (0.2, 252, 200)
    assert (X.ROUGH_DAYS, X.RISE_DAYS, X.SINCE, X.SPLIT) == (60, 20, "2010-01-01", "2018-01-01")
    assert (X.AFTER, X.HOLDS, X.JUDGED, X.COST, X.T_IN) == (20, (5, 20, 60), (5, 20), 0.0010, 2.0)
    assert [(p.number, p.item) for p in X.PARTS] == [("7.1", "AX-5"), ("7.2", "AX-14 の寄り"), ("7.3", "AX-20")]


# --------------------------------------------------------------------------- 7.1 静かな株の束
def walk(days, names, seed=0, start="2015-01-01", vol=None):
    g = np.random.default_rng(seed)
    r = g.normal(0, 1, (days, names)) * (np.linspace(0.005, 0.03, names) if vol is None else vol)
    return pd.DataFrame(100 * np.exp(np.cumsum(r, axis=0)), index=pd.bdate_range(start, periods=days), columns=[f"{1000 + i}.T" for i in range(names)])


def test_month_ends_are_the_last_trading_day_of_finished_months():
    idx = pd.bdate_range("2020-01-06", "2020-04-15").drop(pd.Timestamp("2020-02-28"))
    assert [f"{idx[i]:%m-%d}" for i in X.month_ends(idx)] == ["01-31", "02-27", "03-31"]      # 4 月は途中


def test_the_quiet_fifth_is_chosen_from_the_past_252_days_only():
    close = walk(300, 10)
    r = close.pct_change().to_numpy().copy()
    r[:33, 0] *= 40                                                                          # いちばん静かな株が、窓の外（33 日目から 284 日目が、過去 252 日）でだけ荒れていた
    r[285:, 1] *= 40                                                                         # 決める日より後に荒れる
    close = 100 * (1 + pd.DataFrame(r, index=close.index, columns=close.columns).fillna(0)).cumprod()
    at = 284
    past = close.pct_change().to_numpy()[at - 251: at + 1]
    order = np.argsort([np.std(past[:, j], ddof=1) for j in range(10)])
    pool, quiet = X.quiet_names(close)
    assert pool[at].all() and np.flatnonzero(quiet[at]).tolist() == sorted(order[:2]) == [0, 1]
    assert not X.quiet_names(close)[1][299, 1]                                               # 荒れた後は、外れる


def test_a_name_needs_200_valid_days_in_the_window():
    close = walk(300, 10)
    close.iloc[:300 - 200, 3] = np.nan                                                       # 値段が 200 個 → 前の日からの変化は 199 個
    close.iloc[:300 - 201, 4] = np.nan                                                       # 200 個
    pool, quiet = X.quiet_names(close)
    assert not pool[-1, 3] and pool[-1, 4] and quiet[-1].sum() == 2                          # 9 社の 2 割（四捨五入）


def test_equal_money_drifts_inside_the_month_and_is_put_back_at_its_end():
    r = np.array([[0, 0], [0, 0], [1.0, 0], [0, -0.5], [0.1, 0.3], [0, 0]])
    both = np.array([True, True])
    got = X.hold(r, {1: both, 3: both})
    # 1 日目の終わりに半分ずつ。次の日に A が 2 倍 → 1.5。その次に B が半分 → 1.0 ＋ 0.25 ＝ 1.25。3 で半分ずつに戻し、次の日 ＋20%
    assert got["daily"].tolist() == pytest.approx([0.5, 1.25 / 1.5 - 1, 0.2, 0.0])
    assert got["replaced"] == pytest.approx([abs(1.0 / 1.25 - 0.5)])                         # 0.8／0.2 → 0.5／0.5: 合わせて 0.6 動く、の半分
    other = X.hold(r, {1: np.array([True, False]), 3: np.array([False, True])})
    assert other["replaced"] == pytest.approx([1.0]) and other["daily"].tolist() == pytest.approx([1.0, 0, 0.3, 0])


def test_swing_and_fall_by_hand():
    d = np.array([0.1, -0.2, -0.1, 0.5, -0.1])
    got = X.risk({"daily": d, "replaced": [0.2, 0.4]})
    assert got["swing"] == pytest.approx(np.std(d, ddof=1) * math.sqrt(252))
    assert got["fall"] == pytest.approx(1 - 0.8 * 0.9) and got["replaced"] == pytest.approx(0.3)
    assert X.risk({"daily": np.array([-0.3, 0.1]), "replaced": [0.0]})["fall"] == pytest.approx(0.3)      # 始めの元手からの下げも数える


def stocks_files(root, close, open_=None):
    (root / "stocks").mkdir(parents=True, exist_ok=True)
    close.to_csv(root / "stocks" / "jp_close.csv")
    (close.shift(1).fillna(close.iloc[0]) if open_ is None else open_).to_csv(root / "stocks" / "jp_open.csv")
    return root


def test_the_quiet_table_never_shows_a_profit(tmp_path):
    got = X.quiet(stocks_files(tmp_path, walk(700, 40)))
    assert set(got) == {"start", "end", "months", "names", "quiet_names", "all", "quiet"}
    assert set(got["all"]) == set(got["quiet"]) == {"swing", "fall", "replaced"}
    assert got["quiet"]["swing"] < got["all"]["swing"] and got["quiet_names"] == 8 and got["names"] == 40
    text = "\n".join(X.quiet_lines(got))
    assert "儲けの差は出さない" in text and "今残っている会社" in text and "買い" not in text and "売り" not in text
    assert "静かな株を選ぶ・持っている株を入れ替える、という話ではない" in text
    json.dumps(got)


@pytest.mark.parametrize("ratio, fall, want", [(0.7, 0.3, "0.70 倍（小さい）。いちばん深い下げは、静かな株の束が 30%、全銘柄が 40%（1 回の出来事の数字なので、小さな差は、差と読まない）"),
                                               (0.97, 0.5, "0.97 倍（ほとんど同じ）。いちばん深い下げは、静かな株の束が 50%、全銘柄が 40%"), (1.2, 0.3, "1.20 倍（大きい）")])
def test_the_sentence_of_the_quiet_table_follows_the_numbers(ratio, fall, want):
    got = {"start": "2010-01-29", "end": "2026-12-18", "months": 200, "names": 490, "quiet_names": 98,
           "all": {"swing": 0.2, "fall": 0.4, "replaced": 0.03}, "quiet": {"swing": 0.2 * ratio, "fall": fall, "replaced": 0.07}}
    assert want in "\n".join(X.quiet_lines(got))


def test_missing_prices_name_the_command(tmp_path):
    for f in (X.quiet, X.lean, X.nothing):
        with pytest.raises(A.NotReady, match="stocks --fetch"):
            f(tmp_path)
    with pytest.raises(A.NotReady, match="足りない"):
        X.quiet(stocks_files(tmp_path, walk(260, 10)))
    for f, want in ((X.lean, "selector_scores.csv"), (X.nothing, "disclosures.csv")):
        with pytest.raises(A.NotReady, match=want):
            f(tmp_path)


# --------------------------------------------------------------------------- 7.2 M2 の寄りぐあい
def test_places_run_from_0_to_100_with_50_in_the_middle():
    v = np.array([[3.0, 1, 2, np.nan, 5], [1, 1, 1, 1, 1], [np.nan] * 4 + [2.0]])
    got = X.places(v)
    assert got[0].tolist()[:3] == pytest.approx([200 / 3, 0, 100 / 3]) and np.isnan(got[0, 3]) and got[0, 4] == 100
    assert got[1].tolist() == [50] * 5 and np.isnan(got[2]).all()                             # 1 社だけの日は、順位が無い


def test_how_many_of_todays_names_are_in_tomorrows_list():
    s = np.array([[1, 1, 0, 0], [1, 0, 1, 0], [0, 0, 0, 0], [0, 1, 0, 1], [0, 1, 0, 1]], bool)
    got = X.stay(s)
    assert got[0] == 0.5 and np.isnan(got[1]) and np.isnan(got[2]) and got[3] == 1.0 and np.isnan(got[4])      # 選ばない日をまたいでは数えない


def lean_files(root, flip=False):
    """60 社。番号の大きい株ほど、上げ下げが荒く（±a を交互）、そのせいで少しずつ下がる。点数は番号の順（flip なら、日によって逆）。"""
    idx = pd.bdate_range("2016-06-01", "2019-06-28")
    a = np.linspace(0.002, 0.04, 60)
    r = np.where(np.arange(len(idx))[:, None] % 2 == 0, a, -a)
    close = pd.DataFrame(100 * np.cumprod(1 + r, axis=0), index=idx, columns=[f"{1000 + i}.T" for i in range(60)])
    stocks_files(root, close)
    s = pd.DataFrame(np.tile(np.arange(60) / 1000, (len(idx), 1)), index=idx, columns=close.columns)
    if flip:
        s.loc[idx >= "2018-01-01"] *= np.where(np.arange((idx >= "2018-01-01").sum()) % 2 == 0, 1, -1)[:, None]
    (root / "agents").mkdir(exist_ok=True)
    s.iloc[100:].to_csv(root / "agents" / "selector_scores.csv", float_format="%.5f")
    return root, idx


def test_the_lean_of_a_list_made_of_the_roughest_names(tmp_path):
    root, idx = lean_files(tmp_path)
    got = X.lean(root)
    top = np.mean([54, 55, 56, 57, 58, 59]) / 59 * 100                                       # 60 社の 1 割は 6 社
    whole = got["rows"][0]
    assert whole["days"] == len(idx) - 100 and got["start"] == f"{idx[100]:%Y-%m-%d}" and whole["names"] == 6
    assert whole["rough"] == pytest.approx(top) and whole["rise"] == pytest.approx(100 - top) and whole["stay"] == 1.0
    text = "\n".join(X.lean_lines(got))
    assert "荒い" in text and "判定は変えない" in text and "買い" not in text and "売り" not in text
    assert "`docs/arxiv_calc.md` 7.9 の表 2" in text and "荒さの順位が 75・次の日も残る割合が 69%" in text      # くらべる相手の場所と数字
    json.dumps(got)


def test_the_halves_are_split_at_2018(tmp_path):
    root, idx = lean_files(tmp_path, flip=True)
    whole, first, second = X.lean(root)["rows"]
    assert first["days"] == (idx < "2018-01-01").sum() - 100 and first["days"] + second["days"] == whole["days"]
    assert first["stay"] == 1.0 and second["stay"] == 0.0 and first["rough"] > 90 and second["rough"] == pytest.approx(50, abs=1)


# --------------------------------------------------------------------------- 7.3 何も無い日
IDX = pd.bdate_range("2023-01-02", "2023-12-29")
NAMES = [f"{1000 + i}.T" for i in range(10)]


def disclosures(rows):
    return pd.DataFrame([(str(i), t, k, "会社", title, "", "") for i, (t, k, title) in enumerate(rows)], columns=COLUMNS)


def day(i, clock="10:00:00"):
    return f"{IDX[i]:%Y-%m-%d} {clock}"


def test_the_nothing_day_is_20_trading_days_after_the_report_reaches_the_price():
    d = disclosures([(day(10), NAMES[0], "決算短信"), (day(10, "15:30:00"), NAMES[1], "決算短信"), (day(10), NAMES[2], "（訂正）決算短信"), (day(10), NAMES[3], "自己株式の取得")])
    ev = X.nothing_days(d, IDX, NAMES)
    assert list(zip(ev["j"], ev["day"])) == [(0, 30), (1, 31)]                               # 2023 年の引けは 15:00。引けの後なら、次の日から


@pytest.mark.parametrize("when, kept", [
    ((32, "23:50:00"), False), ((32, "08:00:00"), False), ((31, "00:00:00"), False), ((30, "23:59:00"), True), ((33, "00:00:00"), True)])
def test_a_disclosure_on_the_day_or_the_day_before_removes_it(when, kept):
    assert IDX[32].dayofweek == 2                                                        # 前の日・その前の日も、同じ週
    d = disclosures([(day(12), NAMES[0], "決算短信"), (day(*when), NAMES[0], "お知らせ"), (day(32), NAMES[1], "ほかの会社のお知らせ")])
    assert len(X.nothing_days(d, IDX, NAMES)) == int(kept)


def test_a_disclosure_on_the_weekend_in_between_also_removes_it():
    k = next(i for i in range(10, 20) if IDX[i + 20].dayofweek == 0)
    d = disclosures([(day(k), NAMES[0], "決算短信"), (f"{IDX[k + 20] - pd.Timedelta(days=1):%Y-%m-%d} 12:00:00", NAMES[0], "お知らせ")])
    assert len(X.nothing_days(d, IDX, NAMES)) == 0


@pytest.mark.parametrize("jump, five, twenty", [(30, 0, 0), (31, 0, 0), (32, 1, 1), (36, 1, 1), (37, 0, 1), (51, 0, 1), (52, 0, 0)])
def test_the_count_starts_the_day_after_the_first_day_you_could_act(tmp_path, jump, five, twenty):
    """何も無い日 30 → 次の営業日 31 の引けから数える（E1 で、13:00 より後の開示を、次の日の引けから数えるのと同じ）。足すのは 32 から。"""
    r = np.zeros((len(IDX), 10))
    r[jump, 0] = 0.10
    r[:, 9] = np.where(np.arange(len(IDX)) % 2, 0.001, -0.001)                               # どの日も、全部の株が止まっている日にはしない
    cc = pd.DataFrame(r, index=IDX, columns=NAMES)
    got = X.after(cc, np.array([31]), np.array([0]), 5), X.after(cc, np.array([31]), np.array([0]), 20)
    base = [-(r[32: 32 + h, 9].sum()) / 10 for h in (5, 20)]
    assert [g[0][0] for g in got] == pytest.approx([five * 0.09 + base[0], twenty * 0.09 + base[1]])


def test_the_hold_difference_is_compounded_for_the_name_and_for_everyone():
    g = np.random.default_rng(5)
    cc = pd.DataFrame(g.normal(0, 0.03, (60, 4)), columns=list("abcd"))
    r = cc.to_numpy()
    want = np.prod(1 + r[11:31], axis=0) - 1
    assert X.after(cc, np.array([10]), np.array([2]), 20)[1][0] == pytest.approx(want[2] - want.mean())
    assert np.isnan(X.after(cc, np.array([45]), np.array([2]), 20)[0][0]) and np.isnan(X.after(cc, np.array([45]), np.array([2]), 20)[1][0])


def nothing_files(root, planted=0.0, days=1500, names=30):
    g = np.random.default_rng(6)
    idx = pd.bdate_range("2017-01-02", periods=days)
    r = g.normal(0, 0.01, (days, names))
    rows, cols = [], [f"{1000 + i}.T" for i in range(names)]
    for j in range(names):
        for i in range(30 + 2 * j, days - 90, 63):
            rows.append((f"{idx[i]:%Y-%m-%d} 11:00:00", cols[j], "決算短信"))
            r[i + 22: i + 27, j] += planted
    close = pd.DataFrame(100 * np.cumprod(1 + r, axis=0), index=idx, columns=cols)
    stocks_files(root, close)
    (root / "agents" / "ir").mkdir(parents=True)
    disclosures(rows).to_csv(root / "agents" / "ir" / "disclosures.csv", index=False)
    return root, close, len(rows)


def test_a_planted_habit_of_the_ruler_is_named_and_a_clean_one_is_almost_zero(tmp_path):
    root, close, n = nothing_files(tmp_path / "a", planted=0.004)
    got = X.nothing(root)
    five = got["rows"][0]
    cc = close.pct_change()
    ex = cc.sub(cc.mean(axis=1), axis=0).to_numpy()                                           # 素直な数え直し
    each, month = [], {}
    for j in range(30):
        for i in range(30 + 2 * j, 1500 - 90, 63):
            v = sum(ex[i + 21 + k, j] for k in range(1, 6))
            each.append(v)
            month.setdefault(f"{close.index[i + 21]:%Y-%m}", []).append(v)
    off = np.array([np.sum(np.array(v) - np.mean(each)) for v in month.values()])             # 月ごとの、平均からのずれの合計
    m = len(off)
    assert five["events"] == len(each) == n == got["events"] and got["firms"] == 30
    assert five["mean"] == pytest.approx(np.mean(each), abs=1e-6) and five["year"] == pytest.approx(np.mean(each) * 252 / 5, abs=1e-4)
    assert five["t"] == pytest.approx(np.mean(each) / (math.sqrt(m / (m - 1) * np.sum(off ** 2)) / len(each)), abs=1e-3) and five["months"] == m
    text = "\n".join(X.nothing_lines(got))
    assert "これだけの癖がある" in text and "儲けの種として読まない" in text
    json.dumps(got)
    clean = "\n".join(X.nothing_lines(X.nothing(nothing_files(tmp_path / "b")[0])))
    assert "物差しは、ほぼ 0" in clean and "これだけの癖がある" not in clean and "儲けの種として読まない" in clean
    assert "買い" not in text + clean and "売り" not in text + clean


@pytest.mark.parametrize("mean, t, small", [(0.0009, 5.0, True), (0.0011, 1.9, True), (0.0011, 2.1, False), (-0.0011, -2.1, False), (-0.0009, -5, True), (0.001, 2.0, False), (0.0011, None, None),
                                            (0.00099, 4.0, False), (0.00094, 4.0, True)])      # 表に出る数字（小数 2 桁の %）で見る: 0.099% は、0.10% と出る
def test_the_reading_rule(mean, t, small):
    assert X.almost_zero({"mean": mean, "t": t}) is small


def test_the_t_value_belongs_to_the_printed_mean():
    """出来事が、決算の月（年 4 回）に集まる世界。表の平均は出来事ごと、だから t 値も、その平均のもの（月ごとの平均の平均ではなく）。"""
    v = np.r_[np.full(300, 0.004), np.full(5, -0.05), np.full(5, -0.04), np.full(280, 0.003), np.full(5, -0.03)]
    month = np.r_[np.full(300, 1), np.full(5, 2), np.full(5, 3), np.full(280, 4), np.full(5, 5)]
    v = v + np.random.default_rng(0).normal(0, 1e-4, len(v))
    t = X.month_t(v, month)
    assert v.mean() > 0 and t > 0 and pd.Series(v).groupby(month).mean().mean() < 0
    even = np.random.default_rng(1).normal(0.1, 1, (12, 40))                                   # 月の数がそろっていれば、ふつうの t 値と同じ
    m = even.mean(axis=1)
    assert X.month_t(even.ravel(), np.repeat(np.arange(12), 40)) == pytest.approx(m.mean() / (m.std(ddof=1) / math.sqrt(12)))
    assert X.month_t(np.arange(4.0), np.array([1, 1, 2, 2])) is None                           # 3 か月に届かない


def test_a_true_habit_is_found_more_often_and_a_clean_ruler_is_rarely_blamed():
    """月にまとめて動く世界（忙しい月に 370 回、ほかは 12〜40 回）。癖が無いとき、t 値が ±2 の外に出るのは 20 回に 1 回ほど。"""
    g, wrong, right = np.random.default_rng(2), 0, 0
    for _ in range(300):
        n = np.where(np.arange(108) % 3 == 1, 370, g.integers(12, 40, 108))
        month = np.repeat(np.arange(108), n)
        v = np.repeat(g.normal(0, 0.004, 108), n) + g.normal(0, 0.05, n.sum())
        wrong += abs(X.month_t(v, month)) >= 2
        right += X.month_t(v + 0.002, month) >= 2
    assert 5 <= wrong <= 33 and right > 200


def rows(five, twenty=(0.0001, 0.1)):
    return {"start": "2017-01-04", "end": "2026-10-30", "firms": 400, "events": 9000,
            "rows": [{"days": d, "events": 9000, "months": 110, "mean": m, "t": t, "year": m * 252 / d, "hold": m} for d, (m, t) in zip((5, 20, 60), (five, twenty, (0.004, 3.0)))]}


@pytest.mark.parametrize("five, want", [
    ((0.0005, 4.0), "- 5 日: 物差しは、ほぼ 0（差 +0.05% は、往復のコスト 0.10% より小さい）。"),
    ((0.0021, 1.2), "- 5 日: 物差しは、ほぼ 0 と読む（差は +0.21% だが、t 値が ±2 の内側で、偶然のぶれと見分けられない）。"),
    ((-0.0021, -3.0), "- 5 日: 物差しに、これだけの癖がある（−0.21%。t 値も ±2 の外）。"),
    ((0.0021, None), "- 5 日: 月の数が足りず、読めない。")])
def test_the_reading_says_which_condition_applied(five, want):
    text = "\n".join(X.nothing_lines(rows(five)))
    assert want in text
    assert "物差しに癖が無ければ、差は 0 に近いはず" in text and "全部、物差しの癖とは言い切れない" in text and "何も起きていないはずの日なので" not in text
    assert "t 値 ＝ 差が、偶然のぶれの何倍あるか" in text and "となりの月と日が重なる" in text          # 60 日の行の注意
