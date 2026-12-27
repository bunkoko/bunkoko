"""キャリーの記録だけの売買（docs/carry.md 8 章）の試験。作ったデータだけを使う。"""

from __future__ import annotations

import importlib.util
import re
from argparse import Namespace
from pathlib import Path

import numpy as np
import pandas as pd

from cfdbot import carry_paper as P

ROOT = Path(__file__).resolve().parents[1]


def _script():
    spec = importlib.util.spec_from_file_location("carry_study_paper", ROOT / "scripts" / "carry_study.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_tickers_and_the_expiry_rule():
    assert P.ticker(2026, 12) == "CLZ26.NYM" and P.ticker(2027, 1) == "CLF27.NYM" and P.ticker(2026, 6) == "CLM26.NYM"
    # CLX26（2026 年 11 月限）の最終取引日は 2026-10-20（10-25 は日曜 → 10-23 の 3 営業日前）
    assert P.front_pair(pd.Timestamp("2026-10-20")) == ((2026, 11), (2026, 12))
    assert P.front_pair(pd.Timestamp("2026-10-21")) == ((2026, 12), (2027, 1))
    assert P.needed(pd.Timestamp("2026-10-01"), pd.Timestamp("2026-10-31")) == ["CLX26.NYM", "CLZ26.NYM", "CLF27.NYM"]
    assert P.month_complete(pd.Timestamp("2026-10-30"), pd.Timestamp("2026-10-31 06:30"))
    assert not P.month_complete(pd.Timestamp("2026-10-30"), pd.Timestamp("2026-10-30 20:00"))


def _contracts(start="2026-05-01", end="2028-12-31", backwardation=True, drift=0.0008, seed=0):
    """限月ごとの終値。どの限月も同じ値動きで、期先ほど 1 か月あたり 1% 安い（または高い）。"""
    days = pd.bdate_range(start, end)
    rng = np.random.default_rng(seed)
    base = 70 * np.exp(np.cumsum(rng.normal(drift, 0.01, len(days))))
    tickers = P.needed(days[0], days[-1] + pd.Timedelta(days=40))
    out = {}
    for i, t in enumerate(tickers):
        f = (0.99 if backwardation else 1.01) ** i
        out[t] = pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "close": base * f})
    front = pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "close": base})
    return out, front


def test_run_follows_the_sign_of_the_carry_and_judges_at_12_months():
    raw, front = _contracts()
    closes = {t: pd.Series(d["close"].to_numpy(), index=pd.to_datetime(d["date"])) for t, d in raw.items()}
    fr = pd.Series(front["close"].to_numpy(), index=pd.to_datetime(front["date"]))
    now = pd.Timestamp("2027-11-02 06:30")
    r = P.run(closes, fr, now)
    dec = r["decisions"]
    assert dec["month_end"].iloc[0] == pd.Timestamp("2026-10-30") and (dec["position"] == 1).all()   # 期近が高い → 買い
    assert dec["c1"].iloc[0] == "CLZ26.NYM" and dec["c2"].iloc[0] == "CLF27.NYM"
    assert len(r["monthly"]["cfd"]) == 12 and r["monthly"]["cfd"].index[0].month == 11
    assert r["monthly"]["futures"].sum() > r["monthly"]["cfd"].sum()                          # 先物は保有コストが無い
    # 限月の乗り換えの飛びは損益に混ぜない（どの限月も同じ値動きなので、損益は限月 1 の値動きとほぼ同じ）
    held = r["fr"]["ret"][r["fr"].index > pd.Timestamp("2026-11-01")]
    assert held.abs().max() < 0.06
    v = P.verdict(r["monthly"]["cfd"])
    assert v.startswith("続いている（12 か月") or v.startswith("まだ分からない（12 か月") or v.startswith("続いていない（12 か月")
    assert P.verdict(r["monthly"]["cfd"].iloc[:5]).startswith("途中経過（5 か月") and "あと 7 か月" in P.verdict(r["monthly"]["cfd"].iloc[:5])
    up = pd.Series([0.02, 0.01, 0.03] * 4, index=pd.date_range("2026-11-30", periods=12, freq="ME"))
    assert P.verdict(up).startswith("続いている") and P.verdict(-up).startswith("続いていない")
    # コンタンゴなら売り
    raw2, front2 = _contracts(backwardation=False)
    r2 = P.run({t: pd.Series(d["close"].to_numpy(), index=pd.to_datetime(d["date"])) for t, d in raw2.items()}, None, now)
    assert (r2["decisions"]["position"] == -1).all()


