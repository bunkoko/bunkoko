"""組・枠・コスト・でたらめな選び直し（docs/jquants_added.md 1.2・1.6・1.7）の試験。値動きは、手で数えられる小さな表だけ。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import book as B
from cfdbot.added import prices as P

INDEX = pd.bdate_range("2020-01-01", "2020-12-31")
NAMES = list("abcdef")


def row(day: str) -> int:
    return int(INDEX.searchsorted(pd.Timestamp(day)))


def world(moves: dict[tuple[str, str], float] | None = None, gone: dict[str, tuple[str, str]] | None = None, names=NAMES, **kw) -> P.Prices:
    """moves ＝ (会社, 日) → その日の昼の値動き。gone ＝ 会社 → 値段の無い間（始まり, 終わり）。"""
    day = pd.DataFrame(0.0, index=INDEX, columns=list(names))
    for (c, when), r in (moves or {}).items():
        day.loc[when, c] = r
    close = 100 * (1 + day).cumprod()
    open_ = close / (1 + day)
    for c, (a, b) in (gone or {}).items():
        close.loc[a:b, c] = np.nan
        open_.loc[a:b, c] = np.nan
    return P.build(open_, close, raw=close, **kw)


def group(b: str, e: str | None, pick: str, pool: str = "abcdef", slot: int = 0, draw: str | None = None, names=NAMES, **kw) -> B.Group:
    cols = np.array([names.index(c) for c in pool])
    on = lambda text: np.array([c in text for c in pool])
    return B.Group(b=row(b), e=len(INDEX) if e is None else row(e), pool=cols, pick=on(pick), draw=None if draw is None else on(draw), slot=slot, **kw)


ONE, EVENT = B.Form(slots=1), B.Form(slots=0)


# --------------------------------------------------------------------------- 1 つの組
def test_the_sum_of_one_group_is_the_difference_at_the_end_minus_the_trades():
    p = world({("a", "2020-03-03"): 0.10, ("a", "2020-04-10"): 0.20, ("b", "2020-04-15"): -0.10})
    r = B.run(p, [group("2020-03-02", "2020-05-01", "a", "abc")], ONE)
    va, vb = 1.1 * 1.2, 0.9
    assert r.gross.sum() == pytest.approx(va - (va + vb + 1) / 3)
    assert r.turn.sum() == pytest.approx(1 + va)                                   # 買いの 1 と、売りの値打ち
    assert r.net(0.0005).sum() == pytest.approx(r.gross.sum() - 0.0005 * (1 + va))


def test_each_month_gets_the_moves_of_its_own_days():
    p = world({("a", "2020-03-31"): 0.10, ("a", "2020-04-01"): 0.20})
    r = B.run(p, [group("2020-03-02", "2020-05-01", "a", "ab")], ONE)
    assert [str(m) for m in r.months[:3]] == ["2020-03", "2020-04", "2020-05"]
    assert r.gross[:3] == pytest.approx([0.05, 0.11, 0.0])                          # 3 月 = 0.1 の半分、4 月 = 1.1 × 0.2 の半分
    assert r.turn[:3] == pytest.approx([1.0, 0.0, 1.32])                           # 売るのは 5 月 1 日の朝
    assert len(r.months) == 10 and (r.gross[2:] == 0).all()                        # 組の無い月は 0 の月として残す


def test_shares_are_not_evened_out_while_they_are_held():
    p = world({("a", "2020-03-03"): 0.25, ("a", "2020-03-04"): 0.25})
    r = B.run(p, [group("2020-03-02", "2020-05-01", "ab", "abcd")], ONE)
    assert r.gross.sum() == pytest.approx((1.25 ** 2 + 1) / 2 - (1.25 ** 2 + 3) / 4)


# --------------------------------------------------------------------------- 続けて持つ
def test_only_the_difference_is_traded_for_a_company_that_stays():
    p = world({("a", "2020-03-03"): 0.10, ("b", "2020-03-04"): -0.10})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "ab"), group("2020-04-01", "2020-05-01", "acd")], ONE)
    april = abs(1 / 3 - 1.1 / 2) + 0.9 / 2 + 2 / 3
    assert r.turn[:3] == pytest.approx([1.0, april, 1.0])


def test_groups_that_do_not_touch_are_sold_and_bought_in_full():
    p = world()
    r = B.run(p, [group("2020-03-02", "2020-04-01", "ab"), group("2020-05-01", "2020-06-01", "ab")], ONE)
    assert r.turn[:4] == pytest.approx([1, 1, 1, 1])
    other = B.run(p, [group("2020-03-02", "2020-04-01", "ab"), group("2020-04-01", "2020-05-01", "ab", slot=1)], B.Form(slots=2))
    assert other.turn[:3] == pytest.approx([0.5, 1.0, 0.5])                         # 別の枠どうしは、つながない


def test_a_company_that_stays_keeps_its_place_without_a_price_on_the_day_of_the_change():
    p = world({("a", "2020-04-06"): -0.30}, gone={"a": ("2020-03-30", "2020-04-03")})
    two = [group("2020-03-02", "2020-04-01", "a", "ab"), group("2020-04-01", "2020-05-01", "a", "ab")]
    r = B.run(p, two, ONE)
    assert r.gross[:2] == pytest.approx([0, -0.30 + 0.15])                         # 悪い知らせの後の値下がりが、消えない（くらべる側でも持ち続ける）
    fresh = B.run(p, two[1:], ONE)
    assert fresh.gross.sum() == 0 and fresh.counts["買えなかった（選んだ側）"] == 1        # 新しく買う会社なら、買えない


def test_a_company_that_never_trades_again_is_not_carried_into_the_next_group():
    p = world({("b", "2020-04-06"): 0.20}, gone={"a": ("2020-03-30", "2020-12-31")})
    two = [group("2020-03-02", "2020-04-01", "ab", "abcd"), group("2020-04-01", "2020-05-01", "ab", "abcd")]
    r = B.run(p, two, ONE)
    assert r.gross[1] == pytest.approx(0.20 - 0.20 / 3)                            # b だけの組と、b・c・d のくらべる組
    assert r.counts["もう値段が付かず、続けて持つ会社に数えなかった"] == 1 and r.counts["買えなかった（選んだ側）"] == 0


def test_a_code_used_again_by_another_company_is_not_followed():
    p = world({("a", "2020-08-10"): 0.30, ("a", "2020-03-05"): -0.10}, gone={"a": ("2020-03-10", "2020-07-31")})    # 60 営業日より長い空き
    r = B.run(p, [group("2020-03-02", "2020-12-01", "a", "ab")], ONE)
    assert r.gross.sum() == pytest.approx(-0.10 / 2) and r.gross[1:] == pytest.approx(np.zeros(len(r.months) - 1))


def test_selling_days_stuck_at_the_lower_limit_are_counted():
    close = pd.DataFrame(100.0, index=INDEX, columns=NAMES)
    close.loc["2020-04-01":, "a"], close.loc["2020-04-02":, "a"] = 80.0, 70.0        # 4/1 は 1 日じゅう下限。4/2 にふつうに付いた
    flag = pd.DataFrame(0.0, index=INDEX, columns=NAMES)
    flag.loc["2020-04-01", "a"] = 1.0
    r = B.run(P.build(close, close, raw=close, raw_open=close, high=close, low=close, down=flag), [group("2020-03-02", "2020-04-01", "ab", "abcd")], ONE)
    assert r.counts["売る日に、値幅の下限に張り付いていた"] == 1 and r.counts["売る日に値段が無かった"] == 0
    assert r.gross[0] == pytest.approx(0.7 / 2 + 0.5 - 0.7 / 4 - 0.75)


# --------------------------------------------------------------------------- 買えない・売れない・データの終わり
def test_companies_that_cannot_be_bought_leave_every_side():
    p = world({("b", "2020-03-03"): 0.10, ("d", "2020-03-03"): 0.30}, gone={"a": ("2020-03-02", "2020-03-02"), "d": ("2020-03-02", "2020-03-02")})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "ab", "abcd")], ONE)
    assert r.gross.sum() == pytest.approx(0.10 - 0.10 / 2)                         # 残った b だけ。くらべる側も b と c だけ
    assert r.counts["買えなかった（選んだ側）"] == 1 and r.counts["買えなかった（くらべる側）"] == 2


@pytest.mark.parametrize("slots", [1, 0])
def test_companies_that_left_before_the_selling_day_are_counted_apart(slots):
    p = world({}, gone={"a": ("2020-03-20", "2099-12-31"), "b": ("2020-04-01", "2020-04-02")})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "abc", "abcd")], B.Form(slots))
    assert r.counts["売る日に値段が無かった"] == 2 and r.counts["そのうち、上場をやめた会社"] == 1


def test_a_company_without_a_price_on_the_selling_day_is_sold_at_the_next_one():
    p = world({("a", "2020-04-03"): -0.20}, gone={"a": ("2020-04-01", "2020-04-02")})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "a", "ab")], ONE)
    assert r.gross[0] == pytest.approx(0)                                           # 4/3 の朝いちばん（下がる前）の値段で売れた
    close = pd.DataFrame(100.0, index=INDEX, columns=NAMES)
    close.loc["2020-04-03":, "a"] = 80.0                                             # 値段の無い間に下がった
    close.loc["2020-04-01":"2020-04-02", "a"] = np.nan
    r = B.run(P.build(close, close, raw=close), [group("2020-03-02", "2020-04-01", "a", "ab")], ONE)
    assert r.gross[0] == pytest.approx(-0.20 + 0.10) and r.counts["売る日に値段が無かった"] == 1 and r.counts["そのうち、上場をやめた会社"] == 0
    assert r.turn[:2] == pytest.approx([1.0, 0.8])


def test_a_group_still_open_at_the_end_of_the_data_pays_no_selling_cost():
    p = world({("a", "2020-12-31"): 0.10})
    r = B.run(p, [group("2020-11-02", None, "a", "ab")], ONE)
    assert r.turn.sum() == 1 and r.gross.sum() == pytest.approx(0.05)               # 最後の日は、昼の分だけ


def test_the_row_where_each_item_was_really_sold_is_kept():
    gone = {"b": ("2020-04-01", "2020-04-02"), "c": ("2020-03-10", "2020-07-31"), "d": ("2020-03-02", "2020-03-02")}      # c は、60 営業日より長い空き・d は買えない
    p, ends = world(gone=gone), lambda items: dict(zip((NAMES[c] for c in items["company"]), items["until"], strict=True))
    r = B.run(p, [group("2020-03-02", "2020-04-01", "abcd"), group("2020-04-01", None, "a")], ONE)
    first, last = (r.items[r.items["b"] == b] for b in (row("2020-03-02"), row("2020-04-01")))
    limit = row("2020-04-01") + 60                                                   # c は、売る日から 60 営業日、値段が付かなかった
    assert ends(first) == {"a": row("2020-04-01"), "b": row("2020-04-03"), "c": limit} and ends(last) == {"a": len(INDEX)}
    late = B.run(p, [group("2020-03-02", "2020-12-01", "ac")], ONE).items
    assert ends(late) == {"a": row("2020-12-01"), "c": row("2020-08-03")}             # 同じコードを別の会社が使い始めたら、そこまで
    one = group("2020-03-02", None, "abcd", exits=np.array([row("2020-03-16"), row("2020-04-01"), len(INDEX), row("2020-04-01"), 0, 0]))
    assert ends(B.run(p, [one], EVENT).items) == {"a": row("2020-03-16"), "b": row("2020-04-03"), "c": row("2020-08-03")}


# --------------------------------------------------------------------------- 枠
def test_missing_slots_at_the_start_are_left_out_of_the_division():
    p = world({("a", "2020-03-10"): 0.10, ("a", "2020-04-10"): 0.10, ("a", "2020-05-11"): 0.10, ("a", "2020-06-10"): 0.10})
    three = [group("2020-03-02", "2020-06-01", "a", "ab", slot=0), group("2020-04-01", "2020-07-01", "a", "ab", slot=1),
             group("2020-05-01", "2020-08-03", "a", "ab", slot=2)]
    v = [0.10, 1.1 * 0.10, 1.21 * 0.10]                                             # 3 月に始めた組の、月ごとの増え方
    r = B.run(p, three, B.Form(slots=3, ramp=True))
    assert r.gross[:3] == pytest.approx([v[0] / 2, (v[1] + v[0]) / 2 / 2, (v[2] + v[1] + v[0]) / 3 / 2])
    assert r.gross[3] == pytest.approx((1.21 * 0.10 + 1.1 * 0.10) / 3 / 2)           # 1 つ目の組が終わっても、枠の数（3）で割ったまま
    assert r.turn[:3] == pytest.approx([1, 1 / 2, 1 / 3])
    plain = B.run(p, three, B.Form(slots=3))
    assert plain.gross[:3] == pytest.approx([v[0] / 6, (v[1] + v[0]) / 6, (v[2] + v[1] + v[0]) / 6]) and plain.turn[0] == pytest.approx(1 / 3)


# --------------------------------------------------------------------------- 発表のたびに買う（1 件に同じ額）
def test_every_item_gets_the_same_money_and_the_unit_is_the_mean_number_held():
    p = world({("a", "2020-03-03"): 0.10, ("b", "2020-04-03"): -0.10, ("c", "2020-04-03"): 0.20})
    many = [group("2020-03-02", "2020-04-01", "a", "abcd"), group("2020-04-01", "2020-05-01", "bc", "abcd")]
    r = B.run(p, many, EVENT)
    days = len(INDEX) - row("2020-03-02")
    held = (row("2020-04-01") - row("2020-03-02")) + 2 * (row("2020-05-01") - row("2020-04-01"))
    u = days / held
    assert r.unit == pytest.approx(u)
    assert r.gross[:2] == pytest.approx([u * (0.10 - 0.025), u * ((-0.10 - 0.025) + (0.20 - 0.025))])
    assert r.turn[:3] == pytest.approx([u * 1, u * (1.10 + 2), u * (0.9 + 1.2)])
    assert sorted(r.items["excess"]) == pytest.approx(sorted([0.075, -0.125, 0.175]))


def test_the_same_company_can_be_held_twice():
    p = world({("a", "2020-04-10"): 0.10})
    r = B.run(p, [group("2020-03-02", "2020-05-01", "a", "ab"), group("2020-04-01", "2020-06-01", "a", "ab")], EVENT)
    assert r.gross.sum() == pytest.approx(r.unit * 2 * 0.05)


def test_an_item_that_cannot_be_bought_is_dropped_and_not_replaced():
    p = world({("a", "2020-03-10"): 0.10, ("b", "2020-03-10"): 0.10}, gone={"b": ("2020-03-02", "2020-03-03")})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "ab", "abcd")], EVENT)
    assert len(r.items) == 1 and r.gross.sum() == pytest.approx(r.unit * (0.10 - 0.10 / 3))


def test_companies_with_their_own_selling_day_are_compared_until_that_day():
    p = world({("a", "2020-03-10"): 0.10, ("b", "2020-03-20"): 0.20, ("c", "2020-03-20"): 0.10})
    exits = np.array([row("2020-03-16"), row("2020-04-01"), row("2020-03-25"), len(INDEX)])
    r = B.run(p, [group("2020-03-02", None, "ab", "abcd", exits=exits)], EVENT)
    first, second = 0.10 - 0.10 / 4, 0.20 - (0.10 + 0.20 + 0.10) / 4                # a は 3/16 まで、b は 4/1 まで
    assert r.items["excess"].tolist() == pytest.approx([first, second]) and r.gross.sum() == pytest.approx(r.unit * (first + second))


def test_against_cash_the_items_count_as_they_are():
    p = world({("a", "2020-03-10"): 0.10, ("b", "2020-03-10"): 0.30})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "a", "ab")], B.Form(slots=0, cash=True))
    assert r.gross.sum() == pytest.approx(r.unit * 0.10)


# --------------------------------------------------------------------------- 月のそろえ方
def test_a_first_month_of_a_few_days_joins_the_next_with_its_cost():
    p = world({("a", "2020-03-25"): 0.10, ("a", "2020-04-10"): 0.10})
    r = B.run(p, [group("2020-03-24", "2020-06-01", "a", "ab")], ONE)                # 3 月は 6 営業日だけ
    assert str(r.months[0]) == "2020-04" and r.gross[0] == pytest.approx((1.21 - 1) / 2) and r.turn[0] == 1
    full = B.run(p, [group("2020-03-18", "2020-06-01", "a", "ab")], ONE)             # 10 営業日あれば、そのまま
    assert str(full.months[0]) == "2020-03" and full.gross[0] == pytest.approx(0.05)


def test_a_last_month_of_a_few_days_joins_the_one_before():
    short = P.build(*(x.iloc[:row("2020-12-11")] for x in _flat({("a", "2020-12-03"): 0.10})), raw=_flat({})[0].iloc[:row("2020-12-11")])
    r = B.run(short, [B.Group(b=row("2020-11-02"), e=row("2020-12-11"), pool=np.array([0, 1]), pick=np.array([True, False]))], ONE)
    assert [str(m) for m in r.months] == ["2020-11"] and r.gross[0] == pytest.approx(0.05)


def _flat(moves):
    day = pd.DataFrame(0.0, index=INDEX, columns=NAMES)
    for (c, when), r in moves.items():
        day.loc[when, c] = r
    close = 100 * (1 + day).cumprod()
    return close / (1 + day), close


def test_the_count_can_stop_at_a_given_month_with_the_last_cost_inside():
    p = world({("a", "2020-03-10"): 0.10})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "a", "ab")], B.Form(slots=0, last=pd.Period("2020-03", "M")))
    assert [str(m) for m in r.months] == ["2020-03"] and r.turn[0] == pytest.approx(r.unit * 2.1) and r.unit == 1


def test_the_count_can_start_before_the_first_group():
    p = world({("a", "2020-05-11"): 0.10})
    one = [group("2020-05-01", "2020-06-01", "a", "ab")]
    r = B.run(p, one, B.Form(slots=0, first=pd.Period("2020-03", "M"), last=pd.Period("2020-06", "M")))
    assert [str(m) for m in r.months] == ["2020-03", "2020-04", "2020-05", "2020-06"] and r.gross[:2].tolist() == [0, 0]
    assert r.unit == pytest.approx((row("2020-07-01") - row("2020-03-02")) / (row("2020-06-01") - row("2020-05-01")))       # 1 件ぶんの平均も、この間で
    assert str(B.run(p, one, B.Form(slots=0, first=pd.Period("2019-08", "M"))).months[0]) == "2020-01"                       # データの始まりより前は、数えない
    assert str(B.run(p, one, B.Form(slots=0, first=pd.Period("2020-06", "M"))).months[0]) == "2020-05"                       # 組のある月は、必ず入る


# --------------------------------------------------------------------------- 1306 とくらべる
def test_the_pool_can_be_replaced_by_an_index_fund():
    p = world({("a", "2020-03-10"): 0.10, ("b", "2020-03-10"): 0.30})
    fund = np.where(np.arange(len(INDEX) + 1) > row("2020-03-10"), 1.05, 1.0)
    r = B.run(p, [group("2020-03-02", "2020-04-01", "a", "ab")], ONE, bench=fund)
    assert r.gross.sum() == pytest.approx(0.10 - 0.05)


# --------------------------------------------------------------------------- でたらめに選ぶ
BIG = [f"{i:03d}" for i in range(60)]


def test_random_picks_have_the_same_number_and_keep_as_many_as_the_real_ones():
    rng = np.random.default_rng(0)
    pool = np.arange(60) < 50                                                       # 今回の仲間は 50 社
    before = np.zeros((200, 60), dtype=bool)
    for r in range(200):
        before[r, rng.choice(60, 20, replace=False)] = True
    got = B.draw(rng, 200, pool, number=20, kept=12, before=before)
    assert (got.sum(1) == 20).all() and not got[:, ~pool].any()
    here = (before & pool).sum(1)
    assert ((got & before).sum(1) == np.minimum(12, here)).all()
    few = np.zeros((200, 60), dtype=bool)
    few[:, :5] = True
    assert ((B.draw(rng, 200, pool, 20, 12, few) & few).sum(1) == 5).all()           # 足りなければ、いる分だけ残す
    most = np.zeros((200, 60), dtype=bool)
    most[:, :45] = True
    assert (B.draw(rng, 200, pool, 40, 10, most).sum(1) == 40).all()                 # 前にいなかった仲間が足りない分は、前の組から
    free = B.draw(rng, 4000, pool, 20, 0, None)
    assert free[:, :50].mean(0) == pytest.approx(np.full(50, 0.4), abs=0.04)


def test_random_picks_avoid_the_last_random_group_when_the_real_one_kept_nobody():
    rng, all33, last = np.random.default_rng(0), np.ones(33, dtype=bool), np.zeros((300, 33), dtype=bool)
    last[:, :7] = True
    assert not (B.draw(rng, 300, all33, 7, 0, last) & last).any()
    last[:, :30] = True
    assert ((B.draw(rng, 300, all33, 7, 0, last) & last).sum(1) == 4).all()          # 前にいなかった仲間が 3 つしか無ければ、足りない 4 つだけ、前の組から
    moves = {(c, d): x for c, x in zip(BIG[:24], rng.normal(0, 0.03, 24), strict=True) for d in ("2020-03-10", "2020-04-10")}
    pool = np.arange(24)
    two = [B.Group(b=row("2020-03-02"), e=row("2020-04-01"), pool=pool, pick=pool < 12), B.Group(b=row("2020-04-01"), e=row("2020-05-01"), pool=pool, pick=pool >= 12)]
    r = B.run(world(moves, names=BIG), two, B.Form(slots=1, keep=True), seed=1).rand
    assert np.allclose(r[:, 0] + r[:, 1], 0) and r[:, 0].std() > 0                   # 本物が 12 社を全部入れ替えたので、でたらめな版も、残りの 12 社に替わる


def test_random_groups_are_counted_the_same_way_as_the_real_one():
    rng = np.random.default_rng(5)
    moves = {(c, d): rng.normal(0, 0.03) for c in BIG for d in ("2020-03-10", "2020-04-10", "2020-05-11")}
    p = world(moves, names=BIG)
    everyone = [B.Group(b=row(b), e=row(e), pool=np.arange(60), pick=np.ones(60, dtype=bool)) for b, e in (("2020-03-02", "2020-04-01"), ("2020-04-01", "2020-05-01"))]
    r = B.run(p, everyone, B.Form(slots=1, keep=True), seed=1)
    assert r.rand.shape == (B.DRAWS, len(r.months)) and np.abs(r.rand - r.gross).max() < 1e-12
    some = [B.Group(b=g.b, e=g.e, pool=g.pool, pick=np.arange(60) < 12) for g in everyone]
    a, b = (B.run(p, some, B.Form(slots=1, keep=True), seed=1) for _ in range(2))
    assert (a.rand == b.rand).all() and a.rand.std() > 0
    total = p.grow[row("2020-04-01")] - 1
    assert a.rand[:, 0].std() == pytest.approx(total.std(ddof=1) * np.sqrt((1 / 12) * (1 - 12 / 60)), rel=0.2)


@pytest.mark.parametrize("form", [B.Form(slots=1, keep=True), B.Form(slots=3, keep=True), B.Form(slots=1), B.Form(slots=3)])
def test_random_groups_keep_companies_from_the_last_time_only_where_the_rules_say_so(form):
    rng = np.random.default_rng(5)
    size = rng.normal(0, 0.03, 60)                                                  # 毎月、同じ会社が同じだけ動く
    p = world({(c, d): size[i] for i, c in enumerate(BIG) for d in ("2020-03-10", "2020-04-10", "2020-05-11")}, names=BIG)
    ends = ("2020-04-01", "2020-05-01", "2020-06-01")
    pick = np.arange(60) < 12                                                       # 本物は、同じ 12 社のまま
    same = [B.Group(b=row(b), e=row(e), pool=np.arange(60), pick=pick, slot=k % form.slots) for k, (b, e) in enumerate(zip(("2020-03-02", *ends), ends, strict=False))]
    r = B.run(p, same, form, seed=1).rand
    assert np.allclose(r[:, 0], r[:, 1]) == form.keep and np.allclose(r[:, 1], r[:, 2]) == form.keep
    skip = B.run(p, [same[0], same[2]], form, seed=1).rand                          # 先月の組が無ければ、残さない
    assert not np.allclose(skip[:, 0], skip[:, 2])


def test_random_industries_are_kept_too():
    kind = np.arange(60) // 5
    size = np.random.default_rng(5).normal(0, 0.03, 60)
    p = world({(c, d): size[i] for i, c in enumerate(BIG) for d in ("2020-03-10", "2020-04-10")}, names=BIG)
    two = [B.Group(b=row(b), e=row(e), pool=np.arange(60), pick=kind < 3, kind=kind, slot=k) for k, (b, e) in
           enumerate((("2020-03-02", "2020-06-01"), ("2020-04-01", "2020-07-01")))]
    r = B.run(p, two, B.Form(slots=3, keep=True), seed=1).rand
    first = B.run(p, two[:1], B.Form(slots=3), seed=1).rand
    assert np.allclose(r[:, 1] - first[:, 1], r[:, 0]) and r[:, 0].std() > 0         # 4 月に始めた組も、3 月と同じ業種


def test_random_items_come_from_the_companies_with_the_same_kind_of_news():
    p = world({("a", "2020-03-10"): 0.10, ("b", "2020-03-10"): -0.10, ("c", "2020-03-10"): 0.30})
    r = B.run(p, [group("2020-03-02", "2020-04-01", "a", "abcdef", draw="ab")], EVENT, seed=3)
    pool = 0.30 / 6
    assert set(np.round(r.rand[:, 0] / r.unit, 9)) == {round(0.10 - pool, 9), round(-0.10 - pool, 9)}
    only = B.run(p, [group("2020-03-02", "2020-04-01", "a", "abcdef", draw="a")], EVENT, seed=3)
    assert np.allclose(only.rand[:, 0], only.gross[0])                              # 母集団が選ぶ数より多くなければ、全部


def test_random_items_are_sold_on_their_own_days():
    p = world({("a", "2020-03-10"): 0.10, ("b", "2020-03-20"): 0.20})
    exits = np.array([row("2020-03-16"), row("2020-04-01"), len(INDEX), len(INDEX)])
    r = B.run(p, [group("2020-03-02", None, "a", "abcd", draw="ab", exits=exits)], EVENT, seed=3)
    assert set(np.round(r.rand.sum(1) / r.unit, 9)) == {round(0.10 - 0.025, 9), round(0.20 - 0.075, 9)}


def test_whole_industries_are_drawn_when_the_real_pick_is_an_industry():
    p = world({("a", "2020-03-10"): 0.10, ("c", "2020-03-10"): 0.20, ("e", "2020-03-10"): 0.30})
    kind = np.array([0, 0, 1, 1, 2, 2])
    r = B.run(p, [group("2020-03-02", "2020-04-01", "ab", kind=kind)], ONE, seed=3)
    pool = 0.60 / 6
    assert set(np.round(r.rand[:, 0], 9)) == {round(x / 2 - pool, 9) for x in (0.10, 0.20, 0.30)}


def test_random_months_can_flip_their_signs_against_cash():
    p = world({("a", "2020-03-10"): 0.10, ("a", "2020-04-10"): 0.10})
    r = B.run(p, [group("2020-03-02", "2020-05-01", "a", "ab")], B.Form(slots=0, cash=True), seed=3)
    assert set(np.unique(np.round(np.abs(r.rand[:, 0]), 9))) == {round(abs(r.gross[0]), 9)} and abs(np.sign(r.rand[:, 0]).mean()) < 0.2


# --------------------------------------------------------------------------- 投資信託か、現金か（29・37）
def test_holding_a_fund_only_part_of_the_time():
    fund = np.cumprod(np.r_[1.0, np.where(np.arange(len(INDEX)) % 2 == 0, 1.01, 0.995)])
    hold = np.ones(len(INDEX), dtype=bool)
    a, b = row("2020-04-01"), row("2020-04-08")
    hold[a:b] = False
    r = B.timing(INDEX, fund, hold, first=row("2020-03-02"))
    move = fund[1:] / fund[:-1] - 1
    assert r.gross[:3] == pytest.approx([0, -move[a:b].sum(), 0]) and r.turn[:3] == pytest.approx([0, 2, 0])


def test_the_random_timing_moves_the_whole_sequence_by_weeks():
    rng = np.random.default_rng(2)
    fund = np.cumprod(np.r_[1.0, 1 + rng.normal(0, 0.01, len(INDEX))])
    weeks = np.arange(row("2020-03-02"), len(INDEX), 5)
    on = rng.random(len(weeks)) < 0.5
    hold = np.zeros(len(INDEX), dtype=bool)
    for k, w in enumerate(weeks):
        hold[w:w + 5] = on[k]
    r = B.timing(INDEX, fund, hold, first=row("2020-03-02"), changes=weeks, seed=4)
    assert r.rand.shape == (B.DRAWS, len(r.months)) and r.rand.sum(1).std() > 0
    move = fund[1:] / fund[:-1] - 1
    shifted = set()
    for k in range(1, len(weeks)):
        h = np.zeros(len(INDEX), dtype=bool)
        for i, w in enumerate(weeks):
            h[w:w + 5] = np.roll(on, k)[i]
        shifted.add(round(-move[row("2020-03-02"):][~h[row("2020-03-02"):]].sum(), 9))
    assert set(np.round(r.rand.sum(1), 9)) <= shifted


# --------------------------------------------------------------------------- 決まりの文を、そのまま 1 日ずつなぞった、別の数え方とくらべる
def _walk(o, c, down, b, e, j, fresh, stays):
    """会社 j を b の朝に買って（持って）e の朝まで持った、日ごとの値打ち（b の朝 ＝ 1）。買えなければ None。"""
    n = len(o)
    ahead = [t for t in range(b, min(b + 61, n)) if np.isfinite(o[t, j]) or np.isfinite(c[t, j])]
    if (fresh and not np.isfinite(o[b, j])) or not ahead:
        return None
    old = [x for t in range(max(b - 61, 0), b) for x in (o[t, j], c[t, j]) if np.isfinite(x)]
    price, v, out = o[b, j] if np.isfinite(o[b, j]) else old[-1], 1.0, [1.0]
    step = lambda v, price, x: (v * (1 + np.clip(x / price - 1, -0.3, 0.3)), x) if np.isfinite(x) else (v, price)
    for t in range(b, e):
        v, price = step(v, price, c[t, j])
        if t + 1 < e or (t + 1 == e and e < n and stays):
            v, price = step(v, price, o[t + 1, j])
        elif t + 1 == e and e < n:                                                  # 売る朝: 次に、ふつうに付いた始値まで
            for u in range(e, min(e + 61, n)):
                v, price = step(v, price, o[u, j])
                if np.isfinite(o[u, j]) and not down[u, j]:
                    break
                if u + 1 < min(e + 61, n):
                    v, price = step(v, price, c[u, j])
                elif u + 1 == n:
                    v, price = step(v, price, c[u, j])
        out.append(v)
    return np.array(out)


@pytest.mark.parametrize("seed", range(6))
def test_a_slow_literal_count_gives_the_same_months(seed):
    rng = np.random.default_rng(seed)
    n, m = 150, 9
    index = INDEX[:n]
    moves = rng.normal(0, 0.06, (2 * n, m))
    path = 100 * np.exp(np.cumsum(moves, axis=0))
    o, c = path[0::2].copy(), path[1::2].copy()
    down = rng.random((n, m)) < 0.04                                                # 1 日じゅう、下限に張り付いた日
    o[down] = c[down]
    for j in range(m):
        for a in rng.integers(0, n, 4):
            o[a:a + rng.integers(1, 6), j] = np.nan
    o[100:, 0] = np.nan                                                             # 上場をやめた会社
    c[np.isnan(o)] = np.nan
    open_, close = (pd.DataFrame(x, index=index, columns=list("abcdefghi")) for x in (o, c))
    p = P.build(open_, close, raw=close, raw_open=open_, high=close, low=close, up=close * 0, down=pd.DataFrame(down.astype(float), index=index, columns=close.columns))
    first = [t for t in range(n) if t == 0 or index[t].month != index[t - 1].month]
    groups = []
    for a, b in zip(first[1:], [*first[2:], n], strict=True):
        pool = np.sort(rng.choice(m, 7, replace=False))
        groups.append(B.Group(b=a, e=b, pool=pool, pick=rng.permutation(7) < 3))
    r = B.run(p, groups, ONE)
    gross, turn, held = np.zeros(n), np.zeros(n), [set(), set()]
    money: dict[int, float] = {}
    for k, g in enumerate(groups):
        ends, now = [], []
        for side, cols in enumerate((g.pool[g.pick], g.pool)):
            have = [j for j in cols if _walk(o, c, down, g.b, g.b, j, j not in held[side], True) is not None]
            nxt = groups[k + 1] if k + 1 < len(groups) else None
            later = () if nxt is None else (nxt.pool[nxt.pick], nxt.pool)[side]
            alive = lambda j: any(np.isfinite(o[t, j]) or np.isfinite(c[t, j]) for t in range(g.e, min(g.e + 61, n)))
            paths = {j: _walk(o, c, down, g.b, g.e, j, j not in held[side], g.e < n and j in later and alive(j)) for j in have}
            v = np.mean([*paths.values()], axis=0) if paths else np.ones(g.e - g.b + 1)
            gross[g.b:g.e] += np.diff(v) * (1 if side == 0 else -1)
            ends.append(paths)
            now.append(set(have))
        new = {j: 1 / len(ends[0]) for j in ends[0]}
        turn[g.b] += sum(abs(new.get(j, 0) - money.get(j, 0)) for j in new | money)
        money = {j: x[-1] / len(ends[0]) for j, x in ends[0].items()}
        held = now
    of = index.to_period("M").asi8 - r.months.asi8[0]
    add = lambda x: np.bincount(np.clip(of[first[1]:], 0, len(r.months) - 1), weights=x[first[1]:])
    assert r.gross == pytest.approx(add(gross), abs=1e-12) and r.turn == pytest.approx(add(turn), abs=1e-12)
    assert np.abs(r.gross).max() > 0.001 and sum(r.counts.values()) > 0


def test_random_items_never_include_a_pick_from_outside_the_population():
    p = world({("b", "2020-03-10"): 0.20})                                            # 選んだのは b だけ。でたらめな版は、c・d・e から選ぶ（36）
    r = B.run(p, [group("2020-03-02", "2020-04-01", "b", "abcde", draw="cde")], EVENT, seed=3)
    assert r.gross[0] > 0 and np.allclose(r.rand[:, 0] / r.unit, -0.04)               # くらべる組の 20% ÷ 5 だけ負ける


def test_the_comparison_can_leave_out_companies_that_were_only_picked():
    p = world({("a", "2020-03-10"): 0.20})
    whole = B.run(p, [group("2020-03-02", "2020-04-01", "a", "abcd")], EVENT)
    apart = B.run(p, [group("2020-03-02", "2020-04-01", "a", "abcd", base=np.array([False, True, True, True]))], EVENT)
    assert whole.items["excess"][0] == pytest.approx(0.15) and apart.items["excess"][0] == pytest.approx(0.20)
