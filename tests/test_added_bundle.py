"""JM-40（はじめから勧めていた 13 個を 1 本に束ねる。docs/jquants_added.md 2.5）の試験。作った数字だけを使う。"""

from __future__ import annotations

import runpy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import bundle as U
from cfdbot.added import measure as X
from cfdbot.added.judge import NAMES, SHORT
from cfdbot.wide.core import t_value

CHANCE = Path(__file__).resolve().parents[1] / "docs" / "team_20261224" / "chance.py"


def part(net, start: str = "2010-01", turn: float = 0.0, rand=None, **refs) -> dict[str, np.ndarray]:
    """計算の済んだ番号の、月ごとの数字の作り物（study.saved と同じ形）。net ＝ 月ごとの d（コストの後）。"""
    net = np.asarray(net, dtype=float)
    gross = net + 0.0005 * turn
    return {"months": pd.period_range(start, periods=len(net), freq="M").asi8, "gross": gross, "turn": np.full(len(net), turn), "net": net,
            "rand": np.zeros((3, len(net))) if rand is None else np.asarray(rand, dtype=float), **{f"ref_{k}": np.asarray(v, dtype=float) for k, v in refs.items()}}


def flat(x: float, months: int = 120, **kw) -> dict[str, np.ndarray]:
    return part(np.full(months, x), **kw)


EVERY = {n: flat(n / 1000) for n in U.MEMBERS}


def test_the_thirteen_and_their_groups_are_the_ones_written_in_the_rules():
    assert U.MEMBERS == (1, 2, 3, 4, 10, 13, 14, 16, 17, 20, 21, 38, 39)
    assert U.pieces(U.MEMBERS, False) == [(1, 2, 3, 4, 38, 39), (10, 13, 14), (16,), (17,), (20,), (21,)]
    assert U.pieces(U.MEMBERS, True) == [(1, 2, 3, 4, 20, 38, 39), (10, 13, 14), (16,), (17,), (21,)]                  # 20 と 1 の重なりが 50% を超えた
    assert U.pieces((5, 1, 13, 22, 38, 40), False) == [(1, 38), (13,)]                                                    # 13 個のほかは、入れない


def test_the_groups_are_averaged_first_and_then_weighted_equally():
    g = U.make(EVERY, joined=False)
    want = np.mean([np.mean([1, 2, 3, 4, 38, 39]), np.mean([10, 13, 14]), 16, 17, 20, 21]) / 1000
    assert g.number == 40 and np.allclose(g.net, want) and str(g.net.index[0]) == "2010-01" and len(g.net) == 120
    joined = U.make(EVERY, joined=True)
    assert np.allclose(joined.net, np.mean([np.mean([1, 2, 3, 4, 20, 38, 39]), np.mean([10, 13, 14]), 16, 17, 21]) / 1000)
    assert np.allclose(U.make(EVERY | {22: flat(9.0)}, joined=False).net, want)       # 13 個のほかは、束に入れない


def test_the_months_begin_when_everything_but_the_learning_form_is_there():
    parts = EVERY | {10: flat(0.01, 140, start="2008-05"), 16: flat(0.016, 117, start="2010-04"), 39: flat(0.039, 70, start="2014-03")}
    g = U.make(parts, joined=False)
    assert str(g.net.index[0]) == "2010-04" and str(g.net.index[-1]) == "2019-12"
    rest = [np.mean([10, 13, 14]), 16, 17, 20, 21]
    before, after = (np.mean([np.mean(those), *rest]) / 1000 for those in ([1, 2, 3, 4, 38], [1, 2, 3, 4, 38, 39]))
    assert np.allclose(g.net[:"2014-02"], before) and np.allclose(g.net["2014-03":], after) and len(g.net[:"2014-02"]) == 47
    alone = U.make({16: flat(0.016), 17: flat(0.017), 39: flat(0.039, 70, start="2014-03")}, joined=False)                # 安さの仲間が 39 だけなら、始まるまでは、まとまりごと抜く
    assert np.allclose(alone.net[:"2014-02"], 0.0165) and np.allclose(alone.net["2014-03":], 0.024)


def test_each_number_is_lined_up_by_its_own_months():
    when = lambda start, n: (np.arange(n) + pd.Period(start, "M").ordinal) / 1e5      # 数字を見れば、どの月の分かが分かる
    parts = {n: part(when(start, many), start=start) for n, start, many in ((16, "2008-08", 130), (17, "2009-01", 130), (20, "2010-04", 100))}
    g = U.make(parts, joined=False)
    assert (str(g.net.index[0]), str(g.net.index[-1])) == ("2010-04", "2018-07")      # いちばん遅く始まる番号の始めから、いちばん早く終わる番号の終わりまで
    assert np.allclose(g.net, when("2010-04", 100), rtol=0, atol=1e-9)                # 始まりも終わりも番号ごとにちがっても、同じ月どうしを平均する