def test_paper_command_logs_once_and_keeps_going_when_a_contract_fails(tmp_path, capsys):
    raw, front = _contracts(end="2027-01-15")
    calls = []

    def getter(t, since):
        calls.append(t)
        if t == "CLN26.NYM":
            raise RuntimeError("期限の過ぎた限月")
        return front if t == P.FRONT else raw[t]

    mod = _script()
    args = Namespace(root=str(tmp_path / "carry"), out=str(tmp_path / "out"), no_fetch=False)
    waits = []
    path = mod.paper_stage(args, getter=getter, now=pd.Timestamp("2027-01-05 06:30"), sleep=waits.append)
    text = path.read_text(encoding="utf-8")
    log = pd.read_csv(tmp_path / "carry" / "paper" / "log.csv")
    assert list(log["month_end"]) == ["2026-10-30", "2026-11-30", "2026-12-31"] and (log["position"] == 1).all()
    assert (log["late"].fillna("") == ["遅れて記録", "遅れて記録", ""]).all()                # 月末から 7 日を過ぎた月に印
    assert "## 1. 途中経過と判定" in text and "途中経過（2 か月" in text and "CLZ26.NYM" in text
    assert "取れなかった" in capsys.readouterr().out and P.FRONT in calls and waits and set(waits) == {1.0}
    mod.paper_stage(Namespace(root=str(tmp_path / "carry"), out=str(tmp_path / "out"), no_fetch=True),
                    now=pd.Timestamp("2027-01-06 06:30"))
    assert len(pd.read_csv(tmp_path / "carry" / "paper" / "log.csv")) == 3                    # 同じ月末は二度書かない


def test_a_month_end_without_prices_is_not_logged_as_no_position(tmp_path):
    """期限の過ぎた限月を Yahoo が出さなくなると、その月末の向きは決められない。記録は追記だけなので、「なし」と書き残すと後から直せない。

    書かずに ⚠ で知らせて、値段が入った回に、同じ決まりで書く（2026-12-27: 1 回目の 11-11 から間があき、CLF27 が 12-21 に期限を過ぎていた）。
    """
    raw, front = _contracts(end="2027-01-15")
    args = Namespace(root=str(tmp_path / "carry"), out=str(tmp_path / "out"), no_fetch=False)
    mod = _script()

    def gone(t, since):
        d = front if t == P.FRONT else raw[t]
        return d[d["date"] <= "2026-11-10"] if t == "CLF27.NYM" else d

    text = mod.paper_stage(args, getter=gone, now=pd.Timestamp("2026-12-28 10:00"), sleep=lambda s: None).read_text(encoding="utf-8")
    log = tmp_path / "carry" / "paper" / "log.csv"
    assert list(pd.read_csv(log)["month_end"]) == ["2026-10-30"]
    warn = [x for x in text.splitlines() if "⚠" in x]
    assert len(warn) == 1 and "2026-11-30" in warn[0] and "CLF27.NYM" in warn[0] and "CLG27.NYM" not in warn[0]
    assert "数えない月" in text and "2026-11" in next(x for x in text.splitlines() if "数えない月" in x)
    assert "| 2026-10-30 | CLZ26.NYM | CLF27.NYM |" in text and "| 数えない |" in next(x for x in text.splitlines() if x.startswith("| 2026-10-30 |"))
    text = mod.paper_stage(args, getter=lambda t, since: front if t == P.FRONT else raw[t], now=pd.Timestamp("2026-12-29 10:00"),
                           sleep=lambda s: None).read_text(encoding="utf-8")
    got = pd.read_csv(log)
    assert list(got["month_end"]) == ["2026-10-30", "2026-11-30"] and (got["position"] == 1).all() and got["late"].iloc[1] == "遅れて記録"
    assert "⚠" not in text and "数えない月" not in text


