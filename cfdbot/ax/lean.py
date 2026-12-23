"""「でたらめより良い」の物差しの癖（AX-14）。決まりは docs/arxiv_calc.md 2.9。

力のまったく無い点数で、上位 1 割を毎日選び、5 日ずつ持つ。それでも「でたらめの 95% より良い」を通ってしまう割合を、3 つの物差しで数える
（正しい物差しなら 5%）。相場のデータは使わない: 乱数で作った世界だけ。成績は、同じ日の全銘柄の平均との差の足し算（コストの前）。
"""

from __future__ import annotations

from math import sqrt
from typing import NamedTuple

import numpy as np

from cfdbot import ax as A

NAMES, PICKS, HOLD = 490, 49, 5                # 銘柄の数・1 日に選ぶ数（上位 1 割）・持つ日数（毎日 5 分の 1 ずつ入れ替わる）
YEAR, YEARS = 245, 10                          # 1 年の営業日・年数
WORLDS, SWAPS = 200, 300                       # 場面ごとの世界の数・物差し 3 で、1 つの世界につき名前を入れ替える回数
LINE, BETTER = 1.645, 0.95                     # 釣り鐘の形で 20 回に 1 回の線（物差し 1・2）・「95% より良い」（物差し 3）
SWING, SPREAD = 0.26, 0.35                     # 銘柄の 1 年のふれ ＝ 26% × e^(0.35 × 荒さ)。荒さは、平均 0・ばらつき 1
PAY_SWING = 0.05                               # 荒い株に共通の動き: 荒さ 1 つ分につき、1 年のふれ 5%
CLASSES, RISES, RISE_DAYS = 5, 3, 20           # そろえるときの組: 荒さで 5 つ・最近 20 日の上げ下げで 3 つ
GOAL = 0.10                                    # 計算の前に決めた読み方の線


class Scene(NamedTuple):
    name: str
    keep: float                                # 点数が、前の日の何倍を引き継ぐか
    lean: float                                # 荒さ 1 つ分につき、点数に足す分（寄り）
    lucky: float                               # 荒い株が、荒さ 1 つ分につき、1 年に平均でどれだけよく上がっていたか


SCENES = (Scene("寄りなし・点数は毎日作り直す", 0.0, 0.0, 0.0), Scene("寄りなし・M2 と同じ続きやすさ（0.87）", 0.87, 0.0, 0.0),
          Scene("寄りなし・ゆっくり変わる点数（0.98）", 0.98, 0.0, 0.0), Scene("荒い株に寄る（続きやすさ 0.87）・荒い株の儲けは平均 0", 0.87, 0.6, 0.0),
          Scene("荒い株に寄る（続きやすさ 0.87）・荒い株ほど、たまたまよく上がった（荒さ 1 つ分につき年 2%）", 0.87, 0.6, 0.02))


# --------------------------------------------------------------------------- 作った世界
def moves(own: np.ndarray, push: np.ndarray, z: np.ndarray) -> np.ndarray:
    """1 日の値動き（日 × 銘柄）＝ その銘柄だけの動き ＋ 荒い株に共通の動き × 荒さ z。own・push は、平均 0・ばらつき 1 のくじ。"""
    swing = SWING * np.exp(SPREAD * z) / sqrt(YEAR)
    return own * swing.astype(own.dtype) + np.outer(PAY_SWING / sqrt(YEAR) * push, z).astype(own.dtype)


def excess(r: np.ndarray) -> np.ndarray:
    """同じ日の全銘柄の平均との差。"""
    return r - r.mean(axis=1, keepdims=True)


def carry(eps: np.ndarray, keep: float) -> np.ndarray:
    """力の無い点数（日 × 銘柄）: 前の日の keep 倍を引き継ぎ、残りは新しいくじ。ばらつきは、いつも 1。"""
    if keep == 0:
        return eps
    s, k, fresh_part = eps.copy(), eps.dtype.type(keep), eps.dtype.type(sqrt(1 - keep * keep))
    for t in range(1, len(s)):
        s[t] = k * s[t - 1] + fresh_part * s[t]
    return s


