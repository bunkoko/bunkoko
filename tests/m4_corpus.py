"""M4 のテスト用：11作品・9人の著者の小さな候補表と索引、悩み、偽のLLM（本文は架空）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from koten.augment.extract import CANDIDATES_SCHEMA, DONE_SCHEMA
from koten.chunk.chunker import CHUNKS_SCHEMA
from koten.db import connect, load_stats
from koten.embed.encoder import HashEncoder
from koten.embed.run import run_embed
from koten.index.build import build_index
from koten.ingest.aozora import WORKS_SCHEMA
from koten.parquet import write_rows

MODEL = "hash-bigram"

# (作品ID, 作品名, 著者ID, 著者名, [(要旨, テーマ, 悩み)])
WORKS = [
    (
        "001",
        "比べる心",
        "p1",
        "甲",
        [
            ("他人と比べると心が乱れる", "嫉妬・比較", "同期の昇進を喜べない"),
            ("嫉妬は自分を低くする", "嫉妬・比較", "人と比べて落ち込む"),
            ("比べるのをやめると楽になる", "嫉妬・比較", "SNSで比べてしまう"),
            ("人の幸福を祝える人は幸福だ", "嫉妬・比較", "人の成功を祝えない"),
            ("比較は不幸の始まり", "嫉妬・比較", "人と比べて落ち込む"),
        ],
    ),
    (
        "002",
        "妬みの話",
        "p2",
        "乙",
        [
            ("妬みは相手を引き下げようとする", "嫉妬・比較", "同期の昇進を喜べない"),
            ("人の幸福を喜べるのは強さだ", "嫉妬・比較", "人の成功を祝えない"),
        ],
    ),
    (
        "003",
        "孤独の書",
        "p3",
        "丙",
        [
            ("孤独は街の中にある", "孤独", "休日が孤独だ"),
            ("ひとりの時間が人を育てる", "孤独", "一人暮らしで話さない"),
        ],
    ),
    (
        "004",
        "勤めの記",
        "p4",
        "丁",
        [
            ("仕事の量に追われると心が痩せる", "仕事の量", "仕事が終わらない"),
            ("働くことは自分を知ること", "働く意味", "働く意味がわからない"),
        ],
    ),
    (
        "005",
        "失敗について",
        "p5",
        "戊",
        [
            ("失敗は次への材料になる", "失敗・責任", "仕事のミスを引きずる"),
            ("比べず自分の歩幅で進む", "嫉妬・比較", "同期と比べてしまう"),
        ],
    ),
    (
        "006",
        "競う心",
        "p6",
        "己",
        [
            ("競い合うことで人は伸びる", "嫉妬・比較", "同期の昇進を喜べない"),
            ("負けた悔しさを力に変える", "嫉妬・比較", "人と比べて落ち込む"),
        ],
    ),
    (
        "007",
        "続・比べる心",
        "p1",
        "甲",
        [
            ("比べる相手は昨日の自分", "嫉妬・比較", "同期と比べてしまう"),
        ],
    ),
    (
        "009",
        "見栄の話",
        "p7",
        "庚",
        [("見栄を張ると比べる心が強まる", "嫉妬・比較", "SNSで比べてしまう")],
    ),
    (
        "010",
        "うらやむ心",
        "p8",
        "辛",
        [("うらやむ心は努力の芽", "嫉妬・比較", "同期の昇進を喜べない")],
    ),
    (
        "011",
        "自分の道",
        "p9",
        "壬",
        [("自分の道を行けば比べずにすむ", "嫉妬・比較", "同期と比べてしまう")],
    ),
    (
        "008",
        "友の書",
        "p3",
        "丙",
        [
            ("友は数より深さ", "孤独", "友達が少ない"),
            ("孤独を恐れず人と向き合う", "孤独", "休日が孤独だ"),
        ],
    ),
]

WORRIES = [
    ("W0001", "同期の昇進を素直に喜べない", ["嫉妬・比較"], 1000),
    ("W0003", "SNSで他人と比べて落ち込んでしまう", ["嫉妬・比較"], 2000),
    ("W0004", "人の成功を素直に祝えない", ["嫉妬・比較"], 500),
    ("W0014", "休日が孤独でつらい", ["孤独"], 900),
    ("W0015", "一人暮らしで誰とも話さない", ["孤独"], 500),
    ("W0016", "友達が少なくて寂しい", ["孤独"], 400),
]


EXTRA_WORKS = [
    (
        "012",
        "ひとりの夜",
        "p10",
        "癸",
        [("夜のひとりは心を澄ます", "孤独", "一人暮らしで話さない")],
    ),
    ("013", "友を待つ", "p11", "子", [("待つ時間も友情のうち", "孤独", "友達が少ない")]),
    ("014", "群れの外", "p12", "丑", [("群れを離れて見えるもの", "孤独", "休日が孤独だ")]),
    (
        "015",
        "隣の芝",
        "p13",
        "寅",
        [("隣の芝は青く見えるだけ", "嫉妬・比較", "人と比べて落ち込む")],
    ),
    (
        "016",
        "嫉みの効用",
        "p14",
        "卯",
        [("嫉みは向上心の裏返し", "嫉妬・比較", "同期の昇進を喜べない")],
    ),
    (
        "017",
        "己を知る",
        "p15",
        "辰",
        [("己を知れば比べずにすむ", "嫉妬・比較", "SNSで比べてしまう")],
    ),
    ("018", "勝ち負け", "p16", "巳", [("勝ち負けより歩み", "嫉妬・比較", "同期と比べてしまう")]),
]


def insert_worries(conn, worries) -> None:
    """悩み（(ID, 文, テーマ, 需要) の組）を、使える状態で入れる。"""
    with conn:
        for wid, text, themes, demand in worries:
            conn.execute(
                "INSERT INTO worries(worry_id, text_raw, text_general, themes, audience, "
                "source_type, demand_score, cluster_id, is_representative, status) "
                "VALUES (?, ?, ?, ?, '全般', 'seed', ?, ?, 1, 'active')",
                (wid, text, text, json.dumps(themes, ensure_ascii=False), demand, wid),
            )


def build(
    hdd: Path, ssd: Path, config_dir: Path, works_def: list | None = None, *, chunks: bool = False
) -> None:
    """作品の組は (ID, 題, 人の ID, 著者, 一節の並び[, NDC])。NDC が無ければ "NDC 159"。

    chunks なら、一節ごとのチャンク（章は「第{i}章」）を HDD の chunks/aozora.parquet にも書く
    （索引の作品の終わりの印のため）。"""
    works, cands, done, chunk_rows = [], [], [], []
    for wid, title, pid, author, items, *rest in works_def or WORKS:
        work_id = f"aozora:{wid}"
        works.append(
            {
                "work_id": work_id,
                "source": "aozora",
                "source_work_id": wid,
                "title": title,
                "subtitle": "",
                "author_ids": [f"aozora:person:{pid}"],
                "author_names": [author],
                "translator_ids": [],
                "ndc": rest[0] if rest else "NDC 159",
                "kana_type": "新字新仮名",
                "lang": "ja",
                "base_book": "",
                "url": "",
                "text_url": "",
                "license": "PD_JP",
                "license_reason": "",
                "review_required": False,
                "raw_path": None,
            }
        )
        start = 0
        for i, (summary, theme, worry) in enumerate(items, start=1):
            chunk_id = f"{work_id}#{i}"
            quote = f"{summary}ということを、{title}はこう語る。"
            chunk_rows.append(
                {
                    "chunk_id": chunk_id,
                    "work_id": work_id,
                    "section": f"第{i}章",
                    "seq": i,
                    "text_orig": quote,
                    "text_norm": quote,
                    "char_start": start,
                    "char_end": start + len(quote),
                }
            )
            start += len(quote) + 1
            cands.append(
                {
                    "candidate_id": f"{chunk_id}/q1",
                    "chunk_id": chunk_id,
                    "work_id": work_id,
                    "section": f"第{i}章",
                    "quote_text": quote,
                    "quote_start": 0,
                    "quote_end": len(quote),
                    "context_text": quote,
                    "summary_ja": summary,
                    "themes": [theme],
                    "worries": [worry],
                    "quotability": 0.8,
                    "caution": False,
                    "caution_reason": "",
                    "llm": "fake",
                    "prompt_ver": "augment_v1",
                }
            )
            done.append(
                {
                    "chunk_id": chunk_id,
                    "status": "ok",
                    "n_candidates": 1,
                    "dropped": "{}",
                    "error": "",
                }
            )
    write_rows(hdd / "clean/aozora/works.parquet", works, WORKS_SCHEMA)
    if chunks:
        write_rows(hdd / "chunks/aozora.parquet", chunk_rows, CHUNKS_SCHEMA)
    adir = hdd / "augment/fake/augment_v1"
    write_rows(adir / "part-00001.parquet", cands, CANDIDATES_SCHEMA)
    write_rows(adir / "done-00001.parquet", done, DONE_SCHEMA)
    run_embed(hdd, adir, HashEncoder(name=MODEL), passage_prefix="passage: ")
    build_index(hdd, ssd, adir, MODEL, tokenizer="bigram")

    conn = connect(ssd)
    load_stats(conn, config_dir / "stats.csv")
    insert_worries(conn, WORRIES)


# 物語の検索の言い換え（形式 S。悩みと統計の要約と的の文から、いつも同じ文を返す）
STORY_PARAPHRASE = "仕事を終えても、片づかない仕事のことを考えている人"
STORY_HYDE = "仕事を終えて家に帰っても、残した仕事のことを考えている場面"


class FakePlanLLM:
    """検索文づくりと一節の選択を、条件を守って決まった形で返す偽のLLM。

    渡された (system, user) は seen に順に控える（テストがプロンプトの中身を見るため）。
    形式 S の選びは候補の並びの 1 つ目だけ。story_reason・story_shows があればその文で返す。"""

    name = "fake-plan-llm"

    def __init__(
        self,
        broken_select: bool = False,
        story_reason: str | None = None,
        story_shows: str | None = None,
    ):
        self.calls = {"query": 0, "story_query": 0, "select": 0}
        self.broken_select = broken_select
        self.story_reason = story_reason
        self.story_shows = story_shows
        self.seen: list[tuple[str, str]] = []

    def complete(self, system, user, schema=None):
        self.seen.append((system, user))
        if "候補：" not in user and "統計で見たこと：" in user:
            self.calls["story_query"] += 1
            return json.dumps(
                {"paraphrase": STORY_PARAPHRASE, "hyde": STORY_HYDE, "themes": []},
                ensure_ascii=False,
            )
        if "候補：" not in user:
            self.calls["query"] += 1
            text = user.split("悩み：", 1)[1].strip()
            return json.dumps(
                {
                    "paraphrase": text,
                    "hyde": f"{text}という気持ちを和らげる",
                    "themes": ["嫉妬・比較", "未知"],
                },
                ensure_ascii=False,
            )
        self.calls["select"] += 1
        if self.broken_select:
            return '{"selected": [{"candidate_id": "存在しない"}]}'
        fmt = re.search(r"形式：(\w)", user).group(1)
        worries = re.findall(r"^- (W\d{4})：", user, flags=re.M)
        cands = re.findall(r"^- (\S+?)｜(.+?)（(.+?)）", user, flags=re.M)
        if fmt == "S":
            cid, title, _ = cands[0]
            pick = {
                "candidate_id": cid,
                "reason": self.story_reason or f"{title}が統計の場面に重なる",
                "shows": self.story_shows or f"{title}の人物が、仕事を終えても気持ちを離せずにいる",
            }
            return json.dumps({"selected": [pick]}, ensure_ascii=False)
        picks, works, authors = [], set(), {}
        for cid, title, author in cands:
            if fmt in "AC" and title in works:
                continue
            if fmt == "D":
                if author in authors or len(authors) >= 2:
                    continue  # 1人1つずつ、2人まで
                authors[author] = "AB"[len(authors)]
            works.add(title)
            picks.append(
                {
                    "candidate_id": cid,
                    "reason": f"{title}が悩みに響く",
                    "worry_id": worries[len(picks) % len(worries)],
                    "side": authors.get(author, "") if fmt == "D" else "",
                }
            )
            limit = {"A": 4, "B": 5, "C": 5, "D": 2}[fmt]
            if len(picks) >= limit and (fmt != "D" or len(authors) == 2):
                break
        return json.dumps(
            {
                "selected": picks,
                "question": "あなたはどちらの考えに近いですか" if fmt == "D" else "",
            },
            ensure_ascii=False,
        )