def test_the_last_day_at_hand_is_not_taken_for_a_month_end(tmp_path):
    """Yahoo が全部断った回は、手元の最後の日（11-10）で表が終わる。それを 11 月の月末と見て、追記だけの記録に書かない。"""
    raw, front = _contracts(end="2027-01-15")
    args = Namespace(root=str(tmp_path / "carry"), out=str(tmp_path / "out"), no_fetch=False)
    mod, log = _script(), tmp_path / "carry" / "paper" / "log.csv"

    def upto(last):
        def get(t, since):
            d = front if t == P.FRONT else raw[t]
            return d[d["date"] <= last]
        return get

    def refused(t, since):
        raise RuntimeError("アクセスが多すぎる")

    def go(getter, now):
        return mod.paper_stage(args, getter=getter, now=pd.Timestamp(now), sleep=lambda s: None).read_text(encoding="utf-8")

    go(upto("2026-11-10"), "2026-11-11 13:00")
    text = go(refused, "2026-12-28 12:00")
    assert list(pd.read_csv(log)["month_end"]) == ["2026-10-30"] and "途中経過（0 か月" in text
    warn = [x for x in text.splitlines() if "⚠" in x]
    assert len(warn) == 1 and "2026-11-10" in warn[0] and "2026-11 " in warn[0] and "書いていない" in warn[0]
    text = go(upto("2026-12-30"), "2027-01-01 06:30")                          # 1 月 1 日の朝は、12-31 の終値がまだ無い
    assert list(pd.read_csv(log)["month_end"]) == ["2026-10-30", "2026-11-30"] and "2026-12 " in next(x for x in text.splitlines() if "⚠" in x)
    text = go(upto("2026-12-31"), "2027-01-02 06:30")
    assert list(pd.read_csv(log)["month_end"]) == ["2026-10-30", "2026-11-30", "2026-12-31"] and "⚠" not in text


def test_a_month_end_that_falls_on_a_holiday_is_still_a_month_end():
    """月の最後の平日が休み（2027-05-31 は米国の休み）でも、次の月の値段があれば、その前の取引日が月末。"""
    raw, _ = _contracts(end="2027-06-30")
    closes = {t: pd.Series(d["close"].to_numpy(), index=pd.to_datetime(d["date"])).drop(pd.Timestamp("2027-05-31")) for t, d in raw.items()}
    ends = [f"{d:%Y-%m-%d}" for d in P.run(closes, None, pd.Timestamp("2027-06-18 09:00"))["decisions"]["month_end"]]
    assert ends[-1] == "2027-05-28" and "2027-04-30" in ends
    hole = {t: s[(s.index <= "2027-05-10") | (s.index >= "2027-06-10")] for t, s in closes.items()}      # 5-10 の後に大きな穴
    ends = [f"{d:%Y-%m-%d}" for d in P.run(hole, None, pd.Timestamp("2027-06-18 09:00"))["decisions"]["month_end"]]
    assert ends[-1] == "2027-04-30"


