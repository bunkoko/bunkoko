"""国の PDF の図から、年ごとの数を読む（source_kind が pdf_file）。

長い年の数が PDF の図にしか無い資料のため（例：厚生労働省「新規学卒就職者の離職状況」の、
就職した年ごとの積み上げのグラフ）。PDF の中の字と位置は pdftotext が出し、年の見出しと同じ
縦の列に並ぶ数を、その年の数として読む。AI は数を打たない。

選び方（selector。形の確かめは series.pdf_selector_problems）：
- url・page：PDF の場所と、ページ（1 から）
- title・title_band：図の題と、題のある高さ（別の図を読まないための確かめ）
- year_band・first_year：年の見出しのある高さと、いちばん左の年（西暦）
- value_band・take：数のある高さと、年の列のどの数か（bottom いちばん下・top いちばん上）
- last_year：読む最後の年（任意。書かなければ図の最後の年まで）
高さは、ページの上の端からの距離（pdftotext と同じポイント）の [上, 下]。字の上下の真ん中で見る。

年の見出しが 1 年ずつ並んでいない・数がどの年の列にも入らない・年の列に数が無いときは、
読まずに止める（図の形が変わったのに、違う年の数を写さないため）。年の列の並びの左右の外に
ある数は、目盛りなので読まない。
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from koten.sources import locate
from koten.sources.locate import Word, norm
from koten.stats.series import (
    ERA_BASE,
    ERA_LAST,
    Point,
    Series,
    SeriesError,
    pdf_selector_problems,
    to_decimal,
)

_YEAR_LABEL = re.compile(rf"({'|'.join(ERA_BASE)})?([0-9]+|元)年?度?")
OFF_COLUMN = 4  # 年の見出しの真ん中から、列の幅の 4 分の 1 より離れた数は、その年の数にしない


def has_pdftotext() -> bool:
    """PDF の字と位置を出す道具（poppler の pdftotext）がこの環境にあるか。"""
    return shutil.which("pdftotext") is not None


def pdf_problem(data: bytes) -> str | None:
    """PDF として読めない中身なら、その理由（net.py の validate に渡し、前のファイルを残す）。"""
    if data.startswith(b"%PDF"):
        return None
    head = data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if not head:
        return "中身が空のファイルが返った（PDF でない）"
    if head.startswith((b"<!doctype", b"<html")) or b"<html" in head:
        return "HTML（エラーやお知らせのページ）が返った（PDF でない）"
    return "PDF でないファイルが返った"


def _in_band(words: list[Word], band: list[float]) -> list[Word]:
    """上下の真ん中が band（上, 下）に入る語。左から右の順。"""
    top, bottom = band
    return sorted(
        (w for w in words if top <= (w.y0 + w.y1) / 2 <= bottom), key=lambda w: (w.x0, w.y0)
    )


def _center(w: Word) -> float:
    return (w.x0 + w.x1) / 2


def _means(label: str, year: int) -> bool:
    """年の見出しが year（西暦）を指すか。元号の無い「62年」は、どの元号でも合えばよい。"""
    m = _YEAR_LABEL.fullmatch(label)
    if m is None:
        return False
    n = 1 if m[2] == "元" else int(m[2])
    if m[1] is None and n == year:
        return True
    return any(
        n == year - ERA_BASE[era] + 1 and 1 <= n <= ERA_LAST.get(era, 10**4)
        for era in ([m[1]] if m[1] else ERA_BASE)
    )


def chart_points(s: Series, words: list[Word], *, fetched_at: str, sha: str) -> list[Point]:
    """1 ページの語（文字と位置）から、年ごとの点を読む。"""
    sel = s.selector
    title = "".join(norm(w.text) for w in _in_band(words, sel["title_band"]))
    if norm(sel["title"]) not in title:
        raise SeriesError(
            f"図の題が「{sel['title']}」でない（題の高さにある字：{title[:40] or 'なし'}）"
        )
    labels = [
        (norm(w.text), w)
        for w in _in_band(words, sel["year_band"])
        if _YEAR_LABEL.fullmatch(norm(w.text))
    ]
    if not labels:
        raise SeriesError("年の見出しが無い（year_band の高さを見直す）")
    first = int(sel["first_year"])
    for i, (label, _) in enumerate(labels):
        if not _means(label, first + i):
            raise SeriesError(
                f"年の見出し「{label}」（左から {i + 1} 番目）が {first + i} 年と合わない"
            )
    last = int(sel.get("last_year") or first + len(labels) - 1)
    if last > first + len(labels) - 1:
        raise SeriesError(
            f"last_year の {last} 年が図に無い（図の年は {first}〜{first + len(labels) - 1}）"
        )
    centers = [_center(w) for _, w in labels]
    gap = min((b - a for a, b in zip(centers, centers[1:], strict=False)), default=float("inf"))
    columns: list[list[tuple[float, str]]] = [[] for _ in centers]
    for w in _in_band(words, sel["value_band"]):
        text = norm(w.text)
        if to_decimal(text) is None:
            continue
        if not centers[0] - gap / 2 < _center(w) < centers[-1] + gap / 2:
            continue  # 年の列の並びの外（グラフの左右の目盛りの数）
        i = min(range(len(centers)), key=lambda k: abs(centers[k] - _center(w)))
        if abs(centers[i] - _center(w)) > gap / OFF_COLUMN:
            raise SeriesError(f"どの年の列にも入らない数がある：{text}（value_band を見直す）")
        columns[i].append((w.y0, text))
    out = []
    for i, nums in enumerate(columns[: last - first + 1]):
        year = str(first + i)
        if not nums:
            raise SeriesError(f"{year} 年の列に数が無い")
        value = (max(nums) if sel["take"] == "bottom" else min(nums))[1]
        out.append(Point(s.series_id, year, value, "", "", sel["title"], "", fetched_at, sha))
    return out


def pdf_points(s: Series, fetch: Callable[[str, str], tuple[Path, str]]) -> list[Point]:
    """pdf_file の系列の点。fetch は files.file_points と同じ（(ファイル, 取得日時) を返す）。"""
    if bad := pdf_selector_problems(s.selector):
        raise SeriesError("、".join(bad))
    url, page = s.selector["url"], s.selector["page"]
    name = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    path, fetched_at = fetch(url, f"pdf/{name}.pdf")
    try:
        words, _, _ = locate.page_words(Path(path), page)
    except (locate.LocateError, subprocess.CalledProcessError) as e:
        raise SeriesError(f"PDF の {page} ページを読めない（{type(e).__name__}）") from e
    sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return chart_points(s, words, fetched_at=fetched_at, sha=sha)


def place_text(selector: dict) -> str:
    """確かめのカードに出す、元の資料のどこの数か。"""
    which = {"bottom": "いちばん下", "top": "いちばん上"}.get(str(selector.get("take")), "？")
    return (
        f"PDF の {selector.get('page')} ページの図「{selector.get('title')}」。"
        f"年ごとの列の、{which}の数"
    )
