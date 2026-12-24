"""会社の発表の後に買う番号（10〜14）と、値動きから見つける買い取り（34）・上の市場への移り替え（36）の選び方（docs/jquants_added.md 2.2・2.4）。

どれも「1 件に同じ額」の形。印の付いた会社を、その次の営業日 b の朝に買う。くらべる組は、b の対象の会社の全部（34 は現金）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pandas as pd

from .. import dividends as V
from .. import fins_events as F
from . import book as B
from . import company as C
from . import world as W
from .picks import Notes, Plan, cheap_marks, over
from .world import ALL, SMALL, World

HOLD_OFFER = 30                             # 34 を持つ営業日
QUARTER2, INSIDE_YEAR = 2, (1, 2, 3, C.REVISION)                                 # 第 2 四半期の決算短信・期の途中の開示（本決算の「来期の予想」を除く）
Marks = tuple[np.ndarray, np.ndarray]       # 買う日の行 b と、会社の番号


def following(w: World, days: np.ndarray) -> np.ndarray:
    """開示の日（20 時の決まりで直した日）→ 買う日 b の行。"""
    return C.rows_of(w.index, days) + 1


def _by_row(marks: Marks) -> Callable[[int], np.ndarray]:
    """行 b → その日の会社の番号（だぶりを除く）。"""
    b, j = marks
    order = np.argsort(b, kind="stable")
    b, j = b[order], j[order]
    return lambda row: np.unique(j[np.searchsorted(b, row):np.searchsorted(b, row, side="right")])


def after(w: World, marks: Marks, kin: Marks, hold: int, size: str, since: int = 0, among: Callable[[int], np.ndarray] | None = None) -> Plan:
    """印の付いた対象の会社を、b の朝に買って、hold 営業日持つ。kin ＝ 同じ種類の発表（でたらめに選ぶ母集団）。among ＝ くらべる会社をしぼる（参考の列）。"""
    plan, n, m = Plan(B.Form(0)), len(w.index), len(w.codes)
    mine, same = _by_row(marks), _by_row(kin)
    for b in np.unique(marks[0]):
        if not max(since, 1) <= b < n:
            continue
        on = w.target(b, size)
        if among is not None:
            on = on & among(b)
        chosen, peers = on & W.mask(mine(b), m), on & W.mask(same(b), m)
        if chosen.any():
            plan.rows.append((b - 1, int(on.sum()), int(peers.sum()), int(chosen.sum())))
            plan.groups.append(B.Group(b=int(b), e=min(int(b) + hold, n), pool=np.flatnonzero(on), pick=chosen[on], draw=peers[on]))
    return plan


def items(plan: Plan) -> list[tuple[int, int]]:
    """選んだ 1 件ずつの（買う日の行・会社の番号）。"""
    return [(g.b, int(j)) for g in plan.groups for j in g.pool[g.pick]]


# --------------------------------------------------------------------------- JM-10
def dividend_change(w: World) -> pd.DataFrame:
    """発表の表の行ごとの、配当の予想（株の数え方をそろえた後）と、同じ決算期の前の予想（JM-10・39）。

    known ＝ くらべられる・inside ＝ 決算期の始まりから開示の日までに分割・併合があった（くらべない）・back ＝ これからの分割・併合を織り込んだ予想とみて割った（per で）。
    """
    e = w.company.events
    j, new, old = e["j"].to_numpy(), e["div_new"].to_numpy(dtype=float), e["div_old"].to_numpy(dtype=float)
    row = lambda k, shift=0: C.rows_of(w.index, e[k].to_numpy() + shift)
    r, both = row("day"), np.isfinite(new) & np.isfinite(old)
    inside = w.company.splits.between(j, row("start", -1), r)[1] > 0
    times, many = w.company.splits.between(j, r, np.maximum(row("end") - C.EDGE, r))
    f = 1 / times                                                                 # 1 株あたりの数字にかかる倍率（5 株を 1 株なら 5）
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where((new > 0) & (old > 0), new / old, np.nan)
        back = (many > 0) & (np.abs(np.log(ratio / f)) < np.abs(np.log(ratio)))   # 1 より、f のほうに近い
    per = np.where(back, f, 1.0)
    return pd.DataFrame({"b": r + 1, "j": j, "new": new / per, "old": old, "known": both & ~inside, "inside": both & inside, "back": back & both & ~inside, "per": per})


def dividend_raise(t: pd.DataFrame) -> np.ndarray:
    """本当の引き上げか。割って戻した予想は、2% を超えて多いものだけ（会社は、1 株の配当を丸めて出すため）。"""
    return t["known"].to_numpy() & (t["new"].to_numpy() > t["old"].to_numpy() * np.where(t["back"], 1 + W.ROUND + W.TINY, 1))


def profit_raise(w: World) -> np.ndarray:
    """今期の純利益の予想を、同じ決算期の前の予想より 5% 以上引き上げた開示（JM-13）。"""
    e = w.company.events
    return e["kind"].isin(INSIDE_YEAR).to_numpy() & (e["rev"].to_numpy(dtype=float) >= F.UP)


def every(w: World) -> Marks:
    """数字の開示（決算短信・業績予想の修正・配当予想の修正）の全部。"""
    e = w.company.events
    return following(w, e["day"].to_numpy()), e["j"].to_numpy()


def _pick(marks: Marks, on: np.ndarray) -> Marks:
    return marks[0][on], marks[1][on]


def jm10(w: World, size: str = SMALL, ordinary: bool = False, skip: set | None = None) -> Plan:
    """ordinary・skip ＝ 参考の列（特別・記念の分を引いても増えているものだけ・その日の、その会社を除く）。"""
    t, told = dividend_change(w), every(w)
    up = dividend_raise(t)
    if ordinary:
        new, old = special_part(w, up)
        up &= dividend_raise(t.assign(new=(t["new"] - new / t["per"]).round(6), old=(t["old"] - old).round(6)))      # 引き算でできる、小数のちりを落とす
    if skip:
        up &= np.array([x not in skip for x in zip(t["b"], t["j"], strict=True)], dtype=bool)
    plan = after(w, _pick(told, up), told, 30, size)
    year = lambda b: w.index[min(int(b), len(w.index) - 1)].year
    close = t["back"] & (np.abs(t["new"] - t["old"]) <= (W.ROUND + W.TINY) * t["old"])
    for label, on in (("期の途中に分割・併合があり、くらべなかった予想（対象でない会社も入れて）", t["inside"]),
                      ("分割・併合を織り込んだ予想とみて、割ってくらべた予想（対象でない会社も入れて）", t["back"]), ("そのうち、丸めの違い（2% 以内）とみなした予想", close)):
        for b in t["b"][on]:
            plan.notes.add(label, year(b))
    first = {}                                                                    # 1 件ごとの、引き上げの大きさ（同じ日に 2 つあれば、いちばん大きいもの）
    for b, j, new, old in t.loc[up, ["b", "j", "new", "old"]].itertuples(index=False):
        first[(b, j)] = max(first.get((b, j), 0.0), new / old if old > 0 else np.inf)
    profit = set(zip(*(x.tolist() for x in _pick(told, profit_raise(w))), strict=True))
    for key in items(plan):
        big = first[key]
        plan.notes.add("0 円からの引き上げ", year(key[0]), big == np.inf)
        plan.notes.add("3 倍以上の引き上げ（0 円からを除く）", year(key[0]), 3 <= big < np.inf, 1)
        plan.notes.add("同じ日に、利益の予想も 5% 以上引き上げた", year(key[0]), key in profit, 1)
    return plan


def special_part(w: World, use: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """発表の表の行（use だけ）ごとの、その決算期の特別・記念の配当の合計。その開示の日までに知らされていた分と、前の予想の日までに知らされていた分（JM-10 の参考の ③）。

    前の予想も同じ日なら、前の分は、その前の日まで（その日に知らされた分は、引き上げのほうに入れる）。
    """
    e, x = w.company.events, w.special
    since = lambda s: (pd.to_datetime(s) - pd.Timestamp(0)).dt.days
    x = x.assign(on=since(x["day"]) + (pd.to_numeric(x["sec"], errors="coerce") > C.LATE))         # 20 時より後の通知は、次の日に知ったことにする（1.1）
    rows = {j: g for j, g in x.groupby(w.codes.get_indexer(x["code"])) if j >= 0}
    out = np.zeros((2, len(e)))
    for i in np.flatnonzero(use & e["j"].isin(list(rows)).to_numpy()):
        mine, start, end = rows[e["j"].iat[i]], e["start"].iat[i], e["end"].iat[i]
        for k, day in enumerate((e["day"].iat[i], min(e["div_told"].iat[i], e["day"].iat[i] - 1))):
            t, _ = V.table(mine[mine["on"] <= day])
            out[k, i] = t["amount"][since(t["ex_date"]).between(start, end)].sum()
    return out[0], out[1]


def jm10_refs(w: World, plan: Plan) -> dict[str, Plan]:
    profit = set(zip(*(x.tolist() for x in _pick(every(w), profit_raise(w))), strict=True))
    out = {"同じ日に、利益の予想も 5% 以上引き上げた発表を除いた版": jm10(w, skip=profit), "大きい会社も入れた版": jm10(w, ALL)}
    if w.special is not None:
        since = w.first("2022-06")
        part = jm10(w, ordinary=True)
        out["特別・記念の配当で増えた分を除いた版（2022-06 から）"] = replace(part, groups=[g for g in part.groups if g.b >= since])
    daily = [replace(g, slot=g.b % 30) for g in plan.groups]
    return out | {"1 日に同じ額（全体の 30 分の 1）で分けた版": Plan(B.Form(30), daily)}


# --------------------------------------------------------------------------- JM-11・12
def jm11(w: World) -> Plan:
    e, told = w.company.events, every(w)
    annual = ((e["kind"] == C.ANNUAL) & e["whole"]).to_numpy()                    # 来期が 12 か月でない本決算は、使わない（決算期を変える会社。1.3）
    act, last, nxt = (e[k].to_numpy(dtype=float) for k in ("act", "ago_np", "next_np"))
    return after(w, _pick(told, annual & (act > last) & (nxt < act) & (act > 0)), _pick(told, annual), 120, ALL, since=w.first("2009-04"))


def surprise(w: World) -> np.ndarray:
    """上ぶれ（JM-12）: （純利益の実績 − その前の日までの、いちばん新しい予想）÷ 開示の前の月の最後の営業日の時価総額。本決算と第 2 四半期だけ。"""
    e = w.company.events
    kind = e["kind"].to_numpy()
    last = np.select([kind == C.ANNUAL, kind == QUARTER2], [e["ago_np"], e["ago_half"]], default=np.nan)
    cap = value_before(w, lambda s: w.company.as_of(s).v["cap"], np.isfinite(last))
    return over(e["act"].to_numpy(dtype=float) - last, cap)


def value_before(w: World, value: Callable[[int], np.ndarray], use: np.ndarray) -> np.ndarray:
    """発表の表の行ごとの、「開示の前の月の、最後の営業日」の夜の値（会社ごとの表 value(s) から）。use でない行・その前の月がデータに無い行は、欠け。"""
    e = w.company.events
    j, month = e["j"].to_numpy(), C._month(e["day"].to_numpy())
    out = np.full(len(e), np.nan)
    for m in np.unique(month[use]):
        s = min(w.last(int(m) - 1), len(w.index) - 1)
        if s >= 0 and w.month[s] == m - 1:
            at = np.flatnonzero(use & (month == m))
            out[at] = value(s)[j[at]]
    return out


def jm12(w: World) -> Plan:
    e, told, x = w.company.events, every(w), surprise(w)
    day, (b, j) = e["day"].to_numpy(), told
    have = np.isfinite(x) & (b >= 1) & (b < len(w.index))
    on = np.zeros(len(x), dtype=bool)                                             # くらべるのは、それぞれの開示のときに対象だった会社の分だけ
    for row in np.unique(b[have]):
        at = np.flatnonzero(have & (b == row))
        on[at] = w.target(int(row), SMALL)[j[at]]
    past = np.flatnonzero(on)
    past = past[np.argsort(day[past], kind="stable")]
    days, values, mark = day[past], x[past], np.zeros(len(x), dtype=bool)
    for d in np.unique(day[on & (x > 0)]):
        seen = np.sort(values[np.searchsorted(days, d - 365):np.searchsorted(days, d)])       # 前の 365 日（その日の分は入れない）
        if len(seen) >= 200:
            at = np.flatnonzero(on & (x > 0) & (day == d))
            mark[at] = len(seen) - np.searchsorted(seen, x[at], side="right") < 0.20 * len(seen)   # 自分より大きいものが、2 割に満たない
    return after(w, _pick(told, mark), _pick(told, have), 60, SMALL, since=w.first("2009-07"))


# --------------------------------------------------------------------------- JM-13・14
def jm13(w: World) -> Plan:
    (b, j), up = every(w), profit_raise(w)
    b = b + 3                                                                     # 開示の日の引けから、3 営業日後の引けまでを見てから
    strong = np.zeros(len(b), dtype=bool)
    for row in np.unique(b[up]):
        if not 4 < row < len(w.index):
            continue
        move, on = w.change(int(row) - 4, int(row) - 1), w.target(int(row), ALL)
        at = np.flatnonzero(up & (b == row))
        strong[at] = move[j[at]] > np.mean(move[on & np.isfinite(move)]) if on.any() else False
    return after(w, (b[strong], j[strong]), (b, j), 60, ALL)


def cheap_line(w: World, s: int) -> np.ndarray:
    """s の夜に、安さの点数（純資産 ÷ 時価総額 と 予想の純利益 ÷ 時価総額 の、2 つの順位の平均）が、対象の会社の上位 30% だった会社。"""
    marks = cheap_marks(w, s)[:2]
    pool = w.target(s + 1, SMALL) & np.isfinite(marks).all(axis=0)
    return W.top(W.mean_place(marks, pool), pool, W.share(pool.sum(), 30))


def jm14(w: World, among: bool = False) -> Plan:
    up, told = profit_raise(w), every(w)
    up &= told[0] < len(w.index)
    lines: dict[int, np.ndarray] = {}

    def line(s: int) -> np.ndarray:
        if s not in lines:
            lines[s] = cheap_line(w, s)
        return lines[s]
    up &= value_before(w, lambda s: line(s).astype(float), up) == 1
    month = C._month(w.company.events["day"].to_numpy())

    def base(b: int) -> np.ndarray:                                               # その朝に買う印の、開示の前の月の終わりに、安かった会社
        return np.logical_or.reduce([line(w.last(int(m) - 1)) for m in np.unique(month[up & (told[0] == b)])])
    return after(w, _pick(told, up), told, 60, SMALL, since=w.first("2008-12"), among=base if among else None)


def jm14_refs(w: World, plan: Plan) -> dict[str, Plan]:
    return {"くらべる相手を、同じ日に買った、安さの上位 30% の会社の全部に替えた版": jm14(w, among=True)}


# --------------------------------------------------------------------------- JM-34
def stuck(w: World) -> Marks:
    """買い取りが出て、値段が動かなくなった日の印（s の行・会社）。その前の 60 営業日に印の条件を満たした日があれば、同じ買い取りとみて、数えない。"""
    n = len(w.index)
    top, bottom, days, total = w.high.copy(), w.low.copy(), (w.value > 0).astype(np.int8), np.nan_to_num(w.close, nan=np.inf)
    first = total.copy()
    for k in range(1, 5):                                                         # 直近 5 営業日の、いちばん高い値・安い値・売買のあった日・終値の合計
        top[k:], bottom[k:] = np.fmax(top[k:], w.high[:-k]), np.fmin(bottom[k:], w.low[:-k])
        days[k:] += w.value[:-k] > 0
        total[k:] += first[:-k]
    s, j = np.nonzero(days == 5)
    s, j = s[s >= 24], j[s >= 24]
    base = np.where((w.spell[s, j] >= 0) & (w.spell[s, j] <= s - 24), w.held[s - 24, j], np.nan)     # 5 日の始まりの日の、20 営業日前の終値
    with np.errstate(divide="ignore", invalid="ignore"):
        ok = (top[s, j] / bottom[s, j] - 1 <= 0.01 + W.TINY) & (total[s, j] / 5 / base - 1 >= 0.10 - W.TINY)
    s, j = s[ok], j[ok]
    enough = np.median(w.value[s[:, None] - np.arange(5), j[:, None]], axis=1) >= W.MEDIAN if len(s) else np.zeros(0, dtype=bool)
    s, j = s[enough], j[enough]
    order = np.lexsort((s, j))
    s, j = s[order], j[order]
    fresh = np.ones(len(s), dtype=bool)
    fresh[1:] = (j[1:] != j[:-1]) | (s[1:] - s[:-1] > 60)
    keep = fresh & (s + 1 < n)
    return s[keep], j[keep]


def left_at(w: World, s: int, j: int) -> int:
    """s に値段のあった会社が、上場をやめた後の、最初の行（続けて 60 営業日、値段が付かない。やめていなければ、行の数）。"""
    rows = np.flatnonzero(np.isfinite(w.close[s:, j])) + s
    gap = np.flatnonzero(np.diff(rows) > W.S.GAP)
    last = int(rows[gap[0]]) if len(gap) else int(rows[-1])
    return last + 1


def jm34(w: World, cash: bool = True) -> Plan:
    """cash=False ＝ 参考の列: くらべる相手を、b の「大きい会社も・全部・3,000 万円以上」の会社の平均に替えた版。"""
    plan, n = Plan(B.Form(0, cash=cash)), len(w.index)
    s_all, j_all = stuck(w)
    for s in np.unique(s_all):
        b = int(s) + 1
        chosen = W.mask(j_all[s_all == s], len(w.codes)) & w.member(b, ALL)
        if not chosen.any():
            continue
        base = np.zeros(len(chosen), dtype=bool) if cash else w.target(b, ALL)
        pool = np.flatnonzero(chosen | base)
        gone = np.full(len(pool), n)
        for k in np.flatnonzero(chosen[pool]):
            gone[k] = left_at(w, int(s), int(pool[k]))
            if b + HOLD_OFFER <= n:
                plan.notes.add("持っている 30 営業日のうちに、上場をやめた", w.index[b].year, gone[k] < b + HOLD_OFFER, 1)
            if s + 120 < n:
                plan.notes.add("印の後の 120 営業日のうちに、上場をやめた", w.index[b].year, gone[k] <= s + 120, 1)
        plan.rows.append((int(s), int(base.sum()), int(chosen.sum()), int(chosen.sum())))
        plan.groups.append(B.Group(b=b, e=min(b + HOLD_OFFER, n), pool=pool, pick=chosen[pool], exits=np.minimum(gone, min(b + HOLD_OFFER, n)), base=None if cash else base[pool]))
    return plan


def jm34_refs(w: World, plan: Plan) -> dict[str, Plan]:
    return {"くらべる相手を、大きい会社も入れた対象の会社の平均に替えた版": jm34(w, cash=False)}


# --------------------------------------------------------------------------- JM-36
FIRST, LOWER = 101, (102, 104, 106, 107)    # 東証一部・東証の、一部でない株の市場


def jm36(w: World) -> Plan:
    plan = Plan(B.Form(0, first=pd.Period("2008-08", "M"), last=pd.Period("2022-03", "M")))
    for s in w.ends("2008-07", "2022-02"):
        now, before = w.lists.of(int(w.month[s])), w.lists.of(int(w.month[s]) - 1)
        if now < 0 or before < 0:
            plan.notes.add("月末の一覧が無くて、見られなかった月", w.index[s].year)
            continue
        on = w.target(s + 1, ALL)
        moved = on & (w.lists.market[now] == FIRST) & np.isin(w.lists.market[before], LOWER)
        if moved.any():
            lower = on & np.isin(w.lists.market[now], LOWER)
            plan.rows.append((s, int(on.sum()), int(lower.sum()), int(moved.sum())))
            plan.groups.append(B.Group(b=s + 1, e=w.first(int(w.month[s]) + 2), pool=np.flatnonzero(on), pick=moved[on], draw=lower[on]))
    return plan


PLANS: dict[int, Callable[[World], Plan]] = {10: jm10, 11: jm11, 12: jm12, 13: jm13, 14: jm14, 34: jm34, 36: jm36}
REFS: dict[int, Callable[[World, Plan], dict[str, Plan]]] = {10: jm10_refs, 14: jm14_refs, 34: jm34_refs}


def plan(w: World, number: int) -> Plan:
    return PLANS[number](w)


def refs(w: World, number: int, of: Plan | None = None) -> dict[str, Plan]:
    """番号ごとの、参考の列（別の組の並び）。無ければ空。"""
    return REFS[number](w, of or plan(w, number)) if number in REFS else {}


__all__ = ["Notes", "after", "plan", "refs"]