def test_a_month_that_lost_its_prices_is_left_out_of_the_count(tmp_path):
    """値段が欠けて損益を出せない月は、0 と数えずに外す（docs/carry.md 8.2 の 2026-12-27 の書き足し。先の損益を 1 度も見る前に決めた）。"""
    raw, front = _contracts(end="2028-01-15")
    closes = {t: pd.Series(d["close"].to_numpy(), index=pd.to_datetime(d["date"])) for t, d in raw.items()}
    fr = pd.Series(front["close"].to_numpy(), index=pd.to_datetime(front["date"]))
    now = pd.Timestamp("2027-12-02 06:30")
    whole = P.run(closes, fr, now)
    assert not whole["skipped"] and len(whole["monthly"]["cfd"]) == 13 and P.verdict(whole["monthly"]["cfd"].iloc[:12]).find("12 か月の時点") > 0
    gone = {**closes, "CLF27.NYM": closes["CLF27.NYM"][:"2026-11-10"]}
    r = P.run(gone, fr, now)
    nov, dec, jan = (pd.Period(x, "M") for x in ("2026-11", "2026-12", "2027-01"))
    assert set(r["skipped"]) == {nov, dec} and "10 日" in r["skipped"][nov] and "向き" in r["skipped"][dec]   # 11-16 の終値で CLF27 に替えるので、11-17〜11-30 の 10 日
    for k in ("cfd", "futures", "long"):                                                    # 参考の 2 本も同じ月で比べる
        assert list(r["monthly"][k].index.to_period("M"))[0] == jan and len(r["monthly"][k]) == 11
    assert P.verdict(r["monthly"]["cfd"]).startswith("途中経過（11 か月")                   # 見る時点は、外した月の分だけ後ろにずれる
    # 残りの月は、欠けなかったときと同じ（量を決める変動だけは、欠けた日を CL=F の変化で補う）。ちがうのは、外した月のすぐ後の 1 日目（持っていない扱い）と、その分の入り直しだけ
    assert np.allclose(r["monthly"]["cfd"].iloc[1:], whole["monthly"]["cfd"].iloc[3:], rtol=1e-6, atol=1e-9)
    gap = (r["daily"]["cfd"] - whole["daily"]["cfd"])["2027-01-01":]
    assert list(gap[gap.abs() > 1e-9].index) == [pd.Timestamp("2027-01-01"), pd.Timestamp("2027-01-04")]
    few = {**closes, "CLF27.NYM": closes["CLF27.NYM"].drop(pd.bdate_range("2026-12-07", "2026-12-08"))}
    r = P.run(few, fr, now)
    assert not r["skipped"] and r["partial"] == {dec: 3} and not whole["partial"]           # 2 日の欠け（損益は 3 日分）くらいでは外さず、数を報告に出す


def test_the_report_says_how_often_each_word_comes_out(tmp_path):
    """「3 年でもほぼ「まだ分からない」」は言いすぎだった（docs/carry.md 8.2 の注）。報告に書く割合が、判定の決まりから出る数と合うかを見る。"""
    raw, front = _contracts(end="2027-01-15")
    args = Namespace(root=str(tmp_path / "carry"), out=str(tmp_path / "out"), no_fetch=False)
    path = _script().paper_stage(args, getter=lambda t, since: front if t == P.FRONT else raw[t], now=pd.Timestamp("2027-01-05 06:30"), sleep=lambda s: None)
    text = path.read_text(encoding="utf-8")
    assert "3 年でもほぼ" not in text
    line = next(x for x in text.splitlines() if "過去と同じ効き" in x)
    same_good, same_bad, none_good, none_bad = (int(x) for x in re.findall(r"(\d+)%", line))
    k, rng = P.LOOKS[0], np.random.default_rng(0)
    for strength, good, bad in ((0.33, same_good, same_bad), (0.0, none_good, none_bad)):       # 0.33 ＝ 過去に見えた強さ（docs/reading_aids.md 7.3）
        x = rng.standard_normal((200_000, k)) + strength / 12 ** 0.5
        t = x.mean(axis=1) / (x.std(axis=1, ddof=1) / k ** 0.5)
        assert abs(100 * (t >= P.T_CONTINUES).mean() - good) < 1 and abs(100 * (x.sum(axis=1) <= 0).mean() - bad) < 1
