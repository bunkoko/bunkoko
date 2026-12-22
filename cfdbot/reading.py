"""読み方の材料（docs/reading_aids.md。計算する前に決めたもの）。

判定はしない・試した数に入れない・今までの判定も、登録済みの決まりも書き換えない。使うのは、文書に書いてある数字だけ（値段は使わない）。

SM-5   今までの結果を、まとめて割り引く（見えた強さのうち、どれくらいが本物か）
SM-1   順番待ちの検証が、どれくらいの強さなら見分けられるか
SM-3① 先の記録を何度も読むと、効き目が無くても、良い言葉がいくつ出るか

「強さ」は、1 年の儲け ÷ 1 年のふれ（年のシャープ）。
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from .agents.evaluator import CUSUM_H, cusum_k

_N = NormalDist()
phi, phi_inv = _N.cdf, _N.inv_cdf

T_MIN = 1.65                                   # 判定の線（1 回目として。全期間・後半とも）
PATHS, SEED = 200_000, 20261222
# SM-5: 本当の強さの散らばり方（0 から良い側へ・0 から悪い側へ広がる、幅の違う半分の山を、8 つずつ混ぜた形）
WIDTHS = (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2)
ROUNDS = 400                                   # 割合を合わせるくり返しの回数（全部を等しく始める）
# SM-3 の①
YEAR_DAYS, MONTH_DAYS, WEEK_DAYS = 252, 21, 5  # 台帳のまねの、1 年・1 か月・1 週の日の数
CRYPTO_YEAR = 250 / 365                        # 暗号資産の記録の、初めの読みまでの年数（毎日動く市場）


# --------------------------------------------------------------------------- SM-5
def strength(t: float | None, sharpe: float | None, psr: float | None, years: float | None) -> float | None:
    """見えた強さ。t 値 → 「シャープが 0 を超える確率」（%）→ シャープの順に、書いてあるものから出す。年数が無ければ None。

    確率を先に見るのは、先物の日足のシャープが、数え方のくせで 1 割ほど大きく書いてあるため（docs/todo.md の 30。確率のほうは、くせが無い）。
    """
    if not years or years <= 0:
        return None
    if t is not None:
        return float(t) / float(np.sqrt(years))
    if psr is not None and 0 < psr < 100:                                                              # 0% や 100% に丸めてあれば、使えない
        return phi_inv(psr / 100) / float(np.sqrt(years))
    return None if sharpe is None else float(sharpe)


def votes(groups) -> list[float]:
    """似た検証のまとまりごとに 1 票（まとまりの中で、等しく分ける）。"""
    groups = list(groups)
    return [1.0 / groups.count(g) for g in groups]


_PHI, _TOP = np.vectorize(phi, otypes=[float]), np.vectorize(_N.pdf, otypes=[float])


def _hills(seen, years) -> tuple[np.ndarray, np.ndarray]:
    """検証 × 山（良い側 8 つ・悪い側 8 つ）の、見えた強さの出やすさと、その山だったときの、本当の強さの平均。"""
    seen, luck = np.asarray(seen, dtype=float)[:, None], 1.0 / np.asarray(years, dtype=float)[:, None]
    var = np.square(WIDTHS)[None, :] + luck
    keep = np.square(WIDTHS)[None, :] / var
    mid, sd = keep * seen, np.sqrt(keep * luck)
    up, down, top = np.maximum(_PHI(mid / sd), 1e-300), np.maximum(_PHI(-mid / sd), 1e-300), _TOP(mid / sd)
    like = 2 * np.exp(-0.5 * seen**2 / var) / np.sqrt(2 * np.pi * var)
    return np.maximum(np.hstack([like * up, like * down]), 1e-300), np.hstack([mid + sd * top / up, mid - sd * top / down])


def fit(seen, years, votes=None) -> np.ndarray:
    """本当の強さの散らばり方（16 の山の割合）を、全部の結果から見積もる。votes は、検証ごとの重み（無ければ、どれも 1）。

    良い側と悪い側の割合を別々に決めるのは、大負けの多くが、運ではなく、必ず払うコストのためだから。左右同じ形の山にすると、
    大負けに合わせて広がった分だけ「良い側の、とても大きな強さ」もありうることになり、良く見えたものを、ほとんど割り引かなくなる。
    """
    like, _ = _hills(seen, years)
    votes = np.ones(len(like)) if votes is None else np.asarray(votes, dtype=float)
    w = np.full(like.shape[1], 1.0 / like.shape[1])
    for _ in range(ROUNDS):
        r = like * w
        w = votes @ (r / r.sum(axis=1, keepdims=True)) / votes.sum()
    return w


def discount(prior: np.ndarray, seen, years) -> np.ndarray:
    """割り引いた強さ（本当の強さの、見込みの平均）。"""
    like, mean = _hills(seen, years)
    r = like * prior
    return (r * mean).sum(axis=1) / r.sum(axis=1)


# --------------------------------------------------------------------------- SM-1
def _part(rng: np.random.Generator, n: int, monthly: float, paths: int) -> tuple[np.ndarray, np.ndarray]:
    """n か月の平均と、平均からのずれの 2 乗の合計（月は独立の正規、標準偏差 1）。"""
    return rng.normal(monthly, 1.0 / np.sqrt(n), paths), rng.chisquare(n - 1, paths)


def _join(n1: int, a: tuple, n2: int, b: tuple) -> tuple[np.ndarray, np.ndarray]:
    n = n1 + n2
    return (n1 * a[0] + n2 * b[0]) / n, a[1] + b[1] + n1 * n2 / n * (a[0] - b[0]) ** 2


def _t(n: int, part: tuple) -> np.ndarray:
    return part[0] / np.sqrt(part[1] / (n - 1) / n)


def pass_share(n1: int, n2: int, strength: float, paths: int = PATHS, seed: int = SEED) -> float:
    """本当の強さが strength のとき、判定の条件 ①〜③（前半・後半ともプラス、後半と全期間の t 値が 1.65 以上）を通る割合。"""
    rng, monthly = np.random.default_rng(seed), strength / np.sqrt(12)
    a, b = _part(rng, n1, monthly, paths), _part(rng, n2, monthly, paths)
    ok = (a[0] > 0) & (b[0] > 0) & (_t(n2, b) >= T_MIN) & (_t(n1 + n2, _join(n1, a, n2, b)) >= T_MIN)
    return float(ok.mean())


@cache
def needed(n1: int, n2: int, share: float) -> float:
    """通る割合が share になる強さ（0.0002 きざみまで）。"""
    lo, hi = 0.0, 8.0
    for _ in range(15):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if pass_share(n1, n2, mid) < share else (lo, mid)
    return (lo + hi) / 2


def second_look(n1: int, n2: int, t_full: float | None, t_later: float, truth: float, same: float, drop: float, paths: int = PATHS, seed: int = SEED) -> float:
    """同じ期間を、会社を入れ替えてもう一度見たときに、条件 ①〜③ を通る割合の見当（3.2）。

    truth は、元の検証の本当の強さ（年。0 なら、元の良い成績は全部、運）。same は、前の成績と新しい成績の、月ごとの動きの相関（元の運の、この分だけがもう一度出る）。
    drop は、強さ（年）の下がり方（消えた会社を入れた分）。t_full が None なら、前半はまっさらな期間（下がり方は当てはめない）。
    """
    n, rng = n1 + n2, np.random.default_rng(seed)

    def again(seen: float, months: int) -> np.ndarray:
        return same * seen + ((1 - same) * truth - drop) * np.sqrt(months / 12) + np.sqrt(1 - same**2) * rng.standard_normal(paths)

    if t_full is None:
        a = truth * np.sqrt(n1 / 12) + rng.standard_normal(paths)
    else:
        a = again((t_full * np.sqrt(n) - t_later * np.sqrt(n2)) / np.sqrt(n1), n1)                     # 前半だけの t 値（ふれが同じとして）
    b = again(t_later, n2)
    whole = (a * np.sqrt(n1) + b * np.sqrt(n2)) / np.sqrt(n)
    return float(((a > 0) & (b >= T_MIN) & (whole >= T_MIN)).mean())


# --------------------------------------------------------------------------- SM-3 の①
def reads(at: tuple[int, ...], strength: float, bar: float = 1.0, per_year: int = 12, paths: int = PATHS, seed: int = SEED) -> dict:
    """at の時点ごとに、始めからの t 値が bar 以上（「続いている」）になる割合。first ＝ 初めの読み、last ＝ 最後の読み、any ＝ どこかの読み。"""
    rng, each = np.random.default_rng(seed), strength / np.sqrt(per_year)
    total, n, good = None, 0, []
    for k in at:
        part = _part(rng, k - n, each, paths)
        total = part if total is None else _join(n, total, k - n, part)
        n = k
        good.append(_t(n, total) >= bar)
    return {"first": float(good[0].mean()), "last": float(good[-1].mean()), "any": float(np.any(good, axis=0).mean())}


def bundle_reads(strength: float, paths: int = PATHS, seed: int = SEED) -> dict:
    """束ねた記録 B2（docs/bundle.md 5 章）: 12・24・36 か月で「続いている」（t 値 1.65 以上、前半・後半ともプラス）と、60 か月の決まりどおりの判定。"""
    rng, monthly = np.random.default_rng(seed), strength / np.sqrt(12)
    six = [_part(rng, 6, monthly, paths) for _ in range(10)]                                          # 6 か月ずつ 10 個 ＝ 60 か月

    def span(i: int, j: int) -> tuple:
        whole = six[i]
        for k in range(i + 1, j):
            whole = _join(6 * (k - i), whole, 6, six[k])
        return whole

    good = []
    for half in (1, 2, 3):
        a, b = span(0, half), span(half, 2 * half)
        good.append((a[0] > 0) & (b[0] > 0) & (_t(12 * half, span(0, 2 * half)) >= T_MIN))
    a, b = span(0, 5), span(5, 10)
    final = (a[0] > 0) & (b[0] > 0) & (_t(30, b) >= T_MIN) & (_t(60, span(0, 10)) >= T_MIN)
    return {"first": float(good[0].mean()), "last": float(good[-1].mean()), "any": float(np.any(good, axis=0).mean()), "final": float(final.mean())}


def ledger(strength: float, watch: bool, years: int = 3, paths: int = 20_000, seed: int = SEED) -> dict:
    """株の台帳（docs/agents.md 12.3）が、years 年のうちに閉じる割合。t 値 −1.0 未満（250・500・750 日）と、watch なら毎週の見張りも。"""
    rng = np.random.default_rng(seed)
    closed = np.zeros(paths, dtype=bool)
    months, s, k = [], np.zeros(paths), cusum_k()
    carry = np.zeros((paths, 0))
    for _ in range(years):
        day = rng.normal(strength / np.sqrt(YEAR_DAYS), 1.0, (paths, YEAR_DAYS)).astype(np.float32)
        months.append(day.reshape(paths, 12, MONTH_DAYS).sum(axis=2))
        m = np.concatenate(months, axis=1)
        closed |= m.mean(axis=1) / (m.std(axis=1, ddof=1) / np.sqrt(m.shape[1])) < -1.0
        if watch:
            run = np.concatenate([carry, day], axis=1)
            weeks = run.shape[1] // WEEK_DAYS
            week = run[:, : weeks * WEEK_DAYS].reshape(paths, weeks, WEEK_DAYS).sum(axis=2) / np.sqrt(WEEK_DAYS)
            carry = run[:, weeks * WEEK_DAYS:]
            for i in range(weeks):
                s = np.maximum(0.0, s + k - week[:, i])
                closed |= s > CUSUM_H
    return {"closed": float(closed.mean())}


def crypto_reads(strength: float, paths: int = PATHS, seed: int = SEED) -> dict:
    """暗号資産の記録（docs/crypto.md 6 章）: 250 日の後に読み、シャープが 0 に届かなければ、1 年ごとに、始めから通しで読み直す（3 回目まで）。"""
    gap = np.array([CRYPTO_YEAR, 1.0, 1.0])
    good = (strength * gap + np.random.default_rng(seed).standard_normal((paths, len(gap))) * np.sqrt(gap)).cumsum(axis=1) >= 0
    return {"first": float(good[:, 0].mean()), "any": float(good.any(axis=1).mean())}


def after(before: float, ratio: float) -> float:
    """良い言葉が出た後の見込み。before ＝ 出る前の見込み、ratio ＝ 良い言葉の、出やすさの比（本物なら出る割合 ÷ 効き目 0 で出る割合）。"""
    return before * ratio / (1 - before + before * ratio)


def count(shares) -> dict:
    """それぞれの割合で出る良い言葉の、合わせた数の見込みと、1 つ以上出る割合（別々に動くとして）。"""
    p = np.asarray(shares, dtype=float)
    return {"mean": float(p.sum()), "one": float(1.0 - np.prod(1.0 - p))}


# --------------------------------------------------------------------------- 材料の表（docs/reading_aids.md 2.2）
PAST = Path("docs") / "team_20261222" / "past_results.csv"
PICKED = "何通りも試して、良かったものを選んだ後の数字"                         # 割り引けない（見えた強さだけを出す）
AFTER = "同じデータの、良かった結果を見た後に作った形"                          # 物差し作りには使わないが、割り引いて並べる
MISSING = "数字が文書に残っていない"
NOT_STOCKS = ("EA の改良", "原油のキャリー", "2 つの商品の差", "市場をまたぐ機械学習", "広い市場のトレンド", "ニュース（商品の向き）", "暗号資産", "行き過ぎの回避", "資産のトレンド", "為替のキャリー")


def past(path) -> pd.DataFrame:
    """今までの結果の表に、見えた強さ（強さ）と、物差し作りに使うか（使う）を足す。"""
    t = pd.read_csv(path).set_index("記号")

    def number(x) -> float | None:
        return None if pd.isna(x) else float(x)

    s = [strength(number(a), number(b), number(c), number(d)) for a, b, c, d in t[["t値（全期間）", "シャープ（全期間）", "0を超える確率（%）", "年数"]].itertuples(index=False)]
    t["強さ"] = pd.Series([np.nan if x is None else x for x in s], index=t.index, dtype=float)
    t["使う"] = t["物差しに入れない理由"].isna()
    empty = list(t.index[t["使う"] & t["強さ"].isna()])
    if empty:
        raise ValueError(f"物差しに使う行なのに、強さを出せる数字が無い: {'・'.join(empty)}（{path}）")
    return t


def _good(t: pd.DataFrame) -> pd.Series:
    return t["強さ"] * np.sqrt(t["年数"]) >= T_MIN


def looked_good(table: pd.DataFrame, prior: np.ndarray) -> tuple[pd.DataFrame, pd.DataFrame]:
    """良く見えたもの（表に出てくる順）: 割り引いた強さを足した表と、選んだ後の数字（割り引けない）の表。"""
    good = table[_good(table) & (table["使う"] | (table["物差しに入れない理由"] == AFTER))].copy()
    good["割引"] = discount(prior, good["強さ"], good["年数"])
    return good, table[_good(table) & (table["物差しに入れない理由"] == PICKED)]


def yardsticks(table: pd.DataFrame) -> dict[str, dict]:
    """割り引きの物差しと、見方を変えた 3 つ（2.4）。"""
    use = table[table["使う"]]
    stocks = use[~use["まとまり"].isin(NOT_STOCKS)]
    empty = table[(table["物差しに入れない理由"] == MISSING) & table["年数"].notna()].assign(強さ=0.0)

    def one(rows: pd.DataFrame, good: pd.DataFrame, weights=None) -> dict:
        prior = fit(rows["強さ"], rows["年数"], weights)
        good = good[_good(good)]
        left = discount(prior, good["強さ"], good["年数"])
        return {"prior": prior, "rows": len(rows), "good": len(good), "seen": float(good["強さ"].mean()), "left": float(left.mean()),
                "share": float(left.mean() / good["強さ"].mean())}

    return {"もとの形": one(use, use), "㋐ 株と開示の検証だけ": one(stocks, stocks), "㋑ 数字の残っていない行を「強さ 0」として足す": one(pd.concat([use, empty]), use),
            "㋒ 似た検証は、まとまりごとに 1 票": one(use, use, votes(use["まとまり"]))}


# --------------------------------------------------------------------------- 順番待ちの 10 個（3 章）
@dataclass(frozen=True)
class Waiting:
    key: str
    name: str
    first: int                                 # 前半の月の数
    later: int                                 # 後半の月の数
    scatter: tuple[float, float]               # 1 年のふれ（%。低め・高め）
    near: str                                  # いちばん近い過去の結果（表の記号）
    again: tuple[float | None, float] | None = None                       # 同じ期間をもう一度見る検証の、元の t 値（全期間・後半）。S-E1 は後半だけ


WAITING = (Waiting("P1", "会社の癖", 42, 42, (6.7, 37.3), "J7"), Waiting("P2", "進捗率", 54, 55, (6.7, 37.3), "J7"), Waiting("P3", "同業の先の決算", 59, 59, (6.7, 37.3), "J7"),
           Waiting("J14", "自社株買いの残り", 59, 60, (10.0, 10.0), "wide:W3"), Waiting("S-M2", "M2 の確かめ直し", 96, 107, (6.1, 6.1), "short:M2", (2.47, 1.41)),
           Waiting("S-F1", "F1 の確かめ直し", 96, 107, (3.6, 3.6), "F1", (1.95, 0.81)), Waiting("S-E1", "E1 の確かめ直し", 99, 122, (6.7, 6.7), "E1", (None, 2.04)),
           Waiting("S-J7", "J7 の確かめ直し", 110, 111, (15.2, 37.3), "J7"), Waiting("S-M2b", "手で買う形の確かめ直し", 96, 107, (13.2, 13.2), "M2b", (2.11, 1.62)),
           Waiting("S-E1s", "小さい会社の E1", 110, 110, (6.7, 6.7), "E1"))
SAME, DROP = (0.95, 0.9, 0.8), (0.0, 0.15, 0.30)                           # 3.2: 元の成績との相関・強さの下がり方
UNSURE, AS_NOTHING = ("P1", "P2", "P3"), "S-J7"                            # 3.3: J7 の強さは当てにならない（P1〜P3 は低いほうを、S-J7 は両方を、効き目 0 で数える）
CLEAN = {"E1": 2.04}                                                       # E1 は、訂正の開示を除いた、同じ形の t 値（docs/agents.md 10.5）
HAND, PAID = "手元", "J-Quants"


def _cut(prior: np.ndarray, table: pd.DataFrame, key: str) -> tuple[float, float]:
    """過去の結果の、見えた強さと、割り引いた強さ。"""
    years = float(table.loc[key, "年数"])
    seen = CLEAN[key] / float(np.sqrt(years)) if key in CLEAN else float(table.loc[key, "強さ"])
    return seen, float(discount(prior, [seen], [years])[0])


def power(table: pd.DataFrame, prior: np.ndarray, paths: int = PATHS) -> tuple[list[dict], dict]:
    """10 個の見分ける力と、いくつ通る見込みか（手元の 4 個・J-Quants の 6 個。hope ＝ 見込み、zero ＝ 効き目が 1 つも無いとき。どちらも 低い数・高い数）。"""
    rows, total = [], {k: {"hope": np.zeros(2), "zero": np.zeros(2)} for k in (PAID, HAND)}
    for w in WAITING:
        seen, cut = _cut(prior, table, w.near)
        none = pass_share(w.first, w.later, 0.0, paths)
        r = {"key": w.key, "name": w.name, "months": w.first + w.later, "scatter": w.scatter, "near": f"{table.loc[w.near, 'まとまり']}（{w.near}）", "seen": seen, "cut": cut, "none": none, "zero": (none, none),
             "again": w.again, "half": None, "most": None, "if_seen": None, "if_cut": None, "range": None}
        if w.again:
            def nine(truth: float) -> tuple[float, float]:
                x = [second_look(w.first, w.later, *w.again, truth=truth, same=a, drop=b, paths=paths) for a in SAME for b in DROP]
                return min(x), max(x)

            r["range"], r["zero"] = nine(cut), nine(0.0)
            r["count"] = r["range"]
        else:
            r["half"], r["most"] = needed(w.first, w.later, 0.5), needed(w.first, w.later, 0.8)
            r["if_seen"], r["if_cut"] = (pass_share(w.first, w.later, x, paths) for x in (seen, cut))
            r["count"] = (none, none) if w.key == AS_NOTHING else (none if w.key in UNSURE else r["if_cut"], r["if_cut"])
        group = total[PAID if w.key.startswith("S-") else HAND]
        group["hope"] += r["count"]
        group["zero"] += r["zero"]
        rows.append(r)
    return rows, total


# --------------------------------------------------------------------------- 先の記録（4 章）
YEARS = (12, 24, 36)
NIGHTS, NIGHTS_A_YEAR = (250, 500, 750), 245
OVERNIGHT = -0.014 / 0.9 * float(np.sqrt(NIGHTS_A_YEAR))                   # J2 の見えた強さ（1 夜 −0.014%・ふれ 0.9%。docs/overnight.md 3 章）。割り引かない: マイナスは運ではなく、必ず払うコスト
BUNDLE = (0.5, 1.0)                                                        # B2 は選んだ後の束なので、見えた強さを使わない
REVIEW = (0.50, 0.64)                                                      # 120 日の見直し: コストを引いた後がちょうど 0 のとき・記録どおりのとき（docs/agents.md 12.1）
BEFORE_COST = {"M2 の帳": ("short:M2", 3.7 / 6.1, True), "E1 の帳": ("E1", 2.2 / 6.7, False)}      # 台帳はコストの前で数える。足し戻す強さと、毎週の見張りの有無
GOES_ON = "続いている"


def forward(table: pd.DataFrame, prior: np.ndarray, paths: int = PATHS) -> tuple[list[dict], dict]:
    """先の記録ごとの、良い言葉が出る割合（初めの読み・どこかの読み）と、効き目が 1 つも無いときに合わせていくつ出るか。効き目 0 ＝ コストを引いた後が、ちょうど 0。"""
    def pair(r: dict) -> tuple[float, float]:
        return r["first"], r["any"]

    def monthly(s: float) -> tuple[float, float]:
        return pair(reads(YEARS, s, paths=paths))

    def nightly(s: float) -> tuple[float, float]:
        return pair(reads(NIGHTS, s, per_year=NIGHTS_A_YEAR, paths=paths))

    def crypto(s: float) -> tuple[float, float]:
        return pair(crypto_reads(s, paths))

    def row(name: str, word: str, none, seen_strength=None, seen=None, cut_strength=None, cut=None) -> dict:
        return {"name": name, "word": word, "none": none, "seen_strength": seen_strength, "seen": seen, "cut_strength": cut_strength, "cut": cut}

    rows = []
    for name, key in (("手で買う形（m2_manual）", "M2b"), ("原油のキャリー C4", "CY-carry")):
        seen, cut = _cut(prior, table, key)
        rows.append(row(name, GOES_ON, monthly(0.0), seen, monthly(seen), cut, monthly(cut)))
    seen = _cut(prior, table, "J7")[0]
    rows += [row("決算をまたぐ J7", GOES_ON, monthly(0.0), seen, monthly(seen)), row("夜だけ持つ J2", GOES_ON, nightly(0.0), OVERNIGHT, nightly(OVERNIGHT)),
             row("束ねた記録 B2", GOES_ON, pair(bundle_reads(0.0, paths)), BUNDLE[1], pair(bundle_reads(BUNDLE[1], paths)), BUNDLE[0], pair(bundle_reads(BUNDLE[0], paths)))]
    seen = _cut(prior, table, "CR-C2-GMO")[0]
    rows += [row("暗号資産 BTC・ETH", "始めてよい", crypto(0.0), seen, crypto(seen)), row("ニュースの急増（geo_vol）", "先でも続いた", (0.10, 0.10)),
             row("株の台帳の 120 日の見直し", "プラスで、でたらめより上", (REVIEW[0],) * 2, None, (REVIEW[1],) * 2)]
    return rows, {"first": count([r["none"][0] for r in rows]), "any": count([r["none"][1] for r in rows])}


def ledgers(table: pd.DataFrame, prior: np.ndarray, paths: int = 20_000) -> list[dict]:
    """株の台帳が、3 年のうちに閉じる割合。before ＝ コストを引く前も 0、none ＝ コストを引くと、ちょうど 0、cut・seen ＝ 割り引いた・見えた強さが本当（コストの前の強さに直して）。"""
    out = []
    for name, (key, back, watch) in BEFORE_COST.items():
        seen, cut = (x + back for x in _cut(prior, table, key))
        r = {"name": name, "watch": watch, "none_strength": back, "cut_strength": cut, "seen_strength": seen}
        out.append(r | {k: ledger(s, watch, paths=paths)["closed"] for k, s in (("before", 0.0), ("none", back), ("cut", cut), ("seen", seen))})
    return out


# --------------------------------------------------------------------------- 報告
def _s(x: float, digits: int = 2) -> str:
    return f"{x:+.{digits}f}".replace("-", "−")


def _p(x: float | None) -> str:
    return "–" if x is None else f"{x * 100:.0f}%" if x >= 0.095 else f"{x * 100:.1f}%"


def _pair(x: tuple[float, float] | None) -> str:
    return "–" if x is None else f"{_p(x[0])}／{_p(x[1])}"


def _need(strength: float, scatter: tuple[float, float]) -> str:
    """通るのに要る儲け（年 %）と、強さ。"""
    lo, hi = (strength * x for x in scatter)
    return (f"年 {lo:.1f}%" if scatter[0] == scatter[1] else f"年 {lo:.0f}〜{hi:.0f}%") + f"（強さ {strength:.2f}）"


def _to(x: tuple[float, float]) -> str:
    """割合の、低い数〜高い数。"""
    return _p(x[0]) if _p(x[0]) == _p(x[1]) else f"{_p(x[0])}〜{_p(x[1])}"


def _many(x) -> str:
    """個数の、低い数〜高い数。"""
    lo, hi = (f"{v:.1f}" for v in x)
    return lo if lo == hi else f"{lo}〜{hi}"


def share_notes(shares: list[float]) -> list[str]:
    """残る割合の読み方（docs/reading_aids.md 2.5）。"""
    L = []
    if min(shares) <= 0.02:
        L += ["- **良く見えたものは、ほぼ全部、運だった見込み**（残る割合が 0 の近くか、それより小さい見方がある）"]
    if max(shares) - min(shares) > 0.2:
        return [*L, f"- **割り引き方は決めきれない**: 物差しの作り方で、残る割合が {min(shares) * 100:.0f}〜{max(shares) * 100:.0f}% と大きく違う。小さいほうも並べて読む"]
    return [*L, "- 4 つの見方が近くても、割り引き方が決まったという意味ではない（どれも同じ形の物差し）"]


def _chapter1(table: pd.DataFrame, ys: dict) -> list[str]:
    good, picked = looked_good(table, ys["もとの形"]["prior"])
    shares = [y["share"] for y in ys.values()]

    def name(key: str, r) -> str:
        return f"{r['まとまり']}（{key}）" + ("＊" if r["物差しに入れない理由"] == AFTER else "※" if key == "J7" else "")

    example = f"たとえば、年 4% に見えた検証がいくつも並んでいたら、本当は、平均で年 {4 * shares[0]:.1f}% くらいの見込み。" if shares[0] > 0.02 else ""
    L = ["### 1. 今までに良く見えたものを、割り引く（SM-5）", "",
         f"**良く見えた数字は、割り引くと、見えた分の {shares[0] * 100:.0f}% ほどが残る（見方を変えると {min(shares) * 100:.0f}〜{max(shares) * 100:.0f}%）。** {example}"
         "下の表は、通った検証の一覧ではない（並びも、良い順ではない）。判定は、右はしの言葉のまま。", "",
         "| 検証 | 見えた強さ | 割り引いた強さ | 残る割合 | そのときの判定 |", "|---|---|---|---|---|"]
    L += [f"| {name(k, r)} | {_s(r['強さ'])} | {_s(r['割引'])} | {r['割引'] / r['強さ'] * 100:.0f}% | {r['判定の言葉']} |" for k, r in good.iterrows()]
    L += ["", "- ＊ 良かった結果を見た後に、同じデータで作った形。選んだ分は引けていないので、本当は、これより小さい見込み",
          "- ※ 見込みには使わない。前に見た 2 万 8 千件の決算では、コストの後で年 −10.1% だった（docs/reading_aids.md 3.3）"]
    if len(picked):
        L += ["", "**何通りも試して、良かったものを選んだ後の数字**（割り引けない。見えた強さだけを並べる）", ""]
        L += [f"- {r['まとまり']}（{k}）: 見えた強さ {_s(r['強さ'])}。そのときの判定は「{r['判定の言葉']}」" for k, r in picked.iterrows()]
    rest = [k for k in table.index[table["物差しに入れない理由"] == PICKED] if k not in picked.index]
    if rest:
        L += ["", f"- 選んだ後の数字は、ほかに {len(rest)} 行ある（良く見えなかったか、年数や数字が文書に残っていなくて、くらべられないもの）: {'・'.join(rest)}"]
    L += ["", "**物差しの作り方を変えたとき**", "", "| 物差しの作り方 | 使った行 | 良く見えた行 | 見えた強さの平均 | 割り引いた後の平均 | 残る割合 |", "|---|---|---|---|---|---|"]
    L += [f"| {n} | {y['rows']} | {y['good']} | {_s(y['seen'])} | {_s(y['left'])} | {y['share'] * 100:.0f}% |" for n, y in ys.items()]
    return [*L, "", *share_notes(shares), "- 1 つの表から出る残る割合には、上下 20〜40 ポイントの幅がある（作り物の世界で確かめた）",
            "- 割り引いた強さは「見込みの平均」で、1 つずつが当たるという意味ではない。**ここから良いものを選んで、束ねたり、お金を入れたりしない**", ""]


def _chapter2(rows: list[dict], total: dict) -> list[str]:
    L = ["### 2. 順番待ちの 10 個の「見分ける力」（SM-1）", "",
         "「通る」は、前半・後半ともプラスで、後半だけと全期間の t 値が 1.65 以上になること（「偶然より良い割合 95%」は入れていないので、少し甘め）。", "",
         "**まっさらな成績として数えた 6 つ**", "",
         "「要る儲け」は、儲かる見込みではない。「本当にそれだけ儲かる方法でないと通らない」という意味。**大きいほど、見分けにくい検証。**", "",
         "| 検証 | 月の数 | 効き目 0 でも通る | 半々で通るのに要る儲け | 10 回に 8 回通るのに要る儲け | いちばん近い過去の結果（見えた強さ → 割り引いた強さ） | 見えた強さが本当なら通る | 割り引いた強さが本当なら通る |",
         "|---|---|---|---|---|---|---|---|"]
    doubt = (*UNSURE, AS_NOTHING)
    L += [f"| {r['key']} {r['name']} | {r['months']} | {_p(r['none'])} | {_need(r['half'], r['scatter'])} | {_need(r['most'], r['scatter'])} "
          f"| {r['near']}{'※' if r['key'] in doubt else ''}: {_s(r['seen'])} → {_s(r['cut'])} | {_p(r['if_seen'])} | {_p(r['if_cut'])} |" for r in rows if not r["range"]]
    L += ["", "- ※ P1〜P3 と S-J7 は、いちばん近い結果の J7 が、前に見た決算ではコストの後でマイナスだった。だから、下の合計の低いほうは、効き目 0 として数えた（S-J7 は、高いほうも）",
          "- 悪かった結果は、割り引くと 0 のほうへ上がる（良い結果だったという意味ではない）",
          "- E1 の見えた強さは、訂正の開示を除いた、同じ形の t 値 2.04 から出した（1 の表の E1 は、判定のときの 2.27 から）。3 の台帳の E1 の帳も、2.04 のほう", "",
          "**もう見た期間を、消えた会社も入れて、もう一度見る 4 つ**（元の成績のそばに出る。だから、効き目が無くても、まっさらな検証より、ずっと通りやすい）", "",
          "| 検証 | 月の数 | 元の t 値（全期間・後半だけ。線は 1.65） | 効き目 0 でも通る | 割り引いた強さが本当なら通る |", "|---|---|---|---|---|"]
    L += [f"| {r['key']} {r['name']} | {r['months']} | {'まっさら' if r['again'][0] is None else format(r['again'][0], '.2f')}・{r['again'][1]:.2f} | {_to(r['zero'])} | {_to(r['range'])} |" for r in rows if r["range"]]
    L += ["", "- 幅は、9 通りの置き方（元の成績との似かた 3 通り × 消えた会社を入れた分の下がり方 3 通り）の、いちばん低い数〜高い数",
          "- S-M2b の元（M2b）は、良かった結果を見た後に作った形なので（1 の ＊）、右はしの数は甘め", ""]
    for name, words in ((PAID, "J-Quants のデータで確かめる 6 個"), (HAND, "手元のデータで確かめる 4 個")):
        L += [f"- **{words}のうち、通る見込みは {_many(total[name]['hope'])} 個**（効き目が 1 つも無くても {_many(total[name]['zero'])} 個）"]
    short = "・".join(r["key"] for r in rows if not r["range"] and r["most"] > r["seen"])      # 3.4: 長さが足りないと言えるのは、これだけ
    if total[PAID]["hope"][0] < total[PAID]["zero"][1]:
        L += ["- J-Quants の 6 個では、見込みの数と、効き目が 1 つも無いときの数が、大きく重なる。合計だけでは、効き目のあるなしは分からない"]
    return [*L, "- 手元の 4 個の高いほうは、J7 の割り引いた強さが本当だった場合の数で、見込みとしては当てにしない（上の ※）",
            "- 通っても: もう見た期間の 4 つは、新しい証拠とは読まない（見るのは、使っていない会社・期間での確認。docs/survivorship.md 4 章）。ほかの 6 つも、効き目が無くても 50 回に 1 回は通る",
            "- 通らなかったら: もう見た期間の 4 つは、前に決めた表（docs/survivorship.md 4.5）のとおりに、閉じるか、先の記録だけを続ける。"
            + (f"ほかの 6 つのうち {short} は、データの長さが足りないだけかもしれず、効き目がまったく無いとは言えない。" if short else "")
            + "でも、どれも、通らなかったことに変わりはない。お金は入れない・決まりをゆるめて計算し直さない",
            "- この表を見て、登録済みの決まりも、計算の順番も変えない。J-Quants を契約するかは、利用者が決める（この表は、材料の 1 つ。「消えた会社を入れると、どれだけ悪くなるか」が分かる値打ちは、ここに出ていない）", ""]


def _chapter3(records: list[dict], chance: dict, books: list[dict], final: list[float]) -> list[str]:
    L = ["### 3. 先の記録を何度も読む（SM-3 の①）", "", "良い言葉が出る割合（初めの読みで／3 年のうちの、どこかの読みで）。**効き目 0** ＝ コストを引いた後が、ちょうど 0。", "",
         "| 記録 | 良い言葉 | 効き目 0 でも出る | 割り引いた強さが本当なら | 過去に見えた強さが本当なら |", "|---|---|---|---|---|"]
    for r in records:
        cells = [f"{_pair(r[k])}" + (f"（強さ {_s(r[k + '_strength'])}）" if r[k + "_strength"] is not None else "") for k in ("cut", "seen")]
        L.append(f"| {r['name']} | {r['word']} | {_pair(r['none'])} | {cells[0]} | {cells[1]} |")
    a, b = chance["first"], chance["any"]
    L += ["", f"- **効き目が 1 つも無くても**、良い言葉は、初めの読みだけで平均 {a['mean']:.1f} つ（1 つ以上出るのが {_p(a['one'])}）、3 年のどこかの読みまで入れると平均 {b['mean']:.1f} つ（{_p(b['one'])}）出る",
          "- J7・J2・暗号資産は、割り引いた強さを出さない: J7 は、見込みには使わない（1 章の ※）。J2 のマイナスは、運ではなく、必ず払うコスト（いちばん出やすい言葉は「続いていない」）。暗号資産は、選んだ後の数字",
          f"- 束ねた記録 B2 は、選んだ後の束なので、見えた強さを使わず、仮に 0.5 と 1.0 と置いた。60 か月の判定を通るのは、効き目 0 で {_p(final[0])}・0.5 で {_p(final[1])}・1.0 で {_p(final[2])}", "",
          "**良い言葉が出た後に、本物だと言える見込み**（初めの読みで。出る前に、本物の見込みを五分五分と思っていた場合／2 割と思っていた場合）", ""]
    for r in records:
        if r["cut"]:
            ratio = r["cut"][0] / r["none"][0]
            L.append(f"- {r['name']}: {_p(after(0.5, ratio))}／{_p(after(0.2, ratio))}" + ("（強さ 0.5 と、仮に置いた場合）" if r["name"].startswith("束ねた") else ""))
    L += ["", "**伝え方**（先に決めておいたもの）", "",
          "- 「続いている」がいくつ出ても、それだけでは、お金は入れない。上の「効き目 0 でも出る」の数を、必ず並べて伝える",
          "- 暗号資産の「始めてよい」だけは別: この言葉は、始める合図ではない（小さな金額で始めるかどうかは、2026-10-12 に、利用者が別に決めた話。まだ始めていない。docs/crypto.md 8 章）。この言葉が出たら、2028-01 の後に金額を増やすかを、利用者が決める。"
          "そのときは「効き目が無くても、半分ほどは出る言葉」だと、必ず並べて伝える", "",
          "**株の台帳が、3 年のうちに閉じる割合**（ここの強さは、売り買いのコストを引く前の数字なので、1 章より大きい）", "",
          "閉じる ＝ 効いていないと見て、お金を入れる検討から外すこと。左の 2 列（効き目なし）は、大きいほど良い。右の 2 列（効き目が本当にある）は、間違って閉じる割合なので、小さいほど良い。", "",
          "| 帳 | コストを引く前も 0 | コストを引くと、ちょうど 0 | 割り引いた強さが本当なら | 過去に見えた強さが本当なら |", "|---|---|---|---|---|"]
    L += [f"| {r['name']}{'（毎週の見張りも入れて）' if r['watch'] else ''} | {_p(r['before'])} | " + " | ".join(f"{_p(r[k])}（強さ {_s(r[k + '_strength'])}）" for k in ("none", "cut", "seen")) + " |" for r in books]
    return [*L, "", "- 3 年のあいだ閉じなかったことは、「使える」の証拠にならない", ""]


def report_lines(table: pd.DataFrame, made: str, paths: int = PATHS) -> list[str]:
    ys = yardsticks(table)
    prior = ys["もとの形"]["prior"]
    return [f"計算した日時: {made}。**判定はしない**（見るだけ。試した数に入れない・今までの判定も、登録済みの決まりも変えない）。", "",
            "**強さ** ＝ 1 年の儲け ÷ 1 年のふれ（儲けの散らばり）。0.3 は、t 値 1.65 に五分五分で届くのに約 30 年かかる弱さ（後半だけでも 1.65 が要る、判定の決まりでは約 60 年）。1.0 は、とても強い（約 3 年・約 5 年半）。", "",
            *_chapter1(table, ys), *_chapter2(*power(table, prior, paths)),
            *_chapter3(*forward(table, prior, paths), ledgers(table, prior, min(paths, 20_000)), [bundle_reads(s, paths)["final"] for s in (0.0, *BUNDLE)])]
