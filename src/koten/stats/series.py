"""統計の「系列」（複数年の数の並び）と「点」（1年ぶんの数）の形と決まり（段1）。

DB もネットワークも使わない、形と決まりだけの層。
- config/stat_series.csv：系列の台帳（何を・どの表から・どう確かめたか）
- config/stat_points.csv：取ってきた点（年ごとの数。数は元の文字のまま）

数は元の文字のまま持ち（`1,234` のまま）、数として読むのは value_num だけ。
特殊文字（`-`・`…`・`x` など）は mark に残し、数にしない・0 にしない。
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import math
import os
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any, NamedTuple

from koten.db import (
    AI_CHECKER,
    CHECKERS,
    DELEGATED_CHECKER,
    HUMAN_CHECKER,
    TREND_OWNER_PROBLEM,
    TRENDS,
)
from koten.number_words import NUMBER_CLAIM
from koten.worries.master import keyword_block

SERIES_COLUMNS = [
    "series_id", "themes", "label", "unit", "survey", "publisher", "source_kind",
    "period_kind", "selector", "table_title", "url", "latest_known", "breaks", "joins",
    "year_notes", "trend", "trend_from", "trend_to", "trend_note", "status", "checked_by",
    "checked_at", "checked_sha", "where", "note",
]  # fmt: skip
POINTS_COLUMNS = [
    "series_id", "period", "value", "mark", "part", "src_label", "src_unit",
    "fetched_at", "src_sha",
]  # fmt: skip
SERIES_FILE = "stat_series.csv"
POINTS_FILE = "stat_points.csv"
META_DIR = "docs/estat"  # REPO_ROOT から。config_dir があるときは meta_dir_for を使う
# 割合の系列（設計 §6.10）：分子 ÷ 分母 × 100 をプログラムが Decimal で出す。e-Stat には聞かない
DERIVED = "derived"
DERIVED_UNIT = "%"
DIGITS_MAX = 3  # 割合の小数の桁（0〜3）
# 国の PDF の図から読む系列（読み方は koten.stats.pdf）
PDF_FILE = "pdf_file"
SOURCE_KINDS = ("estat_api", "estat_file", PDF_FILE, DERIVED)

_ID_RE = re.compile(r"[a-z0-9][a-z0-9_]*")
_YEAR_RE = re.compile(r"[0-9]{4}")  # \d は全角などの数字にも当たるので使わない
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# 半角の数字だけ（statInfId・fileKind・statsDataId・点の part の番号）
DIGITS_RE = re.compile(r"[0-9]+")
# label に年を入れない（年度も「年」に当たる）。NFKC で全角数字を半角にしてから当てる。
# 4桁の数だけ（従業員2000人以上）は許す。漢数字の年（二〇二〇年・平成二十五年）も断る。
_KANJI_NUM = "〇一二三四五六七八九"
_LABEL_YEAR_RE = re.compile(
    r"(?<![0-9])(?:19|20)[0-9]{2}\s*年"
    rf"|[{_KANJI_NUM}]{{4}}\s*年"
    rf"|(?:明治|大正|昭和|平成|令和)\s*[0-9元{_KANJI_NUM}十百]+\s*年"
)
ERA_BASE = {"明治": 1868, "大正": 1912, "昭和": 1926, "平成": 1989, "令和": 2019}
ERA_LAST = {"明治": 45, "大正": 15, "昭和": 64, "平成": 31}  # 令和は終わりが無い
_ERA_YEAR_RE = re.compile(r"(?P<era>明治|大正|昭和|平成|令和)\s*(?P<en>[0-9]+|元)\s*年(?P<fy>度?)")
_AD_YEAR_RE = re.compile(r"(?<![0-9])(?P<ad>[0-9]{4})\s*年(?P<fy>度?)")
# 国民生活基礎調査の「1986(昭和61)年」「2020(令和2)年度」（度は閉じ括弧のあと）
_AD_ERA_RE = re.compile(
    r"(?<![0-9])(?P<ad>[0-9]{4})\s*\(\s*(?P<era>明治|大正|昭和|平成|令和)\s*(?P<en>[0-9]+|元)\s*\)"
    r"\s*年(?P<fy>度?)"
)


class SeriesError(ValueError):
    """系列・点の読み書き・年の読み取りの失敗。"""


FIRST_YEAR = 1868  # 明治元年。統計の年として考えられる最初の年（m2）


def plausible_year(year: str) -> bool:
    """半角 4 桁の年が、統計の年として考えられるか（1868 年から今年の次の年まで。m2）。

    年のセル（periods_cells）が1行ずれて、4 桁の数の行（5459・1586 など）を指したときに断る。"""
    return bool(_YEAR_RE.fullmatch(year)) and (
        FIRST_YEAR <= int(year) <= datetime.date.today().year + 1
    )


def norm_unit(text: str) -> str:
    """単位の比べ用：NFKC・％→%・前後の空白を取る（e-Stat と台帳で同じ比べ方）。"""
    return unicodedata.normalize("NFKC", text or "").replace("％", "%").strip()


def norm_name(text: str) -> str:
    """表の名前（調査名・作成機関・表の題）の比べ用：NFKC のあと、空白（全角の空白・改行も）を
    1つの空白にまとめ、前後を取る。書くときの形は変えない（比べるときだけ）。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


# e-Stat の API の URL（appId=…）や JSON の appId の鍵。台帳のどの欄にも入れない（値は出さない）。
# JSON の欄（joins・breaks など）の文の中の {"appId": …} は " が \" になって入るので、それも見る
_APPID_RE = re.compile(r'(?i)appid\s*=|\\?"appid\\?"\s*:')


def has_app_id(text: str) -> bool:
    """文に e-Stat の appId（API の URL の appId=… や JSON の鍵）が入っているか。"""
    return bool(_APPID_RE.search(text or ""))


# 台帳の note に足すときの区切り（取り込み・「違う」・stats hold で同じ）
NOTE_JOIN = " ／ "


def join_note(old: str, new: str) -> str:
    """台帳の note に new を「 ／ 」で足す（note は足すだけで消さない）。片方が空ならもう片方。

    old に new がもう入っている（「／」で区切った並びのどこかに同じ文が続けてある。前の
    「／」だけの区切りの note でも同じ）なら足さない（何度書き直しても1回だけ）。"""
    old, new = (re.sub(r"\s+", " ", str(x or "")).strip() for x in (old, new))
    if not old or not new:
        return old or new
    have = [x.strip() for x in old.split("／")]
    add = [x.strip() for x in new.split("／")]
    n = len(add)
    if any(have[i : i + n] == add for i in range(len(have) - n + 1)):
        return old
    return f"{old}{NOTE_JOIN}{new}"


@dataclass(frozen=True)
class Break:
    """時系列の区切り。before の年から前とは比べられない。

    say は区切りの短い言い方（任意。R2-34）。昔と比べられない今の値のあとに、コードが
    「この数は、{before の年}の調査で{say}ので、それより前の年とは比べない」と添える
    （無ければ「調べ方が変わった」）。"""

    before: str
    note: str
    say: str = ""


# 区切りの言い方（say）の長さ。「た」で終わり、数字・数の言い方（NUMBER_CLAIM）と「。」を
# 入れない（R2-34）
SAY_MAX = 30
_DIGIT_RE = re.compile(r"[0-9]")  # NFKC のあとに当てる（全角の数字・丸数字なども数字）


def _say_problems(item: dict) -> list[str]:
    """breaks の項目1つの say の問題（文は「breaks の {before} の say …」。前に行の名前を付ける）。

    say は任意。空（前後の空白だけも）は無いのと同じ。"""
    if "say" not in item:
        return []
    say, at = item["say"], f"breaks の {item.get('before', '')} の say"
    if not isinstance(say, str):
        return [f"{at} は文字にする（{say!r}）"]
    say = say.strip()
    if not say:
        return []
    out = []
    if len(say) > SAY_MAX:
        out.append(f"{at} は{SAY_MAX}字まで（{len(say)}字）")
    if not say.endswith("た"):
        out.append(f"{at} は「た」で終える（「{say}ので」と続けて読む）")
    norm = unicodedata.normalize("NFKC", say)
    if _DIGIT_RE.search(norm):
        out.append(f"{at} に数字を入れない（区切りの年は before から言う）")
    if NUMBER_CLAIM.search(norm):  # 台本の G1 と的の一覧が止める数・割合・人数の言い方
        out.append(f"{at} に数・割合・人数の言い方を入れない（「三割」「半数」など）")
    if "。" in norm:
        out.append(f"{at} に「。」を入れない")
    return out


@dataclass(frozen=True)
class Join:
    """見出しの言い方だけが違う年の境（R44）。before の年で、見出しが from から to に変わっても、
    同じ問いなので区切らない。note は同じ問いである根拠。"""

    before: str
    from_label: str
    to_label: str
    note: str


@dataclass(frozen=True)
class YearNote:
    """年ごとの注（設計 §6.11）。その年の数にだけ当てはまる注（例：1995 年は兵庫県を除く）。
    区切りと違い、比べてよいが、その年を使う比べる文と今の値の文の終わりの括弧に添える。

    since は台帳の JSON の from（R2-40）：その年から後もずっと当てはまる注（例：2021 年から、
    友達とのメール・SNS でのやり取りも入る）。文では言わず、統計のカードの画面に出す
    （screen_year_notes。2026-12-01 オーナー）。"""

    year: str
    note: str
    since: bool = False


