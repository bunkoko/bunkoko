"""トレンドの儲けの中身分け（AX-7）。docs/arxiv_calc.md 3.4。どれも作ったデータ。"""

import json
import re

import numpy as np
import pandas as pd
import pytest

from cfdbot import ax as A
from cfdbot.ax import trendsplit as T

from .test_ax_rolls import write_files


def loop(r, span, a=252, target=0.10):
    """決まりの式を、1 日ずつ、そのまま書いたもの。"""
    k = 2 / 34
    nu = 1 - 2 / (span + 1)
    el = np.sqrt((1 + nu) / (1 - nu))
    var, L, S_prev, w_prev = r[0] ** 2, 0.0, 0.0, 0.0
    f, w, z = [], [], []
    for x in r[1:]:
        sigma_before = np.sqrt(var)
        var = (1 - k) * var + k * x * x
        z.append(x / sigma_before)
        if len(z) <= T.WARM:                                    # ならしの 33 日は、向きを作らない
            z[-1] = np.nan
            f.append(np.nan)
            w.append(np.nan)
            continue
        f.append(S_prev * z[-1] * target / np.sqrt(a))
        assert f[-1] == pytest.approx(w_prev * x, abs=1e-15)    # 昨日の持ち高 × 今日の動き
        L = (1 - nu) * z[-1] + nu * L
        S_prev = el * L
        w_prev = S_prev * target / (np.sqrt(a) * np.sqrt(var))
        w.append(w_prev)
    return np.array(f), np.array(w), np.array(z)


def noise(n, seed=0, sd=0.01):
    return np.random.default_rng(seed).normal(0, sd, n)


def test_the_path_is_the_written_rule_day_by_day():
    r = noise(300)
    f, w, z = loop(r, 20)
    p = T.path(pd.Series(r), 20)
    np.testing.assert_allclose(p["f"].to_numpy()[1:], f, rtol=1e-9)
    np.testing.assert_allclose(p["w"].to_numpy()[1:], w, rtol=1e-9)
    np.testing.assert_allclose(p["z"].to_numpy()[1:], z, rtol=1e-9)


def test_the_path_never_looks_ahead():
    r = noise(300)
    a = T.path(pd.Series(r), 60)
    r[200] = 0.2
    b = T.path(pd.Series(r), 60)
    assert a["w"][:200].equals(b["w"][:200]) and b["f"][200] == pytest.approx(a["w"][199] * 0.2) and a["w"][200] != b["w"][200]


def test_the_persistence_part_is_the_long_sum_of_the_formula():
    r = noise(900, 2) + 0.0005
    z = T.path(pd.Series(r), 60)["z"].dropna().to_numpy()
    got = T.split(pd.Series(r), 60, 0.0004, 0.03)
    n, nu, d = len(z), 1 - 2 / 61, z - z.mean()
    gamma = [np.sum(d[m:] * d[: n - m]) / n for m in range(n)]
    el = np.sqrt((1 + nu) / (1 - nu))
    assert got["persist"] == pytest.approx(252 * 0.1 / np.sqrt(252) * el * (1 - nu) * sum(nu ** (m - 1) * gamma[m] for m in range(1, n)))
    assert got["drift"] == pytest.approx(252 * 0.1 / np.sqrt(252) * el * z.mean() ** 2)


@pytest.mark.parametrize("span", T.SPANS)
def test_the_two_parts_add_up_to_what_the_path_really_made(span):
    r = np.zeros(8000)
    e = noise(8000, 5)
    r[0] = e[0]
    for i in range(1, 8000):
        r[i] = 0.05 * r[i - 1] + e[i] + 0.0002
    got = T.split(pd.Series(r), span, 0, 0)
    assert got["persist"] + got["drift"] == pytest.approx(got["direct"], abs=0.004)           # 始まりの、ならしの分だけちがう
    f, *_ = loop(r, span)
    assert got["direct"] == pytest.approx(252 * np.nanmean(f))


def test_a_pure_drift_has_no_persistence_and_a_pure_echo_has_no_drift():
    n = 200_000
    up = T.split(pd.Series(noise(n, 6) + 0.0008), 60, 0, 0)
    el = np.sqrt((1 + 59 / 61) / (2 / 61))
    assert up["drift"] == pytest.approx(np.sqrt(252) * 0.1 * el * 0.08 ** 2, rel=0.1) and abs(up["persist"]) < 0.01 * 0.8
    e, r = noise(n, 7), np.zeros(n)
    for i in range(1, n):
        r[i] = 0.06 * r[i - 1] + e[i]
    echo = T.split(pd.Series(r), 20, 0, 0)
    assert abs(echo["drift"]) < 0.002
    nu = 19 / 21
    assert echo["persist"] == pytest.approx(np.sqrt(252) * 0.1 * np.sqrt((1 + nu) / (1 - nu)) * (1 - nu) * 0.06 / (1 - nu * 0.06) * echo["var"], rel=0.1)
    assert echo["real"] == pytest.approx(0.06, abs=0.006)                                      # 入れた続きやすさが、出てくる


