"""回の企画（SPEC §8.5・§8.6・§3 量産判定対策）。

悩み（形式C はテーマ）から、形式A〜D・S の plan_json を作る。
- 再使用間隔：直近10回の作品・直近5回の著者を主役にしない（検索の段階で外す）
- 同じクラスタの悩みは30日以内に主役にしない。形式A〜D の自動の選び方は同じ形式を3回続けない
- 一節は MMR で作品・著者が重ならないように候補を絞り、最終判断は LLM が理由つきで行う。
  LLM の選択が条件を満たさなければ、検索の順位で選ぶ（理由にそう書く）
- 候補が足りないときは企画を作らない（PlanError）
- 形式 S（設計 §6。版 1.5）：統計の流れ（storyline.choose）→ 回の的と研究（的の一覧と研究の台帳）→
  物語の順に決める（_plan_s）。組の仕事面の型があれば 2本立て（仕事面の章 coping_work と気持ちの面の
  章 coping。2本立ての設計 §6）。対処法の章ごとに先人の台帳（config/senjin.csv）のオーナーが
  確かめた行を 1 つまで選び、その人と作品は同じ回の物語から外す（§6.4）。物語は統計の流れの要約と
  回の的の文で探し（story_queries）、作品の終わりを外し、物語の種類を回して、選び役が「この場面が
  見せること」つきで 1 つ選ぶ（story_pick）。
  回ごとの変化（D-040）：最近の 5 回で使った統計の系列・的・研究と、直近 2 つの S の企画の物語の
  種類は後ろに回し、問いの言い回しと確かめ方の形は順に使う。例え話の人物は台帳
  （config/personas.yaml）から、最近の回と違う人を選ぶ（koten.plan.persona。2026-12-20 オーナー）。
  はじめの章の入り方と数字の 2 つの章の順も、直前の回と違うものを選ぶ（koten.plan.layout。
  2026-12-20 オーナー 質問2）。オーナーが確かめた名言（config/sayings.csv）のうち回の答えに合う
  ものを 1 つ、動画の始めか、答えの章 1 つの始めに置く（_place_saying。2026-12-28 オーナー）
"""

from __future__ import annotations

import copy
import json
import re
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from koten.authors import author_label
from koten.canon.build import author_id
from koten.db import CHECKERS
from koten.embed.encoder import Encoder
from koten.facts.select import recently_used, select_facts
from koten.facts.store import fact_shas, text_sha
from koten.findings import FINDING_ROLES, TARGET_KEY, finding_shas, findings_for, same_paper
from koten.ids import chunk_of
from koten.index.build import ndc_kind
from koten.index.search import Filter, HotIndex
from koten.llm import ChatLLM, fill, load_prompt, parse_json_object
from koten.number_words import KANJI_NUM, NUMBER_CLAIM
from koten.plan.layout import LEGACY, LayoutError, choose_layout, has_question, order_chapters
from koten.plan.persona import PersonaError, choose_persona, load_personas
from koten.plan.storyline import Storyline, StorylineError, choose
from koten.plan.targets import (
    HOWTO_SLOT,
    OLD_TABLE_NOTE,
    QUESTIONS_COUNT,
    STUDY_MAX,
    Basis,
    Pick,
    Target,
    Targets,
    TargetsError,
    checked_ok,
    choose_target,
    coping_basis,
    pair_for,
    person_names,
    read_targets,
    shows_problem,
    study_findings,
    target_sha,
)
from koten.ref.store import entries_for_words, ref_shas
from koten.ref.texts import load_canon
from koten.retrieve.search import (
    Queries,
    Reranker,
    Scored,
    apply_rerank,
    context_window,
    hybrid_search,
    transform_query,
)
from koten.sayings import (
    Saying,
    SayingsError,
    choose_saying,
    choose_topic,
    read_sayings,
    saying_sha,
    usable,
)
from koten.script.placeholders import short_section
from koten.senjin import Senjin, SenjinError, assign_senjin, read_senjin, senjin_sha
from koten.stats.keys import KeyFormatError, key_sha, parse_key
from koten.story.ledger import (
    ISSUE_SEP,
    SAFETY,
    StoryRow,
    load_story,
    scene_id,
    synopsis_id,
)
from koten.survey_publishers import load_publishers
from koten.worries.master import load_blocked_keywords

# 1.3：章の finding_ids（研究の一文。D-034）と、回の findings（一文の指紋の写し）
# 1.2：章の ref_ids（昔の辞書の語釈・時代の解釈）と、回の refs（本文の指紋の写し）
# 1.1：章の fact_ids と、回の facts（事実の指紋の写し）
PLAN_SCHEMA_VERSION = "1.3"
# 形式 S の企画（R2-1・R2-41）：storyline・stats（記号の sha）・thesis（回の筋）・notes・synopses・
# scenes と、章の basis（coping）・heading（study）・shows・kind（story）。A〜D は 1.3 のまま
# 1.5：2本立ての回の thesis.work（仕事面の型の回の筋）と章 coping_work、対処法の章（coping_work・
# coping）の senjin_id と回の senjin（先人の行の sha。2本立ての設計 §6.5）。1.4 の企画（thesis.work
# も coping_work の章も senjin_id も無い）は 1 つの型の回として読み、版も 1.4 のまま
# 1.6：見本 5 版の章の並び（opening → stats_past → stats_now → study → coping_work → coping →
# coping_extra → recap → story → ending）。3 つ目の対処法の章 coping_extra（thesis.extra）と、答えを
# まとめる章 recap（target_ids）。対処法の章に target_id。1.5 の企画（extra・recap が無い）も読める
PLAN_SCHEMA_VERSION_S = "1.6"
S_PLAN_VERSIONS = ("1.4", "1.5", PLAN_SCHEMA_VERSION_S)  # refresh_facts が版を変えない形式 S の企画
STATS_ROLES = ("stats_now", "stats_past")  # 形式 S の統計の 2 章（秒の余りと足りない分を回す）
# 1章に渡す研究の一文の数（渡す章は koten.findings.FINDING_ROLES。研究は脇役。D-034）
FINDINGS_PER_CHAPTER = 2
EPISODE_TOTAL_SEC = 720  # 12分の回を基準にする（SPEC §2）
# 形式 S の合計の下の端と上の端（11〜13 分）。答えの数（1〜3）で章の数が変わるので、章の目安の和を
# この間に収める（s_total_sec）。話を薄めて引き延ばさず、オーナーの決めた 10〜15 分も割らない
S_TOTAL_SEC = (660, 780)
ACTIVE_STATES = "state NOT IN ('discarded')"
FORMAT_LETTERS = ("A", "B", "C", "D", "S")  # ほかの文字は D に回さず断る（R2-2）
# 形式 S の物語の選び役（R2-10）：Ollama の num_ctx 4096 に収める system と user の字数の和。
# 1 行は一節 120 字・要旨 60 字・前 120 字・後 60 字・題 20 字・著者 12 字・章 31 字まで
STORY_PROMPT_MAX = 3500
STORY_RULES = "- 1つだけ選ぶ"  # 物語は 1 回 1 つ（R2-27）
# 選び役の理由に書かない数と増え方の言葉（プロンプトの reason の行と同じ。R2-35）。漢数字の数・
# 元号・割合の言い方は、的の一覧の文と同じ NUMBER_WORDS でも止める（裁き R7-9）
STORY_REASON_WORDS = re.compile(r"[0-9０-９]|増え|減っ|減り|上が|下が|変わらな|続け|年々")
# 理由で止める数の言い方（裁き R8-2）：「もう一度」「三日」「二人」の日・回・度・人は止めない
STORY_REASON_NUMBER = re.compile(
    rf"明治|大正|昭和|平成|令和|[{KANJI_NUM}数]+(?:年|割|倍)|{NUMBER_CLAIM.pattern}"
)
STORY_KIND_EPISODES = 2  # 物語の種類を回すとき見る、直近の形式 S の企画の数（R2-37）
QUESTION_NO = re.compile(r"[0-9]+")  # --question の言い回しの番号（ほかは的の鍵。R2-30）
# 形式 S の企画の注（dry-run に出す。R2-35・R2-37）
WEAK_STORY_NOTE = (
    "物語の当たりが弱い（選び役が選べず、検索の 1 位を使った。作り直すか、悩みを替えるかを決める）"
)
OLD_INDEX_NOTE = "索引に作品の終わり・種類の印が無い（uv run koten index build で作り直す）"
COPING_ROLES = ("coping_work", "coping", "coping_extra")  # 対処法の章（章の順。target_id を持つ）
SENJIN_ROLES = COPING_ROLES  # 先人の行を読む章（senjin_id を持つ。2本立ての設計 §6.3）


class PlanError(RuntimeError):
    """企画を作れない（候補が足りない・再使用間隔に当たる など）。その悩みは後回しにする。"""


class WorryIntervalError(PlanError):
    """同じクラスタの悩みを、間隔（worry_cluster_days）の内の回で使っている。"""


class StatsShortError(PlanError):
    """形式 S：悩みのテーマの統計が足りない（storyline.StorylineError の文のまま。R2-4）。"""


class NoTargetError(PlanError):
    """形式 S：悩みのテーマに合う的が、的の一覧に無い（R2-30）。

    保存せず、自動の企画は次の悩みへ。"""


@dataclass
class PlanConfig:
    query_prompt: str = "query_v1"
    select_prompt: str = "select_v1"
    rrf_k: int = 60
    fused_top: int = 50
    shortlist: int = 10
    work_episodes: int = 10
    author_episodes: int = 5
    worry_cluster_days: int = 30
    same_format_in_row_max: int = 2
    fact_episodes: int = 10  # 同じ背景の事実を、直近この回数のうちに使わない
    min_sec: int = 600
    max_sec: int = 900
    query_prefix: str = "query: "
    passage_prefix: str = "passage: "
    story_query_prompt: str = "story_query_v1"  # 形式 S の物語の検索（設計 §6.5）
    story_select_prompt: str = "story_select_v3"
    story_shortlist: int = 6  # 物語の選び役に見せる候補の数（R2-10）
    # 形式 S：統計の系列・的・研究を後ろに回す「最近」の回の数（R2-7・R2-30・R2-32）
    stat_episodes: int = 5
    skip_series: tuple[str, ...] = ()  # 統計の流れで単独で選ばない系列（割合の分母。R2-8）