@dataclass(frozen=True)
class Series:
    series_id: str
    themes: tuple[str, ...]
    label: str
    unit: str
    survey: str
    publisher: str
    source_kind: str
    period_kind: str
    selector: dict
    table_title: str
    url: str
    latest_known: str
    breaks: tuple[Break, ...]
    joins: tuple[Join, ...]
    trend: str
    trend_from: str
    trend_to: str
    trend_note: str
    status: str
    checked_by: str
    checked_at: str
    checked_sha: str
    where: str
    note: str
    # 年ごとの注（§6.11）。台帳の列は joins の後だが、既定値が要るので最後に置く（Series を
    # 全部の欄のキーワードで作るところが、この欄を書かなくても作れる）
    year_notes: tuple[YearNote, ...] = ()


@dataclass(frozen=True)
class Point:
    series_id: str
    period: str
    value: str
    mark: str
    part: str
    src_label: str
    src_unit: str
    fetched_at: str
    src_sha: str


# --- ファイルの場所・読み書き -------------------------------------------------


def meta_dir_for(config_dir: Path) -> Path:
    """config_dir から表の情報（docs/estat）の場所を決める。"""
    return Path(config_dir).parent / "docs" / "estat"


def _read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "") for k, v in r.items() if k is not None} for r in csv.DictReader(f)]


def read_series_rows(config_dir: Path) -> list[dict[str, str]]:
    return _read_rows(Path(config_dir) / SERIES_FILE)


def read_point_rows(config_dir: Path) -> list[dict[str, str]]:
    return _read_rows(Path(config_dir) / POINTS_FILE)


def valid_series_id(text: str) -> bool:
    """series_id として使える形か（docs/estat/<series_id>.json の名前にもなる）。"""
    return bool(_ID_RE.fullmatch(text))


def load_meta(meta_dir: Path, series_id: str) -> dict | None:
    """docs/estat/<series_id>.json（その系列が選んだ分類だけの表の情報）。無ければ None。"""
    if not valid_series_id(series_id):
        raise SeriesError(f"series_id {series_id!r} は表の情報のファイル名にできない")
    path = Path(meta_dir) / f"{series_id}.json"
    if not path.exists():
        return None
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SeriesError(f"{path} を読めない（JSON が壊れている）：{type(e).__name__}") from e
    if not isinstance(meta, dict):
        raise SeriesError(f"{path} は JSON のオブジェクトでない")
    return meta


def csv_text(columns: list[str], rows: list[dict[str, str]]) -> str:
    """CSV の文（改行は \\n。列に無い鍵は書かない）。"""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") or "" for c in columns})
    return buf.getvalue()


