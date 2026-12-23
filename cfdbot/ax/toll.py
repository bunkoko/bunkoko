"""選んだ数字の「通行料」（AX-13）と、いちばん良い 1 つを選ぶ代金（AX-3）。決まりは docs/arxiv_calc.md 2.3（計算する前に書いたもの）。

相場のデータは使わない。表 1・2 は式だけ、表 3 は乱数で作った世界。判定はしない・済んだ検証は作り直さない。
"""

from __future__ import annotations

import numpy as np

from cfdbot import ax as A

# 表 1: 過去の強さ・選んだ数字の個数・年数
SEEN, COUNTS, YEARS = (0.3, 0.6, 1.0), (1, 3, 5, 10), (5, 10, 17, 25)
# 表 2: 決め直すもの・個数・年数・今の強さ（docs/arxiv_methods.md の AX-13。全体の量は数えないので、11 の重みは 10 個）
CASES = (("束ねた 11 の方法の重み", 10, 16, 1.62), ("M2 に、別の方法を 1 つ足す重み", 1, 17, 0.60))
# 表 3（作った世界）: 形の数・過去の年数・本当の強さの平均とばらつき・成績どうしの似ぐあい・回数
SHAPES, PAST, MEAN = 8, 10, 0.3
SPREADS, LIKES, WORLDS = (0.0, 0.1, 0.2), (0.5, 0.7, 0.9), 20_000


# --------------------------------------------------------------------------- AX-13
def after_toll(seen, count: int, years: float):
    """本番で見込める強さ ＝ 過去の強さ − 選んだ数字の個数 ÷（年数 × 過去の強さ）。"""
    return seen - count / (years * seen)


def break_even(now: float, count: int, years: float) -> float:
    """数字を count 個決め直した後の過去の強さが、いくつを超えれば、通行料を引いても、今の強さ（now）より上か。"""
    return float((now + np.sqrt(now**2 + 4 * count / years)) / 2)


# --------------------------------------------------------------------------- AX-3
def choose(worlds: int = WORLDS) -> list[dict]:
    """8 通りの形から「過去 10 年でいちばん良かった 1 つ」を選んだときと、同じ額ずつ一緒に持ったときの、その後の強さ（世界の平均）。

    成績は、どの形も 1 年のふれが 1。過去に見えた強さ ＝ 本当の強さ ＋ 運（ばらつき 1/10、似ぐあい like）。くじは、9 つの場合で同じものを使う（くらべやすくするため）。
    """
    rng = A.rng("いちばん良い 1 つを選ぶ")
    fate, shared, own = rng.standard_normal((worlds, SHAPES)), rng.standard_normal((worlds, 1)), rng.standard_normal((worlds, SHAPES))
    rows = []
    for spread in SPREADS:
        true = MEAN + spread * fate
        for like in LIKES:
            seen = true + (np.sqrt(like) * shared + np.sqrt(1 - like) * own) / np.sqrt(PAST)
            best = seen.argmax(axis=1)[:, None]
            rows.append({"spread": spread, "like": like, "seen": float(np.take_along_axis(seen, best, axis=1).mean()), "later": float(np.take_along_axis(true, best, axis=1).mean()),
                         "together": float(true.mean()) / float(np.sqrt(like + (1 - like) / SHAPES))})
    return rows


# --------------------------------------------------------------------------- 報告（docs/arxiv_calc.md 2.3）
def compute(worlds: int = WORLDS) -> dict:
    return {"toll": [{"seen": s, "count": k, "later": [after_toll(s, k, y) for y in YEARS]} for s in SEEN for k in COUNTS],
            "even": [{"what": what, "count": k, "years": y, "now": now, "line": break_even(now, k, y)} for what, k, y, now in CASES],
            "worlds": worlds, "choose": choose(worlds)}


def _where(rows: list[dict]) -> str:
    """9 つの場合のうちの、どれか。"""
    return "、".join(f"ばらつき {s:g} の似ぐあい " + "・".join(f"{r['like']:g}" for r in rows if r["spread"] == s) for s in dict.fromkeys(r["spread"] for r in rows))


