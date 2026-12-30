"""研究の台帳（D-034）：人が論文を読んで、自分の言葉で書いた研究の一文。

config/findings.csv（人が書く）→ koten findings build → SSD の findings 表。
台本では {{finding_src:ID}}（例「ハーバード大学などの調査（2023年）」）と {{finding:ID}}（一文）で
差し込む。「〇〇大学の研究では」と言えるのは、この記号と同じ文だけ（G1）。

- 有料の論文（license が COPYRIGHTED）は、本文も要旨も保存せず、クラウドの AI に渡さない。
  台帳に持つのは書誌と、人が本文の結果の節を読んで書いた一文・限界・効果の大きさだけ
- 台本で使えるのは status が verified（オーナーか任せた確かめが確かめた。任せた確かめは CC BY・
  CC0 の論文だけ）か ai_checked（AI が CC BY・CC0 の本文で確かめた。回で使ったら承認の前にオーナーか
  任せた確かめが確かめる）で、本文（full_text）で確かめ、取り下げ・訂正を確かめ、追試で再現しなかった
  （failed）ものでない行だけ。要旨や発表文だけで確かめた行は draft のまま
- 追試がまちまち・まだの研究は、限界（limits_ja）を必ず書く。判定役が、語りがそれを越えて
  いないか（言いすぎ・相関を原因と言う・調べた人より広く言う）を見る
- 形式 S（設計 §6.6）：use（関係を調べた研究か、試して確かめた研究か）・approach（試した手が
  考え方か習慣か）・target（的の一覧 config/coping_targets.yaml の鍵）で、対処法と「今の働く人では」
  の章の研究を選ぶ。臨床の集団の研究は、試した研究にも、手・的の付いた行にもしない
"""

from __future__ import annotations

import csv
import hashlib
import re
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from koten.db import DELEGATED_CHECKER
from koten.worries.master import keyword_block, load_blocked_keywords

