"""別に取るデータ（extra.py）を使って、公表のたびに買う番号（15・31・32）の選び方（docs/jquants_added.md 2.2・2.4）。

どれも「1 件に同じ額」の形（news.py と同じ数え方）。公表の次の営業日 b の朝に買う。
"""

from __future__ import annotations

import json
from collections.abc import Callable

import numpy as np
import pandas as pd

from ..wide import w6 as W6
from . import company as C
from . import holdings as H
from .news import Marks, after, following
from .picks import Plan
from .picks_extra import day_of, told_on
from .world import ALL, World, once

QUARTERS = {"1Q": 1, "2Q": 2, "3Q": 3, "FY": C.ANNUAL}                              # 15: 四半期の書き方 → 書類の種類の番号
SOONER, COMPANIONS, LONGEST = 7, 20, 60     # 15: 印にする早さ（日）・まん中を決めるのに要る会社の数・いちばん長く持つ営業日
SCHEDULED = "2014-10-01"                    # 15: 使う、いちばん古い公表の日
CUT_N = "60 営業日のうちに発表が出ず、そこで売った"
HOLD_PROPOSAL, HOLD_ACTIVE = 40, 20         # 31・32 を持つ営業日
ACTIVE_SINCE, REFORM = "2021-08", "2026-05"                                     # 32: 数え始める月・31 と 32: 大量保有の決まりが変わった月
NEW = "350"                                 # 大量保有の届出（訂正は 360）
# 32: W6 の名前の一覧の、英語の名前 → 同じ株主の、日本語の名前（この入口には、出した人の番号が無いので、同じ株主かどうかを、一覧のどの名前に当たるかで見分ける）
ENGLISH = {"effissimo": "エフィッシモ", "oasismanagement": "オアシスマネジメント", "strategiccapital": "ストラテジックキャピタル", "3dinvestmentpartners": "スリーディーインベストメントパートナーズ",
           "silchester": "シルチェスター", "valueact": "バリューアクト", "elliott": "エリオット", "dalton": "ダルトン", "nipponactivevalue": "ニッポンアクティブバリュー",
           "assetvalueinvestors": "アセットバリューインベスターズ", "taiyopacific": "タイヨウパシフィック", "thirdpoint": "サードポイント", "kingstreet": "キングストリート", "farallon": "ファラロン"}
OWNERS = {W6.norm(x): W6.norm(ENGLISH.get(x, x)) for x in W6.NAMES}                                      # 一覧の名前 → 株主


# --------------------------------------------------------------------------- JM-15
def quarter_ends(t: pd.DataFrame) -> np.ndarray:
    """予定の行ごとの、四半期の終わりの日（1970-01-01 からの日数）。決算期の終わりは「0331」のように月日だけなので、予定の日より前の、いちばん近いものとみる。

    月の終わりの日（2 月は 28 日より後なら、どれも）で終わる決算期は、どの四半期も、月の終わりの日。読めなければ C.NEVER。
    """
    day, quarter = day_of(t["SchDate"]), t["FQName"].map(QUARTERS)
    when = t["FYE"].fillna("").str.extract(r"(\d\d)(\d\d)$").apply(pd.to_numeric)
    ok = (day > C.NEVER) & (quarter.notna() & when[0].between(1, 12)).to_numpy()
    out = np.full(len(t), C.NEVER, dtype=np.int64)
    month, date, q = when[0][ok].to_numpy(dtype=np.int64), when[1][ok].to_numpy(dtype=np.int64), quarter[ok].to_numpy(dtype=np.int64)
    whole = date >= np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])[month - 1]
    year = day[ok].astype("datetime64[D]").astype("datetime64[Y]").astype(np.int64)

    def end(years: np.ndarray) -> np.ndarray:
        m = years * 12 + (month + 3 * q - 1) % 12
        first = lambda x: x.astype("datetime64[M]").astype("datetime64[D]").astype(np.int64)
        return np.where(whole, first(m + 1) - 1, first(m) + date - 1)
    this = end(year)
    out[ok] = np.where(this < day[ok], this, end(year - 1))
    return out


