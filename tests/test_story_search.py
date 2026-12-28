"""物語を 1 つ探して選ぶ（形式 S。設計 §6.5・R2-10・R2-17・R2-27・R2-28・R2-35〜R2-37・R2-45）。

統計の流れ（brief）と回の的の文で言い換えを作って探し、作品の終わりを外し、物語の種類を回して、
選び役が「この場面が見せること」つきで 1 つ選ぶ。研究の一文はどちらにも渡さない。試しの作品・
統計・研究は tests/s_fixture.py と tests/m4_corpus.py のもの。
"""

from __future__ import annotations

import json
import random
import re
import shutil
from dataclasses import replace
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR
from koten.facts.store import text_sha
from koten.index.build import CHUNK_MARK_COLUMNS, build_index, cache_path, ending_chunks
from koten.index.search import Filter
from koten.ingest.aozora import WORKS_SCHEMA
from koten.parquet import read_rows, write_rows
from koten.plan.planner import PlanError, Planner, story_kind, unsafe_story_works
from koten.plan.storyline import choose
from koten.plan.targets import read_targets, shows_problem
from koten.retrieve.search import Scored, context_window
from koten.worries.master import load_blocked_keywords
from tests.m4_corpus import MODEL, FakePlanLLM
from tests.s_fixture import S_FINDINGS
from tests.s_fixture import s_env as make_s_env
from tests.test_plan import NOW, make_planner

B = load_blocked_keywords(DEFAULT_CONFIG_DIR)
# canon の一節（前後の文が無い）
CANON = Scored(
    "canon:lunyu:1.1",
    {
        "candidate_id": "canon:lunyu:1.1",
        "work_id": "canon:lunyu",
        "title": "論語",
        "author_names": ["孔子"],
        "section": "第1篇 第1章",
        "quote_text": "学而時習之、不亦説乎",
        "summary_ja": "学んで身につける喜び",
        "context_text": "",
        "source_id": "I-orig-1.1",
        "ndc": "",
    },
)


@pytest.fixture
def s_env(settings_file, tmp_path):
    return make_s_env(settings_file, tmp_path)


def parts(s, llm=None):
    """企画（make_planner。llm は偽の LLM）・偽の LLM・W0007・統計の流れ（choose）・的 t_after。"""
    llm = llm or FakePlanLLM()
    p = make_planner(s, llm=llm)
    w = p.worry("W0007")
    line = choose(
        p.conn,
        w["text_general"],
        w["themes"],
        encoder=p.encoder,
        query_prefix=p.cfg.query_prefix,
        recent=set(),
        blocked=B,
        skip_series={"s_deno"},
        now=NOW,
    )
    return p, llm, w, line, read_targets(s.config_dir).get("t_after")


class TwoPicks(FakePlanLLM):
    """選び役が、条件に合う候補を 2 つ選んで返す（物語は 1 つだけ）。"""

    def complete(self, system, user, schema=None):
        out = super().complete(system, user, schema)
        if "候補：" not in user:
            return out
        one = json.loads(out)["selected"][0]
        cids = re.findall(r"^- (\S+?)｜", user, flags=re.M)[:2]
        return json.dumps({"selected": [{**one, "candidate_id": c} for c in cids]})


def six(*, title: int, author: int, section: str, cid: str) -> list[Scored]:
    """長さを決めた 6 件の候補：題・著者の名前の字数、章の名前、ID の形（{i} に 1〜6）。著者は
    別々・NDC 913・一節 120 字・要旨 60 字・前後に 200 字ずつの前後の文。"""
    out = []
    for i in range(1, 7):
        row = {
            "candidate_id": cid.format(i=i),
            "work_id": f"aozora:9{i:02d}",
            "title": "題" * title,
            "author_ids": [f"aozora:person:9{i:02d}"],
            "author_names": ["著" * author],
            "translator_ids": [],
            "ndc": "NDC 913",
            "source_id": "",
            "section": section,
            "quote_text": "引" * 120,
            "summary_ja": "要" * 60,
            "context_text": "あ" * 200 + "引" * 120 + "い" * 200,
        }
        out.append(Scored(row["candidate_id"], row))
    return out


