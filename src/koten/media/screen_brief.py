"""画面ごとに入れる要素の一覧（2026-12-28 オーナー「基本的に画面はchatgptに作ってもらうので、
含めるべき要素を言ってくれれば良いです」）。

- 台本の順に、画面 1 枚ごとの時刻・語り・文字を並べる（build_screens）。文字（数字・引用・出典）は、
  台本の記号に DB の値を差し込んだものだけで、AI には書かせない
- 語りだけ・数字・答え・まとめの画面は「場面：おまかせ」と書き、たとえの場面を ChatGPT に考えて
  もらう（leave_open。2026-12-29 オーナー「はい」）
- 研究・提案・昔の人・物語の画面の場面と必ず描く物、くり返し出る人の姿は AI が書く（describe）。
  使えない答えの画面は空のまま残し、注意に出す
- docs/screens/<回>.md に書く（to_markdown）。オーナーが、枠の中を ChatGPT に貼る。同じ一覧を、
  プログラムが読む形でも残す（koten.visuals.screens）
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Any

from koten.llm import ChatLLM, LLMError, fill, load_prompt, parse_json_object
from koten.media.model import CardSpec, VoiceManifest
from koten.sayings import ID as SAYING_ID
from koten.script.graphs import CHANGE, change_text
from koten.script.placeholders import (
    FINDING_KINDS,
    PROPOSAL_KINDS,
    REF_KINDS,
    SENJIN_KINDS,
    STORY_KINDS,
    marks,
)
from koten.script.s_layers import ANSWER_HEAD, PROPOSAL_HEAD
from koten.script.s_marks import story_marks
from koten.visuals.cards import line_chart_values, screen_notes, stat_source
from koten.visuals.shots import HOLD_CARD, LISTENER_KIND

if TYPE_CHECKING:
    from koten.script.data import EpisodeData

PROMPT = "s_screens_v4"
HEAD_FILE = "screens_head.txt"  # templates の下。ChatGPT にはじめに貼る文
MIN_TALK = 14.0  # 文字の無い画面を出す短いほうの秒数。オーナーが 1 枚ずつ頼むので、枚数を抑える
MIN_TEXT = 8.0  # 文字のある画面を出す短いほうの秒数。足りなければ、すぐあとの語りの文まで出し続ける
SHORT_TALK = 5.0  # 章の題のすぐあとの語りがこれより短ければ、次の文字の画面と 1 枚にする
RETRIES = 1
SCENE_MIN, SCENE_MAX = 8, 100
ITEMS_MAX, ITEM_LEN = 5, 24
LOOK_MIN, LOOK_MAX = 4, 60  # くり返し出る人の姿（髪・服）の字数
TALK = "語りだけ"
OPEN = "おまかせ"  # 場面を ChatGPT に任せる画面の「場面」の行
WRITE = "場面を書く"  # AI が場面を書く画面（AI に渡す一覧でだけ使う）
OPEN_KINDS = frozenset({TALK, "数字", "昔と今の数字", "問い", "答え", "まとめ"})
# 語りだけの画面でも、この記号のある段落と物語の章は、事実・研究・昔の人・作品の話なので、場面を書く
TOLD_KINDS = frozenset(
    ("fact", "quote", "quote_ja", "source", "author", "title", *REF_KINDS)
    + (*FINDING_KINDS, *SENJIN_KINDS, *PROPOSAL_KINDS, *STORY_KINDS)
)
_ASIDE = re.compile("私|あなた")  # おわりの章で、語り手か見る人の話に移った段落
_WRITTEN = re.compile(r"[0-9０-９%％「」『』]")  # 絵の中に字や数を描かせる書き方

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "people": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "look": {"type": "string"}},
                "required": ["name", "look"],
                "additionalProperties": False,
            },
        },
        "screens": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "scene": {"type": "string"},
                    "items": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["n", "scene", "items"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["people", "screens"],
    "additionalProperties": False,
}


TITLE_HEAD = "章の題："


@dataclass
class Screen:
    n: int
    chapter: str  # 章の題
    kind: str  # 画面の種類
    start: float  # 動画の頭から（声を作る前は、字数からの見積もり）
    seconds: float
    talk: str  # この画面が出ているあいだの語り
    texts: list[str] = field(default_factory=list)  # 画面に出す文字（一字も変えない）
    scene: str = ""
    items: list[str] = field(default_factory=list)
    chapter_id: str = ""
    lines: list[str] = field(default_factory=list)  # 中の文の鍵（段落の ID#何番目の文か）
    title_card: str = ""  # 章の題の段落の ID（題を出す画面だけ）
    text_card: str = ""  # 文字の段落の ID（文字のある画面だけ）


@dataclass(frozen=True)
class _Said:
    """語りの 1 文。"""

    at: float  # 動画の頭から
    text: str
    key: str


def _join(lines: Sequence[_Said]) -> str:
    """語りをつなぐ。句点で終わらない文（歌・引用）のあとは、一字空ける。"""
    out = ""
    for x in lines:
        out += ("　" if out and x.text and out[-1] not in "。！？」　" else "") + x.text
    return out


def _stat_texts(spec: CardSpec) -> tuple[str, list[str]]:
    stat = spec.stat or {}
    unit = str(stat.get("unit") or "")
    notes = [x for x in screen_notes(stat).split("\n") if x]
    if spec.type == "chart":
        number = f"{stat.get('value')}{unit}"
        return "数字", [str(stat.get("label") or ""), number, stat_source(stat), *notes]
    v = line_chart_values(stat)
    ends = (str(stat.get("year1")), str(stat.get("year2")))
    between = "・".join(
        f"{p['label']} {p['value']}{unit}"
        for p in stat.get("points") or []
        if p.get("value") and str(p.get("period")) not in ends
    )
    out = [v["label"], f"{v['p1']}　{v['v1']}{unit}", f"{v['p2']}　{v['v2']}{unit}"]
    if between:
        out.append(f"あいだの年（折れ線の点）：{between}")
    return "昔と今の数字", [*out, v["source"], *notes]


def _graph_texts(stat: Mapping[str, Any]) -> tuple[str, list[str]]:
    """いくつかの統計のグラフ：題・線か棒ごとの数・出典・注。"""
    unit = str(stat["unit"])
    rows = []
    for r in stat["rows"]:
        points = r["points"]
        if stat["shape"] == CHANGE:
            a, b = (x["value"] for x in points)
            body = f"{change_text(a, b, unit)}（{a}{unit} → {b}{unit}）"
        else:
            body = "→ ".join(f"{x['value']}{unit}（{x['label']}）" for x in points)
        rows.append(f"{r['name']}：{body}")
    return "昔と今の数字", [stat["label"], *rows, stat["source"], *stat["notes"]]


def _line_kind(lines: Sequence[Mapping[str, str]]) -> str:
    kinds = {x["kind"] for x in lines}
    for key, name in (
        ("finding", "研究"),
        ("senjin", "昔の人がしたこと"),
        ("stat", "数字"),
        ("story", "物語の紹介"),
        ("words", "昔の人の言葉"),
        ("fact", "出来事"),
    ):
        if key in kinds:
            return name
    texts = [x["text"] for x in lines]
    if any(t.startswith(PROPOSAL_HEAD) for t in texts):
        return "提案"
    answers = sum(t.startswith(ANSWER_HEAD) for t in texts)
    return "まとめ" if answers > 1 else "答え" if answers else "問い"


def card_texts(spec: CardSpec, ref: str = "") -> tuple[str, list[str]]:
    """文字の画面の種類と、出す文字。ref は台本の段落の visual.ref（名言か物語の一節か）。"""
    if spec.type in ("chart", "line_chart"):
        return _stat_texts(spec)
    if spec.type == "graph_card":
        return _graph_texts(spec.stat or {})
    if spec.type == "screen_card":
        return _line_kind(spec.lines), [x["text"] for x in spec.lines if x["text"]]
    lines = "／".join(x.strip() for x in spec.text.split("\n") if x.strip())
    kind, note = "物語の原文", spec.note
    if SAYING_ID.match(ref):  # 名言。最近の人の言葉のカードにだけ「訳は筆者」がある
        kind = "最近の人の言葉" if spec.label else "昔の人の言葉"
        note = note and f"{'元の言葉' if spec.label else '今の言葉'}：{note}"
    return kind, [x for x in (lines, spec.source, spec.label, note) if x]


@dataclass
class _Block:
    """続けて同じ画面になる語り：文字の画面 1 つか、文字の無い続いた段落。"""

    start: float  # 動画の頭から
    chapter_id: str
    chapter: str
    spec: CardSpec | None
    ref: str
    lines: list[_Said]


def _blocks(manifest: VoiceManifest, by: Mapping[str, CardSpec]) -> list[_Block]:
    out: list[_Block] = []
    for ch in manifest.chapters:
        for seg in ch.segments:
            if seg.kind == LISTENER_KIND:
                continue  # 猫の一言のあいだは、前の画面を出したまま
            said = [(x.start, x.display) for x in seg.sentences] or [(seg.start, seg.display)]
            lines = [
                _Said(ch.offset + at, text, f"{seg.seg_id}#{i}")
                for i, (at, text) in enumerate(said)
            ]
            spec = by.get(seg.seg_id)
            last = out[-1] if out else None
            if spec is None and last and last.spec is None and last.chapter_id == ch.chapter_id:
                last.lines += lines
                continue
            ref = str((seg.visual or {}).get("ref") or "")
            out.append(_Block(lines[0].at, ch.chapter_id, ch.title, spec, ref, lines))
    for a, b in zip(out, out[1:], strict=False):  # 読み終わる前に、文字の画面を消さない
        if a.spec is None or a.spec.type == "title_card" or b.spec or a.chapter_id != b.chapter_id:
            continue
        while len(b.lines) > 1 and b.start - a.start < MIN_TEXT:
            a.lines.append(b.lines.pop(0))
            b.start = b.lines[0].at
    return out


def _split(block: _Block, end: float, min_talk: float) -> list[list[_Said]]:
    """文字の無い語りを、文の切れ目で min_talk 秒以上に分ける。足りない終わりは、前に足す。"""
    out: list[list[_Said]] = []
    for line in block.lines:
        if out and line.at - out[-1][0].at < min_talk:
            out[-1].append(line)
        else:
            out.append([line])
    if len(out) > 1 and end - out[-1][0].at < min_talk:
        last = out.pop()
        out[-1] += last
    return out


def build_screens(
    manifest: VoiceManifest, specs: Sequence[CardSpec], *, min_talk: float = MIN_TALK
) -> list[Screen]:
    """台本の順の画面。章の題は、すぐ次の画面の文字に入れる（題だけの画面を頼まない）。文字の画面の
    すぐあとの短い語りは、文字の画面を出したままにする。"""
    blocks = _blocks(manifest, {x.seg_id: x for x in specs})
    ends = [b.start for b in blocks[1:]] + [manifest.total_sec]
    out: list[Screen] = []
    said: list[list[_Said]] = []  # 画面ごとの語り
    title: tuple[float, CardSpec] | None = None  # 次の画面に入れる章の題
    short: list[_Said] = []  # 題のすぐあとの短い語り（次の画面に入れる）
    for block, end in zip(blocks, ends, strict=True):
        spec, length = block.spec, end - block.start
        if spec is not None and spec.type == "title_card":
            title, short = (block.start, spec), []
            continue
        if spec is None and title is None and out and length < HOLD_CARD:
            last = out[-1]
            if last.texts and last.chapter_id == block.chapter_id:
                said[-1] += block.lines
                last.seconds = end - last.start
                continue
        if spec is None and title and length < SHORT_TALK and end < manifest.total_sec:
            short += block.lines
            continue
        kind, texts = card_texts(spec, block.ref) if spec else (TALK, [])
        parts = [block.lines] if spec else _split(block, end, min_talk)
        starts = [part[0].at for part in parts] + [end]
        for i, part in enumerate(parts):
            x = Screen(len(out) + 1, block.chapter, kind, starts[i], 0.0, "", texts)
            x.chapter_id, x.text_card = block.chapter_id, spec.seg_id if spec else ""
            if i == 0 and title:
                x.start, x.title_card = title[0], title[1].seg_id
                x.texts, part = [f"{TITLE_HEAD}{title[1].title}", *texts], short + part
                title, short = None, []
            x.seconds = starts[i + 1] - x.start
            out.append(x)
            said.append(list(part))
    for x, lines in zip(out, said, strict=True):
        x.talk, x.lines = _join(lines), [line.key for line in lines]
    return out


def leave_open(screens: Sequence[Screen], script: Mapping[str, Any], name: str = "") -> None:
    """場面を ChatGPT に任せる画面に「おまかせ」と書く。残りの画面の場面は、describe が書く。

    name は例え話の人物の呼び名。その人が提案を試す所（提案のあとの段落と、おわりの章）は、提案に
    無い行いが絵で足されないように、場面を書く。おわりの章では、名前の出ない段落も、語り手か見る人の
    話に移るまでは、その人の場面の続きである。「なぜ」の回の、昔の人の言葉の章（words）は、物語の章と
    同じく、どの段落も昔の人の話として場面を書く。"""
    told: set[str] = set()  # 事実・作品・提案の話の、段落の ID か、文の鍵
    for ch in script["chapters"]:
        proposed = trying = False
        shown = {  # 画面に提案を出す段落（「なぜ」の回の提案は、記号ではなく画面の文字）
            x["seg_id"] for x in ch.get("screen") or [] if x["text"].startswith(PROPOSAL_HEAD)
        }
        for seg in ch["segments"]:
            kinds = {kind for kind, _ in marks(seg["text"])}
            if ch.get("role") in ("ending", "close") and name:
                trying = name in seg["text"] or (trying and not _ASIDE.search(seg["text"]))
            if ch.get("role") in ("story", "words") or kinds & TOLD_KINDS or proposed or trying:
                told.add(seg["seg_id"])
            elif "saying_about" in kinds:  # 引用した人の紹介は、段落の始めの 1 文だけ
                told.add(f"{seg['seg_id']}#0")
            proposed = proposed or seg["seg_id"] in shown or bool(kinds & set(PROPOSAL_KINDS))
    for x in screens:
        facts = any(key in told or key.split("#")[0] in told for key in x.lines)
        if x.kind in OPEN_KINDS and not (x.kind == TALK and facts):
            x.scene = OPEN


# --- 場面と、描く物（AI） --------------------------------------------------------


def story_source(data: EpisodeData) -> str:
    """物語の章の、原文の前後の文と、あらすじ・人物の状況の元の文（どちらも本文のまま）。物語の画面の、
    人の動き・乗り物・場所を本文に合わせるために、場面を書く AI に渡す。物語の無い回は「なし」。"""
    out = []
    for ch in data.plan.get("chapters") or []:
        if ch.get("role") != "story":
            continue
        for cid in ch.get("candidate_ids") or []:
            if around := (data.candidates.get(cid) or {}).get("context_text"):
                out.append(f"- 原文の前後：{around}")
        for kind, rid in story_marks(ch, data):
            name = {"synopsis": "あらすじ", "scene": "人物の状況"}[kind]
            said = "／".join(chain.from_iterable(data.story[rid].evidence))
            out.append(f"- {name}の元の文：{said}")
    return "\n".join(out) or "なし"


def _issues(scene: str, items: Sequence[str]) -> str:
    if not SCENE_MIN <= len(scene) <= SCENE_MAX:
        return f"scene は {SCENE_MIN}〜{SCENE_MAX}字"
    if not 1 <= len(items) <= ITEMS_MAX or any(not 0 < len(x) <= ITEM_LEN for x in items):
        return f"items は 1〜{ITEMS_MAX}個・1 つ {ITEM_LEN}字まで"
    if _WRITTEN.search(scene + "".join(items)):
        return "絵の中に、字や数字を書かせない（数は漢数字で、かぎかっこは使わない）"
    return ""


def _read_people(
    rows: Any, shown: Sequence[str], persona: str, looks: Mapping[str, str]
) -> tuple[dict[str, str], list[str]]:
    """くり返し出る人の姿。shown は、画面ごとの語りと場面。どの画面にも出てこない人は使わない。
    looks は、もう決まっている姿で、AI の答えより先に使う。"""
    seen = {name: look for name, look in looks.items() if any(name in s for s in shown)}
    bad: list[str] = []
    for x in rows if isinstance(rows, list) else []:
        name, look = (str(x.get(k) or "").strip() for k in ("name", "look"))
        if not name or name in seen or not any(name in s for s in shown):
            continue
        if LOOK_MIN <= len(look) <= LOOK_MAX and not _WRITTEN.search(look):
            seen[name] = look
        else:
            bad.append(f"people の{name}：姿は {LOOK_MIN}〜{LOOK_MAX}字で、字や数字を書かない")
    if persona and sum(persona in s for s in shown) > 1 and persona not in seen and not bad:
        bad.append(f"people に、何枚もの画面に出る{persona}の姿が無い")
    return seen, bad


def _read_answer(
    raw: str, numbers: Sequence[int]
) -> tuple[dict[int, tuple[str, list[str]]], Any, list[str]]:
    """画面の番号（numbers にあるものだけ）→ 場面と物、くり返し出る人の行、直す点。"""
    try:
        answer = parse_json_object(raw)
    except ValueError:
        answer = {}
    rows = answer.get("screens")
    if not isinstance(rows, list):
        return {}, None, ["答えを JSON として読めない"]
    got: dict[int, tuple[str, list[str]]] = {}
    bad: list[str] = []
    for x in rows:
        n = x.get("n") if isinstance(x, dict) else None
        if n not in numbers:
            continue
        scene = str(x.get("scene") or "").strip()
        items = [str(i).strip() for i in x.get("items") or []]
        if problem := _issues(scene, items):
            bad.append(f"画面{n}：{problem}")
        else:
            got[n] = (scene, items)
    if missing := [str(n) for n in numbers if n not in got]:
        bad.append(f"書けていない画面：{'・'.join(missing)}")
    return got, answer.get("people"), bad


def describe(
    screens: Sequence[Screen],
    *,
    llm: ChatLLM,
    prompts_dir: Path,
    persona: str = "",
    source: str = "",
    looks: Mapping[str, str] | None = None,
    log: Callable[[str], None] = print,
) -> tuple[dict[str, str], list[str]]:
    """場面の空いた画面の場面と、描く物を AI に書かせて入れる（leave_open のあとで呼ぶ）。戻り値は、
    くり返し出る人の姿と、注意。書けなかった画面は空のまま。persona は「名前・仕事・…」。source は
    物語の本文（story_source）。looks は、もう絵を受け取った人の姿（書き直しても変えない）。"""
    system, user = load_prompt(prompts_dir, PROMPT)
    numbers = [x.n for x in screens if not x.scene]
    listing = "\n".join(
        f"{x.n}. （{x.kind}・{x.seconds:.0f}秒・章「{x.chapter}」・{x.scene or WRITE}）"
        + f"語り：{x.talk}"
        + (f"\n   文字：{' ／ '.join(x.texts)}" if x.texts else "")
        for x in screens
    )
    people: dict[str, str] = {}
    problems: list[str] = []
    feedback = ""
    for _ in range(RETRIES + 1):
        text = fill(
            user,
            persona=persona or "なし",
            source=source or "なし",
            screens=listing,
            feedback=feedback,
        )
        try:
            raw = llm.complete(system, text, SCHEMA)
        except LLMError as e:
            log(f"画面の要素：AI を呼べませんでした：{e}")
            return people, problems or [f"AI を呼べなかった（{e}）"]
        got, rows, problems = _read_answer(raw, numbers)
        for x in screens:
            if x.n in got:
                x.scene, x.items = got[x.n]
        shown = [x.talk + x.scene for x in screens]
        found, bad = _read_people(rows, shown, persona.split("・")[0], looks or {})
        people |= found
        problems += bad
        if not problems:
            break
        feedback = "\n前の答えの直す点（ほかの画面も含めて、全部を答え直す）：\n" + "\n".join(
            f"- {x}" for x in problems
        )
    blank = [f"画面{x.n}：場面が空（もう一度動かすと、書き直す）" for x in screens if not x.scene]
    return people, blank + [x for x in problems if x.startswith("people")]


# --- 書き出し ----------------------------------------------------------------


def clock(sec: float) -> str:
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


UNWRITTEN = "（まだ書いていない）"  # AI が場面を書けなかった画面


def screen_block(x: Screen) -> str:
    """ChatGPT に貼る、画面 1 枚の要素。"""
    out = [f"【画面{x.n}】{x.kind}（{clock(x.start)}〜{clock(x.start + x.seconds)}）"]
    out.append(f"場面：{x.scene or UNWRITTEN}")
    if x.items:
        out.append(f"入れる物：{'・'.join(x.items)}")
    if x.texts:
        out += ["文字：", *(f"・{t}" for t in x.texts)]
    out.append(f"語り：{x.talk}")
    return "\n".join(out)


_LISTED = re.compile(
    r"^【画面(\d+)】(.+?)（\d+:\d\d〜\d+:\d\d）\n場面：(.*?)$"
    r"(?:\n入れる物：(.*?)$)?.*?^語り：(.*?)(?=\n\n【画面|\n```)",
    re.M | re.S,
)


def same_screens(page: str, screens: Sequence[Screen]) -> bool:
    """前に書いた一覧（to_markdown）の画面が、いまの台本の画面と、番号・種類・語りまで同じか。"""
    listed = [(n, kind, talk) for n, kind, _, _, talk in _LISTED.findall(page)]
    return listed == [(str(x.n), x.kind, x.talk) for x in screens]


def same_open(page: str, screens: Sequence[Screen]) -> bool:
    """前に書いた一覧の「おまかせ」の画面が、いまの決まりと同じか（leave_open のあとで呼ぶ）。"""
    listed = [scene == OPEN for _, _, scene, _, _ in _LISTED.findall(page)]
    return listed == [x.scene == OPEN for x in screens]


def keep_scenes(page: str, screens: Sequence[Screen]) -> None:
    """前に書いた一覧の場面と描く物を、種類と語りが同じ画面に写す（leave_open のあとで呼ぶ）。
    元の資料と照らして直した場面を、ほかの語りが変わっただけで、AI に書き直させないため。"""
    old = {(kind, talk): (scene, items) for _, kind, scene, items, talk in _LISTED.findall(page)}
    for x in screens:
        scene, items = old.get((x.kind, x.talk), ("", ""))
        if not x.scene and scene not in ("", OPEN, UNWRITTEN):
            x.scene, x.items = scene, items.split("・") if items else []


def to_markdown(
    title: str,
    screens: Sequence[Screen],
    *,
    head: str,
    day: str,
    people: Mapping[str, str] | None = None,
    note: str = "",
) -> str:
    """note は、頭に足す 1 行（前の一覧から持ち越した絵があるときの、新しく頼む画面など）。"""
    looks = "\n".join(f"・{name}：{look}" for name, look in (people or {}).items())
    plain = sum(1 for x in screens if not x.texts)
    titled = sum(1 for x in screens if x.kind == TALK and x.texts)  # 章の題だけ
    free = sum(1 for x in screens if x.scene == OPEN)
    last = screens[-1]
    out = [
        f"# 画面に入れる要素：{title}",
        "",
        f"- 書いた日：{day}。画面は {len(screens)} 枚（文字のある画面 "
        f"{len(screens) - plain - titled} 枚・章の題だけの画面 {titled} 枚・絵だけの画面 "
        f"{plain} 枚）。動画の長さは約 {clock(last.start + last.seconds)}。時刻は、"
        "声を作る前なら字数からの見積もり。",
        "- 使い方：ChatGPT に見本の絵 2 枚（`docs/brand/img/scene_bicycle.jpg` と "
        "`docs/brand/img/scene_counter.jpg`）を添付し、「枠1」を貼る。そのあと、章ごとの枠を上から"
        "順に貼る。",
        "- チャットを新しくしたら、見本の絵と「枠1」をもう一度渡し、使ったたとえを 1 行で書いて送る"
        "（例：もう使ったたとえ：書類があふれる蛇口・大きな弁当箱）。同じたとえの絵を、くり返さない"
        "ため。",
        "- 「文字」の行は、確かめた数字・引用・出典。一字も変えない（「／」は、行の変わり目）。",
        f"- 「場面：おまかせ」の {free} 枚は、ChatGPT がたとえの場面を考える。残りの "
        f"{len(screens) - free} 枚（研究・提案・昔の人・物語など）は、調べたこと・行い・時代が"
        "変わらないように、書いてある場面を描いてもらう。",
        *([f"- {note}"] if note else []),
        "",
        "## 枠1　はじめに貼る文",
        "",
        "```text",
        fill(head, people=looks or "・いない").strip(),
        "```",
    ]
    for chapter in dict.fromkeys(x.chapter for x in screens):
        group = [x for x in screens if x.chapter == chapter]
        span = f"{group[0].n}〜{group[-1].n}" if group[1:] else f"{group[0].n}"
        out += ["", f"## 章「{chapter}」（画面 {span}）", "", "```text"]
        out += ["\n\n".join(screen_block(x) for x in group), "```"]
    return "\n".join(out) + "\n"
