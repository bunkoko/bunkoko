"""先の記録の見方 2 つ（docs/arxiv_calc.md 2.11・2.12。決まりは計算の前に書いた）。作った世界だけ・判定はしない・試した数に入れない。

AX-15  いつ見てもよい、証拠のメーター: 効き目が無ければ、何回見ても、20 を超えるのは 5% 以下
AX-21  うその警報の数を約束する見張り: ずれが無ければ、平均して 2 年に 1 回より多く鳴らない
"""

from __future__ import annotations

from functools import cache
from statistics import NormalDist

import numpy as np

from cfdbot import ax as A

# 2.11
WEEKS = 52
TAU = 2 / np.sqrt(WEEKS)                       # 効き目の大きさの見当（1 週ごと）。強さで言うと、0 から 2 くらいまで
LINE = 20.0                                    # 超えたら「強い証拠」
PROMISE = 1 / LINE                             # 効き目 0 で、いつか線を超える確率の上限（5%）
T_MIN = 1.65                                   # くらべる相手の、合格の線
WAIT = 26                                      # 毎週見る人が、始めて見る週
KINDS = {"bell": "釣り鐘の形", "jumpy": "ときどき大きな跳ねのある形（自由度 4 の t 分布）"}
WIDER = (1.2, 1.5)                             # 参考: 本当のふれが、先に決めたふれの何倍か（約束がくずれる例）
LARGER = 1.2                                   # 参考: 先に決めたふれが、本当のふれの何倍か（約束は守られるが、本物も見つけにくくなる例）
ALIKE = (0.1, 0.2)                             # 参考: ある週の成績が、前の週の成績に似ている度合い（約束がくずれる例）
CHUNK = 2_000                                  # 1 度に作る道の数（メモリを使いすぎないため。結果は変わらない）
# 2.12
BETS = np.array([0.03, 0.06, 0.12, 0.2])       # 4 つの賭け方
CUT = 4.5                                      # 値を切る所（ふだんのばらつきの何倍か）
YEARS_APART = 2                                # うその警報は、平均してこの年数に 1 回より多く鳴らない約束
OFF = 0.1                                      # 参考: ふだんの平均を、これだけ（ふだんのばらつきの何倍か）低く決めていたとき

_cdf = np.vectorize(NormalDist().cdf, otypes=[float])


# --------------------------------------------------------------------------- 2.11 メーター
def meter(total, weeks):
    """証拠のメーター。total ＝ 1 週ごとの成績（始める前に決めたふれで割った値）の合計、weeks ＝ 足した週の数。0 週なら 1。

    「効き目があるなら、効き目が無い場合の何倍、出やすい記録か」を、いろいろな大きさの効き目で平均したもの。
    """
    size = np.sqrt(weeks + 1 / TAU**2)
    u = total / size
    return 2 * _cdf(u) * np.exp(u**2 / 2) / (TAU * size)


def line(weeks: np.ndarray) -> np.ndarray:
    """メーターが 20 になる、値の合計（週の数ごと）。合計が大きいほどメーターも大きいので、はさみうちで出す。"""
    low, high = np.zeros(len(weeks)), 10 * np.sqrt(weeks + 1 / TAU**2)
    for _ in range(60):
        mid = (low + high) / 2
        over = meter(mid, weeks) > LINE
        low, high = np.where(over, low, mid), np.where(over, mid, high)
    return high


@cache
def _lines_until(weeks: int) -> np.ndarray:
    return line(np.arange(1, weeks + 1))


def running_t(z: np.ndarray) -> np.ndarray:
    """道ごと・週ごとの、その週までの t 値（ふれは、見えた値から測る）。"""
    k = np.arange(1, z.shape[1] + 1)
    total = z.cumsum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):         # 1 週目は、ばらつきが測れない（使わない）
        var = ((z**2).cumsum(axis=1) - total**2 / k) / (k - 1)
        return total / np.sqrt(k * var)


def passes(z: np.ndarray, years) -> dict[str, np.ndarray]:
    """見方ごとに、道 × 年数の「その年の終わりまでに、合格が出たか」。z は 道 × 週。"""
    ends = [WEEKS * y for y in years]
    over, good = z.cumsum(axis=1) > _lines_until(z.shape[1]), running_t(z) >= T_MIN
    weekly = good.copy()
    weekly[:, : WAIT - 1] = False
    three = good[:, [WEEKS - 1, 2 * WEEKS - 1, 3 * WEEKS - 1]].any(axis=1)

    def by_end(hit: np.ndarray) -> np.ndarray:
        return np.stack([hit[:, :e].any(axis=1) for e in ends], axis=1)

    return {"meter": by_end(over), "weekly": by_end(weekly), "three": np.stack([three] * len(ends), axis=1), "once": good[:, [e - 1 for e in ends]]}