def write_text_atomic(path: Path, text: str) -> None:
    """同じ場所の一時ファイルに書いてから置き換える（途中で止まっても前のファイルが残る）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_series_rows(config_dir: Path, rows: list[dict[str, str]]) -> None:
    """stat_series.csv を書き直す（列は SERIES_COLUMNS。一時ファイルから置き換える）。"""
    write_text_atomic(Path(config_dir) / SERIES_FILE, csv_text(SERIES_COLUMNS, rows))


def write_points(config_dir: Path, series_ids: set[str], new: list[Point]) -> None:
    """series_ids の系列の行だけを new で入れ替えて書く。ほかの系列の行はそのまま。

    並びは (series_id, period)。ファイルが無ければ作る。
    """
    path = Path(config_dir) / POINTS_FILE
    stray = sorted({p.series_id for p in new} - set(series_ids))
    if stray:
        raise SeriesError(f"入れ替える系列に入っていない series_id の点がある：{'・'.join(stray)}")
    kept = [r for r in read_point_rows(config_dir) if r.get("series_id", "") not in series_ids]
    rows = kept + [{c: getattr(p, c) for c in POINTS_COLUMNS} for p in new]
    rows.sort(key=lambda r: (r["series_id"], r["period"]))
    write_text_atomic(path, csv_text(POINTS_COLUMNS, rows))


# --- 決まりの確かめ -----------------------------------------------------------


def _is_date(text: str) -> bool:
    if not _DATE_RE.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _json_or_none(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


_CELL_RE = re.compile(r"([A-Za-z]+)([1-9][0-9]*)")


def _cell_of(text: str) -> tuple[int, int] | None:
    m = _CELL_RE.fullmatch(text.strip())
    if not m:
        return None
    col = 0
    for ch in m[1].upper():
        col = col * 26 + ord(ch) - 64
    return int(m[2]) - 1, col - 1


def cell_range(ref: Any) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """ "D12" か 1 方向の範囲 "D12:R12"・"D5:D20" → ((行, 列), (行, 列))（0 始まり）。

    文字でない・セルの形でない・2 次元・向きが逆の範囲は None。"""
    if not isinstance(ref, str):
        return None
    a, sep, b = ref.partition(":")
    start, end = _cell_of(a), _cell_of(b) if sep else _cell_of(a)
    if start is None or end is None:
        return None
    if start[0] != end[0] and start[1] != end[1]:
        return None
    if start[0] > end[0] or start[1] > end[1]:
        return None
    return start, end


def _lined_up(values: tuple, periods: tuple) -> bool:
    """年のセルが値のセルと並んでいるか（行の範囲は同じ列、列の範囲は同じ行。F8）。"""
    (r1, c1), (r2, c2) = values
    (p1, q1), (p2, q2) = periods
    if (r1, c1) == (r2, c2):  # 値が1つ：年のセルも1つで、同じ列か同じ行
        return (p1, q1) == (p2, q2) and (q1 == c1 or p1 == r1)
    if r1 == r2:  # 行の範囲
        return p1 == p2 and (q1, q2) == (c1, c2)
    return q1 == q2 and (p1, p2) == (r1, r2)  # 列の範囲


def part_problems(part: dict) -> list[str]:
    """estat_file の部分1つの欄の形（JSON の型・セルの形・年のセルの並び）の問題（R30・F8）。

    文は「に … が無い」「の … は …」の形（前に部分の名前を付けて使う）。書いていない欄と
    空の文字は無いのと同じ。書いた欄が null や違う型なら問題。"""
    out: list[str] = []

    def given(k: str) -> bool:
        return k in part and part[k] != ""

    for k in ("statInfId", "fileKind"):
        v = part.get(k)
        if not given(k):
            out.append(f"に {k} が無い")
        elif not isinstance(v, str):
            out.append(f"の {k} は半角の数字だけの文字列（{v!r}）")
        elif not DIGITS_RE.fullmatch(v.strip()):
            out.append(f"の {k} は半角の数字だけ（{v!r}）")
    if "sheet" not in part:
        out.append('に sheet が無い（CSV は ""）')
    elif not isinstance(part["sheet"], str):
        out.append(f'の sheet は文字（CSV は ""）（{part["sheet"]!r}）')
    values = cell_range(part.get("values"))
    if not given("values"):
        out.append("に values が無い")
    elif values is None:
        out.append(f'の values はセルの文字（例 "D12:R12"。行か列の一方向）（{part["values"]!r}）')
    periods = None
    if given("periods_cells"):
        periods = cell_range(part["periods_cells"])
        if periods is None:
            out.append(f'の periods_cells はセルの文字（例 "D5:R5"）（{part["periods_cells"]!r}）')
        elif values is not None and not _lined_up(values, periods):
            out.append(
                f"の periods_cells（{part['periods_cells']!r}）が values（{part['values']!r}）と"
                "並んでいない（行の範囲なら同じ列、列の範囲なら同じ行。ずれるなら periods で書く）"
            )
    if "periods" in part:
        ps = part["periods"]
        if not (
            isinstance(ps, list) and all(isinstance(x, str) and _YEAR_RE.fullmatch(x) for x in ps)
        ):
            out.append(f'の periods は半角 4 桁の年の文字の並び（例 ["2021"]）（{ps!r}）')
        elif odd := [x for x in ps if not plausible_year(x)]:
            shown = "・".join(repr(x) for x in odd)
            out.append(f"の periods は年として考えられない：{shown}。periods を見直す")
    if not (given("periods_cells") or (isinstance(part.get("periods"), list) and part["periods"])):
        out.append("に periods_cells か periods が無い")
    if "label_cells" in part:
        lc = part["label_cells"]
        if not (isinstance(lc, list) and all(cell_range(x) is not None for x in lc)):
            out.append(f'の label_cells は見出しのセルの並び（例 ["A12", "D6"]）（{lc!r}）')
    for k in ("unit_cell", "updated"):
        if k in part and not isinstance(part[k], str):
            out.append(f"の {k} は文字（{part[k]!r}）")
    if isinstance(part.get("unit_cell"), str) and part["unit_cell"].strip():
        if cell_range(part["unit_cell"]) is None:
            out.append(f'の unit_cell はセルの文字（例 "A3"）（{part["unit_cell"]!r}）')
    return out


PDF_KEYS = (
    "url", "page", "title", "title_band", "year_band", "first_year", "last_year", "value_band",
    "take",
)  # fmt: skip


def _band_ok(band: Any) -> bool:
    return (
        isinstance(band, list)
        and len(band) == 2
        and all(isinstance(x, int | float) and not isinstance(x, bool) for x in band)
        and 0 <= band[0] < band[1]
    )


def pdf_selector_problems(sel: dict) -> list[str]:
    """pdf_file の選び方の形の問題（鍵の意味は koten.stats.pdf の頭の説明）。"""
    out: list[str] = []
    if odd := [k for k in sel if k not in PDF_KEYS]:
        out.append(f"selector に知らない鍵がある：{'・'.join(odd)}")
    if not re.match(r"https://", str(sel.get("url") or "")):
        out.append("selector の url は https:// で始める（PDF の場所）")
    page = sel.get("page")
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        out.append(f"selector の page は 1 以上の整数（{page!r}）")
    if not str(sel.get("title") or "").strip():
        out.append("selector の title が空（図の題）")
    for k in ("title_band", "year_band", "value_band"):
        if not _band_ok(sel.get(k)):
            out.append(f"selector の {k} は [上, 下] の高さ（{sel.get(k)!r}）")
    first, last = sel.get("first_year"), sel.get("last_year")
    if not (isinstance(first, str) and _YEAR_RE.fullmatch(first)):
        out.append(f"selector の first_year は半角 4 桁の年の文字（{first!r}）")
    elif last is not None and not (
        isinstance(last, str) and _YEAR_RE.fullmatch(last) and last > first
    ):
        out.append(f"selector の last_year は first_year より後の、半角 4 桁の年の文字（{last!r}）")
    if sel.get("take") not in ("bottom", "top"):
        out.append(f"selector の take は bottom か top（{sel.get('take')!r}）")
    return out


def _selector_problems(kind: str, sel: Any) -> list[str]:
    if isinstance(sel, dict) and not sel:
        return ["selector が空（{}）"]
    if not isinstance(sel, dict):
        return ["selector が JSON のオブジェクトになっていない"]
    out: list[str] = []
    if kind == "estat_api":
        sdid = sel.get("statsDataId")
        if not isinstance(sdid, str) or not DIGITS_RE.fullmatch(sdid):
            out.append("selector の statsDataId は半角数字の文字列（先頭の 0 を落とさない）にする")
        cds = [k for k in sel if k.startswith("cd")]
        if not cds:
            out.append("selector に cd で始まる鍵が1つも無い")
        for k in cds:
            v = sel[k]
            if not isinstance(v, str) or not v.strip() or "," in v:
                out.append(f"selector の {k} は符号1つ（, を含まない）にする")
    elif kind == "estat_file":
        parts = sel.get("parts")
        if not isinstance(parts, list) or not parts:
            return ["selector の parts が1つも無い"]
        for i, part in enumerate(parts, 1):
            if not isinstance(part, dict):
                out.append(f"selector の parts[{i}] がオブジェクトでない")
                continue
            out += [f"selector の parts[{i}] {m}" for m in part_problems(part)]
    elif kind == PDF_FILE:
        out += pdf_selector_problems(sel)
    elif kind == DERIVED:
        if not all(_ID_RE.fullmatch(x) for x in _input_ids(sel)):
            out.append(
                "selector の numerator・denominator は台帳の series_id（英小文字・数字・_）にする"
                '（例 {"numerator": "…", "denominator": "…", "digits": 1}）'
            )
        if not digits_ok(sel.get("digits")):
            got = sel.get("digits")
            out.append(f"selector の digits は 0〜{DIGITS_MAX} の整数にする（{got!r}）")
    return out


def digits_ok(digits: Any) -> bool:
    """割合の系列の digits（小数の桁）として使えるか：0〜DIGITS_MAX の整数（真偽値は断る）。"""
    return isinstance(digits, int) and not isinstance(digits, bool) and 0 <= digits <= DIGITS_MAX


def _input_ids(sel: Any) -> tuple[str, str]:
    """selector の numerator・denominator（前後の空白を取る。文字でなければ ""）。"""
    sel = sel if isinstance(sel, dict) else {}
    num, den = (sel.get(k) for k in ("numerator", "denominator"))
    return (
        num.strip() if isinstance(num, str) else "",
        den.strip() if isinstance(den, str) else "",
    )


def derived_inputs(s: Series) -> tuple[str, str]:
    """割合の系列（derived）の分子と分母の series_id。読めなければ ""（断るのは
    series_problems）。"""
    return _input_ids(s.selector)


def _break_years(cell: str) -> set[str]:
    br = _json_or_none(cell)
    if not isinstance(br, list):
        return set()
    return {str(b.get("before", "")).strip() for b in br if isinstance(b, dict)}


def _has_app_id_cell(row: dict[str, str]) -> bool:
    """台帳の行のどこかの欄に appId があるか（series_problems がその行のほかを確かめない印）。"""
    return any(c and has_app_id(str(v or "")) for c, v in row.items())


def _stats_data_id(row: dict[str, str]) -> Any:
    sel = _json_or_none(row.get("selector", ""))
    return sel.get("statsDataId") if isinstance(sel, dict) else None


def _derived_problems(r: dict[str, str], ledger: dict[str, dict[str, str]]) -> list[str]:
    """割合の系列の行の問題（設計 §6.10。文の前に行の名前を付けて使う）。

    unit は %・joins は空。分子と分母は台帳にあって割合の系列でない別の行で、period_kind と
    単位（norm_unit）が同じ・同じ表（source_kind が同じで、estat_api なら statsDataId も同じ）。
    割合の period_kind は分子と同じ、survey・publisher は分子と同じ（norm_name）、breaks は分子と
    分母の breaks の before を全部含む。year_notes は分子と分母の year_notes（同じ year・note・
    from）を全部含む（割合だけの注は足してよい）。表の情報（docs/estat）は要らない。selector の
    形の問題は _selector_problems が言うので、ここでは分子と分母を読めたときだけ見る。

    分子か分母の行のどこかの欄に appId があれば（series_problems と同じ has_app_id）、その行の
    値を文に出さないよう、それだけを言ってほかは比べない（裁き R10-1）。"""
    nid, did = _input_ids(_json_or_none(r.get("selector", "")))
    leaks = [
        sid
        for sid in dict.fromkeys((nid, did))
        if _ID_RE.fullmatch(sid) and _has_app_id_cell(ledger.get(sid) or {})
    ]
    if leaks:
        return [
            f"分子・分母の {sid} の欄に appId が入っている（その行を直すまで割合を確かめない）"
            for sid in leaks
        ]
    out: list[str] = []
    unit = r.get("unit", "")
    if norm_unit(unit) != DERIVED_UNIT:
        out.append(f"割合の系列の unit は %（{unit.strip()!r}）")
    joins = r.get("joins", "").strip()
    if joins and _json_or_none(joins) != []:
        out.append("割合の系列は joins を使わない（区切りは、分子と分母の区切りを合わせたもの）")
    if not (_ID_RE.fullmatch(nid) and _ID_RE.fullmatch(did)):
        return out
    if nid == did:
        return [*out, f"分子と分母が同じ系列（{nid}）"]
    rows: list[dict[str, str]] = []
    for name, key, sid in (("分子", "numerator", nid), ("分母", "denominator", did)):
        row = ledger.get(sid)
        if row is None:
            out.append(f"{name}（{key}）の {sid} が台帳に無い")
        elif row.get("source_kind", "").strip() == DERIVED:
            out.append(
                f"{name}（{key}）の {sid} は割合の系列（derived）。分子と分母は人数などの系列にする"
            )
        else:
            rows.append(row)
    if len(rows) < 2:
        return out
    num, den = rows

    def both(col: str) -> tuple[str, str]:
        return num.get(col, "").strip(), den.get(col, "").strip()

    pk = both("period_kind")
    if pk[0] != pk[1]:
        out.append(f"分子と分母の period_kind が違う（{pk[0]}・{pk[1]}）")
    mine = r.get("period_kind", "").strip()
    if mine != pk[0]:
        out.append(f"period_kind は分子と同じにする（{mine}・分子 {pk[0]}）")
    units = both("unit")
    if norm_unit(units[0]) != norm_unit(units[1]):
        out.append(f"分子と分母の単位が違う（{units[0]!r}・{units[1]!r}）")
    kinds = both("source_kind")
    if kinds[0] != kinds[1]:
        out.append(f"分子と分母は同じ表から（source_kind が違う：{kinds[0]}・{kinds[1]}）")
    elif kinds[0] == "estat_api" and _stats_data_id(num) != _stats_data_id(den):
        a, b = _stats_data_id(num), _stats_data_id(den)
        out.append(f"分子と分母は同じ表から（statsDataId が違う：{a!r}・{b!r}）")
    for col in ("survey", "publisher"):
        mine, theirs = r.get(col, "").strip(), num.get(col, "").strip()
        if norm_name(mine) != norm_name(theirs):
            out.append(f"{col} は分子と同じにする（{mine!r}・分子 {theirs!r}）")
    need = _break_years(num.get("breaks", "")) | _break_years(den.get("breaks", ""))
    if missing := sorted(need - _break_years(r.get("breaks", ""))):
        out.append(
            f"breaks に分子・分母の区切りの {'・'.join(missing)} が無い"
            "（割合の区切りは、分子と分母の区切りを合わせたもの）"
        )
    # 割合の注は、分子と分母の注（同じ year・note・from）を全部含む（割合だけの注は足してよい）
    mine_notes = set(_parse_year_notes(r.get("year_notes", "")))
    for sid, row in ((nid, num), (did, den)):
        theirs = _parse_year_notes(row.get("year_notes", ""))
        lacks = sorted({n.year for n in theirs if n not in mine_notes})
        out += [f"year_notes に分子・分母の {sid} の {year} 年の注が無い" for year in lacks]
    return out


_JOIN_TEXTS = ("from", "to", "note")  # joins の項目の、空でない文字が要る鍵


def _join_problems(cell: str, breaks_cell: str) -> list[str]:
    """joins の欄（JSON）の問題（R44）。文の前に行の名前を付けて使う。

    形の問題（オブジェクトでない・before が YYYY でない・from・to・note が空か文字でない）は
    1行に1回。from と to が同じ見出し（label_key）・同じ before が2つ・breaks と同じ年は年ごと。"""
    items = _json_or_none(cell)
    if not isinstance(items, list):
        return ['joins は [{"before":"YYYY","from":"…","to":"…","note":"…"}] の JSON']
    br = _json_or_none(breaks_cell)
    br = br if isinstance(br, list) else []
    break_years = {str(b.get("before", "")) for b in br if isinstance(b, dict)}
    out: list[str] = []
    bad_shape = False
    seen: set[str] = set()
    twice: set[str] = set()
    for j in items:
        if not (
            isinstance(j, dict)
            and _YEAR_RE.fullmatch(str(j.get("before", "")))
            and all(isinstance(j.get(k), str) and j[k].strip() for k in _JOIN_TEXTS)
        ):
            bad_shape = True
            continue
        before = str(j["before"])
        if label_key(j["from"]) == label_key(j["to"]):
            out.append(
                f"joins の {before} は from と to が同じ"
                "（空白と全角・半角の違いは、つながなくても同じ見出し。R41）"
            )
        if before in seen and before not in twice:
            twice.add(before)
            out.append(f"joins の {before} が2つある")
        seen.add(before)
        if before in break_years:
            out.append(f"joins の {before} は breaks にもある（区切りの年はつながない）")
    shape = "joins の各項目は before（YYYY）と、空でない from・to・note が要る"
    return [shape, *out] if bad_shape else out


YEAR_NOTES_SHAPE = (
    'year_notes は [{"year":"YYYY","note":"…"}] の JSON（ずっと当てはまる注は "from": true を足す）'
)


# 注に書かない字（NFKC で見る：全角の「（」「）」と半角の「｡」も当たる）。注は文の終わりの括弧の
# 中で読むので、「。」や括弧があると「…。）」「））」になる
_NOTE_MARKS = frozenset("。()")


def _year_note_problems(cell: str) -> list[str]:
    """year_notes の欄（JSON）の問題（設計 §6.11・R2-40）。文の前に行の名前を付けて使う。

    空か JSON の配列。項目はオブジェクトで、year は半角 4 桁の年（重ならない）、note は空でない
    文字で、年を入れない（label と同じ _LABEL_YEAR_RE。年は year で持つ）、「。」と括弧
    （_NOTE_MARKS）を書かない、from は true か書かない。appId は行の確かめ（series_problems）が
    見る。"""
    items = _json_or_none(cell)
    if not isinstance(items, list):
        return [YEAR_NOTES_SHAPE]
    out: list[str] = []
    seen: set[str] = set()
    for n in items:
        if not isinstance(n, dict):
            shape = "year_notes の各項目は year（YYYY）と note のオブジェクト"
            if shape not in out:
                out.append(shape)
            continue
        year = str(n.get("year", ""))
        if not _YEAR_RE.fullmatch(year):
            out.append(f"year_notes の year は半角 4 桁の年（{year!r}）")
        elif year in seen:
            out.append(f"year_notes の {year} が2つある")
        seen.add(year)
        note = n.get("note", "")
        if not isinstance(note, str):
            out.append(f"year_notes の {year} の note は文字にする（{note!r}）")
        elif not note.strip():
            out.append(f"year_notes の {year} の note が空")
        else:
            plain = unicodedata.normalize("NFKC", note)
            if _LABEL_YEAR_RE.search(plain):
                out.append(f"year_notes の {year} の note に年を入れない（年は year で持つ）")
            if _NOTE_MARKS & set(plain):
                out.append(f"year_notes の {year} の注に「。」や括弧を書かない")
        if "from" in n and n["from"] is not True:
            out.append(f"year_notes の {year} の from は true か書かない（{n['from']!r}）")
    return out


def series_problems(
    series_rows: list[dict[str, str]],
    point_rows: list[dict[str, str]],
    *,
    themes: set[str],
    legacy_ids: set[str],
    blocked: dict[str, list[str]],
    metas: dict[str, dict],
) -> list[str]:
    """「何行目：何が」の文の一覧。空なら全部読める（読み込みは全部か無しか）。

    metas は series_id → 表の情報（docs/estat/<series_id>.json を load_meta が返したもの。
    表ごとでなく系列ごと：同じ表の別の選び方が上書きし合わない）。estat_api の系列は
    表の情報が無ければ問題、あれば survey=stat_name・publisher=gov_org・
    table_title=title が一致すること（NFKC のあと空白をまとめて比べる：norm_name）。
    estat_api の系列の unit は、点の src_unit（空でないもの）と同じ単位であること（norm_unit）。
    estat_file の系列は照らさない。どの欄にも appId=（API の URL）を入れない。
    割合の系列（derived。設計 §6.10）は、分子と分母の行との決まり（_derived_problems）を見る。
    """
    out: list[str] = []
    seen: dict[str, int] = {}
    ids: set[str] = set()
    api_unit: dict[str, str] = {}
    ledger: dict[str, dict[str, str]] = {}  # series_id → 最初の行（割合の系列の分子・分母を引く）
    for r in series_rows:
        ledger.setdefault(r.get("series_id", "").strip(), r)
    derived: list[tuple[int, dict[str, str]]] = []
    for n, r in enumerate(series_rows, 2):
        p = f"{SERIES_FILE} {n}行目："
        leak = [c for c, v in r.items() if c and has_app_id(str(v or ""))]
        if leak:
            # 値を文に出さないよう、この行のほかの確かめはしない
            out += [
                f"{p}{c} に appId が入っている（e-Stat の API の URL は貼らない。"
                "dbview?sid= の URL にする）"
                for c in leak
            ]
            sid = r.get("series_id", "").strip()
            if "series_id" not in leak and sid:
                # ID に appId は無い：その系列の点を「台帳に無い」と言わない（理由を隠さない。m8）
                seen.setdefault(sid, n)
                ids.add(sid)
            continue
        sid = r.get("series_id", "").strip()
        if not _ID_RE.fullmatch(sid):
            out.append(f"{p}series_id は英小文字・数字・_ にする（{sid!r}）")
        elif sid in seen:
            out.append(f"{p}series_id {sid} が {seen[sid]}行目と重なっている")
        elif sid in legacy_ids:
            out.append(f"{p}series_id {sid} は stats.csv の stat_id と同じ名前")
        if sid:
            seen.setdefault(sid, n)
            ids.add(sid)
        th = [t.strip() for t in r.get("themes", "").split(";") if t.strip()]
        if not 1 <= len(th) <= 3:
            out.append(f"{p}themes は ; 区切りで1〜3個")
        if len(set(th)) != len(th):
            out.append(f"{p}themes に同じ語が2回ある")
        for t in th:
            if t not in themes:
                out.append(f"{p}themes の {t!r} は themes.yaml に無い")
        for col in ("label", "unit", "survey", "publisher", "url", "selector"):
            if not r.get(col, "").strip():
                out.append(f"{p}{col} が空")
        if r.get("url", "").strip() and not re.match(r"https://", r["url"].strip()):
            out.append(f"{p}url は https:// で始める")
        if _LABEL_YEAR_RE.search(unicodedata.normalize("NFKC", r.get("label", ""))):
            out.append(f"{p}label に年を入れない（年は点の側で持つ）")
        for col in ("label", "table_title", "survey"):
            hit = keyword_block(r.get(col, ""), blocked)
            if hit:
                out.append(f"{p}{col} が除外カテゴリ（{hit[0]}：{hit[1]}）に当たる")
        lk = r.get("latest_known", "").strip()
        if lk and not _YEAR_RE.fullmatch(lk):
            out.append(f"{p}latest_known は空か YYYY（半角）（{lk!r}）")
        kind = r.get("source_kind", "").strip()
        if kind not in SOURCE_KINDS:
            out.append(f"{p}source_kind は {'・'.join(SOURCE_KINDS)} のどれか（{kind!r}）")
        if kind == "estat_api" and sid:
            api_unit.setdefault(sid, r.get("unit", ""))
        if kind == DERIVED:
            derived.append((n, r))
        if r.get("period_kind", "").strip() not in ("年", "年度"):
            out.append(f"{p}period_kind は 年 か 年度（{r.get('period_kind', '')!r}）")
        if r.get("selector", "").strip():
            sel = _json_or_none(r["selector"])
            for m in _selector_problems(kind, sel):
                out.append(f"{p}{m}")
            sdid = sel.get("statsDataId") if isinstance(sel, dict) else None
            if kind == "estat_api" and isinstance(sdid, str) and sdid.strip():
                meta = metas.get(sid)
                if meta is None:
                    out.append(
                        f"{p}{sid} の表の情報（{META_DIR}/{sid}.json）が無い。Mac で "
                        "uv run koten stats meta --drafts docs/research/<日付>-source-drafts.json"
                        " を実行する（下書きに selector_names か selector の符号が要る）"
                    )
                else:
                    for col, key in (
                        ("survey", "stat_name"),
                        ("publisher", "gov_org"),
                        ("table_title", "title"),
                    ):
                        mine = r.get(col, "").strip()
                        theirs = meta.get(key)
                        if not isinstance(theirs, str):
                            out.append(f"{p}表の情報の {key} が文字列でない（{theirs!r}）")
                        elif norm_name(mine) != norm_name(theirs):
                            out.append(
                                f"{p}{col} {mine!r} が表の情報の {key} {theirs.strip()!r} と違う"
                            )
                    if meta.get("stats_data_id") != sdid:
                        out.append(
                            f"{p}表の情報（{META_DIR}/{sid}.json）は別の表のもの"
                            f"（{meta.get('stats_data_id')!r}・台帳は {sdid!r}）。"
                            "uv run koten stats meta か stats fetch をやり直す"
                        )
                    chosen = meta.get("chosen")
                    have = (
                        sorted(str(c.get("code")) for c in chosen if isinstance(c, dict))
                        if isinstance(chosen, list)
                        else None
                    )
                    want = sorted(str(v) for k, v in sel.items() if k.startswith("cd"))
                    if have != want:
                        out.append(
                            f"{p}表の情報の選んだ項目の符号 {have} が"
                            f" selector の符号 {want} と違う。"
                            "uv run koten stats meta か stats fetch をやり直す"
                        )
                    for c in meta.get("chosen") or []:
                        if not isinstance(c, dict):
                            continue
                        for key in ("class", "item"):
                            hit = keyword_block(str(c.get(key) or ""), blocked)
                            if hit:
                                out.append(
                                    f"{p}選んだ分類の {key}（{c.get(key)}）が"
                                    f"除外カテゴリ（{hit[0]}：{hit[1]}）に当たる"
                                )
        if r.get("breaks", "").strip():
            br = _json_or_none(r["breaks"])
            if not isinstance(br, list):
                out.append(f'{p}breaks は [{{"before":"YYYY","note":"…"}}] の JSON')
            else:
                for b in br:
                    ok = isinstance(b, dict) and _YEAR_RE.fullmatch(str(b.get("before", "")))
                    if not ok or not str(b.get("note", "")).strip():
                        out.append(f"{p}breaks の各項目は before（YYYY）と空でない note が要る")
                        break
                for b in br:
                    if isinstance(b, dict):
                        out += [f"{p}{m}" for m in _say_problems(b)]
        if r.get("joins", "").strip():
            out += [f"{p}{m}" for m in _join_problems(r["joins"], r.get("breaks", ""))]
        if r.get("year_notes", "").strip():
            out += [f"{p}{m}" for m in _year_note_problems(r["year_notes"])]
        trend = r.get("trend", "").strip()
        if trend:
            if trend not in TRENDS:
                out.append(f"{p}trend は {'・'.join(TRENDS)} か空")
            for col in ("trend_from", "trend_to"):
                if not _YEAR_RE.fullmatch(r.get(col, "").strip()):
                    out.append(f"{p}trend を書いたら {col}（YYYY）も要る")
            tf, tt = r.get("trend_from", "").strip(), r.get("trend_to", "").strip()
            if _YEAR_RE.fullmatch(tf) and _YEAR_RE.fullmatch(tt) and tf > tt:
                out.append(f"{p}trend_from が trend_to より後")
            if not r.get("trend_note", "").strip():
                out.append(f"{p}trend を書いたら trend_note も要る")
        if r.get("status", "").strip() not in ("", "保留"):
            out.append(f"{p}status は 保留 か空")
        by = r.get("checked_by", "").strip()
        if by not in ("", AI_CHECKER, HUMAN_CHECKER, DELEGATED_CHECKER):
            out.append(f"{p}checked_by は空・{AI_CHECKER}・{HUMAN_CHECKER}・{DELEGATED_CHECKER}")
        if trend and by not in CHECKERS:
            out.append(f"{p}{TREND_OWNER_PROBLEM}")
        if by and not _is_date(r.get("checked_at", "").strip()):
            out.append(f"{p}checked_by を書いたら checked_at（YYYY-MM-DD、実在する日）も要る")
    for n, r in derived:
        out += [f"{SERIES_FILE} {n}行目：{m}" for m in _derived_problems(r, ledger)]

    pseen: set[tuple[str, str]] = set()
    bad_units: dict[str, list[str]] = {}
    for n, r in enumerate(point_rows, 2):
        p = f"{POINTS_FILE} {n}行目："
        sid, period = r.get("series_id", "").strip(), r.get("period", "").strip()
        unit = r.get("src_unit", "")
        if sid in api_unit and norm_unit(unit) and norm_unit(unit) != norm_unit(api_unit[sid]):
            got = bad_units.setdefault(sid, [])
            if unit.strip() not in got:
                got.append(unit.strip())
        if has_app_id(sid):  # 値は出さない（e-Stat の appId）
            out.append(f"{p}appId の入った series_id の点がある")
        elif sid not in ids:
            out.append(f"{p}series_id {sid!r} が {SERIES_FILE} に無い")
        if not _YEAR_RE.fullmatch(period):
            out.append(f"{p}period は YYYY（{period!r}）")
        elif not plausible_year(period):
            out.append(
                f"{p}年として考えられない：{period!r}。その系列の selector の periods_cells の"
                "行（列）か periods を見直して、取り直す"
            )
        if (sid, period) in pseen:
            out.append(f"{p}({sid}, {period}) が重なっている")
        pseen.add((sid, period))
        value, mark = r.get("value", "").strip(), r.get("mark", "").strip()
        if bool(value) == bool(mark):
            out.append(f"{p}value と mark はどちらか一方だけ")
        elif value and to_decimal(value) is None:
            out.append(f"{p}value {value!r} を数として読めない")
    for sid, units in bad_units.items():
        got = "・".join(repr(u) for u in units)
        # 取り込みは、数のある API の系列の単位を台帳から取る（N1）ので、台帳そのものが数と
        # 食い違っている。その系列を取り直せば、取得が e-Stat の単位を台帳に写す（R25）
        out.append(
            f"{sid}：e-Stat の単位 {got} と unit {api_unit[sid].strip()!r} が違う"
            f"（台帳の unit が、取った数の単位と合わない。Mac で uv run koten stats fetch"
            f" --series {sid} を実行すると、e-Stat の単位を台帳に写す）"
        )
    return out


# --- 読み込み（寛容。決まりの確かめは series_problems だけ） --------------------


def parse_series(rows: list[dict[str, str]]) -> list[Series]:
    out = []
    for r in rows:
        sel = _json_or_none(r.get("selector", ""))
        br = _json_or_none(r.get("breaks", ""))
        breaks: list[Break] = []
        if isinstance(br, list):
            for b in br:
                if isinstance(b, dict):
                    # say は任意。文字でなければ無いのと同じ（断るのは series_problems）
                    say = b.get("say")
                    say = say.strip() if isinstance(say, str) else ""
                    breaks.append(Break(str(b.get("before", "")), str(b.get("note", "")), say))
        jn = _json_or_none(r.get("joins", ""))
        joins: list[Join] = []
        if isinstance(jn, list):  # breaks と同じに寛容に（オブジェクトでない項目は飛ばす）
            for j in jn:
                if isinstance(j, dict):
                    joins.append(Join(*(str(j.get(k, "")) for k in ("before", *_JOIN_TEXTS))))
        vals: dict[str, Any] = {c: r.get(c, "").strip() for c in SERIES_COLUMNS}
        vals["themes"] = tuple(t.strip() for t in r.get("themes", "").split(";") if t.strip())
        vals["selector"] = sel if isinstance(sel, dict) else {}
        vals["breaks"] = tuple(breaks)
        vals["joins"] = tuple(joins)
        vals["year_notes"] = _parse_year_notes(r.get("year_notes", ""))
        out.append(Series(**vals))
    return out


def _parse_year_notes(cell: str) -> tuple[YearNote, ...]:
    """year_notes の欄を YearNote の並び（台帳の順）に読む。breaks と同じに寛容に読む（オブジェクト
    でない項目は飛ばし、note が文字でなければ空、from は true のときだけ since。断るのは
    series_problems）。"""
    items = _json_or_none(cell or "")
    if not isinstance(items, list):
        return ()
    out = []
    for n in items:
        if isinstance(n, dict):
            note = n.get("note")
            note = note.strip() if isinstance(note, str) else ""
            out.append(YearNote(str(n.get("year", "")).strip(), note, n.get("from") is True))
    return tuple(out)


def parse_points(rows: list[dict[str, str]]) -> list[Point]:
    """キー（series_id・period）の前後の空白は取る。value は元の文字のまま（R6）。"""
    out = []
    for r in rows:
        vals = {c: r.get(c, "") for c in POINTS_COLUMNS}
        vals["series_id"] = vals["series_id"].strip()
        vals["period"] = vals["period"].strip()
        out.append(Point(**vals))
    return out


# --- 数・年 -------------------------------------------------------------------


def to_decimal(text: str) -> Decimal | None:
    if not text.isascii():
        return None
    try:
        d = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def value_num(p: Point) -> Decimal | None:
    """数として読めるときだけ Decimal。mark（特殊文字）・空は None（0 にしない）。"""
    if p.mark.strip() or not p.value.strip():
        return None
    return to_decimal(p.value)


def period_label(period: str, period_kind: str) -> str:
    return f"{period}{period_kind}"


def year_note_text(n: YearNote, period_kind: str) -> str:
    """年ごとの注の文（設計 §6.11）：「{期}は{注}」。from の注（since）は「{期}から、{注}」
    （R2-40）。比べる文・今の値の文の終わりの括弧（1 つの年の注だけ）、統計のカードの画面の注、
    確かめのカードの年ごとの表で同じ文（画面の注は、頭に調査の名前も付ける。note_lines）。"""
    label = period_label(n.year, period_kind)
    return f"{label}から、{n.note}" if n.since else f"{label}は{n.note}"


def spoken_year_notes(s: Series, year1: str, year2: str = "") -> list[str]:
    """文で言う年の注の文（年の順。設計 §6.11）。year2 が空なら今の値（year1 の点）。

    1 つの年の注（from でない）だけ：今の値はその年の注、比べる 2 点は year1 か year2 の注。
    あいだの年の注は言わない（その年の数は読まない）。from の注（ずっと続く変化）は言わず、
    画面に出す（screen_year_notes。2026-12-01 オーナー「台本の文で2019年から〜は言わなくて
    良いが、画面に出せば良い」）。統計の流れが組の昔の点を選ぶときに避けるのも、この注だけ。"""
    ends = {year1, year2 or year1}
    return [
        year_note_text(n, s.period_kind)
        for n in sorted(s.year_notes, key=lambda n: n.year)
        if not n.since and n.year in ends
    ]


def screen_year_notes(s: Series, points: list[Point], year1: str, year2: str = "") -> list[str]:
    """統計のカードの画面に出す年の注の文（年の順。2 つの種類とも。2026-12-01 オーナー）。
    year2 が空なら今の値（year1 の点）。

    比べる 2 点（year1 < year2）は、year1 か year2 の注（from の注も）と、year1 < その年 ≤
    year2 の from の注。今の値は、その年の注と、その年より前の from の注のうち、その年から
    year1 までに区切りの無いもの（同じ区切りの中。その年から後の最初の点の区切りが year1 の点の
    区切りと同じで、あいだに breaks の before も無い。その年に点が無くてもよい）。points は
    year1（・year2）の点を含む（series_entry が comparable で確かめたあと）。"""
    seg = segments(s, points) if not year2 else {}

    def lasting(n: YearNote) -> bool:  # 今の値：from の注 n が year1 の点と同じ区切りの中か
        first = min(p for p in seg if p >= n.year)  # year1 の点があるので空でない
        crossed = any(n.year < b.before <= year1 for b in s.breaks)
        return seg[first] == seg[year1] and not crossed

    out = []
    for n in sorted(s.year_notes, key=lambda n: n.year):
        if year2:
            hit = n.year in (year1, year2) or (n.since and year1 < n.year <= year2)
        else:
            hit = n.year == year1 or (n.since and n.year < year1 and lasting(n))
        if hit:
            out.append(year_note_text(n, s.period_kind))
    return out


# ほかの統計の数を集めて並べたもの（人が答える調査ではない。注は元の調査のことなので、画面の注の
# 頭に名前を付けない）
COLLECTIONS = ("社会・人口統計体系",)


def note_lines(answer: Mapping[str, Any]) -> list[str]:
    """画面に出す注（答えの screen_year_notes）の行。頭に調査の名前を付けて、どの調査の断りかが
    注だけで分かるようにする（1 枚の画面に、2 つの調査の数が並ぶことがある）。ほかの統計を集めた
    もの（COLLECTIONS）は、注が元の調査のことなので付けない。注が無ければ []。"""
    survey = str(answer.get("survey") or "").strip()
    head = f"{survey}：" if survey and survey not in COLLECTIONS else ""
    notes = (str(n).strip() for n in answer.get("screen_year_notes") or [])
    return [f"{head}{n}" for n in notes if n]


def parse_year(text: str) -> tuple[str, str]:
    """「2013年」「平成25年度」「令和元年」「2013年（平成25年）」「1986(昭和61)年」
    → ("2013", "年"|"年度")。

    月・四半期は断る。西暦と和暦が両方あるときは同じ年でなければ断る（括弧の和暦は
    西暦を優先して読む）。元号の最後の年（平成31・昭和64 など）を超える年も断る。
    """
    t = unicodedata.normalize("NFKC", text or "").strip()
    if any(w in t for w in ("月", "期")):
        raise SeriesError(f"月・四半期の時間軸は扱わない（年・年度だけ）：{text!r}")
    both = _AD_ERA_RE.search(t)
    ad = both or _AD_YEAR_RE.search(t)
    era = both or _ERA_YEAR_RE.search(t)
    rest = t
    for m in {id(x): x for x in (ad, era) if x}.values():
        rest = rest.replace(m.group(0), "", 1)
    if (not ad and not era) or re.sub(r"\s", "", rest).strip("()") != "":
        raise SeriesError(f"年として読めない：{text!r}")
    era_year = None
    if era:
        n = 1 if era["en"] == "元" else int(era["en"])
        if n < 1 or n > ERA_LAST.get(era["era"], 10**4):
            raise SeriesError(f"元号の年が範囲外：{text!r}")
        era_year = ERA_BASE[era["era"]] + n - 1
    ad_year = int(ad["ad"]) if ad else None
    if ad and era and (ad_year != era_year or ad["fy"] != era["fy"]):
        raise SeriesError(f"西暦と和暦が食い違っている：{text!r}")
    year = ad_year if ad else era_year
    fy = (ad or era)["fy"]
    return f"{year:04d}", "年度" if fy else "年"


_AVG_RE = re.compile(r"(?P<base>.*?年度?)\s*(?:年)?平均")
# 年の名前の終わりの注の印：（1）・(1)・1)・注1)・注・※・※1・*（NFKC のあと）
_NOTE_TAIL_RE = re.compile(
    r"(?:\s*(?:\(注?[0-9]{1,2}\)|(?<![0-9])[0-9]{1,2}\)|注[0-9]*\)?|※[0-9]*|\*+))+\s*$"
)


def strip_period_notes(text: str) -> str:
    """年の名前の終わりの注の印と改行を外す（「平成23年 1)」「2013年\\n(平成25年)」。F10）。

    年の数には触らない（「2019)」のような数の続きは外さない）。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = re.sub(r"[\r\n]+", " ", t).strip()
    return _NOTE_TAIL_RE.sub("", t).strip()


