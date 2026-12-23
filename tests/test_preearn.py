"""決算を、選んでまたぐ検証 P1〜P3（cfdbot/agents/preearn.py・./cfd agents preearn。docs/pre_earnings.md。事前登録の案 2026-12-01）。

発表の前の営業日の引けで買い、発表の次の営業日の引けで売る（2 日）。選び方は 3 つ:
P1 予想を引き上げることが多い会社・P2 前の決算で利益が例年より進んでいた会社・P3 同じ業種の先の決算への値動きが良かった会社。
"""

from argparse import Namespace

import numpy as np
import pandas as pd
import pytest

from cfdbot import earnings_premium as EP
from cfdbot.agents import collector as C
from cfdbot.agents import earnings as N
from cfdbot.agents import evaluator as E
from cfdbot.agents import preearn as P
from tests.test_text_history import load_script

FIRMS, SECTORS, SPREAD = 160, 4, 8
KIND_NAME = {1: "第1四半期決算短信", 2: "第2四半期決算短信", 3: "第3四半期決算短信", 4: "決算短信"}


def world(seed=1, p1=0.0, p2=0.0, p3=0.0, end="2026-06-30", clock="15:30:00"):
    """作り物の 10 年: 160 社（4 業種）が、3 か月ごとに決算短信を出す（8 営業日に散らばる）。

    p1: 予想を引き上げる癖のある会社は、四半期の決算の日に p1 だけ上がる。p2: 前の決算で進捗率が高く、予想を据え置いた会社は、次の決算の日に上がる。
    p3: 業種ごとに、その季節の「良い・悪い」があり、決算の日に同じ向きに動く。
    """
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2016-10-03", end)
    tickers = [f"{1301 + k}.T" for k in range(FIRMS)]
    sector = pd.Series({t: f"業種{k % SECTORS}" for k, t in enumerate(tickers)})
    habit = rng.random(FIRMS) < 0.3                                   # 予想を控えめに出して、後で引き上げる会社
    ret = rng.normal(0, 0.01, (len(idx), FIRMS))
    rows, feats = [], []
    late = clock > "15:00:00"
    prev_prog = np.full(FIRMS, np.nan)
    prev_keep = np.zeros(FIRMS, dtype=bool)
    for q, base in enumerate(range(20, len(idx) - 20, 63)):
        kind = q % 4 + 1
        mood = rng.choice([-1.0, 1.0], size=SECTORS)               # 業種ごとの、その季節の良し悪し
        for j in rng.permutation(FIRMS):
            d = base + int(rng.integers(0, SPREAD))
            t0 = d + 1 if late else d                              # 発表が値段に入る最初の日
            time = f"{idx[d]:%Y-%m-%d} {clock}"
            rows.append((f"e{q:02d}{j:03d}", time, tickers[j], f"会社{j}", f"2026年3月期 {KIND_NAME[kind]}〔日本基準〕(連結)", "", "x.zip"))
            up = kind != 4 and habit[j] and rng.random() < 0.6
            rev = 0.10 if up else (-0.08 if kind != 4 and not habit[j] and rng.random() < 0.15 else 0.0)
            prog = float(rng.normal(0, 0.06)) if kind != 4 else np.nan
            feats.append({"ticker": tickers[j], "time": time, "kind": kind, "fc_rev": rev, "prog_diff": prog})
            if kind != 4 and habit[j]:
                ret[t0, j] += p1
            if np.isfinite(prev_prog[j]) and prev_prog[j] >= 0.05 and prev_keep[j]:
                ret[t0, j] += p2
            ret[t0, j] += p3 * mood[j % SECTORS]
            prev_prog[j], prev_keep[j] = prog, abs(rev) < 0.05
    close = pd.DataFrame(100 * np.cumprod(1 + ret, axis=0), index=idx, columns=tickers)
    return pd.DataFrame(rows, columns=C.COLUMNS), pd.DataFrame(feats), close, sector


def run(**kw):
    disc, feat, close, sector = world(**kw)
    return P.study(disc, feat, close, sector, placebo=40, flips=300, log=lambda s: None)


def test_a_company_that_keeps_raising_its_forecast_is_found():
    got = run(seed=1, p1=0.02)
    j = got["P1"]
    assert j["verdict"] == "使えそう" and j["mean"] > 0 and j["t"] > 3 and j["placebo"] >= 95
    assert f"{j['start']:%Y-%m}" == "2019-11" and j["n"] >= 60                     # 3 年分の過去がそろってから
    assert got["P2"]["verdict"] != "使えそう" and got["P3"]["verdict"] != "使えそう"


def test_a_company_ahead_of_its_usual_progress_is_found():
    got = run(seed=2, p2=0.02)
    j = got["P2"]
    assert j["verdict"] == "使えそう" and j["t"] > 3 and j["placebo"] >= 95
    assert f"{j['start']:%Y-%m}" == "2017-10"