def test_story_select_prompt_shows_the_brief_target_and_answer_and_fits(s_env, monkeypatch):
    # R2-10・R2-28・R2-45・裁き R6-0。story_pick から回す（llm_select を直に呼ばない）
    p, llm, w, line, t = parts(s_env)
    q = p.story_queries(w, line, t)
    long_line = replace(line, brief=("今の値：仕事の量が多いと感じる人の割合\n" * 30)[:500])
    long_t = replace(
        t, target=("仕事が終わっても、" * 5)[:40], answer=("終わりは決められる、" * 4)[:40]
    )
    assert len(long_line.brief) == 500 and len(long_t.target) == len(long_t.answer) == 40
    # 題 3 字・著者 2 字：答えの行を足しても、前後の文を全部入れて 6 件が収まる
    monkeypatch.setattr(
        p,
        "search",
        lambda q, flt, **kw: six(title=3, author=2, section="第1章", cid="aozora:90{i}#1/q1"),
    )
    p.story_pick(w, long_line, long_t, q)
    system, user = llm.seen[-1]  # 選ぶ呼び出し
    assert "shows：本文にある行い・様子" in system  # v3 から（v2 までは「この場面が見せること」）
    assert "増え・減り・上がり・下がり・変わらない・続け・年々" in system  # story_select_v1 から
    assert "自死・心中・自傷" in system  # story_select_v2（2026-12-12）
    assert "本文に無い気持ち" in system  # story_select_v3（2026-12-15）
    assert "統計で見たこと：\n" + long_line.brief in user
    assert f"この回で考える状態：{long_t.target}\nこの回の答え：{long_t.answer}" in user
    assert "{brief}" not in user and "{target}" not in user and "{answer}" not in user
    assert not any(f["claim_ja"] in system + user for f in S_FINDINGS)  # 研究の一文は渡さない
    assert user.count("｜前：") == user.count("｜後：") == 6 and len(system) + len(user) <= 3500
    assert len(system) <= 400  # rules を入れて 400 字まで（R2-10）
    # 本番の長さ：題 30 字・著者 15 字・章 40 字（short_section で 31 字）・ID 19 字の 6 件
    monkeypatch.setattr(
        p,
        "search",
        lambda q, flt, **kw: six(
            title=30, author=15, section="あ" * 40, cid="aozora:00078{i}#12/q1"
        ),
    )
    p.story_pick(w, long_line, long_t, q)
    system, user = llm.seen[-1]
    # 前後の文は短くせず、最後の候補を外して収める（裁き R6-0）
    assert user.count("｜「") == 5 and user.count("｜前：") == user.count("｜後：") == 5
    assert "aozora:000785#12/q1｜" in user and "aozora:000786#12/q1" not in user
    assert len(system) + len(user) <= 3500
    assert "｜前：" not in p.story_line(CANON)  # canon は context_text が空


def test_story_query_is_cached_by_brief_and_target(s_env):  # Review Focus 5・R2-28・R2-45
    p, llm, w, line, t = parts(s_env)
    q1 = p.story_queries(w, line, t)
    system, user = llm.seen[-1]  # 言い換えの呼び出し（extra を渡したので {brief} などが残らない）
    assert line.brief in user and t.target in user
    assert "{brief}" not in user and "{target}" not in user
    assert t.answer not in user  # 言い換えに答えは渡さない（R2-45）
    q2 = p.story_queries(w, line, t)
    assert llm.calls["story_query"] == 1 and q1 == q2 and q1.text == w["text_general"]
    assert q1.themes == ["仕事の量", "時間・忙しさ"]  # 統計の流れのテーマ
    key = f"story:{text_sha(line.brief + chr(10) + t.target)}"
    n = p.conn.execute(
        "SELECT count(*) FROM query_cache WHERE worry_key = ? AND prompt_ver = 'story_query_v1'",
        (key,),
    ).fetchone()[0]
    assert n == 1
    p.story_queries(w, line, replace(t, answer="仕事の終わりは、自分で決められる"))
    assert llm.calls["story_query"] == 1  # 答えだけが変わっても控えを使う
    p.story_queries(w, line, replace(t, target="休みの日も、仕事の段取りを考えてしまう"))
    assert llm.calls["story_query"] == 2