def test_costs_by_hand():
    r = pd.Series(noise(1500, 8))
    w = T.path(r, 20)["w"].dropna().to_numpy()
    got = T.split(r, 20, 0.0004, 0.03)
    assert got["trade"] == pytest.approx(0.0004 * 252 * np.abs(np.diff(w)).sum() / (len(w) - 1))
    assert got["hold"] == pytest.approx(0.03 * np.abs(w).mean())


def test_the_needed_persistence_pays_exactly_the_cost():
    got = T.split(pd.Series(noise(1500, 8)), 60, 0.0004, 0.03)
    nu, el, var = 59 / 61, np.sqrt((1 + 59 / 61) / (2 / 61)), got["var"]
    for phi, want in ((got["need"], got["trade"] + got["hold"]), (got["real"], got["persist"])):
        back = np.sqrt(252) * 0.1 * el * (1 - nu) * var * sum(nu ** (m - 1) * phi ** m for m in range(1, 400))
        assert back == pytest.approx(want, rel=1e-6)
    assert T.phi(-0.6, 0.98) is None                                                           # 式の外（−1 より下になる）は、出さない


def test_the_width_of_luck_and_the_tilt_of_the_two_parts_in_a_world_with_nothing():
    """くせの無い世界を 300 回。続きやすさの分は、式の幅だけふれ、長い上がり下がりの分のほうへ、平均で少しずれる。"""
    got = [T.split(pd.Series(noise(1400, 100 + i)), 250, 0, 0) for i in range(300)]
    p, d = (np.array([g[k] for g in got]) for k in ("persist", "drift"))
    g = got[0]
    assert d.mean() == pytest.approx(np.mean([x["tilt"] for x in got]), rel=0.25) and p.mean() == pytest.approx(-d.mean(), abs=0.01)
    assert (p + d).std() * 1.96 == pytest.approx(g["luck"], rel=0.25)


def test_the_counting_starts_on_the_asked_day_but_the_warm_up_uses_what_came_before():
    days = pd.bdate_range("2000-01-03", periods=700)
    r = pd.Series(noise(700, 9), index=days)
    got = T.split(r, 20, 0, 0, start=pd.Timestamp("2001-01-01"))
    n = int((days >= "2001-01-01").sum())
    assert got["days"] == n
    f, *_ = loop(r.to_numpy(), 20)
    assert got["direct"] == pytest.approx(252 * f[-n:].mean())


# --------------------------------------------------------------------------- ファイルから
@pytest.fixture(scope="module")
def files(tmp_path_factory):
    data = write_files(tmp_path_factory.mktemp("split"))
    return data, T.compute(data)


def test_both_halves_come_out(files):
    got = files[1]
    assert [s["name"] for s in got["sides"]] == ["Yahoo の先物", "フィリップ"] and got["why"] == ""
    for s in got["sides"]:
        assert [(r["key"], r["span"]) for r in s["rows"]] == [(k, n) for k in ("GOLD", "SILVER", "WTI", "BRENT") for n in (20, 60, 120, 250)]
    y, b = got["sides"]
    assert y["rows"][0]["first"] == "2001-01-01" and b["rows"][0]["first"] > "2024-11" and y["rows"][0]["round"] == 0.0008
    assert b["rows"][0]["days"] < 262 * 2                                                      # 土曜の朝の短い足は、金曜とまとめる


def test_yahoo_still_comes_out_without_the_broker(files, tmp_path):
    ctx = tmp_path / "context" / "yahoo"
    ctx.mkdir(parents=True)
    for p in (files[0] / "context" / "yahoo").glob("*.csv"):
        (ctx / p.name).write_bytes(p.read_bytes())
    got = T.compute(tmp_path)
    assert [s["name"] for s in got["sides"]] == ["Yahoo の先物"] and "フィリップの値段が無い" in got["why"]
    assert sum("フィリップの分は出せなかった" in t for t in T.lines(got)) == 1
    (ctx / "fut_silver.csv").unlink()
    with pytest.raises(A.NotReady, match="銀.*cfd context"):
        T.compute(tmp_path)


