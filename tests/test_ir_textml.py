"""本文を使う検証 T1・T2（cfdbot/agents/textml.py・./cfd agents textml。docs/ir_text.md 4 章。事前登録 2026-11-29）。

T1: 本文の文字 2 つ組から、開示への、その場の値動きを学んだ「調子」の点数（毎年学び直す）の上位 20% を 5 日持つ。
T2: 読む一覧に出る開示（初めての題名・中身が大きく違う）の株を 5 日持つ。判定は「1 回目として」＋ でたらめに選ぶより良い割合。
"""

from argparse import Namespace

import numpy as np
import pandas as pd
import pytest

from cfdbot.agents import collector as C
from cfdbot.agents import digest as D
from cfdbot.agents import evaluator as E
from cfdbot.agents import textml as T
from tests.test_text_history import load_script

GOOD = "業績予想を上方修正します。受注が好調で、増益となる見込みです。配当も増配します。"
BAD = "業績予想を下方修正します。特別損失を計上し、減益となる見込みです。配当は減配します。"
FLAT = "役員の人事異動についてお知らせします。組織の一部を変更します。詳細は以下のとおりです。"
TITLES = [f"{w}に関するお知らせ" for w in ("人事", "組織", "設備", "提携", "商品", "契約", "資金", "子会社", "役員", "方針", "計画", "受賞")]
N, PER_DAY = 16, 6


def world(seed=1, drift=0.004, end="2025-12-31"):
    """作り物の 9 年分: 毎日 6 社が、引けの後に開示を出す。良い文面なら次の日に +2%、悪い文面なら −2%（その場の値動き）。
    drift があれば、そのあと 5 日も同じ向きに動く（T1 が見つけるはずの動き）。"""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2016-10-03", end)
    tickers = [f"{1301 + k}.T" for k in range(N)]
    ret = rng.normal(0, 0.008, (len(idx), N))
    rows, texts = [], {}
    for d in range(3, len(idx) - 8):
        for j in rng.choice(N, size=PER_DAY, replace=False):
            tone = int(rng.choice([1, -1, 0]))
            doc = f"d{d:04d}{j:02d}"
            rows.append((doc, f"{idx[d]:%Y-%m-%d} 15:30:00", tickers[j], f"会社{j}", TITLES[int(rng.integers(len(TITLES)))], "", ""))
            texts[doc] = {1: GOOD, -1: BAD, 0: FLAT}[tone] * 5 + f"第 {int(rng.integers(1, 99))} 号。"
            ret[d + 1, j] += 0.02 * tone                       # 開示を使う日（次の営業日）の値動き
            ret[d + 2:d + 7, j] += drift * tone                # そのあとの 5 日
    close = pd.DataFrame(100 * np.cumprod(1 + ret, axis=0), index=idx, columns=tickers)
    return pd.DataFrame(rows, columns=C.COLUMNS), texts, close


@pytest.fixture(scope="module")
def planted():
    disc, texts, close = world()
    return disc, texts, close, T.study(disc, texts.get, close, placebo=40, flips=500, log=lambda s: None)


def test_bigrams_are_counted_after_the_same_tidying_as_the_reading_list():
    a_bins, a_n = T.bigram_bins("売上高 12 億円")
    b_bins, b_n = T.bigram_bins("売上高　3,456.7億円")
    assert list(a_bins) == list(b_bins) and list(a_n) == list(b_n)             # 空白と数字の大きさは見ない（読む一覧と同じそろえ方）
    assert a_n.sum() == len(D.normalize("売上高 12 億円")) - 1 and a_bins.max() < T.BINS
    assert len(T.bigram_bins("あ")[0]) == 0
    m = T.count_matrix(["あいあい", "", "かきく"])
    assert m.shape == (3, T.BINS) and m[0].sum() == 3 and m[1].sum() == 0 and m[0].max() == 2
    assert T.bin_of("あい") == int(T.bigram_bins("あい")[0][0])


def test_the_answer_is_the_two_day_move_up_to_the_close_of_the_decision_day():
    idx = pd.bdate_range("2024-01-01", periods=5)
    close = pd.DataFrame({"A": [100, 110, 121, 121, 121], "B": [100, 100, 100, 100, 100]}, index=idx, dtype=float)
    y = T.reaction(E.returns(close))
    assert np.isnan(y[0]).all() and np.isnan(y[1]).all()                           # 2 日分の値動きが無い所は、答えが無い
    assert y[2, 0] == pytest.approx(0.05 + 0.05) and y[2, 1] == pytest.approx(-0.10)   # 株の動き − 全銘柄の平均、を 2 日ぶん
    assert y[3, 0] == pytest.approx(0.05)                                           # 先の日の値動きは入らない


