"""止める線に、運だけで届く確率（AX-11）と、大きく減らない条件をつけた、賭ける割合（AX-12）。決まりは docs/arxiv_calc.md 2.1・2.2。

相場のデータは使わない: 乱数で作った世界と、式だけ。「強さ」＝ 1 年の平均の儲け ÷ 1 年のふれ。
"""

from __future__ import annotations

from itertools import islice
from math import exp, log, sqrt
from statistics import NormalDist

import numpy as np

from cfdbot import ax as A

PATHS = 40_000
YEARS = (1, 3, 5, 10)
STRENGTHS = (0.0, 0.15, 0.25, 0.37, 0.5, 1.0)
FALL_STRENGTHS = (0.0, 0.25, 0.5, 1.0)         # 表 3
OWNERS = {"EA": (0.40, (0.10, 0.13)), "暗号資産": (0.20, (0.07, 0.10, 0.15, 0.20))}      # 止める線と、1 年のふれ
PAIR = (0.0, 0.5)                              # 「もう効いていない」と「ちゃんと効いている」（表 2・4・5）
LOOK = 3                                       # 読み方と、表 2・4・5 で見る年数
AMOUNTS = (1.0, 0.5, 0.25)                     # 表 5: 再開する量（元の量の何倍か）
CARRY, SPREAD = 0.98, 0.4                      # 荒れる時期が続く形: ふれの対数が前の日から引き継ぐ割合と、ばらつき
FEW, TIMES = 0.10, 3.0                         # 読み方 ①（強さ 0 で届く割合が、これより小さい）・②（強さ 0.5 のときの、何倍届くか）
# AX-12
PROMISES = ((0.6, 0.05), (0.7, 0.10), (0.5, 0.05))             # 「始めのお金の a 倍を下回る確率を b 以下に」の a と b。はじめの 1 つを、表 2 で使う
PROMISE_STRENGTHS = (0.15, 0.25, 0.37, 0.5, 1.0)
LIKELY = (0.15, 0.37)                          # 今までに良く見えた成績の、割り引いた強さの範囲（docs/reading_aids.md 7.1）


# --------------------------------------------------------------------------- くじ（平均 0・ばらつき 1。1 日に、道の数だけ引く）
def bell(paths: int):
    """釣り鐘の形。名前が同じなので、何度呼んでも、同じ道の同じ日には、同じくじが出る。"""
    rng = A.rng("止める線・釣り鐘")
    while True:
        yield rng.standard_normal(paths)


def jumps(paths: int):
    """大きな跳ねのある形（自由度 4 の t 分布。そのままだと、ばらつきが √2 なので割る）。"""
    rng = A.rng("止める線・大きな跳ね")
    while True:
        yield rng.standard_t(4, paths) / sqrt(2)


def storms(paths: int):
    """荒れる時期が続く形。釣り鐘のくじに、ゆっくり変わる「ふれの倍率」を掛ける。倍率の 2 乗の平均は 1（長い目で見た年のふれは同じ）。

    始めの日の荒れ具合も、長い目で見た散らばり方から引く（全部の道が「ふつうの日」から始まるのではない）。
    """
    rng = A.rng("止める線・荒れる時期")
    rough = SPREAD * rng.standard_normal(paths)                # ふれの対数
    while True:
        yield rng.standard_normal(paths) * np.exp(rough - SPREAD**2)
        rough = CARRY * rough + SPREAD * sqrt(1 - CARRY**2) * rng.standard_normal(paths)


