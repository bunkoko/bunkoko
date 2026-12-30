"""短い言い方の台帳：語りで読む短い言い方（config/short_lines.csv）。

研究（findings.csv）・数字の系列（stat_series.csv）・数字（stats.csv）・先人（senjin.csv）の元の行を、
語りでそのまま読める短さに言い直した文と、確かめた印の一覧（Claude が下書きし、オーナーが
ページで確かめるか、オーナーが任せた Claude が元の文と比べて確かめる。2026-12-09 オーナー
「アは基本あなたの判断でおねがい」）。

- 研究：say_ja（20〜90字・「。」で終える・である調）、
  pop_point_ja（40字まで・名詞の形）・limits_point_ja（80字まで・名詞の形。「・」でつないでよい）
- 研究の調べ方（finding_how。元の行は研究と同じ）：say_ja（20〜90字・誰に何をしたかの 1 文で、
  「研究がある。」「実験がある。」などで終える）。無くても台本は書ける（その研究は 1 文で話す）
- 提案（proposal。元の行は的の一覧 coping_targets.yaml の提案の文。ref_id は 的の鍵 か、試した
  研究の手の文なら 的の鍵/研究の ID）：say_ja（40〜150字・2〜6文・1文45字まで。語りで読み、画面にも
  出す。何をするかを変えない・足さない）。45字までの提案の文には要らない
- 数字（series・stat）：say_ja（40字まで・名詞の形。増え方の言葉は書かない）
- 先人：who_ja（1文・60字まで・「。」で終える）と、出典・確かめた場所（evidence。
  ウィキペディアは使えない。「」の引用は書かない）
- 文に出る数字は、元の行にある数字だけ。効き目の約束・「」・除外カテゴリの言葉は書かない
- 確かめた印（checked_by が オーナー か Claude（オーナーが任せた）・checked_sha）は、
  短い言い方の文が変わると外れる。
  元の行が変わったときは、印は付いたままでも使えない（ref_sha が今の元の行と違う）
- 決まりに合わない行が 1 つでもあれば、全部を止める（read_senjin と同じ形）。
  ただし元の行が変わった・無くなった行は、元の行に頼る決まり（元の行が無い・元の行に無い数字）
  を見ずに読む（止めない）。その行は使えず、確かめ直し（stale・no_base）として数える
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from koten.db import CHECKERS, DELEGATED_CHECKER, HUMAN_CHECKER  # noqa: F401  再公開
from koten.facts.store import text_sha
from koten.findings import FINDINGS_FILE, read_blocked
from koten.plan.targets import (
    EFFECT_WORDS,
    POLITE_END,
    RESEARCH_WORDS,
    TARGETS_FILE,
    TargetsError,
)
from koten.senjin import SENJIN_FILE, wikipedia_problems
from koten.stats.series import SERIES_FILE, read_series_rows
from koten.worries.master import keyword_block

SHORT_FILE = "short_lines.csv"
STATS_FILE = "stats.csv"
SHORT_COLUMNS = (
    "short_id",
    "kind",
    "ref_id",
    "say_ja",
    "pop_point_ja",
    "limits_point_ja",
    "who_ja",
    "source_url",
    "source_where",
    "evidence",
    "ref_sha",
    "status",
    "checked_by",
    "checked_at",
    "checked_sha",
    "note",
)
KINDS = ("finding", "finding_how", "series", "stat", "senjin", "proposal")
KIND_JA = {
    "finding": "研究の短い言い方",
    "finding_how": "研究の「誰に何をしたか」の一文",
    "series": "数字の短い言い方",
    "stat": "数字の短い言い方",
    "senjin": "昔の人の「どんな人か」",
    "proposal": "提案の短い言い方",
}
# その種類で書く欄。ほかの欄は空でなければ問題
TEXT_FIELDS = {
    "finding": ("say_ja", "pop_point_ja", "limits_point_ja"),
    "finding_how": ("say_ja",),
    "series": ("say_ja",),
    "stat": ("say_ja",),
    "senjin": ("who_ja", "source_url", "source_where", "evidence"),
    "proposal": ("say_ja",),
}
# 無くても台本を書ける種類（書き出しはするが、koten script を止めない）
OPTIONAL_KINDS = ("finding_how", "proposal")
OPTIONAL_USE = {  # 確かめてあると、語りでできること（koten short todo の案内）
    "finding_how": "その研究を三つの短い文で話せる",
    "proposal": "その提案を、聞きやすい短い文に分けて話せる",
}
# オーナーが任せた確かめ（2026-12-09 オーナー「アは基本あなたの判断でおねがい」）：Claude が
# 元の文（先人は出典の本文も）と比べて確かめた行。オーナーの印とは分けて書き、どちらも語りで使える。
# オーナーがページで押すと、その行はオーナーの印に置き換わる
# （定数は koten.db に移した。ここからも従来どおり読める）
# sha に入れない欄（確かめた人の印と状態・メモ）
SHORT_SHA_SKIP = ("status", "checked_by", "checked_at", "checked_sha", "note")
STATUSES = ("verified", "draft")
SAY_MIN, SAY_MAX = 20, 90  # 研究の say_ja
POINT_MAX = 40  # 研究の pop_point_ja、数字の say_ja
LIMITS_POINT_MAX = 80  # 研究の limits_point_ja（「・」でつないでよい）
WHO_MAX = 60
PROPOSAL_PLAIN_MAX = 45  # 提案の文がこの字数までなら、そのまま読む（分けた行は要らない）
PROPOSAL_MIN, PROPOSAL_MAX = 40, 150  # 提案の say_ja
PROPOSAL_SENTENCES = (2, 6)
EVIDENCE_MAX = 200
CHANGE_WORDS = ("増え", "減っ", "減り", "上が", "下が", "高ま", "低下", "上昇", "減少", "増加")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}$")
NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
QUOTES = re.compile(r"[「」『』]")
# 研究の調べ方の一文の終わり（語りでは、続けて「{{finding_by:…}}ものだ。」と受ける）
HOW_END = re.compile(r"(?:研究|実験|調査|分析)がある。$")
EVIDENCE_QUOTES = re.compile(r"[「」]")  # 確かめた様子では、書名の『』は使ってよい
END_MARKS = "。．. ？?！!"


class ShortLinesError(ValueError):
    pass


@dataclass(frozen=True)
class ShortLine:
    short_id: str
    kind: str
    ref_id: str
    say_ja: str
    pop_point_ja: str
    limits_point_ja: str
    who_ja: str
    source_url: str
    source_where: str
    evidence: str
    ref_sha: str
    status: str
    checked_by: str
    checked_at: str
    checked_sha: str
    note: str

    def checked_ok(self) -> bool:
        """status が verified で、オーナーか、オーナーが任せた Claude の印があり、確かめたあとで
        文が変わっていない（語りで使える印）。"""
        return (
            self.status == "verified"
            and self.checked_by in CHECKERS
            and self.checked_sha == short_sha(self)
        )

    def owner_ok(self) -> bool:
        """checked_ok で、印がオーナーのもの（任せた Claude の確かめでなく、オーナーが押した）。"""
        return self.checked_ok() and self.checked_by == HUMAN_CHECKER


def short_id(kind: str, ref_id: str) -> str:
    return f"{kind}:{ref_id}"


def short_sha(s: ShortLine) -> str:
    """オーナーが確かめた文の指紋（印・状態・メモを除いた欄）。"""
    body = {f.name: getattr(s, f.name) for f in fields(s) if f.name not in SHORT_SHA_SKIP}
    return text_sha(json.dumps(body, ensure_ascii=False, sort_keys=True))


# 元の行：kind → (ファイル, ID の列)。series は stat_series.csv を読む
_BASE_SOURCES = {
    "finding": (FINDINGS_FILE, "finding_id"),
    "finding_how": (FINDINGS_FILE, "finding_id"),
    "series": (SERIES_FILE, "series_id"),
    "stat": (STATS_FILE, "stat_id"),
    "senjin": (SENJIN_FILE, "senjin_id"),
}
_BASE_COLUMNS = {
    "finding": ("claim_ja", "population_ja", "limits_ja"),
    "finding_how": ("claim_ja", "population_ja", "limits_ja"),
    "series": ("label", "unit"),
    "stat": ("label", "unit"),
    "senjin": ("person_ja", "text_ja", "source_url"),
    "proposal": ("text",),
}


def proposal_ref(target_id: str, proposal: Mapping[str, Any]) -> str:
    """企画の提案（thesis の proposal）の、短い言い方の ref_id。"""
    tested = proposal.get("tested") if proposal.get("kind") == "tested" else None
    return f"{target_id}/{tested}" if tested else target_id


def proposal_line(
    short: Mapping[str, ShortLine], target_id: str, proposal: Mapping[str, Any]
) -> ShortLine | None:
    """企画の提案の文を、短い文に分けた行。企画のあとで的の一覧の文が変わっていれば使わない。"""
    line = short.get(short_id("proposal", proposal_ref(target_id, proposal)))
    base = {"text": proposal.get("text") or ""}
    return line if line is not None and line.ref_sha == ref_sha_of("proposal", base) else None


def _proposal_rows(config_dir: Path) -> dict[str, dict[str, str]]:
    """的の一覧の提案の文（ref_id → {"text": 文}）。一覧の決まりは koten.plan.targets が見る。"""
    path = config_dir / TARGETS_FILE
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text("utf-8")) or {}
    except yaml.YAMLError as e:
        raise TargetsError(f"{TARGETS_FILE} を YAML として読めない（{e}）") from e
    out: dict[str, dict[str, str]] = {}
    for t in data.get("targets") or []:
        proposal = t.get("proposal") or {}
        if text := str(proposal.get("untested") or "").strip():
            out[str(t.get("id"))] = {"text": text}
        for x in proposal.get("tested") or []:
            out[f"{t.get('id')}/{x.get('finding')}"] = {"text": str(x.get("text") or "").strip()}
    return out


def _csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def base_rows(config_dir: Path) -> dict[str, dict[str, str]]:
    """short_id → 元の行（4 つの台帳を CSV のまま、提案は的の一覧から読む。無いファイルは空）。"""
    out = {short_id("proposal", ref): r for ref, r in _proposal_rows(config_dir).items()}
    for kind, (name, id_col) in _BASE_SOURCES.items():
        rows = read_series_rows(config_dir) if kind == "series" else _csv_rows(config_dir / name)
        for r in rows:
            if r.get(id_col):
                out[short_id(kind, r[id_col])] = r
    return out


def base_text(kind: str, row: Mapping[str, str]) -> str:
    """元の行のうち、短い言い方が言い直す文（JSON の配列）。"""
    return json.dumps([row.get(c, "") for c in _BASE_COLUMNS[kind]], ensure_ascii=False)


def ref_sha_of(kind: str, row: Mapping[str, str]) -> str:
    return text_sha(base_text(kind, row))


def _numbers(text: str) -> list[str]:
    return NUMBER.findall(unicodedata.normalize("NFKC", text))


def _day_ok(text: str) -> bool:
    if not DATE.match(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _common_problems(
    col: str, text: str, *, allowed: list[str] | None, blocked: dict[str, list[str]]
) -> list[str]:
    """どの欄にも共通の決まり：効き目の約束・「」・除外カテゴリの言葉・元の行に無い数字
    （allowed が None のときは数字を見ない。元の行が変わった・無くなった台帳の行）。"""
    out = []
    if hit := next((w for w in EFFECT_WORDS if w in text), None):
        out.append(f"{col} に効き目の言葉（「{hit}」）を書かない")
    if QUOTES.search(text):
        out.append(f"{col} に引用（「」）を書かない")
    if found := keyword_block(text, blocked):
        out.append(f"{col} に除外カテゴリの言葉（「{found[1]}」。{found[0]}）を書かない")
    if allowed is not None and (extra := sorted({n for n in _numbers(text) if n not in allowed})):
        out.append(f"{col} に元の行に無い数字（{'・'.join(extra)}）がある")
    return out


def _sentence_problems(col: str, text: str, lo: int, hi: int) -> list[str]:
    """「。」で終える・である調・字数。"""
    out = []
    if not lo <= len(text) <= hi:
        out.append(f"{col} は {lo}〜{hi}字（今は{len(text)}字）")
    if not text.endswith("。"):
        out.append(f"{col} は「。」で終える")
    if POLITE_END.search(text.rstrip(END_MARKS)):
        out.append(f"{col} は です・ます で終えない（である調の形で書く）")
    return out


def _noun_problems(col: str, text: str, hi: int) -> list[str]:
    """名詞の形（「。」で終えない）・である調・字数。"""
    out = []
    if len(text) > hi:
        out.append(f"{col} が長い（{len(text)}字。{hi}字まで）")
    if text.endswith(tuple(END_MARKS)):
        out.append(f"{col} は名詞の形で、「。」で終えない")
    if POLITE_END.search(text.rstrip(END_MARKS)):
        out.append(f"{col} は です・ます で終えない（名詞の形で書く）")
    return out


def short_problems(
    v: Mapping[str, str],
    *,
    base: Mapping[str, str] | None,
    blocked: dict[str, list[str]],
    against_base: bool = True,
) -> list[str]:
    """1 行の問題（下書きにも台帳にも使う）。base は今の元の行で、無ければ「元の行が無い」。

    against_base=False のときは、元の行に頼る決まり（元の行が無い・元の行に無い数字）を見ない。
    読み込みで、ref_sha が今の元の行と違う行（元の行が変わった・無くなった）に使う。その行は
    使えない（line_state が stale・no_base）ので、読み込みを止めずに確かめ直しとして数える。
    下書き（ページ）と取り込みで書く行は、いつも今の元の行で確かめる（既定の True）。
    """
    kind = v.get("kind", "")
    out: list[str] = []
    if kind not in KINDS:
        return [f"kind は {'・'.join(KINDS)} のどれか（{kind}）"]
    if v.get("short_id") != short_id(kind, v.get("ref_id", "")):
        out.append(f"short_id は kind:ref_id の形（{v.get('short_id', '')}）")
    if not v.get("ref_id"):
        out.append("ref_id が空")
    if v.get("status") not in STATUSES:
        out.append(f"status は verified か draft（{v.get('status', '')}）")
    if not v.get("ref_sha"):
        out.append("ref_sha が空（元の行の指紋を入れる）")
    if v.get("checked_at") and not _day_ok(v["checked_at"]):
        out.append(f"checked_at は YYYY-MM-DD の形（{v['checked_at']}）")
    # ほかの種類の欄は空にする
    for col in (c for c in SHORT_COLUMNS if any(c in f for f in TEXT_FIELDS.values())):
        if col not in TEXT_FIELDS[kind] and v.get(col):
            kinds = "・".join(k for k in KINDS if col in TEXT_FIELDS[k])
            out.append(f"{col} は {kinds} の行だけ（{kind} の行では空にする）")
    for col in TEXT_FIELDS[kind]:
        if not v.get(col):
            out.append(f"{col} が空")
    if not against_base:
        allowed = None
    elif base is None:
        return [*out, f"元の行が無い（{v.get('short_id', '')}）"]
    else:
        allowed = _numbers(base_text(kind, base))
    if kind == "finding":
        out += _finding_problems(v, allowed, blocked)
    elif kind == "finding_how":
        out += _how_problems(v, allowed, blocked)
    elif kind == "senjin":
        out += _senjin_problems(v, allowed, blocked)
    elif kind == "proposal":
        out += _proposal_problems(v, allowed, blocked)
    else:
        out += _stat_problems(v, allowed, blocked)
    return out


def _finding_problems(
    v: Mapping[str, str], allowed: list[str] | None, blocked: dict[str, list[str]]
) -> list[str]:
    out = []
    for col in TEXT_FIELDS["finding"]:
        if text := v.get(col, ""):
            out += _common_problems(col, text, allowed=allowed, blocked=blocked)
    if v.get("say_ja"):
        out += _sentence_problems("say_ja", v["say_ja"], SAY_MIN, SAY_MAX)
    for col in ("pop_point_ja", "limits_point_ja"):
        if v.get(col):
            mx = LIMITS_POINT_MAX if col == "limits_point_ja" else POINT_MAX
            out += _noun_problems(col, v[col], mx)
    return out


def _how_problems(
    v: Mapping[str, str], allowed: list[str] | None, blocked: dict[str, list[str]]
) -> list[str]:
    text = v.get("say_ja", "")
    if not text:
        return []
    out = _common_problems("say_ja", text, allowed=allowed, blocked=blocked)
    out += _sentence_problems("say_ja", text, SAY_MIN, SAY_MAX)
    if text.count("。") > 1:
        out.append("say_ja は1文で書く（「。」は終わりの1つだけ）")
    if not HOW_END.search(text):
        out.append(
            "say_ja は「研究がある。」「実験がある。」「調査がある。」「分析がある。」で終える"
        )
    return out


def _proposal_problems(
    v: Mapping[str, str], allowed: list[str] | None, blocked: dict[str, list[str]]
) -> list[str]:
    text = v.get("say_ja", "")
    if not text:
        return []
    out = _common_problems("say_ja", text, allowed=allowed, blocked=blocked)
    out += _sentence_problems("say_ja", text, PROPOSAL_MIN, PROPOSAL_MAX)
    parts = [x for x in text.split("。") if x]
    lo, hi = PROPOSAL_SENTENCES
    if not lo <= len(parts) <= hi:
        out.append(f"say_ja は{lo}〜{hi}文に分ける（今は{len(parts)}文）")
    if long := next((x for x in parts if len(x) > PROPOSAL_PLAIN_MAX), None):
        out.append(f"say_ja の1文は{PROPOSAL_PLAIN_MAX}字まで（{len(long)}字：{long[:15]}…）")
    if hit := next((w for w in RESEARCH_WORDS if w in text), None):
        out.append(f"say_ja に研究と調査の言葉（「{hit}」）を書かない")
    return out


def _stat_problems(
    v: Mapping[str, str], allowed: list[str] | None, blocked: dict[str, list[str]]
) -> list[str]:
    text = v.get("say_ja", "")
    if not text:
        return []
    out = _common_problems("say_ja", text, allowed=allowed, blocked=blocked)
    out += _noun_problems("say_ja", text, POINT_MAX)
    if hit := next((w for w in CHANGE_WORDS if w in text), None):
        out.append(
            f"say_ja に増え方の言葉（「{hit}」）を書かない"
            "（増え方はオーナーか任せた確かめが確かめた統計の欄で言う）"
        )
    return out


# 片仮名の名前のすぐ前の肩書（「哲学者のセネカ」）。研究の話ではないので、研究の言葉と見ない
JOB_BEFORE_NAME = re.compile(r"[一-龯]{1,3}学者の(?=[ァ-ヴー・＝]{2})")


def _senjin_problems(
    v: Mapping[str, str], allowed: list[str] | None, blocked: dict[str, list[str]]
) -> list[str]:
    out = []
    if text := v.get("who_ja", ""):
        out += _common_problems("who_ja", text, allowed=allowed, blocked=blocked)
        out += _sentence_problems("who_ja", text, 1, WHO_MAX)
        if text.count("。") > 1:
            out.append("who_ja は1文で書く（「。」は終わりの1つだけ）")
        told = JOB_BEFORE_NAME.sub("", text)
        if hit := next((w for w in RESEARCH_WORDS if w in told), None):
            out.append(f"who_ja に研究と調査の言葉（「{hit}」）を書かない")
    out += wikipedia_problems(v.get("source_url", ""), v.get("evidence", ""))
    evidence = v.get("evidence", "")
    if len(evidence) > EVIDENCE_MAX:
        out.append(f"evidence が長い（{len(evidence)}字。{EVIDENCE_MAX}字まで）")
    if EVIDENCE_QUOTES.search(evidence):
        # 本の文は写さず、自分の言葉で言い直す（senjin.csv の権利のある本と同じ）。
        # 英語の本の語句を ' ' で示すのはよい
        out.append("evidence に引用（「」）を書かない（自分の言葉で言い直す）")
    return out


def read_short_lines(config_dir: Path) -> list[ShortLine]:
    """config/short_lines.csv を読む。決まりに合わない行が1つでもあれば、全部を止める。

    元の行が変わった・無くなった行（ref_sha が今の元の行と違う）は、元の行に頼る決まりを見ずに
    読む。元の行を直した・外しただけで台帳の全部が読めなくならないように（その行は使えない）。
    """
    path = config_dir / SHORT_FILE
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != SHORT_COLUMNS:
            raise ShortLinesError(f"{path.name} の列は {','.join(SHORT_COLUMNS)} にしてください")
        rows = list(reader)
    blocked = read_blocked(config_dir)
    bases = base_rows(config_dir)
    out: list[ShortLine] = []
    problems: list[str] = []
    seen: set[str] = set()
    for line, r in enumerate(rows, start=2):
        v = {c: (r.get(c) or "").strip() for c in SHORT_COLUMNS}
        if not any(v.values()):
            continue
        where = f"{line}行目"
        if v["short_id"] in seen:
            problems.append(f"{where}：{v['short_id']} が重なっている")
        seen.add(v["short_id"])
        base = bases.get(v["short_id"])
        # 元の行が変わった・無くなった行は、元の行に頼る決まりを見ない（止めずに確かめ直し。R9）
        current = _base_current(v, base)
        problems += [
            f"{where}：{p}"
            for p in short_problems(v, base=base, blocked=blocked, against_base=current)
        ]
        out.append(ShortLine(**v))
    if problems:
        raise ShortLinesError(f"{path.name} に問題があります：\n" + "\n".join(problems))
    return out


def _base_current(v: Mapping[str, str], base: Mapping[str, str] | None) -> bool:
    """行の ref_sha が、今の元の行の指紋と同じか（元の行が無い・種類が違うなら False）。"""
    kind = v.get("kind", "")
    return base is not None and kind in KINDS and v.get("ref_sha") == ref_sha_of(kind, base)


def usable_lines(config_dir: Path) -> dict[str, ShortLine]:
    """語りで使える行：オーナーか、オーナーが任せた Claude の印があり（checked_ok）、ref_sha が
    今の元の行と同じ行だけ（short_id → 行）。"""
    bases = base_rows(config_dir)
    out = {}
    for s in read_short_lines(config_dir):
        base = bases.get(s.short_id)
        if s.checked_ok() and base is not None and s.ref_sha == ref_sha_of(s.kind, base):
            out[s.short_id] = s
    return out


def line_state(s: ShortLine | None, base: Mapping[str, str] | None) -> str:
    """ "ok"・"missing"（行が無い）・"stale"（元の行が変わった・印が外れた）・
    "no_base"（元の行が無い）。"""
    if base is None:
        return "no_base"
    if s is None:
        return "missing"
    if s.checked_ok() and s.ref_sha == ref_sha_of(s.kind, base):
        return "ok"
    return "stale"


def needed_refs(plan: Mapping[str, Any]) -> list[tuple[str, str]]:
    """企画の章が使う短い言い方の元（kind, ref_id）。章の順・章の中の順で、同じものは 1 度だけ。

    stat_ids の記号は parse_key で読む（系列の記号は系列の ID・ほかは stats.csv の行）。
    章に無い欄・None は飛ばす（版 1.4 の企画も読める）。記号が読めないときは、その記号を
    名前に出して止める（企画の不具合）。「なぜ」の回は、台本のファイルで使った行（企画の short）。
    """
    from koten.stats.keys import KeyFormatError, parse_key

    if (used := plan.get("short")) is not None:
        return [(kind, ref) for kind, ref in used]
    out: list[tuple[str, str]] = []

    def add(kind: str, ref: str) -> None:
        if ref and (kind, ref) not in out:
            out.append((kind, ref))

    thesis = plan.get("thesis") or {}
    targets = {
        t["target_id"]: t.get("proposal") or {}
        for t in (thesis, thesis.get("work"), thesis.get("extra"))
        if t and t.get("target_id")
    }
    for ch in plan.get("chapters") or []:
        for key in ch.get("stat_ids") or []:
            try:
                k = parse_key(str(key))
            except KeyFormatError as e:
                raise ShortLinesError(f"企画の統計の記号 {key} を読めません：{e}") from e
            add("stat" if k.kind == "stat" else "series", k.ident)
        for fid in ch.get("finding_ids") or []:
            add("finding", str(fid).strip())
            add("finding_how", str(fid).strip())
        if ch.get("senjin_id"):
            add("senjin", str(ch["senjin_id"]).strip())
        tid = ch.get("target_id") or ""
        proposal = targets.get(tid) or {}
        if len(proposal.get("text") or "") > PROPOSAL_PLAIN_MAX:
            add("proposal", proposal_ref(tid, proposal))
    return out


def short_todo(plan: Mapping[str, Any], config_dir: Path) -> list[dict[str, str]]:
    """回に要る短い言い方のうち、確かめ（オーナーか、オーナーが任せた Claude）が済んでいない行
    （state は missing・stale・no_base）。"""
    bases = base_rows(config_dir)
    lines = {s.short_id: s for s in read_short_lines(config_dir)}
    out = []
    for kind, ref in needed_refs(plan):
        sid = short_id(kind, ref)
        state = line_state(lines.get(sid), bases.get(sid))
        if state != "ok":
            out.append({"short_id": sid, "kind": kind, "ref_id": ref, "state": state})
    return out
