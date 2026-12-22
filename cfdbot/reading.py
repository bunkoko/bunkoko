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
# SM-5: 本当の強さの散らばり方（まん中 m が同じで、幅の違うふつうの山を混ぜた形）
WIDTHS = (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2)
MIDDLES = np.round(np.arange(-0.40, 0.401, 0.05), 2)
ROUNDS = 400
# SM-3 の①
YEAR_DAYS, MONTH_DAYS, WEEK_DAYS = 252, 21, 5  # 台帳のまねの、1 年・1 か月・1 週の日の数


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


@dataclass(frozen=True)
class Prior:
    middle: float                              # 本当の強さの、まん中
    weights: tuple[float, ...]                 # WIDTHS ごとの割合


def _like(seen: np.ndarray, years: np.ndarray, middle: float) -> np.ndarray:
    """検証 × 幅 の、見えた強さの出やすさ。"""
    var = np.square(WIDTHS)[None, :] + (1.0 / years)[:, None]
    return np.exp(-0.5 * (seen[:, None] - middle) ** 2 / var) / np.sqrt(2 * np.pi * var)


def fit(seen, years, votes=None) -> Prior:
    """本当の強さの散らばり方を、全部の結果から見積もる（いちばんよく合うまん中と、幅ごとの割合）。votes は、検証ごとの重み（無ければ、どれも 1）。"""
    seen, years = np.asarray(seen, dtype=float), np.asarray(years, dtype=float)
    votes = np.ones(len(seen)) if votes is None else np.asarray(votes, dtype=float)
    best = (-np.inf, None)
    for m in MIDDLES:
        like = _like(seen, years, float(m))
        w = np.full(len(WIDTHS), 1.0 / len(WIDTHS))
        for _ in range(ROUNDS):
            r = like * w
            w = votes @ (r / r.sum(axis=1, keepdims=True)) / votes.sum()
        fitness = float(votes @ np.log((like * w).sum(axis=1)))
        if fitness > best[0]:
            best = (fitness, Prior(float(m), tuple(float(x) for x in w)))
    return best[1]


def discount(prior: Prior, seen, years) -> tuple[np.ndarray, np.ndarray]:
    """割り引いた強さ（本当の強さの見込みの平均）と、本当の強さが 0 を超える見込み。"""
    seen, years = np.asarray(seen, dtype=float), np.asarray(years, dtype=float)
    r = _like(seen, years, prior.middle) * np.array(prior.weights)
    r /= r.sum(axis=1, keepdims=True)
    keep = np.square(WIDTHS)[None, :] / (np.square(WIDTHS)[None, :] + (1.0 / years)[:, None])          # 幅ごとの、残る割合
    mean = prior.middle + keep * (seen[:, None] - prior.middle)
    sd = np.sqrt(keep / years[:, None])
    above = np.vectorize(phi)(mean / sd)
    return (r * mean).sum(axis=1), (r * above).sum(axis=1)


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


def second_look(n1: int, n2: int, t_full: float | None, t_later: float, same: float, drop: float, paths: int = PATHS, seed: int = SEED,
                fresh: float | None = None) -> float:
    """同じ期間を、会社を入れ替えてもう一度見たときに、条件 ①〜③ を通る割合の見当。

    same は、前の成績と新しい成績の、月ごとの動きの相関。drop は、強さ（年）の下がり方（消えた会社を入れた分）。
    fresh を入れると、前半はまっさらな期間で、本当の強さが fresh だとする（t_full は使わない）。
    """
    n = n1 + n2
    rng, shake = np.random.default_rng(seed), np.sqrt(2 * (1 - same))
    if fresh is None:
        t_first = (t_full * np.sqrt(n) - t_later * np.sqrt(n2)) / np.sqrt(n1)                          # 前半だけの t 値（ふれが同じとして）
        a = t_first - drop * np.sqrt(n1 / 12) + shake * rng.standard_normal(paths)
    else:
        a = fresh * np.sqrt(n1 / 12) + rng.standard_normal(paths)
    b = t_later - drop * np.sqrt(n2 / 12) + shake * rng.standard_normal(paths)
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


def count(shares) -> dict:
    """それぞれの割合で出る良い言葉の、合わせた数の見込みと、1 つ以上出る割合（別々に動くとして）。"""
    p = np.asarray(shares, dtype=float)
    return {"mean": float(p.sum()), "one": float(1.0 - np.prod(1.0 - p))}


