"""確かめ直しのうち、小さい会社で確かめる形（S-E1s。docs/survivorship.md 9.2・8.8 の 59〜62）の試験。作った世界だけを使う。"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from cfdbot import fins_events as F
from cfdbot import jquants as J
from cfdbot import recheck as R
from cfdbot import survivorship as S
from tests import test_recheck as TR
from tests import test_recheck_events as TE
from tests.test_fins_events import FY, Q1, Q2, Q3, row


# --------------------------------------------------------------------------- 対象（8.8 の 59）
def _lists() -> dict[str, pd.DataFrame]:
    rows = [("10010", "TOPIX Core30", "0111"), ("10020", "TOPIX Mid400", "0111"), ("10030", "TOPIX Small 1", "0111"),
            ("10040", "TOPIX Small 2", "0112"), ("10050", "-", "0113"), ("10060", "-", "0105"), ("10070", "-", "0109"),
            ("10080", "TOPIX Small", "0101"), ("10090", "-", "111"), ("10100", "New Index", "0111"), ("10110", "-", "0999"),
            ("10120", "-", "nan"), ("10130", "TOPIX Small 1", "0102"), ("10140", "-", "0104"), ("10150", "-", "0106"), ("10160", "-", " 0107 ")]
    one = pd.DataFrame(rows, columns=["code", "scale", "market"])
    two = one.copy()
    two.loc[two["code"] == "10030", "scale"] = "TOPIX Mid400"            # 次の月に、TOPIX500 に上がる
    return {"2024-01-31": one, "2024-02-29": two}


def test_small_companies_are_those_outside_the_500_on_a_stock_market():
    lists = _lists()
    idx = pd.bdate_range("2024-01-29", "2024-03-15")
    codes = list(lists["2024-01-31"]["code"]) + ["99990"]
    m = S.small_listed(lists, idx, codes)
    feb, mar = idx.get_loc(pd.Timestamp("2024-02-01")), idx.get_loc(pd.Timestamp("2024-03-01"))
    small = ["10040", "10050", "10080", "10090", "10130", "10140", "10150", "10160"]
    assert not m.iloc[:feb].any().any()                                   # 最初の一覧の月は、対象が無い（8.2 の 3）
    assert sorted(m.columns[m.iloc[feb]]) == sorted([*small, "10030"]) and m.iloc[feb:mar].all().equals(m.iloc[feb])
    assert sorted(m.columns[m.iloc[mar]]) == small and m.iloc[mar:].all().equals(m.iloc[mar])
    assert list(m.index) == list(idx) and list(m.columns) == codes


def test_names_and_codes_that_are_not_known_are_counted_and_left_out():
    odd = S.list_oddities(_lists())
    assert odd == {"scales": {"New Index": 2}, "markets": {"0999": 2, "（空）": 2}, "no_market": []}
    bare = {d: df.assign(market="") for d, df in _lists().items()}        # 市場区分の項目が無い一覧（S.month_lists は、空の文字を入れる）
    assert S.list_oddities(bare) == {"scales": {"New Index": 2}, "markets": {}, "no_market": ["2024-01-31", "2024-02-29"]}
    half = dict(_lists(), **{"2024-02-29": bare["2024-02-29"]})
    assert S.list_oddities(half) == {"scales": {"New Index": 2}, "markets": {"0999": 1, "（空）": 1}, "no_market": ["2024-02-29"]}
    assert not S.small_listed(bare, pd.bdate_range("2024-02-01", "2024-03-15"), ["10040", "10050"]).any().any()
    assert S.market_code(pd.Series(["111", " 0112", "0113 ", "nan", "", "None", "109"])).tolist() == ["0111", "0112", "0113", "", "", "", "0109"]


def test_the_liquidity_line_looks_at_the_60_days_before_the_day():
    idx = pd.bdate_range("2020-01-06", periods=70)
    v = pd.DataFrame(40e6, index=idx, columns=list("abcdefgh"))
    v.iloc[:6, 1] = 0.0                                                   # b: 最初の 6 日は売買が無い
    v.iloc[:5, 2] = np.nan                                                # c: 最初の 5 日は値が無い（0 円と数える）
    v["d"], v["e"] = 29.9e6, 30e6                                         # d: まん中が線の少し下。e: ちょうど線
    v.iloc[:29, 5], v.iloc[29:, 5] = 500e6, 20e6                          # f: 平均は大きいが、まん中は 2,000 万円
    v.iloc[:10, 6] = 0.0                                                  # g: 最初の 10 日は売買が無い
    v.iloc[60, 7] = 0.0                                                   # h: その日だけ売買が無い（その日の分は、まだ見えない）
    q = R.liquid(v)
    assert q.dtypes.eq(bool).all() and list(q.index) == list(idx) and list(q.columns) == list(v.columns)
    assert not q.iloc[:60].any().any()                                    # 60 営業日そろうまでは、対象が無い
    assert q["a"].iloc[60:].all() and q["h"].iloc[60:].all()
    assert not q["b"].iloc[60] and q["b"].iloc[61:].all()                 # 60 日のうち 54 日 → 通らない。55 日になった日から通る
    assert q["c"].iloc[60:].all()                                         # 55 日ちょうどは通る
    assert not q["d"].any() and q["e"].iloc[60:].all() and not q["f"].any()
    assert not q["g"].iloc[:65].any() and q["g"].iloc[65:].all()          # 前の日までの 60 日で数える（その日は入れない）
    loose = R.liquid(v, days=10, traded=9, median=20e6)
    assert not loose.iloc[:10].any().any() and loose["f"].iloc[10:].all() and loose["d"].iloc[10:].all()
    assert not loose["b"].iloc[:15].any() and loose["b"].iloc[15:].all() and not loose["g"].iloc[:19].any() and loose["g"].iloc[19:].all()


def test_the_small_world_is_built_from_the_fetched_files(tmp_path, monkeypatch):
    from tests import test_survivorship as T

    T.world(tmp_path)
    panel = S.load_panel(tmp_path, log=TR.quiet)
    lists, _ = S.month_lists(tmp_path)
    for name, value in (("LIQ_DAYS", 10), ("LIQ_TRADED", 9), ("LIQ_MEDIAN", 600_000)):
        monkeypatch.setattr(R, name, value)
    u = R.build_small(panel, lists)
    assert list(u.close.columns) == [T.E, T.G] == list(u.pit.columns) == list(u.now.columns) == list(u.value.columns)   # D は、まん中が線に届かない
    assert not u.now.any().any() and not u.dividends and u.skip is not None
    feb = u.index.get_loc(pd.Timestamp("2024-02-01"))
    assert not u.pit.iloc[:feb].any().any() and u.pit.iloc[feb:].all().all()        # 1 月末の一覧は、2 月の最初の営業日から
    assert u.value.equals(panel.value[[T.E, T.G]]) and u.close.equals(S.adjusted(panel)[1][[T.E, T.G]])
    monkeypatch.setattr(R, "LIQ_MEDIAN", 750_000)
    assert list(R.build_small(panel, lists).close.columns) == [T.E]                 # G（1 日 70 万円）は、線に届かない
    monkeypatch.setattr(R, "LIQ_TRADED", 10)
    late = R.build_small(panel, lists)
    assert not late.pit[T.E].iloc[feb] and late.pit[T.E].iloc[feb + 1:].all()       # 1 月 18 日に売買が無い: その日が 10 日の窓から出るまで、通らない
    monkeypatch.setattr(R, "LIQ_MEDIAN", 400_000)
    wide = R.build_small(panel, lists)
    mar = u.index.get_loc(pd.Timestamp("2024-03-01"))
    assert list(wide.close.columns) == [T.D, T.E, T.G]
    assert wide.pit[T.D].iloc[feb:mar].all() and not wide.pit[T.D].iloc[mar:].any()  # D は、2 月末の一覧で TOPIX500 に上がる
    div = pd.DataFrame({"code": [T.E, T.A], "ex_date": [u.index[30], u.index[30]], "amount": [8.0, 8.0]})
    paid = R.build_small(panel, lists, dividends=div)
    assert paid.dividends and paid.skip is None and paid.ret["unplaced"] == 0       # 対象の外の会社の配当は、数えない
    assert not R.build_small(panel, lists, dividends=div, use_dividends=False).dividends
    seen = []
    monkeypatch.setattr(S, "adjusted", lambda p: seen.append(1) or (_ for _ in ()).throw(AssertionError("作り直さない")))
    again = R.build_small(panel, lists, prices=(wide.open.reindex(columns=panel.close.columns), panel.close))
    assert not seen and list(again.close.columns) == [T.D, T.E, T.G]                # 渡した値段の表を、そのまま使う


def test_the_small_world_cannot_be_built_without_market_codes(tmp_path):
    from tests import test_survivorship as T

    T.world(tmp_path)
    panel = S.load_panel(tmp_path, log=TR.quiet)
    lists, _ = S.month_lists(tmp_path)
    lists["2024-02-29"] = lists["2024-02-29"].assign(market="")
    with pytest.raises(J.Stop, match="市場区分の項目が無い一覧 1（2024-02-29）。株の市場の会社を選べない"):
        R.build_small(panel, lists)
    many = {f"2024-{m:02d}-28": lists["2024-02-29"] for m in range(1, 8)}  # 多いときは、初めの 5 つだけを書く
    with pytest.raises(J.Stop, match="一覧 7（2024-01-28、2024-02-28、2024-03-28、2024-04-28、2024-05-28 ほか）。"):
        R.build_small(panel, many)
    five = {d: many[d] for d in sorted(many)[:5]}
    with pytest.raises(J.Stop, match="一覧 5（2024-01-28、2024-02-28、2024-03-28、2024-04-28、2024-05-28）。"):
        R.build_small(panel, five)


# --------------------------------------------------------------------------- 判定（8.8 の 60・61）
def _quarterly(w: R.World, seed: int = 0, share: float = 0.7, first: int = 70) -> pd.DataFrame:
    """作った開示の表: 会社の 7 割が、世界の終わりまで、四半期ごとに決算短信を出す（出す日は、四半期ごとに 4 つの日のどれかに集まる）。

    予想は、出すたびに −10%・±0%・+6%・+20% のどれかだけ動く。時刻は 11:30・15:00・なし。
    """
    rng = np.random.default_rng(seed)
    start = w.index[first]
    docs, moves, times = (Q1, Q2, Q3, FY), (-0.10, 0.0, 0.06, 0.20), ("11:30:00", "15:00:00", "")
    rows = []
    for code in w.close.columns:
        if rng.random() > share:
            continue
        level, day, k = 100.0, start + pd.Timedelta(days=int(rng.choice((0, 7, 14, 21)))), 0
        while day <= w.index[-1]:
            doc, fy = docs[k % 4], f"{start.year + 1 + k // 4}-03-31"
            level *= 1 + rng.choice(moves)
            when = rng.choice(times)
            if doc == FY:
                rows.append(row(f"{day:%Y-%m-%d}", doc, fy=fy, nx=round(level, 4), np_=round(level / (1 + rng.choice(moves)), 4), code=code, time=when))
            else:
                rows.append(row(f"{day:%Y-%m-%d}", doc, fy=fy, fnp=round(level, 4), code=code, time=when))
            day, k = day + pd.Timedelta(days=91), k + 1
    return F.table(pd.DataFrame(rows).astype(str))


def _small_world(days: int = 1400, names: int = 50, seed: int = 0, first: int = 60):
    """小さい会社の世界: 対象ができるのは first 日目から。10 社は対象に入らず、10 社は途中（700 日目）から入る。"""
    open_, close = TR.plain(days, names, seed, start="2010-01-04")
    cols, row_ = np.arange(names)[None, :], np.arange(days)[:, None]
    pit = pd.DataFrame((row_ >= first) & (cols >= 10) & ((cols >= 20) | (row_ >= 700)), close.index, close.columns)
    u = TR.make(open_, close, pit=pit, now=TR.mask(close))
    return u, _quarterly(u, seed)


def test_the_small_test_counts_from_the_first_day_of_its_universe_and_halves_the_months():
    u, t = _small_world()
    T = R.event_tables(u, F.events(t))
    elig = R.eligible(u, u.pit)
    start = f"{u.index[60]:%Y-%m-%d}"
    a = R.event_arm(u, T["up"], T["has"], elig, 20, start=start)
    out = R.small_test(u, t, TE.INFO, 109, draws=20)
    d = out["d"]
    pd.testing.assert_series_equal(d, a["d"])
    n = len(d)
    assert n == 63 and d.index[0] == pd.Timestamp("2010-03-31") and (a["sel"].sum(axis=1) > 0).sum() > 100
    assert a["pool"].sum() > 2 * a["sel"].sum()                           # 同じ日に開示のあった会社は、引き上げのあった会社より多い
    assert out["split"] == "2012-10-01" and int((d.index < out["split"]).sum()) == 31 and int((d.index >= out["split"]).sum()) == 32
    v = R.verdicts(a["d"], a["placebo"], 109, "2012-10-01")
    assert {k: out["pit"][k] for k in ("n", "mean", "mean1", "mean2", "t", "t2", "threshold", "placebo", "verdict", "verdict_first", "pass3")} == \
        {k: v[k] for k in ("n", "mean", "mean1", "mean2", "t", "t2", "threshold", "placebo", "verdict", "verdict_first", "pass3")}
    assert v["threshold"] != R.verdicts(a["d"], a["placebo"], 103, "2012-10-01")["threshold"]     # 参考の線は、渡した試した数の基準
    assert out["gross"] == a["real"] and out["control"] is None and out["check"] is None and out["bias"] is None and out["first_only"] is True
    m = np.asarray(u.index >= start)
    r1 = R.event_arm(u, T["next"], T["has"], elig, 20, start=start)
    assert out["columns"] == {"R1": {**R._stat(r1["d"], "2012-10-01"), "events": int(r1["sel"][m].sum()), "placebo": r1["placebo"]}}
    assert 0 < out["columns"]["R1"]["events"] < int(a["sel"][m].sum()) == out["facts"]["events"]
    refs = R.references(u, a, weights=R.event_book, start=start, monthly=R.month_plain)
    assert out["refs"]["unclipped"] == refs["unclipped"] and out["refs"]["big"] == refs["big"] and out["refs"]["last_days"] == refs["last_days"]
    row_ = R.small_outcome(v["verdict_first"], refs["unclipped"]["mean"], out["columns"]["R1"]["mean"])
    assert out["rows"] == {"verdict_first": row_, "verdict": row_} and out["notes"] == []
    members = pd.Series(elig.to_numpy().sum(axis=1), index=u.index)[m]
    assert out["facts"]["start"] == start and out["facts"]["members"] == {int(y): float(x) for y, x in members.groupby(members.index.year).mean().items()}
    assert out["facts"]["members"][2010] == pytest.approx(30.0) and out["facts"]["members"][2015] == pytest.approx(40.0)
    even, t2 = _small_world(days=1420)
    d2 = R.small_test(even, t2, TE.INFO, 109, draws=5)["d"]
    split = R.small_test(even, t2, TE.INFO, 109, draws=5)["split"]
    assert len(d2) == 64 and int((d2.index < split).sum()) == 32 == int((d2.index >= split).sum())


def test_the_small_test_counts_only_the_companies_that_can_be_traded_that_day():
    base, t = _small_world()
    open_, close = base.open.copy(), base.close.copy()
    open_.iloc[500:, 25], close.iloc[500:, 25] = np.nan, np.nan           # 対象の表には残ったまま、値段が無くなる会社
    u = TR.make(open_, close, pit=base.pit, now=base.now)
    elig, start = R.eligible(u, u.pit), f"{u.index[60]:%Y-%m-%d}"
    assert u.pit.iloc[500:, 25].all() and not elig.iloc[500:, 25].any()
    T = R.event_tables(u, F.events(t))
    a, wrong = (R.event_arm(u, T["up"], T["has"], e, 5, start=start) for e in (elig, u.pit))
    out = R.small_test(u, t, TE.INFO, 109, draws=5)
    pd.testing.assert_series_equal(out["d"], a["d"])
    assert not np.allclose(a["d"].to_numpy(), wrong["d"].to_numpy())      # 対象の表のままで数えれば、違う数になる世界
    assert out["facts"]["members"][2010] == pytest.approx(30.0) and out["facts"]["members"][2013] == pytest.approx(39.0)


def test_the_small_test_notes_when_annual_events_cannot_be_made():
    u, t = _small_world()
    note = ["来期の予想か今期の実績の項目が無いので、本決算の事象は作っていない。期中の事象だけで判定した（8.2 の 6）"]
    for missing in ("nx", "np"):
        info = {**TE.INFO, "names": {**TE.INFO["names"], missing: None}}
        assert R.small_test(u, t, info, 109, draws=3)["notes"] == note


def test_events_before_the_universe_exists_are_not_counted_and_corrections_are_not_used():
    u, t = _small_world()
    again = t[t["kind"] == 3].head(40).assign(date=lambda x: x["date"] + pd.Timedelta(days=12), fnp=lambda x: x["fnp"] * 1.5)   # 3Q の出し直し
    t2 = pd.concat([t, again], ignore_index=True)
    out, out2 = R.small_test(u, t, TE.INFO, 109, draws=5), R.small_test(u, t2, TE.INFO, 109, draws=5)
    T, Tc = R.event_tables(u, F.events(t2)), R.event_tables(u, F.events(t2, corrections=True))
    assert (Tc["up"] != T["up"]).any()                                    # 訂正とみなした開示を読めば、事象が変わる世界
    pd.testing.assert_series_equal(out["d"], out2["d"])                   # 読まないので、変わらない
    whole, t3 = _small_world(days=1500)
    early, _ = _small_world(days=1500, first=200)                         # 対象ができるのが遅い世界（2010-10）: その前の開示は、事象にならない
    base, late = R.small_test(whole, t3, TE.INFO, 109, draws=5), R.small_test(early, t3, TE.INFO, 109, draws=5)
    assert late["facts"]["start"] == f"{early.index[200]:%Y-%m-%d}" and late["d"].index[0] == pd.Timestamp("2010-10-31")
    assert late["facts"]["events"] < base["facts"]["events"] and len(late["d"]) == 61 < len(base["d"])
    up, before = R.event_tables(early, F.events(t3))["up"], np.asarray(early.index < early.index[200])
    assert late["facts"]["events"] == int((up & R.eligible(early, early.pit).to_numpy())[~before].sum()) and up[before].any()


def test_the_small_test_gives_no_numbers_with_fewer_than_60_months(monkeypatch):
    u, t = _small_world()
    assert R.SMALL_MIN_MONTHS == 60
    monkeypatch.setattr(R, "SMALL_MIN_MONTHS", 64)
    short = R.small_test(u, t, TE.INFO, 109, draws=5)
    assert short == {"skipped": "数が足りない（判定しない。8.8 の 61）: 月の数 63（最低 64）。成績は出さない・試した数に入れない"}
    monkeypatch.setattr(R, "SMALL_MIN_MONTHS", 63)
    assert "skipped" not in R.small_test(u, t, TE.INFO, 109, draws=5)     # ちょうど足りれば、判定する
    nobody = replace(u, pit=TR.mask(u.close))
    assert R.small_test(nobody, t, TE.INFO, 109, draws=5) == {"skipped": "対象の会社が 1 社も無い（8.8 の 59）。計算しない・試した数に入れない"}


@pytest.mark.parametrize(("verdict", "unclipped", "tradable", "row", "recommend", "words"), [
    ("使えそう", 0.01, 0.01, "記録の候補", True, []),
    ("使えそう", 0.0, 0.01, "記録の候補", False, ["切り捨てに頼った利益"]),
    ("使えそう", -0.01, 0.01, "記録の候補", False, ["切り捨てに頼った利益"]),
    ("使えそう", 0.01, 0.0, "記録の候補", False, ["運用で買える形では利益が見えていない"]),
    ("使えそう", 0.01, float("nan"), "記録の候補", False, ["運用で買える形では利益が見えていない"]),
    ("使えそう", float("nan"), -0.01, "記録の候補", False, ["切り捨てに頼った利益", "運用で買える形では利益が見えていない"]),
    ("まだ判断できない", 0.01, 0.01, "何もしない", False, []),
    ("まだ判断できない", -0.01, -0.01, "何もしない", False, []),
    ("使えない", 0.01, 0.01, "閉じる", False, []),
    ("判定できない", 0.01, 0.01, "判定しない", False, []),
])
def test_what_follows_the_verdict_of_the_small_test(verdict, unclipped, tradable, row, recommend, words):
    o = R.small_outcome(verdict, unclipped, tradable)
    assert o["row"] == row and o["recommend"] is recommend and o["money"] is False and o["closed"] is (verdict == "使えない")
    assert o["text"].startswith(R.SMALL_ROWS[row]) and all(x in o["text"] for x in words)
    assert o["text"].count("次の段を勧めない") == len(words)
    if row == "記録の候補":
        assert "お金は入れない" in o["text"] and "利用者が決める" in o["text"]


def test_a_lift_after_the_events_is_found_in_the_small_world_and_noise_is_not():
    u, t = _small_world()
    T = R.event_tables(u, F.events(t))
    flat = R.small_test(u, t, TE.INFO, 109, draws=60)
    good = R.small_test(TE._lift(u, T["up"], 0.004), t, TE.INFO, 109, draws=60)
    assert flat["pit"]["verdict_first"] == "使えない" and flat["rows"]["verdict_first"]["row"] == "閉じる"
    assert good["pit"]["verdict_first"] == "使えそう" and good["pit"]["placebo"] >= 0.95 and good["pit"]["pass3"]
    assert good["rows"]["verdict"]["row"] == "記録の候補" and good["rows"]["verdict"]["recommend"] and not good["rows"]["verdict"]["money"]
    late_only = R.small_test(TE._lift(TE._lift(u, T["next"], -0.004), T["up"] & ~T["next"], 0.04), t, TE.INFO, 109, draws=60)
    assert late_only["pit"]["verdict_first"] == "使えそう" and late_only["columns"]["R1"]["mean"] < 0     # その日の判断の事象だけが良い世界
    assert not late_only["rows"]["verdict_first"]["recommend"] and "運用で買える形では利益が見えていない" in late_only["rows"]["verdict_first"]["text"]
    assert late_only["notes"] == []


def test_the_reading_with_the_registered_line_is_only_a_reference(monkeypatch):
    u, t = _small_world()
    T = R.event_tables(u, F.events(t))
    monkeypatch.setattr(R, "verdicts", lambda d, placebo, n, split: {"n": len(d), "mean": 0.01, "mean1": 0.01, "mean2": 0.01, "t": 2.0, "t2": 2.0,
                                                                     "placebo": placebo, "verdict": "まだ判断できない", "verdict_first": "使えそう",
                                                                     "pass3": True})
    out = R.small_test(TE._lift(u, T["up"], 0.004), t, TE.INFO, 109, draws=5)
    assert out["rows"]["verdict"]["row"] == out["rows"]["verdict_first"]["row"] == "記録の候補"     # 行は、「1 回目として」の判定だけで決める
    assert out["rows"]["verdict_first"]["recommend"] and out["refs"]["last_days"]["mean"] > 0
    real = R.references
    monkeypatch.setattr(R, "references", lambda *a, **k: {**real(*a, **k), "unclipped": {"n": 63, "mean": -0.01, "t": -1.0}})
    cut = R.small_test(TE._lift(u, T["up"], 0.004), t, TE.INFO, 109, draws=5)                       # 切り捨てない版だけがマイナスの世界
    assert cut["refs"]["last_days"]["mean"] > 0 and not cut["rows"]["verdict_first"]["recommend"]
    assert "切り捨てに頼った利益" in cut["rows"]["verdict_first"]["text"]


# --------------------------------------------------------------------------- 通しの計算と報告
def got_threshold(r: dict) -> float:
    return r["tests"]["S-E1s"]["pit"]["threshold"]


def _study(monkeypatch, months: int = 6, **kw):
    w, t, _ = TE._event_study(monkeypatch)
    monkeypatch.setattr(R, "SMALL_MIN_MONTHS", months)
    cols, days = np.arange(w.close.shape[1])[None, :], np.arange(len(w.index))[:, None]
    u = replace(w, pit=pd.DataFrame((cols >= 60) & (days >= 45), w.index, w.close.columns), now=TR.mask(w.close))
    r = R.study(w, 103, 6, "first", weekly=False, scorer=TR._scorer(0.5), draws=20, flips=300, log=TR.quiet, fins=(t, TE.INFO), small=u, **kw)
    return r, w, u, t


def test_the_study_adds_the_small_test_and_counts_it_among_the_chances(monkeypatch):
    seen, real = [], R.small_test
    monkeypatch.setattr(R, "small_test", lambda *a, **k: seen.append((a[3:], k)) or real(*a, **k))
    r, w, u, t = _study(monkeypatch)
    assert seen == [((109, 20), {})]                                      # 線は、計画した最後の数（103 + 6）。でたらめの回数も、渡したまま
    assert list(r["tests"]) == ["S-M2", "S-F1", "S-M2b", "S-E1", "S-J7", "S-E1s"] and r["done"] == ["S-M2", "S-F1", "S-E1", "S-E1s"]
    one = R.small_test(u, t, TE.INFO, 109, draws=20)
    assert got_threshold(r) == one["pit"]["threshold"] == R.expected_max_z(109)
    got = r["tests"]["S-E1s"]
    pd.testing.assert_series_equal(got["d"], one["d"])
    assert got["pit"]["t"] == one["pit"]["t"] and got["split"] == one["split"] == "2018-04-01" and got["facts"] == one["facts"]
    assert got["facts"]["start"] == f"{w.index[45]:%Y-%m-%d}" and got["pit"]["n"] == 14
    series = {n: r["tests"][n]["d"] for n in r["done"]}
    cuts = {"S-M2": R.SPLIT, "S-F1": R.SPLIT, "S-E1": "2018-03-01", "S-E1s": got["split"]}
    by_hand = R.W.chance(sum(r["tests"][n]["pit"]["pass3"] for n in r["done"]), R.flip_counts(series, cuts, n=300))
    assert r["chance"] == by_hand
    moved = dict(cuts, **{"S-E1s": "2018-06-01"})
    assert (R.flip_counts(series, moved, n=300) != R.flip_counts(series, cuts, n=300)).any()      # 境を動かせば、数が変わる世界


def test_the_small_test_is_left_out_or_skipped_with_its_reason(monkeypatch):
    w, t, _ = TE._event_study(monkeypatch)
    u = replace(w, now=TR.mask(w.close))
    run = lambda **kw: R.study(w, 103, 6, "first", weekly=False, scorer=TR._scorer(0.5), draws=5, flips=50, log=TR.quiet, **kw)
    assert "S-E1s" not in run(fins=(t, TE.INFO))["tests"]
    no = run(fins=(t, TE.INFO), small="一覧に、市場区分の項目が無い")
    assert no["tests"]["S-E1s"] == {"skipped": "作れない（8.8 の 59。試した数に入れない）: 一覧に、市場区分の項目が無い"} and "S-E1s" not in no["done"]
    both = run(fins="決算期の項目が無い", small=u)
    assert both["tests"]["S-E1s"] == {"skipped": "作れない（財務を使えない。8.2 の 6。試した数に入れない）: 決算期の項目が無い"}
    assert both["done"] == ["S-M2", "S-F1"]
    neither = run(fins="決算期の項目が無い", small="一覧に、市場区分の項目が無い")     # 両方とも作れないときは、先に、小さい会社の表の理由
    assert neither["tests"]["S-E1s"] == no["tests"]["S-E1s"] and neither["tests"]["S-E1"]["skipped"].endswith("決算期の項目が無い")
    short = run(fins=(t, TE.INFO), small=u)                               # 15 か月しか無い世界: 月が足りない
    assert short["tests"]["S-E1s"]["skipped"].startswith("数が足りない（判定しない。8.8 の 61）") and "S-E1s" not in short["done"]
    with pytest.raises(ValueError, match="財務の表が要る"):
        run(small=u)


def test_the_report_shows_the_small_test_without_control_or_confirmation(monkeypatch):
    r = _study(monkeypatch)[0]
    got = r["tests"]["S-E1s"]
    v, c, f = got["pit"], got["columns"]["R1"], got["facts"]
    text = R.report(r)
    lines = text.splitlines()
    head = next(x for x in lines if x.startswith("- S-E1s"))
    assert head == (f"- S-E1s（小さい会社）の判定の期間は {f['start']}〜（対象の会社ができた最初の日）、前半・後半の境は 2018-04（月の数で半分）。"
                    "判定は「1 回目として」だけ（ほかの検証の読み方に関係なく。8.8 の 61）。対照の版・確認は無い")
    table = next(x for x in lines if x.startswith("| S-E1s（"))
    assert table == (f"| S-E1s（{R.LABELS['S-E1s']}） | **{v['verdict_first']}** | {v['verdict']} | 14 | {R._pct(v['mean'], 2)}（{R._pct(12 * v['mean'])}） | "
                     f"{R._pct(v['mean1'], 2)} | {R._pct(v['mean2'], 2)} | {R._num(v['t'])} | {R._num(v['t2'])} | {R._share(v['placebo'])} | – | – |")
    i = next(k for k, x in enumerate(lines) if x.startswith("- **S-E1s → "))
    row_ = got["rows"]["verdict_first"]
    assert lines[i] == f"- **S-E1s → {row_['row']}**: {row_['text']}"
    members = "、".join(f"{y}: {x:,.0f}" for y, x in f["members"].items())
    assert lines[i + 1] == (f"  - 確認は無い（期間の全部が、使っていないデータ。対照の版も無い。8.8 の 61）。事象の数 {f['events']:,}。"
                            f"対象の会社の数（その日に売買できる会社。年ごとの平均）: {members}")
    second = text[text.index("## 2. 対照"):text.index("## 3. 参考")]
    assert "| S-E1 |" in second and "S-E1s" not in second                  # 対照の表には出さない
    third = text[text.index("## 3. 参考"):]
    k = third.splitlines().index("- S-E1s")
    assert third.splitlines()[k + 1].startswith("  - ±30% にそろえない版（8.3）: 月の平均 " + R._pct(got["refs"]["unclipped"]["mean"], 2))
    assert (f"  - 運用で買える開示だけの版（R1。8.4 と同じ読み方）: 事象 {c['events']:,}・{c['n']} か月・月の平均 {R._pct(c['mean'], 2)}（年率 {R._pct(12 * c['mean'])}）・"
            f"t 値 {R._num(c['t'])}・前半 {R._pct(c['mean1'], 2)}・後半 {R._pct(c['mean2'], 2)}・偶然より良い割合 {R._share(c['placebo'])}") in third.splitlines()
    assert "お金を入れる検討に進めるもの: " in text and "S-E1s" not in next(x for x in lines if x.startswith("- お金を入れる検討に進めるもの"))
    reg = R.report({**r, "reading": "registered"})                        # ほかの検証を「登録どおり」で読んでも、S-E1s の列は変わらない
    assert table in reg.splitlines()
    assert R.LABELS["S-E1s"] == "予想を 5% 以上引き上げた開示の後に 5 日。小さい会社" != R.LABELS["S-E1"]
    two = {**r, "tests": {**r["tests"], "S-E1s": {**got, "pit": {**v, "verdict_first": "使えそう", "verdict": "まだ判断できない"}}}}
    for reading in ("first", "registered"):                              # どちらの読み方でも、太字は「1 回目として」、参考が「登録どおり」
        line = next(x for x in R.report({**two, "reading": reading}).splitlines() if x.startswith("| S-E1s（"))
        assert line.startswith(f"| S-E1s（{R.LABELS['S-E1s']}） | **使えそう** | まだ判断できない | 14 | ")
    skipped = R.report({**r, "tests": {**r["tests"], "S-E1s": {"skipped": "数が足りない"}}, "done": ["S-M2", "S-F1", "S-E1"]})
    assert f"- **S-E1s（{R.LABELS['S-E1s']}）: 計算していない** — 数が足りない" in skipped.splitlines() and "- S-E1s（小さい会社）" not in skipped


# --------------------------------------------------------------------------- 予行（数だけ。./cfd jquants recheck --check に出す）
def _loose(monkeypatch, median: float = 400_000, traded: int = 9) -> None:
    """売買しやすさの線を、3 か月の作り物に合わせて緩める（前の日までの 10 日のうち traded 日・まん中 median 円）。"""
    for name, value in (("LIQ_DAYS", 10), ("LIQ_TRADED", traded), ("LIQ_MEDIAN", median)):
        monkeypatch.setattr(R, name, value)


def _small_part(lines: list[str]) -> list[str]:
    return lines[lines.index(R.SMALL_HEAD) + 1:lines.index(R.STRADDLE_HEAD)]


def _rewrite(root, kind: str, day: str, change) -> None:
    """取ってあるファイル（kind ＝ master・bars など）の 1 日分を、書き換える（change は、行の一覧を受け取って、新しい行の一覧を返す）。"""
    from tests import test_survivorship as T

    w = T.Files(root, "premium")
    w.state = J.load_state(root)
    rows = J.read_day(root, kind, day).to_dict("records")
    w.put(kind, day, change(rows))
    w.save()


def _relist(root, day: str, change) -> None:
    """取ってある月末の一覧を、書き換える。"""
    _rewrite(root, "master", day, change)


def test_the_rehearsal_counts_the_small_universe_and_its_events(tmp_path, monkeypatch):
    root, uni = TE._fins_files(tmp_path)
    _loose(monkeypatch)
    lines, warns = R.rehearse(root, universe=uni)
    assert lines.index(R.SMALL_HEAD) > lines.index(R.EVENT_HEAD) and "値動きの成績は出さない" in R.SMALL_HEAD
    assert _small_part(lines) == [
        "- 月末の一覧 3 枚の、見込みに無い名前: 規模の区分 無い・市場区分のコード 無い。市場区分の項目の無い一覧: 0",
        "- 対象の会社ができた最初の日: 2024-02-01（売買代金の線は、前の日までの 10 営業日で見るので、データの始まりから 10 営業日は、対象が無い）",
        ("- 対象の会社の数（最初の日からの、1 日あたりの平均。年ごと。左 ＝ 一覧の決まり〈規模・市場〉に合う会社、"
         "右 ＝ そのうち、売買代金の線も通って、その日に売買できる会社）: 2024: 2 → 2"),                    # 2 月は D・E・G、3 月は E・G（平均 2.5）
        "- S-E1s の事象（判断の日に、対象で売買できる会社。株 × 日。2024-02〜）: 2。年ごと: 2024 2",       # D（+20%）と E（+5% ちょうど）の 2/7
        "- でたらめな選び直しの母集団（同じ判断の日に、決算短信か業績予想の修正のあった対象の会社。株 × 日）: 2。R1（判断の日が開示の日より後）の事象: 2",
        "- 判定の月の数: 2（60 か月以上が要る。届かなければ「数が足りない（判定しない）」。無料の試しでは、届かないのが当たり前）",
    ]
    assert not any("小さい会社" in x or "S-E1s" in x or "規模の区分" in x or "市場区分" in x for x in warns)
    _loose(monkeypatch, median=750_000)                                   # D（1 日 50 万円台）と G（70 万円）は、線に届かない
    part = _small_part(R.rehearse(root, universe=uni)[0])
    assert part[1].startswith("- 対象の会社ができた最初の日: 2024-02-01（") and part[2].endswith("）: 2024: 2 → 1")
    assert part[3].endswith("2024-02〜）: 1。年ごと: 2024 1") and part[4].endswith("株 × 日）: 1。R1（判断の日が開示の日より後）の事象: 1")
    _loose(monkeypatch, median=750_000, traded=10)                        # E は 1 月 18 日に売買が無い: 2 月 1 日は通らない
    part = _small_part(R.rehearse(root, universe=uni)[0])
    assert part[1].startswith("- 対象の会社ができた最初の日: 2024-02-02（") and part[2].endswith("）: 2024: 2 → 1") and part[5].startswith("- 判定の月の数: 2（")


def test_the_rehearsal_tells_events_the_pool_and_the_tradable_events_apart(tmp_path, monkeypatch):
    from tests import test_survivorship as T

    fy = "2024-03-31"
    extra = [row("2024-01-10", Q2, fy=fy, fnp=100, code=T.G), row("2024-02-20", Q3, fy=fy, fnp=130, code=T.G, time="11:30:00"),   # G: 2/20 の 11:30 → その日
             row("2024-02-20", TE.REV, fy=fy, fnp=105, code=T.E, time="09:00:00"),                                              # E: 同じ日に、変わらない修正
             row("2024-03-01", TE.REV, fy=fy, fnp=143, code=T.G)]                                                               # G: 3/1 の 15:00 → 3/4 に +10%
    root, uni = TE._fins_files(tmp_path, extra=extra)
    _loose(monkeypatch)
    part = _small_part(R.rehearse(root, universe=uni)[0])
    assert part[3].endswith("2024-02〜）: 4。年ごと: 2024 4")              # D・E の 2/7、G の 2/20 と 3/4
    assert part[4].endswith("株 × 日）: 5。R1（判断の日が開示の日より後）の事象: 3")   # 母集団は、それに E の 2/20 を足した 5 つ。G の 2/20 は、開示の日の判断
    monkeypatch.setattr(R, "SMALL_MIN_MONTHS", 2)
    assert _small_part(R.rehearse(root, universe=uni)[0])[5].startswith("- 判定の月の数: 2（2 か月以上が要る。")


def test_the_rehearsal_counts_the_first_day_of_the_universe_and_only_tradable_companies(tmp_path, monkeypatch):
    from tests import test_survivorship as T

    fy = "2024-03-31"
    extra = [row("2024-01-10", Q2, fy=fy, fnp=100, code=T.G), row("2024-02-01", Q3, fy=fy, fnp=130, code=T.G, time="11:30:00"),   # G: 対象ができた最初の日に +30%
             row("2024-02-20", Q3, fy=fy, fnp=200, code=T.E)]             # E: 同じ四半期の 2 つ目（訂正とみなす: 事象にも母集団にも入れない）
    root, uni = TE._fins_files(tmp_path, extra=extra)
    _loose(monkeypatch)
    part = _small_part(R.rehearse(root, universe=uni)[0])
    assert part[1].startswith("- 対象の会社ができた最初の日: 2024-02-01（") and part[3].endswith("2024-02〜）: 3。年ごと: 2024 3")   # 最初の日の事象も、年の数に入る
    assert part[4].endswith("株 × 日）: 3。R1（判断の日が開示の日より後）の事象: 2")
    _rewrite(root, "bars", "2024-02-07", lambda rows: [r for r in rows if r["Code"] != T.E])     # E は、事象の日（2/7）に売買が無い
    part = _small_part(R.rehearse(root, universe=uni)[0])
    assert part[3].endswith("2024-02〜）: 2。年ごと: 2024 2")                # 売買できない日の事象は、数えない
    assert part[4].endswith("株 × 日）: 2。R1（判断の日が開示の日より後）の事象: 1")


def test_the_rehearsal_counts_the_years_of_the_small_universe_one_by_one(tmp_path, monkeypatch):
    from tests import test_survivorship as T

    root, uni = TE._fins_files(tmp_path)
    w = T.Files(root, "premium")
    w.state = J.load_state(root)
    for day in ("2023-11-29", "2023-11-30", "2023-12-27", "2023-12-28", "2023-12-29"):   # 前の年の 5 日（E は、1 日 30 万円）
        w.put("bars", day, [T.bar(day, c, p) for c, p in ((T.A, 1000.0), (T.D, 900.0), (T.E, 300.0), (T.G, 900.0))])
    for day, g in (("2023-11-30", "TOPIX Mid400"), ("2023-12-29", "-")):                  # 11 月末の一覧は 12 月に、12 月末の一覧は 1 月に使う
        w.put("master", day, [{"Date": day, "Code": c, "CoName": c, "ScaleCat": s, "Mkt": "0111", "MktNm": "プライム"}
                              for c, s in ((T.A, "TOPIX Core30"), (T.D, "-"), (T.E, "-"), (T.G, g))])
    w.save()
    for name, value in (("LIQ_DAYS", 2), ("LIQ_TRADED", 2), ("LIQ_MEDIAN", 400_000)):
        monkeypatch.setattr(R, name, value)
    part = _small_part(R.rehearse(root, universe=uni)[0])
    assert part[0].startswith("- 月末の一覧 5 枚の、")
    assert part[1].startswith("- 対象の会社ができた最初の日: 2023-12-27（売買代金の線は、前の日までの 2 営業日で見るので、データの始まりから 2 営業日は、")
    assert part[2].endswith("）: 2023: 2 → 1、2024: 3 → 3")                # 12 月は D・E のうち D だけ。1 月からは D・E・G（平均 2.7 → 2.6）
    assert part[5].startswith("- 判定の月の数: 4（")                        # 2023-12〜2024-03
    monkeypatch.setattr(R, "LIQ_DAYS", 5)                                 # 前の 5 日がそろうのは、1 月の最初の日から: 前の年は、数に出ない
    monkeypatch.setattr(R, "LIQ_TRADED", 5)
    part = _small_part(R.rehearse(root, universe=uni)[0])
    assert part[1].startswith("- 対象の会社ができた最初の日: 2024-01-04（売買代金の線は、前の日までの 5 営業日で見るので、データの始まりから 5 営業日は、")
    assert part[2].endswith("）: 2024: 3 → 3") and part[5].startswith("- 判定の月の数: 3（")


def test_the_rehearsal_warns_about_names_and_codes_it_does_not_know(tmp_path, monkeypatch):
    root, uni = TE._fins_files(tmp_path)
    _loose(monkeypatch)
    more = [{"Date": "2024-01-31", "Code": "88880", "CoName": "x", "ScaleCat": "New Index", "Mkt": "0111", "MktNm": "プライム"},
            {"Date": "2024-01-31", "Code": "88890", "CoName": "y", "ScaleCat": "-", "Mkt": "0999", "MktNm": "新しい市場"}]
    _relist(root, "2024-01-31", lambda rows: rows + more)
    lines, warns = R.rehearse(root, universe=uni)
    part = _small_part(lines)
    assert part[0] == "- 月末の一覧 3 枚の、見込みに無い名前: 規模の区分 New Index 1・市場区分のコード 0999 1。市場区分の項目の無い一覧: 0"
    assert len(part) == 6 and part[2].endswith("）: 2024: 2 → 2")          # 知らない名前の会社は、対象に入れずに、数える
    assert ("⚠ 規模の区分に、見込みに無い名前がある: New Index 1（その名前の会社は、S-E1s の対象に入れない。8.8 の 59。"
            "TOPIX500 の区分の名前が変わったのなら、その時点の対象も変わるので、計算の前に確かめる）") in warns
    assert "⚠ 市場区分に、見込みに無いコードがある: 0999 1（そのコードの会社は、S-E1s の対象に入れない。8.8 の 59）" in warns
    scale, market = "⚠ 規模の区分に、見込みに無い名前がある", "⚠ 市場区分に、見込みに無いコードがある"
    for sub, one, mine, other in (("s", more[:1], scale, market), ("m", more[1:], market, scale)):   # 片方だけなら、⚠ も片方だけ
        root, uni = TE._fins_files(tmp_path / sub)
        _relist(root, "2024-01-31", lambda rows, one=one: rows + one)
        warns = R.rehearse(root, universe=uni)[1]
        assert sum(x.startswith(mine) for x in warns) == 1 and not any(x.startswith(other) for x in warns)


def test_the_rehearsal_says_when_the_small_form_cannot_be_built(tmp_path, monkeypatch):
    root, uni = TE._fins_files(tmp_path / "a")
    _loose(monkeypatch)
    _relist(root, "2024-02-29", lambda rows: [{k: v for k, v in r.items() if k != "Mkt"} for r in rows])
    lines, warns = R.rehearse(root, universe=uni)
    assert _small_part(lines) == ["- 月末の一覧 3 枚の、見込みに無い名前: 規模の区分 無い・市場区分のコード 無い。市場区分の項目の無い一覧: 1"]
    assert "⚠ 小さい会社の版（S-E1s）は作れない: 市場区分の項目が無い一覧 1（2024-02-29）。株の市場の会社を選べない（8.8 の 59）" in warns
    root, uni = TE._fins_files(tmp_path / "b")
    _loose(monkeypatch, median=10**12)                                    # 線を通る会社が 1 社も無い
    lines, warns = R.rehearse(root, universe=uni)
    assert len(_small_part(lines)) == 1 and "⚠ 小さい会社の対象（8.8 の 59）が 1 社も無い（S-E1s は計算できない）" in warns
    root, uni = TE._fins_files(tmp_path / "c", drop=("CurFYEn",))         # 財務を使えない: 対象の数だけを出す
    _loose(monkeypatch)
    lines, warns = R.rehearse(root, universe=uni)
    part = _small_part(lines)
    assert len(part) == 5 and part[2].endswith("）: 2024: 2 → 2") and part[4].startswith("- 判定の月の数: 2（")
    assert part[3] == "- S-E1s の事象は数えない（財務の表を作れなかった。上の ⚠）"
    assert sum("作れない" in x for x in warns) == 1 and not any("小さい会社" in x for x in warns)   # ⚠ は、財務の 1 行だけ
    odd = [{"Date": "2024-01-31", "Code": "88880", "CoName": "x", "ScaleCat": "New Index", "Mkt": "0111", "MktNm": "プライム"}]
    root, uni = TE._fins_files(tmp_path / "e")                            # 知らない名前の ⚠ は、作れないときも残す
    _relist(root, "2024-01-31", lambda rows: rows + odd)
    _relist(root, "2024-02-29", lambda rows: [{k: v for k, v in r.items() if k != "Mkt"} for r in rows])
    warns = R.rehearse(root, universe=uni)[1]
    assert any(x.startswith("⚠ 規模の区分に、見込みに無い名前がある: New Index 1") for x in warns)
    assert any(x.startswith("⚠ 小さい会社の版（S-E1s）は作れない: 市場区分の項目が無い一覧 1") for x in warns)
    root, uni = TE._fins_files(tmp_path / "f")
    _relist(root, "2024-01-31", lambda rows: rows + odd)
    _loose(monkeypatch, median=10**12)
    warns = R.rehearse(root, universe=uni)[1]
    assert any(x.startswith("⚠ 規模の区分に、見込みに無い名前がある: New Index 1") for x in warns)
    assert "⚠ 小さい会社の対象（8.8 の 59）が 1 社も無い（S-E1s は計算できない）" in warns
    _loose(monkeypatch)
    root, uni = TE._fins_files(tmp_path / "d")
    monkeypatch.setattr(R, "small_counts", lambda *a, **k: (_ for _ in ()).throw(KeyError("形")))
    lines, warns = R.rehearse(root, universe=uni)
    assert _small_part(lines) == [] and "S-E1 の事象（" in "\n".join(lines) and "- 対照（今の 490 社）の決算: 3。" in lines[-1]   # 思わぬ所で止まっても、前後の行は残る
    assert any("⚠ 小さい会社の版（S-E1s）の予行が途中で止まった: KeyError: '形'（test_recheck_small.py:" in x for x in warns)


def test_the_rehearsal_reads_the_prices_and_the_financial_rows_only_once(tmp_path, monkeypatch):
    root, uni = TE._fins_files(tmp_path)
    _loose(monkeypatch)
    seen = {"adjusted": 0, "load": 0}
    adjusted, load = S.adjusted, F.load
    monkeypatch.setattr(S, "adjusted", lambda p: seen.update(adjusted=seen["adjusted"] + 1) or adjusted(p))
    monkeypatch.setattr(F, "load", lambda *a, **k: seen.update(load=seen["load"] + 1) or load(*a, **k))
    lines, _ = R.rehearse(root, universe=uni)
    assert seen == {"adjusted": 1, "load": 1} and len(_small_part(lines)) == 6
