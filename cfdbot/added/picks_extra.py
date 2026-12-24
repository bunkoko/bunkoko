"""別に取るデータ（extra.py）を使って、暦のとおりに選ぶ番号（4〜6・26〜28・30・33）の選び方（docs/jquants_added.md 2.1・2.4）。

使うのは、どれも、選ぶ日 s の夜までに公表されていたものだけ。公表の遅れは、番号ごとに書く。
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
import pandas as pd

from .. import fins_events as F
from . import company as C
from . import world as W
from .picks import LEAST, SLOW, Plan, calendar, june, over, ranked, without
from .world import ALL, SMALL, World, once

ACCOUNTS = {"current assets": "ca", "current liabilities": "cl", "noncurrent liabilities": "ncl", "gross profit": "gp", "investment securities": "inv", "liabilities": "debt"}
HELD, REPORTED = 0.7, 0.6                   # 4: 投資有価証券のうち、数える割合・入れるのに要る、書いてある会社の割合（どの年も）
ENOUGH, ITEMS = 7, 9                        # 6: 数えられる項目がこれに満たない会社は、選ばない・全部の項目の数（9 分の 7 以上）
TOLD, FRESH = 2, 15                         # 26: 残りの日から公表まで・使う残りの、いちばん古い日（どちらも営業日の数）
SIZES = np.array([0, 1, 1, 2, 3])           # 26: 規模の番号 → くらべる大きさの組（Core30 と Large70／Mid400／それより小さい）
LARGE_SHORT = 0.005                         # 27: 0.5%
CANCELLED = "取消|取り消|取下|取り下|撤回"      # 27: 前の報告を取り消す記録の、書き込みの言葉
# 27: 点検で、書き込みに出てくる数を数える言葉（書き込みには会社の名前も入るので、この言葉だけを出す）
NOTE_WORDS = (*CANCELLED.split("|"), "訂正", "修正", "誤", "再提出", "再報告", "差替", "差し替", "削除", "無効", "重複", "二重", "合算", "合計", "共同", "変更", "遅延", "未満", "該当",
              "再IN", "義務", "消失", "発生")
LATELY, USUAL = (20, 15), (120, 90)         # 28: 見る営業日の数と、要る記録の数
REPORT_OLD = 400                            # 30・33: 年の報告書を使わなくなる日数
HALF = 0.5                                  # 30: いちばん大きい株主の持ち分
HOLDERS = ("Report", "Largest", "SecondLargest")                               # 33: 会社自身・いちばん大きい子会社・2 番目の子会社


# --------------------------------------------------------------------------- 文字の表 → 数字
def numbers(text: pd.Series) -> np.ndarray:
    return pd.to_numeric(text, errors="coerce").to_numpy(dtype=float)


def day_of(text: pd.Series) -> np.ndarray:
    """日付の文字 → 1970-01-01 からの日数（読めなければ C.NEVER）。同じ日が多いので、種類ごとに 1 回だけ読む。"""
    at, kinds = pd.factorize(text.fillna(""))
    return C._day(C._dates(pd.Series(kinds, dtype=object)))[at]


def row_of(w: World, text: pd.Series) -> np.ndarray:
    """日付の文字 → 営業日の行（営業日でなければ −1）。"""
    days = day_of(text)
    r = C.rows_of(w.index, days)
    inside = (r >= 0) & (r < len(w.index))
    here = (w.index[np.where(inside, r, 0)] - pd.Timestamp(0)).days.to_numpy()
    return np.where(inside & (here == days), r, -1)


# --------------------------------------------------------------------------- くわしい決算（JM-4〜6）
@lru_cache(maxsize=None)
def account(name: str) -> str | None:
    """科目の名前（英語）→ 使う 6 つのどれか。会計の決まりを示す言葉（かっこの中・「 - 」の後）と、書き方の違いは見ない。"""
    x = unicodedata.normalize("NFKC", str(name)).lower()
    x = re.sub(r"\([^)]*\)", " ", x).split(" - ")[0].replace("non-current", "noncurrent")
    return ACCOUNTS.get(" ".join(w for w in x.split() if w != "total"))


def accounts(fs: dict[str, str]) -> dict[str, float]:
    """1 つの書類の、使う科目の金額。同じ科目に 2 つ以上あれば、大きいほう。固定負債の科目が無ければ、負債 − 流動負債。"""
    out = dict.fromkeys(ACCOUNTS.values(), float("nan"))
    for name, text in fs.items():
        key = account(name)
        if key:
            out[key] = float(np.fmax(_amount(text), out[key]))                    # 片方が空なら、数字のあるほう
    if out["ncl"] != out["ncl"]:
        out["ncl"] = out["debt"] - out["cl"]
    return out


def _amount(text) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return float("nan")


@dataclass
class Books:
    """くわしい決算の科目。どれも company.docs と同じ並び（会社と、開示の番号で結ぶ。無い書類と、いちばん後ろの「書類なし」は欠け）。"""

    rows: dict[str, np.ndarray]             # 科目 → 金額
    rule: np.ndarray                        # 会計の決まり（書類の種類の、最後の言葉。JP・IFRS・US など。くわしい決算の無い書類は ""）
    names: Counter                          # 科目の名前 → 書類の数（点検に出す）


@once
def books(w: World) -> Books:
    d, t = w.company.docs, w.whole("details", "Code", "DiscNo", "DocType", "FS")
    at = dict(zip(zip(w.codes.get_indexer(t["Code"]).tolist(), t["DiscNo"], strict=True), range(len(t)), strict=True))
    out = Books({k: np.full(len(d["j"]), np.nan) for k in ACCOUNTS.values()}, np.full(len(d["j"]), "", dtype=object), Counter())
    kinds, texts = t["DocType"].to_numpy(dtype=object), t["FS"].to_numpy(dtype=object)
    for i in np.flatnonzero(d["kind"] == C.ANNUAL):
        k = at.get((int(d["j"][i]), d["no"][i]))
        if k is None:
            continue
        fs, out.rule[i] = json.loads(texts[k] or "{}"), kinds[k].rsplit("_", 1)[-1]
        out.names.update(fs.keys())
        for name, x in accounts(fs).items():
            out.rows[name][i] = x
    return out


def spare(w: World, s: int, a: dict[str, np.ndarray], held: bool = False) -> np.ndarray:
    """（流動資産〈held なら、投資有価証券の 7 割も〉− 負債）÷ 時価総額。負債と総資産は、同じ本決算の書類の値。流動資産が総資産より多い会社は、空。"""
    k = w.company.as_of(s)
    v, i = k.v, k.at["year0"]
    near = a["ca"][i] + (HELD * np.nan_to_num(a["inv"][i]) if held else 0)
    return np.where(a["ca"][i] <= v["year_ta"], over(near - (v["year_ta"] - v["year_eq"]), v["cap"]), np.nan)


def reported(w: World, a: dict[str, np.ndarray]) -> dict[int, float]:
    """JM-4 の選ぶ年ごとの、投資有価証券の科目がある会社の割合（流動資産のある、対象の会社の中で）。"""
    out = {}
    for s in june(w, 2009):
        i = w.company.as_of(s).at["year0"]
        on = w.target(s + 1, SMALL, finance=False) & np.isfinite(a["ca"][i])
        if on.any():
            out[w.index[s].year] = float(np.isfinite(a["inv"][i][on]).mean())
    return out


def with_shares(w: World) -> bool:
    """JM-4 に、投資有価証券を足すか。書いてある会社が、1 年でも 6 割に届かなければ、全部の年で入れない。"""
    return min(reported(w, books(w).rows).values(), default=0.0) >= REPORTED


def jm4(w: World) -> Plan:
    a, held = books(w).rows, with_shares(w)
    return calendar(w, june(w, 2009), 12, ranked(w, SMALL, lambda s: spare(w, s, a, held), finance=False))


def jm5(w: World) -> Plan:
    a = books(w).rows

    def pick(s, held):
        on, x = w.target(s + 1, SMALL, finance=False, median=3e6, traded=50), spare(w, s, a)
        pool = on & np.isfinite(x)
        return on, pool, W.top(x, pool, max(int((pool & (x > 1)).sum()), LEAST))  # 1 より大きい会社の全部（20 社に満たなければ、20 社まで）
    return calendar(w, june(w, 2009), 12, pick)


def jm5_refs(w: World, plan: Plan) -> dict[str, Plan]:
    a = books(w).rows
    return {"時価総額が、（流動資産 − 負債）の 3 分の 2 より小さい会社だけの版": without(plan, w, lambda s, pool: ~(spare(w, s, a) > 1.5))}


def nine(w: World, s: int, a: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """本決算の 9 つの項目（JM-6）の、あてはまる数と、数えられた数。前の年の数字や科目が無い項目は、数えない。"""
    k = w.company.as_of(s)
    v, now, was = k.v, k.at["year0"], k.at["year1"]

    def more(x: np.ndarray, y: np.ndarray | float, than: bool = True) -> np.ndarray:
        """x が y より大きいか（than=False なら、大きくないか）。どちらかが無ければ、欠け。"""
        return np.where(np.isfinite(x) & np.isfinite(y), (x > y) == than, np.nan)
    ta, before = v["year_ta"], v["before_ta"]
    items = np.array([
        more(v["np"], 0), more(v["cfo"], 0), more(over(v["np"], ta), over(v["before_np"], before)), more(v["cfo"], v["np"]),
        more(over(a["ncl"][now], ta), over(a["ncl"][was], before), False), more(over(a["ca"][now], a["cl"][now]), over(a["ca"][was], a["cl"][was])),
        more(v["g_shares"], 0.01 + W.TINY, False), more(over(a["gp"][now], v["sales"]), over(a["gp"][was], v["before_sales"])),
        more(over(v["sales"], ta), over(v["before_sales"], before))])
    return np.nansum(items, axis=0).astype(int), np.isfinite(items).sum(axis=0)


def cheap_fifth(w: World, s: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """JM-6 の、対象・仲間・純資産 ÷ 時価総額 の高いほうの 20%（純資産は、いちばん新しい本決算の値）。"""
    v = w.company.as_of(s).v
    on, x = w.target(s + 1, ALL, finance=False), over(v["year_eq"], v["cap"])
    pool = on & np.isfinite(x)
    return on, pool, W.top(x, pool, W.share(pool.sum(), 20))


def jm6(w: World) -> Plan:
    a = books(w).rows

    def pick(s, held):
        on, pool, cheap = cheap_fifth(w, s)
        hits, counted = nine(w, s, a)
        return on, pool, cheap & (counted >= ENOUGH) & (hits * ITEMS >= counted * ENOUGH)
    return calendar(w, june(w, 2010), 12, pick)


def jm6_refs(w: World, plan: Plan) -> dict[str, Plan]:
    groups = []
    for g in plan.groups:
        cheap = cheap_fifth(w, g.b - 1)[2][g.pool]
        groups.append(replace(g, pool=g.pool[cheap], pick=g.pick[cheap]))
    return {"くらべる相手を、安い 20% の全部に替えた版": Plan(plan.form, groups)}


# --------------------------------------------------------------------------- JM-26
@once
def margin(w: World) -> dict[int, np.ndarray]:
    """週の最後の営業日の行 → 会社ごとの、信用買いの残り（記録が無ければ欠け）。"""
    out: dict[int, np.ndarray] = {}
    for t in w.pieces("margin"):
        r, j, x = row_of(w, t["Date"]), w.codes.get_indexer(t["Code"]), numbers(t["LongVol"])
        for day in np.unique(r[r >= 0]):
            on = (r == day) & (j >= 0)
            out.setdefault(int(day), np.full(len(w.codes), np.nan))[j[on]] = x[on]
    return dict(sorted(out.items()))


def remaining(w: World, s: int) -> tuple[np.ndarray, np.ndarray]:
    """s の夜に分かっている、いちばん新しい信用買いの残りと、その日の行（無ければ −1）。

    コードの使い回しは、見分けなくてよい: 対象の会社は、直近 60 営業日のほとんどに売買があるので、FRESH 日のうちに、別の会社に替わっていることは無い。
    """
    left, seen = np.full(len(w.codes), np.nan), np.full(len(w.codes), -1)
    for r, x in margin(w).items():                                                # 古い週から重ねる。次の週の 2 番目の営業日の夕方に公表される
        if s - FRESH <= r <= s - TOLD:
            have = np.isfinite(x)
            left[have], seen[have] = x[have], r
    return left, seen


def jm26(w: World) -> Plan:
    cols = np.arange(len(w.codes), dtype=np.int64)

    def pick(s, held):
        left, seen = remaining(w, s)
        ok = (seen >= 0) & (w.company.splits.between(cols, seen, np.full(len(cols), s))[1] == 0)
        on, mark = w.target(s + 1, ALL), np.where(ok, over(left, w.company.as_of(s).v["shares"]), np.nan)
        size, pool = SIZES[w.lists.size[w.lists.use[s + 1]]], on & np.isfinite(mark)
        return on, pool, np.logical_or.reduce([W.sell_line(-mark, pool & (size == k), held) for k in (1, 2, 3)])      # 20% も、売る線 40% も、同じ大きさの会社の中で
    return calendar(w, w.ends("2012-02"), 1, pick, line=True, keep=True)


# --------------------------------------------------------------------------- JM-27
@once
def shorts(w: World) -> dict[str, np.ndarray | dict]:
    """空売りの報告の 1 行ずつ: who（会社と、報告した人）・calc（計算の日）・disc（公表の日）・share（割合。読めなければ欠け）・gone（取り消しの記録か）。

    notes ＝ 書き込み（数字は 0 にそろえる）→ 報告の数と、書いた人の番号（点検に出す）。
    """
    names: dict[str, int] = {}
    parts, notes = [], {}
    for t in w.pieces("shorts"):
        t = t.fillna("")
        who, kinds = pd.factorize(t["SSName"] + "\n" + t["DICName"] + "\n" + t["FundName"])
        ids = np.array([names.setdefault(k, len(names)) for k in kinds], dtype=np.int64)
        j, x = w.codes.get_indexer(t["Code"]), numbers(t["ShrtPosToSO"])
        got = np.column_stack([j, ids[who], day_of(t["CalcDate"]), day_of(t["DiscDate"]), t["Notes"].str.contains(CANCELLED)]).astype(np.int64)
        parts.append((got[j >= 0], x[j >= 0]))
        said = np.flatnonzero(t["Notes"] != "")
        for text, i in zip(t["Notes"].to_numpy()[said], ids[who][said], strict=True):
            n, people = notes.setdefault(re.sub(r"\d", "0", unicodedata.normalize("NFKC", text).strip()), (0, set()))
            notes[re.sub(r"\d", "0", unicodedata.normalize("NFKC", text).strip())] = (n + 1, people | {int(i)})
    a, x = (np.concatenate(p) for p in zip(*parts, strict=True)) if parts else (np.zeros((0, 5), dtype=np.int64), np.zeros(0))
    order = np.lexsort((np.nan_to_num(x, nan=-1), a[:, 3], a[:, 2], a[:, 1], a[:, 0]))      # 会社 → 報告した人 → 計算の日 → 公表の日 → 割合（読めないものが先）
    a, x = a[order], x[order]
    return {"j": a[:, 0], "who": a[:, 1], "calc": a[:, 2], "disc": a[:, 3], "gone": a[:, 4] == 1, "share": x, "notes": notes}


def short_line(share: np.ndarray) -> float:
    """「0.5% 以上」の線を、割合の書き方（0.005 か、0.5 か）に合わせる。どちらとも言えないときは、点検で止まる（5 章）。"""
    share = share[np.isfinite(share)]
    return LARGE_SHORT if not len(share) or np.median(share) < 0.05 else LARGE_SHORT * 100


def lately(w: World, t: dict[str, np.ndarray], s: int) -> np.ndarray:
    """s の夜までに公表されていて、計算の日が（暦の）1 年より前ではない報告。"""
    return (t["disc"] <= today(w, s)) & (t["calc"] >= (w.index[s] - pd.DateOffset(years=1) - pd.Timestamp(0)).days)


def shorted(t: dict[str, np.ndarray], on: np.ndarray, line: float) -> np.ndarray:
    """on の報告を見て、大口の空売りが入っている会社の番号。いちばん新しい報告の割合が読めなければ、入っていないとみる。"""
    j, who, calc, disc, gone, share = (t[k][on] for k in ("j", "who", "calc", "disc", "gone", "share"))
    if not len(j):
        return np.zeros(0, dtype=np.int64)
    person = np.append(True, (j[1:] != j[:-1]) | (who[1:] != who[:-1]))
    same = np.cumsum(person | np.append(True, calc[1:] != calc[:-1])) - 1         # 同じ会社・同じ人・同じ計算の日
    lost = np.full(same[-1] + 1, C.NEVER)
    np.maximum.at(lost, same[gone], disc[gone])
    use = ~gone & (disc >= lost[same])                                            # 取り消しの記録と、それより前に公表された記録は、両方とも使わない
    j, who, share = j[use], np.cumsum(person)[use], share[use]
    last = np.append(who[1:] != who[:-1], True)[:len(who)]                        # 報告した人ごとの、いちばん新しいもの
    return np.unique(j[last & (share >= line)])


def jm27(w: World) -> Plan:
    t = shorts(w)
    line = short_line(t["share"])

    def pick(s, held):
        on = w.target(s + 1, ALL)
        return on, on, on & ~W.mask(shorted(t, lately(w, t, s), line), len(on))
    return calendar(w, w.ends("2013-12"), 1, pick, keep=True)


# --------------------------------------------------------------------------- JM-28
@once
def buying(w: World) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """日 × 会社の、信用の新しい買いの代金・買いの代金の合計・記録の有る無し。"""
    shape = (len(w.index), len(w.codes))
    new, every, have = np.zeros(shape, np.float32), np.zeros(shape, np.float32), np.zeros(shape, dtype=bool)
    for t in w.pieces("breakdown"):
        r, j = row_of(w, t["Date"]), w.codes.get_indexer(t["Code"])
        fresh = numbers(t["MrgnBuyNewVa"])
        total = numbers(t["LongBuyVa"]) + fresh + numbers(t["MrgnBuyCloseVa"])
        on = (r >= 0) & (j >= 0) & np.isfinite(total)
        new[r[on], j[on]], every[r[on], j[on]], have[r[on], j[on]] = fresh[on], total[on], True
    return new, every, have


def jm28(w: World) -> Plan:
    new, every, have = buying(w)

    def part(s: int, z: int, days: int, least: int) -> np.ndarray:
        """z の行までの days 営業日の、信用の新しい買いの割合（合計どうし。記録が least 日以上ある会社だけ）。

        コードの使い回し（60 営業日より長い空きの後）があると、前の会社の記録を足しても、least 日には届かない。
        """
        rows = slice(max(z - days + 1, 0), max(z + 1, 0))
        total = lambda x: x[rows].sum(axis=0, dtype=float)                        # 記録の無い所は 0
        return np.where(have[rows].sum(axis=0) >= least, over(total(new), total(every)), np.nan)
    return calendar(w, w.ends("2015-10"), 3, ranked(w, ALL, lambda s: part(s, s, *LATELY) - part(s, s - LATELY[0], *USUAL), low=True), **SLOW)


# --------------------------------------------------------------------------- 年の報告書（JM-30・33）
def told_on(days: pd.Series, times: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """出た日（20 時より後なら、次の日）と、時刻（その日の 0 時からの秒。無ければ、その日の終わり）。"""
    day, sec = day_of(days), F.seconds(times.fillna("")).to_numpy(dtype=float)
    return np.where((sec > C.LATE) & (day > C.NEVER), day + 1, day), np.where(np.isfinite(sec), sec, 86400.0)


def filings(w: World, name: str, *cols: str) -> pd.DataFrame:
    """年の報告書の表。j ＝ 会社・day ＝ 出た日（late ＝ 20 時より後で、次の日に回した）・per ＝ 決算期の終わりの月。会社ごとに、出た順に並べる。"""
    t = w.whole(name, "DocId", "Code", "SubDate", "SubTime", "PerEn", *cols)
    day, sec = told_on(t["SubDate"], t["SubTime"])
    t = t[["DocId", *cols]].assign(j=w.codes.get_indexer(t["Code"]), day=day, sec=sec, late=day != day_of(t["SubDate"]), per=C._month(day_of(t["PerEn"])))
    return t[(t["j"] >= 0) & (t["day"] > C.NEVER)].sort_values(["j", "day", "sec", "DocId"], kind="stable").reset_index(drop=True)


def today(w: World, s: int) -> int:
    return (w.index[s] - pd.Timestamp(0)).days


def newest(w: World, t: pd.DataFrame, s: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """s の夜までに出た報告書の全部と、会社ごとの、いちばん新しいもの（REPORT_OLD 日より前に出たものは、除く）。"""
    known = t[t["day"] <= today(w, s)]
    last = known.drop_duplicates("j", keep="last")
    return known, last[last["day"] >= today(w, s) - REPORT_OLD]


@lru_cache(maxsize=None)
def plain(name: str) -> str:
    """会社の名前を、くらべる形にする（文字の幅をそろえ、空白・株式会社・（株）・（常任代理人 …）を取る。言葉の中に空白や改行があることがあるので、空白を先に）。"""
    return re.sub(r"\(常任代理人.*|\(株\)|株式会社", "", re.sub(r"\s", "", unicodedata.normalize("NFKC", str(name))))


def children(w: World, t: pd.DataFrame, s: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """会社ごとの、大株主の表がある・いちばん大きい株主が半分以上を持っている・その株主が上場している会社。対象かどうかは見ない。"""
    known, last = newest(w, t, s)
    rows = known[known["DocId"].isin(last["DocId"])]
    rows = rows[rows["HldrName"] != ""]
    j, half = rows["j"].to_numpy(), numbers(rows["ShsRatio"]) >= HALF
    li, m = w.lists, int(w.month[s])
    past = np.flatnonzero((li.months > m - 12) & (li.months <= m))                # s までの 12 か月の、月末の一覧
    names = {plain(x) for k in past for x in li.name[k][li.listed[k]]} - {""}
    own = [{plain(x) for x in li.name[past, i]} for i in j]
    listed = np.array([x in names and x not in mine for x, mine in zip(map(plain, rows["HldrName"]), own, strict=True)], dtype=bool)
    return tuple(W.mask(np.unique(j[on]), len(w.codes)) for on in (np.ones(len(j), dtype=bool), half, half & listed))


@once
def holders(w: World) -> pd.DataFrame:
    return filings(w, "holders", "HldrName", "ShsRatio")


def jm30(w: World) -> Plan:
    t = holders(w)

    def pick(s, held):
        on = w.target(s + 1, ALL)
        have, _, matched = children(w, t, s)
        return on, on & have, on & matched
    return calendar(w, w.ends("2016-07", months=(7,)), 12, pick)


@once
def crossed(w: World) -> pd.DataFrame:
    """持ち合いの表。n・v ＝ 上場している株の、銘柄の数と帳簿の額の合計・have ＝ 数字のある欄の組み合わせ（1 ＝ 会社自身・2・4）・eq ＝ 同じ決算期の本決算の純資産。"""
    t = filings(w, "cross", *(f"{h}_{x}" for h in HOLDERS for x in "nv"))
    n, v, have = np.zeros(len(t)), np.zeros(len(t)), np.zeros(len(t), dtype=np.int64)
    for i, h in enumerate(HOLDERS):
        many, worth = numbers(t[f"{h}_n"]), numbers(t[f"{h}_v"])
        worth = np.where((many == 0) & ~np.isfinite(worth), 0, worth)             # 1 つも持っていないなら、額の欄が空でも 0
        on = np.isfinite(many) & np.isfinite(worth)
        n, v, have = n + np.where(on, many, 0), v + np.where(on, worth, 0), have + (on << i)
    d = w.company.docs
    docs = pd.DataFrame({"j": d["j"], "per": C._month(d["fy_end"]), "eq": d["eq"], "eq_day": d["day"]})[d["kind"] == C.ANNUAL].drop_duplicates(["j", "per"])
    return t[["DocId", "j", "day", "late", "per"]].assign(n=n, v=v, have=have).merge(docs, on=["j", "per"], how="left")


def holdings(w: World, t: pd.DataFrame, s: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """会社ごとの、持ち合いの額 ÷ 純資産（2 年で同じ欄に数字のある会社だけ。ほかは欠け）・銘柄の数を減らしたか・2 年で同じ欄に数字があるか・片方の年だけ空の欄があるか・
    会社自身の欄が、2 年とも空か。"""
    known, last = newest(w, t, s)
    before = known.drop_duplicates(["j", "per"], keep="last")[["j", "per", "n", "have"]].rename(columns={"n": "n0", "have": "have0"})
    x = last.assign(per=last["per"] - 12).merge(before, on=["j", "per"], how="inner")
    same = ((x["have"] == x["have0"]) & (x["have"] % 2 == 1)).to_numpy()          # 会社自身の欄が空なら、くらべない
    j, m = x["j"].to_numpy(), len(w.codes)
    ratio = np.full(m, np.nan)
    ratio[j] = np.where(same & (x["eq_day"] <= today(w, s)).to_numpy(), over(x["v"].to_numpy(), x["eq"].to_numpy()), np.nan)
    return ratio, *(W.mask(j[np.asarray(on)], m) for on in (x["n"] < x["n0"], same, x["have"] != x["have0"], (x["have"] == x["have0"]) & (x["have"] % 2 == 0)))


def jm33(w: World) -> Plan:
    t = crossed(w)

    def pick(s, held):
        ratio, less, *_ = holdings(w, t, s)
        on = w.target(s + 1, ALL, finance=False)
        pool = on & np.isfinite(ratio)
        return on, pool, _third(ratio, pool) & less
    return calendar(w, w.ends("2021-07", months=(7,)), 12, pick)


def _third(x: np.ndarray, pool: np.ndarray) -> np.ndarray:
    return W.top(x, pool, int(pool.sum() / 3 + 0.5))


def jm33_refs(w: World, plan: Plan) -> dict[str, Plan]:
    t, out = crossed(w), Plan(plan.form)
    for s in w.ends("2021-07", months=(7,)):
        ratio, less, *_ = holdings(w, t, s)
        g = next((g for g in plan.groups if g.b == s + 1), None)
        if g is not None:
            pool = W.mask(g.pool, len(w.codes))
            keep = _third(ratio, pool) & ~less
            if keep.sum() >= LEAST:
                out.groups.append(replace(g, pick=keep[g.pool]))
    return {"持ち合いは多いが、数を減らしていない会社の版": out}


# --------------------------------------------------------------------------- 番号の表
PLANS: dict[int, Callable[[World], Plan]] = {4: jm4, 5: jm5, 6: jm6, 26: jm26, 27: jm27, 28: jm28, 30: jm30, 33: jm33}
REFS: dict[int, Callable[[World, Plan], dict[str, Plan]]] = {5: jm5_refs, 6: jm6_refs, 33: jm33_refs}


def plan(w: World, number: int) -> Plan:
    return PLANS[number](w)


def refs(w: World, number: int, of: Plan | None = None) -> dict[str, Plan]:
    """番号ごとの、参考の列（別の組の並び）。無ければ空。"""
    return REFS[number](w, of or plan(w, number)) if number in REFS else {}


__all__ = ["plan", "refs"]