def parse_period_name(text: str) -> tuple[str, str]:
    """parse_year に、注の印・改行と、年のあとの「平均」「年平均」を外す規則を足したもの。

    「2013年度平均」は年度の平均として実在する。
    """
    t = strip_period_notes(text)
    m = _AVG_RE.fullmatch(t)
    return parse_year(m["base"] if m else t)


# --- 選び方（selector）の変更 --------------------------------------------------

_PART_PLACE = ("statInfId", "fileKind", "sheet", "values")  # 部分が読むセル
_PART_IDENTITY = (*_PART_PLACE, "periods_cells", "periods")


def _norm(v: Any) -> Any:
    """比べるための値：文字は前後の空白を取り、数は文字にする。空（None・""・[]）は None。"""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        v = str(v)
    if isinstance(v, str):
        return v.strip() or None
    if isinstance(v, list):
        return [_norm(x) for x in v] or None
    if isinstance(v, dict):
        return {k: n for k, x in v.items() if (n := _norm(x)) is not None} or None
    return v


def _norm_part(part: Any) -> Any:
    """部分の比べる形。空の値は書いていないのと同じ。ただし sheet の "" は CSV の印なので残す。"""
    if not isinstance(part, dict):
        return part
    out = {k: n for k, v in part.items() if k != "sheet" and (n := _norm(v)) is not None}
    if "sheet" in part:
        sheet = part["sheet"]
        out["sheet"] = sheet.strip() if isinstance(sheet, str) else _norm(sheet)
    return out