def test_story_pick_is_one_with_what_the_scene_shows(s_env):  # R2-27・R2-35
    p, llm, w, line, t = parts(s_env)
    q = p.story_queries(w, line, t)
    pick, by_llm = p.story_pick(w, line, t, q)
    assert by_llm and pick["reason"] and shows_problem(pick["shows"], blocked=B) is None
    assert pick["shows"].endswith("の人物が、仕事を終えても気持ちを離せずにいる")  # 選び役の文
    for bad in (
        FakePlanLLM(broken_select=True),
        FakePlanLLM(story_reason="2025年の統計と重なる"),
        FakePlanLLM(story_reason="三割の人と同じ重さに重なる"),  # 漢数字の数も（裁き R7-9）
        FakePlanLLM(story_reason="昭和の勤め人の姿が重なる"),  # 元号（裁き R8-2）
        FakePlanLLM(story_reason="十年働いた人の疲れに重なる"),  # 漢数字の年（裁き R8-2）
        FakePlanLLM(story_shows="研究でも確かめられた重さ"),
        FakePlanLLM(story_shows="病院に通う姿"),  # 除外の言葉は config の blocked_keywords.yaml で
        TwoPicks(),
    ):
        pick, by_llm = make_planner(s_env, llm=bad).story_pick(w, line, t, q)
        assert not by_llm and pick["shows"] == ""
        assert pick["reason"].startswith("検索の順位で選んだ")
        # 断りの文は渡さず、同じプロンプトで 3 回まで聞き直し、だめなら選び役が見た 1 つ目
        assert bad.calls["select"] == 3 and len({u for _, u in bad.seen}) == 1
        first = re.search(r"^- (\S+?)｜", bad.seen[-1][1], flags=re.M).group(1)
        assert pick["candidate_id"] == first


def test_story_reason_allows_counters_of_days_times_and_people(s_env):  # 裁き R8-2
    p, llm, w, line, t = parts(s_env)
    q = p.story_queries(w, line, t)
    ok = make_planner(s_env, llm=FakePlanLLM(story_reason="もう一度立ち止まる姿が重なる"))
    pick, by_llm = ok.story_pick(w, line, t, q)
    assert by_llm and pick["reason"] == "もう一度立ち止まる姿が重なる"


def test_what_the_scene_shows_is_checked():  # R2-35・裁き R6-6
    assert shows_problem("家に帰っても、しなければならないことが頭を離れない姿", blocked=B) is None
    for bad, word in (
        ("", "空"),
        ("あ" * 61, "60字"),
        ("2025年の重さ", "数"),
        ("昭和の働き方", "数"),
        ("一人で抱える姿", "数"),
        ("昔より重くなった仕事", "移り変わり"),
        ("研究でも確かめられた重さ", "研究"),
        ("漱石が伝えたかった重さ", "作者のねらい"),
        ("病院に通う姿", "除外"),
    ):
        assert word in (shows_problem(bad, blocked=B) or ""), bad
    assert shows_problem("あ" * 60, blocked=B) is None


