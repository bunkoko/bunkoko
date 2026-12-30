"""形式 S の台本の、画面の文字（章の screen）と説明欄（台本の description）。

どちらも AI は書かない。語りが使った記号から、プログラムが組む。記号は差し込まずに残す
（``{{kind:鍵}}``。差し込みは動画・公開用キットの段で行う）。

- 研究：画面には、分かったこと（語りと同じ短い一文）を大きく、調べた人・限界の要点
  （``finding_pop_point``・``finding_limits_point``）と出典をその下に小さく出す。全文
  （``finding``・``finding_pop``・``finding_limits``）は説明欄に必ず出す。
- 昔の人：画面には、名前とどんな人か・したこと・出典（元の本と、古い訳から取った話は訳した人と年。
  SPEC R5・R7）を出す。版と URL は説明欄（koten.media.prepare）。
- 名言：画面は引用カード（言葉と出典）。説明欄は「この動画で読んだ古典」に、物語の一節と同じ形で
  作品・底本・URL を出し、最近の人の言葉は「この動画で引用した言葉」に出典と URL を出す
  （koten.media.prepare）。
- 統計：出典は画面、正確な文（``stat``）と区切りの断り（企画の storyline の breaks の文）は
  説明欄。区切りの年の断り（答えの screen_year_notes）は画面のカードにも添える。
- 数字の 2 章で、語りが数を読まなかった統計も、画面と説明欄に必ず出す（unread_units。語りで読む数は
  3〜4 個にし、ほかは画面に回す。2026-12-28 オーナー「はい」）。
- 例え話の人物の断りは画面に出さない。
- 対処法の章：答えには問い（続きの「〜なら、何ができるのか」まで。答えは続きの問いへの答え）を、
  提案には答えを添えて、1 枚で何の話か分かるように出す。同じ段落で同じ行は重ねない。
- 回の問い：答えをまとめる章と、はじめの章（入り方が「回の問いから」の回だけ、問いの記号を
  使える）の {{question}} は「問い：」を付けて画面に出す（まとめの章は、続きまで 1 行）。はじめの
  章の問いの続き {{question2}} は、そのすぐ下の行に見出しを付けずに出す。
- 物語：作者と作品名は、あらすじの記号のある段落（無ければ一節の段落）に出す（何の作品の
  あらすじかが画面で分かるように）。あらすじ・人物の状況は説明欄に出さない。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from koten.script.placeholders import PROPOSAL_KINDS, SENJIN_KINDS, STAT_KINDS, marks
from koten.script.s_listener import is_listener
from koten.script.s_marks import endpoints, has_second, mark
from koten.stats.keys import KeyFormatError, parse_key
from koten.stats.series import note_lines

if TYPE_CHECKING:
    from koten.script.data import EpisodeData

# words（昔の人の言葉）と note（注）は「なぜ」の回だけ（koten.why.build）
SCREEN_KINDS = (
    "stat",
    "finding",
    "senjin",
    "thesis",
    "story",
    "fact",
    "source",
    "words",
    "note",
)
SOURCE_HEAD = "出典："
POP_HEAD = "調べた人："
LIMITS_HEAD = "限界："
CARE_HEAD = "注意："  # 画面での限界の要点の頭（説明欄は「限界：」）
QUESTION_HEAD = "問い："
# 答えの画面には、答えに頭を付け、問いも一緒に出す（2026-12-20 オーナー「画面上でもその画面さえ
# 見れば大体言っていることが分かるようにしてほしい」）
ANSWER_HEAD = "答え："
PROPOSAL_HEAD = "提案："  # 提案の文は長いので、語りが読むあいだ、答えと一緒に画面にも出す
QUESTION_ROLES = ("recap", "opening")  # 問いの記号を画面の項目にする章
STATS_ROLES = ("stats_past", "stats_now")  # 数を読まなかった統計も画面に出す章
# 語りで話した研究を拾う記号（研究の画面の項目と説明欄の行のもと）
FINDING_TOLD = ("finding_say", "finding_src", "finding_how", "finding_by")
SPACE = "　"  # 名前と数のあいだ（全角の空白）


def _kind_of(key: str) -> str:
    try:
        return parse_key(key).kind
    except KeyFormatError:
        return "stat"


def _plan_chapter(chapter: dict[str, Any], data: EpisodeData) -> dict[str, Any]:
    cid = chapter.get("chapter_id")
    return next((c for c in data.plan.get("chapters", []) if c.get("chapter_id") == cid), {})


def _compare_keys(chapter: dict[str, Any], text: str, data: EpisodeData) -> list[str]:
    """段落で使えそうな比べる記号：段落の記号にあるものと、企画の章・回の統計の鍵にあるもの。"""
    keys = [k for kind, k in marks(text) if kind in STAT_KINDS]
    pc = _plan_chapter(chapter, data)
    keys += list(pc.get("stat_ids") or []) + list(data.stats)
    return list(dict.fromkeys(k for k in keys if _kind_of(k) == "compare"))


def stat_units(chapter: dict[str, Any], text: str, data: EpisodeData) -> list[tuple[str, str, str]]:
    """段落の統計の行：(種類, 画面の行の鍵, 説明欄の鍵)。種類は compare（比べる記号の 2 つの年を
    どちらも使った）か point（1 点・stats.csv の行）。比べる行の画面の鍵は年2の鍵（名前用）、
    説明欄の鍵は比べる記号。出てきた順。"""
    used = [
        k
        for kind, k in marks(text)
        if kind in ("stat_value", "stat_year") and _kind_of(k) != "compare"
    ]
    used_set = set(used)
    pairs: dict[str, str] = {}  # 年1の鍵 → 比べる記号
    for ck in _compare_keys(chapter, text, data):
        e1, e2 = endpoints(ck)
        if e1 in used_set and e2 in used_set:
            pairs.setdefault(e1, ck)
    out: list[tuple[str, str, str]] = []
    covered: set[str] = set()
    for k in used:
        if k in covered:
            continue
        ck = pairs.get(k)
        if ck:
            e1, e2 = endpoints(ck)
            covered |= {e1, e2}
            out.append(("compare", e2, ck))
        elif not any(k == endpoints(c)[1] for c in pairs.values()):
            out.append(("point", k, k))
    return list(dict.fromkeys(out))


Unit = tuple[str, str, str]  # stat_units の 1 行


def _item_free(text: str, data: EpisodeData) -> bool:
    """数を読まなかった統計を置ける段落か：画面の項目になる記号が無く、例え話の人物の場面でもない
    （人物の場面の語りに、関わりの無い数字の画面を重ねない）。"""
    name = (data.plan.get("persona") or {}).get("name") or ""
    return not marks(text) and not (name and name in text)


def unread_units(chapter: dict[str, Any], data: EpisodeData) -> dict[str, list[Unit]]:
    """数字の 2 章で、語りが数を読まなかった統計を、どの段落の画面に出すか（seg_id → 行）。

    置く段落は、名前か動きを読んだ段落（数を読んだ段落とは別のとき）、無ければ、数を読んだ最後の
    段落のすぐあとの、記号も例え話の人物も無い段落（数字を受けた考えの段落。数を読んだ画面の
    グラフを崩さず、続けて見せる）、それも無ければ、数を読んだ最後の段落（1 つも読んでいなければ
    最初の段落）。"""
    if chapter.get("role") not in STATS_ROLES:
        return {}
    segs = [s for s in _segments(chapter) if not is_listener(s)]
    if not segs:
        return {}
    read: set[str] = set()  # 数を読んだ統計の鍵（比べる記号は、その 2 つの年の 1 点の鍵も）
    number_at: list[int] = []  # 数を読んだ段落の番号
    for n, seg in enumerate(segs):
        for _kind, _key, ck in stat_units(chapter, seg["text"], data):
            read |= {ck, *endpoints(ck)}
            number_at.append(n)
    last = number_at[-1] if number_at else 0
    follow = last + 1
    rest = last
    if number_at and follow < len(segs) and _item_free(segs[follow]["text"], data):
        rest = follow
    out: dict[str, list[Unit]] = {}
    for key in dict.fromkeys(_plan_chapter(chapter, data).get("stat_ids") or []):
        if key in read:
            continue
        ends = endpoints(key)
        names = {key, *ends}
        said = next(
            (
                n
                for n, seg in enumerate(segs)
                if n not in number_at
                and any(k in names and kind in STAT_KINDS for kind, k in marks(seg["text"]))
            ),
            rest,
        )
        unit = ("compare", ends[1], key) if ends else ("point", key, key)
        out.setdefault(segs[said]["seg_id"], []).append(unit)
    return out


def chart_lines(ck: str, answer: Mapping[str, Any] | None = None) -> list[str]:
    """比べる記号の画面の行（折れ線になる「名前　数（年）→ 数（年）」）。answer（その記号の答え）を
    渡すと、区切りの年の断りの行も続ける。"""
    e1, e2 = endpoints(ck)
    line = (
        f"{mark('stat_name', e2)}{SPACE}{mark('stat_value', e1)}（{mark('stat_year', e1)}）"
        f"→ {mark('stat_value', e2)}（{mark('stat_year', e2)}）"
    )
    return [line, *note_lines(answer or {})]


def _stat_lines(kind: str, key: str, ck: str, data: EpisodeData) -> list[str]:
    if kind == "compare":
        return chart_lines(ck, data.stats.get(ck))
    line = f"{mark('stat_name', key)}{SPACE}{mark('stat_value', key)}（{mark('stat_year', key)}）"
    return [line, *note_lines(data.stats.get(ck) or {})]


def _work(cid: str) -> str:
    """物語の作品の行（作者と題。題だけでは、誰の何の話か画面で分からない）。"""
    return f"{mark('author', cid)}{mark('title', cid)}"


def _question_line(tid: str, data: EpisodeData) -> str:
    """答えに添える問いの行。答えは続きの問い（「〜なら、何ができるのか」）への答えなので、続きまで
    出す。"""
    second = f"。{mark('question2', tid)}" if has_second(tid, data) else ""
    return f"{QUESTION_HEAD}{mark('question', tid)}{second}"


def _senjin_source(jid: str, data: EpisodeData) -> str:
    """昔の人の話の出典の行。古い訳から取った話は、訳した人と年も出す。"""
    row = data.senjin.get(jid)
    made = f"（{row.translation}）" if row is not None and row.translation else ""
    return f"{SOURCE_HEAD}{mark('senjin_src', jid)}{made}"


def _segments(chapter: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in chapter.get("segments", []) if s.get("kind") != "transition"]


def screen_items(chapter: dict[str, Any], data: EpisodeData) -> list[dict[str, str]]:
    """章の画面の文字。{"seg_id", "kind", "text"}（text は記号のまま）。章の中で同じものは
    1 度だけ、その記号が初めて出た段落の seg_id で、段落の出てきた順に並べる。"""
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    role = chapter.get("role")

    def add(seg_id: str, kind: str, text: str, once: str | None = None) -> None:
        sig = (kind, once or text)
        if sig in seen:
            return
        seen.add(sig)
        items.append({"seg_id": seg_id, "kind": kind, "text": text})

    lines_here: set[tuple[str, str]] = set()  # 段落の画面にもう出した、問いと答えの行

    def add_line(seg_id: str, line: str, once: str) -> None:
        """問い・答えの行（添える行も）。同じ段落に同じ行を重ねない。"""
        if (seg_id, line) not in lines_here:
            lines_here.add((seg_id, line))
            add(seg_id, "thesis", line, once=once)

    stat_src: list[str] = []
    src_seen: set[tuple[str, str]] = set()  # 画面の出典は同じ調査（調査名・作成者）を 1 度だけ
    last_stat_seg = ""
    quote_seg = ""
    unread = unread_units(chapter, data)
    cands = _plan_chapter(chapter, data).get("candidate_ids") or chapter.get("sources") or []
    for seg in _segments(chapter):
        sid, text = seg["seg_id"], seg["text"]
        found = marks(text)
        for kind, key, ck in stat_units(chapter, text, data) + unread.get(sid, []):
            if (kind, ck) in seen:
                continue
            seen.add((kind, ck))
            for line in _stat_lines(kind, key, ck, data):
                items.append({"seg_id": sid, "kind": "stat", "text": line})
            entry = data.stats.get(ck)
            if entry is None:  # 記号は残す（解決のときに、いつもの誤りで止まる）
                stat_src.append(mark("stat_src", ck))
            else:
                pair = (entry.get("survey") or "", entry.get("publisher") or "")
                if pair not in src_seen:
                    src_seen.add(pair)
                    stat_src.append(mark("stat_src", ck))
            last_stat_seg = sid
        for fid in dict.fromkeys(k for kind, k in found if kind in FINDING_TOLD):
            if ("finding", fid) in seen:
                continue
            seen.add(("finding", fid))
            for line in (
                mark("finding_say", fid),
                f"{POP_HEAD}{mark('finding_pop_point', fid)}",
                f"{CARE_HEAD}{mark('finding_limits_point', fid)}",
            ):
                items.append({"seg_id": sid, "kind": "finding", "text": line})
            src = f"{SOURCE_HEAD}{mark('finding_src', fid)}"
            items.append({"seg_id": sid, "kind": "source", "text": src})
        for jid in dict.fromkeys(k for kind, k in found if kind in SENJIN_KINDS):
            # どんな人かは初めて出た段落、したことは、それを話す段落に出す（どちらも出典つき）
            fresh = {"senjin_who": f"{mark('senjin_name', jid)}：{mark('senjin_who', jid)}"}
            if ("senjin", jid) in found:
                fresh["senjin"] = mark("senjin", jid)
            fresh = {kind: t for kind, t in fresh.items() if (kind, jid) not in seen}
            seen.update((kind, jid) for kind in fresh)
            for line in fresh.values():
                items.append({"seg_id": sid, "kind": "senjin", "text": line})
            if fresh:
                text = _senjin_source(jid, data)
                items.append({"seg_id": sid, "kind": "source", "text": text})
        for kind, k in found:
            if kind == "answer":
                add_line(sid, _question_line(k, data), once=f"answer-q:{k}")
                add_line(sid, f"{ANSWER_HEAD}{mark('answer', k)}", once=f"answer:{k}")
            elif kind in PROPOSAL_KINDS:
                add_line(sid, f"{ANSWER_HEAD}{mark('answer', k)}", once=f"proposal-a:{k}")
                add(sid, "thesis", f"{PROPOSAL_HEAD}{mark(kind, k)}")
            elif kind == "question" and role == "recap":
                add_line(sid, _question_line(k, data), once=f"question:{k}")
            elif kind == "question" and role in QUESTION_ROLES:
                add(sid, "thesis", f"{QUESTION_HEAD}{mark('question', k)}")
            elif kind == "question2" and role == "opening":
                add(sid, "thesis", mark("question2", k))  # 問いの続き（問いの行のすぐ下）
            elif kind == "synopsis" and role == "story" and cands:
                add(sid, "story", _work(cands[0]))  # 一節の段落の同じ項目は重ねない
        if seg.get("kind") == "quote":
            if any(kind == "quote" for kind, _ in found):
                quote_seg = quote_seg or sid
            for kind, k in found:
                if kind == "quote":
                    add(sid, "story", _work(k))
                    add(sid, "source", f"{SOURCE_HEAD}{mark('source', k)}")
                elif kind == "saying":
                    add(sid, "source", f"{SOURCE_HEAD}{mark('saying_src', k)}")
    if stat_src:
        src = "・".join(dict.fromkeys(stat_src))
        items.append({"seg_id": last_stat_seg, "kind": "source", "text": f"{SOURCE_HEAD}{src}"})
    if role == "story" and quote_seg:
        used = {
            k.partition(".")[0].strip()
            for seg in _segments(chapter)
            for kind, k in marks(seg["text"])
            if kind == "fact"
        }
        for fid in _plan_chapter(chapter, data).get("fact_ids") or []:
            if fid in data.facts and fid not in used:
                add(quote_seg, "fact", mark("fact", fid))
    return items


# 企画の区切りの断り（storyline の breaks の文）の頭。どの数のことかは、統計の名前で言い直す
_BREAK_HEAD = re.compile(r"^この(?:\d+つの)?(?:割合|数)は、")


def _with_breaks(lines: list[str], breaks: list[dict[str, Any]]) -> list[str]:
    """区切りの断りを、当たる統計の文をすべて出したすぐあとに、1 度だけ置く。「この2つの割合は」の
    ように置き場所で指さず、統計の名前で言う。"""
    out = list(lines)
    for b in breaks:
        keys = [k for k in dict.fromkeys(b.get("keys") or []) if mark("stat", k) in out]
        if not keys:
            continue
        names = "と".join(f"「{mark('stat_name', k)}」" for k in keys)
        at = max(out.index(mark("stat", k)) for k in keys)
        out.insert(at + 1, _BREAK_HEAD.sub(f"{names}は、", b["text"], count=1))
    return out


def description_lines(script: dict[str, Any], data: EpisodeData) -> list[str]:
    """説明欄の行（記号のまま）。章の順に、統計の正確な文とその鍵の区切りの断り、研究の一文・
    調べた人・限界の全文、先人のしたこと、物語の出典。同じ行は 1 度だけ。"""
    breaks = (data.plan.get("storyline") or {}).get("breaks") or []
    lines: list[str] = []
    for chapter in script.get("chapters", []):
        unread = unread_units(chapter, data)
        for seg in _segments(chapter):
            found = marks(seg["text"])
            units = stat_units(chapter, seg["text"], data) + unread.get(seg["seg_id"], [])
            lines += [mark("stat", ck) for _kind, _key, ck in units]
            for fid in dict.fromkeys(k for kind, k in found if kind in FINDING_TOLD):
                lines += [
                    f"{mark('finding_src', fid)}：{mark('finding', fid)}",
                    f"{POP_HEAD}{mark('finding_pop', fid)}",
                    f"{LIMITS_HEAD}{mark('finding_limits', fid)}",
                ]
            for jid in dict.fromkeys(k for kind, k in found if kind in SENJIN_KINDS):
                name, did, src = (mark(k, jid) for k in ("senjin_name", "senjin", "senjin_src"))
                lines.append(f"{name}：{did}（{src}）")
            if seg.get("kind") == "quote":
                lines += [mark("source", k) for kind, k in found if kind == "quote"]
    return _with_breaks(list(dict.fromkeys(lines)), breaks)
