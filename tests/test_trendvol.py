"""流れの強さと、その先の荒れ具合（cfdbot/trendvol.py）。docs/trend_vol.md（AX-8）。作った値動きだけ。期待する数字は、手か、別の素朴な計算で出したもの。"""

import json
import resource
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot import optvol as V
from cfdbot import trendvol as T
from cfdbot.universe import BY_KEY


@pytest.fixture(autouse=True)
def before_the_result_is_written(request, monkeypatch):
    """道具を動かす試験は、記録する前の形（RESULT が空）で動かす。1 回計算して RESULT に書いた後も、そのまま通るように（すぐ下の試験だけは、書いた値を見る）。"""
    if request.node.name != "test_the_answer_is_not_written_before_the_one_and_only_run":
        monkeypatch.setattr(T, "RESULT", {})


def test_the_answer_is_not_written_before_the_one_and_only_run():
    assert T.RESULT == {"date": "2026-12-23", "word": "足しになる", "trials": 106}      # 2026-12-23 に 1 回計算した（docs/trend_vol.md 10 章）


# --------------------------------------------------------------------------- 市場（2.2）
def test_the_markets_are_everything_the_paper_did_not_use():
    paper = {"SP500", "NIKKEI", "DAX", "FTSE", "HANGSENG", "UST10Y", "USDJPY", "EURUSD", "GBPUSD", "AUDUSD", "USDCAD", "NZDUSD", "WTI", "NATGAS", "GOLD", "COPPER", "SOYBEAN"}
    assert len(paper) == 17 and paper <= set(BY_KEY)
    assert {k for g in T.GROUPS.values() for k in g} == set(BY_KEY) - paper
    assert {name: len(g) for name, g in T.GROUPS.items()} == {"商品": 9, "為替": 4, "株の指数": 5, "国債": 2, "個別株": 20, "暗号資産": 2}


# --------------------------------------------------------------------------- 流れ（2.3）
def slow_waves(change, spans, settle, cap=2.5, jump=20.0):
    """決まりの文を、そのまま 1 日ずつ書き下したもの。"""
    c = []
    for t, x in enumerate(change):
        if t >= settle:
            sd = np.std(c)
            x = min(max(x, -jump * sd), jump * sd)
        c.append(x)
    out = np.full((len(c), len(spans)), np.nan)
    for j, span in enumerate(spans):
        w = [n * np.exp(-2 * n / span) for n in range(5 * span)]
        size = np.sqrt(sum(v * v for v in w))
        w = [v / size for v in w]
        for t in range(len(c)):
            if t + 1 < max(settle, 5 * span):
                continue
            total = sum(w[n] * c[t - n] for n in range(5 * span))
            out[t, j] = min(max((total - np.mean(c[: t + 1]) * sum(w)) / np.std(c[: t + 1]), -cap), cap)
    return out


def test_waves_follow_the_written_rule_day_by_day():
    rng = np.random.default_rng(1)
    c = 0.001 + 0.01 * rng.standard_normal(90)
    c[60] = 3.0                                                       # めったに無い跳ね。ばらつきの 20 倍で切る
    got = T.waves(c, (2, 4), settle=30)
    np.testing.assert_allclose(got, slow_waves(c, (2, 4), 30), atol=1e-10)
    assert np.isnan(got[:29]).all() and np.isfinite(got[29:]).all()


def test_tomorrow_does_not_change_today():
    c = 0.01 * np.random.default_rng(2).standard_normal(500)
    later = c.copy()
    later[400:] = 0.5
    np.testing.assert_array_equal(T.waves(c)[:400], T.waves(later)[:400])


def test_up_and_down_have_opposite_direction_and_the_same_strength():
    c = np.concatenate([0.01 * np.random.default_rng(3).standard_normal(400), np.full(60, 0.02)])
    up, down = T.waves(c), T.waves(-c)
    np.testing.assert_allclose(up.mean(axis=1), -down.mean(axis=1))
    np.testing.assert_allclose((up ** 2).mean(axis=1), (down ** 2).mean(axis=1))
    assert up.mean(axis=1)[-1] > 1 and (up ** 2).mean(axis=1)[-1] > 2


def test_the_first_day_needs_five_times_the_longest_span():
    got = T.waves(0.01 * np.random.default_rng(4).standard_normal(400))
    assert np.isnan(got[318]).any() and np.isfinite(got[319]).all()                    # 5 × 64 ＝ 320 日め


