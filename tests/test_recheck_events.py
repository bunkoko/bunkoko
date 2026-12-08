"""確かめ直しのうち、決算の数字を使う形（S-E1 など。cfdbot/recheck.py の event_*・period_check・event_counts）の試験。作った世界だけを使う。"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot import fins_events as F
from cfdbot import recheck as R
from cfdbot import stocks_short as H
from cfdbot.agents import evaluator as E
from tests import test_recheck as TR
from tests.test_fins_events import FY, Q1, Q2, Q3, REV, row

T_B = "10020"                                                             # tests/test_survivorship.py の B（その時点も今も TOPIX500）


def _world(days: int = 300, names: int = 40, seed: int = 0, start: str = "2008-06-02", rate: float = 0.10, **kw):
    """誰も消えない世界と、でたらめな「開示のあった日」（has）・「引き上げのあった日」（up）。"""
    open_, close = TR.plain(days, names, seed, start)
    rng = np.random.default_rng(seed + 1)
    has = rng.random(close.shape) < rate
    up = has & (rng.random(close.shape) < 0.4)
    return TR.make(open_, close, **kw), up, has


# --------------------------------------------------------------------------- 5 日持つ帳（元の E1 と同じ形）
def test_the_event_book_is_the_original_five_day_book_when_everyone_is_a_member():
    w, up, has = _world()
    elig = R.eligible(w, w.pit).to_numpy()
    a = R.event_arm(w, up, has, elig, draws=5)
    assert not elig[0].any() and elig[1:].all()                           # 最初の日は、前の終値が無い
    assert (a["sel"] == (up & elig)).all() and (a["picked"] == a["sel"]).all() and (a["pool"] == (has & elig)).all()
    orig = E.book_pnl(up & elig, E.returns(w.close))                      # 元の E1: 事象のあった株を 5 日持つ・毎日 1/5・往復 0.10%
    pd.testing.assert_series_equal(a["pnl"]["d"].iloc[1:], orig["d"].iloc[1:], check_exact=False, atol=1e-12, check_names=False)
    m = w.index >= R.E1_START
    pd.testing.assert_series_equal(a["d"], orig["d"][m].resample("ME").sum(), check_exact=False, atol=1e-12, check_names=False)
    assert a["real"] == pytest.approx(float(orig["gross"][m].mean())) and a["start"] == R.E1_START
    assert a["d"].index[0] == pd.Timestamp("2008-07-31")                  # 2008-06 の日は、判定の期間に入れない


def test_only_companies_in_that_days_universe_become_events_or_random_picks():
    w, up, has = _world()
    pit = TR.mask(w.close, True)
    pit.iloc[:, :10] = False                                              # 10 社は対象の外
    pit.iloc[150:, 10:20] = False                                         # 10 社は途中で外れる
    w = replace(w, pit=pit)
    a = R.event_arm(w, up, has, R.eligible(w, w.pit), draws=30, seed=3)
    assert not a["sel"][:, :10].any() and not a["sel"][150:, 10:20].any() and a["sel"][1:150, 10:20].sum() == up[1:150, 10:20].sum()
    assert not a["pool"][:, :10].any() and not a["pool"][150:, 10:20].any()
    rng = np.random.default_rng(3)
    e, k = a["elig"], a["sel"].sum(axis=1)
    r0, b = np.nan_to_num(w.r), R.bench(w.r, a["elig"])
    m = np.asarray(w.index >= R.E1_START)
    by_hand = []
    for _ in range(30):
        pick = E.random_among(has & e, k, rng)
        assert (pick.sum(axis=1) == k).all() and not (pick & ~(has & e)).any()      # 同じ日に同じ数を、開示のあった対象の会社から
        by_hand.append(R._gross(r0, H.cohort_weights(pick, R.HOLD), b, None)[0])
    by_hand = np.array(by_hand)
    assert np.allclose(a["null_daily"], by_hand) and np.allclose(a["null"], by_hand[:, m].mean(axis=1))
    assert a["placebo"] == pytest.approx(float(np.mean(a["null"] < a["real"])))
    again = R.event_arm(w, up, has, R.eligible(w, w.pit), draws=30, seed=3)
    assert np.array_equal(again["null"], a["null"]) and not np.array_equal(R.event_arm(w, up, has, R.eligible(w, w.pit), draws=30, seed=4)["null"], a["null"])


def test_a_holding_from_an_event_stays_after_the_company_leaves_the_universe():
    w, _, _ = _world(names=12)
    pit = TR.mask(w.close, True)
    pit.iloc[101:, 0] = False                                             # 判断の日（100）の次の日から、対象の外
    w = replace(w, pit=pit)
    up = np.zeros(w.close.shape, dtype=bool)
    up[100, 0] = True
    a = R.event_arm(w, up, up, R.eligible(w, w.pit), draws=0)
    b = R.bench(w.r, a["elig"])
    held = [float(w.r[t, 0] - b[t]) / R.HOLD for t in range(101, 106)]    # 5 日のあいだ、1/5 ずつ持つ
    assert a["pnl"]["gross"].iloc[101:106].tolist() == pytest.approx(held) and a["pnl"]["gross"].iloc[106:].abs().sum() == 0
    assert a["pnl"]["invested"].iloc[101:106].tolist() == pytest.approx([0.2] * 5)
    assert a["null"].shape == (0,) and a["placebo"] is None and a["null_daily"].shape == (0, len(w.index))


def test_the_monthly_series_of_an_event_book_keeps_the_months_without_events():
    w, _, _ = _world(days=200)
    up = np.zeros(w.close.shape, dtype=bool)
    up[120, 3] = True                                                     # 2008-11 に 1 回だけ
    a = R.event_arm(w, up, up, R.eligible(w, w.pit), draws=0)
    assert a["d"].index[0] == pd.Timestamp("2008-07-31") and (a["d"].iloc[:4] == 0).all() and a["d"].iloc[4] != 0   # 事象の無い月は 0（落とさない）
    late = R.event_arm(w, up, up, R.eligible(w, w.pit), draws=0, start="2008-10-01")
    assert late["d"].index[0] == pd.Timestamp("2008-10-31") and late["start"] == "2008-10-01"


def test_without_dividends_no_event_position_starts_on_a_left_out_day():
    w, up, has = _world(days=260, start="2009-01-05")
    w = replace(w, dividends=False)
    skip = w.skip
    assert skip is not None and skip.sum() > 5
    up[skip.argmax(), :5] = True                                          # 除く日に、引き上げが 5 つ
    has = has | up
    elig = R.eligible(w, w.pit).to_numpy()
    a = R.event_arm(w, up, has, elig, draws=10, start="2009-01-01")
    assert (a["picked"] == (up & elig)).all() and not a["sel"][skip].any() and (a["sel"][~skip] == a["picked"][~skip]).all()
    assert (a["pnl"]["gross"].to_numpy()[skip] == 0).all()                # 除く日の値動きは数えない
    rng = np.random.default_rng(R.SEED)
    pick = E.random_among(a["pool"], a["sel"].sum(axis=1), rng)
    assert not pick[skip].any()                                           # でたらめの回も、除く日には始めない
    assert np.allclose(a["null_daily"][0], R._gross(np.nan_to_num(w.r), H.cohort_weights(pick, R.HOLD), R.bench(w.r, elig), skip)[0])
    assert np.allclose(R.event_book(w, a), H.cohort_weights(a["sel"], R.HOLD))
    assert np.allclose(R.event_book(replace(w, dividends=True), a), H.cohort_weights(a["picked"], R.HOLD))   # 決まりを替えれば、除く日にも始める
    c = R.period_check(a, w.index, start="2009-01-01", end="2010-06-01", minimum=0)
    assert c["events"] == int(a["sel"].sum()) < int(a["picked"].sum())    # 事象の数は、実際に始めた組み入れで数える


# --------------------------------------------------------------------------- 使っていない期間での確認（4.4）
def _checked(first: float, second: float, n_first: int = 400, draws: int = 40):
    """前半（〜2008-12）と後半で、引き上げのあった株の、その後の値動きを決めた世界。"""
    w, _, has = _world(days=400, names=60, seed=5, rate=0.3)
    ret = {k: v.copy() if isinstance(v, pd.DataFrame) else v for k, v in w.ret.items()}
    rng = np.random.default_rng(9)
    cut = int(w.index.searchsorted(pd.Timestamp("2009-01-01")))
    up = np.zeros(w.close.shape, dtype=bool)
    rows = np.sort(rng.choice(np.arange(25, cut - 10), n_first // 4, replace=True))
    for t in list(rows) + list(range(cut + 5, len(w.index) - 10, 2)):
        js = rng.choice(np.flatnonzero(has[t]), 4, replace=False)
        up[t, js] = True
    for name in ("cc", "cc_div", "cc_raw", "cc_div_raw"):
        v = ret[name].to_numpy(copy=True)
        for t, j in zip(*np.nonzero(up)):
            v[t + 1:t + 6, j] += first if t < cut else second
        ret[name] = pd.DataFrame(v, index=w.index, columns=w.close.columns)
    w = replace(w, ret=ret)
    return w, R.event_arm(w, up, has, R.eligible(w, w.pit), draws=draws), cut


def test_the_unused_period_is_confirmed_with_its_own_mean_and_its_own_chance_share():
    w, a, _ = _checked(0.004, -0.004)
    c = R.period_check(a, w.index, end="2009-01-01", minimum=100)
    m = np.asarray((w.index >= R.E1_START) & (w.index < "2009-01-01"))
    assert c["status"] == "通る" and c["events"] == int(a["sel"][m].sum()) and c["months"] == 6 and c["minimum"] == 100
    assert c["mean"] == pytest.approx(float(a["d"].iloc[:6].mean())) and c["mean"] > 0
    assert c["real"] == pytest.approx(float(a["pnl"]["gross"].to_numpy()[m].mean()))
    assert c["share"] == pytest.approx(float(np.mean(a["null_daily"][:, m].mean(axis=1) < c["real"]))) and c["share"] >= 0.95
    assert a["placebo"] < 0.95                                            # 全期間では、偶然と区別できない（後半が悪い）
    late = R.period_check(a, w.index, start="2009-01-01", end="2010-06-01", minimum=100)
    assert late["status"] == "通らない" and late["mean"] < 0 and late["share"] < 0.5 and late["months"] == len(a["d"]) - 6
    assert R.period_check(a, w.index, end="2009-01-01", minimum=c["events"])["status"] == "通る"
    assert R.period_check(a, w.index, end="2009-01-01", minimum=c["events"] + 1)["status"] == "判定できない"   # 事象が足りない
    assert R.period_check(a, w.index)["events"] == int(a["sel"][np.asarray(w.index >= R.E1_START)].sum()) and R.period_check(a, w.index)["minimum"] == 300


def test_the_confirmation_needs_both_a_positive_mean_and_a_chance_share_of_95_percent():
    w, a, _ = _checked(0.004, 0.004)
    costly = {**a, "d": a["d"] - 1.0}                                     # 偶然よりは良いが、コストの後の平均がマイナス
    assert R.period_check(costly, w.index, end="2009-01-01", minimum=100)["status"] == "通らない"
    lucky = {**a, "null_daily": a["null_daily"] + 1.0}                    # 平均はプラスだが、でたらめに選んでも同じ
    c = R.period_check(lucky, w.index, end="2009-01-01", minimum=100)
    assert c["status"] == "通らない" and c["mean"] > 0 and c["share"] == 0.0
    none = R.period_check({**a, "null_daily": a["null_daily"][:0]}, w.index, end="2009-01-01", minimum=100)
    assert none["status"] == "判定できない" and none["share"] is None      # でたらめの回が無ければ、判定しない
    empty = R.period_check(a, w.index, start="2030-01-01", end="2031-01-01", minimum=0)
    assert empty["status"] == "判定できない" and empty["events"] == 0 and empty["months"] == 0 and np.isnan(empty["mean"])


def test_a_chance_share_of_exactly_95_percent_passes():
    w, a, _ = _checked(0.004, 0.004, draws=0)
    m = np.asarray((w.index >= R.E1_START) & (w.index < "2009-01-01"))
    real = float(a["pnl"]["gross"].to_numpy()[m].mean())
    null = np.full((40, len(w.index)), real - 1.0)
    null[:2] = real + 1.0                                                 # 40 回のうち 2 回だけ、本物より良い → 95% ちょうど
    c = R.period_check({**a, "null_daily": null}, w.index, end="2009-01-01", minimum=100)
    assert c["share"] == 0.95 and c["status"] == "通る"
    null[2] = real + 1.0
    c = R.period_check({**a, "null_daily": null}, w.index, end="2009-01-01", minimum=100)
    assert c["share"] == 0.925 and c["status"] == "通らない"


# --------------------------------------------------------------------------- 開示の表から、事象の表へ（w の日と会社の並びで）
def test_the_event_tables_follow_the_days_and_companies_of_the_world():
    w, _, _ = _world(days=60, names=5, start="2020-08-03")
    a, b = w.close.columns[0], w.close.columns[1]
    ev = F.events(F.table(pd.DataFrame([
        row("2020-08-07", Q1, fnp=100, code=a), row("2020-09-01", REV, fnp=110, code=a),             # 15:00 → 次の営業日
        row("2020-08-07", Q1, fnp=100, code=b), row("2020-09-01", REV, fnp=110, code=b, time="09:00:00"),
        row("2020-09-01", REV, fnp=1, code="99990"),                                                # 表に無い会社
    ])))
    T = R.event_tables(w, ev)
    at = lambda day: w.index.get_loc(pd.Timestamp(day))
    assert T["up"].shape == w.close.shape and sorted(zip(*map(list, np.nonzero(T["up"])))) == [(at("2020-09-01"), 1), (at("2020-09-02"), 0)]
    assert T["has"].sum() == 4 and T["next"][at("2020-09-02"), 0] and not T["next"][at("2020-09-01"), 1]


# --------------------------------------------------------------------------- 予行（数だけ）
def _fins_files(tmp_path, extra: list[dict] | None = None, drop: tuple[str, ...] = ()):
    """T.world（7 社・3 か月）の財務を、事象のあるものに置き換える。A・B は 2 月から TOPIX500、D・F は 3 月から、E は対象の外（1 月は、まだ一覧が無い）。

    S-E1 の事象は 6 つ: A 2/6（13:00 ちょうど）・D 3/1（2/29 の 15:00 の修正。月をまたぐ）・F 3/4（3/1 の 15:00 の決算短信）・
    A と D 3/13（3/12 の修正）・B 3/15（11:00 の本決算）。母集団は、それに B 2/7（+4%）を足した 7 つ。対照（今の 490 社 ＝ A・B）の事象は 3 つ。
    """
    from tests import test_survivorship as T

    root, uni = TR._files(tmp_path)
    w = T.Files(root, "premium")
    w.state = F.J.load_state(root)
    for day in list(w.state["items"]["fins"]):
        w.empty("fins", day)
    fy = "2024-03-31"
    rows = [
        row("2024-01-10", Q2, fy=fy, fnp=100, code=T.A), row("2024-02-06", Q3, fy=fy, fnp=110, code=T.A, time="13:00:00"),    # A: 2 月 6 日に +10%（13:00 ちょうど → その日）
        row("2024-03-12", REV, fy=fy, fnp=121, code=T.A),                                                                    # A: 3 月 13 日の判断で +10%
        row("2024-01-10", Q2, fy=fy, fnp=100, code=T.B), row("2024-02-06", Q3, fy=fy, fnp=104, code=T.B),                    # B: +4%（事象ではない）
        row("2024-03-01", "3QFinancialStatements_Consolidated_IFRS", fy=fy, fnp=200, code=T.B),                              # B: 訂正とみなす
        row("2024-01-10", Q2, fy=fy, fnp=100, code=T.D), row("2024-02-06", Q3, fy=fy, fnp=120, code=T.D),                    # D: 2 月は対象の外
        row("2024-02-29", REV, fy=fy, fnp=132, code=T.D),                                                                    # D: 2/29 の 15:00 → 3/1 の判断で +10%（月をまたぐ）
        row("2024-03-12", REV, fy=fy, fnp=145.2, code=T.D, time=""),                                                         # D: 3 月 13 日の判断で +10%
        row("2024-01-10", Q2, fy=fy, fnp=100, code=T.E), row("2024-02-06", Q3, fy=fy, fnp=105, code=T.E),                    # E: 対象の外（+5% ちょうど）
        row("2024-01-10", Q2, fy=fy, fnp=100, code=T.F), row("2024-03-01", Q3, fy=fy, fnp=120, code=T.F),                    # F: 3 月 4 日の判断で +20%（決算短信）
        row("2024-03-15", FY, fy=fy, nx=120, np_=100, code=T.B, time="11:00:00"),                                            # B: 本決算で +20%（その日）
        row("2024-03-15", FY, fy="2023-12-31", nx=130, np_=100, code=T.C),                                                   # C: 上場をやめた後
        row("2024-03-15", "OtherPeriodFinancialStatements_Consolidated_JP", fy=fy, fnp=1, code=T.A),
        row("2024-03-15", "DividendForecastRevision", fy=fy, fnp=1, code=T.A),
    ] + (extra or [])
    for day, part in pd.DataFrame(rows).groupby("DiscDate"):
        w.put("fins", day, part.drop(columns=list(drop)).to_dict("records"))
    w.save()
    return root, uni


def test_the_rehearsal_counts_the_events_without_looking_at_prices(tmp_path, monkeypatch):
    root, uni = _fins_files(tmp_path)
    monkeypatch.setattr(R, "E1_START", "2024-01-01")
    lines, warns = R.rehearse(root, universe=uni)
    text = "\n".join(lines)
    assert lines.index(R.EVENT_HEAD) > 5 and "値動きの成績は出さない" in R.EVENT_HEAD
    assert "- 財務の行: 18（6 日分）。使う項目: 会社 Code・開示日 DiscDate・開示の時刻 DiscTime・書類の種類 DocType・決算期の終わり CurFYEn・今期の予想 FNP・来期の予想 NxFNP・今期の実績 NP・今期の予想（単体） 無い・来期の予想（単体） 無い・今期の実績（単体） 無い・開示の番号 無い" in text
    assert "- 書類の種類: 本決算 2・第 1 四半期 0・第 2 四半期 5・第 3 四半期 6・業績予想の修正 3・使わない種類 2" in text
    assert "FY・1Q・2Q・3Q で始まらないもの: 1（OtherPeriodFinancialStatements_Consolidated_JP 1）" in text
    assert "開示の時刻（使う種類の行 16 のうち）: 13:00:00 まで 2（12%）・それより後 13（81%）・時刻なし 1（6%）" in text   # 13:00:00 ちょうどは「まで」
    assert "読めない行（使う種類の行のうち）: 開示日か会社 0・決算期の終わり 0。行の開示日がファイルの日と違う日: 0" in text
    assert "訂正とみなした決算短信（同じ会社・同じ決算期・同じ四半期の 2 つ目から）: 1（決算短信 13 のうち 7.7%）" in text
    assert "変化率を出せた開示: 10。出せなかった理由: 直前の予想が無い 5" in text      # A・B・D・E・F の 3Q、A の修正と D の修正 2 つ、B・C の本決算（訂正は理由に数えない）
    assert "5% 以上の引き上げ（全部の会社。開示の数）: 9（本決算 2・期中の決算短信 4・業績予想の修正 3）。年ごと: 2024 9" in text   # E の +5% ちょうども入る
    assert "S-E1 の事象（判断の日に、その時点の対象で売買できる会社。株 × 日。2024-01〜）: 6。年ごと: 2024 6" in text
    assert "そのうち、判断の日が開示の次の月になった事象: 1（" in text                                    # D の 2/29 → 3/1（2 月は対象の外・3 月から対象）
    assert "使っていない期間（2024-01〜2016-09）の事象: 3" not in text and "このデータに、その期間の日は無い（無料の試しでは当たり前）" in text
    assert "母集団（同じ判断の日に、決算短信か業績予想の修正のあった対象の会社。株 × 日）: 7。対照（今の 490 社）の事象: 3" in text   # 1 月の開示は一覧より前・訂正とみなした開示は入れない
    assert ("参考の列の事象（8.4）: R1 判断の日が開示の日より後 4・R2 訂正も使う 7・R3a 本決算 1・R3b 期中 5・R3c 修正の開示 3・"
            "R4 2024-11-05 の前 6／以後 0") in text
    assert not any("事象" in x or "項目" in x or "訂正" in x or "決算期" in x for x in warns)


def test_the_rehearsal_splits_the_events_at_the_dates_of_the_rules(tmp_path, monkeypatch):
    root, uni = _fins_files(tmp_path)
    monkeypatch.setattr(R, "E1_START", "2024-02-07")                      # 判定の期間の前の事象（A の 2 月 6 日）は数えない
    monkeypatch.setattr(R, "E1_SPLIT", "2024-03-13")
    monkeypatch.setattr(R, "E1_UNUSED", "作った期間")
    monkeypatch.setattr(R, "CLOSE_1530", "2024-03-13")
    text = "\n".join(R.rehearse(root, universe=uni)[0])
    assert "株 × 日。2024-02〜）: 5。年ごと: 2024 5" in text
    assert "使っていない期間（作った期間）の事象: 2（300 以上が要る）・その後の事象: 3" in text   # 境目の日（3/13）の事象は「その後」
    assert "の前 2／以後 3" in text and "R1 判断の日が開示の日より後 4" in text
    assert "母集団（同じ判断の日に、決算短信か業績予想の修正のあった対象の会社。株 × 日）: 6。対照（今の 490 社）の事象: 2" in text   # 始まりの日（B の 2/7）は入る
    monkeypatch.setattr(R, "E1_SPLIT", "2024-03-14")
    assert "の事象: 4（300 以上が要る）・その後の事象: 1" in "\n".join(R.rehearse(root, universe=uni)[0])
    monkeypatch.setattr(R, "E1_START", "2024-02-06")                      # 始まりの日ちょうどの事象は数える
    assert "株 × 日。2024-02〜）: 6。年ごと: 2024 6" in "\n".join(R.rehearse(root, universe=uni)[0])
    monkeypatch.setattr(R, "E1_START", "2024-03-02")                      # 判定の期間より前の事象（D の 3/1）は、月をまたいだ数にも入れない
    assert "判断の日が開示の次の月になった事象: 0（" in "\n".join(R.rehearse(root, universe=uni)[0])


def test_the_rehearsal_reads_the_financial_rows_of_the_plan_it_was_asked_for(tmp_path):
    from tests import test_survivorship as T

    root, uni = _fins_files(tmp_path)
    w = T.Files(root, "premium")
    w.state = F.J.load_state(root)
    w.put("fins", "2024-03-19", [row("2024-03-19", REV, fy="2024-03-31", fnp=999, code=T.A)], plan="free")
    w.save()
    lines, warns = R.rehearse(root, universe=uni, plan="premium")
    assert "- 財務の行: 18（6 日分）" in "\n".join(lines) and not any("作れない" in x for x in warns)   # 別のプランの日は読まない


def test_the_rehearsal_warns_about_fields_it_cannot_find_and_about_odd_shares(tmp_path, monkeypatch):
    root, uni = _fins_files(tmp_path / "a", drop=("NxFNP", "DiscTime"))
    lines, warns = R.rehearse(root, universe=uni)
    text = "\n".join(lines)
    assert "来期の予想 無い" in text and "開示の時刻 無い" in text and "時刻なし 16（100%）" in text
    assert any("来期の予想か今期の実績の項目が見つからない" in x for x in warns) and any("開示の時刻の項目が見つからない" in x for x in warns)
    assert not any("訂正とみなした" in x or "決算期の終わりの読めない" in x for x in warns)             # 訂正は 13 のうち 1（7.7%）・読めない決算期は 0
    root, uni = _fins_files(tmp_path / "b", drop=("NP",))
    assert any("来期の予想か今期の実績の項目が見つからない" in x for x in R.rehearse(root, universe=uni)[1])
    monkeypatch.setattr(R, "CORR_MAX", 1 / 13)                            # ちょうどの割合では出さない（線は「より多い」）
    assert not any("訂正とみなした" in x for x in R.rehearse(root, universe=uni)[1])
    monkeypatch.setattr(R, "CORR_MAX", 0.07)
    assert any("訂正とみなした決算短信が、決算短信の 7% より多い" in x for x in R.rehearse(root, universe=uni)[1])
    root, uni = _fins_files(tmp_path / "d", extra=[row("2024-03-18", REV, fy="", fnp=5, code=T_B)])       # 決算期の読めない行が 1 つ（17 行の 5.9%）
    lines, warns = R.rehearse(root, universe=uni)
    text = "\n".join(lines)
    assert "- 財務の行: 19（7 日分）" in text and "業績予想の修正 4" in text and "開示日か会社 0・決算期の終わり 1。" in text
    assert "変化率を出せた開示: 10。出せなかった理由: 直前の予想が無い 5、決算期が読めない 1" in text
    assert any("決算期の終わりの読めない行が、使う種類の行の 1% より多い" in x for x in warns)
    monkeypatch.setattr(R, "FY_MISSING_MAX", 1 / 17)                      # ちょうどの割合では出さない
    assert (1 / 17) * 17 == 1.0 and not any("決算期の終わりの読めない" in x for x in R.rehearse(root, universe=uni)[1])
    monkeypatch.setattr(R, "FY_MISSING_MAX", 0.055)                       # 使う種類の 17 行の 5.5% は 0.94 行（全部の 19 行で数えると 1.05 行になり、出なくなる）
    assert any("決算期の終わりの読めない行が、使う種類の行の 6% より多い" in x for x in R.rehearse(root, universe=uni)[1])
    odd = [row("2024-03-15", REV, fnp=5, code=""), row("2024-03-15", "DividendForecastRevision", fy="", fnp=1, code=T_B)]
    root, uni = _fins_files(tmp_path / "f", extra=odd)                    # 会社の番号の無い行と、使わない種類の、決算期の読めない行
    assert "開示日か会社 1・決算期の終わり 0。" in "\n".join(R.rehearse(root, universe=uni)[0])   # 使わない種類の行は数えない
    root, uni = _fins_files(tmp_path / "c", drop=("CurFYEn",))
    lines, warns = R.rehearse(root, universe=uni)
    assert R.EVENT_HEAD in lines and "延べ 45・会社 3" in "\n".join(lines)   # 2 つ目の予行の行は残る
    assert any(x.startswith("⚠ 予想の引き上げの事象は作れない: ") and "決算期の終わり（CurFYEn）" in x for x in warns)
    root, uni = _fins_files(tmp_path / "e")
    monkeypatch.setattr(R, "event_counts", lambda *a: (_ for _ in ()).throw(KeyError("形")))
    lines, warns = R.rehearse(root, universe=uni)
    assert lines[-1] == R.EVENT_HEAD and "延べ 45・会社 3" in "\n".join(lines)   # 思わぬ所で止まっても、2 つ目の予行の行は残る
    assert any("⚠ 予想の引き上げの事象の予行が途中で止まった: KeyError: '形'（test_recheck_events.py:" in x for x in warns)