def _norm_selector(sel: dict) -> dict:
    out = {k: n for k, v in sel.items() if k != "parts" and (n := _norm(v)) is not None}
    parts = sel.get("parts")
    out["parts"] = [_norm_part(p) for p in parts] if isinstance(parts, list) else parts
    return out


def _keys_of(part: dict, keys: tuple[str, ...]) -> tuple:
    n = _norm_part(part)
    return tuple(n.get(k) for k in keys)


def fetched_parts(points: list[Point], n_parts: int) -> set[int]:
    """数を取った部分の番号（点の part。0 から）。この部分は選び方を変えられない（R23）。

    part が台帳の部分（n_parts 個）の番号として読めない点があれば、どの部分の数か分からない
    ので、台帳の部分を全部とする。
    """
    out: set[int] = set()
    for p in points:
        t = p.part.strip()
        if not (DIGITS_RE.fullmatch(t) and int(t) < n_parts):
            return set(range(n_parts))
        out.add(int(t))
    return out


def selection_change(kind: str, draft: dict, ledger: dict, *, points: list[Point]) -> str:
    """台帳の行の選び方と下書きの選び方の比べ方：same・growth・stale・different。

    points は台帳のその系列の点（stat_points.csv）。estat_api は、少しでも違えば different。
    estat_file で変えられないのは、数を取った部分（fetched_parts の番号）だけ：その番号の部分の
    statInfId・fileKind・sheet・values・periods_cells・periods が台帳と同じなら growth
    （数の無い部分を直す・外す・足すのも、数を取った部分の updated・label_cells・unit_cell を
    直すのも growth。数が1つも無い系列は、どう変えても growth）。数を取った部分を変える・
    動かすのは different。台帳の部分の並びの頭だけで、数を取った部分が足りない下書きは stale
    （下書きが台帳より古い）。値は前後の空白を取り、periods・periods_cells の空（None・[]）は
    書いていないのと同じにして比べる（same もこの比べ方）。
    """
    if kind != "estat_file":
        return "same" if draft == ledger else "different"
    nd, nl = _norm_selector(draft), _norm_selector(ledger)
    if nd == nl:
        return "same"
    dp, lp = draft.get("parts"), ledger.get("parts")
    if not (isinstance(dp, list) and isinstance(lp, list)):
        return "different"
    if {k: v for k, v in nd.items() if k != "parts"} != {
        k: v for k, v in nl.items() if k != "parts"
    }:
        return "different"

    def same_part(new: Any, old: Any) -> bool:
        return (
            isinstance(new, dict)
            and isinstance(old, dict)
            and _keys_of(new, _PART_IDENTITY) == _keys_of(old, _PART_IDENTITY)
        )

    for i in sorted(fetched_parts(points, len(lp))):  # 小さい番号から：下書きにある部分を先に見る
        if i >= len(dp):
            prefix = all(same_part(a, b) for a, b in zip(dp, lp, strict=False))
            return "stale" if prefix else "different"
        if not same_part(dp[i], lp[i]):
            return "different"
    return "growth"