@once
def schedules(w: World) -> pd.DataFrame:
    """同じ会社・同じ四半期の、最初に公表された予定（予定の日が空のものは飛ばす）。

    end ＝ 四半期の終わり・pub ＝ 公表の日・sch ＝ 予定の日・early ＝ 去年の実際の日より、何日早いか（去年の分が無ければ欠け）・out ＝ 今年の実際の発表の日（無ければ C.NEVER）。
    """
    t = w.whole("earnings", "PubDate", "SchDate", "FQName", "FYE", "Code")
    end = quarter_ends(t)
    t = pd.DataFrame({"j": w.codes.get_indexer(t["Code"]), "kind": t["FQName"].map(QUARTERS), "pub": day_of(t["PubDate"]), "sch": day_of(t["SchDate"]),
                      "end": end, "month": C._month(end)})
    t = t[(t["j"] >= 0) & (t["pub"] > C.NEVER) & (t["end"] > C.NEVER)].sort_values("pub", kind="stable").drop_duplicates(["j", "kind", "end"])
    d = w.company.docs
    key = ["j", "kind", "month"]
    real = pd.DataFrame({"j": d["j"], "kind": d["kind"], "month": C._month(d["per_end"]), "out": d["day"], "per": d["per_end"]}).drop_duplicates(key)      # その四半期の、最初の決算短信
    t = t.merge(real.drop(columns="per"), on=key, how="left").merge(real.assign(month=real["month"] + 12).rename(columns={"out": "was"}), on=key, how="left")
    known = t["was"] <= t["pub"]
    return t.assign(early=((t["was"] - t["per"]) - (t["sch"] - t["end"])).where(known), out=t["out"].fillna(C.NEVER).astype(np.int64)).drop(columns=["was", "per"])


def sooner(t: pd.DataFrame) -> np.ndarray:
    """早さから、四半期の終わりの日が同じ会社のうち、その日までに公表した会社の、まん中を引いたもの（20 社に満たなければ欠け）。"""
    out, pub, early = np.full(len(t), np.nan), t["pub"].to_numpy(), t["early"].to_numpy(dtype=float)
    for at in t.groupby("end").indices.values():                                  # 公表の順に並んでいる
        known = at[np.isfinite(early[at])]
        for day in np.unique(pub[known]):
            seen = known[:np.searchsorted(pub[known], day, side="right")]
            if len(seen) >= COMPANIONS:
                now = known[pub[known] == day]
                out[now] = early[now] - np.median(early[seen])
    return out


def jm15(w: World) -> Plan:
    t = schedules(w)
    b, j, n = following(w, t["pub"].to_numpy()), t["j"].to_numpy(), len(w.index)
    leave = np.where(t["out"] > C.NEVER, following(w, t["out"].to_numpy()), n + LONGEST)                    # 実際の発表の、次の営業日
    today = np.where(b < n, (w.index[np.minimum(b, n - 1)] - pd.Timestamp(0)).days, C.NEVER)
    ok = (t["pub"].to_numpy() >= (pd.Timestamp(SCHEDULED) - pd.Timestamp(0)).days) & (b < n) & (t["sch"].to_numpy() > today) & (leave > b)
    mark = ok & (sooner(t) >= SOONER)
    plan = after(w, (b[mark], j[mark]), (b[ok], j[ok]), LONGEST, ALL)
    for g in plan.groups:
        ends, at = np.full(len(w.codes), n + LONGEST), np.flatnonzero(ok & (b == g.b))
        at = at[mark[at] | ~np.isin(j[at], j[at[mark[at]]])]                      # 同じ日に、2 つの四半期の予定を出した会社は、印の付いた四半期の発表だけを見る
        np.minimum.at(ends, j[at], leave[at])
        for late in ends[g.pool[g.pick]] > g.b + LONGEST:
            if g.b + LONGEST < n:
                plan.notes.add(CUT_N, w.index[g.b].year, late, 1)
        g.exits = np.minimum(ends[g.pool], min(g.b + LONGEST, n))
        g.e = int(g.exits[g.draw].max())
    return plan


# --------------------------------------------------------------------------- JM-31・32
def filed(w: World, t: pd.DataFrame) -> Marks:
    """届出の表 → 買う日の行と、会社の番号（知らない会社は −1）。"""
    return following(w, told_on(t["SubDate"], t["SubTime"])[0]), w.codes.get_indexer(t["Code"])


def late(t: pd.DataFrame) -> np.ndarray:
    """20 時より後に出たので、次の日に回した届出か（点検に、数を出す）。"""
    return told_on(t["SubDate"], t["SubTime"])[0] != day_of(t["SubDate"])


def _known(marks: Marks, on: np.ndarray) -> Marks:
    on = on & (marks[1] >= 0)
    return marks[0][on], marks[1][on]