# --------------------------------------------------------------------------- 材料の表（docs/reading_aids.md 2.2）
PAST = Path("docs") / "team_20261222" / "past_results.csv"
CHOSEN = ("何通りも試して、良かったものを選んだ後の数字", "同じデータの、良かった結果を見た後に作った形")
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
    return t


def _good(t: pd.DataFrame) -> pd.Series:
    return t["強さ"] * np.sqrt(t["年数"]) >= T_MIN


def yardsticks(table: pd.DataFrame) -> dict[str, dict]:
    """割り引きの物差しと、見方を変えた 3 つ（2.4）。"""
    use = table[table["使う"]]
    stocks = use[~use["まとまり"].isin(NOT_STOCKS)]
    empty = table[(table["物差しに入れない理由"] == MISSING) & table["年数"].notna()].assign(強さ=0.0)

    def one(rows: pd.DataFrame, good: pd.DataFrame, weights=None) -> dict:
        prior = fit(rows["強さ"], rows["年数"], weights)
        good = good[_good(good)]
        left, _ = discount(prior, good["強さ"], good["年数"])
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
AS_NOTHING = "S-J7"                                                        # 3.3: 合わせた数では、効き目 0 の割合で数える


def _cut(prior: Prior, table: pd.DataFrame, key: str) -> tuple[float, float]:
    """過去の結果の、見えた強さと、割り引いた強さ。"""
    seen, years = float(table.loc[key, "強さ"]), float(table.loc[key, "年数"])
    return seen, float(discount(prior, [seen], [years])[0][0])


def power(table: pd.DataFrame, prior: Prior, paths: int = PATHS) -> tuple[list[dict], tuple[float, float]]:
    """10 個の見分ける力と、いくつ通る見込みか（低い数・高い数）。"""
    rows, low, high = [], 0.0, 0.0
    for w in WAITING:
        seen, cut = _cut(prior, table, w.near)
        r = {"key": w.key, "name": w.name, "months": w.first + w.later, "scatter": w.scatter, "near": w.near, "seen": seen, "cut": cut,
             "none": pass_share(w.first, w.later, 0.0, paths), "half": needed(w.first, w.later, 0.5), "most": needed(w.first, w.later, 0.8),
             "if_seen": None, "if_cut": None, "range": None}
        if w.again:
            nine = [second_look(w.first, w.later, *w.again, same=a, drop=b, paths=paths, fresh=cut if w.again[0] is None else None) for a in SAME for b in DROP]
            r["range"] = (min(nine), max(nine))
        else:
            r["if_seen"], r["if_cut"] = (pass_share(w.first, w.later, x, paths) for x in (seen, cut))
        lo, hi = r["range"] or ((r["none"],) * 2 if w.key == AS_NOTHING else (r["if_cut"],) * 2)
        low, high = low + lo, high + hi
        rows.append(r)
    return rows, (low, high)


# --------------------------------------------------------------------------- 先の記録（4 章）
YEARS = (12, 24, 36)
NIGHTS, NIGHTS_A_YEAR = (250, 500, 750), 245
OVERNIGHT = (-0.014 / 0.9 * float(np.sqrt(NIGHTS_A_YEAR)), 16.8)            # J2 の見えた強さ（1 日 −0.014%・ふれ 0.9%。docs/overnight.md 3 章）と、年数
BUNDLE = (0.5, 1.0)                                                        # B2 は選んだ後の束なので、見えた強さを使わない
CRYPTO_LUCK, CRYPTO_YEAR = 0.37, 250 / 365                                 # docs/crypto.md 8 章（方向のない値動きで「シャープ 0 以上」になる割合）
REVIEW = (0.34, 0.64)                                                      # docs/agents.md 12.1（効き目が無いとき・記録どおりのとき）
BEFORE_COST = {"M2 の帳": ("short:M2", 3.7 / 6.1, True), "E1 の帳": ("E1", 2.2 / 6.7, False)}      # 台帳はコストの前で数える。足し戻す強さと、毎週の見張りの有無


