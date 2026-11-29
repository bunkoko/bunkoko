"""本文を使う検証 T1・T2（docs/ir_text.md 4 章。事前登録 2026-11-29。通し番号 102・103）。

T1: 本文の文字 2 つ組から、開示への、その場の値動きを学んだ「調子」の点数（リッジ回帰。毎年、その年より前だけで学び直す）。
    その日に開示のあった株の、点数の上位 20% を買って 5 日持つ。学習済みの言語モデルは使わない。
T2: 読む一覧に出る開示（その会社で 3 年のうちに初めての題名・いつもの題名だが本文の違いが 0.5 以上）のあった株を買って 5 日持つ。
売買の形・コストは、題名の IR 評価 AI（A1）・決算の数字（E1〜E3）と同じ。判定は「1 回目として」＋ でたらめに選ぶより良い割合 95%。
設定はすべて決め打ち。結果を見て変えない・作り直さない。1 回だけ（MARKER・RESULT）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.stats import spearmanr

from ..stats import expected_max_z
from ..wide import core as W
from ..wide.base import MIN_MONTHS
from . import digest as D
from . import evaluator as E
from .inventory import JP_LOW, text_stats
from .inventory import SHORT as SHORT_TEXT

BINS = 2 ** 18                     # 文字 2 つ組を振り分ける箱の数（決め打ち。学ばない）
MIN_DF = 20                        # 学ぶ分で、これより少ない文書にしか出ない箱は使わない
ALPHAS = (1.0, 10.0, 100.0, 1000.0)   # 縮める強さの候補（学ぶ分の中だけで選ぶ）
VALID_SHARE = 0.2                  # 縮める強さを選ぶのに使う、学ぶ分の後ろの割合
MIN_TRAIN = 1000                   # 学ぶ文書がこれより少ない年は、点数を付けない
FIRST_YEAR = 2019                  # T1 の最初の年（2016-10〜2018-12 で学ぶ）
T2_FROM = "2019-10-01"             # T2 の始まり（「ふだん」を作る 3 年がそろってから）
TOP, MIN_NAMES = E.IR_TOP, E.IR_MIN    # 上位 20%・その日に点数のある株が 5 社以上（A1・E2 と同じ）
PLACEBO, FLIPS, SEED = 300, 10_000, 20261129
TRIALS = 103                       # 参考の列だけが使う通し番号（T1 が 102、T2 が 103）
THRESHOLD = expected_max_z(TRIALS)     # 参考の列の全期間の線 2.541
T_MIN = W.T_MIN                    # 1 回目としての線 1.65
PLACEBO_MIN = 95.0                 # 偶然より良い割合の線（%）
SHORT = W.SHORT                    # 「数が足りない（判定しない）」
WORDS_SHOWN = 20
KINDS = [name for name, _ in E.KEYWORDS] + ["その他"]
MARKER = Path("data") / "agents" / "T_DONE.json"   # 1 回だけの印（リポジトリの根から）
RESULT: dict = {"date": "2026-11-30", "verdicts": {"T1": "使えない", "T2": "使えない"}, "trials": 103}  # 1 回計算して docs/ir_text.md に書いたら、ここにも書く（{"date":…, "verdicts": {...}, "trials": 103}）。
#                                    書いてあれば、印のファイルが無い別の機械でも動かさない
_MULT = np.uint64(1000003)


# --------------------------------------------------------------------------- 本文 → 文字 2 つ組の数
def bigram_bins(text: str) -> tuple[np.ndarray, np.ndarray]:
    """本文の文字 2 つ組を、BINS 個の箱に振り分けて数える（箱の番号・数）。そろえ方は読む一覧と同じ（D.normalize）。"""
    t = D.normalize(text)
    if len(t) < 2:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.float32)
    codes = np.frombuffer(t.encode("utf-32-le"), dtype="<u4").astype(np.uint64)
    bins, counts = np.unique((codes[:-1] * _MULT + codes[1:]) % np.uint64(BINS), return_counts=True)
    return bins.astype(np.int64), counts.astype(np.float32)


def bin_of(pair: str) -> int:
    """文字 2 つ組の箱の番号。"""
    a, b = (np.uint64(ord(c)) for c in D.normalize(pair)[:2])
    return int((a * _MULT + b) % np.uint64(BINS))


def count_matrix(texts) -> sparse.csr_matrix:
    """文書 × 箱の、2 つ組の数。"""
    cols, vals, ptr = [], [], [0]
    for text in texts:
        b, n = bigram_bins(text)
        cols.append(b)
        vals.append(n)
        ptr.append(ptr[-1] + len(b))
    if not cols:
        return sparse.csr_matrix((0, BINS), dtype=np.float32)
    return sparse.csr_matrix((np.concatenate(vals), np.concatenate(cols), np.asarray(ptr)), shape=(len(cols), BINS), dtype=np.float32)


def usable(text: str | None) -> bool:
    """本文を使える開示か（本文があり、200 字以上で、日本語が 3 割以上。棚卸し・読む一覧と同じ線）。"""
    if not text:
        return False
    s = text_stats(text)
    return s["chars"] >= SHORT_TEXT and s["jp"] >= JP_LOW


def reaction(cc: pd.DataFrame) -> np.ndarray:
    """学ぶ相手（答え）: その日の引けまでの 2 営業日の「株 − 全銘柄の平均」（日 × 株）。2 日そろわない所は NaN。先の日は入らない。"""
    ex = cc.sub(cc.mean(axis=1), axis=0).to_numpy()
    out = np.full(ex.shape, np.nan)
    out[1:] = ex[1:] + ex[:-1]
    return out


# --------------------------------------------------------------------------- 開示 → 学ぶ形
@dataclass
class Docs:
    frame: pd.DataFrame            # 本文を使える開示: id・col（株の列）・pos（使う日の位置）・kind（種類の番号）・time
    X: sparse.csr_matrix           # 文書 × 箱の、2 つ組の数（frame と同じ並び）
    y: np.ndarray                  # 答え（その場の値動き。無ければ NaN）
    cc: pd.DataFrame               # 日 × 株の値動き（±30% にそろえたもの）
    index: pd.DatetimeIndex


def prepare(disc: pd.DataFrame, read: Callable[[str], str | None], close: pd.DataFrame) -> Docs:
    """開示の一覧と本文と値段から、学ぶ形を作る。使う日は A1 と同じ（13:00 までならその日、後なら次の営業日）。"""
    cc = E.returns(close)
    col = {t: j for j, t in enumerate(cc.columns)}
    d = disc[disc["ticker"].isin(col)].sort_values(["time", "id"], kind="stable")
    pos = E.decision_pos(d["time"], cc.index)
    d = d.assign(pos=pos)[pos < len(cc.index)]
    texts = [read(i) for i in d["id"]]
    keep = np.array([usable(t) for t in texts], dtype=bool)
    d = d[keep]
    kind = {name: k for k, name in enumerate(KINDS)}
    frame = pd.DataFrame({"id": d["id"].to_numpy(), "time": d["time"].to_numpy(), "col": d["ticker"].map(col).to_numpy(dtype=int),
                          "pos": d["pos"].to_numpy(dtype=int), "kind": [kind[E.keyword_of(t)] for t in d["title"]]})
    y = reaction(cc)[frame["pos"].to_numpy(), frame["col"].to_numpy()] if len(frame) else np.zeros(0)
    return Docs(frame, count_matrix(t for t, k in zip(texts, keep) if k), y, cc, cc.index)


def _features(X: sparse.csr_matrix, kinds: np.ndarray, train: np.ndarray, rows: np.ndarray):
    """学ぶ分（train）だけで決めた重み付けで、rows の入力を作る: 2 つ組の TF-IDF（多く出るほど弱める・長さでそろえる）＋ 開示の種類。"""
    from sklearn.feature_extraction.text import TfidfTransformer

    Xt = X[train]
    cols = np.flatnonzero(np.bincount(Xt.indices, minlength=X.shape[1]) >= MIN_DF)      # その箱が出てくる文書の数（数は正なので、入っている所を数えればよい）
    tfidf = TfidfTransformer(sublinear_tf=True).fit(Xt[:, cols])
    dummies = sparse.csr_matrix((np.ones(len(kinds), dtype=np.float32), (np.arange(len(kinds)), kinds)), shape=(len(kinds), len(KINDS)))
    return [sparse.hstack([tfidf.transform(X[r][:, cols]), dummies[r]], format="csr") for r in (train, rows)], cols


def tone_scores(docs: Docs, log: Callable[[str], None] | None = None) -> tuple[np.ndarray, pd.DataFrame]:
    """開示ごとの「調子」の点数（学んでいない年の分だけ。ほかは NaN）と、年ごとの学びの記録。

    Y 年の点数は、使う日が Y 年より前の開示（答えのあるもの）だけで学んだリッジ回帰で付ける。縮める強さは、学ぶ分の
    前 8 割で学び、後 2 割での「点数と答えの順位の相関」がいちばん高いものを選んで、学ぶ分の全部で学び直す。
    """
    from sklearn.linear_model import Ridge

    log = log or (lambda s: None)
    pos, y, kinds = docs.frame["pos"].to_numpy(), docs.y, docs.frame["kind"].to_numpy()
    scores = np.full(len(pos), np.nan)
    rows = []
    last = docs.index[-1].year if len(docs.index) else FIRST_YEAR - 1
    for year in range(FIRST_YEAR, last + 1):
        cut, nxt = docs.index.searchsorted(pd.Timestamp(f"{year}-01-01")), docs.index.searchsorted(pd.Timestamp(f"{year + 1}-01-01"))
        train, test = np.flatnonzero((pos < cut) & np.isfinite(y)), np.flatnonzero((pos >= cut) & (pos < nxt))
        if len(train) < MIN_TRAIN or not len(test):
            log(f"  {year} 年: 学ぶ文書 {len(train):,} 件・点数を付ける文書 {len(test):,} 件 → 付けない")
            continue
        (a, b), cols = _features(docs.X, kinds, train, test)
        split = int(len(train) * (1 - VALID_SHARE))                 # train は時刻の順（frame が時刻の順）
        valid = {}
        for alpha in ALPHAS:
            m = Ridge(alpha=alpha).fit(a[:split], y[train[:split]])
            rho = spearmanr(m.predict(a[split:]), y[train[split:]]).statistic
            valid[alpha] = float(rho) if np.isfinite(rho) else -1.0
        alpha = max(ALPHAS, key=lambda v: valid[v])                 # 同じなら、弱いほう（先に並んでいるほう）
        model = Ridge(alpha=alpha).fit(a, y[train])
        scores[test] = model.predict(b)
        ok = np.isfinite(y[test])
        oos = spearmanr(scores[test][ok], y[test][ok]).statistic if ok.sum() > 2 else np.nan
        rows.append({"year": year, "n_train": len(train), "n_test": len(test), "bins": len(cols), "alpha": alpha,
                     "valid": valid[alpha], "oos": float(oos), "coef": model.coef_[:len(cols)].astype(np.float32), "cols": cols})
        log(f"  {year} 年: 学ぶ文書 {len(train):,} 件（箱 {len(cols):,} 個・縮める強さ {alpha:g}）→ {len(test):,} 件に点数")
    return scores, pd.DataFrame(rows, columns=["year", "n_train", "n_test", "bins", "alpha", "valid", "oos", "coef", "cols"])


def score_matrix(docs: Docs, scores: np.ndarray) -> np.ndarray:
    """日 × 株の点数 ＝ その日に使う、その株の開示の点数の平均（無ければ NaN）。"""
    shape = docs.cc.shape
    ok = np.isfinite(scores)
    flat = docs.frame["pos"].to_numpy()[ok] * shape[1] + docs.frame["col"].to_numpy()[ok]
    total = np.bincount(flat, weights=scores[ok], minlength=shape[0] * shape[1])
    count = np.bincount(flat, minlength=shape[0] * shape[1])
    with np.errstate(invalid="ignore"):
        return np.where(count > 0, total / np.maximum(count, 1), np.nan).reshape(shape)


# --------------------------------------------------------------------------- T2: 読む一覧に出る開示（学ばない）
def _listed_company(ids: list[str], times: list[str], keys: list[str], read: Callable[[str], str | None], out: dict[str, str]) -> None:
    """1 社ぶん（時刻の順）。その開示より前の D.YEARS 年の、同じ会社の開示と比べる。"""
    texts: dict[str, str | None] = {}
    sets: dict[str, frozenset] = {}

    def text_of(doc: str) -> str | None:
        if doc not in texts:
            texts[doc] = read(doc)
        return texts[doc]

    def set_of(doc: str) -> frozenset:
        if doc not in sets:
            sets[doc] = D.shingles(text_of(doc) or "")
        return sets[doc]

    lo = 0
    for i, (doc, time, key) in enumerate(zip(ids, times, keys)):
        since = D._back(time, years=D.YEARS)
        while lo < i and times[lo] < since:
            lo += 1
        twins = [ids[k] for k in range(lo, i) if times[k] < time and keys[k] == key]
        if not usable(text_of(doc)):
            out[doc] = ""
        elif not twins:
            out[doc] = "first"
        else:
            olds = [o for o in twins if text_of(o)]
            diff = 1.0 - max(D.similarity(set_of(doc), set_of(o)) for o in olds) if olds else np.nan
            out[doc] = "changed" if diff >= D.DIFF_LINE else ""


def listed(disc: pd.DataFrame, read: Callable[[str], str | None]) -> dict[str, str]:
    """開示ごとに、読む一覧に出るか: "first"（その会社で YEARS 年のうちに初めての題名）・"changed"（いつもの題名だが本文の違いが DIFF_LINE 以上）・""。

    読む一覧（D.describe）と同じ決まりを、全部の期間について 1 度に数える（会社ごとに、時刻の順に見ていく）。
    """
    d = disc[["id", "time", "ticker", "company", "title"]].sort_values(["time", "id"], kind="stable")
    d = d.assign(key=[D.normalize_title(t, c) for t, c in zip(d["title"], d["company"])])
    out: dict[str, str] = {}
    for _, g in d.groupby("ticker", sort=False):
        _listed_company(g["id"].tolist(), g["time"].tolist(), g["key"].tolist(), read, out)
    return out


# --------------------------------------------------------------------------- 月の系列と判定（4.4）
def months_of(daily: pd.Series, start: str) -> pd.Series:
    """月ごとの合計（月末の日付）。start の月から。値段のある最後の月は、終わっているか分からないので入れない。"""
    m = daily.resample("ME").sum()
    return m[(m.index >= pd.Timestamp(start)) & (m.index < m.index[-1])] if len(m) else m


def judge(d: pd.Series, placebo: float) -> dict:
    """4 つの条件から判定の言葉を出す（1 回目として）。verdict_ref は、全期間の線を通し番号 103 個の基準にした参考の読み。"""
    d = d.dropna()
    out = {"n": len(d), "start": d.index[0] if len(d) else None, "end": d.index[-1] if len(d) else None, "placebo": float(placebo)}
    if len(d) < MIN_MONTHS:                                     # 判定しないときは、成績も出さない
        return {**out, "verdict": SHORT, "verdict_ref": SHORT, "mean": np.nan, "mean1": np.nan, "mean2": np.nan, "t": np.nan, "t2": np.nan,
                "pass3": False}
    a, b = W.halves(d)
    t_all, t2 = W.t_value(d), W.t_value(b)
    c1, c4 = bool(a.mean() > 0 and b.mean() > 0), bool(placebo >= PLACEBO_MIN)

    def label(bar: float) -> str:
        if c1 and c4 and t2 >= T_MIN and t_all >= bar:
            return "使えそう"
        return "まだ判断できない" if c1 and c4 and t_all >= T_MIN else "使えない"

    return {**out, "verdict": label(T_MIN), "verdict_ref": label(THRESHOLD), "mean": float(d.mean()), "mean1": float(a.mean()),
            "mean2": float(b.mean()), "t": t_all, "t2": t2, "pass3": bool(c1 and t2 >= T_MIN and t_all >= T_MIN)}


def _book(sel: np.ndarray, pool: np.ndarray, cc: pd.DataFrame, start: str, placebo: int, rng: np.random.Generator) -> tuple[pd.Series, float, float]:
    """選んだ株を 5 日持つ帳の、月の系列 d・偶然より良い割合（%。コストの前どうし）・コストの前の月の平均。"""
    pnl = E.book_pnl(sel, cc)
    span = np.asarray(cc.index >= pd.Timestamp(start))
    real = float(pnl["gross"][span].mean())
    k = sel.sum(axis=1)
    null = np.array([float(E.book_pnl(E.random_among(pool, k, rng), cc)["gross"][span].mean()) for _ in range(placebo)])
    pct = 100.0 * float((real > null).mean()) if placebo else np.nan
    return months_of(pnl["d"], start), pct, float(months_of(pnl["gross"], start).mean()) if span.any() else np.nan


def _names(texts: list[str], cols: np.ndarray, picks: np.ndarray) -> list[str]:
    """箱の番号 → その箱に入る、いちばん多い文字 2 つ組（学んだ文書の一部から数える）。"""
    bins = np.array([int(cols[p]) for p in picks], dtype=np.uint64)
    seen: dict[int, dict[str, int]] = {int(b): {} for b in bins}
    for text in texts:
        t = D.normalize(text)
        if len(t) < 2:
            continue
        codes = np.frombuffer(t.encode("utf-32-le"), dtype="<u4").astype(np.uint64)
        h = (codes[:-1] * _MULT + codes[1:]) % np.uint64(BINS)
        for i in np.flatnonzero(np.isin(h, bins)):
            pair = t[i:i + 2]
            seen[int(h[i])][pair] = seen[int(h[i])].get(pair, 0) + 1
    return [max(seen[int(b)], key=seen[int(b)].get) if seen[int(b)] else f"箱 {int(b)}" for b in bins]


def study(disc: pd.DataFrame, read: Callable[[str], str | None], close: pd.DataFrame, placebo: int | None = None, flips: int | None = None,
          log: Callable[[str], None] = print) -> dict:
    """T1・T2 を計算して、判定と参考の数字を返す（docs/ir_text.md 4 章）。"""
    placebo, flips = PLACEBO if placebo is None else placebo, FLIPS if flips is None else flips
    cache: dict[str, str | None] = {}

    def text_of(doc: str) -> str | None:
        if doc not in cache:
            cache[doc] = read(doc)
        return cache[doc]

    rng = np.random.default_rng(SEED)
    log("本文を読んで、文字 2 つ組を数える…")
    docs = prepare(disc, text_of, close)
    log(f"本文を使える開示 {len(docs.frame):,} 件。毎年学び直して、点数を付ける…")
    scores, years = tone_scores(docs, log)
    S = score_matrix(docs, scores)
    start1 = f"{FIRST_YEAR}-01-01"
    log("T1: 上位 20% を 5 日持つ帳と、でたらめに選ぶ帳を作る…")
    d1, p1, g1 = _book(E.top_k(S, TOP, MIN_NAMES), np.isfinite(S), docs.cc, start1, placebo, rng)
    log("T2: 読む一覧に出る開示を、全部の期間について数える…")
    flag = listed(disc, text_of)
    shape = docs.cc.shape
    f_pos, f_col = docs.frame["pos"].to_numpy(), docs.frame["col"].to_numpy()
    kind = np.array([flag.get(i, "") for i in docs.frame["id"]])
    late = f_pos >= docs.index.searchsorted(pd.Timestamp(T2_FROM))
    pool2 = np.zeros(shape, dtype=bool)
    pool2[f_pos[late], f_col[late]] = True

    def marked(which: tuple[str, ...]) -> np.ndarray:
        m = np.zeros(shape, dtype=bool)
        on = late & np.isin(kind, which)
        m[f_pos[on], f_col[on]] = True
        return m

    d2, p2, g2 = _book(marked(("first", "changed")), pool2, docs.cc, T2_FROM, placebo, rng)
    out = {"T1": {**judge(d1, p1), "gross": g1}, "T2": {**judge(d2, p2), "gross": g2}}
    for j in out.values():
        if j["verdict"] == SHORT:                               # 判定しないときは、コストの前の成績も出さない
            j["gross"] = np.nan
    series = {k: d for k, d in (("T1", d1), ("T2", d2)) if out[k]["verdict"] != SHORT}
    real = sum(out[k]["pass3"] for k in series)
    out["chance"] = W.chance(real, W.flip_counts(series, n=flips, seed=SEED)) if series else {"real": 0, "mean": np.nan, "any": np.nan, "atleast": np.nan}
    out["years"] = years.drop(columns=["coef", "cols"])
    out["counts"] = counts(docs, flag)
    # ---- 参考（判定しない。4.5）
    words = {"up": [], "down": []}
    if len(years):
        coef, cols = years.iloc[-1]["coef"], years.iloc[-1]["cols"]
        order = np.argsort(coef)
        sample = [text_of(i) or "" for i in docs.frame["id"].iloc[:: max(len(docs.frame) // 3000, 1)]]
        names = _names(sample, cols, np.r_[order[::-1][:WORDS_SHOWN], order[:WORDS_SHOWN]])
        words = {"up": names[:WORDS_SHOWN], "down": names[WORDS_SHOWN:]}
    out["words"] = words

    def gross_of(sel: np.ndarray, start: str) -> float:
        g = months_of(E.book_pnl(sel, docs.cc)["gross"], start)
        return float(g.mean()) if len(g) >= MIN_MONTHS else np.nan

    out["extras"] = {"T1 の下位 20%（調子の低い開示）": gross_of(E.top_k(-S, TOP, MIN_NAMES), start1),
                     "T2 のうち、初めての題名": gross_of(marked(("first",)), T2_FROM), "T2 のうち、中身が大きく違う": gross_of(marked(("changed",)), T2_FROM)}
    return out


# --------------------------------------------------------------------------- 計算の前の点検（成績は出さない。4.6）
def counts(docs: Docs, flag: dict[str, str]) -> pd.DataFrame:
    """年ごとの数: 本文を使える開示・株 × 日・5 社以上そろう日・T2 の印の付く開示。"""
    f = docs.frame.assign(year=docs.index[docs.frame["pos"].to_numpy()].year if len(docs.frame) else [])
    f = f.assign(listed=[bool(flag.get(i, "")) for i in f["id"]])
    pairs = f.drop_duplicates(["pos", "col"])
    days = pairs.groupby("pos").agg(n=("col", "size"), year=("year", "first"))
    out = pd.DataFrame({"docs": f.groupby("year").size(), "pairs": pairs.groupby("year").size(),
                        "days": days[days["n"] >= MIN_NAMES].groupby("year").size(), "listed": f.groupby("year")["listed"].sum()})
    return out.fillna(0).astype(int).rename_axis("year").reset_index()


def spans(index: pd.DatetimeIndex) -> dict[str, tuple[str, str, int]]:
    """T1・T2 の期間（始まりの月・終わりの月・月の数）。値動きは見ない。"""
    zero = pd.Series(0.0, index=index)
    out = {}
    for key, start in (("T1", f"{FIRST_YEAR}-01-01"), ("T2", T2_FROM)):
        m = months_of(zero, start)
        out[key] = (f"{m.index[0]:%Y-%m}" if len(m) else "無い", f"{m.index[-1]:%Y-%m}" if len(m) else "無い", len(m))
    return out


def check(disc: pd.DataFrame, read: Callable[[str], str | None], close: pd.DataFrame) -> tuple[list[str], list[str]]:
    """計算の前の点検: 年ごとの数と、期間・月の数。値動き・成績・判定は出さない。返すのは、見せる行と、⚠ の行。"""
    cache: dict[str, str | None] = {}

    def text_of(doc: str) -> str | None:
        if doc not in cache:
            cache[doc] = read(doc)
        return cache[doc]

    docs = prepare(disc, text_of, close)
    table = counts(docs, listed(disc, text_of))
    span = spans(docs.index)
    lines = [f"値段: {docs.index[0]:%Y-%m-%d}〜{docs.index[-1]:%Y-%m-%d}・{docs.cc.shape[1]} 銘柄。開示の一覧 {len(disc):,} 件のうち、本文を使える開示 {len(docs.frame):,} 件",
             f"T1（調子の点数の上位 2 割）: {span['T1'][0]}〜{span['T1'][1]} の {span['T1'][2]} か月。T2（読む一覧に出る開示）: {span['T2'][0]}〜{span['T2'][1]} の {span['T2'][2]} か月",
             "", "| 年 | 本文を使える開示 | 株 × 日 | 5 社以上そろう日 | 読む一覧に出る開示 |", "|---|---|---|---|---|"]
    lines += [f"| {r.year} | {r.docs:,} | {r.pairs:,} | {r.days:,} | {r.listed:,} |" for r in table.itertuples(index=False)]
    warns = [f"⚠ {key} の月が {span[key][2]} か月で、{MIN_MONTHS} か月に届かない（判定しないことになる）" for key in ("T1", "T2") if span[key][2] < MIN_MONTHS]
    train = int(table.loc[table["year"] < FIRST_YEAR, "docs"].sum())
    if train < MIN_TRAIN:
        warns.append(f"⚠ {FIRST_YEAR} 年より前の、学ぶための開示が {train:,} 件しか無い（{MIN_TRAIN:,} 件は要る）")
    body = table[table["year"] >= FIRST_YEAR]
    for r in body.itertuples(index=False):
        if r.year < docs.index[-1].year and (r.docs < 1000 or r.days < 100):
            warns.append(f"⚠ {r.year} 年の数が少ない（本文を使える開示 {r.docs:,} 件・5 社以上そろう日 {r.days:,} 日）")
    return lines, warns


# --------------------------------------------------------------------------- 報告
def _pct(x: float, digits: int = 1) -> str:
    return "—" if not np.isfinite(x) else f"{x * 100:+.{digits}f}%"


def _num(x: float, digits: int = 2) -> str:
    return "—" if not np.isfinite(x) else f"{x:.{digits}f}"


def report(r: dict) -> str:
    """報告（markdown）。1 章が判定。"""
    names = {"T1": "T1 本文の調子の点数の上位 20% を 5 日持つ", "T2": "T2 読む一覧に出る開示の株を 5 日持つ"}
    out = ["# 本文を使う検証 T1・T2（docs/ir_text.md 4 章。事前登録 2026-11-29）", "",
           "**今残っている会社（生き残った会社）だけの検証で、結果は参考の扱い。どの結果でも、お金は入れない。計算は 1 回だけ。**", "",
           "## 1. 判定（どちらも「1 回目として」）", "",
           "| 記号 | 期間 | 月の数 | 差（年率・コストの後） | 前半 | 後半 | t 値（全期間） | t 値（後半） | 偶然より良い割合 | 判定 | 参考: 通し番号で数えた場合 |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for key in ("T1", "T2"):
        j = r[key]
        span = f"{j['start']:%Y-%m}〜{j['end']:%Y-%m}" if j["start"] is not None else "—"
        out.append(f"| {names[key]} | {span} | {j['n']} | {_pct(j['mean'] * 12)} | {_pct(j['mean1'] * 12)} | {_pct(j['mean2'] * 12)} | {_num(j['t'])} | {_num(j['t2'])} | "
                   + f"{_num(j['placebo'], 1)}% | **{j['verdict']}** | {j['verdict_ref']} |")
    c = r["chance"]
    rule = (f"- 条件: ①前半・後半とも平均がプラス ②後半だけで t 値 {T_MIN} 以上 ③全期間の t 値 {T_MIN} 以上 ④でたらめに選ぶより良い割合 {PLACEBO_MIN:.0f}% 以上。"
            "「使えそう」＝ 4 つとも。「まだ判断できない」＝ ①③④ を満たし ② に届かない。それ以外は「使えない」")
    flips = (f"- **偶然でもいくつ通るか**（判定は変えない）: 条件 ①〜③ を本物で満たしたのは {c['real']} つ。月ごとの符号をでたらめに入れ替えると、平均 {_num(c['mean'], 3)} つが通り、"
             f"1 つ以上通る割合は {_num(c['any'] * 100, 1)}%、本物の数以上が通る割合は {_num(c['atleast'] * 100, 1)}%")
    gross = (f"- コストの前の差（年率）: T1 {_pct(r['T1']['gross'] * 12)}・T2 {_pct(r['T2']['gross'] * 12)}"
             if SHORT not in (r["T1"]["verdict"], r["T2"]["verdict"]) else "- 数が足りない行があるので、コストの前の差は出さない")
    out += ["", rule,
            f"- 参考の列（判定ではない）: ③ の線を、通し番号 {TRIALS} 個の基準 {THRESHOLD:.3f} にしたもの",
            flips, gross,
            "", "## 2. 参考（判定しない。ここから良いものを選んで作り直さない）", "",
            "### 2.1 T1 の点数は、その場の値動き（学ぶ相手）を当てているか（学んでいない年での、順位の相関）", "",
            "| 年 | 学んだ文書 | 点数を付けた文書 | 使った箱 | 縮める強さ | 相関（学ぶ分の中で選んだとき） | 相関（学んでいない年） |", "|---|---|---|---|---|---|---|"]
    out += [f"| {y.year} | {y.n_train:,} | {y.n_test:,} | {y.bins:,} | {y.alpha:g} | {_num(y.valid, 3)} | {_num(y.oos, 3)} |" for y in r["years"].itertuples(index=False)]
    out += ["", "### 2.2 いちばん新しい年の学びで、重みの大きい文字 2 つ組", "",
            "- 上がる側: " + "・".join(r["words"]["up"]), "- 下がる側: " + "・".join(r["words"]["down"]), "",
            "### 2.3 ほかの帳（全銘柄の平均との差。年率・コストの前）", ""]
    out += [f"- {k}: {_pct(v * 12)}" for k, v in r["extras"].items()]
    out += ["", "## 3. データの数", "", "| 年 | 本文を使える開示 | 株 × 日 | 5 社以上そろう日 | 読む一覧に出る開示 |", "|---|---|---|---|---|"]
    out += [f"| {x.year} | {x.docs:,} | {x.pairs:,} | {x.days:,} | {x.listed:,} |" for x in r["counts"].itertuples(index=False)]
    out += ["", "## 4. 決まり（docs/ir_text.md 4 章の要約）", "",
            "- 13:00 までの開示はその日、後は次の営業日に使う。その日の引けで買って 5 営業日持つ。コストは往復 0.10%。月ごとに、日ごとの差を足す",
            (f"- T1: 文字 2 つ組（{BINS:,} 個の箱）の数から、使う日の引けまでの 2 営業日の値動き（全銘柄の平均との差）をリッジ回帰で学ぶ。"
             f"毎年、その年より前の開示だけで学び直す（{FIRST_YEAR} 年から）。学習済みの言語モデルは使わない"),
            f"- T2: 読む一覧の決まり（その会社で {D.YEARS} 年のうちに初めての題名・本文の違いが {D.DIFF_LINE} 以上）に当たる開示の株を全部。{T2_FROM[:7]} から",
            "- 本文は最初の 3 ページ（8,000 字まで）。決算短信は、そこが数字の表なので、文章の調子はほとんど入らない", ""]
    return "\n".join(out)