FINDINGS_FILE = "findings.csv"
COLUMNS = [
    "finding_id",
    "themes",  # ; で区切る（config/themes.yaml の言葉。「嫉妬・比較」のように・を含むので）
    "claim_ja",  # 研究の一文（人が自分の言葉で書く。台本にはこのまま入る）
    "limits_ja",  # 限界（「大学生を調べたもので、働く人にも当てはまるかは分かっていません」など）
    "effect_ja",  # 効果の大きさ：わずか・小さい・中くらい・大きい（分からなければ空）
    "design",  # theory・experiment・field_experiment・survey・longitudinal・meta_analysis・review
    "use",  # association（関係を調べた）・intervention（試して確かめた。設計 §6.6）
    "approach",  # 試した手：空・mindset（考え方）・routine（習慣・仕組み）
    "target",  # 的の鍵（config/coping_targets.yaml の id。空は的なし）
    "population_ja",  # 調べた人（「アメリカの会社員245人」など）
    "country",
    "affiliation_ja",  # 語りで言う機関（「ハーバード大学など」）。authors_ja とどちらかが要る
    "authors_ja",  # 語りで言う著者（「ボリーノら」）
    "authors",  # 書誌の著者（Bolino, M. C.; Turnley, W. H.）
    "year",
    "title",
    "journal",
    "volume",
    "issue",
    "pages",
    "doi",
    "url",
    "license",  # CC0・CC_BY・COPYRIGHTED
    "replication",  # replicated・mixed・not_tested・failed（大きな追試・メタ分析で確かめた結果）
    "replication_note",  # どこで確かめたか
    "retraction_checked_at",  # 取り下げ・訂正を確かめた日（Crossref など）
    "verified_from",  # full_text・abstract・press_release（台本で使えるのは full_text だけ）
    "checked_by",
    "checked_at",
    "status",  # verified（人が確かめた）・ai_checked（AI が確かめた）・draft
    "note",
]
DESIGNS = {
    "theory": "考え方",
    "experiment": "実験",
    "field_experiment": "実験",
    "survey": "調査",
    "longitudinal": "長く追いかけた調査",
    "meta_analysis": "多くの研究をまとめた分析",
    "review": "研究のまとめ",
}
REPLICATION = ("replicated", "mixed", "not_tested", "failed")
# 追試の言葉（確認画面・台本の表示用）
REPLICATION_JA = {
    "replicated": "再現した",
    "mixed": "まちまち",
    "not_tested": "まだ確かめていない",
    "failed": "再現しなかった",
}
EFFECTS = ("", "わずか", "小さい", "中くらい", "大きい")
VERIFIED_FROM = ("full_text", "abstract", "press_release")
# verified：人が本文で確かめた。ai_checked：AI（調べ役と見直し役）が CC BY・CC0 の本文で確かめた
# （台本で使えるが、回で使ったら承認の前にオーナーか任せた確かめが確かめる。koten sources todo）。
# draft：使わない
STATUSES = ("verified", "ai_checked", "draft")
USABLE_STATUSES = ("verified", "ai_checked")
OPEN_LICENSES = ("CC_BY", "CC0")
LICENSES = ("CC0", "CC_BY", "COPYRIGHTED")
# 研究の一文を渡す章（古典の章には渡さない。企画と G1 の両方で使う）
FINDING_ROLES = {"context", "research", "summary", "worry_block", "compare"}
# 形式 S で研究の一文を渡す章：今の働く人では（study）と対処法（coping。2本立ての回は仕事面の
# coping_work も、3 つ目の対処法があれば coping_extra も）だけ（設計 §6.6。R2-11。
# 2本立ての設計 §6.3）
S_FINDING_ROLES = {"study", "coping_work", "coping", "coping_extra"}
# 研究の一文と限界（台帳の決まった文。書き手が短くできない）を読む秒の目安（1件あたり）。
# G7 で、研究を使った章の長さの上の端に足す（formats.yaml の章に finding_sec があればそれ）
FINDING_SEC = (30, 60)
CLAIM_MAX = 150
LIMITS_MAX = 150
POPULATION_MAX = 60
NOTE_MAX = 200  # メモ・追試のメモ（論文の文を貼らない。自分の言葉で短く）
ID = re.compile(r"FN-[0-9A-Za-z][0-9A-Za-z-]*$")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}$")  # 全角の数字は通さない（語りに全角で出る）
DOI = re.compile(r"10\.[0-9]{4,9}/\S+$")
DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
# 一文にも限界にも書かない言い方（研究で言えることを越える）。限界の「必ずしも」は打ち消しなので除く
OVERCLAIM = re.compile(r"証明|必ず|絶対|間違いなく|誰でも|すべての人|全ての人")
# 一文にだけ書かない言い方（調べた人より広く言う・確かさを言いすぎる）
CLAIM_OVERCLAIM = re.compile(
    r"誰もが|例外なく|確実に|[0-9０-９]+\s*[%％]の人|科学的|医学的|明らかにな|判明"
)
# 原因と結果の言い方。試して確かめた研究（use が intervention）でなければ、関係を原因とは
# 書かない（調べの寄せ集めのメタ分析も、関係を調べたものなら原因と書かない。設計 §6.6）
CAUSAL = re.compile(r"原因|せいで|引き起こ|もたら")
CAUSAL_DESIGNS = {"experiment", "field_experiment", "meta_analysis"}
# 研究の使い方（設計 §6.6）。intervention にできるのは、人を組に分けて試した実験と、それをまとめた
# メタ分析だけ。対処法の研究は approach ではなく target（的の鍵）で選ぶ
USES = ("association", "intervention")
USE_JA = {"association": "関係を調べた研究", "intervention": "試して確かめた研究"}
APPROACHES = ("", "mindset", "routine")
APPROACH_JA = {"mindset": "考え方（マインドセット）", "routine": "習慣・仕組み（ルーティン）"}
INTERVENTION_DESIGNS = CAUSAL_DESIGNS
# 的の鍵（的の一覧の id と同じ形。英小文字で始める。空は的なし。match で使う。R2-29）
TARGET_KEY = re.compile(r"(?:[a-z][a-z0-9_]*)?$")
# 臨床の集団・診断・治療・薬の研究は使わない（SPEC）。調べた人・題・一文に当て、英字は小文字で
# 比べる。除外カテゴリの言葉（blocked_keywords.yaml）も同じに当てる。treatment・健康は入れない
# （R2-19）
CLINICAL_WORDS = (
    "患者",
    "診断",
    "うつ病",
    "治療",
    "服薬",
    "薬物療法",
    "臨床",
    "patient",
    "clinical",
    "diagnos",
    "depress",
    "therapy",
)
CLINICAL_FIELDS = ("population_ja", "title", "claim_ja")
CLINICAL = "臨床"  # clinical_hit が臨床の言葉に当たったときのカテゴリ（ほかは除外カテゴリの名前）
# 形式 S の出典の言い方（研究の強さ。R2-33）。ここに無い組は source_label と同じ
STRENGTH_FORMS = {
    ("association", "meta_analysis"): (
        "{who}による、関係を調べた多くの研究をまとめた分析（{year}年）"
    ),
    ("association", "survey"): "{who}の、関係を調べた調査（{year}年）",
    ("association", "longitudinal"): "{who}の、同じ人を長く追いかけて関係を調べた調査（{year}年）",
    ("intervention", "experiment"): "{who}が、組に分けて試した実験（{year}年）",
    ("intervention", "field_experiment"): "{who}が、職場などで組に分けて試した実験（{year}年）",
    ("intervention", "meta_analysis"): "{who}による、試した研究を多くまとめた分析（{year}年）",
}
ASCII_WORDS = re.compile(r"[A-Za-z]")
# 限界と調べた人は、台本の決まった形にそのまま入る（「ただ、この研究は、{限界}。」
# 「この研究で調べたのは、{調べた人}です。」）。その形で読めるように書く
LIMITS_HEAD = re.compile(
    r"^(?:ただし?|しかし|でも|なお|とはいえ|一方)|^(?:この|その)(?:研究|調査|実験|論文|分析)"
)
POLITE_END = re.compile(r"(?:ません|ます|です|でした|ました)$")
POP_END = re.compile(r"(?:です|でした|だ)$")