def test_a_planted_drift_after_good_news_is_found(planted):
    _, _, _, got = planted
    t1 = got["T1"]
    assert t1["verdict"] == "使えそう" and t1["mean"] > 0 and t1["t"] > 5 and t1["placebo"] >= 95
    assert t1["n"] >= 60 and f"{t1['start']:%Y-%m}" == "2019-01" and f"{t1['end']:%Y-%m}" == "2025-11"     # 値段のある最後の月は入れない
    years = got["years"]
    assert list(years["year"]) == list(range(2019, 2026)) and (years["oos"] > 0.5).all()       # 学んでいない年でも、その場の値動きを当てている
    assert set(years["alpha"]) <= set(T.ALPHAS)
    words = got["words"]
    assert any("上方" in w or "増益" in w or "好調" in w for w in words["up"]) and any("下方" in w or "減益" in w or "損失" in w for w in words["down"])
    assert got["T2"]["verdict"] in ("使えそう", "まだ判断できない", "使えない") and f"{got['T2']['start']:%Y-%m}" == "2019-10"
    assert set(got["chance"]) >= {"real", "mean", "any", "atleast"}


def test_without_a_drift_the_score_earns_nothing():
    disc, texts, close = world(seed=2, drift=0.0)
    got = T.study(disc, texts.get, close, placebo=20, flips=200, log=lambda s: None)
    assert got["T1"]["verdict"] != "使えそう" and got["T1"]["t"] < 1.65            # その場の値動きは当てられても、その後に動きが無ければ、儲からない
    assert (got["years"]["oos"] > 0.5).all()


def test_scores_of_a_year_do_not_change_when_the_future_changes():
    """先読みをしない: ある年より後の本文と値動きを入れ替えても、その年までの点数は 1 つも変わらない。"""
    disc, texts, close = world(seed=3)
    a = T.prepare(disc, texts.get, close)
    sa, _ = T.tone_scores(a)
    late = disc["time"] >= "2023-01-01"
    swapped = dict(texts)
    for doc in disc.loc[late, "id"]:
        swapped[doc] = BAD * 5 if texts[doc].startswith(GOOD) else GOOD * 5
    other = close.copy()
    other.loc["2023-01-05":] = other.loc["2023-01-05":] * np.linspace(1.0, 3.0, len(other.loc["2023-01-05":]))[:, None]
    b = T.prepare(disc, swapped.get, other)
    sb, _ = T.tone_scores(b)
    early = (a.frame["pos"] < a.index.searchsorted(pd.Timestamp("2023-01-01"))).to_numpy()
    assert early.sum() > 5000 and np.array_equal(sa[early], sb[early], equal_nan=True)
    assert not np.array_equal(sa[~early], sb[~early], equal_nan=True)


def test_each_year_learns_only_from_earlier_documents():
    disc, texts, close = world(seed=4, end="2021-12-31")
    docs = T.prepare(disc, texts.get, close)
    scores, years = T.tone_scores(docs)
    for r in years.itertuples(index=False):
        cut = docs.index.searchsorted(pd.Timestamp(f"{r.year}-01-01"))
        nxt = docs.index.searchsorted(pd.Timestamp(f"{r.year + 1}-01-01"))
        assert r.n_train == int(((docs.frame["pos"] < cut) & np.isfinite(docs.y)).sum())
        assert r.n_test == int(((docs.frame["pos"] >= cut) & (docs.frame["pos"] < nxt)).sum())
    first = docs.index.searchsorted(pd.Timestamp(f"{T.FIRST_YEAR}-01-01"))
    assert np.isnan(scores[(docs.frame["pos"] < first).to_numpy()]).all()          # 最初の年より前の開示には、点数を付けない


def test_documents_that_cannot_be_read_are_left_out():
    disc, texts, close = world(seed=5, end="2019-06-28")
    ids = list(disc["id"])
    texts[ids[10]] = "短い。"
    texts[ids[11]] = "Notice of revision of the consolidated earnings forecast. " * 6
    del texts[ids[12]]
    docs = T.prepare(disc, texts.get, close)
    assert not set(ids[10:13]) & set(docs.frame["id"]) and ids[13] in set(docs.frame["id"])
    assert docs.X.shape == (len(docs.frame), T.BINS) and len(docs.y) == len(docs.frame)