def test_the_report(files):
    got = json.loads(json.dumps(files[1]))
    text = T.lines(got)
    assert [t.split(":")[0] for t in text if t.startswith("**表")] == ["**表 1", "**表 2"]
    rows = [t for t in text if t.startswith("| ") and "日 |" in t]
    assert len(rows) == 32
    for t, r in zip(rows, [r for s in got["sides"] for r in s["rows"]]):
        assert ("コスト負け" in t) == (r["persist"] < r["trade"] + r["hold"])
    whole = "\n".join(text)
    for must in ("商品や長さを選び直さない", "銀の再開の決まり", "`docs/costnow.md`", "1 日ごとの続きやすさ"):
        assert must in whole
    for never in ("シャープ", "ボラティリティ", "中央値", "分位", "シミュレーション", "勧め", "nan", "None", "安全"):
        assert never not in whole, never
    assert set(re.findall(r"[A-Za-z]{2,}", re.sub(r"`[^`]*`", "", whole))) <= {"EA", "Yahoo", "WTI"}
    assert whole.count("実際の続きやすさ（儲けから逆算）") >= 2 and "実際に、きょうとあしたの動きをくらべた数字ではない" in whole
    assert whole.count("逆算した続きやすさも、250 日では、くせが無くても、20 回に 1 回は") == 2
    assert "長い上がり下がりの分は、作りの上で、マイナスにならない" in whole and "プラスだから効いた、とは読まない" in whole


def test_the_plain_day_to_day_likeness_is_shown_beside_it(files):
    """逆算した数字とは別に、きょうとあしたの動きの似ぐあいを、そのまま測った数字も出す。"""
    got = json.loads(json.dumps(files[1]))
    for s in got["sides"]:
        for r in s["rows"]:
            assert -0.3 < r["next"] < 0.3 and r["next_luck"] == pytest.approx(1.96 / np.sqrt(r["days"]))
        assert len({(r["key"], r["next"]) for r in s["rows"]}) == 4                             # 平均線の長さには、よらない
    text = "\n".join(T.lines(got))
    assert text.count("- 実際に測った、きょうとあしたの動きの似ぐあい（1 なら同じ向き、0 なら関係なし）: 金 ") == 2


def test_the_width_of_the_worked_back_number_in_a_world_with_nothing():
    got = [T.split(pd.Series(noise(6500, 500 + i)), 250, 0, 0) for i in range(200)]
    low, high = got[0]["free"]
    assert low == pytest.approx(-0.24, abs=0.03) and high == pytest.approx(0.16, abs=0.02)
    out = np.mean([not low < g["real"] < high for g in got])
    assert 0.005 < out < 0.13


def test_the_plain_likeness_finds_an_echo():
    e, r = noise(200_000, 11), np.zeros(200_000)
    for i in range(1, len(r)):
        r[i] = -0.05 * r[i - 1] + e[i]
    got = T.split(pd.Series(r), 60, 0, 0)
    assert got["next"] == pytest.approx(-0.05, abs=0.008)
    z = T.path(pd.Series(r), 60)["z"].dropna()
    assert got["next"] == pytest.approx(z.autocorr(1), abs=1e-4)


def test_a_large_miss_of_the_check_is_named(files):
    got = json.loads(json.dumps(files[1]))
    for s in got["sides"]:
        for r in s["rows"]:
            r["direct"] = r["persist"] + r["drift"] + 0.002
    calm = "\n".join(T.lines(got))
    assert "目安としてだけ見る" not in calm
    got["sides"][1]["rows"][7]["direct"] += 0.03                                               # フィリップの銀・250 日
    text = "\n".join(T.lines(got))
    assert "いちばん大きい所（銀・250 日）で 3.2%" in text and text.count("目安としてだけ見る") == 1


def test_what_cannot_be_solved_is_explained_only_when_it_appears(files):
    got = json.loads(json.dumps(files[1]))
    for s in got["sides"]:
        for r in s["rows"]:
            r["real"] = 0.01
    assert "求められない" not in "\n".join(T.lines(got))
    got["sides"][0]["rows"][0]["real"] = None
    text = "\n".join(T.lines(got))
    assert text.count("求められない: ") == 1 and "戻る向きに強すぎて" in text


def test_the_part_is_ready_for_the_script():
    part, = T.PARTS
    assert (part.number, part.item, part.compute, part.lines) == ("4", "AX-7", T.compute, T.lines)