class FindingsError(ValueError):
    pass


def finding_roles(fmt: str) -> set[str]:
    """研究の一文を渡す章（形式 S は study・coping_work・coping・coping_extra、ほかは
    FINDING_ROLES）。"""
    return set(S_FINDING_ROLES if fmt == "S" else FINDING_ROLES)


def allowed_findings(role: str, fmt: str, used: set[str], offered: set[str]) -> set[str]:
    """台本の章で指せる研究（前の章で使った研究と、この章に渡した研究）。渡さない章は空。"""
    return set(used) | set(offered) if role in finding_roles(fmt) else set()


def _field(row: Any, key: str) -> str:
    """dict・Finding の row()・SSD の行（sqlite3.Row）から、列の値を文字で（無い列は空）。"""
    try:
        value = row[key]
    except (KeyError, IndexError):
        return ""
    return str(value or "")


def clinical_hit(row: Mapping[str, Any], blocked: dict[str, list[str]]) -> tuple[str, str] | None:
    """調べた人・題・一文に臨床の言葉か除外カテゴリの言葉があれば、（カテゴリ, 言葉）を返す。

    臨床の言葉のカテゴリは CLINICAL（「臨床」）、除外カテゴリの言葉は blocked_keywords.yaml の
    カテゴリの名前（「お金の判断」など）。
    """
    for col in CLINICAL_FIELDS:
        text = _field(row, col)
        low = text.lower()
        for word in CLINICAL_WORDS:
            if word in low:
                return CLINICAL, word
        if hit := keyword_block(text, blocked):
            return hit
    return None


