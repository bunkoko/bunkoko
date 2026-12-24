"""別に取るデータ（docs/jquants_added.md 5 章・6 章の 5。番号 4・5・6・15・26〜33・37 と、日足に時価総額の無い年の見くらべ）の取得と読み込み。

- 置き場所は、もとのデータとは別（data/jquants_added。コミットしない）。プランと、取引のあった日は、もとのデータの取得の記録（state.json）から読む
- **使う項目だけを残す。** 項目の名前が見込みと違えば、その種類だけを飛ばして、名前（値は出さない）を言う。名前だけを直して、11 章に書く
- 1.2 秒に 1 件（無料のプランは 13 秒）・同時に 1 本・続きから。間隔と、断られたときの待ち方は、もとの取得と同じ部品（cfdbot/jquants.py の Client）
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .. import jquants as J
from .. import survivorship as S
from .company import ANNUAL, kind_of

MAX_KINDS = 3                               # 続けて、この種類の数 × 3 回断られたら、全部止める（キーやプランの誤り。相手に迷惑をかけない）
TRY = 3                                     # 見本の日に行が無いとき、となりの日を見る回数
ACCOUNT = re.compile(r"current assets|liabilit|gross profit|securities", re.I)    # くわしい決算で残す科目（どの名前を使うかは、名前の一覧を見て決める。1.3）
YEARLY = "120"                              # 書類の種類: 有価証券報告書
PARTS = ("Report", "Largest", "SecondLargest")                                    # 会社自身・いちばん大きい子会社・2 番目の子会社（JM-33）
NEAR, FAR = 14, 75                          # オプションで残す、取引の最後の日までの日数（使うのは 14 日以上で、いちばん近い限月。JM-37）
Log = Callable[[str], None]


def beside(main: Path) -> Path:
    """置き場所（もとのデータの置き場所のとなり。data/jquants → data/jquants_added）。"""
    return Path(main).with_name(Path(main).name + "_added")


class Renamed(Exception):
    """項目の名前が、見込みと違う。"""


@dataclass(frozen=True)
class Kind:
    label: str
    path: str                               # 入口
    days: str                               # 頼む日: weekday 平日の全部・traded 取引のあった日・week 週の最後の取引日・half 6 月と 12 月の最後の取引日・year 1 年ごと（期間で）
    since: str                              # データの始まり
    numbers: tuple[int, ...]                # 使う番号
    need: tuple[str, ...]                   # 無ければ、この種類を飛ばす項目
    keep: Callable[[list[dict]], list[dict]]                                      # 使う分だけを残す
    inside: tuple[str, tuple[str, ...]] | None = None                             # 入れ子の中の、要る項目
    ask: str = "date"                       # 日を渡す引数の名前
    busy: str = ""                          # 見本に取る、記録の多い日（月-日）
    shown: tuple[str, ...] = ()             # 見本で、書き方の種類と数を出す項目（会社や人の名前は入れない）
    free: bool = False                      # 無料のプランでも取れるか


# --------------------------------------------------------------------------- 使う分だけを残す
def _only(*names: str) -> Callable[[list[dict]], list[dict]]:
    return lambda rows: [{n: r.get(n) for n in names} for r in rows]


DOC = ("DiscDate", "DiscTime", "Code", "DiscNo", "DocType")
FILED = ("DocId", "Code", "SubDate", "SubTime", "PerEn")


def _annual(rows: list[dict]) -> list[dict]:
    """くわしい決算: 本決算の書類の、使うかもしれない科目だけ（科目の名前 → 値 の形のまま、文字にして残す）。"""
    return [{k: r.get(k) for k in DOC} | {"FS": json.dumps({k: v for k, v in (r.get("FS") or {}).items() if ACCOUNT.search(k)}, ensure_ascii=False)}
            for r in rows if kind_of(r.get("DocType")) == ANNUAL]


def _first_holder(rows: list[dict]) -> list[dict]:
    """大株主: 有価証券報告書の、いちばん大きい株主だけ。表の無い報告書も、空の行で残す（古い報告書で数えないため）。"""
    first = lambda r: [h for h in r.get("Hldrs") or [] if str(h.get("Rank")).split(".")[0] == "1"] or [{}]
    return [{k: r.get(k) for k in FILED} | {"HldrName": h.get("HldrName"), "ShsRatio": h.get("ShsRatio")}
            for r in rows if str(r.get("DocTypeCode")) == YEARLY for h in first(r)]


def _cross(rows: list[dict]) -> list[dict]:
    """持ち合い: 3 つの欄の、上場している株の、銘柄の数（_n）と帳簿の額（_v）。"""
    return [{k: r.get(k) for k in FILED} | {f"{p}_{x}": (r.get(p) or {}).get(name) for p in PARTS for x, name in (("n", "ListedIss"), ("v", "ListedBookVal"))}
            for r in rows if str(r.get("DocTypeCode")) == YEARLY]


LARGE = ("DocId", "Code", "SubDate", "SubTime", "DocTypeCode", "DocTitle")


def _reports(rows: list[dict]) -> list[dict]:
    """大量保有: 書類の題と、持っている人の名前（新しく 5% を超えた報告書だけを使う。それを見分けるのは、読むとき）。"""
    return [{k: r.get(k) for k in LARGE} | {"Names": json.dumps([h.get("HldrName") for h in r.get("Hldrs") or []], ensure_ascii=False)} for r in rows]


OPTION = ("Date", "Code", "Strike", "EmMrgnTrgDiv", "PCDiv", "LTD", "IV", "UnderPx")


def _near(rows: list[dict]) -> list[dict]:
    """オプション: 取引の最後の日まで 14〜75 日の限月だけ。"""
    if not rows:
        return []
    t = pd.DataFrame(_only(*OPTION)(rows))
    last = pd.to_datetime(t["LTD"].astype(str), format="ISO8601", errors="coerce")
    if last.isna().all():
        raise Renamed("LTD（取引の最後の日）を、日付として読めない")
    left = (last - pd.to_datetime(t["Date"].astype(str), format="ISO8601", errors="coerce")).dt.days
    return t[left.between(NEAR, FAR)].to_dict("records")


KINDS = {                                   # 取る順（早く終わるものから）
    "investors": Kind("投資家の種類ごとの売り買い", "/equities/investor-types", "year", "2008-01-16", (29,), ("PubDate", "StDate", "EnDate", "Section", "FrgnBal"),
                      _only("PubDate", "StDate", "EnDate", "Section", "FrgnBal"), shown=("Section",)),
    "valuation": Kind("割安さの指標（日足に時価総額の無い年の、見くらべに使う）", "/equities/valuation", "half", "2008-07-08", (), ("Date", "Code", "MktCap"),
                      _only("Date", "Code", "MktCap"), free=True),
    "options": Kind("日経 225 オプション", "/derivatives/bars/daily/options/225", "week", "2016-07-20", (37,), OPTION, _near, shown=("PCDiv", "EmMrgnTrgDiv")),
    "margin": Kind("信用の残り", "/markets/margin-interest", "week", "2012-02-10", (26,), ("Date", "Code", "LongVol"), _only("Date", "Code", "LongVol")),
    "large": Kind("大量保有", "/edinet/large-volume-shareholders", "weekday", "2021-07-01", (31, 32), (*LARGE, "Hldrs"), _reports,
                  inside=("Hldrs", ("HldrName",)), shown=("DocTypeCode", "DocTitle")),
    "cross": Kind("持ち合い", "/edinet/cross-shareholdings", "weekday", "2020-03-31", (33,), (*FILED, "DocTypeCode", *PARTS), _cross,
                  inside=("Report", ("ListedIss", "ListedBookVal")), busy="06-27", shown=("DocTypeCode",)),
    "holders": Kind("大株主", "/edinet/major-shareholders", "weekday", "2016-06-01", (30,), (*FILED, "DocTypeCode", "Hldrs"), _first_holder,
                    inside=("Hldrs", ("Rank", "HldrName", "ShsRatio")), busy="06-27", shown=("DocTypeCode",)),
    "breakdown": Kind("売り買いの内わけ", "/markets/breakdown", "traded", "2015-04-01", (28,), ("Date", "Code", "LongBuyVa", "MrgnBuyNewVa", "MrgnBuyCloseVa"),
                      _only("Date", "Code", "LongBuyVa", "MrgnBuyNewVa", "MrgnBuyCloseVa")),
    "earnings": Kind("決算の予定日", "/fins/earnings-date", "weekday", "2014-09-01", (15,), ("PubDate", "SchDate", "FQName", "FYE", "Code"),
                     _only("PubDate", "SchDate", "FQName", "FYE", "Code"), shown=("FQName", "SchDate", "FYE"), free=True),
    "shorts": Kind("空売りの報告", "/markets/short-sale-report", "weekday", "2013-11-07", (27,),
                   ("DiscDate", "CalcDate", "Code", "SSName", "DICName", "FundName", "ShrtPosToSO", "Notes"),
                   _only("DiscDate", "CalcDate", "Code", "SSName", "DICName", "FundName", "ShrtPosToSO", "Notes"), ask="disc_date"),
    "details": Kind("くわしい決算", "/fins/details", "weekday", "2009-01-13", (4, 5, 6), (*DOC, "FS"), _annual, inside=("FS", ()), busy="05-14", shown=("DocType",)),
}


def _title(name: str) -> str:
    k = KINDS[name]
    return k.label + (f"（番号 {'・'.join(map(str, k.numbers))}）" if k.numbers else "")


# --------------------------------------------------------------------------- どの日を、どう頼むか
def traded(main: Path) -> list[str]:
    """もとのデータの、取引のあった日。"""
    state = J.load_state(Path(main))
    return S.plan_days(state, "bars", S.only_plan(state))


def asked(kind: Kind, days: list[str]) -> list[str]:
    """頼む日（1 年ごとのものは、年）。days ＝ 取引のあった日。もとのデータの期間の中だけ。"""
    if not days:
        return []
    if kind.days == "year":
        return [str(y) for y in range(max(int(kind.since[:4]), int(days[0][:4])), int(days[-1][:4]) + 1)]
    if kind.days == "weekday":
        return [f"{d:%Y-%m-%d}" for d in J.weekdays(max(kind.since, days[0]), days[-1])]
    t = pd.Series(days)
    if kind.days != "traded":                                                     # 週（月）ごとの、最後の取引日。データの最後の週（月）は、まだ途中かもしれず、使わないので取らない
        t = t.groupby(pd.PeriodIndex(days, freq="W" if kind.days == "week" else "M")).max().iloc[:-1]
        if kind.days == "half":
            t = t[t.index.month.isin([6, 12])]
    return [d for d in t if d >= kind.since]


def params(kind: Kind, day: str, last: str) -> dict:
    """頼むときの引数。1 年ごとのものは、前後に 1 か月ずつ重ねる（公表の日で切るか、週の日付で切るかが分からないため。同じ行は、読むときに 1 つにする）。"""
    if kind.days == "year":
        return {"from": max(kind.since, f"{int(day) - 1}-12-01"), "to": min(last, f"{int(day) + 1}-01-31")}
    return {kind.ask: day}


def _work(main: Path, now: pd.Timestamp) -> tuple[str, str, dict[str, list[str]]]:
    """プラン・データの最後の日・種類ごとの頼む日（無料のプランなら、取れる種類の、取れる期間だけ）。"""
    plan, days = S.only_plan(J.load_state(Path(main))), traded(main)
    out = {name: asked(k, days) for name, k in KINDS.items() if plan != "free" or k.free}
    if plan == "free":
        lo, hi = J.free_window(now)
        out = {name: [d for d in v if f"{lo + pd.Timedelta(days=1):%Y-%m-%d}" <= d <= f"{hi:%Y-%m-%d}"] for name, v in out.items()}
    return plan, days[-1], out


def _soon(e: dict | None, day: str) -> bool:
    """頼んだのが早すぎて、行がまだ無かっただけかもしれない日。1 週間たった後にもう一度頼んで、それでも無ければ、行の無い日とみなす。"""
    return bool(e) and not e.get("rows") and "message" not in e and pd.Timestamp(e["at"]) < pd.Timestamp(day) + pd.Timedelta(days=J.EMPTY_RECHECK_DAYS)


def left(main: Path, root: Path, now: pd.Timestamp) -> dict[str, tuple[int, list[str]]]:
    """種類ごとの、頼む日の数と、まだ取っていない日。"""
    plan, last, work = _work(main, now)
    items = J.load_state(Path(root))["items"]

    def done(name: str, day: str) -> bool:                                        # 期間で頼んだものは、データの終わりが延びたら、もう一度
        e = items.get(name, {}).get(day)
        return not _soon(e, day) and J.item_done(e, root, name, day, plan, now) and e.get("to") == params(KINDS[name], day, last).get("to")
    return {name: (len(days), [d for d in days if not done(name, d)]) for name, days in work.items()}


def gaps(main: Path, now: pd.Timestamp | None = None) -> dict[str, str]:
    """取り始めた種類 → 足りない分のことば（全部そろっていれば ""）。まだ 1 日も取っていない種類は、入れない（つながない）。"""
    return {name: f"{_title(name)}の、まだ取っていない日が {len(days):,} ある" if days else ""
            for name, (many, days) in left(main, beside(main), _now(now)).items() if len(days) < many}


def status_lines(main: Path, root: Path, now: pd.Timestamp | None = None, more: Iterable[str] = ()) -> list[str]:
    """取った分の様子（数だけ。つながない）。more ＝ 一緒に出す行（投資信託の日足の様子）。"""
    now = _now(now)
    (plan, _, work), items = _work(main, now), J.load_state(Path(root))["items"]
    show = lambda days, name: "、".join(f"{d}（{items[name][d]['message']}）" for d in days[:3]) + (f" ほか {len(days) - 3}" if len(days) > 3 else "")
    L, hours, rest, soon = [f"別に取るデータ（{root}。コミットしない。プラン {plan}）"], 0.0, 0, []
    for name, (many, days) in left(main, root, now).items():
        got = [items[name][d] for d in sorted(set(work[name]) - set(days))]
        rows = [e["rows"] for e in got if e["rows"]]
        L.append(f"- {_title(name)}: 頼む日 {many:,}・行のあった日 {len(rows):,}（残した行 {sum(rows):,}）・行の無かった日 {len(got) - len(rows):,}・残り {len(days):,}")
        bad = [d for d in days if "message" in items.get(name, {}).get(d, {})]
        L += [f"  - ⚠ 取れなかった日 {len(bad):,}: {show(bad, name)}"] if bad else []
        new = [d for d in days if _soon(items.get(name, {}).get(d), d)]
        L += [f"  - 新しい日で、行がまだ無い日 {len(new):,}（{new[0]}〜{new[-1]}）"] if new else []
        soon += new
        rest, hours = rest + len(days), hours + len(days) * J.call_interval(J.PLAN_INTERVAL[plan], KINDS[name].path) / 3600
    L += more
    if rest and rest == len(soon) and not any("⚠" in x for x in more):
        until = max(pd.Timestamp(d) for d in soon) + pd.Timedelta(days=J.EMPTY_RECHECK_DAYS)
        return [*L, f"残りは、新しい日で、行がまだ無い日だけ（{rest:,} 日）。{until:%Y-%m-%d} から後に、同じコマンドをもう一度で済む（それまで待つ）"]
    if rest:
        return [*L, f"⚠ まだ取っていない分がある: 残り {rest:,} 日（少なくとも {hours:.1f} 時間。同じコマンドで続きから）"]
    return [*L, "⚠ まだ取っていない分がある（上の ⚠ の行）。時間をおいて、同じコマンドで続きから" if any("⚠" in x for x in more) else "⚠ は無い。頼む日は、全部取れている"]


def _now(now) -> pd.Timestamp:
    return pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="Asia/Tokyo").tz_localize(None)


# --------------------------------------------------------------------------- 1 回の呼び出し
def _keys(kind: Kind, rows: list[dict]) -> tuple[list[str], list[str]]:
    """応答の、項目の名前と、入れ子の中の名前。"""
    top = list(dict.fromkeys(k for r in rows for k in r))
    if kind.inside is None:
        return top, []
    parts = [x for r in rows for x in (r.get(kind.inside[0]) if isinstance(r.get(kind.inside[0]), list) else [r.get(kind.inside[0])]) if isinstance(x, dict)]
    return top, list(dict.fromkeys(k for x in parts for k in x))


def _need(kind: Kind, rows: list[dict]) -> None:
    top, inner = _keys(kind, rows)
    miss = [n for n in kind.need if n not in top]
    if not miss and kind.inside and inner:
        miss = [f"{kind.inside[0]} の中の {n}" for n in kind.inside[1] if n not in inner]
    if miss:
        raise Renamed(f"無い項目: {'・'.join(miss)}（ある項目: {'・'.join(top)}" + (f"／{kind.inside[0]} の中: {'・'.join(inner)}" if inner and kind.inside[1] else "") + "）")


def _take(client: J.Client, root: Path, state: dict, name: str, day: str, plan: str, last: str, now: pd.Timestamp) -> tuple[dict, list[dict]]:
    """1 日分を取って、使う分だけを置き、取得の記録（保存は、呼ぶ側）に書く。返り値: 記録と、応答の行。項目の名前が違えば Renamed（何も残さない）。"""
    kind, ask = KINDS[name], params(KINDS[name], day, last)
    r = client.get(kind.path, ask, max_pages=J.FETCH_MAX_PAGES)
    entry = {"status": r.status, "rows": 0, "got": len(r.rows), "pages": r.pages, "plan": plan, "at": f"{now:%Y-%m-%d %H:%M}"}
    entry |= {"to": ask["to"]} if "to" in ask else {}
    J.day_file(root, name, day).unlink(missing_ok=True)                           # 前のプランで取ったものを残さない
    if r.ok and not r.message:
        if r.rows:
            _need(kind, r.rows)
        kept = kind.keep(r.rows)
        if kept:
            J._write_day(root, name, day, kept)
        entry["rows"] = len(kept)
    elif r.rows or r.status != 210:                                               # 断り・ページの途中で切れた（210 は「データなし」）
        entry |= {"status": -1 if r.rows else r.status, "message": f"{r.status}: {r.message or J.STATUS.get(r.status, '不明')}"[:200]}
    state["items"].setdefault(name, {})[day] = entry
    return entry, r.rows


# --------------------------------------------------------------------------- 取得
def fetch(client: J.Client, main: Path, root: Path, now: pd.Timestamp | None = None, max_calls: int | None = None, log: Log = print) -> dict:
    """まだ取っていない分を、種類ごとに取る（続きから）。返り値: 種類ごとの数と飛ばした理由（kinds）・止めた理由（stopped）・呼び出しの数（calls）。"""
    now = _now(now)
    plan, last, _ = _work(main, now)
    state = J.load_state(root)
    out: dict = {"kinds": {}, "stopped": None}
    refused, since = 0, 0
    try:
        for name, (many, days) in left(main, root, now).items():
            got = out["kinds"][name] = {"saved": 0, "empty": 0, "failed": 0, "rows": 0, "why": None}
            log(f"{_title(name)}: これから取る {len(days):,}（全部で {many:,}）" + (f"・{days[0]}〜{days[-1]}" if days else ""))
            bad = 0
            for i, day in enumerate(days):
                if max_calls is not None and client.calls >= max_calls:
                    out["stopped"] = f"呼び出しの上限（{max_calls} 回）まで取った。同じコマンドで続きから取れる"
                    return out
                try:
                    entry, _ = _take(client, root, state, name, day, plan, last, now)
                except Renamed as e:
                    got["why"] = f"項目の名前が見込みと違う。{e}"
                    log(f"  ⚠ {got['why']}。この種類は飛ばす")
                    break
                since += 1
                if since >= 25:
                    J.save_state(root, state)
                    since = 0
                if "message" in entry:
                    got["failed"] += 1
                    bad, refused = bad + 1, refused + 1
                    log(f"  {day}: 取れなかった（{entry['message']}）")
                    if refused >= MAX_KINDS * J.MAX_REFUSALS:
                        out["stopped"] = f"続けて {refused} 回断られたので、全部止めた（最後は {entry['message']}）。キーとプランを確かめる"
                        return out
                    if bad >= J.MAX_REFUSALS:
                        got["why"] = f"続けて {bad} 回断られた（最後は {entry['message']}）"
                        log(f"  ⚠ {got['why']}。この種類は飛ばす")
                        break
                    continue
                bad = refused = 0
                got["saved" if entry["rows"] else "empty"] += 1
                got["rows"] += entry["rows"]
                if (i + 1) % 200 == 0:
                    log(f"  {day} まで（{i + 1:,}/{len(days):,}）")
    except J.Stop as e:
        out["stopped"] = str(e)
    except OSError as e:
        out["stopped"] = f"途中で止まった（{type(e).__name__}。回線かファイルの書き込みの誤り）。同じコマンドで続きから取れる"
    finally:
        out["calls"] = client.calls
        J.save_state(root, state)
    return out


# --------------------------------------------------------------------------- はじめの確かめ（見本）
def _samples(kind: Kind, days: list[str]) -> list[list[str]]:
    """見本に取る日: 古いほうと新しいほう（それぞれ、行が無かったときに見る、となりの日も）。記録の多い日の決まっているものは、その日か、その前の日。"""
    ends = [0, len(days) - 1]
    if kind.busy:
        at = [int(pd.Series(days).searchsorted(f"{y}-{kind.busy}", side="right")) - 1 for y in range(int(days[0][:4]), int(days[-1][:4]) + 1)
              if days[0] <= f"{y}-{kind.busy}" <= days[-1]]
        ends = [at[0], at[-1]] if at else ends
    old = [days[i] for i in range(ends[0], min(ends[0] + TRY, len(days)))]
    new = [days[i] for i in range(ends[1], max(ends[1] - TRY, -1), -1)]
    return [old, [d for d in new if d not in old]] if ends[0] != ends[1] else [new]


def _forms(rows: list[dict], name: str) -> str:
    """その項目の、書き方の種類と数（番号や日付の数字は 0 にそろえる）。"""
    text = [str(r.get(name)) for r in rows]
    if name in ("DocTitle", "SchDate", "FYE"):
        text = [re.sub(r"\d+", lambda m: "0" * len(m.group()) if name != "DocTitle" else "0", x) for x in text]
    many = Counter(text).most_common()
    return "・".join(f"{k or '（空）'} {n:,}" for k, n in many[:12]) + (f"・ほか {len(many) - 12} 種類" if len(many) > 12 else "")


def sample(client: J.Client, main: Path, root: Path, now: pd.Timestamp | None = None, log: Log = print) -> list[str]:
    """種類ごとに、古い日と新しい日を 1 日ずつ取って、行の数・項目の名前・書き方の種類だけを出す（値は出さない）。取った分は残る。"""
    now = _now(now)
    plan, last, work = _work(main, now)
    state, L, bad = J.load_state(root), [], []
    try:
        for name, days in work.items():
            kind, rows, seen, why = KINDS[name], [], [], None
            for tries in _samples(kind, days) if days else []:
                for day in tries:
                    log(f"  {kind.label} {day}")
                    try:
                        entry, got = _take(client, root, state, name, day, plan, last, now)
                    except Renamed as e:
                        why = f"項目の名前が見込みと違う。{e}"
                        break
                    if "message" in entry:
                        why = f"{day}: 取れなかった（{entry['message']}）"
                        break
                    if got:
                        rows += got
                        seen.append(f"{day} に {len(got):,} 行（残した {entry['rows']:,} 行）")
                        break
                if why:
                    break
            if days and not rows and not why:
                why = "見た日に、行が無かった"
            L.append(f"- {_title(name)}・`{kind.path}`・頼む日 {len(days):,}: " + ("・".join(seen) or ("–" if days else "頼む日が無い")))
            if rows:
                top, inner = _keys(kind, rows)
                L.append(f"  - 項目の名前: {'・'.join(top)}")
                if inner and kind.inside[1]:
                    L.append(f"  - {kind.inside[0]} の中の名前: {'・'.join(inner)}")
                L += [f"  - {x} の書き方: {_forms(rows, x)}" for x in kind.shown]
                if name == "details":
                    many = Counter(k for r in rows if kind_of(r.get("DocType")) == ANNUAL for k in r.get("FS") or {} if ACCOUNT.search(k))
                    L.append(f"  - 本決算の書類にあった、使うかもしれない科目の名前（かっこは、その科目のある書類の数）: {'・'.join(f'{k}（{n:,}）' for k, n in many.most_common())}")
            if why:
                bad.append(name)
                L.append(f"  - ⚠ {why}" + (f"。当たる番号: {'・'.join(map(str, kind.numbers))}" if kind.numbers else ""))
    finally:
        J.save_state(root, state)
    L.append(f"⚠ 確かめ: 読めなかった種類がある（{'・'.join(KINDS[n].label for n in bad)}）。続きは取らずに、この行を全部、指令役に見せる" if bad
             else "確かめ: どの種類も読めた。続きを取ってよい（./cfd jquants added --fetch）")
    return L


# --------------------------------------------------------------------------- 読み込み
def parts(name: str, root: Path, plan: str) -> Iterator[pd.DataFrame]:
    """取った分を、頼んだ日ごとに 1 つずつ（文字のまま。列は、残した項目だけ）。大きい表を、いちどに持たないため。"""
    root = Path(root)
    return (J.read_day(root, name, d) for d in S.plan_days(J.load_state(root), name, plan))


def load(name: str, root: Path, plan: str) -> pd.DataFrame:
    """取った分の全部。"""
    got = list(parts(name, root, plan))
    return pd.concat(got, ignore_index=True) if got else pd.DataFrame()