def test_a_quiet_but_steady_climb_is_strong_only_when_measured_by_its_own_swing():
    c = np.concatenate([0.02 * np.random.default_rng(5).standard_normal(600), 0.001 + 0.0003 * np.random.default_rng(6).standard_normal(340)])
    by_history, by_own = (T.waves(c, own=own)[-1] ** 2 for own in (False, True))
    assert by_history.mean() < 0.5 and by_own.mean() > 4


# --------------------------------------------------------------------------- 表（材料と当てるもの）
def bars(n, seed, start="2001-01-01", size=0.01, freq="B"):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(size * rng.standard_normal(n)))
    hi, lo = c * np.exp(size * np.abs(rng.standard_normal(n))), c * np.exp(-size * np.abs(rng.standard_normal(n)))
    return pd.DataFrame({"open": c, "high": hi, "low": lo, "close": c}, index=pd.date_range(start, periods=n, freq=freq))


def test_the_table_uses_the_same_inputs_and_target_as_the_earlier_test_plus_the_direction():
    d = V.days(bars(900, 7))
    t = T.table(d)
    np.testing.assert_allclose(t.x[:, :8], V.inputs(d)[:, 1:])
    w = T.waves(d["change"].to_numpy())
    np.testing.assert_allclose(t.x[:, 8], w.mean(axis=1))
    np.testing.assert_allclose(t.v, (w ** 2).mean(axis=1))
    np.testing.assert_allclose(t.y, V.target(d))


# --------------------------------------------------------------------------- まとめて学ぶ（2.4）
def made(n_markets=3, n=1500, seed=0, effect=0.0, start="2001-01-01"):
    """当てる数字 y が、材料 x と（effect があれば）v で決まる、作った表。"""
    out = {}
    for m in range(n_markets):
        rng = np.random.default_rng([seed, m])
        day = pd.bdate_range(start, periods=n)
        x, v = rng.standard_normal((n, 9)), rng.standard_normal(n) ** 2
        y = m + x @ np.linspace(-0.5, 0.5, 9) + effect * v + 0.3 * rng.standard_normal(n)
        y[-5:] = np.nan
        out[f"M{m}"] = T.Table(day, x, v, y)
    return out


def slow_errors(tables, use_v, ahead=5, warmup=500):
    """年ごとに、市場ごとの定数（0 と 1 の列）を入れた、ふつうの最小二乗で当て直す。"""
    out = {k: np.full(len(t.day), np.nan) for k, t in tables.items()}
    for year in sorted({y for t in tables.values() for y in t.day.year}):
        begin = pd.Timestamp(year, 1, 1)
        rows, right, names = [], [], []
        for k, t in tables.items():
            first = int(np.searchsorted(t.day, begin))
            ok = np.isfinite(t.x).all(axis=1) & np.isfinite(t.v) & np.isfinite(t.y)
            learn = [i for i in range(len(t.day)) if ok[i] and i + ahead < first]
            if len(learn) >= warmup:
                names.append(k)
                rows.append((k, learn))
        if not names:
            continue
        z, y = [], []
        for k, learn in rows:
            t = tables[k]
            z += [[*(1.0 if k == n else 0.0 for n in names), *t.x[i], *([t.v[i]] if use_v else [])] for i in learn]
            y += [t.y[i] for i in learn]
        w = np.linalg.lstsq(np.array(z), np.array(y), rcond=None)[0]
        for k in names:
            t = tables[k]
            for i in np.flatnonzero(t.day.year == year):
                if np.isfinite(t.x[i]).all() and np.isfinite(t.v[i]) and np.isfinite(t.y[i]):
                    out[k][i] = (t.y[i] - np.array([*(1.0 if k == n else 0.0 for n in names), *t.x[i], *([t.v[i]] if use_v else [])]) @ w) ** 2
    return out