@dataclass
class Planner:
    conn: sqlite3.Connection
    index: HotIndex
    encoder: Encoder
    llm: ChatLLM
    reranker: Reranker | None
    prompts_dir: Path
    config_dir: Path
    vocab: list[str]
    cfg: PlanConfig = field(default_factory=PlanConfig)
    log: Callable[[str], None] = lambda _: None
    # 形式 S の物語の選び役の、1 回の入力のトークン（R2-10。dry-run に出す。数えない LLM は None）
    last_select_tokens: int | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.formats = yaml.safe_load((self.config_dir / "formats.yaml").read_text("utf-8"))[
            "formats"
        ]

    # --- 再使用間隔 ---------------------------------------------------------

    def _recent_episode_ids(self, n: int) -> list[str]:
        rows = self.conn.execute(
            f"SELECT episode_id FROM episodes WHERE {ACTIVE_STATES} "
            "ORDER BY created_at DESC, episode_id DESC LIMIT ?",
            (n,),
        ).fetchall()
        return [r[0] for r in rows]

    def _recent(self, column: str, n: int) -> list[str]:
        ids = self._recent_episode_ids(n)
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        rows = self.conn.execute(
            f"SELECT DISTINCT {column} FROM usage WHERE role = 'main' AND {column} IS NOT NULL "
            f"AND episode_id IN ({marks})",
            ids,
        ).fetchall()
        return [r[0] for r in rows]

    def _with_aliases(self, person_ids: list[str]) -> list[str]:
        """代表の ID に、同じ人の別名の ID を足す（索引は別名の ID のまま持つため）。"""
        if not person_ids:
            return []
        canon = self._canonical()
        heads = {canon.get(p, p) for p in person_ids}
        return sorted(set(person_ids) | heads | {p for p, c in canon.items() if c in heads})

    def base_filter(self, **kw: Any) -> Filter:
        return Filter(
            exclude_caution=True,
            exclude_work_ids=self._recent("work_id", self.cfg.work_episodes),
            exclude_author_ids=self._with_aliases(
                self._recent("author_id", self.cfg.author_episodes)
            ),
            **kw,
        )

    def check_worry_cluster(self, worry: dict[str, Any], now: datetime) -> None:
        since = (now - timedelta(days=self.cfg.worry_cluster_days)).strftime("%Y-%m-%d %H:%M:%S")
        rows = self.conn.execute(
            f"SELECT episode_id, worry_ids FROM episodes WHERE {ACTIVE_STATES} AND created_at >= ?",
            (since,),
        ).fetchall()
        cluster = worry.get("cluster_id") or worry["worry_id"]
        for r in rows:
            for wid in json.loads(r["worry_ids"]):
                other = self.conn.execute(
                    "SELECT cluster_id FROM worries WHERE worry_id = ?", (wid,)
                ).fetchone()
                if wid == worry["worry_id"] or (other and other["cluster_id"] == cluster):
                    raise WorryIntervalError(
                        f"{worry['worry_id']} と同じクラスタの悩みを{self.cfg.worry_cluster_days}日"
                        f"以内の回（{r['episode_id']}）で使っています"
                    )

    def allowed_formats(self) -> list[str]:
        """同じ形式を same_format_in_row_max 回より多く続けない。使っていない順に並べる。"""
        rows = self.conn.execute(
            f"SELECT format FROM episodes WHERE {ACTIVE_STATES} ORDER BY created_at DESC, "
            "episode_id DESC"
        ).fetchall()
        recent = [r[0] for r in rows]
        n = self.cfg.same_format_in_row_max
        blocked = recent[0] if len(recent) >= n and len(set(recent[:n])) == 1 else None
        last_used = {f: (recent.index(f) if f in recent else len(recent) + 1) for f in "ABCD"}
        return sorted([f for f in "ABCD" if f != blocked], key=lambda f: -last_used[f])

    def _recent_plans(self, n: int | None = None) -> list[dict[str, Any]]:
        """取り消していない回の plan_json を新しい順に n 件（None なら全部）。

        読めない JSON は飛ばす。"""
        sql = (
            f"SELECT plan_json FROM episodes WHERE {ACTIVE_STATES} "
            "ORDER BY created_at DESC, episode_id DESC"
        )
        rows = self.conn.execute(sql) if n is None else self.conn.execute(sql + " LIMIT ?", (n,))
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                plan = json.loads(r[0])
            except (TypeError, ValueError):
                continue
            if isinstance(plan, dict):
                out.append(plan)
        return out

    def recent_stat_sources(self) -> set[str]:
        """最近の回で使った統計の出どころ（R2-7。統計の流れは後ろに回すだけで、外さない）：直近
        stat_episodes 回の企画の stats（版 1.4）と chapters[].stat_ids の記号を parse_key で読み、
        系列は series_id、stats.csv の行は stat_id。形の違う記号（KeyFormatError）は飛ばす。"""
        out: set[str] = set()
        for plan in self._recent_plans(self.cfg.stat_episodes):
            keys = [
                *(plan.get("stats") or {}),
                *(k for c in plan.get("chapters") or [] for k in c.get("stat_ids") or []),
            ]
            for key in keys:
                try:
                    out.add(parse_key(str(key)).ident)
                except KeyFormatError:
                    continue
        return out

    def _recent_story_kinds(self) -> tuple[str, ...]:
        """直近 STORY_KIND_EPISODES 個の形式 S の企画の、物語の章の種類（R2-37。種類の分からない ""
        は入れない。裁き R6-7）。"""
        s_plans = [p for p in self._recent_plans() if p.get("format") == "S"]
        kinds = (
            c.get("kind") or ""
            for p in s_plans[:STORY_KIND_EPISODES]
            for c in p.get("chapters") or []
            if c.get("role") == "story"
        )
        return tuple(dict.fromkeys(k for k in kinds if k))

    # --- 悩みの読み込みと検索 -----------------------------------------------

    def worry(self, worry_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM worries WHERE worry_id = ?", (worry_id,)).fetchone()
        if row is None:
            raise PlanError(f"{worry_id} という悩みはありません")
        w = dict(row)
        if w["status"] != "active":
            raise PlanError(
                f"{worry_id} は {w['status']} なので回を作れません（{w['blocked_reason']}）"
            )
        w["themes"] = json.loads(w["themes"] or "[]")
        return w

    def queries(self, worry: dict[str, Any]) -> Queries:
        return transform_query(
            self.conn,
            self.llm,
            self.prompts_dir,
            self.cfg.query_prompt,
            worry["worry_id"],
            worry["text_general"],
            self.vocab,
            known_themes=worry["themes"],
        )

    def search(self, q: Queries, flt: Filter, *, top: int | None = None) -> list[Scored]:
        fused = hybrid_search(
            self.index,
            self.encoder,
            q,
            flt,
            query_prefix=self.cfg.query_prefix,
            passage_prefix=self.cfg.passage_prefix,
            rrf_k=self.cfg.rrf_k,
            top=top or self.cfg.fused_top,
        )
        return apply_rerank(fused, self.reranker, q.text)

    # --- 選択 ---------------------------------------------------------------

    def diverse(
        self, items: list[Scored], n: int, *, key: str | None, per_key: int = 1
    ) -> list[Scored]:
        """MMR の考え方で、上から順に、同じ作品（か著者・人）が per_key 件を超えないように拾う。

        key="person" は、著者と訳者のだれか1人でも重なれば同じとみる（別名は1人にまとめる）。
        """
        out: list[Scored] = []
        counts: dict[str, int] = {}
        for s in items:
            keys: list[str] = []
            if key == "work":
                keys = [s.row["work_id"]]
            elif key == "author":
                keys = ["・".join(s.row.get("author_ids") or [s.row["work_id"]])]
            elif key == "person":
                keys = self.people(s.row)
            if any(counts.get(k, 0) >= per_key for k in keys):
                continue
            for k in keys:
                counts[k] = counts.get(k, 0) + 1
            out.append(s)
            if len(out) >= n:
                break
        return out

    def _canonical(self) -> dict[str, str]:
        if not hasattr(self, "_canon"):
            self._canon = {
                r[0]: r[1] for r in self.conn.execute("SELECT person_id, canonical_id FROM persons")
            }
        return self._canon

    def people(self, row: dict[str, Any]) -> list[str]:
        """一節の人：著者と訳者（訳書の一節は訳者の文章でもある）。別名は代表の ID にまとめる。

        著者の分からない作品は、作品の ID を1人とみる。
        """
        canon = self._canonical()
        out: list[str] = []
        for pid in [*(row.get("author_ids") or []), *(row.get("translator_ids") or [])]:
            c = canon.get(pid, pid)
            if c not in out:
                out.append(c)
        return out or [row["work_id"]]

    def _same_person(self, picks: list[dict[str, Any]]) -> bool:
        seen: set[str] = set()
        for p in picks:
            ids = set(self.people(self._row(p)))
            if ids & seen:
                return True
            seen |= ids
        return False

    def select_messages(
        self,
        fmt: str,
        worries: list[dict[str, Any]],
        shortlist: list[Scored],
        rules: str,
        *,
        prompt: str | None = None,
        extra: dict[str, str] | None = None,
        line: Callable[[Scored], str] | None = None,
    ) -> tuple[str, str]:
        """選び役に送る (system, user)。llm_select が送り、形式 S の story_pick が長さを測る。

        prompt は prompts/<prompt>.md（無ければ cfg.select_prompt）、extra は user のひな形にだけ
        差し込む値、line は候補 1 つの行（無ければ形式 A〜D の行）。"""
        system_tpl, user_tpl = load_prompt(self.prompts_dir, prompt or self.cfg.select_prompt)
        system = fill(system_tpl, rules=rules)
        worry_lines = "\n".join(f"- {w['worry_id']}：{w['text_general']}" for w in worries)
        user = fill(
            user_tpl,
            format_name=f"{fmt} {self.formats[fmt]['name']}",
            worries=worry_lines,
            candidates="\n".join((line or _select_line)(s) for s in shortlist),
            **(extra or {}),
        )
        return system, user

    def llm_select(
        self,
        fmt: str,
        worries: list[dict[str, Any]],
        shortlist: list[Scored],
        rules: str,
        check: Callable[[list[dict[str, Any]]], str | None],
        fallback: list[dict[str, Any]],
        *,
        prompt: str | None = None,
        extra: dict[str, str] | None = None,
        line: Callable[[Scored], str] | None = None,
        keep: tuple[str, ...] = (),
    ) -> tuple[list[dict[str, Any]], str, bool]:
        """LLM に最終選択をさせる。戻り値は（選択, 問いかけ, LLM の選択を使ったか）。

        送る文は select_messages（prompt・extra・line はそのまま渡す）。check が断りの文を返したら、
        その文は渡さずに同じプロンプトで聞き直す（3 回まで）。keep は LLM の selected の項目から
        選びに写す鍵（形式 S は ("shows",)）。"""
        system, user = self.select_messages(
            fmt, worries, shortlist, rules, prompt=prompt, extra=extra, line=line
        )
        allowed = {s.candidate_id for s in shortlist}
        for _ in range(3):
            try:
                d = parse_json_object(self.llm.complete(system, user, None))
            except ValueError:
                continue
            picks = [
                {
                    "candidate_id": str(p.get("candidate_id")),
                    "reason": str(p.get("reason") or "").strip(),
                    "worry_id": str(p.get("worry_id") or "") or worries[0]["worry_id"],
                    "side": str(p.get("side") or "").strip(),
                    **{k: str(p.get(k) or "").strip() for k in keep},
                }
                for p in d.get("selected") or []
                if isinstance(p, dict)
            ]
            if any(p["candidate_id"] not in allowed for p in picks):
                continue
            if len({p["candidate_id"] for p in picks}) != len(picks):
                continue
            why = check(picks)
            if why is None:
                return picks, str(d.get("question") or "").strip(), True
            self.log(f"  選び直し：{why}")
        self.log("  LLM の選択が条件を満たさなかったので、検索の順位で選びます")
        return fallback, "", False

    # --- 形式ごとの企画 -----------------------------------------------------

    def plan(
        self,
        fmt: str,
        *,
        worry_id: str | None = None,
        theme: str | None = None,
        work_id: str | None = None,
        force: bool = False,
        now: datetime | None = None,
        question: str | None = None,
    ) -> dict[str, Any]:
        """回の企画。question は形式 S の問いの言い回しの番号（1〜3）か的の鍵（--question）。"""
        now = now or datetime.now(UTC)
        if fmt not in FORMAT_LETTERS or fmt not in self.formats:
            raise PlanError(f"形式 {fmt} はありません（A〜D・S）")
        if question is not None and fmt != "S":
            raise PlanError("--question は形式 S だけ")
        if fmt == "C":
            return self._plan_c(theme, worry_id, force, now)
        if worry_id is None:
            raise PlanError(f"形式 {fmt} には悩み（--worry）が必要です")
        worry = self.worry(worry_id)
        if not force:
            self.check_worry_cluster(worry, now)
        if fmt == "S":
            return self._plan_s(worry, now, question=question)
        if fmt == "A":
            return self._plan_a(worry, now)
        if fmt == "B":
            return self._plan_b(worry, work_id, now)
        return self._plan_d(worry, now)

    def _passages_range(self, fmt: str) -> tuple[int, int]:
        p = self.formats[fmt]["passages"]
        return int(p["min"]), int(p["max"])

    def _plan_a(self, worry: dict[str, Any], now: datetime) -> dict[str, Any]:
        lo, hi = self._passages_range("A")
        q = self.queries(worry)
        ranked = self.search(q, self.base_filter())
        shortlist = self.diverse(ranked, self.cfg.shortlist, key="person")
        if len(shortlist) < lo:
            raise PlanError(
                f"別々の人（著者か訳者）の候補が{len(shortlist)}つしかありません（{lo}つ必要）"
            )

        def check(picks: list[dict[str, Any]]) -> str | None:
            works = [self._row(p)["work_id"] for p in picks]
            if not lo <= len(picks) <= hi:
                return "数"
            if len(set(works)) != len(works):
                return "作品の重複"
            return "同じ人" if self._same_person(picks) else None

        fallback = [self._auto_pick(s, worry["worry_id"]) for s in shortlist[: min(hi, 5)]]
        rules = (
            f"- {lo}〜{hi}個を選ぶ。すべて別々の作品・別々の人（著者か訳者）から選ぶ。\n"
            "- 悩みの理解が深まる順（共感 → 見方を変える → 前へ進む）に並べる。"
        )
        picks, _, by_llm = self.llm_select("A", [worry], shortlist, rules, check, fallback)
        self._index_rows(shortlist)
        chapters = self._chapters("A", [[p] for p in picks], [worry], themes=q.themes)
        return self._plan_json("A", [worry], q.themes, chapters, picks, by_llm, [q], now)

    def _plan_b(self, worry: dict[str, Any], work_id: str | None, now: datetime) -> dict[str, Any]:
        lo, hi = self._passages_range("B")
        q = self.queries(worry)
        flt = self.base_filter()
        if work_id is None:
            # 悩みに合う候補が多い作品から、一節が足りるものを選ぶ
            scores: dict[str, float] = {}
            for s in self.search(q, flt):
                scores[s.row["work_id"]] = scores.get(s.row["work_id"], 0.0) + s.rrf
            ordered = sorted(scores, key=lambda w: -scores[w])[:10]  # 上位10作品まで試す
        else:
            ordered = [work_id]
        for wid in ordered:
            ranked = self.search(q, self.base_filter(only_work_ids=[wid]), top=30)
            if len(ranked) >= lo:
                break
        else:
            raise PlanError(f"1作品で{lo}つ以上の一節がそろう作品がありません")
        shortlist = ranked[: max(self.cfg.shortlist, hi)]
        title = shortlist[0].row["title"]

        themes = {t for s in shortlist for t in s.row["themes"]}
        others = self._worries_with_themes(themes, exclude={worry["worry_id"]}, limit=4)
        worries = [worry, *others]
        if len(worries) < 3:
            raise PlanError(
                f"『{title}』を当てはめる悩みが{len(worries)}つしかありません（3つ必要）"
            )

        def check(picks: list[dict[str, Any]]) -> str | None:
            if not lo <= len(picks) <= hi:
                return "数"
            used = {p["worry_id"] for p in picks}
            if not used <= {w["worry_id"] for w in worries} or len(used) < 3:
                return "悩みの数"
            return None if worry["worry_id"] in used else "最初の悩み"

        fallback = [
            self._auto_pick(s, worries[i % len(worries)]["worry_id"])
            for i, s in enumerate(shortlist[: min(hi, max(lo, len(worries)))])
        ]
        rules = (
            f"- 『{title}』の一節から{lo}〜{hi}個を選ぶ。\n"
            "- それぞれの一節を、悩み一覧のどれか1つに当てはめ、worry_id に書く。"
            f"3つ以上の悩みを使い、{worry['worry_id']} は必ず使う。\n"
            "- 作品の流れが分かる順（本の中の順）に並べる。"
        )
        picks, _, by_llm = self.llm_select("B", worries, shortlist, rules, check, fallback)
        # 一節を当てはめなかった悩みは回に入れない（使ったことにして30日の間隔で止めないように）
        used = {p["worry_id"] for p in picks}
        worries = [w for w in worries if w["worry_id"] in used]
        self._index_rows(shortlist)
        groups = _group_by(picks, "worry_id")
        plan = self._chapters("B", groups, worries, themes=q.themes)
        out = self._plan_json("B", worries, q.themes, plan, picks, by_llm, [q], now)
        out["work_id"] = shortlist[0].row["work_id"]
        return out

    def _plan_c(
        self, theme: str | None, worry_id: str | None, force: bool, now: datetime
    ) -> dict[str, Any]:
        lo, hi = self._passages_range("C")
        if theme is None:
            if worry_id is None:
                raise PlanError("形式C にはテーマ（--theme）か悩み（--worry）が必要です")
            theme = (self.worry(worry_id)["themes"] or [None])[0]
            if theme is None:
                raise PlanError(f"{worry_id} にテーマがありません")
        if theme not in self.vocab:
            raise PlanError(f"テーマ「{theme}」は統制語彙にありません")
        worries = self._worries_with_themes({theme}, exclude=set(), limit=3, first=worry_id)
        if not force:
            for w in worries:
                self.check_worry_cluster(w, now)
        if len(worries) < 3:
            raise PlanError(f"テーマ「{theme}」の悩みが{len(worries)}つしかありません（3つ必要）")

        shortlist: list[Scored] = []
        used_people: set[str] = set()
        queries = []
        per_worry: dict[str, list[Scored]] = {}
        for w in worries:
            q = self.queries(w)
            queries.append(q)
            ranked = [
                s
                for s in self.search(q, self.base_filter())
                if not set(self.people(s.row)) & used_people
            ]
            picks = self.diverse(ranked, 4, key="person")
            per_worry[w["worry_id"]] = picks
            for s in picks:
                if s.candidate_id not in {x.candidate_id for x in shortlist}:
                    shortlist.append(s)
            used_people.update(x for s in picks[:2] for x in self.people(s.row))
        if any(not v for v in per_worry.values()):
            raise PlanError("一節が見つからない悩みがあります")

        def check(picks: list[dict[str, Any]]) -> str | None:
            works = [self._row(p)["work_id"] for p in picks]
            if not lo <= len(picks) <= hi or len(set(works)) != len(works):
                return "数か作品の重複"
            if self._same_person(picks):
                return "同じ人"
            counts = _group_by(picks, "worry_id")
            if {p[0]["worry_id"] for p in counts} != {w["worry_id"] for w in worries}:
                return "悩みの割り当て"
            return None if all(1 <= len(g) <= 2 for g in counts) else "1つの悩みに3つ以上"

        # 検索の順位で選ぶとき：まず各悩みに1つずつ、次に5つになるまで2つ目を足す
        fallback: list[dict[str, Any]] = []
        taken: set[str] = set()
        goal = min(hi, max(lo, 5))
        for _ in range(2):
            for w in worries:
                if len(fallback) >= goal:
                    break
                s = next(
                    (s for s in per_worry[w["worry_id"]] if not set(self.people(s.row)) & taken),
                    None,
                )
                if s is not None:
                    fallback.append(self._auto_pick(s, w["worry_id"]))
                    taken.update(self.people(s.row))
        rules = (
            f"- 3つの悩みそれぞれに1〜2個ずつ、合わせて{lo}〜{hi}個を選び、worry_id に"
            "当てはめる悩みを書く。\n- すべて別々の作品・別々の人（著者か訳者）から選ぶ。"
        )
        picks, _, by_llm = self.llm_select("C", worries, shortlist, rules, check, fallback)
        self._index_rows(shortlist)
        groups = _group_by(picks, "worry_id")
        chapters = self._chapters("C", groups, worries, themes=[theme])
        return self._plan_json("C", worries, [theme], chapters, picks, by_llm, queries, now)

    def _plan_d(self, worry: dict[str, Any], now: datetime) -> dict[str, Any]:
        lo, hi = self._passages_range("D")
        q = self.queries(worry)
        ranked = self.search(q, self.base_filter())
        shortlist = self.diverse(ranked, 12, key="author", per_key=3)
        authors = {"・".join(s.row.get("author_ids") or []) for s in shortlist}
        if len(authors) < 2:
            raise PlanError("2人以上の著者の候補がそろいません")

        def check(picks: list[dict[str, Any]]) -> str | None:
            if not lo <= len(picks) <= hi:
                return "数"
            sides: dict[str, set[str]] = {}
            for p in picks:
                sides.setdefault(p["side"], set()).add(
                    "・".join(self._row(p).get("author_ids") or [])
                )
            if set(sides) != {"A", "B"}:
                return "A と B"
            if any(len(v) != 1 for v in sides.values()) or sides["A"] == sides["B"]:
                return "1つの側に1人"
            return None

        rules = (
            f"- 同じ悩みに逆の見方をしている2人の著者を選び、合わせて{lo}〜{hi}個の一節を選ぶ。\n"
            '- 片方の著者の一節は side を "A"、もう片方は "B" にする（1つの側は1人の著者だけ）。\n'
            "- 2人の考えが本当に逆向きになるように選ぶ。似た考えなら選ばない。"
        )
        # 対立かどうかは検索の順位では決められないので、LLM が選べなければ企画を作らない
        picks, question, by_llm = self.llm_select("D", [worry], shortlist, rules, check, [])
        if not by_llm:
            raise PlanError("逆の見方をしている2人の著者を選べませんでした")
        self._index_rows(shortlist)
        groups = [[p for p in picks if p["side"] == side] for side in ("A", "B")]
        chapters = self._chapters("D", groups, [worry], themes=q.themes)
        out = self._plan_json("D", [worry], q.themes, chapters, picks, by_llm, [q], now)
        out["question"] = question
        return out

    def _plan_s(
        self, worry: dict[str, Any], now: datetime, *, question: str | None = None
    ) -> dict[str, Any]:
        """形式 S の企画（設計 §6。版 1.5）。決める順は R2-28：統計の流れ → 回の的と研究 → 物語。

        統計が足りなければ StatsShortError、悩みのテーマに合う的が一覧に無ければ NoTargetError
        （どちらも保存せず、自動の企画は次の悩みへ）。回の問い・答え・提案・確かめ方の文は的の一覧
        から写す（LLM に書かせない）。テーマはどれも悩みの検索のテーマ q.themes（悩み自身のものが
        先・3 つまで。§6.4）、除外の言葉はどれも config の blocked_keywords.yaml。

        組の仕事面の型があれば 2本立て（2本立ての設計 §6）：仕事面の対処法の組も作り、回の筋に
        work を、章に coping_work を足す。回の問い・答え・確かめ方と物語の選び役に渡す文は、気持ちの
        面の型のまま（§6.2・§6.6。選び役の入力の長さも今のまま）。

        先人（§6.4）は物語より前に、対処法の章ごと（coping_work → coping）に台帳から 1 行まで
        選び（_pick_senjin）、章に senjin_id、回に senjin（行の sha）を書く。その人と作品は同じ回の
        物語の候補から外すが、最近の回の作品・人の数（usage の表）には入れない。台帳に問題が
        あれば PlanError（全部か何もしないか）。

        例え話の人物は最後に、台帳（config/personas.yaml）から最近の形式 S の回と違う人を選び、
        persona に写す（koten.plan.persona.choose_persona。台帳に問題があれば PlanError）。

        はじめの章の入り方と数字の 2 つの章の順（layout）は、章を組む前に、最近の形式 S の企画の
        layout から直前と違うものを選ぶ（koten.plan.layout.choose_layout。回の問いの無い企画は
        「回の問いから」を、合う名言の無い企画は「名言から」を選ばない）。今→昔なら stats_now の章を
        stats_past の章の前に置いてから章の ID を振る。

        名言（2026-12-28 オーナー）は 1 本に 1 つまで：入り方が「名言から」ならはじめの章に、ほかの
        入り方なら答えの章 1 つに saying_id を書き、回に saying（行の sha）を書く。答えの章に置く
        ときは、その章の昔の人の話の代わりにする（_place_saying）。合う名言が無ければ、どちらの鍵も
        書かない（今までと同じ企画）。"""
        _, key = parse_question(question)  # 形の違う --question は、LLM を呼ぶ前に断る
        q = self.queries(worry)
        blocked = load_blocked_keywords(self.config_dir)
        try:
            line = choose(
                self.conn,
                worry["text_general"],
                q.themes,
                encoder=self.encoder,
                query_prefix=self.cfg.query_prefix,
                recent=self.recent_stat_sources(),
                blocked=blocked,
                skip_series=set(self.cfg.skip_series),
                now=now,
            )
        except StorylineError as e:
            raise StatsShortError(str(e)) from e
        try:
            targets = read_targets(self.config_dir, names=person_names(self.conn))
        except TargetsError as e:
            raise PlanError(f"的の一覧に問題がある（{e}）") from e
        try:  # 例え話の人物の台帳（選ぶのは最後。台帳の問題は LLM を呼ぶ前に断る）
            personas = load_personas(self.config_dir)
        except PersonaError as e:
            raise PlanError(f"例え話の人物の台帳に問題がある（{e}）") from e
        recent = self._recent_plans(self.cfg.stat_episodes)
        pick_t = self._pick_target(
            targets,
            worry,
            q.themes,
            key,
            recent={t for p in recent for t in used_target_ids(p)},
            blocked=blocked,
        )
        target, work = pick_t.mind, pick_t.work
        extra = self._pick_extra(
            targets,
            q.themes,
            pick_t,
            recent={t for p in recent for t in used_target_ids(p)},
            blocked=blocked,
            worry_text=worry["text_general"],
        )
        basis = coping_basis(self.conn, target, blocked=blocked)
        work_basis = coping_basis(self.conn, work, blocked=blocked) if work else None
        extra_basis = coping_basis(self.conn, extra, blocked=blocked) if extra else None
        bases = [b for b in (work_basis, basis, extra_basis) if b]
        read = {f for b in bases for f in basis_chapter(b, one=len(bases) > 1)["finding_ids"]}
        study, heading = self._study_s(
            target,
            work,
            used={x for b in bases for x in (b.why, b.tested) if x} | same_paper(self.conn, read),
            blocked=blocked,
            recent={
                f
                for p in recent
                for c in p.get("chapters") or []
                for f in c.get("finding_ids") or []
            },
        )
        thesis = self._thesis(worry, target, basis, targets.howto_forms, question)
        notes = list(basis.notes)
        if work is not None and work_basis is not None:
            thesis["work"] = self._thesis_work(work, work_basis, targets.howto_forms)
            # 仕事面の型の注には「仕事面の型 鍵：」を付ける。研究の表が古いときの注は型に
            # よらないので付けない。同じ注は 2 度書かない
            for n in work_basis.notes:
                note = n if n == OLD_TABLE_NOTE else f"仕事面の型 {work.target_id}：{n}"
                if note not in notes:
                    notes.append(note)
        if extra is not None and extra_basis is not None:
            thesis["extra"] = self._thesis_extra(extra, extra_basis, targets.howto_forms)
            for n in extra_basis.notes:
                note = n if n == OLD_TABLE_NOTE else f"もう一つの的 {extra.target_id}：{n}"
                if note not in notes:
                    notes.append(note)
        # 先人は物語より前に、対処法の章の順（仕事面 → 気持ちの面 → もう一つ）に選ぶ（同じ行・同じ人
        # は 1 回に 1 度。§6.4）
        sides = {"coping_work": work, "coping": target, "coping_extra": extra}
        senjin = self._pick_senjin(targets, sides, recent)
        chosen = [x for x in senjin.values() if x is not None]
        ex_works, ex_people = self._senjin_story_excludes(chosen)
        sq = self.story_queries(worry, line, target)
        pick, by_llm = self.story_pick(
            worry,
            line,
            target,
            sq,
            recent_kinds=self._recent_story_kinds(),
            exclude_work_ids=ex_works,
            exclude_author_ids=ex_people,
        )
        story_ids = story_ids_for(self.conn, self._row(pick))
        said, said_before = self._sayings(targets, chosen, pick)
        # 動画の始めの名言は、見る人の悩み（仕事面の的があれば、その的）に合うもの
        others = [t.target_id for t in sides.values() if t is not None]
        first = choose_saying(
            said, (work or target).target_id, q.themes, also=others, recent=said_before
        )
        # 入り方と数字の章の順（2026-12-20 オーナー 質問2）：直前の形式 S の回と違うもの
        try:
            layout = choose_layout(
                [p.get("layout") for p in self._recent_plans() if p.get("format") == "S"],
                question=has_question({"thesis": thesis}),
                saying=first is not None,
            )
        except LayoutError as e:  # 前の企画の layout が壊れている
            raise PlanError(f"前の回の企画の入り方が読めません：{e}") from e
        # 名言を置く章（1 本に 1 つまで）。答えの章に置くときは、その章の昔の人の
        # 話の代わりにする
        if layout["opening"] == "saying":
            place = ("opening", first) if first else None
        else:
            place = choose_topic(
                said,
                [(role, t.target_id, t.themes) for role, t in sides.items() if t is not None],
                empty=[role for role, x in senjin.items() if x is None],
                recent=said_before,
            )
        if place is not None and place[0] in senjin:
            senjin[place[0]] = None
            chosen = [x for x in senjin.values() if x is not None]
        notes += senjin_notes(self.conn, chosen)
        chapters = self._chapters_s(
            [worry],
            line,
            pick,
            story_ids=story_ids,
            themes=q.themes,
            target=target,
            basis=basis,
            study=study,
            work=work,
            work_basis=work_basis,
            extra=extra,
            extra_basis=extra_basis,
            study_heading=heading,
            senjin_ids={role: x.senjin_id if x else None for role, x in senjin.items()},
            saying_ids={place[0]: place[1].saying_id} if place else None,
            layout=layout,
        )
        if not by_llm:
            notes.append(WEAK_STORY_NOTE)
        # オーナーか、オーナーが任せた Claude が確かめていない的（2026-12-10 オーナー）
        for t in (target, work, extra):
            if t is not None and not checked_ok(t, targets.howto_forms):
                notes.append(
                    f"的 {t.target_id} の文は、オーナーがまだ確かめていない"
                    "（uv run koten targets list）"
                )
        if not self.index.has_marks:
            notes.append(OLD_INDEX_NOTE)
        notes += story_ids.notes
        plan = self._plan_json("S", [worry], q.themes, chapters, [pick], by_llm, [q, sq], now)
        plan.update(
            schema_version=PLAN_SCHEMA_VERSION_S,
            storyline=line.as_json(),
            stats={k: key_sha(d) for k, d in line.stats.items()},
            thesis=thesis,
            # 先人の行の指紋（台本のときに変わっていれば知らせる。統計・あらすじと同じ。§6.5）
            senjin={x.senjin_id: senjin_sha(x) for x in chosen},
            notes=notes,
            synopses=story_ids.synopses,
            scenes=story_ids.scenes,
        )
        # 例え話の人物（2026-12-20 オーナー 質問3）：最近の形式 S の回と違う人を台帳から選ぶ。企画の
        # 版は上げない（任意の鍵。人物の無い企画は koten script が書く前に同じ選び方で足す）
        plan["persona"] = choose_persona(
            personas, [p.get("persona") for p in self._recent_plans() if p.get("format") == "S"]
        )
        # 入り方と数字の章の順（persona と同じく版を上げない任意の鍵。無い企画は koten script が
        # 入り方だけ選んで書き足す）
        plan["layout"] = layout
        if place:  # 名言の行の指紋（任意の鍵。台本のときに変わっていれば知らせる。senjin と同じ）
            plan["saying"] = {place[1].saying_id: saying_sha(place[1])}
        return plan

    def _pick_target(
        self,
        targets: Targets,
        worry: dict[str, Any],
        themes: list[str],
        key: str | None,
        *,
        recent: set[str],
        blocked: dict[str, list[str]],
    ) -> Pick:
        """回の的（R2-30）：--question の的の鍵（一覧にあり、悩みのテーマと重なる）か、choose_target
        （最近の回で使った的は後ろ。悩みの文に近い的が先）の的を、仕事面と気持ちの面の組（Pick）にして
        返す。合う的が無ければ NoTargetError。"""
        if key is not None:
            t = targets.get(key)
            if t is None:
                raise PlanError(
                    f"--question の {key} は的の一覧に無い"
                    "（的の鍵は uv run koten targets list で見る）"
                )
            if not set(t.themes) & set(themes):
                raise PlanError(
                    f"的 {key} のテーマ（{'・'.join(t.themes)}）が、悩みのテーマ"
                    f"（{'、'.join(themes)}）と重ならない"
                )
            return pair_for(targets, t)
        t = choose_target(
            self.conn,
            targets,
            themes,
            recent=recent,
            blocked=blocked,
            worry_text=worry["text_general"],
            encoder=self.encoder,
            query_prefix=self.cfg.query_prefix,
        )
        if t is None:
            raise NoTargetError(
                f"的が無い（テーマ：{'、'.join(themes)}。問いは「{worry['text_general']}とき、"
                "何ができるのか」になる。Claude が config/coping_targets.yaml に的を下書きし、"
                "オーナーが確かめてから作る）"
            )
        return pair_for(targets, t)

    def _pick_extra(
        self,
        targets: Targets,
        themes: list[str],
        pick: Pick,
        *,
        recent: set[str],
        blocked: dict[str, list[str]],
        worry_text: str,
    ) -> Target | None:
        """3 つ目の対処法の的（版 1.6）：回の的（気持ちの面と、あれば仕事面）と、仕事面の的すべてを
        除いた、気持ちの面の的だけから choose_target で 1 つ。無ければ None（coping_extra の章も
        無い）。"""
        exclude = {pick.mind.target_id} | {t.target_id for t in targets.targets if t.side == "work"}
        if pick.work is not None:
            exclude.add(pick.work.target_id)
        return choose_target(
            self.conn,
            targets,
            themes,
            recent=recent,
            blocked=blocked,
            worry_text=worry_text,
            encoder=self.encoder,
            query_prefix=self.cfg.query_prefix,
            exclude=exclude,
        )

    def _pick_senjin(
        self,
        targets: Targets,
        sides: Mapping[str, Target | None],
        recent: Iterable[Mapping[str, Any]],
    ) -> dict[str, Senjin | None]:
        """対処法の章（sides：章の役 → 型。coping_work → coping → coping_extra の順）ごとの先人の行
        （2本立ての設計 §6.4）。型の無い章（1 つの型の回の coping_work・3 つ目の無い回の
        coping_extra）は入れない。

        最近の行は、recent の企画（直近 stat_episodes 回）の章の senjin_id（版 1.4 の企画には無い
        ので数えない）。同じ行も同じ人（person_id。空なら person_ja）も 1 回に 1 度で、章をまとめて
        選ぶ（assign_senjin：いちばん多くの章に行が入る組。同じ数なら前の章から並びの良い行）。
        台帳が無い・列の行だけなら、どの章も None。台帳に問題があれば PlanError。"""
        try:
            rows = read_senjin(self.config_dir, target_ids=[t.target_id for t in targets.targets])
        except SenjinError as e:
            raise PlanError(f"先人の台帳に問題がある（{e}）") from e
        used = {
            str(c["senjin_id"])
            for p in recent
            for c in p.get("chapters") or []
            if c.get("senjin_id")
        }
        roles = [(role, t.target_id) for role, t in sides.items() if t is not None]
        return assign_senjin(rows, roles, recent=used)

    def _sayings(
        self, targets: Targets, senjin: Iterable[Senjin], pick: Mapping[str, Any]
    ) -> tuple[list[Saying], list[str]]:
        """この回で使える名言（オーナーが確かめた行。台帳の順）と、前の回の名言の ID（新しい順）。

        同じ回の昔の人・物語の作者と同じ人の言葉と、物語と同じ作品の言葉は除く（1 本に同じ人が 2 度
        出ない）。直近 work_episodes 回で使った言葉も除く（作品の再使用間隔と同じ）。台帳が無ければ
        空。台帳に問題があれば PlanError。"""
        try:
            rows = read_sayings(self.config_dir, target_ids=[t.target_id for t in targets.targets])
        except SayingsError as e:
            raise PlanError(f"名言の台帳に問題がある（{e}）") from e
        story = self._row(pick)
        rows_s = list(senjin)
        ids = [x.person_id for x in rows_s if x.person_id] + list(story.get("author_ids") or [])
        names = [x.person_ja for x in rows_s] + list(story.get("author_names") or [])
        before = [k for p in self._recent_plans() for k in p.get("saying") or {}]
        lately = {
            k for p in self._recent_plans(self.cfg.work_episodes) for k in p.get("saying") or {}
        }
        ok = usable(
            rows, people=[*self._with_aliases(ids), *names], works=[str(story.get("work_id") or "")]
        )
        return [s for s in ok if s.saying_id not in lately], before

    def _senjin_story_excludes(self, rows: Iterable[Senjin]) -> tuple[list[str], list[str]]:
        """先人の行の作品と人（同じ回の物語の候補から外す。2本立ての設計 §6.4）：作品は
        passage_id の作品記号の canon:{作品記号}、人は person_id か、無ければ canon.yaml のその
        作品の作者（author_id）。人は別名の ID も足す（_with_aliases）。"""
        canon = load_canon(self.config_dir)
        works: list[str] = []
        people: list[str] = []
        for r in rows:
            key = r.passage_id.partition(":")[0] if r.passage_id else ""
            if key:
                works.append(f"canon:{key}")
            if r.person_id:
                people.append(r.person_id)
            elif key and (aid := author_id(canon.get(key) or {})):
                people.append(aid)
        return sorted(set(works)), self._with_aliases(people)

    def _thesis(
        self,
        worry: dict[str, Any],
        target: Target,
        basis: Basis,
        forms: tuple[str, ...],
        question: str | None,
    ) -> dict[str, Any]:
        """回の筋（R2-30・R2-41）。問い・答え・提案・確かめ方の文は的の一覧から写す（LLM に
        書かせない・言い換えさせない。2026-11-30 オーナー：1a・2a）。問いの言い回しは --question の
        番号か、同じ的を使った回の数 % 3 + 1 番目。確かめ方の形は、的を使った回（どの的でも）の
        数 % 3 + 1 番目。どちらも取り消した回は数えない。2本立ての回では target は気持ちの面の型で、
        数えるのも thesis.target_id だけ（確かめ方の形は回ごとに 1 つ進む。仕事面の型の回の筋は
        _thesis_work）。"""
        used = [(p.get("thesis") or {}).get("target_id") for p in self._recent_plans()]
        no, _ = parse_question(question)
        q_no = no or sum(t == target.target_id for t in used) % len(target.questions) + 1
        h_no = sum(bool(t) for t in used) % len(forms) + 1
        return {
            **thesis_body(target, basis, q_no),
            "howto_no": h_no,
            "howto": forms[h_no - 1].replace(HOWTO_SLOT, target.howto_note),
            "sha": target_sha(target, forms),
        }

    def _thesis_work(self, work: Target, basis: Basis, forms: tuple[str, ...]) -> dict[str, Any]:
        """2本立ての回の仕事面の型の回の筋（thesis.work。2本立ての設計 §6.2・§6.5）：鍵・文・
        問いの言い回しの番号と文・答え・提案・型の sha。文は的の一覧から写す（_thesis と同じ）。
        言い回しは、取り消していない回のうち thesis.work.target_id が同じ回の数 % 3 + 1 番目
        （型ごとに数える。--question の番号は気持ちの面の問いの番号）。確かめ方は持たない（気持ちの
        面の章で 1 回だけ。§6.3）。work の無い企画（版 1.4・1 つの型の回）は数えない。"""
        used = [
            ((p.get("thesis") or {}).get("work") or {}).get("target_id")
            for p in self._recent_plans()
        ]
        q_no = sum(t == work.target_id for t in used) % len(work.questions) + 1
        return {**thesis_body(work, basis, q_no), "sha": target_sha(work, forms)}

    def _thesis_extra(self, extra: Target, basis: Basis, forms: tuple[str, ...]) -> dict[str, Any]:
        """3 つ目の対処法の回の筋（thesis.extra。版 1.6）：_thesis_work と同じ形（鍵・文・問いの言い
        回しの番号と文・答え・提案・型の sha。確かめ方は持たない）。言い回しは、取り消していない
        回のうち thesis.extra.target_id が同じ回の数 % 3 + 1 番目。extra の無い企画は数えない。"""
        used = [
            ((p.get("thesis") or {}).get("extra") or {}).get("target_id")
            for p in self._recent_plans()
        ]
        q_no = sum(t == extra.target_id for t in used) % len(extra.questions) + 1
        return {**thesis_body(extra, basis, q_no), "sha": target_sha(extra, forms)}

    def _study_s(
        self,
        mind: Target,
        work: Target | None,
        *,
        used: set[str],
        blocked: dict[str, list[str]],
        recent: set[str],
    ) -> tuple[list[str], str]:
        """「今の働く人では」の章の研究と見出し（R2-32。2本立ての設計 §6.3）：対処法で使った研究
        （used）を除いた関係の研究を、気持ちの面の型 → 仕事面の型の順に、合わせて STUDY_MAX 件
        まで（同じ論文は 1 度だけ）。見出しは 1 件目の研究の型の study_heading（研究が無ければ
        気持ちの面の型の見出し。章は作らない）。"""
        found: list[tuple[str, Target]] = []
        for t in (mind, work):
            if t is None:
                continue
            ids = study_findings(
                self.conn,
                t.target_id,
                blocked=blocked,
                exclude=used | same_paper(self.conn, {f for f, _ in found}),
                recent=recent,
            )
            found += [(f, t) for f in ids]
        found = found[:STUDY_MAX]
        heading = found[0][1].study_heading if found else mind.study_heading
        return [f for f, _ in found], heading

    # --- 形式 S の物語（設計 §6.5） -------------------------------------------

    @staticmethod
    def story_line(s: Scored) -> str:
        """物語の選び役の候補 1 行（R2-10）：題 20 字・著者 12 字・章（short_section）・一節
        120 字・要旨 60 字。前後の文があれば、前 120 字・後 60 字を添える。段落の改行は詰めて
        1 行にする。"""
        r = s.row
        out = (
            f"- {s.candidate_id}｜{r['title'][:20]}（{author_label(r)[:12]}）"
            f"{short_section(r.get('section') or '')}｜「{_flat(r['quote_text'])[:120]}」"
            f"｜要旨：{_flat(r['summary_ja'])[:60]}"
        )
        before, after = (_flat(x) for x in context_window(r))
        if before or after:
            out += f"｜前：{before}｜後：{after}"
        return out

    def story_queries(self, worry: dict[str, Any], line: Storyline, target: Target) -> Queries:
        """物語の検索の言い換えと HyDE（R2-28）：悩みの文に、統計の流れの要約（brief）と回の的の文を
        添える。研究の一文と答えは渡さない（R2-45）。控えの鍵は story:{要約と的の文の sha}。"""
        seed = f"{line.brief}\n{target.target}"
        return transform_query(
            self.conn,
            self.llm,
            self.prompts_dir,
            self.cfg.story_query_prompt,
            f"story:{text_sha(seed)}",
            worry["text_general"],
            self.vocab,
            known_themes=line.themes,
            extra={"brief": line.brief, "target": target.target},
        )

    def story_pick(
        self,
        worry: dict[str, Any],
        line: Storyline,
        target: Target,
        q: Queries,
        *,
        recent_kinds: Collection[str] = (),
        exclude_work_ids: Collection[str] = (),
        exclude_author_ids: Collection[str] = (),
    ) -> tuple[dict[str, Any], bool]:
        """物語の一節を 1 つ選ぶ（R2-27・R2-35〜R2-37）。戻り値は（選び, LLM の選びを使ったか）。

        今の決まり（直近の回の作品・人と注意の印）に、あらすじが安全の理由で使えない作品と作品の
        終わりの一節、渡された作品と人（exclude_work_ids・exclude_author_ids。同じ回の先人の作品と
        人。2本立ての設計 §6.4）を足して外し、人が重ならない候補を cfg.story_shortlist まで
        集める。直近の物語の種類（recent_kinds）の候補は後ろに回す（索引に種類の印があり、種類が
        分かるものだけ）。
        選び役のプロンプトが STORY_PROMPT_MAX 字を超えれば、最後の候補から外す（前後の文は
        短くしない）。選び役が条件に合う 1 つを返せなければ並びの 1 つ目を選び、shows（この場面が
        見せること）は空。"""
        flt = self.base_filter()
        flt = replace(
            flt,
            exclude_work_ids=[
                *flt.exclude_work_ids,
                *sorted(unsafe_story_works(self.conn)),
                *exclude_work_ids,
            ],
            exclude_author_ids=[*flt.exclude_author_ids, *exclude_author_ids],
            exclude_ending=True,
        )
        # 人物の状況が安全の理由で使えないチャンク（同じチャンクの一節をみな外す）
        unsafe_chunks = unsafe_scene_chunks(self.conn)
        found = [
            s for s in self.search(q, flt) if chunk_of(s.row["candidate_id"]) not in unsafe_chunks
        ]
        shortlist = self.diverse(found, self.cfg.story_shortlist, key="person")
        if not shortlist:
            raise PlanError(
                "物語の候補が見つかりません（直近の回の作品・人、先人の作品・人と注意の印で外れた）"
            )
        if self.index.has_marks and recent_kinds:

            def later(s: Scored) -> bool:
                kind = story_kind(s.row)
                return bool(kind) and kind in recent_kinds

            shortlist.sort(key=later)  # 同じ組の中は検索の順のまま
        kw: dict[str, Any] = {
            "prompt": self.cfg.story_select_prompt,
            "extra": {"brief": line.brief, "target": target.target, "answer": target.answer},
            "line": self.story_line,
        }
        while len(shortlist) > 1:
            system, user = self.select_messages("S", [worry], shortlist, STORY_RULES, **kw)
            if len(system) + len(user) <= STORY_PROMPT_MAX:
                break
            shortlist = shortlist[:-1]
        blocked = load_blocked_keywords(self.config_dir)

        def check(picks: list[dict[str, Any]]) -> str | None:
            if len(picks) != 1:
                return "数"
            reason = picks[0]["reason"]
            if m := STORY_REASON_WORDS.search(reason) or STORY_REASON_NUMBER.search(reason):
                return f"理由に数か増え方の言葉（「{m.group(0)}」）"
            # 選び役が見た一節と前後の文（要旨は証拠にしない）に無い気持ちの言葉は書かせない
            seen = next((x for x in shortlist if x.candidate_id == picks[0]["candidate_id"]), None)
            # 一覧に無い候補は llm_select が先に退けるので来ないが、来ても気持ちの検査を飛ばさない
            source = seen.row["quote_text"] + "".join(context_window(seen.row)) if seen else ""
            return shows_problem(picks[0]["shows"], blocked=blocked, source=source)

        fallback = [self._auto_pick(shortlist[0], worry["worry_id"])]
        stats = getattr(self.llm, "stats", None)
        stats = stats if isinstance(stats, Mapping) else {}
        tokens0, calls0 = stats.get("prompt_tokens", 0), stats.get("calls", 0)
        picks, _, by_llm = self.llm_select(
            "S", [worry], shortlist, STORY_RULES, check, fallback, keep=("shows",), **kw
        )
        # 選び役の 1 回の入力のトークン（R2-10）：選び役が書き直すと同じプロンプトを何度か送るので、
        # 足した数でなく呼んだ回数で割る。prompt_tokens を数えない LLM（stats の無い LLM・calls と
        # 費用だけの ClaudeCLILLM。Counter は無い鍵を 0 と読む）は 0 でなく None
        calls = stats.get("calls", 0) - calls0
        self.last_select_tokens = (
            (stats["prompt_tokens"] - tokens0) // calls
            if "prompt_tokens" in stats and calls > 0
            else None
        )
        self._index_rows(shortlist)
        return {**picks[0], "shows": picks[0].get("shows", "")}, by_llm

    # --- 部品 -----------------------------------------------------------------

    def _index_rows(self, items: list[Scored]) -> None:
        self._rows = {s.candidate_id: s for s in items}

    def _row(self, pick: dict[str, Any]) -> dict[str, Any]:
        if not hasattr(self, "_pos"):
            self._pos = {cid: i for i, cid in enumerate(self.index.ids)}
        return self.index.rows[self._pos[pick["candidate_id"]]]

    @staticmethod
    def _auto_pick(s: Scored, worry_id: str) -> dict[str, Any]:
        return {
            "candidate_id": s.candidate_id,
            "reason": f"検索の順位で選んだ（{s.provenance()}）",
            "worry_id": worry_id,
            "side": "",
        }

    def _worries_with_themes(
        self, themes: set[str], *, exclude: set[str], limit: int, first: str | None = None
    ) -> list[dict[str, Any]]:
        from koten.worries.master import load_theme_weights, ranked_worries

        ranked = ranked_worries(self.conn, load_theme_weights(self.config_dir), 90)
        out: list[dict[str, Any]] = []
        if first:
            out.append(self.worry(first))
        for w in ranked:
            if w["worry_id"] in exclude or any(o["worry_id"] == w["worry_id"] for o in out):
                continue
            if themes & set(w["themes"]):
                out.append(w)
            if len(out) >= limit:
                break
        return out

    def _stats_for(self, themes: list[str]) -> list[str]:
        if not themes:
            return []
        marks = ",".join("?" for _ in themes)
        who = ",".join("?" * len(CHECKERS))
        # オーナーか任せた確かめが元の資料で確かめた行を先に使う（AI が確かめた行は、回で使うと
        # 承認の前に確かめが要る）
        rows = self.conn.execute(
            f"SELECT stat_id, COALESCE(url, ''), COALESCE(checked_by, '') IN ({who}) AS done "
            f"FROM stats WHERE theme IN ({marks}) AND COALESCE(status, '') = '' "
            "ORDER BY done DESC, stat_id",
            [*CHECKERS, *themes],
        ).fetchall()
        if pubs := load_publishers(self.config_dir):
            # 同じ確かめ方の行の中では、国の調査を民間の調査より先に
            rows.sort(key=lambda r: (not r[2], pubs.private(r[1])))
        return [r[0] for r in rows][:2]

    def _chapters(
        self,
        fmt: str,
        groups: list[list[dict[str, Any]]],
        worries: list[dict[str, Any]],
        *,
        themes: list[str],
    ) -> list[dict[str, Any]]:
        """formats.yaml の章立てに一節を割り当て、尺の目安を12分前後にそろえる。"""
        chapters: list[dict[str, Any]] = []
        groups = list(groups)
        all_worry_ids = [w["worry_id"] for w in worries]
        used_facts = recently_used(self.conn, self.cfg.fact_episodes)
        taken: set[str] = set()  # この回でもう付けた事実（同じ事実を2つの章に付けない）
        pool = findings_for(self.conn, themes)  # テーマの合う、使える研究の一文

        def take_findings(role: str) -> list[str]:
            if role not in FINDING_ROLES:
                return []
            got = pool[:FINDINGS_PER_CHAPTER]
            del pool[: len(got)]
            return got

        for spec in self.formats[fmt]["chapters"]:
            role = spec["role"]
            lo, hi = spec["target_sec"]
            if spec.get("optional") and not (role == "research" and pool):
                continue  # 研究の章は、テーマの合う研究の一文があるときだけ
            if "repeat" in spec:
                r_lo, r_hi = spec["repeat"]
                merged = _fit_groups(groups, r_lo, r_hi)
                for g in merged:
                    ch = {
                        "role": role,
                        "target_sec": [lo, hi],
                        "candidate_ids": [p["candidate_id"] for p in g],
                        "worry_ids": sorted({p["worry_id"] for p in g}),
                        "stat_ids": [],
                        "ref_ids": [],
                        "finding_ids": take_findings(role),
                    }
                    self._attach_facts(ch, spec, g, used_facts, taken)
                    chapters.append(ch)
                continue
            ch: dict[str, Any] = {
                "role": role,
                "target_sec": [lo, hi],
                "candidate_ids": [],
                "worry_ids": all_worry_ids,
                "stat_ids": self._stats_for(themes) if role == "context" else [],
                "finding_ids": take_findings(role),
            }
            ch["ref_ids"] = chapter_defs(self.conn, spec, worries)
            if ch["ref_ids"]:
                d_lo, d_hi = spec.get("def_sec") or [0, 0]
                ch["target_sec"] = [lo + d_lo, hi + d_hi]
            if role in ("view_a", "view_b"):
                g = groups[0 if role == "view_a" else 1] if len(groups) > 1 else []
                ch["candidate_ids"] = [p["candidate_id"] for p in g]
                self._attach_facts(ch, spec, g, used_facts, taken)
            elif role == "work_intro" and groups and groups[0]:
                self._attach_facts(ch, spec, groups[0][:1], used_facts, taken)  # 形式B の1冊
            chapters.append(ch)
        _assign_seconds(chapters, EPISODE_TOTAL_SEC)
        human = next((c for c in chapters if c["role"] in ("summary", "compare")), chapters[-1])
        human["human_take"] = True  # 人の一言を入れる枠（SPEC §8.7）
        for i, c in enumerate(chapters):
            c["chapter_id"] = f"ch{i}"
        return chapters

    def _chapters_s(
        self,
        worries: list[dict[str, Any]],
        line: Storyline,
        pick: dict[str, Any],
        *,
        themes: list[str],
        target: Target,
        basis: Basis,
        study: list[str],
        work: Target | None = None,
        work_basis: Basis | None = None,
        extra: Target | None = None,
        extra_basis: Basis | None = None,
        study_heading: str | None = None,
        senjin_ids: Mapping[str, str | None] | None = None,
        saying_ids: Mapping[str, str] | None = None,
        story_ids: StoryIds | None = None,
        layout: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """形式 S の章（formats.yaml の並び：opening・stats_past・stats_now・study・coping_work・
        coping・coping_extra・recap・story・ending。R2-43。版 1.6）。どの章にも stat_ids・
        candidate_ids・worry_ids・finding_ids・ref_ids を持たせる。

        統計の記号は stats_now（今の値）と stats_past（昔と比べる組）だけ。研究の一文は study（今の
        働く人では。研究があるときだけ作る。見出しは study_heading、無ければ target の見出し）と
        coping_work・coping（なぜ・試した研究）だけ（R2-11）。coping_work（仕事面の対処法）は
        2本立て（work と work_basis がある）の回だけ作る。1 つの研究は 1 回に 1 度：仕事面の章で
        読む研究は、気持ちの面の章（coping）の finding_ids と basis から外す（2本立ての設計
        §6.3）。3 つ目の章（coping_extra。extra と extra_basis があるときだけ）も、前の対処法の章で
        読む研究を外す。recap（答えをまとめる章）は target_ids に対処法の章の型の鍵を章の順に持つ。
        対処法の章（coping_work・coping・coping_extra）には target_id と senjin_id（senjin_ids の
        章の役の先人の行。無ければ None。§6.5）を持たせる。名言から始める章（saying_ids の章の役）に
        だけ saying_id を持たせる。物語の章は人の一言の枠を持つ（summary の
        章は無い）。秒は s_range の範囲で s_total_sec の合計（11〜13 分）にそろえ、届かない分は
        統計の 2 章と対処法の章に回す（R2-38）。範囲の下の端の和が合計を超える回は、統計の 2 章を
        下の端より短くせず、合計を超えてよい（2本立ての設計 §6.1）。layout の order が now_first
        なら、stats_now の章を stats_past の章の前に置く（ほかの章の位置は変えない。章の ID は
        並べたあとの順。koten.plan.layout.order_chapters）。秒の割り振りは章の役で決まるので、
        順によらない。"""
        worry_ids = [worries[0]["worry_id"]]
        used_facts = recently_used(self.conn, self.cfg.fact_episodes)
        taken: set[str] = set()
        two = work is not None and work_basis is not None
        three = extra is not None and extra_basis is not None
        one = two or three  # 答えが 2 つ以上ある回は、研究を 1 つの答えに 1 つまでにする
        read: set[str] = set()  # 前の対処法の章で読む研究（1 つの研究は 1 回に 1 度）
        chapters: list[dict[str, Any]] = []
        order = (layout or LEGACY)["order"]
        for spec in order_chapters(self.formats["S"]["chapters"], order):
            role = spec["role"]
            if spec.get("optional") and not (
                (role == "study" and study)
                or (role == "coping_work" and two)
                or (role == "coping_extra" and three)
            ):
                continue  # 「今の働く人では」は関係の研究があるとき、仕事面の章は 2本立てのとき、
                # 3 つ目の章は 3 つ目の的があるときだけ
            ch: dict[str, Any] = {
                "role": role,
                "candidate_ids": [],
                "worry_ids": list(worry_ids),
                "stat_ids": [],
                "finding_ids": [],
                "ref_ids": [],
            }
            if role == "stats_now":
                ch["stat_ids"] = line.now_keys()
            elif role == "stats_past":
                ch["stat_ids"] = line.past_keys()
            elif role == "study":
                ch.update(finding_ids=list(study), heading=study_heading or target.study_heading)
            elif role == "coping_work" and work_basis is not None:
                ch.update(
                    target_id=work.target_id if work else None, **basis_chapter(work_basis, one=one)
                )
            elif role == "coping":
                # 仕事面の章で読んだ研究は、ここでは飛ばす。thesis.proposal は元の根拠（why・
                # tested・kind）のままなので、段3 は章で読む研究を thesis.proposal.kind でなく、
                # 章の finding_ids・basis から読む
                ch.update(target_id=target.target_id, **basis_chapter(basis, skip=read, one=one))
            elif role == "coping_extra" and extra is not None and extra_basis is not None:
                ch.update(
                    target_id=extra.target_id, **basis_chapter(extra_basis, skip=read, one=one)
                )
            elif role == "recap":
                ch["target_ids"] = [c["target_id"] for c in chapters if c["role"] in COPING_ROLES]
            elif role == "story":
                ch.update(
                    candidate_ids=[pick["candidate_id"]],
                    synopsis_ids=list(story_ids.synopsis_ids) if story_ids else [],
                    scene_ids=list(story_ids.scene_ids) if story_ids else [],
                    shows=pick.get("shows", ""),
                    kind=story_kind(self._row(pick)),
                )
            if role in COPING_ROLES:
                read |= same_paper(self.conn, ch["finding_ids"])
            if role in SENJIN_ROLES:
                ch["senjin_id"] = (senjin_ids or {}).get(role)  # 先人の行（無ければ None。§6.5）
            if saying_id := (saying_ids or {}).get(role):
                ch["saying_id"] = saying_id  # この章は名言から始める（任意の鍵）
            ch["target_sec"] = list(s_range(spec, ch, study=bool(study)))
            if role == "story":
                # 背景の事実を付け、付けば fact_sec を足す（s_range は事実を付ける前なので足さない）
                self._attach_facts(ch, spec, [pick], used_facts, taken)
                ch["human_take"] = True  # 人の一言の枠（まとめを兼ねる物語の章。SPEC §8.7）
            chapters.append(ch)
        total = s_total_sec(chapters)
        _assign_seconds(chapters, total)
        spill_seconds(chapters, total, floors=stats_floors(self.formats["S"]["chapters"]))
        for i, c in enumerate(chapters):
            c["chapter_id"] = f"ch{i}"
        return chapters

    def _attach_facts(
        self,
        ch: dict[str, Any],
        spec: dict[str, Any],
        picks: list[dict[str, Any]],
        used: set[str],
        taken: set[str],
    ) -> None:
        """章に背景の事実を付け、付いたら目安の秒数を足す（事実が無ければ M5 と同じ章）。"""
        rows = [self._row(p) for p in picks]
        ch["fact_ids"] = chapter_facts(self.conn, spec, rows, used, taken)
        if ch["fact_ids"]:
            f_lo, f_hi = spec.get("fact_sec") or [0, 0]
            ch["target_sec"] = [ch["target_sec"][0] + f_lo, ch["target_sec"][1] + f_hi]

    def _plan_json(
        self,
        fmt: str,
        worries: list[dict[str, Any]],
        themes: list[str],
        chapters: list[dict[str, Any]],
        picks: list[dict[str, Any]],
        by_llm: bool,
        queries: list[Queries],
        now: datetime,
    ) -> dict[str, Any]:
        selection = []
        for p in picks:
            row = self._row(p)
            s = self._rows.get(p["candidate_id"])
            selection.append(
                {
                    **p,
                    "work_id": row["work_id"],
                    "author_ids": row.get("author_ids") or [],
                    "translator_ids": row.get("translator_ids") or [],
                    "title": row["title"],
                    "authors": row["author_names"],
                    "review_required": bool(row["review_required"]),
                    "rank_info": s.provenance() if s else "",
                    "rerank": s.rerank if s else None,
                }
            )
        total = sum(c["target_sec"] for c in chapters)
        return {
            "schema_version": PLAN_SCHEMA_VERSION,
            "format": fmt,
            "format_name": self.formats[fmt]["name"],
            "theme": themes,
            "worries": [{"worry_id": w["worry_id"], "text": w["text_general"]} for w in worries],
            "chapters": chapters,
            "selection": selection,
            "selected_by": "llm" if by_llm else "search_rank",
            "queries": [
                {"text": q.text, "paraphrase": q.paraphrase, "hyde": q.hyde, "fallback": q.fallback}
                for q in queries
            ],
            "target_total_sec": total,
            # 企画のときの事実の文の指紋。台本のときに変わっていれば人の確認を立てる
            "facts": fact_shas(self.conn, [f for c in chapters for f in c.get("fact_ids", [])]),
            # 語釈・解釈の本文の指紋（同じく、台本のときに変わっていれば人の確認を立てる）
            "refs": ref_shas(self.conn, [r for c in chapters for r in c.get("ref_ids", [])]),
            # 研究の一文の指紋（同じく。D-034）
            "findings": finding_shas(
                self.conn, [f for c in chapters for f in c.get("finding_ids", [])]
            ),
            # 章の切れ目（オープニングの後から）を広告位置の候補にする。秒は音声のあとで決まる
            "ad_break_after_chapters": [c["chapter_id"] for c in chapters[1:-1]],
            "review_required": any(x["review_required"] for x in selection),
            "llm": self.llm.name,
            "reranker": self.reranker.name if self.reranker else None,
            "created_at": now.isoformat(timespec="seconds"),
        }

    # --- 保存 -----------------------------------------------------------------

    def save(self, plan: dict[str, Any], now: datetime | None = None) -> str:
        """回（episodes）を planned で作り、使う一節を usage に、悩みの使用日を記録する。"""
        now = now or datetime.now(UTC)
        with self.conn:
            episode_id = insert_episode(self.conn, plan, now)
            for s in plan["selection"]:
                # 再使用の間隔は人（著者と訳者）で数える。別名は代表の ID にまとめる
                canon = self._canonical()
                ids = [*(s["author_ids"] or []), *(s.get("translator_ids") or [])]
                for author in dict.fromkeys(canon.get(i, i) for i in ids) or [None]:
                    self.conn.execute(
                        "INSERT INTO usage(episode_id, candidate_id, work_id, author_id, role) "
                        "VALUES (?, ?, ?, ?, 'main')",
                        (episode_id, s["candidate_id"], s["work_id"], author),
                    )
        return episode_id


def insert_episode(conn: sqlite3.Connection, plan: dict[str, Any], now: datetime) -> str:
    """企画の回の行（planned）を作り、悩みの使用日を記録する。ID は「E日付-番号」。commit は
    呼び手がする。"""
    day = now.strftime("%Y%m%d")
    n = conn.execute(
        "SELECT COUNT(*) FROM episodes WHERE episode_id LIKE ?", (f"E{day}-%",)
    ).fetchone()[0]
    episode_id = f"E{day}-{n + 1:02d}"
    worry_ids = [w["worry_id"] for w in plan["worries"]]
    conn.execute(
        "INSERT INTO episodes(episode_id, format, theme, worry_ids, state, plan_json, "
        "review_required, created_at) VALUES (?, ?, ?, ?, 'planned', ?, ?, ?)",
        (
            episode_id,
            plan["format"],
            json.dumps(plan["theme"], ensure_ascii=False),
            json.dumps(worry_ids),
            json.dumps({**plan, "episode_id": episode_id}, ensure_ascii=False),
            int(plan["review_required"]),
            now.strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )
    conn.executemany(
        "UPDATE worries SET last_used_at = ? WHERE worry_id = ?",
        [(now.isoformat(timespec="seconds"), w) for w in worry_ids],
    )
    return episode_id


def used_target_ids(plan: dict[str, Any]) -> list[str]:
    """回の企画で使った型の鍵：thesis.target_id と、2本立てなら thesis.work.target_id、3 つ目の
    対処法があれば thesis.extra.target_id（版 1.4 には work が、1.5 までは extra が無い）。最近の
    型の数え方に使う（使った型はどれも最近に数える）。"""
    thesis = plan.get("thesis") or {}
    ids = [
        thesis.get("target_id"),
        (thesis.get("work") or {}).get("target_id"),
        (thesis.get("extra") or {}).get("target_id"),
    ]
    return [x for x in ids if x]


def thesis_body(t: Target, basis: Basis, q_no: int) -> dict[str, Any]:
    """回の筋の、型ごとに同じ形の欄（R2-41。2本立ての設計 §6.5）：鍵・文・問いの言い回しの番号と
    文・答え・提案。thesis（気持ちの面の型。確かめ方と sha を足す）と thesis.work（仕事面の型。
    sha だけ足す）が同じ形になるように、ここだけで組む。文は的の一覧から写す。"""
    q = t.questions[q_no - 1]
    return {
        "target_id": t.target_id,
        "target": t.target,
        "question_no": q_no,
        "question_first": q.first,
        "question_second": q.second,
        "answer": t.answer,
        "proposal": {
            "kind": basis.kind,
            "tested": basis.tested,
            "why": basis.why,
            "text": basis.proposal,
        },
    }


def senjin_notes(conn: sqlite3.Connection, rows: Iterable[Senjin]) -> list[str]:
    """先人の行の注（dry-run に出す）：原文を指す時代の解釈（interp_id）が SSD の renderings の表に
    無ければ、原文は飛ばすと知らせる（行は使う。2本立ての設計 §7.1）。"""
    out = []
    for r in rows:
        if not r.interp_id:
            continue
        found = conn.execute(
            "SELECT 1 FROM renderings WHERE rendering_id = ?", (r.interp_id,)
        ).fetchone()
        if found is None:
            out.append(
                f"先人 {r.senjin_id} の原文は飛ばす（時代の解釈 {r.interp_id} が SSD に無い。"
                "uv run koten ref build）"
            )
    return out


def _select_line(s: Scored) -> str:
    """形式 A〜D の選び役の候補 1 行（今のまま変えない）。"""
    return (
        f"- {s.candidate_id}｜{s.row['title']}（{author_label(s.row)}）"
        f"{s.row['section'] or ''}｜「{s.row['quote_text']}」｜要旨：{s.row['summary_ja']}"
    )


def _flat(text: str) -> str:
    """段落の改行と字下げを詰めて 1 行にする。"""
    return " ".join(text.split())


def story_kind(row: Mapping[str, Any]) -> str:
    """物語の種類（R2-37）：古典の一節（source_id がある）は古典、ほかは作品の NDC の種類
    （ndc_kind）。NDC が無い行・古い索引の行（ndc の列が無い）は ""（回さない）。"""
    return "古典" if row.get("source_id") else ndc_kind(row.get("ndc") or "")


# issues のどれかの問題が「安全：」で始まる（頭か、つなぎ「；」のすぐあと）。台帳の行の
# StoryRow.unsafe と同じ決め方（問題の文の中に「安全：」があるだけの行は外さない）
UNSAFE_WHERE = "(substr(issues, 1, ?) = ? OR instr(issues, ?) > 0)"
UNSAFE_ARGS = (len(SAFETY), SAFETY, ISSUE_SEP + SAFETY)


def unsafe_story_works(conn: sqlite3.Connection) -> set[str]:
    """あらすじが安全の理由で使えない作品（段3a の SSD の synopses の表で、issues に「安全：」で
    始まる問題が何番目かに 1 つでもある作品。D-043・R2-17）。表がまだ無ければ空。"""
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'synopses'"
    ).fetchone()
    if found is None:
        return set()
    rows = conn.execute(f"SELECT work_id FROM synopses WHERE {UNSAFE_WHERE}", UNSAFE_ARGS)
    return {r[0] for r in rows}


def unsafe_scene_chunks(conn: sqlite3.Connection) -> set[str]:
    """人物の状況が安全の理由で使えないチャンク（SSD の scenes の表で、issues に「安全：」で始まる
    問題のある行の candidate_id の、「/q番号」の前。ids.chunk_of）。企画は、このチャンクの一節を
    みな外す（augment は /q の番号を振り直し、同じチャンクのほかの一節も危ない場面に同じくらい
    近い）。表がまだ無ければ空。"""
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'scenes'"
    ).fetchone()
    if found is None:
        return set()
    rows = conn.execute(f"SELECT candidate_id FROM scenes WHERE {UNSAFE_WHERE}", UNSAFE_ARGS)
    return {chunk_of(r[0]) for r in rows}


@dataclass(frozen=True)
class StoryIds:
    """物語の章のあらすじ・人物の状況の ID と指紋（synopses・scenes は ID → 使える行なら
    text_sha、無い・使えない行は ""）。"""

    synopsis_ids: list[str]
    scene_ids: list[str]
    synopses: dict[str, str]
    scenes: dict[str, str]
    notes: list[str]


STORY_NOTE_PREFIXES = ("あらすじ SY-", "人物の状況 SC-")


def _story_note(label: str, rid: str, row: StoryRow | None) -> str | None:
    if row is None:
        return f"{label} {rid} はまだ無い（企画のあとで uv run koten story draft --episode latest）"
    if not row.usable:
        why = row.issues[0] if row.issues else row.state
        return f"{label} {rid} は下書きのまま（{why}。uv run koten story draft --episode latest）"
    if row.empty or row.owner_ok:
        return None
    return f"{label} {rid} は AI が確かめただけ（台本のあとで確かめる）"


def story_ids_for(conn: sqlite3.Connection, candidate: Mapping[str, Any]) -> StoryIds:
    """物語の一節のあらすじ（作品ごと）と人物の状況（一節ごと）の ID・指紋・注。行が使えて空
    （古典の空の状況）の状況は、ID にも指紋にも入れない。"""
    sid, cid = synopsis_id(candidate["work_id"]), scene_id(candidate["candidate_id"])
    rows = load_story(conn, [sid, cid])
    syn, scene = rows.get(sid), rows.get(cid)
    notes = [
        n for n in (_story_note("あらすじ", sid, syn), _story_note("人物の状況", cid, scene)) if n
    ]
    drop_scene = scene is not None and scene.usable and scene.empty
    scene_ids = [] if drop_scene else [cid]
    return StoryIds(
        synopsis_ids=[sid],
        scene_ids=scene_ids,
        synopses={sid: syn.text_sha if syn and syn.usable else ""},
        scenes={i: scene.text_sha if scene and scene.usable else "" for i in scene_ids},
        notes=notes,
    )


def refresh_story(conn: sqlite3.Connection, plan: dict[str, Any]) -> dict[str, Any]:
    """作った企画の物語の章に、今の台帳（SSD の表）から ID・指紋・注を作り直した写しを返す
    （一節は変えない。refresh_facts と同じ扱い）。章の 2 つの欄と企画の synopses・scenes・注の
    あらすじ・人物の状況の行を置き換える。"""
    out = copy.deepcopy(plan)
    ch = next((c for c in out["chapters"] if c["role"] == "story"), None)
    if ch is None or not ch.get("candidate_ids"):
        return out
    cid = ch["candidate_ids"][0]
    pick = next(s for s in out["selection"] if s["candidate_id"] == cid)
    ids = story_ids_for(conn, pick)
    ch["synopsis_ids"], ch["scene_ids"] = ids.synopsis_ids, ids.scene_ids
    out["synopses"], out["scenes"] = ids.synopses, ids.scenes
    out["notes"] = [
        n for n in out.get("notes") or [] if not n.startswith(STORY_NOTE_PREFIXES)
    ] + ids.notes
    return out


def _group_by(picks: list[dict[str, Any]], key: str) -> list[list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in picks:
        groups.setdefault(p[key], []).append(p)
    return list(groups.values())


def chapter_facts(
    conn: sqlite3.Connection,
    spec: dict[str, Any],
    rows: list[dict[str, Any]],
    used: set[str],
    taken: set[str],
) -> list[str]:
    """章の一節（rows：work_id・author_ids・translator_ids）に付ける事実の ID。"""
    limit = int(spec.get("facts") or 0)
    if not limit or not rows:
        return []
    works = list(dict.fromkeys(r["work_id"] for r in rows))
    people = [a for r in rows for a in (r.get("author_ids") or [])]
    translators = [t for r in rows for t in (r.get("translator_ids") or [])]
    ids = select_facts(
        conn,
        work_ids=works,
        person_ids=people,
        translator_ids=translators,
        limit=limit,
        exclude=used,
        taken=taken,
    )
    taken.update(ids)
    return ids


DEF_MIN_HEADWORD = 2  # 1字の見出し語（心・人など）は、悩みの文にいつも当たってしまうので使わない


def chapter_defs(
    conn: sqlite3.Connection, spec: dict[str, Any], worries: list[dict[str, Any]]
) -> list[str]:
    """悩みの文に出てくる語の、昔の辞書の語釈（確かめ済み）の ID。1つの語に1つ（古い辞書から）。"""
    limit = int(spec.get("defs") or 0)
    if not limit:
        return []
    text = "\n".join(w.get("text_general") or "" for w in worries)
    ids: list[str] = []
    words: set[str] = set()
    for r in entries_for_words(conn, text):
        if len(r["headword"]) < DEF_MIN_HEADWORD or r["headword"] in words:
            continue
        words.add(r["headword"])
        ids.append(r["entry_id"])
        if len(ids) >= limit:
            break
    return ids


def parse_question(question: str | None) -> tuple[int | None, str | None]:
    """--question を（問いの言い回しの番号, 的の鍵）に分ける（R2-30）。数字だけなら言い回しの番号
    （1〜3）、的の鍵の形（英小文字で始める。R2-29。2 つの形は重ならない）なら的の鍵。ほかの文字は
    的の一覧に無いとして PlanError（文は打ち込めない。一覧の中から選ぶだけ）。"""
    if question is None:
        return None, None
    text = question.strip()
    if QUESTION_NO.fullmatch(text):
        if not 1 <= int(text) <= QUESTIONS_COUNT:
            raise PlanError(
                f"--question の番号は 1〜{QUESTIONS_COUNT}（問いの言い回しの番号。{text}）"
            )
        return int(text), None
    if text and TARGET_KEY.fullmatch(text):
        return None, text
    raise PlanError(
        f"--question の「{text}」は的の一覧に無い（言い回しの番号 1〜{QUESTIONS_COUNT} か的の鍵。"
        "uv run koten targets list）"
    )


def basis_chapter(b: Basis, *, skip: Collection[str] = (), one: bool = False) -> dict[str, Any]:
    """対処法の章（coping_work・coping）の finding_ids と basis。skip の研究（2本立ての回で仕事面の
    章が読む研究）は、なぜ・試した方法とも None にして外す（1 つの研究は 1 回に 1 度。2本立ての
    設計 §6.3）。one なら、章で読む研究を 1 つまでにする（試した研究があれば、なぜの研究は読まない。
    2026-12-09 オーナー「論文や自伝が多いと情報が氾濫する」）。"""
    why = b.why if b.why not in skip else None
    tested = b.tested if b.tested not in skip else None
    if one and tested:
        why = None
    return {
        "finding_ids": [x for x in (why, tested) if x],
        "basis": {"why": why, "tested": tested, "differs": b.differs},
    }


def keep_one_study(plan: dict[str, Any]) -> None:
    """答えが 2 つ以上ある形式 S の企画を、「研究は 1 つの答えに 1 つまで」（basis_chapter の one）
    に合わせる。決まりの前に作った企画を付け直すとき（refresh_facts）のため。回の筋の根拠の
    記録（thesis）は変えない。"""
    coping = [c for c in plan["chapters"] if c["role"] in COPING_ROLES]
    if len(coping) < 2:
        return
    for c in coping:
        basis = c.get("basis") or {}
        if basis.get("why") and basis.get("tested"):
            c["finding_ids"] = [f for f in c["finding_ids"] if f != basis["why"]]
            c["basis"] = {**basis, "why": None}
    read = {f for c in plan["chapters"] for f in c.get("finding_ids") or []}
    plan["findings"] = {f: sha for f, sha in (plan.get("findings") or {}).items() if f in read}


def s_range(spec: dict[str, Any], ch: dict[str, Any], *, study: bool) -> tuple[int, int]:
    """形式 S の章の秒の範囲（R2-38・裁き R7-2）。formats.yaml の target_sec（研究 1 つ分を含む）
    に、対処法の章は、なぜの研究と試した研究の両方を読むなら tested_sec を足す。どちらも読まず、
    回の「今の働く人では」の章（study。回の単位で見る）も無ければ bare_sec にする（formats.yaml に
    bare_sec の無い章は target_sec のまま。coping_work には無い）。背景の事実が付いた章（物語）は
    fact_sec を足す。_chapters_s と refresh_facts が使う。"""
    lo, hi = spec.get("target_sec") or (ch["target_sec"], ch["target_sec"])
    if ch["role"] in COPING_ROLES:
        b = ch.get("basis") or {}
        if b.get("tested") and b.get("why"):
            t_lo, t_hi = spec.get("tested_sec") or (0, 0)
            lo, hi = lo + t_lo, hi + t_hi
        elif not (b.get("why") or b.get("tested") or study):
            lo, hi = spec.get("bare_sec") or (lo, hi)
    if ch.get("fact_ids"):
        f_lo, f_hi = spec.get("fact_sec") or (0, 0)
        lo, hi = lo + f_lo, hi + f_hi
    return int(lo), int(hi)


def stats_floors(specs: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """形式 S の統計の 2 章の秒の下の端（formats.yaml の target_sec の下の端。spill_seconds の
    floors）。"""
    return {c["role"]: int(c["target_sec"][0]) for c in specs if c["role"] in STATS_ROLES}


def s_total_sec(chapters: Iterable[Mapping[str, Any]]) -> int:
    """形式 S の回の合計の秒：章の範囲（s_range）の真ん中の和を、S_TOTAL_SEC の間に収める。
    _assign_seconds が範囲を秒に置きかえる前に呼ぶ。"""
    lo, hi = S_TOTAL_SEC
    middle = sum(sum(c["target_sec"]) / 2 for c in chapters)
    return int(round(min(max(middle, lo), hi)))


def spill_seconds(
    chapters: list[dict[str, Any]], total: int, *, floors: Mapping[str, int] | None = None
) -> None:
    """形式 S の合計を total にそろえる（R2-38）：_assign_seconds のあとの total との差（範囲の
    上の端の和が届かない分と、丸めの差）を、統計の 2 章（stats_now・stats_past）と対処法の章に
    同じ秒ずつ足す。端数は stats_now。上の端を超えてよい（語り手の考えで受ける所。設計 §6.1 の
    「統計の 2 章に半分ずつ」を、2026-12-28 の見本の話し方に合わせて変えた）。

    floors（章の役 → 秒の下の端）を渡すと、多すぎる分（差が負）を引くとき、統計の 2 章をその秒
    より短くしない：片方が下の端に着けば残りはもう片方から引き、それでも引けない分は残す（合計が
    total を超えてよい。2本立ての設計 §6.1）。floors が None なら今までどおり半分ずつ引く。"""
    diff = total - sum(c["target_sec"] for c in chapters)
    if not diff:
        return
    roles = {c["role"]: c for c in chapters}
    takers = [*STATS_ROLES, *(COPING_ROLES if diff > 0 else ())]
    takers = [r for r in takers if r in roles]
    share = int(diff / len(takers))  # 0 の向きに切る（端数は stats_now）
    add = dict.fromkeys(takers, share)
    add["stats_now"] += diff - share * len(takers)
    if diff < 0 and floors is not None:
        room = {r: max(roles[r]["target_sec"] - int(floors[r]), 0) for r in STATS_ROLES}
        now_cut = min(-add["stats_now"], room["stats_now"])
        past_cut = min(-diff - now_cut, room["stats_past"])
        # stats_past が下の端に着いて引けなかった分は、stats_now から引く
        now_cut = min(-diff - past_cut, room["stats_now"])
        add = {"stats_past": -past_cut, "stats_now": -now_cut}
    for role, n in add.items():
        roles[role]["target_sec"] += n


def ref_sec(spec: dict[str, Any], ch: dict[str, Any]) -> tuple[int, int]:
    """語釈・解釈が付いた章に足す秒数（formats.yaml の def_sec。無ければ20〜30秒）。"""
    if not ch.get("ref_ids"):
        return 0, 0
    lo, hi = spec.get("def_sec") or [20, 30]
    return lo, hi


def refresh_facts(
    conn: sqlite3.Connection,
    plan: dict[str, Any],
    formats: dict[str, Any],
    *,
    fact_episodes: int = 10,
) -> dict[str, Any]:
    """作った企画に、今の事実の表から背景の事実を付け直し、尺の目安を割り直す。

    一節の選び方は変えない（koten facts accept のあとで、企画を作り直さずに事実を足すため）。
    形式 S の企画は、章の範囲を s_range で、合計を s_total_sec で決め、届かない分を統計の 2 章と
    対処法の章に回す（R2-38。統計の 2 章は下の端より短くしない。2本立ての設計 §6.1）。統計の
    流れ・記号の sha・回の筋（2本立ての work も）・対処法の組・この場面が見せることは、そのまま。
    版 1.4 の企画（thesis.work も coping_work の章も無い）も同じに読む。答えが 2 つ以上あるのに、
    1 つの答えで研究を 2 つ読む前の企画は、今の決まりに合わせる（keep_one_study）。
    """
    specs = {c["role"]: c for c in formats[plan["format"]]["chapters"]}
    s_plan = plan["format"] == "S"
    if s_plan:
        keep_one_study(plan)
    study = any(c["role"] == "study" for c in plan["chapters"])  # 裁き R7-2
    picks = {s["candidate_id"]: s for s in plan["selection"]}
    episode_id = plan.get("episode_id")
    own = {
        r[0]
        for r in conn.execute("SELECT fact_id FROM fact_usage WHERE episode_id = ?", (episode_id,))
    }
    used = recently_used(conn, fact_episodes) - own
    taken: set[str] = set()

    def rows_for(sel: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for s in sel:
            meta = conn.execute(
                "SELECT translator_ids FROM works_meta WHERE work_id = ?", (s["work_id"],)
            ).fetchone()
            translators = json.loads(meta[0] or "[]") if meta else []
            out.append(
                {
                    "work_id": s["work_id"],
                    "author_ids": s.get("author_ids") or [],
                    "translator_ids": translators,
                }
            )
        return out

    for ch in plan["chapters"]:
        spec = specs.get(ch["role"], {})
        if ch["role"] == "work_intro":
            sel = plan["selection"][:1]
        else:
            sel = [picks[c] for c in ch.get("candidate_ids", []) if c in picks]
        ids = chapter_facts(conn, spec, rows_for(sel), used, taken) if sel else []
        ch["fact_ids"] = ids
        if s_plan:
            lo, hi = s_range(spec, ch, study=study)  # 事実が付けば fact_sec も足す
        else:
            rng = spec.get("target_sec")
            lo, hi = rng if rng else (ch["target_sec"], ch["target_sec"])
            if ids:
                f_lo, f_hi = spec.get("fact_sec") or [0, 0]
                lo, hi = lo + f_lo, hi + f_hi
        r_lo, r_hi = ref_sec(spec, ch)  # 語釈・解釈は付け直さない（付けた分の秒は残す）
        ch["target_sec"] = [lo + r_lo, hi + r_hi]
    total = s_total_sec(plan["chapters"]) if s_plan else EPISODE_TOTAL_SEC
    _assign_seconds(plan["chapters"], total)
    if s_plan:
        spill_seconds(plan["chapters"], total, floors=stats_floors(formats["S"]["chapters"]))
    plan["target_total_sec"] = sum(c["target_sec"] for c in plan["chapters"])
    plan["facts"] = fact_shas(conn, [f for c in plan["chapters"] for f in c["fact_ids"]])
    # 版（R2-1）：形式 S は 1.4・1.5・1.6 のまま（古い企画を 1.6 に上げない。2本立ての設計 §6.5）。
    # ほかは 1.3（1.0〜1.2 の古い企画も、事実を付け直すと 1.3 に上がる）
    if s_plan:
        if plan.get("schema_version") not in S_PLAN_VERSIONS:
            plan["schema_version"] = PLAN_SCHEMA_VERSION_S
    else:
        plan["schema_version"] = PLAN_SCHEMA_VERSION
    return plan


def _fit_groups(groups: list[list[Any]], lo: int, hi: int) -> list[list[Any]]:
    """一節のまとまりを、章の数が lo〜hi に収まるようにつなげる（多すぎれば後ろからまとめる）。"""
    groups = [list(g) for g in groups if g]
    while len(groups) > hi:
        last = groups.pop()
        groups[-1].extend(last)
    return groups


def _assign_seconds(chapters: list[dict[str, Any]], total: int) -> None:
    """各章の目安の真ん中から始め、合計が total に近づくよう範囲の中で伸び縮みさせる。"""
    for c in chapters:
        lo, hi = c["target_sec"]
        c["_range"] = (lo, hi)
        c["target_sec"] = (lo + hi) / 2
    for _ in range(20):
        diff = total - sum(c["target_sec"] for c in chapters)
        movable = [
            c
            for c in chapters
            if (diff > 0 and c["target_sec"] < c["_range"][1])
            or (diff < 0 and c["target_sec"] > c["_range"][0])
        ]
        if abs(diff) < 1 or not movable:
            break
        step = diff / len(movable)
        for c in movable:
            lo, hi = c["_range"]
            c["target_sec"] = min(max(c["target_sec"] + step, lo), hi)
    for c in chapters:
        del c["_range"]
        c["target_sec"] = int(round(c["target_sec"]))