# --------------------------------------------------------------------------- AX-11
def touch(cells, years=YEARS, paths: int = PATHS, luck=bell) -> np.ndarray:
    """線に届いた道の割合（cells の並び × years の並び）。cells は（線, 1 年のふれ, 強さ）。

    u ＝ 資産 ÷ それまでの最高値（始めの 1 も数える）。1 日ごとに、u × (1 ＋ 1 日の変化)。1 を超えたら、そこが新しい最高値なので 1 に戻す。
    """
    line, swing, strength = np.asarray(cells, dtype=float).T
    mean, step = 1 + strength * swing / A.DAYS, swing / sqrt(A.DAYS)
    u, low, out = np.ones((len(cells), paths)), np.ones((len(cells), paths)), []
    for day, z in enumerate(islice(luck(paths), A.DAYS * max(years)), 1):
        for i in range(len(cells)):                            # 1 つずつのほうが速い（計算の途中が、小さな置き場に収まる）
            u[i] *= mean[i] + step[i] * z
            np.minimum(u[i], 1.0, out=u[i])
            np.minimum(low[i], u[i], out=low[i])
        if day in [A.DAYS * y for y in years]:
            out.append((low <= 1 - line[:, None]).mean(axis=1))
    return np.array(out).T


def falls(strengths, years=YEARS, paths: int = PATHS, luck=bell) -> tuple[np.ndarray, np.ndarray]:
    """足し算で数えた下げ（強さ × 年数 × 道）: いちばん深い下げ（1 年のふれを 1 とする）と、前の高値を下回り続けた、いちばん長い年数。

    期間の終わりに、まだ取り戻していない分も、そこまでの長さで数える。
    """
    shape = (len(strengths), paths)
    down, deep, away, long = np.zeros(shape), np.zeros(shape), np.zeros(shape), np.zeros(shape)
    out = []
    for day, z in enumerate(islice(luck(paths), A.DAYS * max(years)), 1):
        for i, s in enumerate(strengths):
            down[i] = np.maximum(down[i] - s / A.DAYS - z / sqrt(A.DAYS), 0.0)                # 前の高値からの下げ。0 なら、取り戻した
            np.maximum(deep[i], down[i], out=deep[i])
            away[i] = (away[i] + 1) * (down[i] > 0)
            np.maximum(long[i], away[i], out=long[i])
        if day in [A.DAYS * y for y in years]:
            out.append((deep.copy(), long / A.DAYS))
    deep, long = zip(*out)
    return np.stack(deep, axis=1), np.stack(long, axis=1)


def belief(none: float, works: float) -> tuple[float | None, float | None]:
    """始めは半々（もう効いていないか、ちゃんと効いているか）と置いたときの、「もう効いていない」見込み。線に届いた後と、届かなかった後。"""
    def share(a, b):
        return float(a / (a + b)) if a + b > 0 else None
    return share(none, works), share(1 - none, 1 - works)


def chances(paths: int = PATHS) -> dict:
    """2.1 の表 1〜5 の数字。rows ＝ 線とふれの組（[だれの線, 線, 1 年のふれ]）。どの表も、道ごと・日ごとに同じくじを使う。"""
    rows = [[who, line, v] for who, (line, swings) in OWNERS.items() for v in swings]
    reach = touch([(line, v, s) for _, line, v in rows for s in STRENGTHS], paths=paths).reshape(len(rows), len(STRENGTHS), len(YEARS))

    def ends(luck):
        return touch([(line, v, s) for _, line, v in rows for s in PAIR], (LOOK,), paths, luck).reshape(len(rows), len(PAIR))

    three = reach[:, [STRENGTHS.index(s) for s in PAIR], YEARS.index(LOOK)]
    after, quiet = zip(*(belief(*x) for x in three))
    line, swings = OWNERS["暗号資産"]
    again = touch([(line, v * a, s) for v in swings for s in PAIR for a in AMOUNTS], (LOOK,), paths)
    deep, long = (np.quantile(x, [0.5, 0.9, 0.95], axis=2).transpose(1, 2, 0) for x in falls(FALL_STRENGTHS, paths=paths))
    return {"paths": paths, "years": list(YEARS), "strengths": list(STRENGTHS), "rows": rows, "reach": reach, "jumps": ends(jumps), "storms": ends(storms),
            "fall_strengths": list(FALL_STRENGTHS), "deep": deep, "long": long, "after": list(after), "quiet": list(quiet),
            "again": again.reshape(len(swings), len(PAIR), len(AMOUNTS))}


# --------------------------------------------------------------------------- AX-12
def largest(strength: float, keep: float, chance: float) -> float:
    """「いつか、始めのお金の keep 倍を下回る確率を chance 以下に」を守れる、1 年のふれの上限。"""
    return 2 * strength / (1 + log(chance) / log(keep))