def test_shows_feeling_word_must_be_in_the_text():  # Mac の報告 2026-12-15
    src = "日が暮れぬ間に仕事を片附けてしまはうと、手は休めずに畳を刺した。夢中で働いてゐる。"
    bad = "終わらせたいという焦燥感と、目の前の作業に没頭する様子"
    assert "焦燥" in (shows_problem(bad, blocked=B, source=src) or "")
    assert shows_problem(bad, blocked=B) is None  # source が無ければ前と同じ
    good = "日が暮れる前に片づけようと、手を休めずに目の前の作業に打ち込む様子"
    assert shows_problem(good, blocked=B, source=src) is None
    assert shows_problem("淋しさを抱えて歩く姿", blocked=B, source="淋しい夜道を歩く") is None
    # 表記ゆれは同じ言葉
    assert shows_problem("寂しさを抱えて歩く姿", blocked=B, source="淋しい夜道を歩く") is None
    assert shows_problem("焦燥", blocked=B, source="焦躁") is None
    assert shows_problem("焦って", blocked=B, source="焦つて") is None
    # 気持ちの言葉でない語
    assert shows_problem("不安定な足場で働く様子", blocked=B, source="足場で働く") is None
    assert shows_problem("満足に休めない様子", blocked=B, source="休めない") is None
    # E20261210-02
    caught = shows_problem("失敗を悔やみ、自分を軽蔑する心の葛藤", blocked=B, source="失敗した")
    assert "悔や" in (caught or "")


class FeelingThenClean(FakePlanLLM):
    """1 回目の shows は本文に無い気持ち（焦燥感）、2 回目からは書かない。"""

    def __init__(self, first="終わらせたいという焦燥感の中で手を動かす人"):
        super().__init__()
        self.first = first

    def complete(self, system, user, schema=None):
        out = super().complete(system, user, schema)
        if "候補：" not in user or self.calls["select"] != 1:
            return out
        d = json.loads(out)
        d["selected"][0]["shows"] = self.first
        return json.dumps(d, ensure_ascii=False)


def test_story_pick_retries_a_shows_with_a_feeling_the_text_lacks(s_env, monkeypatch):
    llm = FeelingThenClean()
    p, _, w, line, t = parts(s_env, llm)
    q = p.story_queries(w, line, t)
    cands = six(title=3, author=2, section="第1章", cid="aozora:90{i}#1/q1")
    for c in cands:
        c.row["summary_ja"] = "焦燥感の中で働く人"  # 要旨は証拠にしない
    monkeypatch.setattr(p, "search", lambda q, flt, **kw: cands)
    logs: list[str] = []
    p.log = logs.append
    pick, by_llm = p.story_pick(w, line, t, q)
    assert by_llm and "焦燥" not in pick["shows"] and llm.calls["select"] == 2
    assert any("選び直し" in x and "焦燥" in x for x in logs)


def test_story_pick_without_context_uses_the_quote_alone(s_env, monkeypatch):
    llm = FeelingThenClean()
    p, _, w, line, t = parts(s_env, llm)
    q = p.story_queries(w, line, t)
    cands = six(title=3, author=2, section="第1章", cid="aozora:90{i}#1/q1")
    for c in cands:
        c.row["context_text"] = ""
        c.row["quote_text"] = "焦燥感に駆られて" + "引" * 100
    monkeypatch.setattr(p, "search", lambda q, flt, **kw: cands)
    pick, by_llm = p.story_pick(w, line, t, q)  # 一節に書いてあるので 1 回目で通る
    assert by_llm and "焦燥感" in pick["shows"] and llm.calls["select"] == 1
    for c in cands:
        c.row["quote_text"] = "引" * 120
    llm2 = FeelingThenClean()
    p2 = make_planner(s_env, llm=llm2)
    monkeypatch.setattr(p2, "search", lambda q, flt, **kw: cands)
    pick, by_llm = p2.story_pick(w, line, t, q)  # 前後の文が空でも落ちずに聞き直す
    assert by_llm and "焦燥" not in pick["shows"] and llm2.calls["select"] == 2