def forward(table: pd.DataFrame, prior: Prior, paths: int = PATHS) -> tuple[list[dict], dict]:
    """先の記録ごとの、良い言葉が出る割合（初めの読み・どこかの読み）と、効き目が 1 つも無いときに合わせていくつ出るか。"""
    def pair(r: dict) -> tuple[float, float]:
        return r["first"], r["any"]

    def monthly(s: float) -> tuple[float, float]:
        return pair(reads(YEARS, s, paths=paths))

    def nightly(s: float) -> tuple[float, float]:
        return pair(reads(NIGHTS, s, per_year=NIGHTS_A_YEAR, paths=paths))

    def crypto(s: float) -> tuple[float, float]:
        return (phi(s * np.sqrt(CRYPTO_YEAR)),) * 2

    def row(name: str, none, cut_strength=None, cut=None, seen_strength=None, seen=None) -> dict:
        return {"name": name, "none": none, "cut_strength": cut_strength, "cut": cut, "seen_strength": seen_strength, "seen": seen, "times": None if cut is None else cut[0] / none[0]}

    rows = []
    for name, key in (("手で買う形（m2_manual）", "M2b"), ("決算をまたぐ J7", "J7"), ("原油のキャリー C4", "CY-carry")):
        seen, cut = _cut(prior, table, key)
        rows.append(row(name, monthly(0.0), cut, monthly(cut), seen, monthly(seen)))
    cut = float(discount(prior, [OVERNIGHT[0]], [OVERNIGHT[1]])[0][0])
    rows.append(row("夜だけ持つ J2", nightly(0.0), cut, nightly(cut), OVERNIGHT[0], nightly(OVERNIGHT[0])))
    rows.append(row("束ねた記録 B2", pair(bundle_reads(0.0, paths)), BUNDLE[0], pair(bundle_reads(BUNDLE[0], paths)), BUNDLE[1], pair(bundle_reads(BUNDLE[1], paths))))
    seen, cut = _cut(prior, table, "CR-C2-GMO")
    rows.append(row("暗号資産 BTC・ETH", (CRYPTO_LUCK,) * 2, cut, crypto(cut), seen, crypto(seen)))
    rows.append(row("ニュースの急増（geo_vol）", (0.10, 0.10)))
    rows.append(row("株の台帳の 120 日の見直し", (REVIEW[0],) * 2, None, None, None, (REVIEW[1],) * 2))
    return rows, {"first": count([r["none"][0] for r in rows]), "any": count([r["none"][1] for r in rows])}


def ledgers(table: pd.DataFrame, prior: Prior, paths: int = 20_000) -> list[dict]:
    """株の台帳が、3 年のうちに閉じる割合（効き目 0・割り引いた強さ・見えた強さ。コストの前の強さに直して）。"""
    out = []
    for name, (key, back, watch) in BEFORE_COST.items():
        seen, cut = (x + back for x in _cut(prior, table, key))
        out.append({"name": name, "watch": watch, "cut_strength": cut, "seen_strength": seen, **{k: ledger(s, watch, paths=paths)["closed"] for k, s in (("none", 0.0), ("cut", cut), ("seen", seen))}})
    return out


# --------------------------------------------------------------------------- 報告
def _s(x: float, digits: int = 2) -> str:
    return f"{x:+.{digits}f}".replace("-", "−")


def _p(x: float | None) -> str:
    return "–" if x is None else f"{x * 100:.0f}%" if x >= 0.095 else f"{x * 100:.1f}%"


def _pair(x: tuple[float, float] | None) -> str:
    return "–" if x is None else f"{_p(x[0])}／{_p(x[1])}"


def _yen(strength: float, scatter: tuple[float, float]) -> str:
    """強さを、年 % に。"""
    lo, hi = (strength * x for x in scatter)
    return f"年 {lo:.1f}%" if scatter[0] == scatter[1] else f"年 {lo:.0f}〜{hi:.0f}%"


