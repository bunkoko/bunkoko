"""良く見えたものの割り引いた姿と、見分けられる確率の天井（AX-16・AX-17）、仲間の成績と運の分（AX-18）。

決まりは docs/arxiv_calc.md 2.7・2.8（計算する前に書いたもの）。使うのは、文書に書いてある数字（docs/team_20261222/past_results.csv）と、式と、乱数で作った世界だけ。
判定はしない・済んだ判定も J7 の扱いも変えない・ここから良いものを選ばない。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from cfdbot import ax as A
from cfdbot import reading as R

ROOT = Path(__file__).resolve().parents[2]
HALVES = (5, 10, 20)                           # 効き目が半分に薄れるまでの年数（どれが本当かは、だれにも分からないので、3 通り）
BUNDLES, WAITS, ONE = (1, 3, 5, 11), (3, 5, 10, None), 0.25           # 束ねる数・待つ年数（None ＝ いつまでも）・1 本の強さ（7.1 の、割り引いた強さのまん中あたり）
# J7 の点検の数字（docs/earnings_premium.md 7.4）: 決算の数・上位 1% の件の数・1 件の儲けの平均（コストの前。%）・t 値・上位 1% が合計に占めた割合・プラスの回の割合
EVENTS, TOP, MEAN, T, J7_TOP, J7_GAIN = 3_881, 39, 0.461, 3.91, 0.53, 0.51
NET = 0.361                                    # 3.91 は、コスト 0.10% を引いた後の平均（この数字）の t 値
SWING = NET * float(np.sqrt(EVENTS)) / T       # 1 件ごとのばらつき（%。t 値から逆算した見当）
FIRST_SWING = MEAN * float(np.sqrt(EVENTS)) / T                       # はじめの決まり（コストの前の平均と、コストの後の t 値の、合わない組）。参考だけ
SMALL_SWING = 4.5                              # 参考: 5.75% は見当なので（t 値は月ごとの合計のもの）、もっと小さかった場合
TAILS, REPEATS = (None, 5, 4, 3), 5_000        # くじの形: 釣り鐘（None）と、自由度 5・4・3 の t 分布（どれも左右が同じ形）
PEAK = 1.2564                                  # ふつうの t 値が、いちばん高くなる時（薄れる速さで測った年数。e^u ＝ 1 ＋ 2u の答え）
PAPER = (0.57, 0.3)                            # 論文で残っていた割合（米国の印の平均・日本の大型株に当てたときの上のほう。docs/arxiv_methods.md の AX-16）
LINES = (1.0, 1.65, 2.5)                       # 運の分を数える、t 値の線
DOUBTED = "J7"                                 # 並べるが、見込みには使わない（docs/reading_aids.md 3.3）


# --------------------------------------------------------------------------- AX-17
def ceiling(strength: float, half: float, years: float | None = None) -> float:
    """効き目が half 年ごとに半分に薄れていくとき、years 年の記録で、t 値が線（1.65）を超える確率の上限（years が無ければ、いつまでも待った場合）。"""
    kept = 1.0 if years is None else 1.0 - 2.0 ** (-2.0 * years / half)
    return 1.0 - R.phi(R.T_MIN - strength * float(np.sqrt(half / (2.0 * np.log(2.0)) * kept)))


def plain_best(strength: float, half: float) -> tuple[float, float]:
    """ふつうの t 値（どの月も同じ重み）が、いちばん高くなる年数と、そのときに線を超える確率。それより長く待つと、また下がる。"""
    years = PEAK * half / float(np.log(2.0))
    return years, 1.0 - R.phi(R.T_MIN - strength * (1.0 - float(np.exp(-PEAK))) * half / float(np.log(2.0)) / float(np.sqrt(years)))


def looked_good() -> list[dict]:
    """良く見えた 18 個を、docs/reading_aids.md 7.1 の表の順に（良い順にしない）。割り引いた強さも、同じ計算。"""
    table = R.past(ROOT / R.PAST)
    use = table[table["使う"]]
    good, _ = R.looked_good(table, R.fit(use["強さ"], use["年数"]))
    return [{"key": k, "name": f"{r['まとまり']}（{k}）" + ("＊" if r["物差しに入れない理由"] == R.AFTER else "※" if k == DOUBTED else ""),
             "seen": float(r["強さ"]), "years": float(r["年数"]), "cut": float(r["割引"]), "ceiling": [ceiling(float(r["割引"]), h) for h in HALVES]} for k, r in good.iterrows()]


def bundles() -> list[dict]:
    """たがいに関係の無い count 本を 1 つに束ねたとき（強さは √count 倍）の、見分けられる確率。待つ年数 × 半分になる年数。"""
    return [{"count": n, "shares": [[ceiling(ONE * float(np.sqrt(n)), h, y) for h in HALVES] for y in WAITS],
             "plain": [list(plain_best(ONE * float(np.sqrt(n)), h)) for h in HALVES]} for n in BUNDLES]


# --------------------------------------------------------------------------- AX-16
def top_share(x: np.ndarray, k: int) -> np.ndarray:
    """行ごとの、いちばん大きい k 件が合計に占める割合。合計がプラスでなければ、割合は決まらないので「とても大きい」側に数える。"""
    total = x.sum(axis=1)
    big = np.partition(x, x.shape[1] - k, axis=1)[:, -k:].sum(axis=1)
    return np.divide(big, total, out=np.full(len(x), np.inf), where=total > 0)


def big_wins(swing: float, repeats: int = REPEATS) -> list[dict]:
    """大当たりの片寄りが無い（左右が同じ形の）世界で、上位 1% の件が儲けに占める割合と、もうかった件の割合。

    1 件の儲けは、平均 MEAN・ばらつき swing（%）。くじの形ごとに repeats 回。middle ＝ まん中、low〜high ＝ 20 回に 18 回の範囲。
    """
    rng, rows = A.rng("大当たりの物差し"), []
    for df in TAILS:
        share, gain = [], []
        for n in np.diff([*range(0, repeats, 500), repeats]):
            z = rng.standard_normal((n, EVENTS)) if df is None else rng.standard_t(df, (n, EVENTS)) * np.sqrt((df - 2) / df)          # ばらつき 1 にそろえる
            x = MEAN + swing * z
            share.append(top_share(x, TOP))
            gain.append((x > 0).mean(axis=1))
        low, middle, high = np.quantile(np.concatenate(share), [0.05, 0.5, 0.95])
        rows.append({"tail": df, "low": float(low), "middle": float(middle), "high": float(high), "gain": float(np.median(np.concatenate(gain)))})
    return rows


def compute(repeats: int = REPEATS) -> dict:
    return {"good": looked_good(), "bundles": bundles(), "repeats": repeats, "wins": big_wins(SWING, repeats), "wins_first": big_wins(FIRST_SWING, repeats),
            "wins_small": big_wins(SMALL_SWING, repeats)}


# --------------------------------------------------------------------------- AX-18
def over_lines(t: np.ndarray) -> list[dict]:
    """t 値が線以上の数と、全部が運だった場合の見込みの数、運の分（見込みの数 ÷ 実際の数。1 を超えたら 1）。"""
    rows = []
    for line in LINES:
        count, luck = int((t >= line).sum()), len(t) * (1.0 - R.phi(line))
        rows.append({"line": line, "count": count, "luck": luck, "share": min(1.0, luck / count) if count else 1.0})
    return rows


def compute_kin() -> dict:
    table = R.past(ROOT / R.PAST)
    use = table[table["使う"]]
    t = use["t値（全期間）"].fillna(use["強さ"] * np.sqrt(use["年数"]))               # t 値が書いてない行だけ、強さ × √年数
    kin = [{"name": name, "count": len(g), "mean": float(g.mean())} for name, g in use.groupby("まとまり", sort=False)["強さ"] if len(g) >= 2]
    return {"used": len(use), "lines": over_lines(t.to_numpy()), "kin": kin,
            "bad": {"line": R.T_MIN, "count": int((t <= -R.T_MIN).sum()), "luck": len(t) * (1.0 - R.phi(R.T_MIN))}}


# --------------------------------------------------------------------------- 報告の行
def _half(p: float) -> bool:
    """5 割に届くか。表に出す数字（% に丸めた後）で見る。"""
    return round(100 * p) >= 50


def _read_ceiling(good: list[dict]) -> list[str]:
    use = [r for r in good if r["key"] != DOUBTED]
    reach = [sum(_half(r["ceiling"][i]) for r in use) for i in range(len(HALVES))]
    top = max(max(r["ceiling"]) for r in use)
    if not any(reach):
        said = f"- **J7 を除く {len(use)} 個のどれも、5 割に届かない（いちばん高い所で {A.pct(top)}）。1 本では、答えが出にくい**"
    else:
        said = f"- J7 を除く {len(use)} 個のうち、5 割に届くのは、" + "、".join(f"{h} 年{'で半分' if i == 0 else ''}なら {n} 個" for i, (h, n) in enumerate(zip(HALVES, reach))) + "。届かないものは、1 本では、答えが出にくい"
    return [said, "- 届かなくても「効き目が無い」という意味ではない。この表の順番や大きさを見て、良いものを選ばない"]


def _which(rows: list[dict], share) -> str:
    """5 割に届く本数と、半分に薄れるまでの年数。share(行, 年数の番号) が確率。"""
    reach = [(r["count"], [h for i, h in enumerate(HALVES) if _half(share(r, i))]) for r in rows]
    return "・".join(f"{n} 本（{'・'.join(str(h) for h in hs)} 年）" for n, hs in reach if hs)


def _read_bundles(rows: list[dict]) -> list[str]:
    top, plain = _which(rows, lambda r, i: r["shares"][-1][i]), _which(rows, lambda r, i: r["plain"][i][1])
    said = f"- 上限が 5 割ほどに届くのは、{top}（かっこの中は、半分に薄れるまでの年数）。" if top else "- 上限でも、5 割に届くものは無い。"
    said += f"ふつうの t 値で 5 割ほどに届くのは、{plain}" if plain else "ふつうの t 値では、5 割に届くものは無い"
    return [said, "- 束ねる本数が多いほど、早く答えが出やすい。ただし、本当の方法どうしは、まったく関係が無いわけではないので、これは良いほうに見た数字"]


SHAPES = {None: "釣り鐘の形（大当たりも大外れも、めったに無い）", 5: "大当たりも大外れも、ときどきある形（自由度 5）", 4: "それが、もう少し多い形（自由度 4）", 3: "それが、もっと多い形（自由度 3）"}


def _where_j7(rows: list[dict]) -> str:
    place = ["下" if J7_TOP < r["low"] else "上" if J7_TOP > r["high"] else "中" for r in rows]
    words = {"下": "範囲より下", "上": "範囲より上", "中": "範囲の中"}
    if len(set(place)) == 1:
        return f"4 通りの形のどれでも、{words[place[0]]}"
    short = ["釣り鐘の形" if r["tail"] is None else f"自由度 {r['tail']} の形" for r in rows]
    return "／".join(f"{'・'.join(n for n, p in zip(short, place) if p == w)}では、{words[w]}" for w in ("上", "中", "下") if w in place)


def _read_wins(rows: list[dict], small: list[dict]) -> list[str]:
    return [f"- J7 の {A.pct(J7_TOP)} は、{_where_j7(rows)}",
            f"- ただし、ばらつきは見当（同じ月の決算が一緒に動いていれば、本当は、もっと小さい）。{SMALL_SWING}% と置くと、J7 の {A.pct(J7_TOP)} は、{_where_j7(small)}。だから「J7 に片寄りが無い、とは言えない」"]


def _span(r: dict) -> str:
    return f"{A.pct(r['low'])}〜{A.pct(r['high'])}"


def lines(got: dict) -> list[str]:
    wins, first, small = got["wins"], got["wins_first"], got["wins_small"]
    middles = [r["middle"] for r in wins]
    return ["**表 1: 良く見えた 18 個の、割り引いた姿と、1 本だけで記録を続けたときに、見分けられる確率の上限**", "",
            "順番は `docs/reading_aids.md` 7.1 のまま（良い順ではない）。0.57 倍は、米国の印が論文になった後に残っていた強さの平均、0.3 倍は、その印を日本の大きい株に当てたときの、良いほうの数字（どちらも論文から。見えた強さに掛けた）。"
            "上限は、今の強さが、割り引いた強さと同じで、これから 5・10・20 年ごとに半分に薄れていくとき、いつまでも待って、t 値が 1.65 を超える確率（効き目がまったく無くても 5% はある）。", "",
            *A.table(["検証", "見えた強さ", "年数", "割り引いた強さ", "0.57 倍なら", "0.3 倍なら", *(f"上限（{h} 年で半分）" for h in HALVES)],
                     [[r["name"], f"{r['seen']:.2f}", f"{r['years']:g} 年", f"{r['cut']:.2f}", *(f"{r['seen'] * k:.2f}" for k in PAPER), *(A.pct(p) for p in r["ceiling"])] for r in got["good"]]), "",
            "＊ 良かった結果を見た後に作った形（本当は、もっと小さい見込み）。※ 見込みには使わない（`docs/reading_aids.md` 3.3）。", "",
            *_read_ceiling(got["good"]),
            "- 上限は、二重に良いほうへ見た数字: 過去にも薄れてきていれば、今の強さは、もっと弱い。また、薄れる速さを正しく知っていて、それに合わせて古い月ほど重く見る、いちばん上手な数え方の場合で、"
            "私たちの記録で使うふつうの t 値では、これより低い（表 2 のいちばん右）", "",
            "**表 2: たがいに関係の無い何本かを、1 つに束ねたときに、見分けられる確率の上限**", "",
            f"1 本の強さは {ONE:.2f}（上の表の、割り引いた強さのまん中あたり）。", "",
            *A.table(["束ねる数（束の強さ）", "半分に薄れるまで", *("最後まで待って" if y is None else f"{y} 年後" for y in WAITS), "ふつうの t 値の、いちばん良い時"],
                     [[f"{r['count']} 本（{ONE * np.sqrt(r['count']):.2f}）", f"{h} 年", *(A.pct(s[i]) for s in r["shares"]), f"{A.pct(r['plain'][i][1])}（{r['plain'][i][0]:.0f} 年後）"]
                      for r in got["bundles"] for i, h in enumerate(HALVES)]), "",
            "いちばん右のほかは、いちばん上手な数え方の上限。ふつうの t 値は、いちばん右の年数で、いちばん出やすくなり、長く待ちすぎると、また下がる（薄れた後の月が、足を引くため）。", "",
            *_read_bundles(got["bundles"]), "",
            "**表 3: 大当たりの片寄りが無い世界でも、上位 1% の件が、儲けの合計の何 % を占めるか**", "",
            f"件数・平均・ばらつきを J7（決算をまたぐ検証）に合わせて作った、良いほうと悪いほうが同じ形の世界（{EVENTS:,} 件・平均 {MEAN}%・1 件ごとのばらつき {SWING:.2f}%。ばらつきは、t 値から逆算した見当）を、{got['repeats']:,} 回ずつ。上位 1% は {TOP} 件。「自由度」は、大当たりと大外れの出やすさの目盛りで、小さいほど、とび抜けた件が多い。", "",
            *A.table(["くじの形", "上位 1% の分（まん中）", "20 回に 18 回の範囲", "プラスの件（コストの前。全銘柄の平均とくらべて）", f"参考: ばらつき {SMALL_SWING:.2f}% のとき", f"参考: ばらつき {FIRST_SWING:.2f}% のとき"],
                     [*([SHAPES[r["tail"]], A.pct(r["middle"]), _span(r), A.pct(r["gain"]), *(f"{A.pct(o['middle'])}（{_span(o)}）" for o in (s, f))] for r, s, f in zip(wins, small, first, strict=True)),
                      ["J7 の本物の数字", A.pct(J7_TOP), "–", A.pct(J7_GAIN), "–", "–"]]), "",
            f"- 片寄りが無くても、上位 1% の件が、儲けの {A.pct(min(middles))}〜{A.pct(max(middles))} を占める（まん中）。件ごとの値動きが大きく、平均の儲けが小さいと、こうなる",
            *_read_wins(wins, small),
            *(["- 参考の列に 100% を超える数字があるのは、上位 1% のほかを合わせると、損になっていた回"] if max(r["high"] for r in first) > 1 else []),
            f"- これは、これからの点検のための物差し。J7 の判定と扱い（少額の本番は勧めない）は変えない。参考の {FIRST_SWING:.2f}% は、はじめの決まりのばらつき（コストの前と後が混ざっていた）"]


def lines_kin(got: dict) -> list[str]:
    more = [r for r in got["lines"] if r["count"] > r["luck"]]
    said = ("- どの線でも、運だけで出る見込みの数より、多くない" if not more else
            "- 運だけで出る見込みの数より多いのは、" + "、".join(f"t 値 {r['line']:.2f} 以上（{r['count']} 個。運だけなら {r['luck']:.1f} 個）" for r in more))
    bad = got["bad"]
    return [f"**表 1: 物差しに使う {got['used']} 個の本当の強さが、もし全部 0 だったら、運だけで、いくつ良く見えるか**", "",
            *A.table(["t 値", "実際の数", "全部が運だった場合の、見込みの数", "運の分"],
                     [[f"{r['line']:.2f} 以上", f"{r['count']} 個", f"{r['luck']:.1f} 個", A.pct(r["share"])] for r in got["lines"]]), "",
            "運の分 ＝ 見込みの数 ÷ 実際の数。見込みのほうが多いときは、100% と書く（良く見えた数が、運だけで出る数より多くない、という意味）。t 値が書いてない行は、強さ × √年数 で数えた。", "",
            said,
            f"- 同じ {got['used']} 個には、t 値が −{bad['line']:.2f} 以下の、悪く見えたものも {bad['count']} 個ある（運だけなら {bad['luck']:.1f} 個）。良いほうだけが多いわけではない（悪いほうには、入れ替えのコストの分も入っている）",
            "- どれが運で、どれが本物かは、この表では分からない。運の分を引いた残りが「本物」という意味でもない（今残っている会社だけで確かめた、など、運とは別の理由でも良く見える）",
            "- 似た検証が重なっているので、数は目安", "",
            "**表 2: 仲間（まとまり）ごとの、数と、強さの平均**", "",
            *A.table(["仲間", "数", "強さの平均"], [[r["name"], f"{r['count']} 個", f"{r['mean']:+.2f}".replace("-", "−")] for r in got["kin"]]), "",
            "- 2 つ以上ある仲間だけを、元の表の順に並べた（良い順ではない）。新しい案を登録するときに、「この仲間の平均は、これくらい」と 1 行書くための表",
            "- 平均が低い仲間をやめる理由にも、高い仲間を選ぶ理由にもしない（数が少なく、期間も、数え方もちがう）"]


PARTS = (A.Part("7", "良く見えた 18 個の、割り引いた姿と、見分けられる確率の天井", "AX-16・AX-17", compute, lines),
         A.Part("8", "仲間の成績と、運の分", "AX-18", compute_kin, lines_kin))