def test_the_pooled_fit_is_ordinary_least_squares_with_one_constant_per_market():
    tables = made(effect=0.4)
    tables["M1"].x[100:140, 3] = np.nan                                # そろわない日は、学ぶのにも、当てるのにも使わない
    tables["LATE"] = made(1, 900, seed=9, start="2004-06-01")["M0"]    # 後から入る市場
    p = T.Pool(tables)
    for use_v in (False, True):
        want = slow_errors(tables, use_v)
        got = p.errors([*range(9), *([9] if use_v else [])])
        for k in tables:
            np.testing.assert_allclose(p.of(got, k), want[k], atol=1e-9)
    assert np.isnan(p.of(got, "LATE")[tables["LATE"].day.year <= 2006]).all() and np.isfinite(p.of(got, "LATE")[tables["LATE"].day.year == 2007]).any()


def test_months_need_enough_markets_and_finished_weeks():
    tables = made(4, 1500)
    tables["SHORT"] = T.Table(*(a[:1200] for a in (tables["M0"].day, tables["M0"].x, tables["M0"].v, tables["M0"].y.copy())))
    tables["SHORT"].y[-5:] = np.nan
    p = T.Pool(tables)
    e = p.errors(range(9))
    by = p.months(e)
    ends = {k: by[k].dropna().index[-1] for k in tables}
    assert ends["M0"] == tables["M0"].day[-5].to_period("M") - 1 and ends["SHORT"] == tables["SHORT"].day[-5].to_period("M") - 1
    assert T.join(by, fewest=5).index[-1] == ends["SHORT"] and T.join(by, fewest=4).index[-1] == ends["M0"]
    month = by.index[10]
    want = np.mean([np.nanmean(p.of(e, k)[tables[k].day.to_period("M") == month]) for k in tables])
    assert T.join(by, fewest=5)[month] == pytest.approx(want)


# --------------------------------------------------------------------------- 日付をずらした偶然と、判定（2.5）
def test_every_market_is_shifted_by_the_same_share_of_its_length():
    a, b = T.moves(1000), T.moves(3000)
    assert len(a) == T.SHIFTS == 200 and (a[0], a[-1]) == (250, 750) and (b[0], b[-1]) == (250, 2750)
    assert a[100] == round(250 + 500 * 100 / 199) and b[100] == round(250 + 2500 * 100 / 199)


def test_a_shift_moves_only_the_strength_and_only_inside_each_market():
    tables = made(2, 1400, effect=0.4)
    tables["M0"].v[:7] = np.nan
    moved = T.shifted(tables, 3)
    for k, t in tables.items():
        rows = np.flatnonzero(np.isfinite(t.v))
        np.testing.assert_array_equal(moved[k].v[rows], np.roll(t.v[rows], T.moves(len(rows))[3]))
        assert np.isnan(moved[k].v[:7]).all() == (k == "M0")
        assert moved[k].x is t.x and moved[k].y is t.y


@pytest.fixture(scope="module")
def few(request):
    return dict(fewest=3, count=40)


def test_a_real_strength_effect_passes(few):
    j = T.judge(made(4, 3000, effect=0.10), **few)
    assert j["word"] == V.GOOD and j["share"] == 100.0 and j["t"] > 3 and j["mean"] > 0


def test_no_effect_does_not_pass(few):
    words = [T.judge(made(4, 2600, seed=s), **few)["word"] for s in range(6)]
    assert words == [V.BAD] * 6


def test_too_few_months_are_not_judged(few):
    j = T.judge(made(4, 1500), **few)
    assert j["word"] == V.SHORT and set(j) == {"word", "months"} and j["months"] < 60


