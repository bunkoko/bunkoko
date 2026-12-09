"""見本の回のページ（5 版）を作る。

作りは 4 版（build4.py）と同じ。中身は content5.py（物語の部分を直し、
問いと答えのまとめを物語の前に移した）。作業用の一時フォルダは、終わったら消す。
数字・研究・昔の人の行い・提案の文は、集めたデータから入れる。
"""

import atexit
import csv
import json
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import yaml

from koten.config import DEFAULT_CONFIG_DIR as C
from koten.db import connect, load_series, load_stats
from koten.embed.encoder import HashEncoder
from koten.findings import build_findings, read_findings
from koten.plan.storyline import choose
from koten.script.placeholders import format_stat
from koten.shortlines import usable_lines
from koten.stats.series import meta_dir_for
from koten.worries.master import load_blocked_keywords

HERE = Path(__file__).parent  # 出力（index5.html）もここ
sys.path.insert(0, str(HERE))
from content5 import SECTIONS  # noqa: E402

CPM = 330  # 1分に読む字数の目安
pts = {}
for r in csv.DictReader(open(C / "stat_points.csv", encoding="utf-8")):
    if r["value"]:
        pts[(r["series_id"], r["period"])] = r
series = {r["series_id"]: r for r in csv.DictReader(open(C / "stat_series.csv", encoding="utf-8"))}
stats = {r["stat_id"]: r for r in csv.DictReader(open(C / "stats.csv", encoding="utf-8"))}
finds = {r["finding_id"]: r for r in csv.DictReader(open(C / "findings.csv", encoding="utf-8"))}
senjin = {r["senjin_id"]: r for r in csv.DictReader(open(C / "senjin.csv", encoding="utf-8"))}
tg = yaml.safe_load(open(C / "coping_targets.yaml", encoding="utf-8"))
targets = {t["id"]: t for t in tg["targets"]}
forms = tg["howto_forms"]
short = usable_lines(C)  # 確かめた短い言い方だけ（オーナーか、任された Claude の確かめ）


def unit(u):
    return {"%": "%", "万人": "万人", "時間": "時間"}.get(u.strip(), u.strip())


def last_break(sid):
    b = json.loads(series[sid]["breaks"] or "[]")
    return max((int(x["before"]) for x in b), default=0)


def need_ok(sid, *years):
    lb = last_break(sid)
    for y in years:
        assert int(y) >= lb, f"{sid} {y} は区切り {lb} より前（比べられない）"
        assert (sid, y) in pts, f"{sid} {y} の数が無い"


def val(sid, y):
    r = pts[(sid, y)]
    return f"{r['value']}{series[sid]['unit']}"


def resolve(tok):
    k = tok[0]
    if k == "y":
        need_ok(tok[1], tok[2])
        return f"{tok[2]}年", "data"
    if k == "v":
        need_ok(tok[1], tok[2])
        return val(tok[1], tok[2]), "data"
    if k == "s":
        r = stats[tok[1]]
        return f"{r['value']}{r['unit']}", "data"
    if k == "sy":
        return f"{stats[tok[1]]['year']}年", "data"
    if k in ("lo", "hi"):
        sid, a, b = tok[1], int(tok[2]), int(tok[3])
        ys = [str(y) for y in range(a, b + 1) if (sid, str(y)) in pts]
        need_ok(sid, *ys)
        pick = (min if k == "lo" else max)(ys, key=lambda y: float(pts[(sid, y)]["value"]))
        return val(sid, pick), "data"
    if k == "f":
        return finds[tok[1]][tok[2]], "data"
    if k == "fsrc":
        f = finds[tok[1]]
        return f"{f['affiliation_ja']}の{f['authors_ja']}（{f['year']}年）", "data"
    if k == "j":
        r = senjin[tok[1]]
        assert r["checked_by"] == "オーナー", tok
        return r["text_ja"], "data"
    if k == "t":
        t = targets[tok[1]]
        return (t["proposal"]["untested"] if tok[2] == "proposal" else t[tok[2]]), "data"
    if k == "tt":
        return targets[tok[1]]["proposal"]["tested"][tok[2]]["text"], "data"
    if k == "o":
        return tok[1], "orig"
    if k == "q":
        return targets[tok[1]]["questions"][tok[2]][tok[3]], "data"
    if k == "howto":
        return forms[tok[2]].replace("{howto_note}", targets[tok[1]]["howto_note"]), "data"
    if k == "short":
        return tok[1], "short"
    if k == "sl":
        assert tok[1] in short, f"{tok[1]} の短い言い方は確かめていない"
        return getattr(short[tok[1]], tok[2]), "data"
    if k == "jp":
        return senjin[tok[1]]["person_ja"], "data"
    if k == "ex":
        return EXACT[tok[1]], "data"
    if k == "brk":
        return BRK[tok[1]], "data"
    if k == "js":
        return senjin[tok[1]]["source_ja"], "data"
    if k == "fact":
        return tok[1], "fact"
    raise ValueError(tok)