def _source_label(who: str, design: str, year: str) -> str:
    word = DESIGNS.get(design, "研究")
    if design == "theory":
        return f"{who}が示した{word}（{year}年）"
    if design == "meta_analysis":
        return f"{who}による、{word}（{year}年）"
    if design == "review":
        return f"{who}による{word}（{year}年）"
    return f"{who}の{word}（{year}年）"


def strength_label(row: Mapping[str, Any]) -> str:
    """形式 S の出典の言い方。use と design から研究の強さを入れる（R2-33）。

    例「…による、関係を調べた多くの研究をまとめた分析（2017年）」「…が、組に分けて試した実験
    （2020年）」。ほかの組（考え方・まとめ・use の無い古い行など）は source_label と同じ。
    text_sha には入れない（A〜D の台本と、企画のあとの確かめは今のまま）。
    """
    who = _field(row, "affiliation_ja") or _field(row, "authors_ja")
    design, year = _field(row, "design"), _field(row, "year")
    form = STRENGTH_FORMS.get((_field(row, "use"), design))
    return form.format(who=who, year=year) if form else _source_label(who, design, year)


# authors_ja に付いた、表記の確かめのメモ（「（漢字表記は要確認）」）の言葉
NAME_UNCHECKED = "要確認"
# 国の名前の付いた所属（「西南大学（中国）」「コムサッツ大学（パキスタン）など」）
_PLACE_COUNTRY = re.compile(r"(?P<name>[^（）]+)（(?P<country>[^（）]+)）(?P<etc>など)?")


def published_by(row: Mapping[str, Any]) -> str:
    """形式 S の語りで、研究を発表した所・人・年を言う文（台帳の所属・著者・年からコードが作る）。

    例「エラスムス大学ロッテルダムなどのデルクスらが、2025年に発表した」。語りでは「ものだ。」を
    続ける。所属に付いた国の名前は前に出す（「中国の西南大学のレイらが、…」）。所属が空なら著者
    だけ、著者が空なら「〇〇大学の研究者が」。年か、所属と著者の両方が空なら空の文字。著者の表記に
    確かめのメモ（「（漢字表記は要確認）」）が付いた行も空（その研究は、人の名前を読まない一つの文で
    話す。s_marks.how_ready）。
    """
    who = _field(row, "authors_ja").strip()
    if NAME_UNCHECKED in who:
        return ""
    place, year = _field(row, "affiliation_ja").strip(), _field(row, "year").strip()
    if m := _PLACE_COUNTRY.fullmatch(place):
        place = f"{m['country']}の{m['name']}{m['etc'] or ''}"
    if not year or not (who or place):
        return ""
    who = who or "研究者"
    return f"{f'{place}の' if place else ''}{who}が、{year}年に発表した"


