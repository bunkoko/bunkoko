"""フィリップと Yahoo の成績の食い違いを、段に分ける（総点検 A2 の続き）。決まりは docs/arxiv_calc.md 3.3。

見るだけ。表 3（cfdbot/ax/rolls.py）と同じ期間・コスト・決まりで、値段の作りだけを、1 つずつ替える。値段は取りに行かない。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cfdbot import ax as A
from cfdbot.ax import rolls as R
from cfdbot.context import FUTURES_FOR, yahoo_frame
from cfdbot.data import resample_ohlc
from cfdbot.train.config import tf_minutes
from cfdbot.train.dataset import Dataset

HOURS = range(24)                              # 足を切る時刻（日本時間の、何時か）
STEPS = ("broker", "clock", "close", "yahoo")
LABELS = {"broker": "今のまま（フィリップ。日本時間の 0 時で切る）", "clock": "切る時刻を、Yahoo と同じにする（ニューヨークの 18 時）",
          "close": "1 日の終わりの値段も、Yahoo に替える", "yahoo": "日中の始値・高値・安値も替える（Yahoo のまま）"}
WHY = {"clock": "足を切る時刻", "close": "1 日の終わりの値段", "yahoo": "日中の始値・高値・安値"}
# 作った 1 時間足（中身は同じ）を 24 通りの時刻で切ったときの、いちばん高い強さと低い強さの差（平均・いちばん小さい回・大きい回）と、
# 0 時の切り方が 24 通りの平均から外れる大きさ（平均・いちばん外れた回）。作り方は tests/test_ax_rolls.py の hourly（種 0〜19。2026-12-23）
HOUR_LUCK = {"worlds": 20, "usual": 0.71, "least": 0.40, "most": 0.91, "off": 0.17, "far": 0.35}
# 中身がまったく同じ、作った値段（Yahoo の終わりの値段だけを、午後の値段にした）で、段ごとの大きさが 20 回に 19 回は収まる所・食い違いの全体が
# SIDE_LINE 以上になった回数・いちばん大きい回・どれかが「いちばんの理由」と出た回数・そのうち、上の目安もこえた回数。作り方は tests/test_ax_cuts.py の
# afternoon（種 1000〜1199。2026-12-23）
STEP_LUCK = {"worlds": 200, "clock": 0.55, "close": 0.41, "yahoo": 0.31, "apart": 71, "most": 0.89, "named": 50, "past": 20}


# --------------------------------------------------------------------------- 値段の作り
def cut(fine: pd.DataFrame, hour: int) -> pd.DataFrame:
    """1 時間足 → 日本時間の hour 時で切った日足。0 時なら、今の日足（MT5 のチャートと同じ）。"""
    return resample_ohlc(fine, "1D", 9 - hour)


def new_york(fine: pd.DataFrame) -> pd.DataFrame:
    """1 時間足 → Yahoo と同じ、ニューヨークの 18 時から次の日の 18 時までの日足。日曜の 17 時台の足は、1 本だけの日を作らないように、月曜の始まりに入れる。"""
    hour, ny = pd.Timedelta(hours=1), fine.index.tz_convert("America/New_York")
    early = (ny.dayofweek == 6) & (ny.hour == 17)
    moved = (fine.index - hour).where(~early, fine.index.floor("h"))         # 1 時間ずらしてから 17 時で切る ＝ 18 時で切る
    f = resample_ohlc(fine.set_axis(moved), "1D", "ny_close")
    return f.set_axis(f.index + hour)


def other_end(close: pd.Series, bars: pd.DataFrame) -> pd.DataFrame:
    """終わりの値段だけを close（取引日ごと）に替えた日足。両方にある日だけ。

    始値・高値・安値は bars のまま、2 つの値段の水準のちがい（終わりの値段の割合の、前後 2 日ずつを入れた 5 日のまん中）だけを掛ける。
    その日だけの割合を掛ける（R.shaped）と、close が午後の値段のとき、夕方までの動きが 1 日だけのゆれとして日中の値段に入り、
    中身が同じ、作った値段でも、強さが 0.3 ほど低く出る（docs/arxiv_calc.md 3.8）。
    """
    day = R.bar_days(bars.index)
    b = bars.loc[day.isin(close.index) & ~day.duplicated(keep="last"), ["open", "high", "low", "close"]]
    end = close.reindex(R.bar_days(b.index)).to_numpy(float)
    level = pd.Series(end / b["close"].to_numpy(float)).rolling(5, center=True, min_periods=1).median().to_numpy()
    out = b.mul(level, axis=0).assign(close=end)
    return out.assign(high=out.max(axis=1), low=out.min(axis=1))


def fine_prices(ds: Dataset, key: str) -> pd.DataFrame:
    """日足を切り直す材料（1 時間足。無ければ、それより細かい足）。"""
    have = [t for t in ds.file_timeframes(key) if tf_minutes(t) <= 60]
    if not have:
        raise A.NotReady(f"フィリップの{R.NAMES[key]}の 1 時間足が無い（Mac の前で、MT5 の書き出し〈CfdExportBars〉の後に `./cfd data`）")
    return ds.frames[key][have[-1]]


def widths(broker: pd.DataFrame, yahoo: pd.DataFrame, start: pd.Timestamp) -> dict:
    """同じ時刻で切った 2 つの日足の、1 日の値幅（(高値 − 安値) ÷ 終値）のくらべ。両方にある日だけ。"""
    w = pd.DataFrame({k: R.by_day(f.index, (f["high"] - f["low"]) / f["close"]) for k, f in (("b", broker), ("y", yahoo))}).dropna()
    w = w[w.index >= start]
    return {"width": float(w["y"].mean() / w["b"].mean()), "narrow": float((w["y"] < 0.5 * w["b"]).mean()), "wide": float((w["y"] > 2 * w["b"]).mean())}


# --------------------------------------------------------------------------- 計算
def compare(broker: dict, yahoo: dict, fine: dict, rel: dict, picks, instruments: dict, bt, start: pd.Timestamp, hours=None) -> dict:
    """今のフィリップ → 時刻だけ → 終わりの値段も → Yahoo、の順に 1 つずつ替えて当てる。足を切る時刻だけを変えた分も。"""
    hours = list(HOURS if hours is None else hours)
    on = R.bench(broker, yahoo, rel, picks, instruments, bt, start)
    same = {k: new_york(f) for k, f in fine.items()}
    mixed = {k: other_end(R.by_day(yahoo[k].index, yahoo[k]["close"]), f) for k, f in same.items()}
    frames = {"broker": broker, "clock": same, "close": mixed, "yahoo": yahoo}
    steps = {s: {k: R.score(r) for k, r in on.runs(on.prices(frames[s])).items()} for s in STEPS}
    cuts = [R.score(on.run(on.prices({k: cut(f, h) for k, f in fine.items()}), on.picks)) for h in hours]
    seen, there = on.prices(same), on.prices(yahoo)
    rows = [{"key": k, **R.alike(seen[k], there[k], on.begin), **widths(seen[k], there[k], on.begin)} for k in on.first]
    return {"first": f"{on.begin:%Y-%m-%d}", "last": f"{on.last:%Y-%m-%d}", "steps": steps, "rows": rows, "hours": hours, "cuts": cuts}


def compute(data) -> dict:
    s = R.broker_setup(str(data))
    fine = {k: fine_prices(s.ds, k) for k in s.symbols}
    yahoo = {k: yahoo_frame(s.store, FUTURES_FOR[k]) for k in s.symbols}
    return compare(s.period_b.frames, yahoo, fine, R.costs(s), s.picks, s.period_b.instruments, s.bt_a, pd.Timestamp(R.SPLIT))


# --------------------------------------------------------------------------- 読み方と報告
def move(x: float) -> str:
    return "ほぼ同じ" if abs(x) < 0.005 else f"{abs(x):.2f} {'高い' if x > 0 else '低い'}"


def step_word(all_: dict) -> str:
    """いちばん大きい段が、0.3 以上で、食い違い全体の半分以上なら、それを「いちばんの理由」と読む。逆向きの段は、理由に数えない。"""
    x = [all_[s] for s in STEPS]
    if any(v is None for v in x):
        return "強さを数えられないので、読まない"
    total = round(x[-1] - x[0], 6)
    if abs(total) < R.SIDE_LINE:
        return f"食い違いは {R.size(abs(total), R.SIDE_LINE)} で、{R.SIDE_LINE} より小さい。段に分けて読むほどの差は無い"
    by = {s: round(b - a, 6) for s, a, b in zip(STEPS[1:], x, x[1:])}
    top = max(by, key=lambda s: by[s] * np.sign(total))
    size = by[top] * np.sign(total)
    if size >= R.SIDE_LINE and size >= abs(total) / 2:
        weak = f"。ただし、中身が同じ、作った値段でも、この段は {STEP_LUCK[top]:.2f} くらいまで動くので、運だけかもしれない" if size <= STEP_LUCK[top] else ""
        back = "。逆向きの段もあるので、全体より大きい" if size > abs(total) else ""
        return f"食い違い {abs(total):.2f} のうち、いちばん大きいのは「{WHY[top]}」のちがい（{R.size(size, STEP_LUCK[top])}{back}）。これを、いちばんの理由と読む{weak}"
    return f"食い違い {abs(total):.2f} のうち、いちばん大きい段でも {R.size(size, R.SIDE_LINE)}。どれか 1 つの理由には、しぼれない"


def hour_word(values: list) -> str:
    """はじめの 1 つが、今の切り方。"""
    if any(v is None for v in values):
        return "強さを数えられない時刻があるので、読まない"
    now, mean = values[0], float(np.mean(values))
    rank = 1 + sum(v > now for v in values)
    return (f"今の切り方の {R.num(now)} は、{len(values)} 通りの中で上から {rank} 番目で、平均 {R.num(mean)} {'と、' if abs(now - mean) < 0.005 else 'より '}{move(now - mean)}。"
            "この期間の強さは、1 つの切り方ではなく、平均のほうで言う（たまたま良い時刻・悪い時刻だった分が、ならされるため）")


def spread_word(values: list) -> str:
    """時刻ごとの高い低いを、中身がまったく同じ、作った値段で出る幅とくらべる。"""
    if any(v is None for v in values):
        return "強さを数えられない時刻があるので、読まない"
    u, wide = HOUR_LUCK, round(max(values) - min(values), 6)
    usual = (f"中身がまったく同じ、作った値段でも、いちばん高い時刻と低い時刻の差は、ふつう {u['usual']:.2f}（{u['worlds']} 回で {u['least']:.2f}〜{u['most']:.2f}）あり、"
             f"0 時の切り方は、平均から、ふつう {u['off']:.2f}、いちばん外れた回で {u['far']:.2f} 外れた")
    if wide <= u["most"]:
        return f"いちばん高い時刻と低い時刻の差は {R.size(wide, u['most'])}。{usual}。いちばん大きかった回をこえないので、時刻ごとの高い低いは、運と見分けられない"
    return f"いちばん高い時刻と低い時刻の差は {R.size(wide, u['most'])}。{usual}。それより大きいので、運だけでは出にくい幅（時刻そのものに、理由があるのかもしれない。それでも、時刻は選ばない）"


def lines(got: dict) -> list[str]:
    steps, cuts = got["steps"], [c["strength"] for c in got["cuts"]]
    keys = list(steps["broker"])
    rows, before = [], None
    for s in STEPS:
        x = steps[s]["all"]["strength"]
        rows.append([LABELS[s], R.num(x), "–" if s == "broker" else "数えられない" if None in (x, before) else move(x - before), str(steps[s]["all"]["trades"]),
                     *(R.num(steps[s][k]["strength"]) for k in keys[1:])])
        before = x
    known = [c for c in cuts if c is not None]
    u = STEP_LUCK
    ends = ["数えられない"] * 3 if not known else [R.num(float(np.mean(known))), R.num(min(known)), R.num(max(known))]
    return [f"表 3 の食い違いが、どこから来たのかを見る。期間（{got['first']}〜{got['last']}）・コスト・決まりは、同じデータで出した表 3 と同じ（値段の控えが新しくなっていれば、前に書き写した 8.3.2 とは、少しちがう）。", "",
            "**表 4: 値段の作りを、1 つずつ Yahoo に替えていく**", "",
            *A.table(["値段の作り", "強さ: 4 商品まとめて", "前の段より", "取引の数", *(R.NAMES[k] for k in keys[1:])], rows), "",
            f"- {step_word({s: steps[s]['all']['strength'] for s in STEPS})}",
            f"- 運だけで動く大きさの目安（中身がまったく同じ、作った値段 {u['worlds']} 回）: 20 回に 19 回は、{'、'.join(f'{WHY[s]} {u[s]:.2f}' for s in STEPS[1:])} より小さい。"
            f"{u['worlds']} 回のうち {u['apart']} 回は、運だけで食い違いの全体が {R.SIDE_LINE} 以上になり（いちばん大きい回で {u['most']:.2f}）、"
            f"うち {u['named']} 回は、どれかの段が「いちばんの理由」と出た（その {u['past']} 回は、上の目安もこえていた）。だから、言葉だけで決めずに、段の大きさを見る",
            "- 2 段目で変わるのは、時刻だけではない: 土曜の朝の短い足も無くなり、1 年の足が 2 割ほど減るので、同じ「55 本」で見る長さが、その分だけ長くなる（表 5 の、朝 6〜8 時の切り方も、足の数がちがう）",
            "- 1 日の終わりの値段のちがい ＝ 契約が替わる日の段差・終わりの値段を決める時刻・先物とフィリップの商品のちがい。日中のちがい ＝ Yahoo の始値・高値・安値の質（取引の少ない契約だと、本当の高値・安値が入らないことがある）",
            "- 読むのは「4 商品まとめて」の列だけ。商品ごとの列は、運のふれが大きいので、参考。替える順番を変えると、段ごとの大きさも変わる", "",
            "**表 4 の続き: 切る時刻をそろえたときの、2 つの値段の似ぐあい**", "",
            *A.table(["商品", "1 日の動きの似ぐあい", "5 日の動きの似ぐあい", "1 日の値幅: Yahoo ÷ フィリップ", "Yahoo の値幅が半分に届かない日", "Yahoo の値幅が 2 倍より大きい日"],
                     [[R.NAMES[r["key"]], R.num(r["alike"]), R.num(r["alike5"]), f"{r['width']:.2f} 倍", A.pct(r["narrow"], 1), A.pct(r["wide"], 1)] for r in got["rows"]]), "",
            "**表 5: 足を切る時刻だけを、24 通りに変える（フィリップの値段）**", "",
            *A.table(["今の切り方（日本時間の 0 時）", f"{len(cuts)} 通りの平均", "いちばん低い時刻", "いちばん高い時刻"], [[R.num(cuts[0]), *ends]]), "",
            f"- {hour_word(cuts)}",
            "- 日本時間の、切る時刻ごとの強さ: " + "・".join(f"{h} 時 {R.num(c)}" for h, c in zip(got["hours"], cuts)),
            f"- {spread_word(cuts)}",
            "- **いちばん良い時刻を選ばない**（選ぶと、運の良かった時刻を選ぶことになる）。どの結果でも、EA の設定は変えない・本番に進む条件も変えない"]


PARTS = (A.Part("3.3", "食い違いの理由を、段に分ける", "総点検 A2 の続き", compute, lines),)