def test_the_judgement_is_the_mean_over_markets_not_over_days(few):
    """日の多い市場（暗号資産）が、答えを多く決めない。"""
    tables = made(4, 2600, effect=0.05)
    j = T.judge(tables, **few)
    p = T.Pool(tables)
    d = T.join(p.months(p.errors(range(9)) - p.errors(range(10))), fewest=3)
    pd.testing.assert_series_equal(j["d"], d)
    assert j["mean"] == pytest.approx(d.mean()) and j["t"] == pytest.approx(V.t_value(d))
    assert (j["n1"], j["n2"]) == (len(d) // 2, len(d) - len(d) // 2)


def test_the_headline_row_counts_the_same_months_as_the_judgement():
    """30〜38 の市場が残ったとき、「組ごと」の行の決まり（半分以上に値のある月）が、判定した形の行に入り込まない。後から始まる市場があると、月の数がずれて分かる。"""
    late = {f"L{i}": t for i, t in enumerate(made(15, 2800, seed=50, start="2004-02-02").values())}
    tables = {**made(17, 3600), **late}
    j = T.judge(tables, count=2)
    p = T.Pool(tables)
    c = T.cuts(p, p.errors(range(T.STRENGTH)), p.errors(range(T.STRENGTH + 1)))
    assert c["months"] == j["months"] and c["t"] == pytest.approx(j["t"])
    assert (c["first"] > 0, c["later"] > 0) == (j["d"].iloc[:j["n1"]].mean() > 0, j["d"].iloc[j["n1"]:].mean() > 0)
    group = T.cuts(p, p.errors(range(T.STRENGTH)), p.errors(range(T.STRENGTH + 1)), names=["M0", "M1", "M2"])
    assert group["months"] > j["months"]                                              # 組ごとの行は、組の市場の半分以上に値のある月


# --------------------------------------------------------------------------- 点検（5 章）
def write(folder, key, b):
    folder.mkdir(parents=True, exist_ok=True)
    b.rename_axis("date").reset_index().assign(date=lambda f: f["date"].dt.strftime("%Y-%m-%d")).to_csv(folder / f"{key}.csv", index=False)


KEYS = [k for g in T.GROUPS.values() for k in g]
LONG = 4400                                                          # 当て始めが 2005 年で、150 か月に届く長さ
NOW = pd.Timestamp("2001-01-01") + pd.offsets.BDay(LONG)


@pytest.fixture(scope="module")
def crowd(tmp_path_factory):
    """42 の市場の、作った日足を 1 度だけ書いて、要る市場だけを、試験の置き場所につなぐ。"""
    whole = tmp_path_factory.mktemp("crowd")
    for i, k in enumerate(KEYS):
        write(whole, k, bars(LONG, 100 + i))

    def put(root, keys):
        (root / "trendvol").mkdir(exist_ok=True)
        for k in keys:
            (root / "trendvol" / f"{k}.csv").symlink_to(whole / f"{k}.csv")
    return put


def test_a_clean_set_has_no_warning_and_shows_no_result(tmp_path, crowd):
    crowd(tmp_path, KEYS)
    c = T.check(tmp_path, NOW)
    assert c["warnings"] == [] and c["left"] == {"商品": 9, "為替": 4, "株の指数": 5, "国債": 2, "個別株": 20, "暗号資産": 2}
    text = "\n".join(T.check_lines(c))
    assert "残った市場: 42" in text and "⚠ は無い" in text
    assert not any(w in text for w in ("外れ", "t 値", "足しになる"))


def test_markets_with_poor_records_are_left_out_by_the_written_rules(tmp_path, crowd):
    crowd(tmp_path, KEYS[4:])
    write(tmp_path / "trendvol", KEYS[1], bars(900, 1))                                                  # 日が足りない
    still = bars(LONG, 2)
    still.iloc[::15] = np.nan
    still = still.ffill().bfill()                                                                        # 15 日に 1 日、前の日のまま（動きの無い日）
    still.loc[still.index[::15], ["open", "high", "low"]] = still.loc[still.index[::15], ["close"]].to_numpy()
    write(tmp_path / "trendvol", KEYS[2], still)
    thin = bars(LONG, 3)
    thin.loc[thin.index[::8], ["high", "low"]] = thin.loc[thin.index[::8], ["close"]].to_numpy()          # 8 日に 1 日、高値も安値も終値と同じ
    write(tmp_path / "trendvol", KEYS[3], thin)
    c = T.check(tmp_path, NOW)
    assert {k: r["out"] for k, r in c["rows"].items() if r["out"]} == {
        KEYS[0]: "ファイルが無い", KEYS[1]: "使える日が 1,000 日に満たない", KEYS[2]: "取引の記録が無い日が 5% を超える", KEYS[3]: "高値と安値の幅がとても狭い日が 10% を超える"}
    assert c["warnings"] == [] and sum(c["left"].values()) == 38
    assert set(T.load(tmp_path)) == set(KEYS[4:])


def test_the_warnings_are_named(tmp_path):
    for i, k in enumerate([k for k in KEYS if k not in T.GROUPS["国債"]][:29]):
        write(tmp_path / "trendvol", k, bars(2000, 100 + i))
    c = T.check(tmp_path, pd.Timestamp("2001-01-01") + pd.offsets.BDay(2060))
    assert c["codes"] == ["1", "2", "3", "4"]
    text = "\n".join(c["warnings"])
    assert "残った市場が 29" in text and "国債" in text and "150 に届かない" in text and "10 日を超えて古い" in text


def test_missing_crypto_alone_is_not_a_warning(tmp_path, crowd):
    crowd(tmp_path, [k for k in KEYS if k not in T.GROUPS["暗号資産"]])
    assert T.check(tmp_path, NOW)["warnings"] == []


# --------------------------------------------------------------------------- 全体と、報告
def test_the_report_says_what_it_is_and_what_not_to_do(tmp_path, crowd):
    keys = [*T.GROUPS["商品"], *T.GROUPS["為替"], *T.GROUPS["株の指数"], *T.GROUPS["国債"], *T.GROUPS["個別株"][:5]]
    crowd(tmp_path, keys)
    c = T.check(tmp_path, NOW)
    res = T.run(tmp_path, count=6, draws=200)
    text = "\n".join(T.report_lines(res, c, "2026-12-23 10:00"))
    assert "高く出やすい数字なので、100% でも、それだけで確かな証拠とは読まない" in text
    assert "儲けの検証ではない" in text and "1 回目として" in text and "偶然でもいくつ通るか" in text and "判定しない" in text
    assert res["judged"]["word"] in (V.GOOD, V.UNSURE, V.BAD) and f"**{res['judged']['word']}**" in text
    for form in ("1 か月先", "論文と同じ足し方", "同じ重みで測った荒れ具合", "その日数の間の荒れ具合で割った形", "2008 年と 2020 年を除いた形", *T.GROUPS):
        assert form in text
    assert not any(w in text for w in ("シャープ", "ボラティリティ", "買い時", "買い", "nan"))


@pytest.mark.parametrize("word, start", [(V.GOOD, "「一方向に強く動いた後は、その先も荒れやすい」が"), (V.UNSURE, "後半だけでは"), (V.BAD, "流れの強さを足しても、はっきり良くなったとは言えなかった")])
def test_the_reading_was_decided_beforehand(word, start):
    read, after = T.reading(word)
    assert read.startswith(start) and "お金は入れない" in after
    assert f"| {word} | {read} | {after} |" in (Path(__file__).resolve().parents[1] / "docs" / "trend_vol.md").read_text(encoding="utf-8")       # 先に書いた読み方と、次にすること（7 章）と、1 字もちがわない
    assert "閉じる" not in after                                                 # 何をしなくてよいのかが、伝わらない言葉


# --------------------------------------------------------------------------- 1 回だけの印
def test_the_marker_keeps_the_word_and_the_report(tmp_path):
    marker = tmp_path / "trendvol" / "AX8_DONE.json"
    assert T.done(marker) is None
    T.mark(marker, {"judged": {"word": V.BAD}}, ["# 題"], "2026-12-23 10:00")
    assert T.done(marker)["word"] == V.BAD and json.loads(marker.read_text(encoding="utf-8"))["report"] == ["# 題"]


def test_a_failed_save_leaves_no_half_written_marker(tmp_path):
    """空き容量が足りずに書ききれなかったとき、欠けた印を残さない（欠けた印は「計算した」とみなすので、結果が無いまま、二度と計算できなくなる）。"""
    marker = tmp_path / "trendvol" / "AX8_DONE.json"
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (4096, hard))
    try:
        with pytest.raises(OSError):
            T.mark(marker, {"judged": {"word": V.BAD}}, ["あ" * 20_000], "2026-12-23 10:00")
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    assert T.done(marker) is None and not list(marker.parent.glob("*"))
    T.mark(marker, {"judged": {"word": V.BAD}}, ["# 題"], "2026-12-23 10:00")           # 空きができたら、同じように書ける
    assert T.done(marker)["word"] == V.BAD


def test_a_broken_marker_still_counts_as_done(tmp_path):
    marker = tmp_path / "AX8_DONE.json"
    marker.write_text("{", encoding="utf-8")
    assert T.done(marker) == {"date": "?", "word": "?"}


def test_the_written_result_stops_other_machines(monkeypatch, tmp_path):
    monkeypatch.setattr(T, "RESULT", {"date": "2026-12-23", "word": V.BAD, "trials": 106})
    assert T.done(tmp_path / "無い.json")["word"] == V.BAD