def draws(rng: np.random.Generator, kind: str, shape: tuple[int, int]) -> np.ndarray:
    """平均 0・ばらつき 1 のくじ。"""
    return rng.standard_normal(shape) if kind == "bell" else rng.standard_t(4, shape) / np.sqrt(2)


def resembling(z: np.ndarray, rho: float) -> np.ndarray:
    """ばらつきは 1 のまま、前の週に rho だけ似た値の並びにする。z は 道 × 週 の、ばらばらのくじ。"""
    out = z.copy()
    for t in range(1, z.shape[1]):
        out[:, t] = rho * out[:, t - 1] + np.sqrt(1 - rho**2) * z[:, t]
    return out


def compute(paths: int = 20_000, years=(3, 5, 10), strengths=(0.0, 0.5, 1.0)) -> dict:
    """見方ごとに、合格が出る割合。強さがちがっても、同じくじを使う（強さの差だけを見るため）。

    wider・larger・alike は参考（釣り鐘のくじだけ）:
    wider は、効き目 0 で、ふれを小さく決めすぎていたとき、いちばん長い年数のうちに 20 を超える割合。
    larger は、強さ 1.0 の本物で、ふれを大きく決めすぎていたとき、年数ごとに 20 を超える割合。
    alike は、効き目 0 で、週の成績が前の週に似ているとき、いちばん長い年数のうちに 20 を超える割合。
    """
    rng, out = A.rng("AX-15"), {"paths": paths}
    limits, wider, alike = _lines_until(WEEKS * max(years)), dict.fromkeys(WIDER, 0), dict.fromkeys(ALIKE, 0)
    larger = np.zeros(len(years), dtype=int)
    for kind in KINDS:
        count: dict = {s: {} for s in strengths}
        for done in range(0, paths, CHUNK):
            z = draws(rng, kind, (min(CHUNK, paths - done), WEEKS * max(years)))
            if kind == "bell":
                total = z.cumsum(axis=1)
                for w in WIDER:
                    wider[w] += int((w * total > limits).any(axis=1).sum())
                for a in ALIKE:
                    alike[a] += int((resembling(z, a).cumsum(axis=1) > limits).any(axis=1).sum())
                over = (total + np.arange(1, z.shape[1] + 1) / np.sqrt(WEEKS)) / LARGER > limits
                larger += np.array([over[:, : WEEKS * y].any(axis=1).sum() for y in years])
            for s in strengths:
                for reader, hit in passes(z + s / np.sqrt(WEEKS), years).items():
                    count[s][reader] = count[s].get(reader, 0) + hit.sum(axis=0)
        out[kind] = {f"{s:g}": {reader: {str(y): n / paths for y, n in zip(years, c)} for reader, c in count[s].items()} for s in strengths}
    out["wider"] = {f"{w:g}": n / paths for w, n in wider.items()}
    out["larger"] = {f"{LARGER:g}": {str(y): float(n / paths) for y, n in zip(years, larger)}}
    out["alike"] = {f"{a:g}": n / paths for a, n in alike.items()}
    return out


READERS = {"meter": "**メーターが 20 を超えたら**（毎週見る）", "weekly": "毎週見て、t 値 1.65 を超えたら（始めの半年は見ない）",
           "three": "1・2・3 年目の終わりの 3 回だけ見て、t 値 1.65", "once": "決めた日に 1 回だけ見て、t 値 1.65"}