def needed(swing: float, keep: float, chance: float) -> float:
    """同じ約束を、このふれで守るのに要る強さ（largest の逆向き）。"""
    return swing * (1 + log(chance) / log(keep)) / 2


def below(keep: float, swing: float, strength: float, years: float) -> float:
    """years 年のうちに、始めのお金の keep 倍まで減る確率（1 日ごとではなく、切れ目なく動くとした式）。"""
    phi, line, grow, spread = NormalDist().cdf, log(keep), strength * swing - swing**2 / 2, swing * sqrt(years)
    return phi((line - grow * years) / spread) + exp(2 * grow * line / swing**2) * phi((line + grow * years) / spread)


def sizes() -> dict:
    """2.2 の表 1・2 の数字。rows ＝ [だれの, 1 年のふれ, 要る強さ, 強さ 0.25 で 3 年・10 年, 強さ 0.5 で 3 年・10 年]。"""
    keep, chance = PROMISES[0]
    rows = [[who, v, needed(v, keep, chance), *(below(keep, v, s, y) for s in (0.25, 0.5) for y in (3, 10))] for who, (_, swings) in OWNERS.items() for v in swings]
    return {"promises": [list(x) for x in PROMISES], "strengths": list(PROMISE_STRENGTHS), "rows": rows,
            "largest": np.array([[largest(s, *x) for s in PROMISE_STRENGTHS] for x in PROMISES])}


# --------------------------------------------------------------------------- 計算の前に決めた読み方（2.1 の ①・②。暗号資産の「1 年のふれ」でも使う）
def silent(none: float) -> bool:
    """①: 効き目が無くても、めったに届かない線（＝「もう効いていないこと」を教えてくれない）。"""
    return bool(none < FEW)


def telling(none: float, works: float) -> bool:
    """②: 効き目が無いときのほうが、はっきり届きやすい線（＝ 届いたら、おかしいの印になる）。1 本も届かなければ、印とは呼ばない。"""
    return bool(none > 0 and none >= TIMES * works - 1e-12)                                    # 1e-12: ちょうど 3 倍を、計算の端数で落とさない


# --------------------------------------------------------------------------- 報告の行
def _swing(v: float) -> str:
    return A.pct(v, 0 if abs(v * 100 - round(v * 100)) < 1e-9 else 1)


def _names(rows, picked) -> list[str]:
    """選んだ組を、だれのものかでまとめる: ["EA のふれ 13%", "暗号資産のふれ 15%・20%"]。"""
    out = []
    for who in OWNERS:
        swings = [_swing(r[-1]) for r, yes in zip(rows, picked) if yes and r[0] == who]
        if swings:
            out.append(f"{_of(who)}ふれ {'・'.join(swings)}")
    return out


def _of(who: str) -> str:
    """「EA の」「暗号資産の」（アルファベットの後ろだけ、間をあける）。"""
    return f"{who} の" if who.isascii() else f"{who}の"


def _belief(x: float | None) -> str:
    return "–" if x is None else A.pct(min(x, 0.9999))                                          # 1 本も届かなかったからといって、「まちがいなく」とは書かない


