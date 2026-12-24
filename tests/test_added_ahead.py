"""先を見ていないか: 選ぶ日 s より後の開示・一覧・値段を消しても、どの番号も、次の朝に買う会社が変わらない（docs/jquants_added.md 1.1・10 章）。"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cfdbot.added import news as E
from cfdbot.added import picks as K
from tests import added_market as M

INDEX = pd.bdate_range("2008-05-07", "2014-12-30")
PLANS = {**K.PLANS, **E.PLANS}
REFS = {**K.REFS, **E.REFS}


@pytest.fixture(scope="module")
def market():
    parts = M.lively(INDEX)
    return parts, M.world_of(**parts)


def chosen(plan, b: int):
    """b の朝に買う組の、仲間・選んだ会社・でたらめに選ぶ母集団・業種・くらべる会社。組が無ければ None。"""
    g = next((g for g in plan.groups if g.b == b), None)
    if g is None:
        return None
    part = lambda x: None if x is None else np.asarray(x).tolist()
    return {"仲間": g.pool.tolist(), "選んだ": g.pool[g.pick].tolist(), "母集団": part(g.draw), "業種": part(g.kind), "くらべる": part(g.base)}


def plans_of(w, number: int) -> dict:
    plan = PLANS[number](w)
    return {"本物": plan} | (REFS[number](w, plan) if number in REFS else {})


def days_for(plans: dict[int, dict], per: int, seed: int = 3) -> dict[int, list[int]]:
    """どの番号も per 回は組のある日が入るように選んだ、買う日 → その日に見る番号。"""
    rng, out = np.random.default_rng(seed), {}
    rows = {n: {g.b for g in p["本物"].groups} for n, p in plans.items()}
    need = dict.fromkeys(plans, per)
    while any(need.values()):
        left = [n for n in need if need[n]]
        first = min(left, key=lambda n: len(rows[n]))                                 # 組のいちばん少ない番号の日から
        free = sorted(rows[first] - set(out))
        b = max(rng.permutation(free)[:40], key=lambda b: sum(b in rows[n] for n in left))
        out[int(b)] = [n for n in plans if b in rows[n]]
        need |= {n: max(need[n] - 1, 0) for n in out[int(b)]}
    return out


def test_nothing_after_the_choosing_day_changes_a_choice(market):
    parts, whole = market
    plans = {n: plans_of(whole, n) for n in PLANS}
    days = days_for(plans, 2)
    for b, numbers in days.items():
        s, eve = INDEX[b - 1], INDEX[b] - pd.Timedelta(days=1)                        # 発表の後に買う番号は、買う日の前の日（休みの日も）の開示まで
        for told in {s, eve}:
            some = [n for n in numbers if told == (eve if n in E.PLANS else s)]
            w = M.world_of(**M.until(parts, s, told)) if some else None
            for n in some:
                for label, plan in plans_of(w, n).items():
                    assert chosen(plan, b) == chosen(plans[n][label], b), (n, label, str(INDEX[b].date()))
    assert {n for seen in days.values() for n in seen} == set(PLANS)


def test_nothing_after_the_choosing_day_changes_what_the_machine_chose(market):
    pytest.importorskip("sklearn")
    from cfdbot.added import learn as L
    parts, whole = market
    b = whole.first("2014-05")
    w = M.world_of(**M.until(parts, INDEX[b - 1]))
    got = chosen(L.jm39(w), b)
    assert got == chosen(L.jm39(whole), b) and len(got["選んだ"]) >= 20