def lines(got: dict) -> list[str]:
    text = [f"証拠のメーターは、1 週ごとの成績を足していき、「効き目があると考えたほうが、何倍、自然な記録か」を 1 つの数字にしたもの。始めは 1 で、{LINE:.0f} を超えたら「強い証拠」と読む"
            f"（お金を入れてよいという意味ではない）。「強さ」は、1 年の平均の儲け ÷ 1 年のふれ。乱数で作った世界（{got['paths']:,} 本の道）で数えたもので、本物の相場の数字ではない。", ""]
    for n, (kind, name) in enumerate(KINDS.items(), 1):
        rows = [[label, *("・".join(A.pct(v) for v in (list(by[reader].values())[:1] if reader == "three" else by[reader].values())) for by in got[kind].values())]
                for reader, label in READERS.items()]
        text += [f"**表 {n}: 「合格」が出る割合（くじは、{name}）**", "",
                 *A.table(["見方", *("効き目 0（合格は、うそ）" if s == "0" else f"強さ {float(s):.1f} の本物" for s in got[kind])], rows), ""]
    text += ["- 数字は、3 年・5 年・10 年のうちに合格が出る割合（3 回だけ見る形は 3 年まで。1 回だけ見る形は、3 年目・5 年目・10 年目の終わりに見る場合）"]
    lie = max(v for kind in KINDS for v in got[kind]["0"]["meter"].values())
    only_new = "使えるのは、これから始める記録だけで、動いている記録には足さない"
    if lie <= PROMISE:
        text += [f"- **読み方**: 効き目 0 の世界で 20 を超えたのは、10 年見続けても、多くて {A.pct(lie, 1)}。5% 以下なので、約束どおり。{only_new}"]
    else:
        text += [f"- **読み方**: ⚠ 効き目 0 の世界で 20 を超えたのが {A.pct(lie, 1)} あり、5% より多い。約束どおりではない。{only_new}"]
    slow, once = got["bell"]["1"]["meter"]["3"], got["bell"]["1"]["once"]["3"]
    text += [f"- 強さ 1.0 の本物でも、3 年のうちに 20 を超えるのは {A.pct(slow)}（3 年目に 1 回だけ見るなら {A.pct(once)}）。"
             + ("何度見てもよいかわりに、答えが出るのは遅くなる" if slow < once else "何度見てもよいのに、答えが遅くならなかった")]
    broken, alike = ("、".join(f"{w}{unit}なら {A.pct(v)}" for w, v in got[k].items()) for k, unit in (("wider", " 倍"), ("alike", " ")))
    (size, seen), full = next(iter(got["larger"].items())), got["bell"]["1"]["meter"]["10"]
    text += ["- 約束が守られるのは、2 つがそろったとき: 本当のふれが、始める前に決めたふれより大きくない・ある週の成績が、前の週の成績に似ていない。"
             f"効き目 0 でも、10 年のうちに 20 を超えるのは、本当のふれが、決めたふれの {broken}。前の週との似ぐあいが {alike}",
             f"- 反対に、ふれを大きく決めすぎると、本物も見つけにくくなる: 本当の {size} 倍に決めると、強さ 1.0 の本物が、10 年のうちに 20 を超えるのは、{A.pct(full)} から {A.pct(seen['10'])} に下がる"]
    return text


# --------------------------------------------------------------------------- 2.12 見張り
def advance(evidence: np.ndarray, values: np.ndarray) -> np.ndarray:
    """見張りを、記録 1 回ぶん進める。evidence は 道 × 賭け方、values は 道ごとの値（ふだんのばらつきで割ったもの）。"""
    return (evidence + 1) * (1 + BETS * np.clip(values, -CUT, CUT)[:, None])


def until_alarm(rng, evidence: np.ndarray, shift: float, line: float) -> np.ndarray:
    """evidence から始めて、鳴るまでの記録の数（道ごと。1 回目で鳴れば 1）。値 ＝ ずれ ＋ くじ。全部の道が鳴るまで進める。"""
    count, waiting, n = np.zeros(len(evidence), dtype=int), np.arange(len(evidence)), 0
    while len(waiting):
        n += 1
        evidence = advance(evidence, shift + rng.standard_normal(len(waiting)))
        rang = evidence.mean(axis=1) > line
        count[waiting[rang]] = n
        waiting, evidence = waiting[~rang], evidence[~rang]
    return count


def quiet(rng, paths: int, records: int, line: float) -> np.ndarray:
    """ずれの無い記録が続いた後の、見張りの中身。途中でうその警報が鳴った道は、0 から数え直す。"""
    evidence = np.zeros((paths, len(BETS)))
    for _ in range(records):
        evidence = advance(evidence, rng.standard_normal(paths))
        evidence[evidence.mean(axis=1) > line] = 0.0
    return evidence