def _explicit_periods(part: dict) -> set[str]:
    """部分の periods の年（periods_cells があればファイルの年を使うので、空）。"""
    if _norm(part.get("periods_cells")) is not None:
        return set()
    periods = part.get("periods")
    if not isinstance(periods, list):
        return set()
    return {str(p).strip() for p in periods if str(p).strip()}


def kept_selector(kind: str, draft: dict, ledger: dict, *, points: list[Point]) -> dict:
    """selection_change が same か growth のとき、台帳に書く選び方（I1b）。

    台帳にある部分は台帳の文字のまま書く（下書きが前後の空白だけ違っても、数を取った部分の文字も
    check_sha も変えない）。下書きから取るのは、決まりで変えてよい所だけ：台帳の部分のうしろに
    足した部分、数を取った部分の updated・label_cells・unit_cell（R22。読むセルの欄
    statInfId・fileKind・sheet・values・periods_cells・periods は台帳の文字のまま）、数を取って
    いない部分の直し・外し（R23）。points は台帳のその系列の点。"""
    if kind != "estat_file" or _norm_selector(draft) == _norm_selector(ledger):
        return ledger
    dp, lp = draft.get("parts"), ledger.get("parts")
    if not (isinstance(dp, list) and isinstance(lp, list)):
        return draft
    frozen = fetched_parts(points, len(lp))
    parts: list[Any] = []
    for i, new in enumerate(dp):
        old = lp[i] if i < len(lp) else None
        if not (isinstance(new, dict) and isinstance(old, dict)):
            parts.append(new)
        elif _norm_part(new) == _norm_part(old):
            parts.append(old)  # 空白などだけが違う部分は、台帳の文字のまま
        elif i in frozen:
            parts.append(_frozen_part(old, new))
        else:
            parts.append(new)
    return {**ledger, "parts": parts}