def test_costs_and_random_picks_are_bundled_in_the_same_way():
    rng = np.random.default_rng(0)
    parts = {n: part(rng.normal(0, 0.01, 120), turn=n, rand=rng.normal(0, 0.01, (3, 120))) for n in U.MEMBERS}
    groups = U.pieces(U.MEMBERS, False)
    mean = lambda name: np.mean([np.mean([parts[n][name] for n in those], axis=0) for those in groups], axis=0)
    g = U.make(parts, joined=False)
    assert np.allclose(g.result.rand, mean("rand")) and np.allclose(g.result.gross, mean("gross")) and np.allclose(g.net, mean("net"))
    assert g.common[X.COSTLY] == pytest.approx(X.stat(40, pd.Series(mean("gross") - 0.0025 * mean("turn"), index=g.net.index)))
    assert g.judged == X.judged(40, g.result)


def test_the_common_references_are_bundled_from_the_same_reference_of_each_number():
    parts = {n: flat(n / 1000, **{k: np.full(120, n / 1000 + i) for i, k in enumerate(X.KEYS.values())}) for n in U.MEMBERS}
    parts[16]["ref_index"][:5] = np.nan                                               # 1306 の記録が始まる前の月は、数えない
    g = U.make(parts, joined=False)
    assert list(g.common) == [X.COSTLY, X.INDEX, X.BEFORE, X.AFTER, *X.VARIANTS.values()]
    base = g.net.iloc[0] * 12
    for i, label in enumerate(X.KEYS):
        assert g.common[label]["year"] == pytest.approx(base + 12 * i) and g.common[label]["n"] == (115 if label == X.INDEX else 120)
    del parts[16]["ref_paid"]                                                         # 1 つでも、その版の無い番号があれば、出さない
    assert U.make(parts, joined=False).common[X.VARIANTS["paid"]] is None


def test_the_months_around_the_change_of_the_closing_time_are_split():
    g = U.make({n: part(np.where(np.arange(200) < 178, 0.01, 0.03)) for n in U.MEMBERS}, joined=False)                    # 2010-01 から 178 か月目までが、2024-10 まで
    assert g.common[X.BEFORE]["year"] == pytest.approx(0.12) and g.common[X.AFTER]["year"] == pytest.approx(0.36) and g.common[X.AFTER]["start"] == "2024-11"


def test_what_could_not_be_computed_is_left_out_and_two_groups_are_needed():
    g = U.make({n: EVERY[n] for n in (2, 13, 38)}, joined=False)
    assert np.allclose(g.net, np.mean([20, 13]) / 1000)
    assert "2・38" in g.more[U.INSIDE] and "入れなかった番号: 1・3・4・10・14・16・17・20・21・39" in g.more[U.INSIDE]
    assert "入れなかった番号: 無い" in U.make(EVERY, joined=False).more[U.INSIDE]
    assert U.make({n: EVERY[n] for n in (1, 2, 3, 4, 38, 39)}, joined=False) is None and U.make({}, joined=False) is None


def test_a_bundle_with_too_few_months_shows_no_other_number():
    g = U.make({n: flat(n / 1000, 59) for n in U.MEMBERS}, joined=False)
    assert g.judged["verdict"] == SHORT and g.judged["n"] == 59 and not (g.common or g.more or g.lines)


def test_the_reference_over_every_number_is_scaled_by_the_expected_swing():
    chosen = runpy.run_path(str(CHANCE))["CHOSEN"]
    assert U.SWING == {n: v[4] for n, v in chosen.items() if n != 40} and set(U.SWING) == set(NAMES) - {40}
    rng = np.random.default_rng(1)
    parts = {n: part(rng.normal(0.001, 0.01 * U.SWING[n], 120)) for n in U.MEMBERS} | {31: part(rng.normal(0, 0.13, 60), start="2015-01"), 5: part(rng.normal(0, 0.1, 140), start="2008-05")}
    rows = pd.concat([pd.Series(x["net"], index=pd.PeriodIndex.from_ordinals(x["months"], freq="M")) / U.SWING[n] for n, x in parts.items()], axis=1)
    g = U.make(parts, joined=False)
    want = t_value(rows.reindex(g.net.index).mean(axis=1).to_numpy())                 # その月に数字のある番号だけの平均。期間は、JM-40 と同じ
    assert g.more[U.WHOLE] == f"15 個・t 値 {want:.2f}（120 か月）"