def chance_lines(got: dict) -> list[str]:
    rows, reach, years, strengths = got["rows"], np.asarray(got["reach"]), got["years"], got["strengths"]
    three = reach[:, [strengths.index(s) for s in PAIR], years.index(LOOK)]
    heads = [f"{who} {A.pct(line)}" for who, line, _ in rows]
    text = [f"「強さ」は、1 年の平均の儲け ÷ 1 年のふれ。0 は「もう効いていない」、0.5 は「ちゃんと効いている」とする。乱数で作った世界（{got['paths']:,} 本の道）で数えたもので、本物の相場の数字ではない。", ""]

    # 表 1 と、読み方 ①
    text += ["**表 1: 止める線に、1 度でも届く確率**", ""]
    text += A.table(["線", "1 年のふれ", "年数", *(f"強さ {s:g}" for s in strengths)],
                    [[heads[i], _swing(r[2]), f"{y} 年", *(A.pct(x) for x in reach[i, :, k])] for i, r in enumerate(rows) for k, y in enumerate(years)])
    text.append("")
    if any((np.asarray(got[k]) == 0).any() for k in ("reach", "jumps", "storms", "again")):
        text += [f"「0%」は、{got['paths']:,} 本のうち、届いた道が 1 本も無かった、という意味（絶対に起きない、ではない）。", ""]
    few = [silent(x) for x, _ in three]
    for who, (line, _) in OWNERS.items():
        mine = [r[0] == who for r in rows]
        quiet = "・".join(_swing(r[2]) for r, m, f in zip(rows, mine, few) if m and f)
        loud = "・".join(_swing(r[2]) for r, m, f in zip(rows, mine, few) if m and not f)
        if quiet:
            text.append(f"- 読み方 ①: **{_of(who)} {A.pct(line)} の線（ふれ {quiet}）は、「もう効いていないこと」を教えてくれる線ではない**（効き目が無くても、{LOOK} 年で届くのは 10 回に 1 回より少ない）")
        if loud:
            text.append(f"- 読み方 ①: {_of(who)} {A.pct(line)} の線は、ふれ {loud} では、効き目が無ければ 10 回に 1 回以上は届く（{LOOK} 年）")

    # 表 2
    shapes = [three, np.asarray(got["jumps"]), np.asarray(got["storms"])]
    text += ["", f"**表 2: くじの形を替えたとき（{LOOK} 年。それぞれ「強さ 0／強さ 0.5」）**", ""]
    text += A.table(["線", "1 年のふれ", "釣り鐘の形（表 1）", "大きな跳ねがある", "荒れる時期が続く"],
                    [[heads[i], _swing(r[2]), *("／".join(A.pct(x) for x in s[i]) for s in shapes)] for i, r in enumerate(rows)])
    changed = [any((silent(s[i][0]), telling(*s[i])) != (silent(three[i][0]), telling(*three[i])) for s in shapes[1:]) for i in range(len(rows))]
    text += ["", f"①・② の読みが変わるもの: {'・'.join(_names(rows, changed))}。この組の読みは、くじの形しだい。" if any(changed)
             else "くじの形を替えても、①・② の読みは、どれも同じ。", ""]

    # 表 3
    deep, long = np.asarray(got["deep"]), np.asarray(got["long"])
    for name, x, digits, note in (("深さ", deep, 2, "いちばん深い下げが、1 年のふれの何倍か"), ("長さ", long, 1, "前の高値を下回り続けた、いちばん長い年数")):
        text += [f"**表 3（{name}）: {note}（まん中／10 回に 1 回／20 回に 1 回）**", ""]
        text += A.table(["強さ", *(f"{y} 年のうち" for y in years)],
                        [[f"{s:g}", *("／".join(f"{v:.{digits}f}" for v in x[i, k]) for k in range(len(years)))] for i, s in enumerate(got["fall_strengths"])])
        text.append("")
    i, k = got["fall_strengths"].index(PAIR[1]), years.index(LOOK)
    text += [f"ちゃんと効いていても（強さ {PAIR[1]:g}）、{LOOK} 年のうちに、10 回に 1 回は「ふれの {deep[i, k, 1]:.2f} 倍」より深く減る（ふれ 10% なら {deep[i, k, 1] * 10:.0f}% ほど）。"
             f"長さも、別に数えて 10 回に 1 回は、{long[i, k, 1]:.1f} 年より長く、前の高値に戻らない。期間の終わりに、まだ戻っていない分も、そこまでの長さで数えた。", ""]

    # 表 4 と、読み方 ②
    sign = [telling(*x) for x in three]
    text += [f"**表 4: {LOOK} 年見た後の、「もう効いていない」見込み（始めは半々とする）**", ""]
    text += A.table(["線", "1 年のふれ", "強さ 0 は、強さ 0.5 の何倍届くか", "届いた後", "届かなかった後", "読み方 ②"],
                    [[heads[i], _swing(r[2]), _ratio(*three[i]), _belief(got["after"][i]), _belief(got["quiet"][i]),
                      ("届いたら、おかしいの印になる" if sign[i] else "印としては弱い") + ("（1 本も届かない）" if three[i][0] == 0 else "")] for i, r in enumerate(rows)])
    text += ["", "届かなかった後の見込みが 50% に近いほど、「届いていない」ことからは、何も分からない（効いている印にはならない）。", ""]

    # 表 5
    again = np.asarray(got["again"])
    mine = [r for r in rows if r[0] == "暗号資産"]
    share = {1.0: "元の量", 0.5: "半分", 0.25: "4 分の 1 "}
    text += [f"**表 5: 暗号資産が線で止まった後、再開してから {LOOK} 年のうちに、もう一度 20% に届く確率（強さ 0／強さ 0.5）**", ""]
    text += A.table(["元の 1 年のふれ", *(f"{share[a]}で再開" for a in AMOUNTS)],
                    [[_swing(r[2]), *("／".join(A.pct(x) for x in again[i, :, k]) for k in range(len(AMOUNTS)))] for i, r in enumerate(mine)])
    text += ["", "再開した時の資産を、新しい高値として数え直した場合。始めの高値から数えると、2 回合わせて 36% ほどの下げになる（0.8 × 0.8 ＝ 0.64）。",
             "", "読み方 ③: 止める線は、この表では変えない（変えるかどうかは、利用者が決める）。ふれと強さが、ずっと同じだと置いた数字なので、本当の下げは、これより深く、長くなりやすい。"]
    return text


