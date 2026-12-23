"""AX-26・AX-28: 株を売らずに、新しいお金だけで割合を戻すと、下げの深さはどうなるか（docs/arxiv_calc.md 3.1）。見るだけ。

道は、リスクの点検の 4 章（cfdbot/riskmore.py の 8.5）と同じもの。値段は取りに行かない。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import ax as A
from .. import riskcheck as R
from .. import riskmore as M
from ..wide import base

START = 0.67                                   # 始めの株の割合（今の割合）
LINES = (0.7, 0.6)                             # 株の割合の線
NEW = (0.02, 0.05, 0.10, 0.20)                 # 1 年に入れる新しいお金（始めの元手に対して）
FORMS = {"all": 1.0, "part": START, "steer": None}             # walk の usual: 今の決まりの形（ふだんは全部を株へ・67% を株へ）と、毎月合わせる形
HALF = 0.5                                     # 「全体が 5 割以上減る」
PAPER = 0.04                                   # AX-28: 1 年の伸びのずらし方の、論文と同じ大きさ（4 ポイント）
CLOSE = 2.0                                    # これより小さい差（ポイント）は、差と読まない


def yen_months(data) -> pd.Series:
    """円で見た S&P500 の月の変化率（配当なし）。リスクの点検の 4 章と同じ作り方。20 年ぶんに届かなければ、使わない。"""
    try:
        usdjpy = R.read_usdjpy(data)[R.YEN_SINCE:]
        m = R.in_yen(R.month_ends(R.read_index(data, R.STOCK)[R.INDEXES[R.STOCK][1]:]), usdjpy)
    except base.NotReady as e:
        raise A.NotReady(str(e)) from e
    r = m.pct_change().dropna()
    if len(r) < 12 * M.YEARS:
        raise A.NotReady(f"円で見た S&P500 の月が、{M.YEARS} 年ぶんに届かない（{len(r)} か月。./cfd stocks --fetch と ./cfd wide --fetch）")
    return r


def walk(paths: np.ndarray, line: float, new: float, usual: float | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """新しいお金だけで割合を戻しながら進んだときの、月末ごとの、運用だけの値（始め 1）・残高（始め 1）と、終わりの株の割合。

    new は 1 年に入れるお金（始めの元手 1 に対して）。毎月、値が動いた後に、12 分の 1 ずつ足す。株は 1 度も売らない。
    usual が数なら、今の決まりの形: 12 か月ごとに 1 回だけ割合を見て、line を超えていたら次の 12 か月のお金は全部預金へ、超えていなければ usual の分を株へ。
    usual が None なら、毎月のお金を、line にいちばん近づくように分ける形。
    """
    stock = np.full(len(paths), START)
    cash = 1.0 - stock
    each, value = new / 12, np.ones(len(paths))
    unit, balance = np.empty_like(paths), np.empty_like(paths)
    for t in range(paths.shape[1]):
        if usual is not None and t % 12 == 0:                     # 始めの 1 回は、1 か月目の値が動く前に見る
            into = np.where(stock > line * (stock + cash), 0.0, usual * each)
        before = stock + cash
        stock = stock * (1.0 + paths[:, t])
        total = stock + cash
        value = value * (total / before)                          # 新しいお金を足す前までの増え方だけを、つないでいく
        if usual is None:
            into = np.clip(line * (total + each) - stock, 0.0, each)
        stock, cash = stock + into, cash + (each - into)
        unit[:, t], balance[:, t] = value, stock + cash
    return unit, balance, stock / (stock + cash)


def drift(paths: np.ndarray, yearly: np.ndarray) -> np.ndarray:
    """道ごとに、1 年の伸びを yearly（0.04 なら 4 ポイント）だけずらした、月の変化率。"""
    return (1.0 + paths) * np.exp(yearly / 12)[:, None] - 1.0


def _name(x: float) -> str:
    return f"{x * 100:.0f}"


def _halved(values: np.ndarray) -> float:
    """それまでのいちばん高い所（始めの 1 も数える）から、5 割以上減る道の割合。"""
    return float((M.deepest(values) >= HALF).mean())


def _end(share: np.ndarray) -> dict:
    return {"mid": float(np.median(share)), "high": float(np.quantile(share, 0.95))}


def _line(paths: np.ndarray, line: float) -> dict:
    """1 つの線の、形 × 入れるお金ごとの数字と、くらべる相手の「毎年きっちり戻す」（終わりの割合は、いつも線のとおり）。"""
    out = {"yearly": {"unit": _halved(M.share_paths(paths, line)), "mid": line, "high": line}}
    for form, usual in FORMS.items():
        out[form] = {}
        for new in NEW:
            unit, balance, share = walk(paths, line, new, usual)
            out[form][_name(new)] = {"unit": _halved(unit), "balance": _halved(balance), **_end(share)}
    return out


def _unit(paths: np.ndarray, line: float, form: str) -> float:
    """表 3 の 1 つの数字。form は yearly・never か、毎月合わせる形で 1 年に入れるお金（"5" なら 5%）。"""
    if form == "yearly":
        return _halved(M.share_paths(paths, line))
    if form == "never":
        return _halved(M.share_paths(paths, START, back=False))
    return _halved(walk(paths, line, float(form) / 100, None)[0])


def compute(data, n: int = M.PATHS) -> dict:
    r = yen_months(data)
    x = r.to_numpy()
    paths = M.block_paths(x, 12 * M.YEARS, M.MAIN, n, np.random.default_rng(M.SEED))                 # リスクの点検の 4 章と、同じ種・同じ道
    left = M.share_paths(paths, START, back=False)
    years, swing = len(x) / 12, float(x.std(ddof=1) * np.sqrt(12))
    sd = {"record": swing / float(np.sqrt(years)), "paper": PAPER}
    draw = A.rng("先の見込み").standard_normal(n)                                                       # どの形・どの大きさにも、同じくじ
    worlds = {"plain": paths, **{k: drift(paths, s * draw) for k, s in sd.items()}}
    rows = [(line, form) for line in LINES for form in ("yearly", "5", "10")] + [(None, "never")]
    return {"start": f"{r.index[0]:%Y-%m}", "end": f"{r.index[-1]:%Y-%m}", "paths": n, "lines": {_name(line): _line(paths, line) for line in LINES},
            "never": {"unit": _halved(left), **_end(1.0 - (1.0 - START) / left[:, -1])},                # 預金は増えも減りもしないので、残りが株
            "years": years, "swing": swing, "sd": sd,
            "shifted": [{"line": _name(line) if line else "", "form": form, **{k: _unit(p, line, form) for k, p in worlds.items()}} for line, form in rows]}


# --------------------------------------------------------------------------- 報告の行
NAMES = {"all": "今の決まり（全部）", "part": "今の決まり（67%）", "steer": "毎月合わせる"}
WARI = {"70": "7 割", "60": "6 割"}


NOT_SURE = ("- 過去の月を並べ替えただけで、これから起きる確率ではない。0% でも「起きない」という意味ではない。大きな下げは、記録に 3〜4 回しか無いので、数字そのものは、大きく動きうる"
            "（`docs/risk_plan.md` 9 章の表では、「きっちり戻す・株 70%」の 13% に、1% 未満〜38% の幅が付いている）。小数の桁は、横の差を見るためだけのもの。月の途中の下げは入っていない。"
            "米国は、過去 50 年に、うまくいった国で、先も同じとは限らない")             # 引き出し方の表（payout.py）でも使う


def _gap(x: float, base_: float) -> float:
    """表に出している数字（小数 1 桁）どうしの差（ポイント）。出した数字と、印や読みが食い違わないように、丸めた後で引く。"""
    return round(round(100 * x, 1) - round(100 * base_, 1), 1)


def _mark(x: float, base_: float) -> str:
    d = _gap(x, base_)
    return " ↑" if d >= CLOSE else " ↓" if d <= -CLOSE else ""


def _against(t: dict, new: str) -> str:
    """1 つの額での、「きっちり戻す」とくらべた読み。"""
    marks = {f: _mark(t[f][new]["unit"], t["yearly"]["unit"]) for f in NAMES}
    more, less = ("・".join(NAMES[f] for f in NAMES if marks[f] == m) for m in (" ↑", " ↓"))
    kinds = set(marks.values())
    if len(kinds) == 1:
        return "どの形も、" + {"": "差とは読まない", " ↑": "2 ポイント以上多い", " ↓": "2 ポイント以上少ない"}[kinds.pop()]
    said = [f"{who}は、2 ポイント以上{word}" for who, word in ((more, "多く" if less else "多い"), (less, "少ない")) if who]
    return "、".join(said) + ("（ほかは、差とは読まない）" if "" in kinds else "")


def _first_reading(name: str, t: dict) -> str:
    groups: dict[str, list[str]] = {}
    for new in map(_name, NEW):
        groups.setdefault(_against(t, new), []).append(f"{new}%")
    return f"- **{WARI[name]}の線**: 「きっちり戻す」は {A.pct(t['yearly']['unit'], 1)}。" + "。".join(f"年 {'・'.join(v)} だと、{k}" for k, v in groups.items())


def _second_reading(name: str, t: dict) -> str:
    mids = [round(100 * t[f][new]["mid"]) for f in NAMES for new in map(_name, NEW)]
    low, high, line = min(mids), max(mids), int(name)
    if low >= line + CLOSE:
        where = "どの形・どの額でも、線より上に残る"
    elif high >= line + CLOSE:
        where = "線より上に残る所がある"
    elif low > line - CLOSE:
        where = "線の近くにいる"
    else:
        where = "線の近くか、線より下にいる"
    return f"- {WARI[name]}の線: まん中の道は、20 年後に株 {f'{low}〜{high}' if low < high else low}%。{where}"


def _third_reading(rows: list[dict], key: str, size: str) -> str:
    gaps = [_gap(x[key], x["plain"]) for x in rows]
    big, many = max(gaps, key=abs), sum(abs(g) >= CLOSE for g in gaps)
    said = f"- {size} ポイントほどずらすと、いちばん大きく変わった所で {'−' if big < 0 else '+'}{abs(big):.1f} ポイント"
    if not many:
        return said + "（2 ポイントより小さいので、差とは読まない）"
    if many == len(gaps):
        return said + f"。{many} か所とも、2 ポイント以上変わった"
    return said + f"。2 ポイント以上変わったのは、{len(gaps)} か所のうち {many} か所（↑↓ の所）で、ほかは差とは読まない"


def lines(got: dict) -> list[str]:
    never, news = got["never"], [_name(x) for x in NEW]
    first, second = [], []
    for name, t in got["lines"].items():
        base_ = t["yearly"]["unit"]
        for new in news:
            head = f"{WARI[name]}・年 {new}%"
            cells = [t[f][new] for f in NAMES]
            first.append([head, A.pct(base_, 1), *(f"{A.pct(c['unit'], 1)}{_mark(c['unit'], base_)}（{A.pct(c['balance'], 1)}）" for c in cells),
                          A.pct(never["unit"], 1) + _mark(never["unit"], base_)])
            second.append([head, *(f"{A.pct(c['mid'])}（{A.pct(c['high'])}）" for c in (*cells, never))])
    size = {k: f"{round(100 * s, 1):g}" for k, s in got["sd"].items()}
    third = []
    for x in got["shifted"]:
        form = {"yearly": "きっちり戻す", "never": "戻さない"}.get(x["form"], f"毎月合わせる 年 {x['form']}%")
        third.append([f"{WARI[x['line']]}・{form}" if x["line"] else form, A.pct(x["plain"], 1), *(A.pct(x[k], 1) + _mark(x[k], x["plain"]) for k in size)])
    return [
        f"見るだけの表（判定ではない）。円で見た米国の株の指数の月の動き（{got['start']}〜{got['end']}）を並べ替えて作った、20 年の道 {got['paths']:,} 本。"
        "始めの株は 67%、残りは利息 0 の預金。**どの形でも、株は 1 度も売らない**（くらべる相手の「きっちり戻す」だけは、線の割合から始めて、毎年、売ってでも線に戻す）。",
        "",
        "- 今の決まり: 12 か月ごとに 1 回だけ割合を見る。線を超えていたら、次の 12 か月の新しいお金は、全部、預金へ。超えていなければ、ふだんどおり（全部を株へ／67% を株へ、の 2 通り）",
        "- 毎月合わせる: 毎月の新しいお金を、線にいちばん近づくように、足りない側へ",
        "- 「年 5%」は、始めの元手の 5% を、1 年かけて入れること。「戻さない」は、新しいお金なしで、67% から持ったまま",
        "",
        "**表 1: 全体が、それまでのいちばん高い所から 5 割以上減る道の割合**",
        "",
        *A.table(["線・入れるお金", "きっちり戻す", *NAMES.values(), "戻さない"], first),
        "",
        "かっこの外は、運用だけの下げ（入れたお金で薄めない）。かっこの中は、残高の下げ。残高は、新しいお金が足される分だけ浅く見えるだけで、負けが小さくなったのではない。"
        "↑↓ は、「きっちり戻す」より 2 ポイント以上多い・少ない印（かっこの外でくらべる）。↓ は、やり方が上手だからではなく、預金に回るお金が多く、株の割合が小さくなった分だけ下げが浅い、という意味。"
        "始めの株の割合も、「きっちり戻す」は線の割合、ほかは 67% で、少し違う。",
        "",
        *(_first_reading(name, t) for name, t in got["lines"].items()),
        "",
        "**表 2: 20 年後の株の割合**（まん中の道。かっこの中は、多いほうから 20 本に 1 本）",
        "",
        *A.table(["線・入れるお金", *NAMES.values(), "戻さない"], second),
        "",
        *(_second_reading(name, t) for name, t in got["lines"].items()),
        "",
        "**表 3: 先の伸びも分からないとした場合の、5 割以上減る道の割合**（運用だけの下げ）",
        "",
        *A.table(["線・形", "ずらさない", *(f"{s} ポイントほどずらす" for s in size.values())], third),
        "",
        f"道ごとに、1 年の平均の伸びを、くじで上か下にずらした（ずらす大きさの平均は 0）。{size['record']} ポイントは、{got['years']:.0f} 年の記録から 1 年の平均の伸びを測ったときの、ふつうに起きる測りまちがいの大きさ。"
        f"どの道も同じだけずらすのではなく、3 本に 2 本ほどは、これより小さく、3 本に 1 本ほどは、これより大きくずらしている。{size['paper']} ポイントは、論文と同じ大きさ。↑↓ は、「ずらさない」より 2 ポイント以上多い・少ない印。",
        "",
        *(_third_reading(got["shifted"], k, s) for k, s in size.items()),
        "",
        "**読み方**（計算の前に決めたもの）",
        "",
        "- 見るのは、横の差だけ。2 ポイントより小さい差は、差と読まない",
        "- この表だけを理由に、線（7 割）を上げない。線を下げると決めたときも、持っている株は売らない（新しく入れるお金を、預金のほうに回すだけ）",
        "- NISA の個別株・配当・税・費用は入っていない（配当なしなので、悪いほうに多めに出る。個別株は、指数より大きく動きやすい）",
        NOT_SURE,
    ]


PARTS = (A.Part("1", "新しいお金で割合を戻す・先の見込みも分からないとする道", "AX-26・AX-28", compute, lines),)