def small_list():
    rows = [("a1", "2020-01-10 15:00:00", "1301.T", "会社0", "自己株式の取得状況に関するお知らせ", "", ""),
            ("a2", "2020-02-10 15:00:00", "1301.T", "会社0", "自己株式の取得状況に関するお知らせ", "", ""),
            ("a3", "2020-02-10 15:00:00", "1301.T", "会社0", "特別調査委員会の設置に関するお知らせ", "", ""),      # 同じ時刻の、別の題名
            ("a4", "2020-03-10 15:00:00", "1301.T", "会社0", "自己株式の取得状況に関するお知らせ", "", ""),      # 中身が大きく違う
            ("a5", "2020-03-11 15:00:00", "1301.T", "会社0", "人事異動のお知らせ", "", ""),                        # 本文が無い
            ("a6", "2020-03-12 15:00:00", "1301.T", "会社0", "組織変更のお知らせ", "", ""),                        # 本文が短い
            ("a7", "2023-06-01 15:00:00", "1301.T", "会社0", "特別調査委員会の設置に関するお知らせ", "", ""),      # 3 年より前にあった題名 ＝ また初めて
            ("b1", "2020-03-10 15:00:00", "1302.T", "会社1", "自己株式の取得状況に関するお知らせ", "", ""),      # 別の会社では初めて
            ("b2", "2020-03-10 16:00:00", "1302.T", "会社1", "Notice of Share Repurchase", "", "")]
    texts = {"a1": "当社は自己株式を取得しました。取得した株式の総数は 100 株です。" * 10,
             "a2": "当社は自己株式を取得しました。取得した株式の総数は 2,300 株です。" * 10,
             "a3": "当社は特別調査委員会を設置しました。不適切な会計処理の疑いについて調査します。" * 8,
             "a4": "取得を中止します。理由は、公開買付けの開始に伴う法令上の制約によるものです。今後の方針は未定です。" * 6,
             "a6": "組織を変更します。",
             "a7": "当社は特別調査委員会を設置しました。品質に関する不適切な行為について調査します。" * 8,
             "b1": "当社は自己株式を取得しました。取得した株式の総数は 500 株です。" * 10,
             "b2": "Notice of share repurchase. The company acquired its own shares. " * 6}
    return pd.DataFrame(rows, columns=C.COLUMNS), texts


def test_flags_for_the_whole_history_agree_with_the_reading_list_day_by_day():
    """T2 の印は、読む一覧（その日の分を作る道具）が「出す」と言う開示と、1 件残らず同じ。"""
    for disc, texts in (small_list(), world(seed=6, end="2017-03-31")[:2]):
        fast = T.listed(disc, texts.get)
        slow = {}
        for day in sorted(set(disc["time"].str[:10])):
            t = D.describe(disc, texts.get, day)
            slow.update({r.id: ("first" if r.why.startswith(D.FIRST) else "changed" if r.why.startswith(D.CHANGED) else "") for r in t.itertuples(index=False)})
        assert fast == slow
    flags = T.listed(*[small_list()[0], small_list()[1].get])
    assert (flags["a1"], flags["a2"], flags["a3"], flags["a4"], flags["a5"], flags["a6"], flags["a7"], flags["b1"], flags["b2"]) == \
        ("first", "", "first", "changed", "", "", "first", "first", "")


def test_verdict_needs_all_four_conditions():
    months = pd.date_range("2019-01-31", periods=72, freq="ME")
    good = pd.Series(0.01 + 0.002 * np.sin(np.arange(72)), index=months)
    assert T.judge(good, 99.0)["verdict"] == "使えそう"
    assert T.judge(good, 90.0)["verdict"] == "使えない"                             # でたらめに選ぶより良い、と言えない
    weak_late = good.copy()
    weak_late.iloc[36:] = np.tile([0.03, -0.028], 18)                               # 後半は、プラスだが t 値が小さい
    j = T.judge(weak_late, 99.0)
    assert j["mean2"] > 0 and j["t2"] < 1.65 and j["verdict"] == "まだ判断できない"
    assert T.judge(-good, 99.0)["verdict"] == "使えない"
    short = T.judge(good.iloc[:59], 99.0)
    assert short["verdict"] == T.SHORT and np.isnan(short["mean"]) and np.isnan(short["t"])      # 数が足りないときは、成績も出さない
    edge = pd.Series(np.r_[0.0100 + 0.06 * np.tile([1, -1], 18), 0.0101 + 0.03 * np.tile([1, -1], 18)], index=months)
    j = T.judge(edge, 99.0)
    assert 1.65 <= j["t"] < T.THRESHOLD and j["t2"] >= 1.65
    assert j["verdict"] == "使えそう" and j["verdict_ref"] == "まだ判断できない"      # 参考の列は、全期間の線が通し番号 103 個の基準（2.541）


