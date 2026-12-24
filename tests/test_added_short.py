"""無料の試しの長さ（21 か月）のデータでも、選び方が最後まで通り、データより前の日を見ないこと（docs/jquants_added.md 5 章）。"""

from __future__ import annotations

import pandas as pd
import pytest

from cfdbot.added import news as E
from cfdbot.added import picks as K
from tests import added_market as M


@pytest.fixture(scope="module")
def w():
    return M.world_of(**M.lively(pd.bdate_range("2024-12-24", "2026-09-25"), n=300, seed=5))


@pytest.mark.parametrize("number", sorted({**K.PLANS, **E.PLANS}))
def test_a_short_data_set_runs_to_the_end_and_never_looks_before_its_first_day(w, number):
    part = K if number in K.PLANS else E
    plan = part.plan(w, number)
    assert (plan.sizes["s"] >= 0).all() and all(g.b >= 60 for g in plan.groups)
    if number == 21:                                                                  # 前の年の終わりから 11 月まで。1 年分のある 2025 年の終わりだけ
        assert [f"{w.index[s]:%Y-%m}" for s in plan.sizes["s"]] == ["2025-12"]
    if number == 16:                                                                  # 1 年前の権利の日と、その前の 20 営業日が要る
        assert [f"{w.index[s + 60]:%Y-%m}" for s in plan.sizes["s"]] == [f"2026-{m:02d}" for m in range(1, 9)]
    for later in part.refs(w, number, plan).values():
        assert all(g.b >= 60 for g in later.groups)
