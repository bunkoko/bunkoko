"""統計の流れ（段2・設計 §6.4。LLM を使わず、コードだけで選ぶ。R2-4〜R2-9・R2-34）。

悩みのテーマから、SSD の系列（stat_series・stat_points）と stats.csv の行（stats）を集め、
今の値（系列の 1 点か stats.csv の行）と、昔と比べる組（系列の同じ区切りの 2 点）を選ぶ。
数の無い要約（brief。物語の検索と選び役に渡す）と、昔と比べられない今の値に添える区切りの
一文の材料（R2-34）も作る。記号の答えは keys.resolve_key（企画・台本・差し込みで同じ答え）。

- 数字の個数＝今の値の数＋組の数×2。既定は組 2・今の値 3（7 個）。最大（組 3・今の値 4）は
  片方が足りずに 7 個に届かないときだけ。組 1 つ以上・今の値 2 つ以上・5 個以上が要る
  （2026-11-29 オーナー：案C）。足りなければ StorylineError（企画は次の悩みへ）
- 「6 年以内」＝最新の年 ≥ 企画の年 − 6。昔の点は最新の点の 5 年以上前（R2-5）
- 調査ごとの上限（組 1・今の値 2）は norm_survey の名前で、2 つの台帳をまたいで数える（R2-6）
- brief に値・期（年・年度）を入れない（R2-9）
- 単位が「指数」で始まる系列は今の値に選ばない（値そのものが基準年との比べで、基準年が区切りの
  手前だと区切りをまたぐ比べになる。昔と比べる組には使える。
  2026-12-14 Claude の判断。Mac の報告 E20261214-02）
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from koten.db import checked
from koten.embed.encoder import Encoder
from koten.script.placeholders import is_ratio, strip_tail_notes
from koten.stats.keys import resolve_key, series_from_ssd, ssd_points
from koten.stats.series import (
    DERIVED,
    Point,
    Series,
    derived_inputs,
    norm_unit,
    period_label,
    segments,
    spoken_year_notes,
    to_decimal,
    value_num,
)
from koten.worries.master import keyword_block

# 「十人」「百人」「千人」の単位の系列は、そのまま読むと「◯十人」になるので単独では選ばない
# （割合の系列の分子・分母としては使う。2026-12-04 Claude の判断）
_TENS_UNIT = re.compile(r"[十百千].")
WINDOW_YEARS = 6  # 最新の数のある年 ≥ 企画の年 − 6（R2-5）
PAST_GAP_YEARS = 5  # 昔と比べる点は最新の点の 5 年以上前
PAIRS = (1, 2, 3)  # 昔と比べる組の数：最低・既定・最大
NOW = (2, 3, 4)  # 今の値の数：最低・既定・最大
NUMBERS = (5, 7)  # 数字の個数（今の値＋組×2）：最低・既定
PAIR_PER_SURVEY = 1
NOW_PER_SURVEY = 2
BRIEF_MAX = 500  # R2-9
LABEL_MAX = 80
NO_SAY = "調べ方が変わった"  # 区切りに言い方（say）が無いときの言い方（R2-34）
RECENT = "最近の5回で使った（後ろに回した）"
# 昔と比べる組で、始めの値の 5% 未満しか動いていなければ「動きが小さい」として後ろに回す
# （ほぼ横ばいの数を「上がった」と読まないため。2026-12-06 オーナー「はい」）
SMALL_MOVE = Decimal("0.05")
SMALL = "動きが小さい（始めの値の5%未満。後ろに回した）"
_FOUR_DIGITS = re.compile(r"[0-9０-９]{4}")
_PART_OF = "のうち、"


class StorylineError(ValueError):
    """統計が足りない（その悩みでは回を作らない）。企画（_plan_s）が PlanError にする。"""


@dataclass(frozen=True)
class Item:
    """選んだ統計の 1 つ。kind は "now"（今の値）・"past"（昔と比べる組）。

    label は short_label、years は期（組は「2018年→2025年」）、move は組の動きの言葉（今の値は
    ""）、survey は norm_survey。break_year・break_say は昔と比べられない今の値の区切りの一文の
    材料（R2-34。添えないときは ""）。"""

    key: str
    kind: str
    source_id: str
    label: str
    years: str
    move: str
    survey: str
    reason: str
    break_year: str = ""
    break_say: str = ""


@dataclass
class Storyline:
    themes: list[str]
    brief: str
    items: list[Item]  # 今の値（選んだ順）のあとに昔と比べる組（選んだ順）。章の順
    stats: dict[str, dict]  # 記号 → resolve_key の答え

    def now_keys(self) -> list[str]:
        return [i.key for i in self.items if i.kind == "now"]

    def past_keys(self) -> list[str]:
        return [i.key for i in self.items if i.kind == "past"]

    def numbers(self) -> int:
        """数字の個数：今の値の数＋組の数×2（組は 2 つの年の数字）。"""
        return len(self.now_keys()) + 2 * len(self.past_keys())

    def _breaks(self) -> list[tuple[list[str], str]]:
        """区切りの一文と、その文の今の値の記号（R2-34）。同じ調査・同じ break_year・同じ
        break_say の今の値は 1 文。2 つ以上なら「この{n}つの数は」で、どれも割合（単位が % か
        ポイントか、label の終わりが「割合」「率」）なら「この{n}つの割合は」。"""
        groups: dict[tuple[str, str, str], list[str]] = {}
        for i in self.items:
            if i.kind == "now" and i.break_year:
                groups.setdefault((i.survey, i.break_year, i.break_say), []).append(i.key)
        out = []
        for (_, year, say), keys in groups.items():
            what = "この数"
            if len(keys) > 1:
                ratio = all(_is_ratio(self.stats[k]) for k in keys)
                what = f"この{len(keys)}つの{'割合' if ratio else '数'}"
            out.append((keys, f"{what}は、{year}の調査で{say}ので、それより前の年とは比べない"))
        return out

    def break_sentences(self) -> list[str]:
        return [text for _, text in self._breaks()]

    def as_json(self) -> dict[str, Any]:
        """企画の JSON に入れる形。numbers は dry-run の見出しの数（R2-41）、breaks は段3 が文を
        今の値のあとに置くため。"""
        return {
            "themes": list(self.themes),
            "brief": self.brief,
            "numbers": self.numbers(),
            "items": [asdict(i) for i in self.items],
            "breaks": [{"keys": keys, "text": text} for keys, text in self._breaks()],
        }


def _is_ratio(d: dict[str, Any]) -> bool:
    """記号の答えが割合の数か（比べる文の動きの言葉と同じ決まり：placeholders.is_ratio）。"""
    return is_ratio(str(d.get("label") or ""), str(d.get("unit") or ""))


def norm_survey(text: str) -> str:
    """調査の名前の比べ用（R2-6）：NFKC → 終わりの（…）・(…) を外す → 空白を除く。"""
    return re.sub(r"\s+", "", strip_tail_notes(unicodedata.normalize("NFKC", text or "")))


def short_label(label: str) -> str:
    """要約と項目の label（R2-9）：最後の「のうち、」より後ろ。最初の「、」までの頭の句に 4 桁の
    数（年など）があれば、その句を「、」ごと外す。そのあと LABEL_MAX 字で切る。"""
    text = label.rsplit(_PART_OF, 1)[-1].strip()
    head, sep, rest = text.partition("、")
    if sep and _FOUR_DIGITS.search(head):
        text = rest.strip()
    return text[:LABEL_MAX]


def make_brief(items: list[Item]) -> str:
    """数の無い要約：今の値ごとに「今の値：{label}」、組ごとに「昔と比べる：{label}は{move}」を
    改行でつなぐ。BRIEF_MAX 字を超える行から後ろは入れない。"""
    lines: list[str] = []
    for i in items:
        line = f"今の値：{i.label}" if i.kind == "now" else f"昔と比べる：{i.label}は{i.move}"
        if len("\n".join([*lines, line])) > BRIEF_MAX:
            break
        lines.append(line)
    return "\n".join(lines)


def break_of(s: Series, points: list[Point], period: str) -> tuple[str, str]:
    """今の値（period の点）に添える区切りの一文の材料 (break_year, break_say)（R2-34）。
    添えないときは ("", "")。

    その点の区切り（segments）の中に、その点より PAST_GAP_YEARS 年以上前の数のある点があれば
    （昔と比べられる）添えない。無ければ、区切りの最初の点の年を y0、その前の点の年を y−（無ければ
    下の端なし）として、y− < before ≤ y0 の breaks（2 つあれば新しいほう）の before の期と、その
    say（無ければ NO_SAY）。区切りが見出しの変化（R32）だけで始まるなら、当たる breaks が無いので
    添えない（言える区切りが台帳に無い）。"""
    seg = segments(s, points)
    if period not in seg:
        return "", ""
    ordered = sorted(points, key=lambda p: p.period)
    same = [p for p in ordered if seg[p.period] == seg[period]]
    if any(
        value_num(p) is not None and int(p.period) <= int(period) - PAST_GAP_YEARS for p in same
    ):
        return "", ""
    y0 = same[0].period
    earlier = [p.period for p in ordered if p.period < y0]
    low = earlier[-1] if earlier else ""
    hits = [b for b in s.breaks if low < b.before <= y0]
    if not hits:
        return "", ""
    b = max(hits, key=lambda b: b.before)
    return period_label(b.before, s.period_kind), b.say or NO_SAY


# --- 選び方 ------------------------------------------------------------------------------


@dataclass
class _Cand:
    """候補（系列か stats.csv の行）。系列は今の値の記号と、組にできれば組の記号も持つ。"""

    source_id: str
    survey: str  # norm_survey
    rank: int  # テーマの順位（その行のテーマに当たる themes の最初の番号）
    theme: str
    # 系列は記号の答えの unchecked が空、stats.csv の行は checked_by がオーナーか任せた確かめ
    owner: bool
    recent: bool
    label: str  # short_label
    now_key: str  # 系列は f"{sid}@{P2}"、stats.csv の行は stat_id
    now_years: tuple[str, ...]
    pair_key: str = ""  # 組にできなければ ""
    pair_years: tuple[str, ...] = ()
    trend_ok: bool = False
    series: Series | None = None  # stats.csv の行は None
    points: tuple[Point, ...] = ()
    close: float = 0.0  # 悩みの文との近さ（同点を分けるだけ）
    small: bool = False  # 組の 2 点の動きが始めの値の 5% 未満（small_move）
    index: bool = False  # 単位が「指数」で始まる（今の値には選ばない）


@dataclass(frozen=True)
class _Pick:
    cand: _Cand
    kind: str  # "now"・"past"
    key: str
    years: tuple[str, ...]
    entry: dict[str, Any]  # resolve_key の答え


def small_move(value1: str, value2: str) -> bool:
    """value1 から value2 への動きが、始めの値（value1）の大きさの 5% 未満か（SMALL_MOVE）。
    始めが 0 なら、動いていないときだけ小さい。数として読めなければ小さいとは言わない。"""
    a, b = to_decimal(value1), to_decimal(value2)
    if a is None or b is None:
        return False
    if a == 0:
        return b == 0
    return abs(b - a) < SMALL_MOVE * abs(a)


def _owner_checked(d: dict[str, Any] | None) -> bool:
    """系列の記号の答えで、オーナーか任せた確かめが確かめたか：unchecked が空（割合の系列は割合・
    分子・分母のどの行も。設計 §6.10）。答えが無ければ確かめていない。"""
    return d is not None and d.get("unchecked") == []


def _blocked(blocked: dict[str, list[str]], *texts: str) -> bool:
    return any(keyword_block(t, blocked) for t in texts)


def _series_cands(
    conn: sqlite3.Connection,
    themes: list[str],
    *,
    floor: int,
    recent: set[str],
    blocked: dict[str, list[str]],
    skip_series: set[str],
) -> list[_Cand]:
    """系列の候補：themes と重なる・保留でない・古くない（stale）・skip_series に無い・割合の
    系列（derived）の分母でない（skip_series に無くても、単独では選ばない。設計 §6.10）・label と
    調査名が除外カテゴリに当たらない・単位が「十人」「百人」「千人」などでない・最新の数のある年が
    floor 以上・short_label に 4 桁の数が残らない。

    組の昔の点（P1）は、最新の点（P2）と同じ区切りで PAST_GAP_YEARS 年以上前の数のある点のうち、
    2 つの年に 1 つの年の注の無い組（文で言う注が無い。spoken_year_notes が空。設計 §6.11）になる
    いちばん古い点。from の注（ずっと続く変化）は避けない（文では言わず、画面に出す。2026-12-01
    オーナー）。どの組にも注があれば、いちばん古い点（注は比べる文に添える）。"""
    out = []
    rows = conn.execute("SELECT * FROM stat_series ORDER BY series_id").fetchall()
    denominators = {
        derived_inputs(series_from_ssd(r))[1] for r in rows if (r["source_kind"] or "") == DERIVED
    }
    for row in rows:
        sid = row["series_id"]
        mine = [t for t in json.loads(row["themes"] or "[]") if t in themes]
        if not mine or (row["status"] or "").strip() or row["stale"]:
            continue
        if sid in skip_series or sid in denominators:
            continue
        if _TENS_UNIT.match(norm_unit(row["unit"] or "")):  # 「◯十人」と読む数（割合の材料だけ）
            continue
        if _blocked(blocked, row["label"] or "", row["survey"] or ""):
            continue
        label = short_label(row["label"] or "")
        if _FOUR_DIGITS.search(label):
            continue
        points = ssd_points(conn, sid)
        nums = [p for p in points if value_num(p) is not None]
        if not nums:
            continue
        p2 = max(p.period for p in nums)
        if int(p2) < floor:
            continue
        s = series_from_ssd(row)
        seg = segments(s, points)
        olds = sorted(
            p.period
            for p in nums
            if seg[p.period] == seg[p2] and int(p.period) <= int(p2) - PAST_GAP_YEARS
        )
        p1 = next((y for y in olds if not spoken_year_notes(s, y, p2)), olds[0] if olds else "")
        rank = min(themes.index(t) for t in mine)
        by = {p.period: p.value for p in nums}
        # 確かめ（オーナーか任せた確かめ）は記号の答えの unchecked で見る（割合の系列は分子・分母
        # の行も。§6.10）
        d, _why = resolve_key(conn, f"{sid}@{p2}")
        out.append(
            _Cand(
                source_id=sid,
                survey=norm_survey(row["survey"] or ""),
                rank=rank,
                theme=themes[rank],
                owner=_owner_checked(d),
                recent=sid in recent,
                label=label,
                now_key=f"{sid}@{p2}",
                now_years=(p2,),
                pair_key=f"{sid}@{p1}~{p2}" if p1 else "",
                pair_years=(p1, p2) if p1 else (),
                trend_ok=bool(row["trend_ok"]),
                series=s,
                points=tuple(points),
                small=bool(p1) and small_move(by[p1], by[p2]),
                index=norm_unit(row["unit"] or "").startswith("指数"),
            )
        )
    return out


def _stat_cands(
    conn: sqlite3.Connection,
    themes: list[str],
    *,
    floor: int,
    recent: set[str],
    blocked: dict[str, list[str]],
) -> list[_Cand]:
    """stats.csv の行の候補：theme が themes にある・保留でない・label と調査名が除外カテゴリに
    当たらない・year が floor 以上・short_label に 4 桁の数が残らない。"""
    out = []
    for row in conn.execute("SELECT * FROM stats ORDER BY stat_id"):
        theme = (row["theme"] or "").strip()
        year = (row["year"] or "").strip()
        if theme not in themes or (row["status"] or "").strip():
            continue
        if _blocked(blocked, row["label"] or "", row["survey"] or ""):
            continue
        if not re.fullmatch(r"[0-9]{4}", year) or int(year) < floor:
            continue
        label = short_label(row["label"] or "")
        if _FOUR_DIGITS.search(label):
            continue
        out.append(
            _Cand(
                source_id=row["stat_id"],
                survey=norm_survey(row["survey"] or ""),
                rank=themes.index(theme),
                theme=theme,
                owner=checked(row),
                recent=row["stat_id"] in recent,
                label=label,
                now_key=row["stat_id"],
                now_years=(year,),
            )
        )
    return out


def _clash(cand: _Cand, years: tuple[str, ...], p: _Pick) -> bool:
    """stats.csv の行と系列の記号が、同じ調査・同じ年（同じ数を 2 度言わない。R2-6）。"""
    if (cand.series is None) == (p.cand.series is None):
        return False
    return cand.survey == p.cand.survey and bool(set(years) & set(p.years))


def _take(
    conn: sqlite3.Connection, picked: list[_Pick], order: list[_Cand], kind: str, upto: int
) -> None:
    """order の頭から、kind の数が upto になるまで足す。もう使った候補（同じ系列を今の値と組の
    両方に使わない）・調査ごとの上限を超える候補・stats.csv の行と系列で同じ数になる候補・記号を
    resolve_key で読めない候補は飛ばす。"""
    per = PAIR_PER_SURVEY if kind == "past" else NOW_PER_SURVEY
    for c in order:
        mine = [p for p in picked if p.kind == kind]
        if len(mine) >= upto:
            return
        if any(p.cand.source_id == c.source_id for p in picked):
            continue
        if sum(p.cand.survey == c.survey for p in mine) >= per:
            continue
        key, years = (c.pair_key, c.pair_years) if kind == "past" else (c.now_key, c.now_years)
        if any(_clash(c, years, p) for p in picked):
            continue
        d, _why = resolve_key(conn, key)
        if d is None:
            continue
        picked.append(_Pick(c, kind, key, years, d))


def _item(p: _Pick) -> Item:
    c, d = p.cand, p.entry
    # 系列は選んだ記号の答えの unchecked（割合は分子・分母も）、stats.csv の行は checked_by
    owner = _owner_checked(d) if c.series is not None else c.owner
    why = [f"テーマ「{c.theme}」", "確かめてある" if owner else "AI が確かめた"]
    if c.recent:
        why.append(RECENT)
    if p.kind == "past" and c.trend_ok:
        why.append("増え方を確かめてある")
    if p.kind == "past" and c.small:
        why.append(SMALL)
    brk = ("", "")
    if p.kind == "past":
        years, move = f"{d['period_label1']}→{d['period_label2']}", d["move"]
    elif c.series is not None:
        years, move = d["period_label"], ""
        brk = break_of(c.series, list(c.points), p.years[0])
    else:  # stats.csv の行（区切りの一文は付けない）
        years, move = (f"{d['year']}年" if d.get("year") else ""), ""
    return Item(
        key=p.key,
        kind=p.kind,
        source_id=c.source_id,
        label=c.label,
        years=years,
        move=move,
        survey=c.survey,
        reason="・".join(why),
        break_year=brk[0],
        break_say=brk[1],
    )


def choose(
    conn: sqlite3.Connection,
    worry_text: str,
    themes: list[str],
    *,
    encoder: Encoder,
    query_prefix: str,
    recent: set[str],
    blocked: dict[str, list[str]],
    skip_series: set[str],
    now: datetime,
) -> Storyline:
    """悩みの統計の流れを選ぶ（SSD だけを読む）。足りなければ StorylineError。

    並べ方は (テーマの順位, 最近, オーナーの確かめが無い, −近さ, ID)、組の候補は
    (テーマの順位, 増え方の確かめが無い, 最近, オーナーの確かめが無い, 割合に譲る分子,
    動きが小さい, −近さ, ID)。動きが小さい＝組の 2 点の動きが始めの値の 5% 未満（small_move。
    後ろに回すだけ。2026-12-06 オーナー）。
    最近＝ID が recent にある（後ろに回すだけ）。割合に譲る分子＝オーナーが確かめた割合の系列
    （組の候補）の分子。同じ表の割合と人数は同じ調査で組は 1 つなので、割合で比べる（2026-12-04
    オーナー。分子は今の値には選ばれうる）。
    近さは悩みの文と label の埋め込みの内積（1 回で埋め込む）。
    組を既定の数まで選び、組に使わなかった系列の最新の点、そのあと stats.csv の行を、今の値の既定の
    数まで選ぶ。数字が既定に届かなければ、今の値が既定より少ないときだけ組を最大まで、組が既定より
    少ないときだけ今の値を最大まで足す（R2-4）。
    単位が「指数」で始まる系列は今の値に選ばない（基準年との比べで、区切りをまたぎうる。組には使える。
    2026-12-14 Claude の判断）。"""
    themes = list(themes)
    floor = now.year - WINDOW_YEARS
    series = _series_cands(
        conn, themes, floor=floor, recent=recent, blocked=blocked, skip_series=skip_series
    )
    rows = _stat_cands(conn, themes, floor=floor, recent=recent, blocked=blocked)
    cands = series + rows
    if cands:
        vecs = encoder.encode([query_prefix + worry_text, *(query_prefix + c.label for c in cands)])
        for c, v in zip(cands, vecs[1:], strict=True):
            c.close = float(v @ vecs[0])

    def now_order(c: _Cand) -> tuple:
        return (c.rank, c.recent, not c.owner, -c.close, c.source_id)

    # オーナーが確かめた割合の系列（組の候補）の分子は、組ではその割合に譲る
    yields = {
        derived_inputs(c.series)[0]
        for c in series
        if c.series is not None and c.series.source_kind == DERIVED and c.pair_key and c.owner
    }

    def pair_order(c: _Cand) -> tuple:
        give = c.source_id in yields
        return (c.rank, not c.trend_ok, c.recent, not c.owner, give, c.small, -c.close, c.source_id)

    pairs = sorted((c for c in series if c.pair_key), key=pair_order)
    nows = sorted((c for c in series if not c.index), key=now_order) + sorted(rows, key=now_order)

    picked: list[_Pick] = []

    def count(kind: str) -> int:
        return sum(p.kind == kind for p in picked)

    def numbers() -> int:
        return count("now") + 2 * count("past")

    _take(conn, picked, pairs, "past", PAIRS[1])
    _take(conn, picked, nows, "now", NOW[1])
    if numbers() < NUMBERS[1] and count("now") < NOW[1]:
        _take(conn, picked, pairs, "past", PAIRS[2])
    if numbers() < NUMBERS[1] and count("past") < PAIRS[1]:
        _take(conn, picked, nows, "now", NOW[2])
    if count("past") < PAIRS[0] or count("now") < NOW[0] or numbers() < NUMBERS[0]:
        raise StorylineError(
            f"統計が足りない（数字 {numbers()} 個：昔と比べる組 {count('past')}・今の値"
            f" {count('now')}。組 {PAIRS[0]} つ以上・今の値 {NOW[0]} つ以上で {NUMBERS[0]} 個が"
            f"要る。テーマ：{'、'.join(themes)}）"
        )
    items = [_item(p) for p in picked if p.kind == "now"]
    items += [_item(p) for p in picked if p.kind == "past"]
    return Storyline(
        themes=themes,
        brief=make_brief(items),
        items=items,
        stats={p.key: p.entry for p in picked},
    )
