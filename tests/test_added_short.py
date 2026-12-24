"""無料の試しの長さ（21 か月）のデータでも、選び方が最後まで通り、データより前の日を見ないこと（docs/jquants_added.md 5 章）。"""

from __future__ import annotations

import pandas as pd
import pytest

from cfdbot.added import funds, news_extra, picks_extra
from cfdbot.added import news as E
from cfdbot.added import picks as K
from tests import added_market as M


@pytest.fixture(scope="module")
def w():
    parts = M.lively(pd.bdate_range("2024-12-24", "2026-09-25"), n=300, seed=5)
    world, tables = M.world_of(**parts), M.extras(parts)
    world.more = lambda name: [tables[name]]
    return world


PARTS = {n: part for part in (K, E, picks_extra, news_extra) for n in part.PLANS}


@pytest.mark.parametrize("number", sorted(PARTS))
def test_a_short_data_set_runs_to_the_end_and_never_looks_before_its_first_day(w, number):
    part = PARTS[number]
    plan = part.plan(w, number)
    assert (plan.sizes["s"] >= 0).all() and all(g.b >= 60 for g in plan.groups)
    if number == 21:                                                                  # 前の年の終わりから 11 月まで。1 年分のある 2025 年の終わりだけ
        assert [f"{w.index[s]:%Y-%m}" for s in plan.sizes["s"]] == ["2025-12"]
    if number == 16:                                                                  # 1 年前の権利の日と、その前の 20 営業日が要る
        assert [f"{w.index[s + 60]:%Y-%m}" for s in plan.sizes["s"]] == [f"2026-{m:02d}" for m in range(1, 9)]
    if number == 28:                                                                  # 140 営業日のうちの、最低 15 日と 90 日の記録が要る
        assert f"{w.index[plan.groups[0].b]:%Y-%m}" == "2025-06" and plan.groups[0].b - 1 >= 15 + 90 and (plan.sizes["pool"][:4] == 0).all()
    for later in part.refs(w, number, plan).values():
        assert all(g.b >= 60 for g in later.groups)


@pytest.mark.parametrize("number", sorted(funds.PLANS))
def test_the_forms_that_hold_a_fund_start_inside_a_short_data_set(w, number):
    plan = funds.plan(w, number)
    hold = plan.hold[plan.first:]
    assert 0 < plan.first < 60 and hold.any() and not hold.all()
