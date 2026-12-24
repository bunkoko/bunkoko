"""どの番号にも当てはまる決まりを、にぎやかな作った市場で、まとめて確かめる（docs/jquants_added.md 1.1・1.2・10 章）。

- 先を見ていないか: 選ぶ日 s より後の開示・一覧・値段を消しても、次の朝に買う会社が変わらない
- 対象の会社が、1.2 の表のとおりか
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import funds, news_extra, picks_extra
from cfdbot.added import news as E
from cfdbot.added import picks as K
from cfdbot.added import world as W
from tests import added_market as M

INDEX, LATER = pd.bdate_range("2008-05-07", "2014-12-30"), pd.bdate_range("2014-06-02", "2022-12-30")
WIDER = {**picks_extra.PLANS, **news_extra.PLANS, **funds.PLANS}                       # 別に取るデータを使う 13 個
PLANS = {**K.PLANS, **E.PLANS}
REFS = {**K.REFS, **E.REFS, **picks_extra.REFS, **news_extra.REFS}
EVENTS = {*E.PLANS, *news_extra.PLANS}


@pytest.fixture(scope="module")
def market():
    parts = M.lively(INDEX)
    return parts, M.world_of(**parts)


@pytest.fixture(scope="module")
def wider():
    parts = M.lively(LATER, n=300, seed=5)
    tables = M.extras(parts)
    return parts, tables, world(parts, tables)


@pytest.fixture(scope="module")
def plans(market, wider):
    """番号 → その番号を試す市場の、組の並び（本物と、参考の列）。"""
    return {n: plans_of(market[1], n) for n in PLANS} | {n: plans_of(wider[2], n) for n in WIDER}


def world(parts, tables):
    w = M.world_of(**parts)
    w.more = lambda name: [tables[name]] if name in tables else []
    return w


def chosen(plan, b: int):
    """b の朝に買う組の、仲間・選んだ会社・でたらめに選ぶ母集団・業種・くらべる会社。組が無ければ None。投資信託を持つ・待つ形は、b の朝までの全部。"""
    if isinstance(plan, funds.Switch):
        return {"持つ日": plan.hold[:b + 1].tolist(), "決めた朝": plan.changes[plan.changes <= b].tolist(), "始まり": min(plan.first, b + 1)}
    g = next((g for g in plan.groups if g.b == b), None)
    if g is None:
        return None
    part = lambda x: None if x is None else np.asarray(x).tolist()
    return {"仲間": g.pool.tolist(), "選んだ": g.pool[g.pick].tolist(), "母集団": part(g.draw), "業種": part(g.kind), "くらべる": part(g.base)}


def plans_of(w, number: int) -> dict:
    plan = (PLANS | WIDER)[number](w)
    return {"本物": plan} | (REFS[number](w, plan) if number in REFS else {})


def days_for(plans: dict[int, dict], per: int, seed: int = 3) -> dict[int, list[int]]:
    """どの番号も per 回は組のある日が入るように選んだ、買う日 → その日に見る番号。"""
    rng, out = np.random.default_rng(seed), {}
    of = lambda p: set(p.changes[p.changes >= p.first].tolist()) if isinstance(p, funds.Switch) else {g.b for g in p.groups}
    rows = {n: of(p["本物"]) for n, p in plans.items()}
    need = dict.fromkeys(plans, per)
    while any(need.values()):
        left = [n for n in need if need[n]]
        first = min(left, key=lambda n: len(rows[n]))                                 # 組のいちばん少ない番号の日から
        free = sorted(rows[first] - set(out))
        b = max(rng.permutation(free)[:40], key=lambda b: sum(b in rows[n] for n in left))
        out[int(b)] = [n for n in plans if b in rows[n]]
        need |= {n: max(need[n] - 1, 0) for n in out[int(b)]}
    return out


def same_choices(parts, tables, index, plans, numbers, per: int) -> None:
    days = days_for({n: plans[n] for n in numbers}, per)
    for b, those in days.items():
        s, eve = index[b - 1], index[b] - pd.Timedelta(days=1)                        # 発表の後に買う番号は、買う日の前の日（休みの日も）の開示まで
        for told in {s, eve}:
            some = [n for n in those if told == (eve if n in EVENTS else s)]
            w = world(M.until(parts, s, told), M.told_by(tables, index, told)) if some else None
            for n in some:
                for label, plan in plans_of(w, n).items():
                    assert chosen(plan, b) == chosen(plans[n][label], b), (n, label, str(index[b].date()))
    assert {n for seen in days.values() for n in seen} == set(numbers)


def test_nothing_after_the_choosing_day_changes_a_choice(market, plans):
    same_choices(market[0], {}, INDEX, plans, PLANS, 2)


def test_nothing_published_after_the_choosing_day_changes_a_choice_from_the_extra_data(wider, plans):
    same_choices(wider[0], wider[1], LATER, plans, WIDER, 2)


# 1.2 の表: 番号 →（大きい会社も入るか・金融も入るか・1 日の売買代金のまん中の線・60 営業日のうち、売買の要る日の数）
WHO = {**dict.fromkeys((1, 10, 12, 14, 17, 18, 19, 24), (False, True, 30e6, 55)), **dict.fromkeys((4, 7, 8, 9), (False, False, 30e6, 55)),
       5: (False, False, 3e6, 50), 20: (False, True, 10e6, 55), **dict.fromkeys((2, 6, 33, 38), (True, False, 30e6, 55)),
       **dict.fromkeys((11, 13, 15, 16, 21, 22, 23, 26, 27, 28, 30, 31, 32, 35, 36), (True, True, 30e6, 55)), 3: (True, True, 100e6, 55)}


def test_every_number_looks_at_the_companies_in_the_table(market, wider, plans):
    assert set(WHO) == (set(PLANS) | set(WIDER)) - {29, 34, 37}                      # 34 は、買い取りの発表の後の 5 日で見る・29 と 37 は投資信託（39 は、機械学習の試験で）
    for n, (large, finance, middle, days) in WHO.items():
        w, seen = (wider[2] if n in WIDER else market[1]), []
        for g in plans[n]["本物"].groups:
            pool = np.asarray(g.pool)
            k = w.lists.use[g.b]
            size, bank, (mid, traded) = w.lists.size[k][pool], np.isin(w.lists.sector[k][pool], (7050, 7100, 7150, 7200)), w.line(g.b)
            seen.append(np.column_stack([size != W.OUTSIDE, bank, mid[pool], traded[pool], w.lists.stock[k][pool]]))
        big, bank, mid, traded, stock = np.vstack(seen).T
        assert (stock == 1).all() and mid.min() >= middle and traded.min() >= days, n
        assert (big.any(), bank.any()) == (large, finance), n
        assert mid.min() < 2 * max(middle, 30e6), n                                  # 線の近くの会社まで入っている


def test_nothing_after_the_choosing_day_changes_what_the_machine_chose(market):
    pytest.importorskip("sklearn")
    from cfdbot.added import learn as L
    parts, whole = market
    b = whole.first("2014-05")
    w = M.world_of(**M.until(parts, INDEX[b - 1]))
    got = chosen(L.jm39(w), b)
    assert got == chosen(L.jm39(whole), b) and len(got["選んだ"]) >= 20
