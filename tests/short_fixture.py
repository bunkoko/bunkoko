"""短い言い方の台帳（config/short_lines.csv）のテスト用の config（tmp）と行の作り方。

元の行は 4 つの台帳に 1 行ずつ（研究 FN-x・数字の系列 sx_series・数字 st_x・先人 SJ-x）。
研究の行からは、短い言い方の行が 2 つできる（finding と、「誰に何をしたか」の finding_how）。
提案の元の文（的の一覧）は、使うテストだけが write_targets で書く。
tests/test_shortlines.py と tests/test_sources.py などが同じものを使う。
"""

from __future__ import annotations

import csv
from pathlib import Path

import yaml

from koten.db import HUMAN_CHECKER
from koten.findings import COLUMNS as FINDING_COLUMNS
from koten.plan.targets import TARGETS_FILE
from koten.senjin import SENJIN_COLUMNS
from koten.shortlines import SHORT_COLUMNS, SHORT_FILE, ShortLine, ref_sha_of, short_sha
from koten.sources.check import STATS_FILE_COLUMNS
from koten.stats.series import SERIES_COLUMNS

CLAIM = (
    "その日の仕事をうまくやり終えたと思えなかった日ほど、"
    "その晩に仕事から気持ちを切り離しにくい傾向がありました"
)

FINDING_BASE = {
    "finding_id": "FN-x",
    "claim_ja": CLAIM,
    "population_ja": "オランダの働く人86人",
    "limits_ja": "5日間だけで、どちらが先かは分かっていません",
}
SERIES_BASE = {
    "series_id": "sx_series",
    "label": "週60時間以上働いた人の割合",
    "unit": "%",
}
STAT_BASE = {
    "stat_id": "st_x",
    "label": "週60時間以上働く人の割合",
    "unit": "%",
    "value": "5",
    "year": "2024",
}
SENJIN_BASE = {
    "senjin_id": "SJ-x",
    "person_ja": "マルクス・アウレリウス",
    "text_ja": "自分あての手記を、戦いの陣中で書き続けた",
    "source_url": "https://example.org/aurelius",
}
PROPOSAL_BASE = {
    "text": "仕事の始めに、手元の仕事のそれぞれに、そもそも要るか、要るならどこまでで足りるかを"
    "問い、決めかねるものは頼んだ人に確かめる"
}
BASES = {
    "finding": (FINDING_BASE, "FN-x"),
    "finding_how": (FINDING_BASE, "FN-x"),
    "series": (SERIES_BASE, "sx_series"),
    "stat": (STAT_BASE, "st_x"),
    "senjin": (SENJIN_BASE, "SJ-x"),
    "proposal": (PROPOSAL_BASE, "t_x"),
}


def _short(kind: str, **vals: str) -> dict[str, str]:
    base, ref = BASES[kind]
    row = {c: "" for c in SHORT_COLUMNS}
    row.update(short_id=f"{kind}:{ref}", kind=kind, ref_id=ref, ref_sha=ref_sha_of(kind, base))
    row.update(status="draft", **vals)
    return row


FINDING_ROW = _short(
    "finding",
    say_ja="やり終えたと思えなかった日ほど、その晩に仕事から気持ちを切り離しにくい傾向があった。",
    pop_point_ja="オランダの働く人86人に尋ねたもの",
    limits_point_ja="5日間だけで、どちらが先かは分からない",
)
HOW_ROW = _short(
    "finding_how",
    say_ja="オランダで働く86人に、5日間、毎晩その日のことをたずねた研究がある。",
)
SERIES_ROW = _short("series", say_ja="週60時間以上働いた人の割合")
STAT_ROW = _short("stat", say_ja="週60時間以上働く人の割合")
SENJIN_ROW = _short(
    "senjin",
    who_ja="古代ローマの皇帝で、自分あての手記を書き続けた人だ。",
    source_url="https://example.org/aurelius",
    source_where="第1巻",
    evidence="全集の第1巻の序で確かめた",
)


PROPOSAL_ROW = _short(
    "proposal",
    say_ja="仕事の始めに、手元の仕事のそれぞれに、二つのことを聞く。そもそも要るか。要るなら、"
    "どこまでで足りるか。決めかねるものは、頼んだ人に確かめる。",
)


def owner_row(row: dict[str, str], *, by: str = HUMAN_CHECKER) -> dict[str, str]:
    """オーナーが確かめた行（verified・印・checked_sha つき）にして返す。by で確かめた人を替える"""
    out = {**row, "status": "verified", "checked_by": by, "checked_at": "2026-12-09"}
    out["checked_sha"] = short_sha(ShortLine(**out))
    return out


def write_csv(path: Path, columns, rows) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(columns))
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in columns})


def write_short(config: Path, rows: list[dict[str, str]]) -> None:
    write_csv(config / SHORT_FILE, SHORT_COLUMNS, rows)


def write_targets(config: Path, *, tested: str = "") -> None:
    """的の一覧（的 t_x の提案。tested は、試した研究 FN-x の手の文）。"""
    proposal: dict[str, object] = {"untested": PROPOSAL_BASE["text"]}
    if tested:
        proposal["tested"] = [{"finding": "FN-x", "text": tested}]
    data = {"targets": [{"id": "t_x", "proposal": proposal}]}
    (config / TARGETS_FILE).write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def edit_finding(config: Path, finding_id: str, **vals: str) -> None:
    path = config / "findings.csv"
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r["finding_id"] == finding_id:
            r.update(vals)
    write_csv(path, FINDING_COLUMNS, rows)


def make_sconf(tmp_path: Path) -> Path:
    """tmp の config に 4 つの台帳を 1 行ずつ書く（フィクスチャ short_conf は conftest.py）。"""
    write_csv(tmp_path / "findings.csv", FINDING_COLUMNS, [FINDING_BASE])
    write_csv(tmp_path / "stat_series.csv", SERIES_COLUMNS, [SERIES_BASE])
    write_csv(tmp_path / "stats.csv", STATS_FILE_COLUMNS, [STAT_BASE])
    write_csv(tmp_path / "senjin.csv", SENJIN_COLUMNS, [SENJIN_BASE])
    return tmp_path