def windows(ex: np.ndarray, first: int, lists: int) -> tuple[np.ndarray, np.ndarray]:
    """first 日目の引けから lists 日ぶんの一覧について、次の日から HOLD 日の動きの合計と、その日までの RISE_DAYS 日の動きの合計。"""
    total = np.vstack([np.zeros((1, ex.shape[1])), np.cumsum(ex, axis=0, dtype=float)])          # total[d] ＝ d 日目より前の合計
    now = total[first + 1:first + 1 + lists]
    ahead = total[first + 1 + HOLD:first + 1 + HOLD + lists] - now
    rise = now - total[first + 1 - RISE_DAYS:first + 1 - RISE_DAYS + lists]
    return ahead.astype(ex.dtype), rise.astype(ex.dtype)


def lifted(ahead: np.ndarray, rise: np.ndarray, z: np.ndarray, lucky: float) -> tuple[np.ndarray, np.ndarray]:
    """荒い株が 1 年に平均 lucky × 荒さだけよく上がっていたとしたときの、同じ合計。"""
    daily = (lucky / YEAR * z).astype(ahead.dtype)
    return ahead + HOLD * daily, rise + RISE_DAYS * daily


def top(score: np.ndarray, picks: int) -> np.ndarray:
    """日ごとの、点数の上位 picks 銘柄の番号（日 × picks）。"""
    n = score.shape[1]
    return np.argpartition(score, n - picks, axis=1)[:, n - picks:]


