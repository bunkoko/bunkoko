"""docs/jquants_more.md の 2・5・6 章に書いた、3 つの数え方（相場のデータは使わない。作った数字だけ。20 秒ほど）。

①コストが往復 0.5% のときの、通る見込み ②似た検証が混ざるとき、効き目が 1 つも無くても、1 つ以上通る割合
③同じ年代の研究の成績を見て選んだ形は、効き目が無くても、どれくらい通るか
動かし方: リポジトリの一番上で  python3 docs/team_20261224/luck.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cfdbot import reading as R  # noqa: E402



def halves(y):
    m = round(y * 12)
    return m // 2, m - m // 2


print("① コスト 0.5%（往復 +0.4 ポイント × 1 年の入れ替えの回数）")
for k, name, mid, swing, years, turns in ((10, "30 日", 2.5, 6.5, 18.4, 245 / 30), (16, "60 日", 2.0, 7, 16.8, 245 / 59), (13, "60 日", 1.5, 6, 18.4, 245 / 60),
                                          (14, "60 日", 1.8, 6.5, 18.0, 245 / 60), (1, "1 年", 2.5, 7, 17.4, 1), (38, "月 1 回", 2.0, 5, 17.4, 2.5)):
    low = mid - 0.4 * turns
    print(k, name, f"{mid} → {low:.1f}%", f"{100 * R.pass_share(*halves(years), mid / swing, paths=60_000):.0f}% → {100 * R.pass_share(*halves(years), low / swing, paths=60_000):.0f}%")

rng = np.random.default_rng(5)
N, M = 40_000, 209
H1 = M // 2


def t_value(z):
    return z.mean(1) / (z.std(1, ddof=1) / np.sqrt(z.shape[1]))


def passed(x):                                  # x: (回, 月)。合格の条件 ①〜③
    a, b = x[:, :H1], x[:, H1:]
    return (a.mean(1) > 0) & (b.mean(1) > 0) & (t_value(b) >= 1.65) & (t_value(x) >= 1.65)


print("② 8 個のうち 1 つ以上通る（効き目 0）")
for cheap, rest in ((0.0, 0.0), (0.7, 0.1), (0.8, 0.2), (0.9, 0.2)):
    hit, tot = np.zeros(N, bool), 0.0
    common, market = rng.standard_normal((N, M)), rng.standard_normal((N, M))
    xs = []
    for i in range(7):                          # 1・2・3・38（安さ）と 10・16・20
        g = rng.standard_normal((N, M))
        xs.append(np.sqrt(cheap) * common + np.sqrt(1 - cheap) * g if i < 4 else np.sqrt(rest) * market + np.sqrt(1 - rest) * g)
    bundle = (sum(xs[:4]) / 4 / np.std(sum(xs[:4]) / 4) + xs[4] + xs[5] + xs[6]) / 4
    for x in xs + [bundle]:
        p = passed(x)
        hit |= p
        tot += p.mean()
    print(f"安さどうしの似かた {cheap}・ほか {rest}: 1 つ以上 {100 * hit.mean():.0f}%・平均 {tot:.2f} 個")
print("③ 同じ年代の研究で t 値 1 以上だったから選んだ形（効き目 0）")
for rho in (0.0, 0.3, 0.5, 0.7, 0.9):
    old = rng.standard_normal((N, M))
    new = rho * old + np.sqrt(1 - rho ** 2) * rng.standard_normal((N, M))
    sel = t_value(old) >= 1
    print(f"似かた {rho}: {100 * passed(new)[sel].mean():.0f}%（選んだ {100 * sel.mean():.0f}%）")