def test_story_kinds_of_ndc():  # R2-37
    ndcs = ("NDC 913", "NDC K913", "NDC 933", "NDC 914", "NDC 915", "NDC 911", "NDC 159", "NDC 210")
    kinds = [story_kind({"ndc": n, "source_id": ""}) for n in (*ndcs, "")]
    assert kinds == ["小説", "小説", "小説", "随筆", "日記", "詩", "哲学", "その他", ""]
    assert story_kind({"ndc": "", "source_id": "legge-lunyu"}) == "古典"
    assert story_kind({}) == ""  # 古い索引の行（ndc の列が無い）は回さない


def test_format_s_puts_the_story_last():  # R2-43。config/formats.yaml の S
    spec = yaml.safe_load((DEFAULT_CONFIG_DIR / "formats.yaml").read_text("utf-8"))["formats"]["S"]
    ch = {c["role"]: c for c in spec["chapters"]}
    # coping_work は 2本立ての回だけの仕事面の章（2本立ての設計 §6.1）、coping_extra は 3 つ目の
    # 的があるときだけの章、recap は答えをまとめる章（版 1.6。見本の並び）
    roles = [
        "opening",
        "stats_past",
        "stats_now",
        "study",
        "coping_work",
        "coping",
        "coping_extra",
        "recap",
        "story",
        "ending",
    ]
    assert [c["role"] for c in spec["chapters"]] == roles
    assert spec["passages"] == {"min": 1, "max": 1} and ch["study"]["optional"]
    assert ch["coping_work"]["optional"] and ch["coping_extra"]["optional"]
    assert not ch["coping"].get("optional") and not ch["recap"].get("optional")
    assert "summary" not in ch
    story = [a + b for a, b in zip(ch["story"]["target_sec"], ch["story"]["fact_sec"], strict=True)]
    assert story == [115, 140]  # 事実が付けば 115〜140 秒（物語は二分ほど。2026-12-28）
    assert ch["recap"]["target_sec"] == [25, 35]


def test_plan_refuses_unknown_letters(s_env):  # R2-2（S は _plan_s に届く。tests/test_plan_s.py）
    p = make_planner(s_env)
    p.formats["E"] = p.formats["D"]
    with pytest.raises(PlanError, match="形式 E はありません"):
        p.plan("E", worry_id="W0007", now=NOW)


def test_story_never_picks_a_work_ending_and_rotates_kinds(s_env, monkeypatch):  # R2-36・R2-37
    p, llm, w, line, t = parts(s_env)
    q = p.story_queries(w, line, t)
    assert p.index.has_marks
    keep = dict(zip(p.index.ids, p.index.mask(Filter(exclude_ending=True)), strict=True))
    ends = {"aozora:101#3/q1", "aozora:103#3/q1"}  # 小説の 3 つ目の一節（作品の終わり）
    assert {c for c, k in keep.items() if not k} == ends
    assert all(p.index.mask(Filter()))  # 外すのは exclude_ending のときだけ
    rows = dict(zip(p.index.ids, p.index.rows, strict=True))
    filters: list[Filter] = []

    def search(q, flt, **kw):
        filters.append(flt)
        return [Scored(c, rows[c]) for c in ("aozora:101#1/q1", "aozora:102#1/q1")]

    monkeypatch.setattr(p, "search", search)
    assert p.story_pick(w, line, t, q)[0]["candidate_id"] == "aozora:101#1/q1"
    # 直近の物語の種類（小説）は後ろに回す。選び役が見る並びの 1 つ目は随筆
    pick, _ = p.story_pick(w, line, t, q, recent_kinds={"小説"})
    assert pick["candidate_id"] == "aozora:102#1/q1"
    assert re.findall(r"^- (\S+?)｜", llm.seen[-1][1], flags=re.M) == [
        "aozora:102#1/q1",
        "aozora:101#1/q1",
    ]
    assert len(filters) == 2 and all(f.exclude_ending and f.exclude_caution for f in filters)
    monkeypatch.setattr(p, "search", lambda q, flt, **kw: [])
    with pytest.raises(PlanError, match="物語の候補が見つかりません"):
        p.story_pick(w, line, t, q)