def test_a_sector_whose_early_reporters_did_well_is_found():
    got = run(seed=3, p3=0.015)
    j = got["P3"]
    assert j["verdict"] == "使えそう" and j["t"] > 3 and j["placebo"] >= 95
    assert f"{j['start']:%Y-%m}" == "2017-01"


def test_nothing_is_found_when_nothing_is_planted():
    got = run(seed=4)
    for key in ("P1", "P2", "P3"):
        assert got[key]["verdict"] != "使えそう", key
    assert set(got["chance"]) >= {"real", "mean", "any", "atleast"} and got["chance"]["real"] == 0


def test_the_choice_uses_nothing_that_comes_after_the_order_is_placed():
    """先の情報を使わない: 注文の締めより後の開示と、その前の日の引けより後の値動きを入れ替えても、またぐ決算の選び方は 1 つも変わらない。"""
    disc, feat, close, sector = world(seed=5, p1=0.02, p3=0.01)
    a = P.prepare(disc, feat, close, sector)
    days = set(a.events["t0"].tolist())
    deep = sorted(v for v in days if all(v - i in days for i in range(1, 5)))       # 前の 4 日にも決算のある日（季節のまん中）
    k = deep[len(deep) // 2]                                                        # t0 が k までの決算は、k−1 の日に注文する
    limit = close.index[k - 1] + pd.Timedelta(hours=13)                             # そのとき使ってよい開示は、k−1 の日の 13:00 まで
    other = close.copy()                                                            # 値段は k−2 の引けまで: k−1 の日からの値動きを入れ替える
    other.iloc[k - 1:] = (other.iloc[k - 1:].to_numpy() * np.linspace(1.05, 2.0, len(other) - k + 1)[:, None]
                          * (1 + 0.3 * np.sin(np.arange(close.shape[1])))[None, :])
    f2 = feat.copy()
    after = pd.to_datetime(f2["time"]) > limit
    assert after.any() and (pd.to_datetime(f2["time"]).dt.normalize() == close.index[k - 1]).any()   # 注文の日の引けの後に出た開示がある
    f2.loc[after, "fc_rev"] = -f2.loc[after, "fc_rev"] + 0.3
    f2.loc[after, "prog_diff"] = 0.5
    b = P.prepare(disc, f2, other, sector)
    early = (a.events["t0"] <= k).to_numpy()
    assert early.sum() > 500 and (a.events["t0"] == k).sum() >= 5
    for key in ("P1", "P2", "P3"):
        assert np.array_equal(a.chosen[key][early], b.chosen[key][early]), key
        assert np.array_equal(a.pool[key][early], b.pool[key][early]), key
    for col in ("p1", "p3"):
        assert np.array_equal(a.events[col].to_numpy()[early], b.events[col].to_numpy()[early], equal_nan=True), col
    assert not np.array_equal(a.chosen["P1"][~early], b.chosen["P1"][~early])
    assert not np.array_equal(a.events["p3"].to_numpy()[~early], b.events["p3"].to_numpy()[~early], equal_nan=True)


def one_event_world():
    """決算が 1 つだけの小さな世界（時刻の決まりを手で確かめる）。"""
    idx = pd.bdate_range("2024-01-01", periods=120)
    tickers = [f"{1301 + k}.T" for k in range(8)]
    close = pd.DataFrame(100.0, index=idx, columns=tickers)
    sector = pd.Series({t: "業種0" for t in tickers})
    return idx, tickers, close, sector


def test_peers_count_only_when_their_two_days_are_over_before_the_order():
    idx, tickers, close, sector = one_event_world()
    px = close.copy()
    rows = [("me", f"{idx[60]:%Y-%m-%d} 11:00:00", tickers[0], "会社0", "決算短信", "", "")]
    for n, back in enumerate((2, 3, 5, 12, 13), start=1):                         # t0 の何営業日前に、同業が発表したか
        rows.append((f"p{n}", f"{idx[60 - back]:%Y-%m-%d} 11:00:00", tickers[n], f"会社{n}", "決算短信", "", ""))
        px.iloc[60 - back:, n] *= 1.10 if back in (3, 5, 12) else 0.50            # 数えてよい同業は +10%、数えてはいけない同業は −50%
    disc = pd.DataFrame(rows, columns=C.COLUMNS)
    got = P.prepare(disc, pd.DataFrame(columns=["ticker", "time", "kind", "fc_rev", "prog_diff"]), px, sector)
    me = got.events[got.events["ticker"] == tickers[0]].iloc[0]
    assert me["peers"] == 3 and me["p3"] > 0.05                                    # 3〜12 営業日前の 3 社だけ（2 日前・13 日前は入らない）


def test_habit_uses_only_what_was_out_by_one_pm_the_day_before():
    idx, tickers, close, sector = one_event_world()
    me = f"{idx[100]:%Y-%m-%d} 11:00:00"                                           # t0 = 100。注文は 99 の日
    disc = pd.DataFrame([("me", me, tickers[0], "会社0", "第2四半期決算短信", "", "")], columns=C.COLUMNS)
    base = [{"ticker": tickers[0], "time": f"{idx[d]:%Y-%m-%d} 15:30:00", "kind": 5, "fc_rev": 0.10, "prog_diff": np.nan} for d in (10, 30, 50)]
    own = {"ticker": tickers[0], "time": me, "kind": 2, "fc_rev": 0.0, "prog_diff": np.nan}
    late = {"ticker": tickers[0], "time": f"{idx[99]:%Y-%m-%d} 13:00:01", "kind": 5, "fc_rev": 0.10, "prog_diff": np.nan}
    in_time = dict(late, time=f"{idx[99]:%Y-%m-%d} 13:00:00")
    for extra, want in ((late, False), (in_time, True)):
        got = P.prepare(disc, pd.DataFrame(base + [own, extra]), close, sector)
        assert bool(np.isfinite(got.events["p1"].iloc[0])) is want                 # 4 つ目が間に合ったときだけ、点数が付く
    old = dict(in_time, time="2020-01-06 10:00:00")                                # 3 年より前の修正は数えない
    assert not np.isfinite(P.prepare(disc, pd.DataFrame(base + [own, old]), close, sector).events["p1"].iloc[0])


def test_progress_mark_needs_a_kept_forecast_and_no_revision_since():
    idx, tickers, close, sector = one_event_world()
    q1, q2 = f"{idx[30]:%Y-%m-%d} 15:30:00", f"{idx[92]:%Y-%m-%d} 15:30:00"
    disc = pd.DataFrame([("q1", q1, tickers[0], "会社0", "第1四半期決算短信", "", ""), ("q2", q2, tickers[0], "会社0", "第2四半期決算短信", "", "")],
                        columns=C.COLUMNS)

    def mark(prog=0.08, rev=0.0, more=()):
        f = [{"ticker": tickers[0], "time": q1, "kind": 1, "fc_rev": rev, "prog_diff": prog},
             {"ticker": tickers[0], "time": q2, "kind": 2, "fc_rev": 0.0, "prog_diff": 0.0}, *more]
        ev = P.prepare(disc, pd.DataFrame(f), close, sector).events
        row = ev[ev["time"] == pd.Timestamp(q2)].iloc[0]
        return bool(row["p2"]), bool(row["p2_pool"])

    assert mark() == (True, True)
    assert mark(prog=0.04) == (False, True)                                         # 進捗率の差が足りない
    assert mark(rev=0.10) == (False, True)                                          # 前の決算で、もう引き上げていた
    assert mark(prog=np.nan) == (False, False)                                      # 進捗率が計算できない会社は、比べる相手にも入れない
    rev_up = {"ticker": tickers[0], "time": f"{idx[70]:%Y-%m-%d} 15:30:00", "kind": 5, "fc_rev": 0.12, "prog_diff": np.nan}
    assert mark(more=(rev_up,)) == (False, True)                                    # その後に修正を出した
    too_late = dict(rev_up, time=f"{idx[92]:%Y-%m-%d} 13:00:01")                    # 注文の締めに間に合わない修正は、知らなかったことにする
    assert mark(more=(too_late,)) == (True, True)


def test_one_name_never_gets_more_than_a_fifth():
    shape = (10, 6)
    chosen = np.zeros(shape, dtype=bool)
    chosen[4, [0, 1]] = True                                                        # t0 = 4 の決算を 2 社
    chosen[7, :] = True                                                             # t0 = 7 は 6 社
    w = P.weights(chosen)
    assert w[3, 0] == pytest.approx(0.2) and w[4, 1] == pytest.approx(0.2) and w[3].sum() == pytest.approx(0.4)   # 2 社なら 20% ずつ。残りは持たない
    assert w[6].sum() == pytest.approx(1.0) and w[6, 0] == pytest.approx(1 / 6) and w[5].sum() == 0 and w[8].sum() == 0


def test_verdict_needs_all_four_conditions():
    months = pd.date_range("2019-01-31", periods=72, freq="ME")
    good = pd.Series(0.01 + 0.002 * np.sin(np.arange(72)), index=months)
    assert P.judge(good, 99.0)["verdict"] == "使えそう" and P.judge(good, 90.0)["verdict"] == "使えない"
    assert P.judge(-good, 99.0)["verdict"] == "使えない"
    short = P.judge(good.iloc[:59], 99.0)
    assert short["verdict"] == P.SHORT and np.isnan(short["mean"])                  # 数が足りないときは、成績も出さない


def test_check_tells_counts_only():
    disc, feat, close, sector = world(seed=6)
    lines, warns = P.check(disc, feat, close, sector)
    said = "\n".join(lines)
    assert "P1" in said and "P2" in said and "P3" in said and "か月" in said and warns == []
    assert "%" not in said and "t 値" not in said and "使えそう" not in said             # 成績・判定は出さない
    d2, f2, c2, s2 = world(seed=6, end="2021-06-30")
    _, warns = P.check(d2, f2, c2, s2)
    assert any("60 か月に届かない" in w for w in warns)


def test_report_shows_the_verdicts_the_chance_count_and_the_references():
    text = P.report(run(seed=1, p1=0.02))
    for word in ("P1", "P2", "P3", "1 回目として", "偶然より良い割合", "偶然でもいくつ通るか", "参考", "通し番号", "生き残った会社", "お金は入れない", "選ばずに"):
        assert word in text, word


def tool_world(tmp_path, monkeypatch):
    disc, feat, close, sector = world(seed=7, p1=0.02)
    root, data = tmp_path / "agents", tmp_path / "stocks"
    (root / "ir").mkdir(parents=True)
    data.mkdir()
    disc.to_csv(root / "ir" / "disclosures.csv", index=False)
    pd.DataFrame({"ticker": sector.index, "name": sector.index, "sector": sector.to_numpy()}).to_csv(data / "universe_jp.csv", index=False)
    m = load_script("agents_preearn")
    monkeypatch.setattr(m, "prices", lambda d: (close, close))
    monkeypatch.setattr(N, "build", lambda *a, **k: feat)             # 決算の数字の表は、作り物をそのまま渡す
    monkeypatch.setattr(P, "MARKER", tmp_path / "P_DONE.json")
    monkeypatch.setattr(P, "RESULT", {})                                            # 結果を記録した後も、作り物の世界では空にして動かす
    monkeypatch.setattr(P, "PLACEBO", 20)
    monkeypatch.setattr(P, "FLIPS", 200)
    return m, Namespace(root=str(root), data=str(data), out=str(tmp_path / "out"), check=False, warnings_seen=False)


def test_tool_checks_first_and_runs_only_once(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    m.cmd_preearn(Namespace(**{**vars(args), "check": True}))
    said = capsys.readouterr().out
    assert "点検" in said and "成績は出していない" in said and not P.MARKER.exists()
    out = m.cmd_preearn(args)
    said = capsys.readouterr().out
    assert out.name == "preearn.md" and "P1" in said and "判定" in said and P.MARKER.exists()
    with pytest.raises(SystemExit) as stop:
        m.cmd_preearn(args)
    assert "1 回だけ" in str(stop.value)
    monkeypatch.setattr(P, "MARKER", tmp_path / "none.json")
    monkeypatch.setattr(P, "RESULT", {"date": "2027-01-01"})
    with pytest.raises(SystemExit):
        m.cmd_preearn(args)                                                         # 別の機械でも、結果を書いた後は動かない


def test_the_check_after_the_run_says_it_is_already_done(tmp_path, monkeypatch, capsys):
    """済んだ後の点検が「何も計算していない。計算は…」と言うと、済んだ検証の確かめを、もう一度利用者に頼んでしまう。"""
    m, args = tool_world(tmp_path, monkeypatch)
    args.check = True
    P.MARKER.write_text("{}", encoding="utf-8")
    m.cmd_preearn(args)
    by_mark = capsys.readouterr().out.splitlines()[-1]
    P.MARKER.unlink()
    monkeypatch.setattr(P, "RESULT", {"date": "2027-01-01"})
    m.cmd_preearn(args)
    for said in (by_mark, capsys.readouterr().out.splitlines()[-1]):
        assert "計算は、もう済んでいる" in said and "9 章" in said and "何も計算していない" not in said and "計算は ./cfd" not in said


def test_tool_does_not_calculate_while_a_warning_stands(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(P, "check", lambda *a, **k: (["点検の行"], ["⚠ 見てほしい所"]))
    with pytest.raises(SystemExit) as stop:
        m.cmd_preearn(args)
    assert "⚠ 見てほしい所" in str(stop.value) and "指令役" in str(stop.value) and not P.MARKER.exists()


def test_the_one_calculation_is_recorded():
    assert P.RESULT == {"date": "2026-12-24", "verdicts": {"P1": "使えない", "P2": "使えない", "P3": "使えない"}, "trials": 109}   # 2026-12-24 に 1 回計算した（docs/pre_earnings.md 9 章）


def test_events_are_the_same_as_the_unselective_rule():
    disc, feat, close, sector = world(seed=8)
    got = P.prepare(disc, feat, close, sector)
    cc = E.returns(close)
    base = EP.events(disc, cc.index, cc.columns)
    assert len(got.events) == len(base) and list(got.events["t0"]) == list(base["t0"])   # 決算と t0 は J7 と同じ
