"""「なぜ」の回の台本のファイル（config/whys/（名前）.md）を読む。書き方は docs/why_flow.md。

頭（YAML）に「なぜ」の一文・題名の案・声で読む数・置いた仮定などを、本文に章と段落を書く。
本文がまだ無いファイルは、題名を選んでもらう前のもの（chapters が空）。

ここでは形だけを見る。数・昔の人の言葉・話し方の確かめは koten.why.checks。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from koten.script.graphs import NAMES as GRAPH_NAMES
from koten.script.graphs import parse_graph
from koten.why.numbers import Number, NumberError, read_numbers

WHYS_DIR = "whys"
NAME = re.compile(r"[a-z][a-z0-9-]*$")
# 段の名前 → 章の役（台本の並びもこの順。ただし理由と推定は、どちらが先でもよい。
# ほんとうか・理由・推定・言葉は 1 章より多くてよい）
STAGES = {
    "なぜ": "why",
    "ほんとうか": "truth",
    "理由": "reason",
    "推定": "guess",
    "言葉": "words",
    "明日ひとつ": "tomorrow",
    "答え": "close",
}
STAGE_NAMES = {role: name for name, role in STAGES.items()}
OPTIONAL = frozenset({"guess"})  # 「時には推定を混ぜて」（2026-12-30 オーナー）：無い回もある
ONCE = frozenset({"why", "tomorrow", "close"})
CAT_HEAD = "猫："
ITEM = re.compile(r"> ?(?P<label>[^：:\s]{1,4})：(?P<text>.+)$")
# 画面の文字の種類。グラフは台帳の比べる記号、研究は台帳の ID だけを書く（文は build が作る）
ITEM_KINDS = {
    "数字": "figure",
    "グラフ": "chart",
    **{name: shape for shape, name in GRAPH_NAMES.items()},  # いくつかの統計を 1 枚にまとめるグラフ
    "計算": "calc",
    "推定": "guess",
    "研究": "finding",
    "出来事": "fact",
    "言葉": "words",
    "注": "note",
    "出典": "source",
    "問い": "question",
    "答え": "answer",
    "提案": "proposal",
}
CHART = re.compile(r"[a-z][a-z0-9_]*@\d{4}~\d{4}$")
STUDY = re.compile(r"FN-[A-Za-z0-9-]+$")
SAYING = re.compile(r"\{\{saying:([^{}]+)\}\}$")
KEYS = frozenset(
    "worry persona people theme question answer titles title proposals numbers plain speech words"
    " thumbs feel viewer comment".split()
)
NEEDED = ("worry", "persona", "theme", "question", "titles")
TITLES = 3
GETS = 3  # 見る人が得るものは、大事な順に三つまで
OTHER_PERSON = re.compile(r"[B-Z]さん")  # 例え話の人物（Aさん）のほかに、話に出てくる人の呼び名
WHY_FORM = re.compile("なぜ|どうして")


class WhyError(ValueError):
    pass


@dataclass(frozen=True)
class Item:
    kind: str
    text: str


@dataclass(frozen=True)
class Para:
    kind: str  # talk（語り）・cat（黒い猫）・quote（昔の人の言葉）
    text: str
    items: tuple[Item, ...] = ()


@dataclass(frozen=True)
class Chapter:
    role: str
    title: str
    paras: tuple[Para, ...]

    @property
    def stage(self) -> str:
        return STAGE_NAMES[self.role]


@dataclass(frozen=True)
class Agreed:
    """オーナーの返事：中身と、答えた人・日（まだなら by が空）。"""

    text: str
    by: str = ""
    at: str = ""


@dataclass(frozen=True)
class Viewer:
    """見る人が得るもの。本文を書く前に、見る人の言葉で決める（2027-01-01 オーナー）。"""

    before: str = ""  # 見る前の考え
    after: str = ""  # 見たあとの考え
    gets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Why:
    name: str
    worry: str
    persona: str
    theme: tuple[str, ...]
    question: str
    answer: str
    titles: tuple[str, ...]
    title: Agreed  # オーナーが選んだ題名（まだなら空）
    proposals: tuple[Agreed, ...]
    numbers: dict[str, Number]
    plain: dict[str, str]  # 記号にしない数の言い方 → 理由
    speech: tuple[str, ...]  # 例え話の中の台詞
    words: str  # 昔の人の文の抜き書きのファイル（config/whys からの名前）
    thumbs: tuple[str, ...]
    feel: str
    comment: str
    chapters: tuple[Chapter, ...] = field(default=())
    people: dict[str, str] = field(default_factory=dict)  # Aさんのほかの人の呼び名 → どんな人か
    viewer: Viewer = field(default=Viewer())


def whys_dir(config_dir: Path) -> Path:
    return config_dir / WHYS_DIR


def why_path(config_dir: Path, name: str) -> Path:
    if not NAME.match(name):
        raise WhyError(f"名前は英小文字・数字・- で書く（{name}）")
    return whys_dir(config_dir) / f"{name}.md"


def why_names(config_dir: Path) -> list[str]:
    return sorted(p.stem for p in whys_dir(config_dir).glob("*.md") if NAME.match(p.stem))


def read_why(config_dir: Path, name: str) -> Why:
    path = why_path(config_dir, name)
    if not path.exists():
        raise WhyError(f"{path} がありません")
    return parse_why(name, path.read_text("utf-8"))


def _texts(raw: Any) -> tuple[str, ...]:
    rows = raw if isinstance(raw, list) else [raw] if raw else []
    return tuple(str(x).strip() for x in rows if str(x).strip())


def people_line(people: Mapping[str, str]) -> str:
    """話に出てくる、ほかの人の説明（判定役と、画面の場面を書く役に渡す 1 行）。"""
    return "・".join(f"{name}（{who}）" for name, who in people.items())


def _viewer(raw: Any) -> Viewer | None:
    """見る人が得るものの欄を読む。足りない所や、知らない欄があれば None。"""
    if not isinstance(raw, dict) or set(raw) != {"before", "after", "gets"}:
        return None
    before, after = (str(raw[k] or "").strip() for k in ("before", "after"))
    gets = _texts(raw["gets"])
    return Viewer(before, after, gets) if before and after and 0 < len(gets) <= GETS else None


def _agreed(text: str, raw: Mapping[str, Any]) -> Agreed:
    return Agreed(text, str(raw.get("by") or "").strip(), str(raw.get("at") or "").strip())


def parse_why(name: str, text: str) -> Why:
    """形の問題は、全部をまとめて WhyError にする。"""
    m = re.match(r"---\n(.*?)\n---\n?(.*)\Z", text, re.S)
    if m is None:
        raise WhyError(f"{name}：頭（--- で囲んだ YAML）がありません")
    try:
        head = yaml.safe_load(m[1])
    except yaml.YAMLError as e:
        raise WhyError(f"{name}：頭の YAML を読めない（{e}）") from e
    if not isinstance(head, dict):
        raise WhyError(f"{name}：頭は「鍵: 値」の並びで書く")
    bad = [f"知らない鍵：{k}" for k in head if k not in KEYS]
    bad += [f"{k} が無い" for k in NEEDED if not head.get(k)]
    titles = _texts(head.get("titles"))
    if titles and len(titles) != TITLES:
        bad.append(f"題名の案は {TITLES} つ（いま {len(titles)}）")
    elif titles and not 2 <= sum(bool(WHY_FORM.search(t)) for t in titles) < TITLES:
        bad.append("題名の案は、「なぜ〜のか」の形を 2 つと、別の形を 1 つ")
    title = Agreed("")
    picked = head.get("title") or {}
    if picked:
        n = picked.get("pick") if isinstance(picked, dict) else None
        if n not in range(1, len(titles) + 1):
            bad.append("title は {pick: 案の番号, by: 選んだ人, at: 日} の形で書く")
        else:
            title = _agreed(titles[n - 1], picked)
    proposals = []
    for row in head.get("proposals") or []:
        if not isinstance(row, dict) or not str(row.get("text") or "").strip():
            bad.append("proposals の 1 行は {text: 中身, by: 確かめた人, at: 日} の形で書く")
        else:
            proposals.append(_agreed(str(row["text"]).strip(), row))
    try:
        numbers = read_numbers(head.get("numbers"))
    except NumberError as e:
        numbers = {}
        bad.append(f"numbers：{e}")
    plain = head.get("plain") or {}
    if not isinstance(plain, dict) or not all(str(v or "").strip() for v in plain.values()):
        bad.append("plain は「言い方: 理由」の並びで書く")
        plain = {}
    people = head.get("people") or {}
    if not isinstance(people, dict) or not all(
        OTHER_PERSON.fullmatch(str(k)) and str(v or "").strip() for k, v in people.items()
    ):
        bad.append("people は「Bさん: どんな人か」の並びで書く（本当にいそうな名前を付けない）")
        people = {}
    chapters, body_bad = _parse_body(m[2])
    bad += body_bad
    viewer = _viewer(head.get("viewer"))
    if viewer is None and (chapters or "viewer" in head):
        bad.append(
            "viewer に、見る前（before）・見たあと（after）・得るもの（gets。三つまで）を書く"
        )
    if chapters:
        bad += _order_problems(chapters)
        bad += [f"{k} が無い" for k in ("answer", "comment", "feel") if not head.get(k)]
    if bad:
        raise WhyError(f"{name}：" + "／".join(bad))
    return Why(
        name=name,
        worry=str(head["worry"]).strip(),
        persona=str(head["persona"]).strip(),
        theme=_texts(head["theme"]),
        question=str(head["question"]).strip(),
        answer=str(head.get("answer") or "").strip(),
        titles=titles,
        title=title,
        proposals=tuple(proposals),
        numbers=numbers,
        plain={str(k): str(v).strip() for k, v in plain.items()},
        speech=_texts(head.get("speech")),
        words=str(head.get("words") or "").strip(),
        thumbs=_texts(head.get("thumbs")),
        feel=str(head.get("feel") or "").strip(),
        comment=str(head.get("comment") or "").strip(),
        chapters=tuple(chapters),
        people={str(k): str(v).strip() for k, v in people.items()},
        viewer=viewer or Viewer(),
    )


def _parse_body(body: str) -> tuple[list[Chapter], list[str]]:
    chapters: list[Chapter] = []
    bad: list[str] = []
    paras: list[Para] = []
    head: tuple[str, str] | None = None

    def close() -> None:
        if head:
            chapters.append(Chapter(head[0], head[1], tuple(paras)))
            if not paras:
                bad.append(f"章「{head[1]}」に段落が無い")

    for line in re.sub(r"<!--.*?-->", "", body, flags=re.S).splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("## "):
            close()
            stage, _, title = line[3:].partition("｜")
            role = STAGES.get(stage.strip())
            if role is None or not title.strip():
                bad.append(f"章の頭は「## 段｜章の題」の形で書く（{line}）")
            head, paras = (role or "why", title.strip()), []
        elif head is None:
            bad.append(f"章の頭より前に文がある（{line[:20]}）")
        elif line.startswith(">"):
            m = ITEM.match(line)
            kind = ITEM_KINDS.get(m["label"]) if m else None
            if kind is None:
                bad.append(f"画面の文字は「> 数字：…」の形で書く（{line[:30]}）")
            elif kind == "chart" and not CHART.match(m["text"].strip()):
                bad.append(f"グラフは、比べる統計の記号（系列@年~年）だけを書く（{line[:40]}）")
            elif kind in GRAPH_NAMES and not parse_graph(kind, m["text"]):
                form = f"> {m['label']}：何の数か　名前＝統計の ID・統計の ID／名前＝…"
                bad.append(f"{m['label']}は「{form}」の形で書く（{line[:40]}）")
            elif kind == "finding" and not STUDY.match(m["text"].strip()):
                bad.append(f"研究は、研究の一覧の番号（FN-…）だけを書く（{line[:40]}）")
            elif not paras or paras[-1].kind == "cat":
                bad.append(f"画面の文字は、語りの段落のすぐ下に書く（{line[:30]}）")
            else:
                last = paras[-1]
                paras[-1] = Para(last.kind, last.text, (*last.items, Item(kind, m["text"].strip())))
        elif line.startswith(CAT_HEAD):
            paras.append(Para("cat", line.removeprefix(CAT_HEAD).strip()))
        else:
            paras.append(Para("quote" if SAYING.fullmatch(line) else "talk", line))
    close()
    return chapters, bad


def _order_problems(chapters: list[Chapter]) -> list[str]:
    """段の順：七つの段が、この順に、足りない段なく並ぶ（推定は無くてもよい）。

    理由と推定は、どちらが先でもよい（推定のあとに残った疑問に、別の理由で答える回がある）。
    """
    roles = [c.role for c in chapters]
    order = list(STAGES.values())
    rank = {**{r: i for i, r in enumerate(order)}, "guess": order.index("reason")}
    out = []
    if roles != sorted(roles, key=lambda r: rank[r]):
        out.append(
            "段の順は「なぜ・ほんとうか・理由・推定・言葉・明日ひとつ・答え」"
            "（理由と推定は、どちらが先でもよい）"
        )
    out += [
        f"「{STAGE_NAMES[r]}」の段が無い" for r in order if r not in roles and r not in OPTIONAL
    ]
    out += [f"「{STAGE_NAMES[r]}」の段は 1 章だけ" for r in ONCE if roles.count(r) > 1]
    return out