def test_check_tells_counts_only_and_warns_when_the_months_are_too_few(planted):
    disc, texts, close, _ = planted
    lines, warns = T.check(disc, texts.get, close)
    said = "\n".join(lines)
    assert "T1" in said and "T2" in said and "2019" in said and "か月" in said and warns == []
    assert "%" not in said and "t 値" not in said and "使えそう" not in said             # 成績・判定は出さない
    d2, t2, c2 = world(seed=7, end="2022-06-30")
    _, warns = T.check(d2, t2.get, c2)
    assert any("60 か月に届かない" in w for w in warns)


def test_report_shows_the_verdicts_the_chance_count_and_the_references(planted):
    text = T.report(planted[3])
    for word in ("T1", "T2", "1 回目として", "偶然より良い割合", "偶然でもいくつ通るか", "参考", "通し番号", "生き残った会社", "お金は入れない", "重みの大きい"):
        assert word in text, word


def tool_world(tmp_path, monkeypatch):
    disc, texts, close = world(seed=8)
    root, data = tmp_path / "agents", tmp_path / "stocks"
    (root / "ir").mkdir(parents=True)
    data.mkdir()
    disc.to_csv(root / "ir" / "disclosures.csv", index=False)
    for r in disc.itertuples(index=False):
        q = C.text_path(root / "ir", r)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(texts[r.id], encoding="utf-8")
    m = load_script("agents_textml")
    monkeypatch.setattr(m, "prices", lambda d: (close, close))
    monkeypatch.setattr(T, "MARKER", tmp_path / "T_DONE.json")
    monkeypatch.setattr(T, "RESULT", {})                     # 記録した結果（本物）は、作り物の世界では空にする
    monkeypatch.setattr(T, "PLACEBO", 20)
    monkeypatch.setattr(T, "FLIPS", 200)
    return m, Namespace(root=str(root), data=str(data), out=str(tmp_path / "out"), check=False, warnings_seen=False)


def test_tool_checks_first_and_runs_only_once(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    m.cmd_textml(Namespace(**{**vars(args), "check": True}))
    said = capsys.readouterr().out
    assert "点検" in said and "成績は出していない" in said and not T.MARKER.exists()
    out = m.cmd_textml(args)
    said = capsys.readouterr().out
    assert out.name == "textml.md" and "T1" in said and "判定" in said and T.MARKER.exists()
    with pytest.raises(SystemExit) as stop:
        m.cmd_textml(args)
    assert "1 回だけ" in str(stop.value)
    monkeypatch.setattr(T, "MARKER", tmp_path / "none.json")
    monkeypatch.setattr(T, "RESULT", {"date": "2026-12-01"})
    with pytest.raises(SystemExit):
        m.cmd_textml(args)                                                          # 別の機械でも、結果を書いた後は動かない


def test_tool_does_not_calculate_while_a_warning_stands(tmp_path, monkeypatch, capsys):
    m, args = tool_world(tmp_path, monkeypatch)
    monkeypatch.setattr(T, "check", lambda *a, **k: (["点検の行"], ["⚠ 見てほしい所"]))
    with pytest.raises(SystemExit) as stop:
        m.cmd_textml(args)
    assert "⚠ 見てほしい所" in str(stop.value) and "指令役" in str(stop.value) and not T.MARKER.exists()


def test_result_is_recorded_and_the_tool_stays_stopped(tmp_path, monkeypatch):
    recorded = T.RESULT                                                             # 1 回計算して docs/ir_text.md 7 章に書いた結果（2026-11-30）
    assert recorded == {"date": "2026-11-30", "verdicts": {"T1": "使えない", "T2": "使えない"}, "trials": 103}
    m, args = tool_world(tmp_path, monkeypatch)                                     # 印のファイルが無い、別の機械
    monkeypatch.setattr(T, "RESULT", recorded)
    monkeypatch.setattr(T, "check", lambda *a, **k: pytest.fail("本文を読みに行った"))
    with pytest.raises(SystemExit) as stop:
        m.cmd_textml(args)                                                          # 本文も値段も読まずに止まる
    assert "もう計算した" in str(stop.value) and "動かし直さない" in str(stop.value)
    assert not T.MARKER.exists() and not (tmp_path / "out").exists()