# 今の決まりで読む文（プログラムが書く比べる文）
tmp = Path(tempfile.mkdtemp())
atexit.register(shutil.rmtree, tmp, ignore_errors=True)
(tmp / "ssd").mkdir()
conn = connect(tmp / "ssd")
load_stats(conn, C / "stats.csv")
load_series(conn, C, meta_dir_for(C))
build_findings(conn, read_findings(C))
line = choose(
    conn,
    "仕事の量が多すぎて業務が終わらない",
    ["仕事の量", "時間・忙しさ"],
    encoder=HashEncoder(),
    query_prefix="query: ",
    recent=set(),
    blocked=load_blocked_keywords(C),
    skip_series=set(),
    now=datetime(2026, 12, 8, tzinfo=UTC),
)
EXACT = {k: format_stat(d) for k, d in line.stats.items()}
BRK = {k: b["text"] for b in line.as_json()["breaks"] for k in b["keys"]}
for sid, r in stats.items():
    EXACT[f"s:{sid}"] = f"{r['label']}は{r['value']}{r['unit']}（{r['survey']}、{r['year']}年）"

out, t0 = [], 0
for s in SECTIONS:
    paras, cur, chars = [], [], 0
    for tok in s["say"]:
        if isinstance(tok, str):
            parts = tok.split("\n")
            for i, p in enumerate(parts):
                if p:
                    cur.append({"t": p, "k": "say"})
                    chars += len(p)
                if i < len(parts) - 1:
                    paras.append(cur)
                    cur = []
        else:
            t, kind = resolve(tok)
            cur.append({"t": t, "k": kind})
            chars += len(t)
    if cur:
        paras.append(cur)
    sec = s.get("fixed_sec") or round(chars / CPM * 60 / 5) * 5
    caps = [
        [
            {"t": x, "k": "say"}
            if isinstance(x, str)
            else dict(zip(("t", "k"), resolve(x), strict=True))
            for x in c
        ]
        for c in s["caps"]
    ]
    desc = [
        [
            {"t": x, "k": "say"}
            if isinstance(x, str)
            else dict(zip(("t", "k"), resolve(x), strict=True))
            for x in c
        ]
        for c in s.get("desc", [])
    ]
    out.append(
        {
            "id": s["id"],
            "title": s["title"],
            "aim": s["aim"],
            "paras": paras,
            "start": t0,
            "sec": sec,
            "caps": caps,
            "desc": desc,
            "charts": bool(s.get("charts")),
            "bars": bool(s.get("bars")),
            "memo": s["memo"],
        }
    )
    t0 += sec

charts = []
for sid, a, b, name in (
    ("lfs_long_hours_share", 2018, 2025, "週60時間以上働いた人の割合"),
    ("shuro_paid_leave", 2015, 2025, "有給休暇の取得率"),
):
    ys = [str(y) for y in range(a, b + 1) if (sid, str(y)) in pts]
    need_ok(sid, *ys)
    charts.append(
        {"name": name, "unit": "%", "pts": [[int(y), float(pts[(sid, y)]["value"])] for y in ys]}
    )

bars = []
for sid, name in (("anzen_r7_amount", "働く人全体"), ("anzen_r7_amount_20s", "20代")):
    r = stats[sid]
    assert r["checked_by"] == "オーナー", sid
    bars.append({"name": name, "value": float(r["value"]), "unit": r["unit"]})
assert (
    len(
        {(stats[k]["survey"], stats[k]["year"]) for k in ("anzen_r7_amount", "anzen_r7_amount_20s")}
    )
    == 1
)
BAR_TITLE = "強いストレスの中身に「仕事の量」を挙げた人"

data = {
    "sections": out,
    "total": t0,
    "charts": charts,
    "bars": {"title": BAR_TITLE, "items": bars},
    "picked": [i["key"] for i in line.as_json()["items"]],
}
page = (HERE / "template5.html").read_text("utf-8")
blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
(HERE / "index5.html").write_text(page.replace("/*DATA*/null", blob), "utf-8")
print("total", t0 // 60, "min", t0 % 60, "sec;", [(o["title"], o["sec"]) for o in out])
