"""足す検証の報告（docs/jquants_added.md 1.8・1.9・7 章の読み方を、そのまま文にする）。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from . import bundle as U
from . import judge as Q
from . import measure as X
from .found import Found
from .funds import Switch
from .judge import NAMES
from .ready import Ready

if TYPE_CHECKING:
    from .study import Go

MONEY = 500_000                             # 儲けの見当を円で書くときの元手
# 続けるときの、1 年のデータ代の見当（docs/jquants_more.md 4 章。表に無い番号は、続けると決めたら調べる）
DATA = {1: 1_650, 2: 1_650, 3: 1_650, 4: 16_500, 5: 16_500, 6: 16_500, **dict.fromkeys((10, 11, 12, 13, 14, 38, 39), 19_800), **dict.fromkeys(range(16, 25), 0),
        26: 39_600, 27: 39_600, 30: 3_300, 33: 3_300, 31: 0, 32: 0, 34: 0}
DROPS = Q.KINDS["外すだけ"]
FEW = "通ったのが 1〜2 種類だけで、まとめてくらべる物差しでも、でたらめな世界のいちばん良いものと見分けられない"
INDEX = "平均には勝ったが、ふつうの指数の投資信託のほうが良かった。"
UNSEEN = "この目印では見えなかった（優待の効き目が無い、とは読まない）。"                # JM-16 が通らなかったとき
RUSH = "優待の効き目とは言わない（去年の権利の日に、大商いだった株、と読む）。"          # JM-16 が通ったとき
QUIET_DAYS = "「何も無い日」に、同じ数え方をした差は、今の 490 社で、5 日で −0.03%・20 日で −0.04%（ほぼ 0。docs/arxiv_calc.md 7.17）"
NIGHTLY = (10, 11, 12, 13, 14, 15, 31, 32, 34)                                    # 続けるなら、平日の夜に毎日見る形
CHANCE_PASS = 0.05                          # まとめてくらべる物差しで、「でたらめな世界の、いちばん良いもの」と見分けられたとする線


def pct(x: float) -> str:
    return "–" if x is None or not np.isfinite(x) else f"{x:+.1%}"


def num(x: float) -> str:
    return "–" if x is None or not np.isfinite(x) else f"{x:.2f}"


def part(x: float) -> str:
    return "–" if x is None or not np.isfinite(x) else f"{x:.1%}"


def cell(s: dict | None) -> str:
    """参考の列の 1 つ: 1 年の平均（t 値）。"""
    return "–" if not s else f"{pct(s['year'])}（{num(s['t'])}）"


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(r) + " |" for r in rows), ""]


# --------------------------------------------------------------------------- 1. 判定
def _verdicts(got: dict[int, X.Got], now: dict[int, dict]) -> list[str]:
    rows = []
    for n, g in got.items():
        j, times = g.judged, 1 if n == 21 else 12
        head = [f"JM-{n} {NAMES[n]}", f"**{j['verdict']}**"]
        if j["verdict"] == Q.SHORT:
            rows.append(head + [f"{'回' if n == 21 else '月'}の数 {j['n']}", *["–"] * 5])
            continue
        rows.append(head + [pct(j["year"]), f"{pct(j['first'] * times)}／{pct(j['second'] * times)}", f"{num(j['t'])}／{num(j['t2'])}", part(j["better"]),
                            f"{j['start']}〜{j['end']}（{j['n']}{'回' if n == 21 else 'か月'}。後半は {j['split']} から）", f"{j['verdict_ref']}（{now[n]['trial']} 番目）"])
    return _table(["番号と形", "判定（1 回目として）", "くらべる相手との差（1 年・コストの後）", "前半／後半（1 年）", "t 値 全期間／後半", "でたらめに選ぶより良い割合", "期間",
                   f"参考: 線を {Q.LINE} にした判定（通し番号）"], rows)


def words(g: X.Got, best: float | None = None, few: bool = False, joined: bool = False, alone: bool = False) -> list[str]:
    """番号ごとの、判定の後のことば（7 章）。best ＝ まとめてくらべる物差しの割合・few ＝ 通った種類が 1〜2 つだけ（どちらも、全部の計算が済んだ後だけ）・
    joined ＝ JM-20 と JM-1 の重なりが 50% を超えた・alone ＝ 通ったのが 40 だけ。"""
    n, verdict, out = g.number, g.judged["verdict"], []
    if verdict == Q.SHORT:
        return ["数が足りないので、判定しない（試した数にも入れない）。"]
    miss = [UNSEEN] * (n == 16)
    if verdict == Q.BAD:
        return ["閉じる。", *miss]
    market = [INDEX] if g.common[X.INDEX] and g.common[X.INDEX]["year"] < 0 else []
    if verdict == Q.UNSURE:                                                       # 平均には勝っている（前半・後半ともプラス）ので、ふつうの指数とのことも並べる
        return ["何もしない（追うなら、形を変えずに、これからの記録だけを、新しく登録してから）。", *miss, *market]
    against = []
    free = g.common[X.VARIANTS["wide"]]                                            # 29・37 には、この版が無い（投資信託は、±30% にそろえない）
    if free and free["year"] <= 0:
        against.append("±30% にそろえない版の平均が 0 以下")
    if g.common[X.COSTLY]["year"] <= 0:
        against.append(f"コストを往復 {'3' if n == 5 else '0.5'}% にした版の平均が 0 以下")
    if few and best is not None and best > CHANCE_PASS and n != U.NUMBER:         # 40 は、種類にも、まとめてくらべる物差しにも、入れない
        against.append(FEW)
    if n == 34 and g.more[X.MARKET]["t"] < Q.T_MIN:
        against.append("市場の動きを除いた残りの t 値が 1.65 に届かない（株の市場が上がっただけかもしれない）")
    if n == 36:
        against.append("仕組みがもう無くて、続けられない")
    if n == U.NUMBER:
        return ["お金は入れない。" + (f"次の段を勧めない: {'・'.join(against)}。" if against else ""),
                "持つための形ではない（「この種類の手がかりに、まとめて力があるか」に、1 回で答えるためのもの）。",
                *(["まとめれば力があるかもしれないが、どれかは分からない。1 つを選んで進めない。"] if alone else []), *market]
    later = "全部の計算が済んで、まぐれと見分けられるか（1.3）を見た後に、" if best is None else ""      # 途中の回では、通った種類の数を、まだ読めない
    out.append("お金は入れない。" + (f"次の段を勧めない: {'・'.join(against)}。" if against
                                      else f"次の段は、これからの記録（紙の上の売買）だけ。新しく登録するかは、{later}利用者が決める。"))
    if Q.kind(n, joined) == Q.CHEAP:
        out.append("安い会社の仲間（1〜6・38・39）は、いくつ通っても、証拠は 1 つ分（「安い会社が良かった時代だった」だけかもしれない）。")
    if n in DROPS:
        out.append("持つための形ではない。「外す条件」として、ほかの形に足すかを、新しく登録してから確かめる。")
    out += [RUSH] * (n == 16) + market
    if n == 39 and not g.more.get(X.MIXED):
        out.append("JM-38 とくらべられなかったので、機械に学ばせる意味があったかは、言えない。")
    elif n == 39 and g.more[X.MIXED]["year"] <= 0:
        out.append("機械に学ばせる意味は無かった（JM-38 より良くない）。")
    cost = DATA.get(n)
    out.append(f"50 万円なら、くらべる相手との差は 1 年に {g.judged['year'] * MONEY:+,.0f} 円（過去の数字のまま続いたら、の話）・続けるときのデータ代は、"
               + ("一覧に無い（続けると決めたら調べる）。" if cost is None else f"1 年に {cost:,} 円の見当。"))
    if n in NIGHTLY:
        out.append("続けるなら、平日の夜に、毎日見ることになる。")
    return out


def _chance(s: dict | None) -> list[str]:
    if s is None:
        return ["全部の計算が済んだ後に、まとめて出す。**ここまでに計算した分だけで、通った数を読まない。** 効き目が 1 つも無くても、1 つ以上が「使えそう」になる確率は 4〜5 割・"
                "1 種類以上は 35〜51%・3 種類以上は 2〜3%（どれも、計算の前に、作った数字で見た見当）。", ""]
    c, (n, t, p) = s["chance"], s["best"]
    return [f"月ごとに、全部の番号の符号をそろえて、でたらめに入れ替えた {Q.FLIPS:,} 回（でたらめに選ぶ 300 回との比べは、入っていない）。数えた番号: {'・'.join(map(str, s['numbers']))}", "",
            *_table(["数え方", "本物で「使えそう」", "でたらめでの平均", "でたらめでも 1 つ以上の割合"],
                    [["個数", str(c["real"]), f"{c['mean']:.2f}", part(c["any"])], ["種類の数", str(c["real_kinds"]), "–", f"{part(c['any_kinds'])}（3 種類以上は {part(c['three_kinds'])}）"],
                     ["はじめからのおすすめ 8 個だけ", str(c["real_eight"]), f"{c['mean_eight']:.2f}", part(c["any_eight"])]]),
            f"- 本物と同じ個数（{c['real']}）以上が、でたらめでも通る割合: {part(c['atleast'])}",
            f"- 先に決めた読み方: 通った種類は {c['real_kinds']} → **{s['reading']}**（0 なら「使えるものは見つからなかった」・1〜2 なら「まぐれと見分けられない」・3 以上なら「まぐれだけでは起きにくい」）",
            f"- 参考（まとめてくらべる物差し）: いちばん高い t 値は JM-{n} の {num(t)}。でたらめな世界の、いちばん高い t 値が、それ以上になる割合は {part(p)}", ""]


def _earlier(before: dict[int, dict], last: dict | None, few: bool) -> list[str]:
    """前の回に計算した番号（まとめを出す回だけ）。通ったものには、まとめを見て初めて言えることばを足す。"""
    if last is None or not before:
        return []
    out = ["### 1.4 前の回に計算した番号", ""]
    for n, v in sorted(before.items()):
        out.append(f"- JM-{n} {NAMES[n]}: {v['verdict']}" + (f"（{v['trial']} 番目）" if v.get("trial") else "") + f"。報告: {v['report']}"
                   + (f"。**次の段を勧めない: {FEW}**" if v["verdict"] == Q.GOOD and few and last["best"][2] > CHANCE_PASS else ""))
    return [*out, ""]


# --------------------------------------------------------------------------- 2〜4. 参考の列
def _common(got: dict[int, X.Got]) -> list[str]:
    labels = list(next(iter(got.values())).common) if got else []
    return _table(["番号", "本物", *labels, "±30% を超えた数"],
                  [[f"JM-{n}", cell(X.stat(n, g.net)), *(cell(g.common[k]) for k in labels), "–" if n == U.NUMBER or isinstance(g.plan, Switch) else f"{g.overs:,}"] for n, g in got.items()])


def _own(got: dict[int, X.Got]) -> list[str]:
    out = []
    for n, g in got.items():
        out += [f"- JM-{n}: {label}: {cell(s)}" + (f"・{s['start']} から {s['n']} か月" if s else "（組を作れなかった）") for label, s in g.own.items()]
        for label, s in g.more.items():
            if isinstance(s, str):
                out.append(f"- JM-{n}: {label}: {s}")
            elif label == X.MARKET:
                out.append(f"- JM-{n}: {label}: {cell(s)}。市場が 1 動いたときの動き {num(s['slope'])}")
            else:
                out.append(f"- JM-{n}: {label}: {cell(s) if isinstance(s, dict) or s is None else part(s)}")
        if g.big:
            b = g.big
            out.append(f"- JM-{n}: 上位 1%（{b['n']:,} 件のうち {b['k']:,} 件）が、儲けの合計に占める割合: {part(b['top'])}（かたよりの無い散らばり方なら {part(b['ruler'])}）"
                       + (f"・下位 1%: {part(b['low'])}" if n == 34 else "") + ("" if np.isfinite(b["top"]) else "（合計が 0 以下なので、出さない）")
                       + f"。{QUIET_DAYS}")
    return out or ["- 無い"]


def _years(got: dict[int, X.Got]) -> list[str]:
    out = []
    for n, g in got.items():
        t = X.years(g)
        head = (f"{len(t)} 回のうち、プラス {(t > 0).sum()} 回（1 回は、12 月〜次の 11 月。書いてあるのは、その 1 月の年）" if n == 21
                else f"{len(t)} 年のうち、プラス {(t > 0).sum()} 年")
        out.append(f"- JM-{n}: {head}: " + "・".join(f"{y} {pct(x)}" for y, x in t.items()))
    return out or ["- 無い"]


def _counts(g: X.Got) -> str:
    if isinstance(g.plan, Switch):
        return f"持つと待つを入れ替えた回数 {g.result.turn.sum():,.0f}"
    return "・".join(f"{k} {v:,}" for k, v in g.result.counts.items())


def report(go: Go, got: dict[int, X.Got], now: dict[int, dict], held: dict[int, list[str]], found: Found, r: Ready, made: str,
           before: dict[int, dict] | None = None, last: dict | None = None) -> str:
    shown = {n: g for n, g in got.items() if g.judged["verdict"] != Q.SHORT}
    index = r.w.index
    many = sum(1 for v in now.values() if v["trial"])
    few, alone = last is not None and 1 <= last["chance"]["real_kinds"] <= 2, last is not None and last["passed"] == [U.NUMBER]
    L = [f"# 足す検証の結果（{made}）", "",
         f"> 決まりは docs/jquants_added.md（2026-12-24 に登録）。指令役の合図: {go.date}・計算した番号: {'・'.join(map(str, got)) or '無い'}。"
         f"データ: J-Quants の {r.plan}・{index[0]:%Y-%m-%d}〜{index[-1]:%Y-%m-%d}・株の会社 {len(r.w.codes):,}（上場をやめた会社も入っている）。",
         f"> `docs/review.md` に書く試した数: **{go.before + many}**（計算の前の {go.before} ＋ 計算した {many} 個。計算しなかった番号・数の足りない番号は、数えない）。",
         "> 1 回だけの計算。動かし直さない・条件を変えない。**どの結果でも、お金は入れない。** 1 銘柄の予測はしない・「買い」「売り」を言わない。", "",
         "## 1. 判定", "",
         "「使えそう」＝ 前半・後半ともプラス・t 値が全期間と後半の両方で 1.65 以上・でたらめに選ぶ 300 回の 95% より良い、の 4 つとも。「まだ判断できない」＝ 後半の t 値だけが届かない。"
         "どれも「初めて試した 1 つ目」として読んだ判定。右はしは、試した数で線を上げたときの参考。", "",
         *_verdicts(got, now), "### 1.1 判定の後のことば", "",
         *(f"- JM-{n}: {' '.join(words(g, last['best'][2] if last else None, few, (now[n].get('joined') or 0) > 0.5, alone))}" for n, g in got.items()), "",
         "### 1.2 計算しなかった番号", "",
         *([f"- JM-{n} {NAMES[n]}: {'／'.join(why)}" for n, why in held.items()]
           + [f"- 計算できないと決めた番号（理由は docs/jquants_added.md 11 章）: {'・'.join(map(str, sorted(go.without)))}"] * bool(go.without) or ["- 無い"]), "",
         "### 1.3 偶然でもいくつ通るか", "", *_chance(last), *_earlier(before or {}, last, few),
         "## 2. 参考の列（判定しない・ここから良いものを選んで作り直さない）", "", "どれも、くらべる相手との差の 1 年の平均（かっこの中は t 値）。", "",
         *_common(shown), "### 2.1 番号ごとの、参考の列", "", *_own(shown), "",
         "## 3. 年ごとの差（合計。判定しない）", "", *_years(shown), "",
         "## 4. 売り買いできなかった数など", "", *(f"- JM-{n}: {_counts(g)}" for n, g in shown.items() if n != U.NUMBER), "",
         "## 5. 計算の前の点検の行", "", *found.lines, *found.warns, ""]
    return "\n".join(L)


__all__ = ["report", "words"]
