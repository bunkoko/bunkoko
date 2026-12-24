"""足す検証の報告の、ことばと表（docs/jquants_added.md 7 章）の試験。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import book as B
from cfdbot.added import checks as K
from cfdbot.added import funds as W
from cfdbot.added import judge as Q
from cfdbot.added import measure as X
from cfdbot.added import report as P
from cfdbot.added import study as T
from cfdbot.added.ready import VARIANTS
from tests import added_market as M

NEXT = "次の段は、これからの記録（紙の上の売買）だけ"


def ok(year: float = 0.03, t: float = 2.0) -> dict:
    return {"year": year, "t": t, "n": 180, "start": "2010-01"}


def got(number: int, verdict: str = Q.GOOD, more: dict | None = None, **common) -> X.Got:
    """通った番号の作り物。common ＝ 替える参考の列（wide・costly・index）の 1 年の平均。"""
    line = {X.COSTLY: ok(common.get("costly", 0.02)), X.INDEX: ok(common.get("index", 0.01)), X.BEFORE: ok(), X.AFTER: ok(), **{v: ok() for v in VARIANTS.values()}}
    line[VARIANTS["wide"]] = ok(common.get("wide", 0.02))
    if number in X.NO_INDEX:
        line[X.INDEX] = None
    if number in (29, 37):                                                            # 投資信託を持つ・待つ形には、引けの値段の版だけがある
        line |= {v: None for k, v in VARIANTS.items() if k != "close"}
    return X.Got(number, None, None, {"verdict": verdict, "year": 0.024, "t": 2.1}, common=line, more=more or {})


def said(g: X.Got, **kw) -> str:
    return " ".join(P.words(g, **kw))


def test_only_the_next_step_on_paper_is_offered_when_a_number_passes():
    text = said(got(16))
    assert text.startswith("お金は入れない。") and NEXT in text and "勧めない" not in text
    assert "1 年に +12,000 円" in text and "1 年に 0 円の見当" in text and "平日の夜" not in text       # 50 万円の 2.4%・値段だけで選ぶ形は 0 円
    wait = "全部の計算が済んで、まぐれと見分けられるか（1.3）を見た後に、利用者が決める"
    assert wait in text and wait not in said(got(16), best=0.03) and "登録するかは、利用者が決める" in said(got(16), best=0.03)
    assert said(got(17, Q.BAD)) == "閉じる。" and "何もしない" in said(got(17, Q.UNSURE)) and "試した数にも入れない" in said(got(16, Q.SHORT))


def test_the_rights_day_form_never_speaks_of_the_gifts_themselves():
    miss, hit = "この目印では見えなかった（優待の効き目が無い、とは読まない）。", "優待の効き目とは言わない（去年の権利の日に、大商いだった株、と読む）。"
    assert said(got(16, Q.BAD)) == f"閉じる。 {miss}" and said(got(16, Q.UNSURE)).endswith(miss) and miss not in said(got(16)) + said(got(16, Q.SHORT))
    assert hit in said(got(16)) and hit not in said(got(16, Q.BAD)) + said(got(16, Q.UNSURE)) + said(got(16, Q.SHORT)) + said(got(17))


@pytest.mark.parametrize(("number", "kw", "words"), [
    (16, {"wide": 0.0}, "±30% にそろえない版の平均が 0 以下"),
    (16, {"costly": -0.001}, "コストを往復 0.5% にした版の平均が 0 以下"),
    (5, {"costly": 0.0}, "コストを往復 3% にした版の平均が 0 以下"),
    (36, {}, "仕組みがもう無くて、続けられない"),
])
def test_the_next_step_is_not_advised_when_a_reference_says_so(number, kw, words):
    text = said(got(number, **kw))
    assert "次の段を勧めない: " in text and words in text and NEXT not in text


def test_a_pass_of_one_or_two_kinds_needs_the_joint_ruler_too():
    assert "次の段を勧めない: " + P.FEW in said(got(16), few=True, best=0.051)
    for kw in ({"few": True, "best": 0.05}, {"few": False, "best": 0.9}, {}):
        assert P.FEW not in said(got(16), **kw)


def test_the_buyout_form_needs_what_is_left_without_the_market():
    weak, strong = ({X.MARKET: {"year": 0.02, "t": t, "slope": 0.3}} for t in (1.64, 1.65))
    assert "株の市場が上がっただけかもしれない" in said(got(34, more=weak)) and "次の段を勧めない" in said(got(34, more=weak))
    assert "次の段を勧めない" not in said(got(34, more=strong))


def test_the_words_each_kind_of_number_must_carry():
    assert "ふつうの指数の投資信託のほうが良かった" in said(got(16, index=-0.0001)) and "投資信託のほうが" not in said(got(16, index=0.0001))
    assert "ふつうの指数の投資信託のほうが良かった" in said(got(17, Q.UNSURE, index=-0.0001)) and "投資信託のほうが" not in said(got(17, Q.UNSURE)) + said(got(17, Q.BAD, index=-0.0001))
    for n in (7, 8, 9, 27):
        assert "「外す条件」として" in said(got(n)) and "一覧に無い" in said(got(n)) or n == 27
    for n in (1, 2, 3, 4, 5, 6, 38):
        assert "証拠は 1 つ分" in said(got(n))
    for n in (10, 11, 12, 13, 14, 15, 31, 32, 34):
        assert "平日の夜に、毎日見る" in said(got(n, more={X.MARKET: {"year": 0.02, "t": 2.0, "slope": 0.0}}))
    for n in (16, 20, 36):
        assert "平日の夜" not in said(got(n)) and "証拠は 1 つ分" not in said(got(n))
    assert "証拠は 1 つ分" in said(got(20), joined=True)                                # 20 と 1 の重なりが 50% を超えたら、20 も、安い会社の仲間（1.8）
    assert "1,650 円" in said(got(1)) and "19,800 円" in said(got(10)) and "3,300 円" in said(got(30)) and "39,600 円" in said(got(27))


def test_the_forms_that_hold_a_fund_have_words_without_the_columns_they_lack():
    text = said(got(37))
    assert NEXT in text and "一覧に無い" in text and "平日の夜" not in text and "投資信託のほうが" not in text
    assert "コストを往復 0.5% にした版の平均が 0 以下" in said(got(29, costly=-0.001))


def test_the_bundle_is_never_a_form_to_hold():
    text = said(got(40))
    assert text.startswith("お金は入れない。 持つための形ではない") and NEXT not in text and "50 万円" not in text and "どれかは分からない" not in text
    assert "次の段を勧めない: ±30% にそろえない版の平均が 0 以下。" in said(got(40, wide=0.0)) and "勧めない" not in said(got(40), few=True, best=0.9)
    assert "まとめれば力があるかもしれないが、どれかは分からない。1 つを選んで進めない" in said(got(40), alone=True) and "どれかは" not in said(got(16), alone=True)
    assert "投資信託のほうが良かった" in said(got(40, index=-0.001)) and said(got(40, Q.BAD)) == "閉じる。"


def test_the_learning_form_must_beat_the_mixed_form():
    words, unknown = "機械に学ばせる意味は無かった", "JM-38 とくらべられなかったので、機械に学ばせる意味があったかは、言えない"
    assert words in said(got(39, more={X.MIXED: ok(0.0)})) and words not in said(got(39, more={X.MIXED: ok(0.001)}))
    for more in (None, {X.MIXED: None}):                                              # 相手が計算できなかった・重なる月が足りない
        assert unknown in said(got(39, more=more)) and words not in said(got(39, more=more))


# --------------------------------------------------------------------------- 報告の全部
JUDGED = {"verdict": Q.GOOD, "verdict_ref": Q.UNSURE, "year": 0.024, "first": 0.001, "second": 0.003, "t": 2.1, "t2": 1.7, "better": 0.97, "start": "2010-01",
          "split": "2017-07", "end": "2024-12", "n": 180}


def whole(number: int, net=(0.01,) * 24, judged: dict | None = None, **kw) -> X.Got:
    """報告に渡せる形の、計算の済んだ番号の作り物。net ＝ 2010-01 からの、月ごとの d。"""
    net = np.array(net)
    x = B.Result(pd.period_range("2010-01", periods=len(net), freq="M"), net, net * 0, np.zeros((2, len(net))), np.zeros((2, len(net))), np.nan, B._items([]), {B.NO_BUY: 7})
    g = got(number, **kw)
    g.result, g.judged = x, JUDGED | (judged or {})
    return g


def written(*those: X.Got, last: dict | None = None, before: dict | None = None, found: K.Found | None = None, held: dict | None = None) -> str:
    index = pd.bdate_range("2024-01-04", periods=30)
    r = M.ready_of(M.flat(index, ["10000", "10010"]), M.flat(index, ["10000", "10010"]))
    now = {g.number: {"trial": 117 + i} for i, g in enumerate(those)}
    return P.report(T.Go("2027-01-10", tuple(now), before=116), {g.number: g for g in those}, now, held or {}, found or K.Found(), r, "20270110-2100", before, last)


def all_done(kinds: int, p: float = 0.5, passed: list[int] | None = None) -> dict:
    """まとめ（study.summary）の作り物。kinds ＝ 通った種類の数・p ＝ まとめてくらべる物差しの割合。"""
    chance = {"real": 1, "mean": 0.7, "any": 0.45, "atleast": 0.45, "real_kinds": kinds, "any_kinds": 0.4, "three_kinds": 0.02, "real_eight": 0, "mean_eight": 0.15, "any_eight": 0.14}
    return {"numbers": [16], "passed": passed or [16], "chance": chance, "reading": Q.reading(kinds), "best": (16, 2.1, p)}


def test_the_verdict_row_has_each_half_in_its_place():
    row = {n: next(x for x in written(whole(16), whole(21)).splitlines() if x.startswith(f"| JM-{n}")) for n in (16, 21)}
    assert "+1.2%／+3.6%" in row[16] and "2.10／1.70" in row[16] and "97.0%" in row[16] and "（180か月。後半は 2017-07 から）" in row[16] and "（117 番目）" in row[16]
    assert "+0.1%／+0.3%" in row[21] and "（180回。" in row[21]                          # 21 は、1 回を 1 年と数える（12 倍しない）


def test_the_joint_ruler_is_used_only_when_one_or_two_kinds_passed():
    for kinds, on in ((0, False), (1, True), (2, True), (3, False)):                  # 0 ＝ 34 だけが通り、市場が上がっただけかもしれないとき
        assert (P.FEW in written(whole(16), last=all_done(kinds))) == on
    assert P.FEW not in written(whole(16), last=all_done(1, p=0.05)) and P.FEW not in written(whole(16))


def test_only_the_passes_of_an_earlier_run_get_the_words_of_the_last_run():
    before = {10: {"verdict": Q.GOOD, "trial": 117, "report": "前の報告"}, 12: {"verdict": Q.BAD, "trial": 118, "report": "前の報告"}}
    part = written(whole(16), last=all_done(1), before=before).split("### 1.4")[1].split("## 2.")[0].splitlines()
    ten, twelve = (next(x for x in part if x.startswith(f"- JM-{n} ")) for n in (10, 12))
    assert P.FEW in ten and "（117 番目）" in ten and P.FEW not in twelve and Q.BAD in twelve
    assert "### 1.4" not in written(whole(16), before=before)                         # まとめを出さない回には、前の回のことを書かない


def test_the_yearly_table_counts_the_years_that_gained():
    text = written(whole(16, net=[0.01] * 24 + [-0.02] * 12), whole(21, net=[0.01] * 24 + [-0.02] * 12))
    assert "- JM-16: 3 年のうち、プラス 2 年: 2010 +12.0%・2011 +12.0%・2012 -24.0%" in text
    assert "- JM-21: 4 回のうち、プラス 2 回（1 回は、12 月〜次の 11 月。書いてあるのは、その 1 月の年）: 2010 +11.0%・2011 +12.0%・2012 -21.0%・2013 -2.0%" in text


def test_the_numbers_that_will_never_be_computed_are_named():
    r = M.ready_of(*[M.flat(pd.bdate_range("2024-01-04", periods=30), ["10000", "10010"])] * 2)
    of = lambda **kw: P.report(T.Go("2027-01-10", (16,), before=116, **kw), {16: whole(16)}, {16: {"trial": 117}}, {}, K.Found(), r, "20270110-2100").split("### 1.2")[1].split("### 1.3")[0]
    assert "計算できないと決めた番号（理由は docs/jquants_added.md 11 章）: 5・31\n" in of(without=(5, 31)) and "- 無い" not in of(without=(5, 31)) and "- 無い" in of()


def test_the_ruler_of_the_quiet_days_is_shown_beside_the_forms_of_events():
    line = "「何も無い日」に、同じ数え方をした差は、今の 490 社で、5 日で −0.03%・20 日で −0.04%（ほぼ 0。docs/arxiv_calc.md 7.17）"
    event, monthly = whole(10), whole(22)
    event.big = {"n": 1200, "k": 12, "top": 0.4, "low": -0.3, "ruler": 0.05}
    text = written(event, monthly).split("### 2.1")[1].split("## 3.")[0].splitlines()
    assert [x.split(":")[0] for x in text if line in x] == ["- JM-10"]


def test_the_lines_of_the_check_and_the_reasons_not_to_compute_are_copied():
    found = K.Found()
    found.lines.append("- 点検の行の見本")
    found.stop((22,), "止める理由の見本")
    text = written(whole(16), found=found, held={22: ["止める理由の見本", "もう 1 つの理由"]})
    assert "- 点検の行の見本" in text.split("## 5.")[1] and "止める理由の見本" in text.split("## 5.")[1]
    assert "- JM-22 値動きの静かな株: 止める理由の見本／もう 1 つの理由" in text.split("### 1.2")[1].split("### 1.3")[0]
    assert f"- JM-16: {B.NO_BUY} 7" in text


def test_the_share_of_the_best_and_worst_items():
    size = {"n": 1200, "k": 12, "top": 0.4, "low": -0.3, "ruler": 0.05}
    market = {X.MARKET: {"year": 0.02, "t": 2.0, "slope": 0.3}}
    ten, last, none = (whole(n, more=m) for n, m in ((10, None), (34, market), (12, None)))
    ten.big, last.big, none.big = size, size, size | dict.fromkeys(("top", "low", "ruler"), np.nan)
    lines = written(ten, none, last).split("### 2.1")[1].split("## 3.")[0].splitlines()
    of = {n: next(x for x in lines if x.startswith(f"- JM-{n}: 上位 1%")) for n in (10, 12, 34)}
    assert "1,200 件のうち 12 件" in of[10] and "40.0%（かたよりの無い散らばり方なら 5.0%）" in of[10] and "下位 1%" not in of[10]
    assert "下位 1%: -30.0%" in of[34] and "（合計が 0 以下なので、出さない）" in of[12]
    assert "- JM-34: 市場の動きを除いた残り: +2.0%（2.00）。市場が 1 動いたときの動き 0.30" in lines


def test_the_forms_that_hold_a_fund_show_how_often_they_changed():
    g = whole(37)
    g.plan, g.result.turn = W.Switch("1321.T", np.zeros(0, dtype=bool), np.zeros(0, dtype=int), 0), np.repeat([1.0, 0.0], 12)
    text = written(g, whole(16))
    assert "- JM-37: 持つと待つを入れ替えた回数 12\n" in text and f"- JM-16: {B.NO_BUY} 7" in text
    row = {n: next(x for x in text.split("## 2.")[1].splitlines() if x.startswith(f"| JM-{n} |")).strip("|").split("|") for n in (16, 37)}
    assert row[37][-1].strip() == "–" and row[16][-1].strip() == "0" and sum(x.strip() == "–" for x in row[37]) == 6      # 1306 との差・4 つの版・±30% の数


def test_the_bundle_alone_among_the_passes_gets_its_own_words():
    bundle = whole(40, more={"束ねた番号": "1・2／10"})
    for passed, on in (([40], True), ([16, 40], False)):
        assert ("どれかは分からない" in written(whole(16), bundle, last=all_done(len(passed) - 1, passed=passed))) == on
    text = written(whole(16), bundle, last=all_done(0, passed=[40]))
    row = next(x for x in text.split("## 2.")[1].splitlines() if x.startswith("| JM-40 |")).strip("|").split("|")
    assert row[-1].strip() == "–" and "- JM-40: 束ねた番号: 1・2／10\n" in text and "JM-40" not in text.split("## 4.")[1]    # 売り買いの数は、中身の番号の所にある


def test_numbers_that_cannot_be_shown_become_a_dash():
    assert P.cell(None) == "–" and P.cell(ok(0.0123, 1.234)) == "+1.2%（1.23）" and P.pct(np.nan) == P.num(np.nan) == P.part(np.nan) == "–"