def report_lines(table: pd.DataFrame, made: str, paths: int = PATHS) -> list[str]:
    ys = yardsticks(table)
    prior = ys["もとの形"]["prior"]
    good = table[_good(table) & (table["使う"] | table["物差しに入れない理由"].isin(CHOSEN))].copy()
    good["割引"], good["確率"] = discount(prior, good["強さ"], good["年数"])
    L = [f"計算した日時: {made}。**判定はしない**（見るだけ。試した数に入れない・今までの判定も、登録済みの決まりも変えない）。", "",
         "### 1. 今までに良く見えたものを、割り引く（SM-5）", "",
         "| 検証 | まとまり | 見えた強さ | 割り引いた強さ | 残る割合 | 本当の強さが 0 を超える見込み | 注 |", "|---|---|---|---|---|---|---|"]
    for key, r in good.sort_values("割引", ascending=False).iterrows():
        L.append(f"| {key} | {r['まとまり']} | {_s(r['強さ'])} | {_s(r['割引'])} | {r['割引'] / r['強さ'] * 100:.0f}% | {r['確率'] * 100:.0f}% | {'' if r['使う'] else '選んだ分は引けていないので、本当は、これより小さい見込み'} |")
    L += ["", "| 物差しの作り方 | 使った行 | 良く見えた行 | 見えた強さの平均 | 割り引いた後の平均 | 残る割合 |", "|---|---|---|---|---|---|"]
    L += [f"| {name} | {y['rows']} | {y['good']} | {_s(y['seen'])} | {_s(y['left'])} | {y['share'] * 100:.0f}% |" for name, y in ys.items()]
    shares = [y["share"] for y in ys.values()]
    if max(shares) - min(shares) > 0.2:
        L += ["", f"- **割り引き方は決めきれない**: 物差しの作り方で、残る割合が {min(shares) * 100:.0f}〜{max(shares) * 100:.0f}% と大きく違う。小さいほうも並べて読む"]
    L += ["", "- 割り引いた強さは「見込みの平均」で、1 つずつが当たるという意味ではない。**ここから良いものを選んで、束ねたり、お金を入れたりしない**", ""]

    rows, total = power(table, prior, paths)
    L += ["### 2. 順番待ちの 10 個の「見分ける力」（SM-1）", "",
          "| 検証 | 月の数 | 効き目 0 で通る | 半々で通る強さ | 10 回に 8 回通る強さ | いちばん近い過去の結果: 見えた → 割り引いた | 見えた強さが本当なら通る | 割り引いた強さが本当なら通る | 通らなかったときの読み方 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if_cut = f"{_p(r['range'][0])}〜{_p(r['range'][1])}（9 通り）" if r["range"] else _p(r["if_cut"]) + ("（見込みには使わない）" if r["key"] == AS_NOTHING else "")
        L.append(f"| {r['key']} {r['name']} | {r['months']} | {_p(r['none'])} | {r['half']:.2f}（{_yen(r['half'], r['scatter'])}） | {r['most']:.2f}（{_yen(r['most'], r['scatter'])}） "
                 f"| {r['near']}: {_s(r['seen'])} → {_s(r['cut'])} | {_p(r['if_seen'])} | {if_cut} | {'「効き目が無い」とは言えない' if r['most'] > r['seen'] else '過去に見えたほどの効き目は無かった、と読む'} |")
    L += ["", f"- **10 個のうち、いくつ通る見込みか**（割り引いた強さが本当なら。条件 4 は入れていないので、少し甘め）: {total[0]:.1f}〜{total[1]:.1f} 個。効き目が 1 つも無いときは {sum(r['none'] for r in rows):.2f} 個",
          "- S-J7 は、前に見た決算も入れるとコストの後でマイナスなので、合わせた数では、効き目 0 の割合で数えた（docs/reading_aids.md 3.3）", ""]

    records, chance = forward(table, prior, paths)
    L += ["### 3. 先の記録を何度も読む（SM-3 の①）", "", "良い言葉が出る割合（初めの読みで／3 年のうちの、どこかの読みで）", "",
          "| 記録 | 効き目 0 | 割り引いた強さが本当なら | 見えた強さが本当なら | 良い言葉が出たときの、本物らしさ（初めの読み） |", "|---|---|---|---|---|"]
    for r in records:
        cells = [f"{_pair(r[k])}" + (f"（強さ {_s(r[k + '_strength'])}）" if r[k + "_strength"] is not None else "") for k in ("cut", "seen")]
        L.append(f"| {r['name']} | {_pair(r['none'])} | {cells[0]} | {cells[1]} | {'–' if r['times'] is None else format(r['times'], '.1f') + ' 倍'} |")
    a, b = chance["first"], chance["any"]
    L += ["", f"- **効き目が 1 つも無くても**、良い言葉は、初めの読みだけで平均 {a['mean']:.1f} つ（1 つ以上出るのが {_p(a['one'])}）、3 年のどこかの読みまで入れると平均 {b['mean']:.1f} つ（{_p(b['one'])}）出る",
          "- 束ねた記録 B2 は、選んだ後の束なので、見えた強さを使わず、0.5 と 1.0 で出した", "",
          "株の台帳が、3 年のうちに閉じる割合（コストの前の強さで）", "", "| 帳 | 効き目 0 | 割り引いた強さが本当なら | 見えた強さが本当なら |", "|---|---|---|---|"]
    L += [f"| {r['name']}{'（毎週の見張りも入れて）' if r['watch'] else ''} | {_p(r['none'])} | {_p(r['cut'])}（強さ {_s(r['cut_strength'])}） | {_p(r['seen'])}（強さ {_s(r['seen_strength'])}） |"
          for r in ledgers(table, prior, min(paths, 20_000))]
    return [*L, ""]