def test_index_marks_the_end_of_a_work():  # R2-36
    def chunks(wid, sections):  # sections：(章の名前, チャンクの数) の並び
        rows, seq = [], 0
        for name, n in sections:
            for _ in range(n):
                seq += 1
                rows.append(
                    {"chunk_id": f"{wid}#{seq}", "work_id": wid, "seq": seq, "section": name}
                )
        return rows

    novel = {"ndc": "NDC 913"}
    works = {
        "a:one": novel,  # 章が 1 つの 20 チャンク
        "a:three": novel,  # 章が 3 つで、最後の章が 1 チャンク
        "a:long_last": novel,  # 最後の章が 10 チャンク中 6
        "a:two_last": novel,  # 最後の章が 10 チャンク中 2（max(1, N // 5) ちょうど）
        "a:essay": {"ndc": "NDC 914"},
        "a:short": novel,  # チャンクが 2 つまでの小説
        "a:no_chunks": novel,  # HDD にチャンクの無い作品
    }
    rows = [
        *chunks("a:one", [("", 20)]),
        *chunks("a:three", [("一", 5), ("二", 4), ("三", 1)]),
        *chunks("a:long_last", [("一", 4), ("二", 6)]),
        *chunks("a:two_last", [("一", 8), ("二", 2)]),
        *chunks("a:essay", [("", 20)]),
        *chunks("a:short", [("一", 1), ("二", 1)]),
    ]
    random.Random(7).shuffle(rows)  # 読む順に頼らない
    assert ending_chunks(rows, works) == {
        "a:one#19",
        "a:one#20",
        "a:three#10",
        "a:long_last#10",
        "a:two_last#9",
        "a:two_last#10",
    }


def test_an_old_index_has_no_marks(s_env, monkeypatch):  # R2-36・R2-37・裁き R6-1・R6-7
    path = cache_path(s_env.ssd_root)
    full = pq.read_table(path)
    for drop in (["ndc", "ending"], ["ending"]):  # 片方の列が無いだけでも、印は無いとみる
        pq.write_table(full.drop_columns(drop), path)
        p, llm, w, line, t = parts(s_env)
        q = p.story_queries(w, line, t)
        assert not p.index.has_marks
        assert (p.index.mask(Filter(exclude_ending=True)) == p.index.mask(Filter())).all()
        rows = dict(zip(p.index.ids, p.index.rows, strict=True))
        first_two = [Scored(c, rows[c]) for c in ("aozora:101#1/q1", "aozora:102#1/q1")]
        monkeypatch.setattr(p, "search", lambda q, flt, two=first_two, **kw: two)
        pick, _ = p.story_pick(w, line, t, q, recent_kinds={"小説"})
        assert pick["candidate_id"] == "aozora:101#1/q1", drop  # 印が無ければ種類を回さない


NO_CHUNKS = (
    "チャンクのファイルが無いので、作品の終わりの印を付けられなかった"
    "（物語の検索は作品の終わりを外せない）"
)


def index_settings(s) -> list[str]:
    """s_env の settings を index build に合わせる（m4_corpus の augment/fake・hash の model・
    bigram）。--settings を返す。"""
    text = (
        s.path.read_text("utf-8")
        .replace('model = "local"', 'model = "fake"')
        .replace('model = "intfloat/multilingual-e5-large"', f'model = "{MODEL}"')
    )
    s.path.write_text(text + '\n[bm25]\ntokenizer = "bigram"\n', "utf-8")
    return ["--settings", str(s.path)]