@dataclass(frozen=True)
class Finding:
    finding_id: str
    themes: tuple[str, ...]
    claim_ja: str
    limits_ja: str
    effect_ja: str
    design: str
    use: str
    approach: str
    target: str
    population_ja: str
    country: str
    affiliation_ja: str
    authors_ja: str
    authors: str
    year: str
    title: str
    journal: str
    volume: str
    issue: str
    pages: str
    doi: str
    url: str
    license: str
    replication: str
    replication_note: str
    retraction_checked_at: str
    verified_from: str
    checked_by: str
    checked_at: str
    status: str
    note: str

    @property
    def usable(self) -> bool:
        """台本で使えるか（verified・本文で確かめた・取り下げを確かめた・再現しなかったものでない）。"""
        return (
            self.status in USABLE_STATUSES
            and self.verified_from == "full_text"
            and bool(self.retraction_checked_at)
            and self.replication != "failed"
        )

    @property
    def human_verified(self) -> bool:
        """オーナーか任せた確かめが本文で確かめたか（verified。AI だけが確かめた行は、回で使ったら
        承認の前にオーナーか任せた確かめが確かめる）。"""
        return self.status == "verified"

    def source_label(self) -> str:
        """語りで言う出典（「ハーバード大学などの調査（2023年）」「ボリーノらが示した考え方（2015年）」）。

        考え方・まとめ・メタ分析を「〇〇大学の」でつなぐと、大学の公式の考えや、まとめた研究が
        全部その大学のもののように聞こえるので、「が示した」「による」でつなぐ。
        """
        return _source_label(self.affiliation_ja or self.authors_ja, self.design, self.year)

    def citation(self) -> str:
        """説明欄の書誌（著者 (年). 題. 雑誌, 巻(号), ページ. DOI）。"""
        vol = self.volume + (f"({self.issue})" if self.issue else "")
        parts = [f"{self.authors} ({self.year}). {self.title}."]
        if self.journal:
            parts.append(
                f"{self.journal}"
                + (f", {vol}" if vol else "")
                + (f", {self.pages}" if self.pages else "")
                + "."
            )
        parts.append(f"https://doi.org/{self.doi}" if self.doi else self.url)
        return " ".join(p for p in parts if p)

    def text_sha(self) -> str:
        """台本と判定役に渡る文（一文・限界・出典・調べた人・効果）の指紋。

        企画のあとで変われば人の確認を立てる。
        """
        body = "\n".join(
            [self.claim_ja, self.limits_ja, self.source_label(), self.population_ja, self.effect_ja]
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]

    def row(self) -> dict[str, Any]:
        out = {c: getattr(self, c) for c in COLUMNS}
        out["themes"] = ";".join(self.themes)
        return out


def read_themes(config_dir: Path) -> set[str]:
    """テーマの語（config_dir の themes.yaml）。無い・空なら空（テーマの語は確かめない）。"""
    path = config_dir / "themes.yaml"
    if not path.exists():
        return set()
    return set((yaml.safe_load(path.read_text("utf-8")) or {}).get("themes") or [])


def read_blocked(config_dir: Path) -> dict[str, list[str]]:
    """除外カテゴリの言葉（blocked_keywords.yaml）。無ければ臨床の言葉だけで見る（空）。

    読めなければ FindingsError（的の一覧の読み込みも同じものを使う）。
    """
    if not (config_dir / "blocked_keywords.yaml").exists():
        return {}
    try:
        return load_blocked_keywords(config_dir)
    except (OSError, KeyError, TypeError, AttributeError, yaml.YAMLError) as e:
        raise FindingsError(f"blocked_keywords.yaml を読めない（{type(e).__name__}）") from e


def _day(text: str, today: date) -> date | None:
    """2026-11-05 の形の、ありうる日付（先の日付でない）。"""
    if not DATE.match(text):
        return None
    try:
        d = date.fromisoformat(text)
    except ValueError:
        return None
    return d if d <= today else None


