"""回の企画（SPEC §8.5・§8.6・§3 量産判定対策）。

悩み（形式C はテーマ）から、形式A〜D の plan_json を作る。
- 再使用間隔：直近10回の作品・直近5回の著者を主役にしない（検索の段階で外す）
- 同じクラスタの悩みは30日以内に主役にしない。同じ形式を3回続けない
- 一節は MMR で作品・著者が重ならないように候補を絞り、最終判断は LLM が理由つきで行う。
  LLM の選択が条件を満たさなければ、検索の順位で選ぶ（理由にそう書く）
- 候補が足りないときは企画を作らない（PlanError）
- 形式 S の物語（設計 §6.5）：統計の流れの要約と回の的の文で探し（story_queries）、作品の終わりを
  外し、物語の種類を回して、選び役が「この場面が見せること」つきで 1 つ選ぶ（story_pick）
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from koten.authors import author_label
from koten.db import HUMAN_CHECKER
from koten.embed.encoder import Encoder
from koten.facts.select import recently_used, select_facts
from koten.facts.store import fact_shas, text_sha
from koten.findings import FINDING_ROLES, finding_shas, findings_for
from koten.index.build import ndc_kind
from koten.index.search import Filter, HotIndex
from koten.llm import ChatLLM, fill, load_prompt, parse_json_object
from koten.plan.targets import shows_problem
from koten.ref.store import entries_for_words, ref_shas
from koten.retrieve.search import (
    Queries,
    Reranker,
    Scored,
    apply_rerank,
    context_window,
    hybrid_search,
    transform_query,
)
from koten.script.placeholders import short_section
from koten.worries.master import load_blocked_keywords

if TYPE_CHECKING:
    from koten.plan.storyline import Storyline
    from koten.plan.targets import Target

# 1.3：章の finding_ids（研究の一文。D-034）と、回の findings（一文の指紋の写し）
# 1.2：章の ref_ids（昔の辞書の語釈・時代の解釈）と、回の refs（本文の指紋の写し）
# 1.1：章の fact_ids と、回の facts（事実の指紋の写し）
PLAN_SCHEMA_VERSION = "1.3"
# 1章に渡す研究の一文の数（渡す章は koten.findings.FINDING_ROLES。研究は脇役。D-034）
FINDINGS_PER_CHAPTER = 2
EPISODE_TOTAL_SEC = 720  # 12分の回を基準にする（SPEC §2）
ACTIVE_STATES = "state NOT IN ('discarded')"
FORMAT_LETTERS = ("A", "B", "C", "D", "S")  # ほかの文字は D に回さず断る（R2-2）
# 形式 S の物語の選び役（R2-10）：Ollama の num_ctx 4096 に収める system と user の字数の和。
# 1 行は一節 120 字・要旨 60 字・前 120 字・後 60 字・題 20 字・著者 12 字・章 31 字まで
STORY_PROMPT_MAX = 3500
STORY_RULES = "- 1つだけ選ぶ"  # 物語は 1 回 1 つ（R2-27）
# 選び役の理由に書かない数と増え方の言葉（プロンプトの reason の行と同じ。R2-35）
STORY_REASON_WORDS = re.compile(r"[0-9０-９]|増え|減っ|減り|上が|下が|変わらな|続け|年々")


class PlanError(RuntimeError):
    """企画を作れない（候補が足りない・再使用間隔に当たる など）。その悩みは後回しにする。"""


class WorryIntervalError(PlanError):
    """同じクラスタの悩みを、間隔（worry_cluster_days）の内の回で使っている。"""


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
    story_select_prompt: str = "story_select_v1"
    story_shortlist: int = 6  # 物語の選び役に見せる候補の数（R2-10）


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
            if check(picks) is None:
                return picks, str(d.get("question") or "").strip(), True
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
    ) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        if fmt not in FORMAT_LETTERS or fmt not in self.formats:
            raise PlanError(f"形式 {fmt} はありません（A〜D・S）")
        if fmt == "S":  # 一時の止め（形式 S の企画を作る道に置き換える）
            raise PlanError("形式 S の企画は、まだ作れません")
        if fmt == "C":
            return self._plan_c(theme, worry_id, force, now)
        if worry_id is None:
            raise PlanError(f"形式 {fmt} には悩み（--worry）が必要です")
        worry = self.worry(worry_id)
        if not force:
            self.check_worry_cluster(worry, now)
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
    ) -> tuple[dict[str, Any], bool]:
        """物語の一節を 1 つ選ぶ（R2-27・R2-35〜R2-37）。戻り値は（選び, LLM の選びを使ったか）。

        今の決まり（直近の回の作品・人と注意の印）に、あらすじが安全の理由で使えない作品と作品の
        終わりの一節を足して外し、人が重ならない候補を cfg.story_shortlist まで集める。直近の物語の
        種類（recent_kinds）の候補は後ろに回す（索引に種類の印があり、種類が分かるものだけ）。
        選び役のプロンプトが STORY_PROMPT_MAX 字を超えれば、最後の候補から外す（前後の文は
        短くしない）。選び役が条件に合う 1 つを返せなければ並びの 1 つ目を選び、shows（この場面が
        見せること）は空。"""
        flt = self.base_filter()
        flt = replace(
            flt,
            exclude_work_ids=[*flt.exclude_work_ids, *sorted(unsafe_story_works(self.conn))],
            exclude_ending=True,
        )
        shortlist = self.diverse(self.search(q, flt), self.cfg.story_shortlist, key="person")
        if not shortlist:
            raise PlanError("物語の候補が見つかりません（直近の回の作品・人と注意の印で外れた）")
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
            if m := STORY_REASON_WORDS.search(picks[0]["reason"]):
                return f"理由に数か増え方の言葉（「{m.group(0)}」）"
            return shows_problem(picks[0]["shows"], blocked=blocked)

        fallback = [self._auto_pick(shortlist[0], worry["worry_id"])]
        picks, _, by_llm = self.llm_select(
            "S", [worry], shortlist, STORY_RULES, check, fallback, keep=("shows",), **kw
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
        # 人が元の資料で確かめた行を先に使う（AI が確かめた行は、回で使うと承認の前に確かめが要る）
        rows = self.conn.execute(
            f"SELECT stat_id FROM stats WHERE theme IN ({marks}) "
            "AND COALESCE(status, '') = '' "
            "ORDER BY COALESCE(checked_by, '') = ? DESC, stat_id",
            [*themes, HUMAN_CHECKER],
        ).fetchall()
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
        day = now.strftime("%Y%m%d")
        n = self.conn.execute(
            "SELECT COUNT(*) FROM episodes WHERE episode_id LIKE ?", (f"E{day}-%",)
        ).fetchone()[0]
        episode_id = f"E{day}-{n + 1:02d}"
        plan = {**plan, "episode_id": episode_id}
        worry_ids = [w["worry_id"] for w in plan["worries"]]
        stamp = now.strftime("%Y-%m-%d %H:%M:%S")
        with self.conn:
            self.conn.execute(
                "INSERT INTO episodes(episode_id, format, theme, worry_ids, state, plan_json, "
                "review_required, created_at) VALUES (?, ?, ?, ?, 'planned', ?, ?, ?)",
                (
                    episode_id,
                    plan["format"],
                    json.dumps(plan["theme"], ensure_ascii=False),
                    json.dumps(worry_ids),
                    json.dumps(plan, ensure_ascii=False),
                    int(plan["review_required"]),
                    stamp,
                ),
            )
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
            self.conn.executemany(
                "UPDATE worries SET last_used_at = ? WHERE worry_id = ?",
                [(now.isoformat(timespec="seconds"), w) for w in worry_ids],
            )
        return episode_id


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


def unsafe_story_works(conn: sqlite3.Connection) -> set[str]:
    """あらすじが安全の理由で使えない作品（段3a の SSD の synopses の表で、issues に「安全：」の
    問題が何番目かに 1 つでもある作品。D-043・R2-17）。表がまだ無ければ空。"""
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'synopses'"
    ).fetchone()
    if found is None:
        return set()
    rows = conn.execute("SELECT work_id FROM synopses WHERE instr(issues, '安全：') > 0")
    return {r[0] for r in rows}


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
    """
    specs = {c["role"]: c for c in formats[plan["format"]]["chapters"]}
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
        rng = spec.get("target_sec")
        lo, hi = rng if rng else (ch["target_sec"], ch["target_sec"])
        if ch["role"] == "work_intro":
            sel = plan["selection"][:1]
        else:
            sel = [picks[c] for c in ch.get("candidate_ids", []) if c in picks]
        ids = chapter_facts(conn, spec, rows_for(sel), used, taken) if sel else []
        ch["fact_ids"] = ids
        if ids:
            f_lo, f_hi = spec.get("fact_sec") or [0, 0]
            lo, hi = lo + f_lo, hi + f_hi
        r_lo, r_hi = ref_sec(spec, ch)  # 語釈・解釈は付け直さない（付けた分の秒は残す）
        ch["target_sec"] = [lo + r_lo, hi + r_hi]
    _assign_seconds(plan["chapters"], EPISODE_TOTAL_SEC)
    plan["target_total_sec"] = sum(c["target_sec"] for c in plan["chapters"])
    plan["facts"] = fact_shas(conn, [f for c in plan["chapters"] for f in c["fact_ids"]])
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
