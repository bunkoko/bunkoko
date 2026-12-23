"""値段を見る前のコスト（AX-2）。決まりは docs/arxiv_calc.md 2.6。

1 年に消える割合 ＝ 1 日の入れ替え × 往復のコスト × 245 日（月ごとの形は、1 か月の入れ替え × 往復のコスト × 12）。
数字は、今までの文書から写した docs/team_20261222/costs.csv だけ（出どころの行つき）。相場のデータは使わない。
"""

from __future__ import annotations

import csv
from pathlib import Path

from cfdbot import ax as A

FILE = Path(__file__).resolve().parents[2] / "docs/team_20261222/costs.csv"
YEAR, MONTHS = 245, 12
LIMIT = 1 / 3                                                                 # コストは、コストの前の儲けの 3 分の 1 まで
MONTHLY = "1 か月"


def yearly(replaced: float, cost: float, times: int = YEAR) -> float:
    """1 年に消える割合。times は、1 年に何回数えるか（1 日ごとなら 245、1 か月ごとなら 12）。"""
    return replaced * cost * times


def full(hold: str) -> tuple[float, int]:
    """入れ替えの数字が無いとき: いつも満額で持ち、持つ日数で 1 回りするとした入れ替えと、1 年に数える回数。"""
    return (1.0, MONTHS) if hold == MONTHLY else (1 / float(hold), YEAR)


def compute(path: Path = FILE) -> dict:
    with Path(path).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    done, missing, todo = [], [], []
    for r in rows:
        name, before, after, replaced = r["検証"], *(float(r[k]) / 100 if r[k] else None for k in ("前（年%）", "後（年%）", "1 日の入れ替え（%）"))
        if r["済み"] == "0":
            share, times = (replaced, YEAR) if replaced is not None else full(r["持つ日数"])
            cost = yearly(share, float(r["往復のコスト（%）"]) / 100, times)
            todo.append({"name": name, "cost": cost, "need": cost / LIMIT, "full": replaced is None})
        elif before is None or after is None:
            missing.append(name)
        else:
            done.append({"name": name, "before": before, "after": after, "cost": before - after,
                         "share": (before - after) / before if before > 0 else None, "derived": "計算した数: 前＝" in r["注"]})
    return {"done": done, "missing": missing, "todo": todo}


def close(d: dict) -> bool:
    """文書の数字の丸め（0.1 ポイント）だけで、割合が 3 分の 1 の線をまたぐか。足し算で出した数は、見ない。"""
    def share(before, after):
        return (before - after) / before
    a, b, half = d["before"], d["after"], 0.0005
    return not d["derived"] and share(a - half, b + half) < LIMIT < share(a + half, b - half)


def _share(x: float | None) -> str:
    return "前がマイナス" if x is None else "前より大きい" if x > 1 else A.pct(x)


def _short(name: str, names: list[str]) -> str:
    """記号だけにする。記号の無いもの・同じ記号が 2 つあるものは、そのまま。"""
    head = name.split()[0]
    return head if name[0].isascii() and [x.split()[0] for x in names].count(head) == 1 else name


def lines(got: dict) -> list[str]:
    plus = [d for d in got["done"] if d["share"] is not None and "参考" not in d["name"]]       # 参考の数字は、検証の数に入れない
    heavy = [d for d in plus if d["share"] > LIMIT]
    near = [_short(d["name"], [x["name"] for x in plus]) for d in plus if close(d)]
    judged = any(d["name"].startswith("J7") for d in got["done"]) and any(d["name"].startswith("A1") for d in got["done"])
    one = [[d["name"] + ("＊" if d["derived"] else ""), A.pct(d["before"], 1), A.pct(d["after"], 1), _share(d["share"])] for d in got["done"]]
    two = [[d["name"], A.pct(d["cost"], 1), A.pct(d["need"], 1), "いつも満額で持つとしたとき" if d["full"] else "同じ形の記録から"] for d in got["todo"]]
    out = ["数字は、今までの文書に書いてあるものだけ（出どころの行は `docs/team_20261222/costs.csv`）。見たのは、株を選んで持つ検証と、広げた候補（`docs/wide.md`）。"
           "株の季節の癖（月替わり・ハロウィーンなど）・EA・暗号資産・原油のキャリー・束などは、見ていない。", "",
           "表 1 の割合は、文書の「コストの前 − コストの後」から出した。登録済みの検証（表 2）は、まだ成績が無いので、「1 日の入れ替え × 往復のコスト × 245 日」（月に 1 回入れ替えるものは、1 か月の入れ替え × 往復のコスト × 12）で見込みを出した。"
           "この式を使うのは、表 2 だけ。丸めや日の数え方のちがいで、文書の差とは 0.3 ポイントほどずれることがある。", "",
           "**表 1: 済んだ検証（年。くらべる相手との差）**", "", *A.table(["検証", "コストの前", "コストの後", "前のうち、コストの割合"], one), "",
           f"＊は、コストの前の数字を、文書の入れ替えやコストから足し算で出したもの（C1〜C3 の入れ替えは、測った数ではなく、置いた数）。コストの前がプラスだった {len(plus)} 個{'（J7 の参考は数えない）' if judged else ''}のうち {len(heavy)} 個で、コストが前の儲けの 3 分の 1 より大きかった"
           f"{'（' + '・'.join(near) + ' は、丸め方で変わるほど、境目に近い）' if near else ''}。済んだ検証の判定は変えない。"]
    if judged:
        out += ["", "J7 と A1 の数字は、判定の表（J7 は年 33.0%・A1 は年 −5.8%。どちらもコストの後）とは、数えた形が少しちがう。J7 は、少しの大当たりに頼っている印が出ていて、前に見た決算では、コストの後は年 −10.1% だった。"
                "コストの割合が小さいことは、良い方法という意味ではない。"]
    if got["missing"]:
        out += ["", f"見た中の、ほかの {len(got['missing'])} 個は、コストの前の数字が文書に無いので、表に入れていない（{'・'.join(_short(x, got['missing']) for x in got['missing'])}）。"]
    return [*out, "", "**表 2: 登録済みで、まだ計算していない検証（年）**", "",
            *A.table(["検証", "コストの見込み", "3 分の 1 に収まるために要る、コストの前の儲け", "見込みの出し方"], two), "",
            "「いつも満額で持つとしたとき」は、入れ替えの数字が文書に無いので、お金を全部、休みなく使い、持つ日数ごとに全部入れ替わると置いたもの（いちばん多く見た数字）。持つ株の無い日や、入れ替わらずに残る株がある分、本当のコストは、これより小さい見込み。"
            + ("S-F1 は「足した版 − 今の版」の差で見る検証なので、差にかかるコストは、この数字よりずっと小さい。" if any(d["name"].startswith("S-F1") for d in got["todo"]) else ""), "",
            "**読み方**: 表 2 は、期待の大きさを先に知るためだけ。登録済みの決まりは変えない。「3 分の 1」の線は、これから登録するものにだけ使う。"]


PARTS = (A.Part("6", "値段を見る前のコスト", "AX-2", compute, lines),)