def compute_watch(paths: int = 20_000, rates=(250, 50, 20), shifts=(0.5, 1.0, 2.0)) -> dict:
    """1 年の記録の数ごとに、うその警報の間隔（年）と、気づくまでの月の数（まん中）。low は参考: ふだんの平均を OFF だけ低く決めていたときの、鳴る間隔（年）。

    鳴ったら 0 から数え直すので、うその警報の間隔の平均は、始めてから 1 回目に鳴るまでの平均と同じ。
    """
    rng, out = A.rng("AX-21"), {"paths": paths}
    for rate in rates:
        limit, new = YEARS_APART * rate, np.zeros((paths, len(BETS)))
        false = until_alarm(rng, new, 0.0, limit) / rate
        warm = quiet(rng, paths, rate, limit)

        def months(start: np.ndarray) -> dict[str, float]:
            return {f"{s:g}": float(np.median(until_alarm(rng, start, s, limit))) * 12 / rate for s in shifts}

        out[str(rate)] = {"gap": float(false.mean()), "in_three_years": float(np.mean(false <= 3)), "first": months(new), "later": months(warm)}
    for rate in rates:                                           # 参考（後から足したので、上の数字のくじが変わらないように、最後に回す）
        out[str(rate)]["low"] = float(until_alarm(rng, np.zeros((paths, len(BETS))), OFF, YEARS_APART * rate).mean() / rate)
    return out


def _span(low: str, high: str) -> str:
    """幅。両はしが同じ書き方なら、1 つだけ書く。"""
    return low if low == high else f"{low}〜{high}"


def lines_watch(got: dict) -> list[str]:
    rates = {r: v for r, v in got.items() if r != "paths"}
    shifts = list(next(iter(rates.values()))["first"])
    rows = [[f"1 年に {r} 回", *(f"{v['first'][s]:.1f}（{v['later'][s]:.1f}）" for s in shifts), f"{v['gap']:.1f} 年に 1 回"] for r, v in rates.items()]
    gaps, early = [v["gap"] for v in rates.values()], [v["in_three_years"] for v in rates.values()]
    if min(gaps) >= YEARS_APART:
        kept = f"うその警報は、平均して {_span(f'{min(gaps):.1f}', f'{max(gaps):.1f}')} 年に 1 回。「{YEARS_APART} 年に 1 回より多く鳴らない」の約束どおり。"
    else:
        kept = f"⚠ うその警報が、平均して {min(gaps):.1f} 年に 1 回鳴った。約束より多く鳴っている。"
    low = "・".join(f"{v['low']:.1f} 年に 1 回（{'1 年に ' if i == 0 else ''}{r} 回{'の記録' if i == 0 else ''}）" for i, (r, v) in enumerate(rates.items()))
    return ["記録の値（たとえば「実際のコスト − 置いたコスト」）が、ふだんより上にずれ始めたら知らせる見張り。下へのずれでは鳴らない（下も見るなら、もう 1 つ要る。そのぶん、うその警報も増える）。"
            f"乱数で作った世界（{got['paths']:,} 本の道）で数えたもので、本物の記録の数字ではない。", "",
            "**表 1: ずれが起きてから、気づくまでの月の数（まん中）**", "",
            *A.table(["記録の数", *(f"ずれ {float(s):g} 倍" for s in shifts), "うその警報（ずれが無いとき。平均）"], rows), "",
            "- ずれの大きさは、ふだんのばらつきの何倍か。かっこの外は、記録の始めからずれていた場合、かっこの中は、ずれの無い 1 年の後で、ずれが起きた場合"
            "（その 1 年の分が少し積み上がっているので、早く気づく。その間に、うその警報が鳴ったら、0 から数え直す）",
            f"- **読み方**: {kept}使い道は「実際のコストと、置いたコストの差」のような見張り（docs/all_means.md の SM-9）。M2 などの警報は変えない",
            f"- 約束が守られるのは、「ふだんの平均」を正しく決めてあるとき。ふだんの平均を、ばらつきの {OFF:g} 倍だけ低く決めていると、鳴るのは {low}に増える",
            f"- 「平均」なので、ずれが無くても、始めの 3 年のうちに 1 回は鳴ることが {_span(A.pct(min(early)), A.pct(max(early)))} ある。1 回鳴っただけで、ずれたと決めない"]


PARTS = (A.Part("11", "いつ見てもよい、証拠のメーター", "AX-15", compute, lines),
         A.Part("12", "うその警報の数を約束する見張り", "AX-21", compute_watch, lines_watch))