def test_index_build_counts_the_ending_marks(s_env):  # R2-36・最後の見直し（progress 144）
    st = index_settings(s_env)
    r = CliRunner().invoke(app, ["index", "build", *st])
    assert r.exit_code == 0, r.output
    # 小説の 101・103 の 3 つ目の一節（第3章）。随筆の 102 と m4 の作品（NDC 159）は外さない
    lines = r.output.splitlines()
    assert lines[1] == "作品の終わりの印 2 件（2 作品）", r.output
    assert lines[0].startswith("候補 ")  # 候補の数の行のすぐ後ろ
    assert NO_CHUNKS not in r.output
    rows = pq.read_table(cache_path(s_env.ssd_root)).to_pylist()
    assert {(c["chunk_id"], c["section"]) for c in rows if c["ending"]} == {
        ("aozora:101#3", "第3章"),
        ("aozora:103#3", "第3章"),
    }


def test_index_build_warns_without_chunk_files(s_env):  # 最後の見直し（progress 144）
    st = index_settings(s_env)
    hdd = s_env.require_hdd()
    shutil.rmtree(hdd / "chunks")
    r = CliRunner().invoke(app, ["index", "build", *st])
    assert r.exit_code == 0, r.output
    assert "作品の終わりの印 0 件（0 作品）" in r.output and NO_CHUNKS in r.output
    # 使える小説が無ければ言わない（m4 の作品は NDC 159。101・103 は使えない権利にする）
    path = hdd / "clean/aozora/works.parquet"
    works = read_rows(path)
    for w in works:
        if w["work_id"] in ("aozora:101", "aozora:103"):
            w["license"] = "COPYRIGHTED"
    write_rows(path, works, WORKS_SCHEMA)
    logs: list[str] = []
    warns: list[str] = []
    adir = hdd / "augment/fake/augment_v1"
    build_index(
        hdd, s_env.ssd_root, adir, MODEL, tokenizer="bigram", log=logs.append, warn=warns.append
    )
    assert warns == [] and "作品の終わりの印 0 件（0 作品）" in logs


def test_index_build_reads_only_the_mark_columns_of_chunks(s_env, monkeypatch):  # R2-36
    hdd = s_env.require_hdd()
    chunks = (hdd / "chunks").resolve()
    seen: list[tuple[Path, object]] = []
    real = pq.read_table

    def spy(source, **kw):
        seen.append((Path(source).resolve(), kw.get("columns")))
        return real(source, **kw)

    monkeypatch.setattr(pq, "read_table", spy)
    adir = hdd / "augment/fake/augment_v1"
    build_index(hdd, s_env.ssd_root, adir, MODEL, tokenizer="bigram")
    reads = [cols for path, cols in seen if chunks in path.parents]
    assert reads, seen  # チャンクのファイルを読んだ
    assert all(cols == CHUNK_MARK_COLUMNS for cols in reads), reads  # 本文の列は読まない


def test_context_window():  # R2-10
    row = {"context_text": "あ" * 150 + "Q" * 20 + "い" * 100, "quote_text": "Q" * 20}
    assert context_window(row) == ("あ" * 120, "い" * 60)
    assert context_window({**row, "context_text": ""}) == ("", "")
    assert context_window({**row, "quote_text": "R" * 20}) == ("", "")
    # 選び役の候補は 1 行（段落の改行と字下げは詰める）
    quote = "仕事を終えても、\n　帳面のことを考える"
    para = {
        "title": "夜の机",
        "author_names": ["午"],
        "section": "第1章",
        "quote_text": quote,
        "summary_ja": "仕事のことを考える",
        "context_text": "前の段落。\n　" + quote + "\n次の段落。",
    }
    line = Planner.story_line(Scored("aozora:101#1/q1", para))
    assert line == (
        "- aozora:101#1/q1｜夜の机（午）第1章｜「仕事を終えても、 帳面のことを考える」"
        "｜要旨：仕事のことを考える｜前：前の段落。｜後：次の段落。"
    )
    # 長い候補は欄ごとに切る（題 20・著者 12・章 31・一節 120・要旨 60・前 120・後 60 字）
    long = six(title=30, author=15, section="あ" * 40, cid="aozora:00078{i}#12/q1")[0]
    long.row.update(  # 一節と要旨も上限より長く
        quote_text="引" * 130,
        summary_ja="要" * 70,
        context_text="あ" * 200 + "引" * 130 + "い" * 200,
    )
    assert Planner.story_line(long) == (
        f"- aozora:000781#12/q1｜{'題' * 20}（{'著' * 12}）{'あ' * 30}…"
        f"｜「{'引' * 120}」｜要旨：{'要' * 60}｜前：{'あ' * 120}｜後：{'い' * 60}"
    )