def thirds(rise: np.ndarray) -> np.ndarray:
    """その日の全銘柄の中で、最近の上げ下げの小さいほうから 0・1・2。"""
    ordered = np.sort(rise, axis=1)
    return sum((rise >= ordered[:, [-(-rise.shape[1] * k // RISES)]]).astype(np.int64) for k in range(1, RISES))


# --------------------------------------------------------------------------- 3 つの物差し
def gain(ahead: np.ndarray, chosen: np.ndarray) -> float:
    """選んだ一覧の成績: 日ごとの、選んだ銘柄の「次の 5 日」の平均を、全部の日で足す。"""
    return float(np.take_along_axis(ahead, chosen, axis=1).sum(dtype=float) / chosen.shape[1])


def fresh(ahead: np.ndarray, picks: int) -> tuple[float, float]:
    """物差し 1（今の形）: 毎日、全銘柄から新しく picks 個をでたらめに選んだ世界の、成績の平均とばらつきの 2 乗（重ねずに選ぶときの、ちょうどの式）。"""
    n = ahead.shape[1]
    return float(ahead.mean(axis=1, dtype=float).sum()), float(ahead.var(axis=1, dtype=float).sum() * (n - picks) / (n - 1) / picks)


def tally(ahead: np.ndarray, cell: np.ndarray, cells: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """日 × 組ごとの、銘柄の数・「次の 5 日」の平均・ばらつきの 2 乗。"""
    days = len(ahead)
    at, x = (cell + cells * np.arange(days)[:, None]).ravel(), ahead.ravel().astype(float)
    n, first, second = (np.bincount(at, weights=w, minlength=days * cells).reshape(days, cells) for w in (None, x, x * x))
    mean = first / np.maximum(n, 1)
    return n, mean, second / np.maximum(n, 1) - mean ** 2


def alike(stats: tuple, cell: np.ndarray, chosen: np.ndarray) -> tuple[float, float]:
    """物差し 2: 毎日、本物と同じ組（cell）から同じ数ずつ、新しくでたらめに選んだ世界の、成績の平均とばらつきの 2 乗。"""
    n, mean, var = stats
    days, cells = n.shape
    k = np.bincount((np.take_along_axis(cell, chosen, axis=1) + cells * np.arange(days)[:, None]).ravel(), minlength=days * cells).reshape(days, cells)
    return float((k * mean).sum() / chosen.shape[1]), float((k * var * (n - k) / np.maximum(n - 1, 1)).sum() / chosen.shape[1] ** 2)


def shuffles(group: np.ndarray, times: int, g: np.random.Generator) -> np.ndarray:
    """同じ組の中だけで銘柄の番号を入れ替えた、times 通りの読み替え（回 × 銘柄）。"""
    out = np.empty((times, len(group)), dtype=np.int64)
    for h in np.unique(group):
        members = np.flatnonzero(group == h)
        out[:, members] = g.permuted(np.tile(members, (times, 1)), axis=1)
    return out


def flags(chosen: np.ndarray, names: int) -> np.ndarray:
    """選んだ銘柄が 1、ほかは 0（日 × 銘柄）。"""
    on = np.zeros((len(chosen), names), dtype=np.float32)
    np.put_along_axis(on, chosen, 1, axis=1)
    return on


def swapped(ahead: np.ndarray, chosen: np.ndarray, group: np.ndarray, perms: np.ndarray) -> np.ndarray:
    """物差し 3: 持ち方（いつ選んで、いつまで持つか）はそのままに、銘柄の名前だけを perms で読み替えた世界の成績（回ごと）。

    銘柄 i の持ち方に、銘柄 j の動きを当てた成績を先に全部の組み合わせで出しておき、読み替えの分だけ拾って足す。
    """
    on, out, place = flags(chosen, len(group)), np.zeros(len(perms)), np.empty(len(group), dtype=np.int64)
    for h in np.unique(group):
        members = np.flatnonzero(group == h)
        place[members] = np.arange(len(members))
        both = on[:, members].T.astype(ahead.dtype) @ ahead[:, members]
        out += both[np.arange(len(members)), place[perms[:, members]]].sum(axis=1, dtype=float)
    return out / chosen.shape[1]


class Ruler(NamedTuple):
    """1 つの世界の値動きから先に作っておく、物差しの材料（どの選び方にも、同じものを使う）。"""
    ahead: np.ndarray
    group: np.ndarray                          # 荒さの組（銘柄ごと）
    cell: np.ndarray                           # 荒さ × 最近の上げ下げの組（日 × 銘柄）
    stats: tuple
    fresh: tuple[float, float]


def scale(ahead: np.ndarray, rise: np.ndarray, group: np.ndarray, picks: int) -> Ruler:
    cell = group * RISES + thirds(rise)
    return Ruler(ahead, group, cell, tally(ahead, cell, CLASSES * RISES), fresh(ahead, picks))


def marks(ruler: Ruler, chosen: np.ndarray, perms: np.ndarray) -> tuple[list[bool], float]:
    """3 つの物差しで「でたらめの 95% より良い」を通ったかと、物差し 1 で見た成績（でたらめの幅の何倍か）。"""
    real = gain(ruler.ahead, chosen)
    first, second = ((real - mean) / sqrt(var) for mean, var in (ruler.fresh, alike(ruler.stats, ruler.cell, chosen)))
    return [first > LINE, second > LINE, float((real > swapped(ruler.ahead, chosen, ruler.group, perms)).mean()) >= BETTER], first


# --------------------------------------------------------------------------- 通しで
def compute(worlds: int = WORLDS, names: int = NAMES, picks: int = PICKS, years: int = YEARS, swaps: int = SWAPS) -> dict:
    """場面ごとの、3 つの物差しを通る割合。同じ世界（値動きと、点数のくじ）を、5 つの場面で使い回す。"""
    g, lists, group = A.rng("でたらめより良いの物差し"), years * YEAR, np.arange(names) * CLASSES // names
    days, found = RISE_DAYS - 1 + lists + HOLD, [[] for _ in SCENES]
    for _ in range(worlds):
        z = np.sort(g.standard_normal(names))                                                    # 番号の順に荒くなる
        z = (z - z.mean()) / z.std()
        ex = excess(moves(g.standard_normal((days, names), dtype=np.float32), g.standard_normal(days), z))
        sums = windows(ex, RISE_DAYS - 1, lists)
        rulers = {lucky: scale(*lifted(*sums, z, lucky), group, picks) for lucky in {s.lucky for s in SCENES}}
        eps, perms, lists_of = g.standard_normal((lists, names), dtype=np.float32), shuffles(group, swaps, g), {}
        for s, out in zip(SCENES, found):
            if (s.keep, s.lean) not in lists_of:
                chosen = top(carry(eps, s.keep) + np.float32(s.lean) * z.astype(np.float32), picks)
                on = flags(chosen, names)
                lists_of[s.keep, s.lean] = chosen, float((on[1:] * on[:-1]).sum() / picks / (lists - 1)), float(chosen.mean() / (names - 1) * 100)
            chosen, stay, rough = lists_of[s.keep, s.lean]
            passed, width = marks(rulers[s.lucky], chosen, perms)
            out.append([*passed, width, stay, rough])
    rows = []
    for s, x in zip(SCENES, np.array(found, dtype=float)):
        today, same, swap, _, stay, rough = x.mean(axis=0).tolist()
        rows.append({**s._asdict(), "today": today, "alike": same, "swapped": swap, "width": float(x[:, 3].std()), "stay": stay, "rough": rough})
    return {"worlds": worlds, "swaps": swaps, "scenes": rows}


def _reading(rows: list[dict]) -> str:
    """計算の前に決めた読み方: 物差し 3 が、どの場面でも 10% より下なら、参考の列をその形で作る。"""
    over = [r for r in rows if not r["swapped"] < GOAL]
    if not over:
        return (f"**名前だけ入れ替える形は、5 つの場面のどれでも 10% より下**（いちばん大きくて {A.pct(max(r['swapped'] for r in rows), 1)}）。"
                "これから登録する株の検証の「参考の列」は、この形で作る。")
    said = "・".join(f"「{r['name']}」で {A.pct(r['swapped'], 1)}" for r in over)
    return f"名前だけ入れ替える形でも、10% より下に収まらない場面がある（{said}）。だから、「参考の列」の形は、まだ決めない。"


def lines(got: dict) -> list[str]:
    rows, error = got["scenes"], [100 * sqrt(p * (1 - p) / got["worlds"]) for p in (0.05, GOAL, 0.3)]
    held, leaning = (max(r["width"] for r in rows if bool(r["lean"]) == rough) for rough in (False, True))
    return ["**表 1: 力の無い選び方が、「でたらめの 95% より良い」を通ってしまう割合**（正しい物差しなら 5%）", "",
            f"{NAMES} 銘柄・{YEARS} 年の作った世界を {got['worlds']}。5 つの場面で、同じ世界を使い回す（だから、1 つの場面が高めに出ると、ほかも高めに出やすい）。どの選び方にも、力はまったく無い。"
            "「荒い株に寄る」は、値動きの荒い株を選びやすいこと。「続きやすさ」は、きのうの点数が、きょうの点数にどれだけ残るか。", "",
            *A.table(["場面", "今の形（毎日、新しくでたらめに選ぶ）", "荒さと最近の上げ下げをそろえて、毎日選ぶ", "持ち方はそのままで、名前だけ、同じくらいの荒さの中で入れ替える"],
                     [[r["name"], *(A.pct(r[k], 1) for k in ("today", "alike", "swapped"))] for r in rows]), "",
            f"世界の数が {got['worlds']} なので、割合には、くじの誤差がある（5% の所で前後 {error[0]:.1f} ポイント、{A.pct(GOAL)} の所で {error[1]:.1f}、30% の所で {error[2]:.1f} くらいは、ふつうに動く）。", "",
            "3 つ目の形では、最近の上げ下げは、そろえていない（毎日変わるので、名前を丸ごと入れ替える形では、そろえられない）。", "",
            _reading(rows) + "済んだ判定は変えない。この表は、4 つある条件のうちの 1 つだけを、コストを引く前で見たもの。「力の無い方法が、この割合で合格する」という意味ではない。", "",
            "**表 2: 場面の中身**（Mac で出す「M2 の寄りぐあい」と、見くらべるための数字）", "",
            *A.table(["場面", "次の日も残る銘柄", "選んだ銘柄の荒さの順位（50 ＝ まん中・100 ＝ いちばん荒い）", "力が無くても、運だけで成績が広がる幅（今の形のでたらめを 1 として）"],
                     [[r["name"], A.pct(r["stay"]), f"{r['rough']:.0f}", f"{r['width']:.1f} 倍"] for r in rows]), "",
            f"同じ銘柄を何日も続けて持つと、運が打ち消し合わず、成績の幅が広がる（続けて持つ形では {held:.1f} 倍まで）。荒い株に寄る形は、荒い株どうしが一緒に動く分も、まとめて受けるので、{leaning:.1f} 倍まで広がる。"
            "今の形のでたらめは、毎日ちがう銘柄なので、幅が狭い。その差の分だけ、力が無くても通りやすくなる。"]


PARTS = (A.Part("9", "「でたらめより良い」の物差しの癖", "AX-14", compute, lines),)
