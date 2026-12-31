"""民間の調査の発行元の一覧（config/survey_publishers.yaml）。

2026-12-22 オーナー「民間の調査も商用利用可能なら使って良いように変更して」：発行元の決まりが、
広告の付く動画（商用）で出典を書いて数字を使うことを認めていれば使う。決まりを読んで
確かめた発行元だけを一覧に置き、一覧に無い会社の数字は台帳に入れない（koten db init も止まる）。

一覧の形は config/survey_publishers.yaml の頭に書いてある。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

PUBLISHERS_FILE = "survey_publishers.yaml"
OK, NO, HOLD = "ok", "no", "hold"
CLAUDE, OWNER = "claude", "owner"
# 国の調査を作った役所。統計の台帳（stats.csv）には作成機関の列が無いので、資料のページの場所から
# 引く。いちばん長く合うものを使う。e-Stat は、どの役所の調査も載るので PORTAL_OFFICES で引く
OFFICES = {
    "www.mhlw.go.jp/": "厚生労働省",
    "www.stat.go.jp/": "総務省",
    "www8.cao.go.jp/": "内閣府",
    "www.gender.go.jp/": "内閣府",
    "www.cfa.go.jp/": "こども家庭庁",
    "www.mext.go.jp/": "文部科学省",
    "www.mext.go.jp/sports/": "スポーツ庁",
    "www.bunka.go.jp/": "文化庁",
    "www.ipss.go.jp/": "国立社会保障・人口問題研究所",
}
# e-Stat の表を資料にした調査は、調査の名前で引く。
# 役所は、e-Stat の「担当機関」か、報告書の表紙で確認してから足す
PORTAL = "www.e-stat.go.jp/"
PORTAL_OFFICES = {
    "社会生活基本調査": "総務省",
    "人々のつながりに関する基礎調査": "内閣府",
}


class PublisherError(ValueError):
    pass


@dataclass(frozen=True)
class Publisher:
    name: str
    hosts: tuple[str, ...]
    use: str  # ok（商用でも出典を書けば使える）・no（使わない）・hold（決まりが分からない）
    reader: str = OWNER  # claude（Claude が読んで下書きしてよい）・owner（人だけが読む）
    terms_url: str = ""
    terms: str = ""  # 決まりの要約（Claude の言葉）
    checked_at: str = ""  # 決まりを読んだ日
    care: str = ""  # 使うときに守ること（確かめのページに出す）
    note: str = ""  # 説明欄の出典のあとに足す文
    cites: Mapping[str, str] | None = None  # 出典の形が決まっている発行元だけ：URL → 出典の文


@dataclass(frozen=True)
class Publishers:
    official: tuple[str, ...] = ()
    items: tuple[Publisher, ...] = field(default=())

    def is_official(self, url: str) -> bool:
        """国・公的機関・国際機関のページか。"""
        host = _host(url)
        return any(host == h or host.endswith("." + h) for h in self.official)

    def of(self, url: str) -> Publisher | None:
        host = _host(url)
        return next((p for p in self.items if host and host in p.hosts), None)

    def private(self, url: str) -> bool:
        return not self.is_official(url)

    def refusal(self, row: Mapping[str, Any], *, by_claude: bool = False) -> str:
        """台帳の統計にしてはいけないわけ（よければ ""）。by_claude は Claude の下書きの行。"""
        url = str(row.get("url") or "").strip()
        if self.is_official(url):
            return ""
        p = self.of(url)
        if p is None:
            return (
                f"{_host(url) or 'URL'} は発行元の一覧（config/{PUBLISHERS_FILE}）に無い。"
                "引用の決まりを読んで、商用で使えると確かめてから足す"
            )
        if p.use != OK:
            why = "商用で使えない" if p.use == NO else "引用の決まりが分からない"
            return f"{p.name}の調査は{why}ので使わない"
        if by_claude and p.reader != CLAUDE:
            return f"{p.name}の調査は人だけが読む（Claude は中身を開かない）"
        if p.name not in str(row.get("survey") or ""):
            return f"調査の名前に発行元（{p.name}）を入れる"
        if p.cites is not None and page_url(url) not in p.cites:
            return (
                f"{p.name}は出典の形が決まっているので、一覧の cites に {page_url(url)} の文を書く"
            )
        return ""


def _host(url: str) -> str:
    return (urlsplit(str(url or "").strip()).hostname or "").lower()


def office(url: str, survey: str = "") -> str:
    """国の調査を作った役所の名前（分からなければ ""）。"""
    place = str(url or "").strip().partition("://")[2]
    if place.startswith(PORTAL):
        return PORTAL_OFFICES.get(survey, "")
    return OFFICES.get(max((k for k in OFFICES if place.startswith(k)), key=len, default=""), "")


def cite(survey: str, url: str, year: str = "") -> str:
    """出典に出す調査の名前。国の調査には、作った役所の名前を添える（画面だけで分かるように）。"""
    maker = office(url, survey)
    if maker in survey:
        maker = ""
    if maker and (m := re.fullmatch(r"(.*)（([^（）]*)）", survey)):
        survey, maker = f"{m[1]}（{maker}、{m[2]}）", ""
    more = "、".join(x for x in (maker, f"{year}年" if year else "") if x)
    return f"{survey}（{more}）" if more else survey


def page_url(url: str) -> str:
    """URL から、飛び先（#page=3 など）を除いた形。"""
    return str(url or "").strip().split("#")[0]


