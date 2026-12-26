"""足す検証の、1 回だけの計算と、その印（docs/jquants_added.md 5〜7 章）。

計算してよいのは、①登録済みの 6 つの計算が済み（印 RECHECK_DONE.json） ②指令役が、点検を見て、下の GO に、日付と番号を並べて書いた後だけ。
番号ごとに 1 回だけ。済んだ番号は、印 ADDED_DONE.json に 1 つずつ書く（消さない・動かし直さない）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .. import jquants as J
from .. import recheck as R
from .. import survivorship as S
from . import bundle as U
from . import checks as K
from . import judge as Q
from . import learn
from . import measure as X
from . import ready as A
from . import report as P
from .found import Found
from .funds import Switch
from .picks import Plan
from .ready import Ready

MARKER = "ADDED_DONE.json"                  # 1 回だけの印（取ったデータの置き場所の中。番号ごと。データを消すときも、残す）
RESULT: dict[int, str] = {}                 # 計算した後に、番号ごとに「日付 判定」を書く（ここにある番号は、印が無くても計算しない）
Log = Callable[[str], None]


@dataclass(frozen=True)
class Go:
    """指令役の合図（11 章にも、同じ日付と番号を書く）。Mac では書き換えない。"""

    date: str                               # 「計算してよい」と書いた日（YYYY-MM-DD）
    numbers: tuple[int, ...]                # 計算してよい番号
    before: int                             # 計算の前の、試した数（docs/review.md の数）
    seen: dict[str, tuple[int, ...]] = field(default_factory=dict)   # 指令役が見て「進めてよい」とした ⚠: 「⚠ 」の後ろから「 → 止める番号」の前までを、そのまま全部（年や数の並びの前や途中で切らない）→ 進めてよい番号
    last: bool = False                      # これで全部終わるか（「偶然でもいくつ通るか」の表を出す。40 を計算できるのは、この回だけ）
    without: tuple[int, ...] = ()           # 計算できないと決めた番号（理由は 11 章。last のときは、残りの番号を全部、numbers かここに書く）


GO: Go | None = None                        # None ＝ まだ（動かしても止まる）


# --------------------------------------------------------------------------- 印と、止め
def marks(root: Path) -> dict[int, dict]:
    """済んだ番号の印。読めなければ J.Stop（済んだ番号が分からないまま、動かさない）。"""
    f = Path(root) / MARKER
    if not f.exists():
        return {}
    try:
        return {int(k): v for k, v in json.loads(f.read_text(encoding="utf-8")).items()}
    except (ValueError, AttributeError):
        raise J.Stop(f"済んだ番号の印 {f} を読めない（こわれている）。どの番号が済んだか分からないので、計算しない。消さずに、指令役へ") from None


def left(root: Path) -> list[int]:
    """合図のある番号のうち、まだ計算していないもの。"""
    return sorted(set(GO.numbers) - set(marks(root)) - set(RESULT)) if GO else []


def unseen(found: Found, n: int) -> list[str]:
    """番号 n の当たった止める線のうち、指令役が、まだ「進めてよい」としていないもの。"""
    same = lambda why, word: word and why.startswith(word) and not re.match(r"\s*(?:[:・.\d]|（\d)", why[len(word):])   # 後ろに年や数が続く（見た後に増えた・短く切って書いた）ものは、まだ見ていない ⚠
    return [why for why in found.of(n) if not any(same(why, word) and n in those for word, those in GO.seen.items())]


def _six(root: Path) -> int:
    """登録済みの 6 つの計算が、使った通し番号の終わり。"""
    try:
        x = json.loads((root / R.MARKER).read_text(encoding="utf-8"))
        return (x.get("before") or 0) + len(x.get("done") or ())
    except (ValueError, AttributeError, TypeError):
        raise J.Stop(f"登録済みの 6 つの印 {root / R.MARKER} を読めない（こわれている）。通し番号を決められないので、計算しない。消さずに、指令役へ") from None


def refuse(root: Path) -> str | None:
    """計算してはいけない理由（無ければ None）。"""
    root = Path(root)
    if not (root / R.MARKER).exists():
        return f"登録済みの 6 つの計算が、まだ済んでいない（印 {root / R.MARKER} が無い）。足す検証は、その後（docs/jquants_added.md 6 章の 7）"
    if GO is None:
        return ("指令役の「計算してよい」が、まだ道具に書かれていない（docs/jquants_added.md 6 章の 5。Mac では書かない・待つ）。"
                "今できるのは点検だけ: ./cfd jquants added --check")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(GO.date)):
        return f"指令役の合図の日付が、YYYY-MM-DD の形でない（{GO.date}）"
    wrong = sorted(set(GO.numbers) - set(K.PLANS) - {U.NUMBER})
    if wrong:
        return f"合図に、この道具では計算できない番号がある: {'・'.join(map(str, wrong))}"
    if len(set(GO.numbers)) < len(GO.numbers):
        return "合図に、同じ番号が 2 回ある"
    if U.NUMBER in GO.numbers and not GO.last:
        return f"{U.NUMBER} は、いちばん最後（合図の last の回）にだけ計算する"
    both = sorted(set(GO.numbers) & set(GO.without))
    if both:
        return f"計算する番号と、計算できないと決めた番号の、両方に書いてある: {'・'.join(map(str, both))}"
    try:
        done, six = marks(root), _six(root)
    except J.Stop as e:
        return str(e)
    rest = sorted(set(Q.NAMES) - set(done) - set(RESULT) - set(GO.numbers) - set(GO.without)) if GO.last else []
    if rest:                                                                      # 40 も、まとめも、やり直せないので、書き忘れのまま進めない
        return f"合図は「これで全部」なのに、どうするかの書いていない番号がある: {'・'.join(map(str, rest))}（計算できないと決めたなら、without に書く）"
    if not left(root):
        return (f"合図のある番号は、どれも、もう 1 回計算した（印 {root / MARKER}・道具の RESULT）。動かし直さない。"
                "結果は、docs/jquants_added.md と、印に書いてある報告を見る")
    gone = sorted(set(RESULT) - set(done))
    if gone:                                                                      # 通し番号・束ねる 40・まとめが、済んだ番号を抜いたまま作られないように
        return f"道具には結果があるのに、印に無い番号がある: {'・'.join(map(str, gone))}（印 {root / MARKER} が消えたか、古い）。印を元に戻してから。指令役へ"
    used = max(six, *(v["trial"] for v in done.values() if v.get("trial")), 0)
    if used > GO.before:
        return f"合図にある、計算の前の試した数（{GO.before}）が、もう使った通し番号（{used}）より小さい。指令役が、数を直してから"
    if not done and GO.before + len(Q.NAMES) > Q.LAST:                            # 計算されない検証があって、番号が若くなっても、線は下げない（1.8）
        return (f"この合図だと、足す検証の最後の番号が {GO.before + len(Q.NAMES)} になり、参考の線を引いた数（{Q.LAST}）を超える。"
                "指令役が、線（cfdbot/added/judge.py の LAST）を上げて、docs/jquants_added.md 11 章に書いてから")
    lost = [v["file"] for n, v in done.items() if v.get("file") and (GO.last or (n == 38 and 39 in left(root))) and not Path(v["file"]).exists()]
    if lost:                                                                      # まとめ・39 と 38 の比べに要る。計算の後で気づくと、やり直せないので、先に見る
        return f"前の回に計算した、月ごとの数字のファイルが無い（{'・'.join(lost)}）。元の場所に戻してから"
    return None


def gate(root: Path, trading_days: set[str] | None) -> None:
    """計算の前の、すぐ確かめられる止め。通らなければ J.Stop。点検の ⚠ は、この後で、番号ごとに見る。"""
    why = refuse(root)
    if why:
        raise J.Stop(why)
    if trading_days is None:
        raise J.Stop("--trading-days <別の出所の営業日の表> が要る（./cfd jquants days が作る data/jquants_days.csv）")
    state = J.load_state(Path(root))
    if S.only_plan(state) != R.PREMIUM:
        raise J.Stop(f"取ったデータが Premium のひとそろいではない（プラン {S.only_plan(state)}）。計算は、Premium で取ったひとそろいだけ")
    bad = record(root, trading_days)
    if bad:
        raise J.Stop("取得の記録に ⚠ がある（./cfd jquants status で見る。1 行でも残っていれば、計算しない）: " + " ／ ".join(bad))


def record(root: Path, trading_days: set[str] | None) -> list[str]:
    """取得の記録の、⚠ の行（最後のまとめの行は除く）。"""
    return [x.strip(" -") for x in J.status_lines(J.fetch_status(Path(root), trading_days))[:-1] if "⚠" in x]


def saved(mark: dict) -> dict[str, np.ndarray]:
    """計算した番号の、月ごとの数字（months ＝ 月の番号・gross・turn・net・rand）。"""
    with np.load(mark["file"]) as f:
        return {k: f[k] for k in f.files}


def series(number: int, mark: dict) -> pd.Series:
    """計算した番号の、月ごとの d（コストの後。21 は、1 回を 1 つにまとめたもの）。"""
    x = saved(mark)
    return X.counted(number, pd.Series(x["net"], index=pd.PeriodIndex.from_ordinals(x["months"], freq="M")))


# --------------------------------------------------------------------------- 点検（何度でもよい）
def look(root: Path, trading_days: set[str] | None, log: Log | None = None) -> tuple[Ready, Found, dict[int, Plan | Switch]]:
    """取ったファイルから材料を作って、点検する。値動きの成績は、出さない。"""
    bad = record(root, trading_days)
    r = A.prepare(root, log=log)
    found, plans = K.check(r, log=log)
    found.record = bad
    found.lines.insert(0, f"- 取得の記録: {' ／ '.join(bad) if bad else '⚠ は無い'}" + ("" if trading_days else "（別の出所の営業日の表との突き合わせは、していない）"))
    return r, found, plans


def next_step(found: Found, root: Path, path: Path) -> str:
    """点検の最後の行: 次にしてよいこと（Mac の Claude が、この行だけで決められるように書く）。"""
    where, many = f"点検の行は、全部 {path} にも書いた", lambda x: "・".join(map(str, x))
    hit, why = [n for n in (*K.PLANS, U.NUMBER) if found.of(n)], refuse(root) or ("取得の記録に ⚠ がある" if found.record else None)
    try:
        over = GO is not None and set(GO.numbers) <= set(marks(root)) | set(RESULT)
    except J.Stop:
        over = False                                                              # 印がこわれている（why に、そう書いてある）
    if over:
        return f"計算は、もう済んでいる（合図のある番号: {many(GO.numbers)}）。動かし直さない。{where}"
    todo = [] if why else left(root)
    new, lost = [n for n in todo if unseen(found, n)], [n for n in todo if n in found.absent]
    ready = todo and not new and not lost
    head = [f"⚠ が {len(found.warns)} 行ある（当たった番号: {many(sorted(hit))}）"] * bool(found.warns)
    head += [f"取得の記録に{'も' * bool(head)} ⚠ が {len(found.record)} 行ある（1 行目）"] * bool(found.record)
    head = head or ["⚠ は無い"]
    if (found.warns or found.record) and not ready:
        head.append("直そうとしない。点検の行を全部、指令役に見せる")
    for label, those in (("合図のある番号のうち、指令役がまだ見ていない ⚠ のあるもの", new), ("合図のある番号のうち、使うデータがまだ無いもの", lost),
                         ("指令役が、もう見て「進めてよい」とした番号", [n for n in todo if n in hit and n not in new]),
                         ("⚠ に当たっているので、今回は計算しない番号", [n for n in sorted(hit) if n not in todo] if ready else [])):
        head += [f"{label}: {many(those)}"] * bool(those)
    if ready:
        return "。".join([*head, f"指令役の合図は入っている（番号: {many(todo)}）", "計算は ./cfd jquants added --trading-days data/jquants_days.csv（1 回だけ）", where])
    wait = "指令役が、点検の行を見て、合図を書くまで待つ" if GO is None or todo else f"理由: {why}"
    return "。".join([*head, f"まだ計算しない（{wait}）", where])


# --------------------------------------------------------------------------- まとめ（全部の計算が済んだ後だけ）
def joined(done: dict[int, dict]) -> bool:
    """JM-20 を、安さの仲間に入れるか（JM-1 との重なりが 50% を超えた。1.8・JM-40）。"""
    return (done.get(20, {}).get("joined") or 0) > 0.5


def summary(done: dict[int, dict]) -> dict:
    """偶然でもいくつ通るか・通った種類の数の読み方・まとめてくらべる物差し（1.8・1.9 の 3・7 章）。"""
    use = {n: series(n, v) for n, v in sorted(done.items()) if v["file"]}
    passed = [n for n in use if done[n]["verdict"] == Q.GOOD]
    market = done.get(34, {}).get("market_t")
    chance = Q.by_chance(Q.flips(use), passed, joined=joined(done), market_only=market is not None and market < Q.T_MIN)
    return {"numbers": list(use), "passed": passed, "chance": chance, "reading": Q.reading(chance["real_kinds"]), "best": Q.best_of(use)}


# --------------------------------------------------------------------------- 計算
def run(r: Ready, found: Found, plans: dict[int, Plan | Switch], out: Path = Path("output") / "jquants", made: str | None = None, log: Log | None = print) -> Path:
    """合図のある番号を、1 回だけ計算する。返り値は報告のファイル。found・plans ＝ 点検（checks.check）の答え。

    止める線に当たった番号は、その ⚠ が合図の seen に無ければ計算しない（印も付けない。理由は報告に書く）。印を置くのは、報告を書いた後。
    """
    why = refuse(r.root)
    if why:
        raise J.Stop(why)
    done, todo = marks(r.root), left(r.root)
    why = lambda n: [found.absent[n]] if n in found.absent else found.of(n) or ["点検で、組を作れなかった"]
    held = {n: why(n) for n in todo if unseen(found, n) or (n not in plans and n != U.NUMBER)}
    if 39 in todo and 39 not in held and 38 not in {*done, *GO.without} and (38 in held or 38 not in todo):
        held[39] = ["くらべる相手の JM-38 が、まだ計算できていない"]                      # 1 回だけなので、くらべられないまま計算しない（2 章の JM-39）
    waits = [n for n in held if n != U.NUMBER]
    if U.NUMBER in todo and waits:                                                # 40 は、後から足せないので、ほかの全部がかたづくまで待つ
        held[U.NUMBER] = [f"ほかの番号（{'・'.join(map(str, waits))}）が、まだ計算できていない"]
    use = {n: plans[n] for n in todo if n not in held and n != U.NUMBER}
    if len(held) == len(todo):
        raise J.Stop(f"合図のある番号（{'・'.join(map(str, todo))}）が、どれも、止める線に当たっている。計算しない: " + " ／ ".join(sorted({x for why in held.values() for x in why})))
    lost = sorted({A.FUND, *(p.ticker for p in use.values() if isinstance(p, Switch))} - set(r.funds))
    if lost:
        raise J.Stop(f"投資信託の日足が無い（{'・'.join(lost)}）。計算しない")
    if 39 in use:
        use[39] = learn.jm39(r.w, log)
    folder = Path(out) / (made or f"{pd.Timestamp.now(tz='Asia/Tokyo'):%Y%m%d-%H%M}")
    f, done = compute(GO, r, plans, use, found, held, done, folder, log=log)
    new = r.root / (MARKER + ".tmp")
    new.write_text(json.dumps({str(n): done[n] for n in sorted(done)}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    new.replace(r.root / MARKER)
    return f


def compute(go: Go, r: Ready, plans: dict[int, Plan | Switch], use: dict[int, Plan | Switch], found: Found, held: dict[int, list[str]], done: dict[int, dict],
            folder: Path, log: Log | None = None, least: int | None = None) -> tuple[Path, dict[int, dict]]:
    """use の番号と、合図にあれば束ねる 40 を計算して、月ごとの数字と報告を folder に書く。返り値は、報告のファイルと、済んだ番号の印（置くのは run）。

    plans ＝ 点検で作った全部の組・held ＝ 今回は計算しない番号と理由・done ＝ 前の回までの印。least は、通しの予行（drill.py）だけが渡す（measure.judged）。
    """
    whole = go.last and not held                                                  # 待っている番号があれば、まとめも、次の回に出す
    got = X.measure(r, use, r.funds, before={n: series(n, v) for n, v in done.items() if n == 38 and v["file"]}, log=log, least=least)
    made, trial, now = folder.name, go.before, {}
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "added.md"
    mark = lambda verdict: {"date": made, "go": go.date, "report": str(f), "verdict": verdict, "trial": None, "file": None}

    def keep(n: int, g: X.Got) -> None:
        """印の中身を作り、月ごとの数字を置く。月が足りない番号は、試した数に入れない・数字も残さない。"""
        nonlocal trial
        now[n] = mark(g.judged["verdict"])
        if g.judged["verdict"] == Q.SHORT:
            return
        trial += 1
        x, file = g.result, folder / f"added_{n}.npz"
        refs = {f"ref_{key}": g.lines[label].to_numpy() for label, key in X.KEYS.items() if g.lines.get(label) is not None}
        np.savez_compressed(file, months=x.months.asi8, gross=x.gross, turn=x.turn, net=g.net.to_numpy(), rand=x.rand, **refs)
        now[n] |= {"trial": trial, "file": str(file), "verdict_ref": g.judged["verdict_ref"]}
        if n == 20:
            now[n]["joined"] = K.joins(plans)
        if n == 34 and g.more:
            now[n]["market_t"] = g.more[X.MARKET]["t"]
    for n, g in got.items():
        keep(n, g)
    if U.NUMBER in set(go.numbers) - set(done) - set(held):
        every = done | now
        one = U.make({n: saved(v) for n, v in every.items() if v["file"]}, joined=joined(every), least=least)
        if one is None:
            now[U.NUMBER], held[U.NUMBER] = mark("作らない（残ったまとまりが 2 つに満たない）"), ["残ったまとまりが 2 つに満たないので、作らない"]
        else:
            got[U.NUMBER] = one
            keep(U.NUMBER, one)
    before, done = done, done | now
    f.write_text(P.report(go, got, now, held, found, r, made, before, summary(done) if whole else None), encoding="utf-8")
    return f, done