def _frozen_part(old: dict, new: dict) -> dict:
    """数を取った部分：読むセルの欄（_PART_IDENTITY）は台帳の文字、ほかの欄は下書きのもの。
    欄の並びは台帳のまま（下書きで足した欄はうしろ）。"""
    out = {k: v if k in _PART_IDENTITY else new[k] for k, v in old.items()
           if k in _PART_IDENTITY or k in new}  # fmt: skip
    out.update({k: v for k, v in new.items() if k not in out and k not in _PART_IDENTITY})
    return out


def part_overlaps(draft: dict, frozen: set[int], points: list[Point]) -> list[str]:
    """数を取っていない部分（frozen に無い番号）が、ほかの部分と重なる理由。重ならなければ空。

    重なるのは：ほかの部分と同じセル（statInfId・fileKind・sheet・values）を読む、periods の
    年にもう数がある（points）、periods の年がほかの部分の periods にもある。部分は 1 から数える。
    periods_cells の年はファイルを読まないと分からない（Mac の koten stats fetch --drafts）。
    """
    parts = draft.get("parts")
    if not isinstance(parts, list):
        return []
    have = {p.period for p in points}
    out: list[str] = []
    for i, part in enumerate(parts):
        if i in frozen or not isinstance(part, dict):
            continue
        # 組は1回だけ言う：前の部分か、数を取った部分と比べる
        others = [
            (j, o)
            for j, o in enumerate(parts)
            if j != i and isinstance(o, dict) and (j < i or j in frozen)
        ]
        place = _keys_of(part, _PART_PLACE)
        same = [j for j, o in others if _keys_of(o, _PART_PLACE) == place]
        if same:
            out.append(f"{i + 1} 番目の部分は {same[0] + 1} 番目と同じセルを読む")
        years = _explicit_periods(part)
        if hit := sorted(years & have):
            out.append(f"{i + 1} 番目の部分の {'・'.join(hit)} 年はもう数がある")
        for j, o in others:
            if both := sorted((years & _explicit_periods(o)) - have):
                y = "・".join(both)
                out.append(f"{i + 1} 番目の部分の {y} 年は {j + 1} 番目の部分にもある")
    return out


# --- 区切り・比べられるか・傾向 ------------------------------------------------


def _by_period(points: list[Point]) -> list[Point]:
    return sorted(points, key=lambda p: p.period)