def load_publishers(config_dir: Path) -> Publishers | None:
    """一覧を読む。ファイルが無ければ None（本物の config には必ずある。テストで確かめる）。"""
    path = Path(config_dir) / PUBLISHERS_FILE
    if not path.exists():
        return None
    raw = yaml.safe_load(path.read_text("utf-8")) or {}
    items = []
    seen: set[str] = set()
    for d in raw.get("publishers") or []:
        d = {k: v for k, v in d.items() if v is not None}
        try:
            p = Publisher(**{**d, "hosts": tuple(d.get("hosts") or ())})
        except TypeError as e:
            raise PublisherError(f"{path.name}：知らない欄か、足りない欄がある（{e}）") from e
        bad = _entry_problem(p, seen)
        if bad:
            raise PublisherError(f"{path.name}：{p.name}：{bad}")
        seen.update(p.hosts)
        items.append(p)
    return Publishers(tuple(raw.get("official") or ()), tuple(items))


def _entry_problem(p: Publisher, seen: Iterable[str]) -> str:
    if not p.name or not p.hosts:
        return "name と hosts が要る"
    if p.use not in (OK, NO, HOLD) or p.reader not in (CLAUDE, OWNER):
        return f"use は {OK}・{NO}・{HOLD}、reader は {CLAUDE}・{OWNER}"
    if set(p.hosts) & set(seen):
        return "hosts がほかの発行元と重なる"
    if p.use == OK and not (p.terms_url and p.terms and p.checked_at):
        # 決まりを読まずに「使える」にしない
        return f"use: {OK} には、読んだ決まりの terms_url・terms・checked_at が要る"
    return ""


def publisher_problems(rows: Iterable[Mapping[str, Any]], publishers: Publishers) -> list[str]:
    """stats.csv の、使う行（保留でない行）の発行元の問題。"""
    return [
        f"{r.get('stat_id')}：{why}"
        for r in rows
        if not str(r.get("status") or "").strip() and (why := publishers.refusal(r))
    ]


def credit(row: Mapping[str, Any], line: str, publishers: Publishers | None) -> list[str]:
    """説明欄の出典の行。民間の調査は「民間の調査」と付け、決まった形・足す文があれば従う。"""
    url = str(row.get("url") or "")
    p = publishers.of(url) if publishers and not publishers.is_official(url) else None
    if p is None:
        return [line]
    head = (p.cites or {}).get(page_url(url)) or line
    return [f"民間の調査：{head}", *([p.note] if p.note else [])]