def read_findings(config_dir: Path) -> list[Finding]:
    """config/findings.csv を読む。決まりに合わない行が1つでもあれば、全部を止める。"""
    path = config_dir / FINDINGS_FILE
    if not path.exists():
        return []
    known = read_themes(config_dir)
    blocked = read_blocked(config_dir)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = list(reader.fieldnames or [])
        if cols != COLUMNS:
            raise FindingsError(f"{path.name} の列は {','.join(COLUMNS)} にしてください")
        rows = list(reader)
    out, problems, seen = [], [], set()
    today = date.today()
    for line, r in enumerate(rows, start=2):
        v = {c: (r.get(c) or "").strip() for c in COLUMNS}
        if not any(v.values()):
            continue
        where = f"{line}行目"
        # 台本では「{{finding:ID}}。」と後ろに「。」が付くので、一文の終わりの「。」は外す
        v["claim_ja"] = v["claim_ja"].rstrip("。．.").rstrip()
        # 限界も「ただ、この研究は、{{finding_limits:ID}}。」と差し込むので、終わりの「。」は外す
        v["limits_ja"] = v["limits_ja"].rstrip("。．.").rstrip()
        v["population_ja"] = v["population_ja"].rstrip("。．.").rstrip()
        # DOI は https://doi.org/ や doi: を付けて写しがちなので、10. で始まる形にそろえる
        v["doi"] = DOI_PREFIX.sub("", v["doi"]).strip()
        fid = v["finding_id"]
        if not ID.match(fid):
            problems.append(f"{where}：finding_id は FN- で始める（{fid}）")
        if fid in seen:
            problems.append(f"{where}：{fid} が重なっている")
        seen.add(fid)
        themes = tuple(t.strip() for t in re.split(r"[;；]", v["themes"]) if t.strip())
        if not themes:
            problems.append(f"{where}：themes が空")
        if known and (bad := [t for t in themes if t not in known]):
            problems.append(f"{where}：themes.yaml に無いテーマ（{'・'.join(bad)}）")
        claim, limits = v["claim_ja"], v["limits_ja"]
        if not claim:
            problems.append(f"{where}：claim_ja（研究の一文）が空")
        elif len(claim) > CLAIM_MAX:
            problems.append(f"{where}：claim_ja が長い（{len(claim)}字。{CLAIM_MAX}字まで）")
        elif re.search(r"[。．！？!?]", claim):
            problems.append(f"{where}：claim_ja は1文で書く（途中に「。」を入れない）")
        if m := OVERCLAIM.search(claim) or CLAIM_OVERCLAIM.search(claim):
            problems.append(f"{where}：claim_ja に「{m.group(0)}」のような言いすぎを書かない")
        elif v["use"] != "intervention" and (m := CAUSAL.search(claim)):
            problems.append(
                f"{where}：claim_ja の「{m.group(0)}」：試して確かめた研究（use が intervention）"
                "でなければ、関係を原因とは書かない（「〜な人ほど、〜な傾向がありました」のように書く）"
            )
        if re.search(r"[。．！？!?]", limits):
            problems.append(f"{where}：limits_ja は1文で書く（途中に「。」を入れない）")
        if limits and LIMITS_HEAD.search(limits):
            problems.append(
                f"{where}：limits_ja は「ただ、この研究は、」に続くので、ただ・しかし・この研究で"
                "始めない"
            )
        if limits and not POLITE_END.search(limits):
            problems.append(
                f"{where}：limits_ja は「〜ません」「〜です」のような丁寧な形で終える"
                "（台本では「ただ、この研究は、〜。」に入る）"
            )
        pop = v["population_ja"]
        if re.search(r"[。．！？!?]", pop):
            problems.append(
                f"{where}：population_ja は短い名詞の形で書く（途中に「。」を入れない）"
            )
        if pop and POP_END.search(pop) and v["design"] != "theory":
            problems.append(
                f"{where}：population_ja は「です」を付けずに書く"
                "（台本では「この研究で調べたのは、〜です。」に入る）"
            )
        if m := OVERCLAIM.search(limits.replace("必ずしも", "")):
            problems.append(
                f"{where}：limits_ja に「{m.group(0)}」を書かない"
                "（「〜とまでは言えません」「〜かは分かっていません」のように書く）"
            )
        for col, text in (("claim_ja", claim), ("limits_ja", limits), ("population_ja", pop)):
            if len(ASCII_WORDS.findall(text)) > len(text) * 0.3:
                problems.append(f"{where}：{col} は自分の日本語で書く（論文の文を写さない。D-034）")
        for col, most in (
            ("limits_ja", LIMITS_MAX),
            ("population_ja", POPULATION_MAX),
            ("replication_note", NOTE_MAX),
            ("note", NOTE_MAX),
        ):
            if len(v[col]) > most:
                problems.append(
                    f"{where}：{col} が長い（{len(v[col])}字。{most}字まで。"
                    "論文の文を貼らず、自分の言葉で短く書く）"
                )
        for col, allowed in (
            ("design", tuple(DESIGNS)),
            ("use", USES),
            ("approach", APPROACHES),
            ("replication", REPLICATION),
            ("effect_ja", EFFECTS),
            ("verified_from", VERIFIED_FROM),
            ("status", STATUSES),
            ("license", LICENSES),
        ):
            if v[col] not in allowed:
                problems.append(
                    f"{where}：{col} は {'・'.join(a or '空' for a in allowed)} のどれか"
                )
        if not TARGET_KEY.match(v["target"]):
            problems.append(
                f"{where}：target は英小文字で始め、英小文字・数字・_ だけで書く的の鍵"
                f"（after_work_mind の形。空は的なし。{v['target']}）"
            )
        if v["use"] == "intervention" and v["design"] not in INTERVENTION_DESIGNS:
            problems.append(
                f"{where}：use を intervention（試して確かめた研究）にできるのは、design が "
                f"{'・'.join(sorted(INTERVENTION_DESIGNS))} の行だけ"
            )
        if (v["use"] == "intervention" or v["approach"] or v["target"]) and (
            hit := clinical_hit(v, blocked)
        ):
            category, word = hit
            what = (
                f"臨床の集団・診断・治療の研究（「{word}」）"
                if category == CLINICAL
                else f"除外カテゴリ『{category}』の言葉（「{word}」）がある研究"
            )
            problems.append(
                f"{where}：{what}は、試して確かめた研究（intervention）にも、"
                "手の種類（approach）・的（target）の付いた行にもしない"
            )
        if not re.fullmatch(r"[0-9]{4}", v["year"]) or not 1800 <= int(v["year"]) <= today.year:
            problems.append(f"{where}：year は西暦4桁（半角の数字）")
        for col in ("authors", "title"):
            if not v[col]:
                problems.append(f"{where}：{col} が空")
        if not (v["doi"] or v["url"]):
            problems.append(f"{where}：doi か url が要る")
        if v["doi"] and not DOI.match(v["doi"]):
            problems.append(f"{where}：doi は 10. で始まる形（10.1002/job.635 など）")
        if v["url"] and not re.match(r"https://\S+$", v["url"]):
            problems.append(f"{where}：url は https:// で始まる形")
        if not (v["affiliation_ja"] or v["authors_ja"]):
            problems.append(f"{where}：affiliation_ja か authors_ja（語りで言う名前）が要る")
        if v["replication"] in ("mixed", "not_tested") and not limits:
            problems.append(f"{where}：追試がまちまち・まだの研究は limits_ja（限界）を書く")
        if v["status"] == "ai_checked" and v["license"] not in OPEN_LICENSES:
            problems.append(
                f"{where}：AI が確かめた行（ai_checked）にできるのは CC BY・CC0 の論文だけ"
                "（有料の論文は人が本文を読んで verified にする）"
            )
        if (
            v["status"] == "verified"
            and v["checked_by"] == DELEGATED_CHECKER
            and v["license"] not in OPEN_LICENSES
        ):
            # 任せた確かめ（クラウドの Opus）は CC BY・CC0 でない論文の本文も要旨も読まない（D-034）
            problems.append(
                f"{where}：任せた確かめ（{DELEGATED_CHECKER}）の verified にできるのは"
                " CC BY・CC0 の論文だけ（ほかの論文はオーナーが本文を読んで確かめる）"
            )
        if v["status"] in USABLE_STATUSES:
            if v["verified_from"] != "full_text":
                problems.append(
                    f"{where}：verified にできるのは本文（結果の節）で確かめた行だけ"
                    "（要旨・発表文だけなら draft のまま）"
                )
            if v["replication"] == "failed":
                problems.append(f"{where}：追試で再現しなかった研究は使わない（draft にする）")
            if v["replication"] in ("replicated", "mixed") and not v["replication_note"]:
                problems.append(
                    f"{where}：replication_note（追試・メタ分析をどこで確かめたか）を書く"
                )
            if not v["population_ja"]:
                problems.append(
                    f"{where}：population_ja（調べた人。考え方の論文なら「人を調べた研究ではない」）"
                    "が要る"
                )
            checked = _day(v["checked_at"], today)
            if not v["checked_by"] or checked is None:
                problems.append(
                    f"{where}：checked_by と checked_at（2026-11-05 の形。先の日付は不可）が要る"
                )
            retracted = _day(v["retraction_checked_at"], today)
            if retracted is None:
                problems.append(
                    f"{where}：retraction_checked_at（取り下げを確かめた日。2026-11-05 の形。"
                    "先の日付は不可）が要る"
                )
            elif v["year"].isdigit() and retracted.year < int(v["year"]):
                problems.append(
                    f"{where}：retraction_checked_at が論文の年より前（論文が出たあとに確かめる）"
                )
        out.append(Finding(**{**v, "themes": themes}))
    if problems:
        raise FindingsError(f"{path.name} に問題があります：" + "、".join(problems))
    return out


SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS findings (
    finding_id TEXT PRIMARY KEY,
    themes TEXT NOT NULL,
    usable INTEGER NOT NULL,
    text_sha TEXT NOT NULL,
    source_label TEXT NOT NULL,
    citation TEXT NOT NULL,
"""
    + ",\n".join(f"    {c} TEXT" for c in COLUMNS if c not in ("finding_id", "themes"))
    + "\n);\n"
)


def build_findings(conn: sqlite3.Connection, findings: list[Finding]) -> int:
    """SSD の findings 表を作り直す（台帳を正とする。消した行は表からも消える）。"""
    cols = ["finding_id", "themes", "usable", "text_sha", "source_label", "citation"] + [
        c for c in COLUMNS if c not in ("finding_id", "themes")
    ]
    with conn:
        conn.execute("DROP TABLE IF EXISTS findings")
        conn.executescript(SCHEMA)
        conn.executemany(
            f"INSERT INTO findings({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            [
                [
                    f.finding_id,
                    ";".join(f.themes),
                    int(f.usable),
                    f.text_sha(),
                    f.source_label(),
                    f.citation(),
                ]
                + [getattr(f, c) for c in COLUMNS if c not in ("finding_id", "themes")]
                for f in findings
            ],
        )
    return len(findings)


def _has_table(conn: sqlite3.Connection) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'findings'"
        ).fetchone()
    )


def load_findings(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids or not _has_table(conn):
        return {}
    marks = ",".join("?" for _ in ids)
    return {
        r["finding_id"]: dict(r)
        for r in conn.execute(f"SELECT * FROM findings WHERE finding_id IN ({marks})", ids)
    }


def findings_for(conn: sqlite3.Connection, themes: list[str]) -> list[str]:
    """テーマが重なる、台本で使える研究の一文（ID 順）。"""
    if not themes or not _has_table(conn):
        return []
    want = set(themes)
    rows = conn.execute(
        "SELECT finding_id, themes FROM findings WHERE usable = 1 ORDER BY finding_id"
    ).fetchall()
    return [r[0] for r in rows if want & set(r[1].split(";"))]


def paper_of(row: Mapping[str, Any]) -> str:
    """どの論文から書いた行かを見分ける鍵：DOI、無ければ URL、どちらも無ければ行の ID。"""
    return str(row["doi"] or row["url"] or row["finding_id"]).strip().lower()


def same_paper(conn: sqlite3.Connection, ids: Collection[str]) -> set[str]:
    """ids の行と、同じ論文から書いたほかの行の ID。1 本の動画で同じ論文を二度紹介しないために
    使う（「〜らが、〜年に発表したものだ」が二度出ると、別の研究のように聞こえる）。"""
    if not ids or not _has_table(conn):
        return set(ids)
    rows = conn.execute("SELECT finding_id, doi, url FROM findings").fetchall()
    papers = {paper_of(r) for r in rows if r["finding_id"] in ids}
    return set(ids) | {r["finding_id"] for r in rows if paper_of(r) in papers}


def finding_shas(conn: sqlite3.Connection, ids: list[str]) -> dict[str, str]:
    return {fid: r["text_sha"] for fid, r in load_findings(conn, list(dict.fromkeys(ids))).items()}