def label_key(text: str) -> str:
    """見出し（src_label）を比べるための形：NFKC のあと、空白（全角・タブ・改行も）を全部取る。

    「合　計」と「合計」、「（％）」と「(%)」は同じ。言い方の違いは同じにしない（R41）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


class _Walk(NamedTuple):
    seg: dict[str, int]  # period → 区切りの番号
    why: list[str]  # s.joins ごとに、その年の食い違いを消したら ""、消さなかったらそのわけ
    drifts: list[tuple[str, str, str]]  # joins で消していない食い違い（年, 前の見出し, この年の）


def _walk(s: Series, points: list[Point]) -> _Walk:
    """segments・join_status・label_drifts の1回の歩き（区切りの決まりはここだけ）。"""
    seg: dict[str, int] = {}
    why = ["その年の点が無い"] * len(s.joins)
    drifts: list[tuple[str, str, str]] = []
    cur = 0
    prev: Point | None = None
    last_label = last_src = ""  # 最後の空でない見出し（比べる形と、台帳のままの文字）
    for p in _by_period(points):
        key = label_key(p.src_label)
        mine = [i for i, j in enumerate(s.joins) if j.before == p.period]
        if prev is None:
            for i in mine:
                why[i] = "その年より前に点が無い"
        else:
            crossed = any(prev.period < b.before <= p.period for b in s.breaks)
            drift = bool(key and last_label and key != last_label)
            prev_key = label_key(prev.src_label)
            unknown = p.part.strip() != prev.part.strip() and not (key and prev_key)
            joined = False
            for i in mine:
                j = s.joins[i]
                pair = (label_key(j.from_label), label_key(j.to_label))
                if crossed:
                    why[i] = "その年の前に区切り（breaks）がある"
                elif unknown:
                    why[i] = "見出しの分からない部分の境（R32）"
                elif not key or key == last_label:
                    why[i] = "見出しが変わっていない"
                elif drift and pair == (last_label, key):
                    why[i] = ""
                    joined = True
                else:
                    why[i] = f"見出しが from・to と違う（前 {last_src!r}・この年 {p.src_label!r}）"
            label_split = drift and not joined  # joins で消していない見出しの食い違い
            if label_split:
                drifts.append((p.period, last_src, p.src_label))
            if crossed or unknown or label_split:
                cur += 1
        if key:
            last_label, last_src = key, p.src_label
        seg[p.period] = cur
        prev = p
    return _Walk(seg, why, drifts)


def segments(s: Series, points: list[Point]) -> dict[str, int]:
    """period → 区切りの番号（0 から）。

    breaks の before をまたぐ（前の点 < before <= この点）、または src_label が
    空でなく、それまでに見た最後の空でない src_label と違うところで番号を1つ進める
    （間に src_label が空の点があっても食い違いは隠れない）。部分（part）の境で、どちらかの
    部分の src_label が空なら、比べられるか分からないので、そこでも番号を進める（R32）。
    src_label は label_key（NFKC・空白を除く）で比べる（R41）。
    1つの部分の中は変えない（API の点は part が空で、部分の境が無い）。
    joins（R44）：before がこの点の年で、from が最後の空でない src_label と、to がこの点の
    src_label と同じ（label_key）joins があれば、その見出しの食い違いでは進めない（同じ問いの
    言い方だけの違い）。breaks をまたぐところと R32 のところは、joins があっても進める。
    joins が消すのはその年の食い違いだけ（あとの年の食い違いは今までどおり区切る）。
    """
    return _walk(s, points).seg


def join_status(s: Series, points: list[Point]) -> list[tuple[Join, str]]:
    """s.joins の1つずつに、segments でその年の見出しの食い違いを消したら ""、消さなかったら
    そのわけ（R44。並びは s.joins のまま）。

    わけは次の順に、最初に当たったもの：その年の点が無い・その年より前に点が無い・その年の前に
    区切り（breaks）がある・見出しの分からない部分の境（R32）・見出しが変わっていない（この年の
    見出しが空か、最後の空でない見出しと同じ）・見出しが from・to と違う（前の見出しは、最後の
    空でない見出しの点の src_label のまま）。segments と同じ1回の歩きで決める。
    """
    return list(zip(s.joins, _walk(s, points).why, strict=True))


def label_drifts(s: Series, points: list[Point]) -> list[tuple[str, str, str]]:
    """joins で消していない見出しの食い違い：(年, 前の見出し, この年の見出し) の並び（年の順）。

    食い違いは segments と同じ：この点の src_label が空でなく、最後の空でない src_label と違う
    （label_key で比べる）。breaks の年の食い違いも入る。見出しの空の点（R32 の境など）は
    入らない。前の見出しは最後の空でない見出しの点の、この年の見出しはこの点の src_label の
    まま（台帳の stat_points.csv と同じ文字。joins の from・to に写せる）。"""
    return _walk(s, points).drifts


def comparable(s: Series, points: list[Point], a: str, b: str) -> tuple[bool, str]:
    """a 年と b 年を同じ区切りで比べてよいか。だめなら理由。"""
    seg = segments(s, points)
    by = {p.period: p for p in points}
    for y in (a, b):
        if y not in seg:
            return False, f"{y} の点が無い"
    for y in (a, b):
        if value_num(by[y]) is None:
            return False, f"{y} は数が無い（{by[y].mark or '値なし'}）"
    if seg[a] == seg[b]:
        return True, ""
    lo, hi = sorted((a, b))
    notes = [bk.note for bk in s.breaks if lo < bk.before <= hi]
    why = "調べ方が変わっている" + (
        f"（{'／'.join(notes)}）"
        if notes
        else "（元の資料の項目名が変わったか、見出しの分からない部分をまたぐ）"
    )
    return False, why


def verify_trend(s: Series, points: list[Point]) -> tuple[bool, str]:
    """trend（増加・減少）が数で言えるか。言えるときだけ (True, 抜けた年の文)。"""
    if not s.trend:
        return False, "trend なし"
    try:
        lo, hi = int(s.trend_from), int(s.trend_to)
    except ValueError:
        return False, "trend_from・trend_to が年として読めない"
    nums = [(p, value_num(p)) for p in _by_period(points) if lo <= int(p.period) <= hi]
    nums = [(p, v) for p, v in nums if v is not None]
    if len(nums) < 2:
        return False, "trend の期間に数のある点が2つ未満"
    have = {p.period for p, _ in nums}
    for y in (lo, hi):
        if f"{y:04d}" not in have:
            return False, f"trend の端の年 {y} に数が無い"
    if any(f"{lo:04d}" < b.before <= f"{hi:04d}" for b in s.breaks):
        return False, "trend の期間の中に調べ方の区切りがある"
    seg = segments(s, points)
    if len({seg[p.period] for p, _ in nums}) != 1:
        return False, "trend の期間が調べ方の区切りをまたいでいる"
    vals = [v for _, v in nums]
    pairs = list(zip(vals, vals[1:], strict=False))
    ok = all(b > a for a, b in pairs) if s.trend == "増加" else all(b < a for a, b in pairs)
    if not ok:
        word = "増え続けて" if s.trend == "増加" else "減り続けて"
        return False, f"数が{word}いない"
    missing = [str(y) for y in range(lo, hi + 1) if f"{y:04d}" not in have]
    return True, ("数が無い年：" + "・".join(missing)) if missing else ""


def derive_points(s: Series, num: list[Point], den: list[Point], *, fetched_at: str) -> list[Point]:
    """割合の系列の点（設計 §6.10）：同じ年で分子と分母の両方に数があり、分母が 0 でない年だけ、
    分子 ÷ 分母 × 100 を Decimal で計算し、selector の digits の桁に四捨五入（ROUND_HALF_UP：
    0 から遠いほう）。年の順。

    点の value は四捨五入した数の文字、mark と part は空、src_label は「{分子の見出しか ID} ÷
    {分母の見出しか ID}」、src_unit は %、src_sha は 2 つの値の文字（JSON の並び ["分子", "分母"]）
    の sha256 の頭 16 桁。数は value_num で読む（元の文字の「,」も読む）。AI は割り算しない。
    digits が 0〜DIGITS_MAX の整数でなければ SeriesError。"""
    digits = s.selector.get("digits") if isinstance(s.selector, dict) else None
    if not digits_ok(digits):
        raise SeriesError(
            f"{s.series_id}：selector の digits は 0〜{DIGITS_MAX} の整数にする（{digits!r}）"
        )
    nid, did = derived_inputs(s)
    step = Decimal(1).scaleb(-digits)
    by_den = {p.period: p for p in den}
    out: list[Point] = []
    for n in _by_period(num):
        d = by_den.get(n.period)
        a, b = value_num(n), value_num(d) if d is not None else None
        if d is None or a is None or b is None or b == 0:
            continue
        with localcontext() as ctx:
            ctx.prec = 50  # 割り算の丸めが四捨五入の境を動かさない桁
            q = (a * 100 / b).quantize(step, rounding=ROUND_HALF_UP)
        if q.is_zero():
            q = abs(q)  # -0.0 にしない
        label = f"{n.src_label.strip() or nid} ÷ {d.src_label.strip() or did}"
        sha = hashlib.sha256(
            json.dumps([n.value, d.value], ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        out.append(
            Point(s.series_id, n.period, str(q), "", "", label, DERIVED_UNIT, fetched_at, sha)
        )
    return out


def survey_cycle(points: list[Point]) -> int:
    """何年ごとの調査か（m14・R2-20）。数のある年が 3 つ以上あり、続く年の間の最大公約数が 2 以上
    なら、その年数（5 年ごとの調査なら 5）。そうでなければ 0。

    1回抜けても（5・10 年の間があっても）刻みは 5 のまま。抜けた回（刻みの年で点の無い年）だけが
    抜けた年として出て、あいだの年は出ない。"""
    years = sorted(
        {int(p.period) for p in points if _YEAR_RE.fullmatch(p.period) and value_num(p) is not None}
    )
    if len(years) < 3:
        return 0
    gap = 0
    for a, b in zip(years, years[1:], strict=False):
        gap = math.gcd(gap, b - a)
    return gap if gap > 1 else 0


def is_stale(s: Series, points: list[Point]) -> bool:
    """元の資料に新しい年があるはずなのに、最新の数のある年がそれより古い。

    latest_known があって数のある点が1つも無いときも True（今の数として使えない）。
    """
    if not s.latest_known.strip():
        return False
    years = [int(p.period) for p in points if value_num(p) is not None]
    if not years:
        return True
    return max(years) < int(s.latest_known)


# --- 人の確認の鍵 -------------------------------------------------------------


def check_sha(s: Series, points: list[Point], meta: dict | None) -> str:
    """人が確かめた内容の指紋。数・名前・区切り・単位・つないだ境のどれかが変われば変わる。

    カードに出る年か年度か（period_kind）・調査名・作成機関・点の単位（src_unit）も入れる。
    joins（R44）は、あるときだけ入れる（joins の無い系列の指紋は、joins を足す前と同じ）。
    区切りの言い方（say。R2-34）も、say のある区切りがあるときだけ入れる（say の無い系列の
    指紋は、say を足す前と同じ）。
    年ごとの注（year_notes。§6.11）も、あるときだけ入れる（注の無い系列の指紋は、注を足す前と
    同じ。R2-22）。欄の名前ごと・年の順に入れ、from は from の注にだけ足す（R2-40）。
    """
    meta_names = [meta.get("title"), meta.get("chosen")] if meta is not None else None
    body: list[Any] = [
        s.label,
        s.unit,
        s.selector,
        meta_names,
        sorted((p.period, p.value, p.mark, p.src_label, p.src_unit) for p in points),
        [(b.before, b.note) for b in s.breaks],
        s.period_kind,
        s.survey,
        s.publisher,
    ]
    if s.joins:
        body.append([(j.before, j.from_label, j.to_label, j.note) for j in s.joins])
    says = [(b.before, b.say) for b in s.breaks if b.say]
    if says:
        body.append(says)
    if s.year_notes:
        notes = sorted(s.year_notes, key=lambda n: (n.year, n.note, n.since))
        body.append({"year_notes": [[n.year, n.note, *([True] if n.since else [])] for n in notes]})
    text = json.dumps(body, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def owner_ok(s: Series, sha: str) -> bool:
    """オーナーか任せた確かめが、いまの中身（sha）で済んでいるか（StoryRow.owner_ok と同じ）。"""
    return s.checked_by in CHECKERS and s.checked_sha == sha


def trend_checked(s: Series) -> bool:
    """増え方（trend）を語ってよい確かめか。オーナーか任せた確かめの行（AI の行は語れない）。"""
    return s.checked_by in CHECKERS