def _reading(rows: list[dict]) -> list[str]:
    """計算の前に決めた読み方: 一緒に持つほうが上なら、平均を 1 つとして数える形を先に考える。場合によってちがえば、上だった場合にだけ当てはめる。"""
    better, shape = [r for r in rows if r["together"] > r["later"]], "「何通りもの平均を 1 つとして数える」形を先に考える"
    if len(better) == len(rows):
        said = [f"- **{len(rows)} つの場合の全部で、一緒に持つほうが上。これから登録する検証は、{shape}**"]
    elif not better:
        said = [f"- **{len(rows)} つの場合の全部で、選んだ 1 つのほうが上。**{shape}理由は、この表からは出ない"]
    else:
        said = [f"- **一緒に持つほうが上なのは、{len(rows)} つの場合のうち {len(better)} つ（{_where(better)}）。** 形どうしの本当の強さがちがうほど、動きが似ているほど、選んだ 1 つのほうが上になりやすい",
                f"- {shape}のは、上の {len(better)} つに当てはまりそうなとき（どれに当てはまるかは、成績を見る前には、はっきり分からない）"]
    return [*said, "- 済んだ検証は作り直さない"]


def lines(got: dict) -> list[str]:
    rows = got["choose"]
    gaps = [r["seen"] - r["later"] for r in rows]
    return ["**表 1: 選んだ分を引いた、本番で見込める強さ**", "",
            "過去の成績を見て数字を選ぶと、その分だけ、過去は良く見える。この、選んだ分だけ引く量を「通行料」と呼ぶ。本番で見込める強さ ＝ 過去の強さ − 選んだ個数 ÷（年数 × 過去の強さ）。", "",
            *A.table(["過去の強さ", "選んだ個数", *(f"{y} 年" for y in YEARS)],
                     [[f"{r['seen']:.2f}", f"{r['count']} 個", *("0 より下" if x < 0 else f"{x:.2f}" for x in r["later"])] for r in got["toll"]]), "",
            "「0 より下」は、効き目がまったく無くても、それだけの個数を選べば、運だけで、それくらいは良く見えてしまう所。"
            "平均の話で、1 回ごとの結果は、大きくふれる。きちんと成り立つのは「重み」を選んだときで、日数や、しきい値では、目安。", "",
            "**表 2: 重みを計算で決め直すと、元が取れる線**", "",
            *A.table(["決め直すもの", "選ぶ個数", "年数", "今の強さ", "決め直した後の過去の強さが、超えるべき線"],
                     [[r["what"], f"{r['count']} 個", f"{r['years']} 年", f"{r['now']:.2f}", f"{r['line']:.2f}"] for r in got["even"]]), "",
            "線を超えなければ、平均では、決め直さないほうが上。1.62 は、良く見えた方法を選んだ後の数字で、これから手に入る強さではない。M2 の 0.60 も、過去に見えた強さ（割り引くと 0.30 ほど。7.7 の表 1）。", "",
            "**表 3: 8 通りの形から、いちばん良かった 1 つを選ぶか、一緒に持つか**", "",
            f"作った世界 {got['worlds']:,} 回の平均。8 通りの本当の強さは、平均 {MEAN:g}。「ばらつき」は、本当の強さが、形どうしでどれだけちがうか。「似ぐあい」は、成績の動きの似かた（1 なら、まったく同じ）。過去は {PAST} 年。", "",
            *A.table(["ばらつき", "似ぐあい", "選んだ時に見えていた強さ", "選んだ 1 つの、その後", "8 通りを一緒に持った、その後", "その後が上なのは"],
                     [[f"{r['spread']:g}", f"{r['like']:g}", f"{r['seen']:.2f}", f"{r['later']:.2f}", f"{r['together']:.2f}", "一緒に持つ" if r["together"] > r["later"] else "選んだ 1 つ"] for r in rows]), "",
            f"- いちばん良かった 1 つは、選んだ時に見えていた強さより、その後は {min(gaps):.2f}〜{max(gaps):.2f} 弱い（これが、選ぶ代金）",
            *_reading(rows),
            "- 本当の強さが、選んだ後も変わらない世界の話（選んだ 1 つに有利な置き方）。効き目が後で薄れたり、入れ替わったりすれば、選んだ 1 つの得は、これより小さい",
            "- 一緒に持つと強さが上がるのは、儲けが増えるからではなく、ふれが小さくなるから"]


PARTS = (A.Part("3", "選んだ数字の「通行料」と、いちばん良い 1 つを選ぶ代金", "AX-13・AX-3", compute, lines),)