def whole_from(t: pd.DataFrame) -> pd.Period | None:
    """本文が、月の初めからそろっている、最初の月（JM-31）。"""
    m = t["SubDate"].str.slice(0, 7)
    return H.first_month(pd.DataFrame({"new": m.value_counts(), "read": m[t["Status"] == "ok"].value_counts()}).fillna(0).sort_index())


@once
def texts(w: World) -> pd.DataFrame:
    """新しい大量保有報告書と、EDINET から取った 2 つの欄の読み（holdings.filings）。"""
    return w.whole("filings", "SubDate", "SubTime", "Code", "Status", "Proposal", "Purpose", "Bid")


def signed(t: pd.DataFrame) -> np.ndarray:
    """2 つの欄の、どちらかに印のある届出か。"""
    return ((t["Proposal"] == H.SIGN) | (t["Purpose"] == H.SIGN)).to_numpy(dtype=bool)


def jm31(w: World, bids: bool = True) -> Plan:
    """bids ＝ 会社を丸ごと買い取る人の届出も入れる（決まりの形。除くのは、参考の列だけ）。"""
    t = texts(w)
    since, told = whole_from(t), filed(w, t)
    mark = signed(t) & (bids | (t["Bid"] != H.BID).to_numpy(dtype=bool))
    return after(w, _known(told, mark & (since is not None)), _known(told, np.ones(len(t), dtype=bool)), HOLD_PROPOSAL, ALL, since=0 if since is None else w.first(since.ordinal))


def owners(name: str) -> set[str]:
    """その名前が当たる、一覧の株主（一覧に無ければ、空。当たるかどうかは W6.is_activist と同じ）。"""
    n = W6.norm(name)
    return {owner for x, owner in OWNERS.items() if x in n} | ({n} & set(map(W6.norm, W6.EXACT)))


@once
def new_large(w: World) -> pd.DataFrame:
    """新しい大量保有報告書（変更・訂正は除く。見分け方は W6 と同じ。出た順）と、一覧の名前の株主がいるか（active）。

    first ＝ 数え始める月から後で、その株主 × その会社の、最初の届出（W6 の「最初の 1 回だけ」。一覧の株主が何人もいれば、1 人でも初めてなら）。
    """
    t = w.whole("large", "Code", "SubDate", "SubTime", "DocTypeCode", "DocTitle", "Names")
    t = t[(t["DocTypeCode"] == NEW) & t["DocTitle"].map(W6.is_new_report).astype(bool)].sort_values(["SubDate", "SubTime"], kind="stable", ignore_index=True)
    who = [set().union(*map(owners, json.loads(names or "[]"))) for names in t["Names"]]
    seen, first = set(), []
    for code, day, names in zip(t["Code"], t["SubDate"], who, strict=True):
        new = {(code, x) for x in names} - seen if day >= ACTIVE_SINCE else set()
        seen |= new
        first.append(bool(new))
    return t.assign(active=[bool(x) for x in who], first=first)


def jm32(w: World) -> Plan:
    t = new_large(w)
    told = filed(w, t)
    return after(w, _known(told, t["first"].to_numpy(dtype=bool)), _known(told, np.ones(len(t), dtype=bool)), HOLD_ACTIVE, ALL, since=w.first(ACTIVE_SINCE))


def reform_refs(w: World, plan: Plan) -> dict[str, Plan]:
    cut = w.first(REFORM)
    part = lambda new: Plan(plan.form, [g for g in plan.groups if (g.b >= cut) == new])
    return {"大量保有の決まりが変わる前の版（2026-04 まで）": part(False), "大量保有の決まりが変わった後の版（2026-05 から）": part(True)}


def proposal_refs(w: World, plan: Plan) -> dict[str, Plan]:
    return reform_refs(w, plan) | {"会社を丸ごと買い取る人の届出（非公開化・完全子会社化が目的）を除いた版": jm31(w, bids=False)}


# --------------------------------------------------------------------------- 番号の表
PLANS: dict[int, Callable[[World], Plan]] = {15: jm15, 31: jm31, 32: jm32}
REFS: dict[int, Callable[[World, Plan], dict[str, Plan]]] = {31: proposal_refs, 32: reform_refs}


def plan(w: World, number: int) -> Plan:
    return PLANS[number](w)


def refs(w: World, number: int, of: Plan | None = None) -> dict[str, Plan]:
    """番号ごとの、参考の列（別の組の並び）。無ければ空。"""
    return REFS[number](w, of or plan(w, number)) if number in REFS else {}


__all__ = ["plan", "refs"]