def test_unsafe_story_works_and_the_intervals(s_env):  # R2-17・D-043
    p, llm, w, line, t = parts(s_env)
    q = p.story_queries(w, line, t)
    assert unsafe_story_works(p.conn) == set()  # 段3a のあらすじの表がまだ無い

    def shown():
        p.story_pick(w, line, t, q)
        return {c.split("#")[0] for c in re.findall(r"^- (\S+?)｜", llm.seen[-1][1], flags=re.M)}

    assert {"aozora:101", "aozora:102", "aozora:103"} <= shown()
    with p.conn:
        p.conn.execute("CREATE TABLE synopses(work_id TEXT, issues TEXT)")
        p.conn.executemany(
            "INSERT INTO synopses VALUES (?, ?)",
            [
                ("aozora:101", "安全：死因を避けられない"),
                # 安全の問題が 1 つ目でなくても外す
                ("aozora:103", "長さ：あらすじが長い；安全：死因を避けられない"),
                ("aozora:102", "長さ：あらすじが長い"),
            ],
        )
    assert unsafe_story_works(p.conn) == {"aozora:101", "aozora:103"}
    got = shown()
    assert "aozora:102" in got and not {"aozora:101", "aozora:103"} & got
    with p.conn:  # 直近の回で使った作品も外す（今の再使用の間隔）
        p.conn.execute(
            "INSERT INTO episodes(episode_id, format, worry_ids, state, created_at) "
            "VALUES ('E20261031-01', 'A', '[]', 'planned', '2026-10-31 00:00:00')"
        )
        p.conn.execute(
            "INSERT INTO usage VALUES "
            "('E20261031-01', 'aozora:102#1/q1', 'aozora:102', NULL, 'main')"
        )
    assert not {"aozora:101", "aozora:102", "aozora:103"} & shown()


def test_story_pick_leaves_out_the_given_works_and_people(s_env):  # 2本立ての設計 §6.4（先人）
    p, llm, w, line, t = parts(s_env)
    q = p.story_queries(w, line, t)

    def shown(**kw):
        p.story_pick(w, line, t, q, **kw)
        return {c.split("#")[0] for c in re.findall(r"^- (\S+?)｜", llm.seen[-1][1], flags=re.M)}

    assert {"aozora:101", "aozora:102", "aozora:103"} <= shown()
    got = shown(exclude_work_ids=["aozora:101"], exclude_author_ids=["aozora:person:p102"])
    assert "aozora:103" in got and not {"aozora:101", "aozora:102"} & got


def test_a_to_d_select_messages_are_unchanged(s_env):  # 形式 A〜D の選び役の文は 1 字も変えない
    p = make_planner(s_env)
    worry = {"worry_id": "W0001", "text_general": "同期の昇進を素直に喜べない"}
    row = {
        "title": "比べる心",
        "author_names": ["甲"],
        "section": "第1章",
        "quote_text": "一節",
        "summary_ja": "要旨",
        "context_text": "前の文。一節。後の文。",
    }
    system, user = p.select_messages("A", [worry], [Scored("aozora:001#1/q1", row)], "- 決まり")
    assert user == (
        "形式：A 悩みを古典で考える\n悩み：\n- W0001：同期の昇進を素直に喜べない\n\n候補：\n"
        "- aozora:001#1/q1｜比べる心（甲）第1章｜「一節」｜要旨：要旨"
    )
    assert system.startswith("あなたは、古典の一節で") and "\n- 決まり\n" in system