def _ratio(none: float, works: float) -> str:
    if none == 0:
        return "くらべられない"
    return f"{none / works:.1f} 倍" if works > 0 else "強さ 0.5 では 1 本も届かない"


def size_lines(got: dict) -> list[str]:
    def promise(keep, chance):
        return f"{keep * 10:.0f} 割を下回る確率を {A.pct(chance)} 以下"
    text = ["「いつか、始めのお金の何割かを下回る確率を、これ以下にする」という約束を守れる量を、式で出したもの。量は「1 年のふれ」で表す。", "",
            "**表 1: 約束を守れる、1 年のふれの上限**", ""]
    text += A.table(["約束", *(f"強さ {s:g}" for s in got["strengths"])], [[promise(*p), *(A.pct(x, 1) for x in row)] for p, row in zip(got["promises"], np.asarray(got["largest"]))])
    low, high = LIKELY
    over = [r[2] > high for r in got["rows"]]
    text += ["", f"**表 2: この量で「{promise(*got['promises'][0])}」を守るのに要る強さと、6 割を下回る確率**", ""]
    text += A.table(["だれの", "1 年のふれ", "要る強さ", f"割り引いた強さ（{low:g}〜{high:g}）とくらべて", "強さ 0.25 なら（3 年／10 年）", "強さ 0.5 なら（3 年／10 年）"],
                    [[who, _swing(v), f"{need:.2f}", "**守れない見込みのほうが高い**" if o else "範囲の中" if need >= low else "範囲より下", "／".join(A.pct(x) for x in p[:2]), "／".join(A.pct(x) for x in p[2:])]
                     for (who, v, need, *p), o in zip(got["rows"], over)])
    names = _names([r[:2] for r in got["rows"]], over)
    text += ["", f"読み方: {low:g}〜{high:g} は、今までに良く見えた成績を、偶然の分だけ割り引いた強さ。約束を守れない見込みのほうが高いのは、{'・'.join(names)}。"
             if names else f"読み方: 要る強さが、割り引いた強さの範囲（{low:g}〜{high:g}）より上のものは、無い。",
             "", "約束は「いつまでも続けたとき」のもので、3 年・10 年の確率は、それより小さい。下げは「始めのお金から」で数えていて、高値から数える止める線より甘い。量は、この表では変えない（決めるのは利用者）。"]
    return text


PARTS = (
    A.Part("1", "止める線に、運だけで届く確率", "AX-11", chances, chance_lines),
    A.Part("2", "大きく減らない条件をつけた、賭ける割合", "AX-12", sizes, size_lines),
)
