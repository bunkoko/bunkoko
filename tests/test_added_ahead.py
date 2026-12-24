"""先を見ていないか: 選ぶ日 s より後の開示・一覧・値段を消しても、どの番号も、次の朝に買う会社が変わらない（docs/jquants_added.md 1.1・10 章）。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import funds, news_extra, picks_extra
from cfdbot.added import news as E
from cfdbot.added import picks as K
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


def same_choices(parts, tables, whole, numbers, per: int) -> None:
    index = whole.index
    plans = {n: plans_of(whole, n) for n in numbers}
    days = days_for(plans, per)
    for b, those in days.items():
        s, eve = index[b - 1], index[b] - pd.Timedelta(days=1)                        # 発表の後に買う番号は、買う日の前の日（休みの日も）の開示まで
        for told in {s, eve}:
            some = [n for n in those if told == (eve if n in EVENTS else s)]
            w = world(M.until(parts, s, told), M.told_by(tables, index, told)) if some else None
            for n in some:
                for label, plan in plans_of(w, n).items():
                    assert chosen(plan, b) == chosen(plans[n][label], b), (n, label, str(index[b].date()))
    assert {n for seen in days.values() for n in seen} == set(numbers)


def test_nothing_after_the_choosing_day_changes_a_choice(market):
    same_choices(market[0], {}, market[1], PLANS, 2)


def test_nothing_published_after_the_choosing_day_changes_a_choice_from_the_extra_data(wider):
    parts, tables, whole = wider
    same_choices(parts, tables, whole, WIDER, 2)


def test_nothing_after_the_choosing_day_changes_what_the_machine_chose(market):
    pytest.importorskip("sklearn")
    from cfdbot.added import learn as L
    parts, whole = market
    b = whole.first("2014-05")
    w = M.world_of(**M.until(parts, INDEX[b - 1]))
    got = chosen(L.jm39(w), b)
    assert got == chosen(L.jm39(whole), b) and len(got["選んだ"]) >= 20
