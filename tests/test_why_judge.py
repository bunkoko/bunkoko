"""「なぜ」の回の判定（koten.why.judge）と、台本のファイルを扱うコマンド（koten why …）。

AI は偽物。判定の記録は、写しの config のとなり（docs/checks）に書く。"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import load_settings
from koten.db import connect
from koten.llm import LLMError
from koten.script.writer import ScriptConfig
from koten.why.judge import SCHEMA, ask, judge, question, question_sha, record_path, verdict
from koten.why.run import _ledger_db, check
from koten.why.source import WhyError, read_why
from tests.s_fixture import settings_in
from tests.why_fixture import TITLES_ONLY, WHY, why_config, with_study, write_why

SHORT = ScriptConfig(min_sec=60, max_sec=900)
NOW = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
PROMPT = "why_judge_v2"
QUOTE = "仕事の量は、働く時間ほどには減っていないのだろう。"
BAD = {
    "kind": "guess_as_fact",
    "must": True,
    "para": "3-2",
    "quote": QUOTE,
    "why": "推定である",
    "fix": "仕事の量は、減っていないのではないか。",
}


class FakeJudge:
    """決めた答えを順に返す判定役。"""

    name = "judge-x"

    def __init__(self, *answers):
        self.answers = [x if isinstance(x, str) else json.dumps({"problems": x}) for x in answers]
        self.asked: list[tuple[str, str]] = []

    def complete(self, system, user, schema=None):
        assert schema is SCHEMA
        self.asked.append((system, user))
        return self.answers.pop(0)


@pytest.fixture
def config(tmp_path):
    folder = why_config(tmp_path)
    shutil.copytree("prompts", folder.parent / "prompts", dirs_exist_ok=True)
    return folder


def shown(config) -> str:
    return question(check(config, "test", SHORT), config.parent / "prompts", PROMPT)[1]


def told(config):
    return verdict(check(config, "test", SHORT), config, config.parent / "prompts", PROMPT)


def run(config, *answers) -> FakeJudge:
    llm = FakeJudge(*answers)
    got = check(config, "test", SHORT)
    judge(got, config, llm, config.parent / "prompts", PROMPT, now=NOW)
    return llm


# --- 判定役に見せる文 ------------------------------------------------------------


def test_the_judge_sees_the_whole_script_and_where_it_comes_from(config):
    text = shown(config)
    assert "{" not in text.replace("{{", "")  # 差し込み忘れが無い
    script = text.partition("【台本】")[2]
    assert "\n■ 2　働く時間は短くなったのか（ほんとうかの段）" in script
    # 差し込んだ所は〔 〕で囲み、画面の文字は、そのすぐ上の段落と一緒に見せる
    said = "とても長く働く人は〔四パーセントほど〕になった。"
    assert f"{said}\n　画面：数字：週に60時間以上働いた人　〔4.2%〕" in script
    assert "\n　画面：グラフ：〔週60時間以上働いた人の割合〕　〔6.9%〕（〔2018年〕）" in script
    assert "\n1-3　黒い猫：" in script and "昔の人の言葉：〔昔よりも" in script
    # 材料：正確な文と資料の場所・式と仮定・出来事と出典・提案・人物・昔の人の文
    for part in (
        "- [hours_2018] フルタイムで働く人が、ひと月に働いた時間の平均は167.5時間"
        "（毎月勤労統計調査、2018年）\n  資料の場所：確報の第2表",
        "- cut：7.0時間。声では「七時間」。式：[hours_2018] - [hours_2025]",
        "- days：20日。声では「二十日」。置いた仮定。ひと月に働く日の数を置いた",
        "- 「六時」：例え話の時刻",
        "- 2019年4月、残業に罰則の付いた上限ができた。（厚生労働省「上限規制の解説」）",
        "- お茶一杯の分だけ先に取っておく",
        "【例え話の人物】Aさん（会社員。",
        "けれども実際はどうか？",
    ):
        assert part in text, part


def test_the_judge_is_told_who_another_person_is(config):
    before = shown(config)
    line = "仕事の量は、働く時間ほどには減っていないのだろう。"
    text = WHY.replace("plain:\n", "people:\n  Bさん: 半年で辞めた新人\nplain:\n", 1)
    write_why(config, text.replace(line, line + "Bさんの席は、きょうから空いている。", 1))
    person = next(x for x in before.splitlines() if x.startswith("【例え話の人物】"))
    assert f"{person}\nBさん（半年で辞めた新人）\n" in shown(config)
    write_why(config)


def test_the_judge_is_told_what_the_cat_is_like(config):
    system, _ = question(check(config, "test", SHORT), config.parent / "prompts", PROMPT)
    cat = next(x for x in system.splitlines() if x.startswith("- cat："))
    for part in (
        "無邪気",
        "知らないこと",
        "猫の暮らし",
        "責め",
        "問いに、あとの語りが答えていない",
    ):
        assert part in cat, part


def test_the_settings_and_the_default_use_the_same_rules():
    from koten.why import commands

    assert load_settings().section("why")["judge_prompt"] == commands.PROMPT == PROMPT


def test_the_judge_sees_the_exact_words_of_a_study(tmp_path, config):
    prompts = config.parent / "prompts"
    _, plain = question(check(config, "test", SHORT), prompts, PROMPT)
    assert "- [研究]" not in plain
    _, user = question(check(with_study(config), "test", SHORT), prompts, PROMPT)
    assert "- [研究] 仕事のあとに仕事のメールを読む人ほど、仕事から気持ちを離しにくい傾向" in user
    assert "  調べた人：ヨーロッパの会社員300人" in user
    assert "  言えないこと：ヨーロッパの働く人を調べたもので、日本の働く人にも" in user


def test_a_file_without_a_body_cannot_be_judged(tmp_path):
    config = why_config(tmp_path, TITLES_ONLY)
    with pytest.raises(WhyError, match="まだ本文が無い"):
        shown(config)


# --- 答え ----------------------------------------------------------------------


def test_must_problems_stop_and_others_are_notes(config):
    assert "判定がまだ" in told(config).must[0]
    run(config, [BAD, BAD | {"must": False, "kind": "unclear", "why": "誰の話か", "fix": ""}])
    v = told(config)
    assert v.must == [
        f"3-2「{QUOTE}」：推定を事実のように言っている。推定である（案：{BAD['fix']}）"
    ]
    assert v.notes == [f"3-2「{QUOTE}」：声で一度聞いただけでは分からない。誰の話か"]
    assert v.record == {
        "name": "test",
        "sha": question_sha(
            *question(check(config, "test", SHORT), config.parent / "prompts", PROMPT)
        ),
        "prompt": PROMPT,
        "judge": "judge-x",
        "judged_at": "2026-12-30T09:00:00+00:00",
    }


@pytest.mark.parametrize(
    "first",
    [
        "まとまった答えではない",
        '{"problems": [{"kind": "wrong_claim"}]}',
        [BAD | {"kind": "boring"}],
        [BAD | {"must": "はい"}],
        [BAD | {"quote": "台本に無い文"}],
        [BAD | {"quote": ""}],
    ],
)
def test_an_answer_in_a_wrong_shape_is_asked_again(config, first):
    llm = run(config, first, [BAD])
    assert len(llm.asked) == 2 and "前の答えの直す点：" in llm.asked[1][1]
    assert len(told(config).must) == 1


def test_the_quote_may_carry_the_brackets_of_the_listing(config):
    run(config, [BAD | {"quote": "とても長く働く人は〔四パーセントほど〕になった。"}])
    assert len(told(config).must) == 1


def test_problems_are_kept_even_if_the_quote_never_matches():
    llm = FakeJudge(*[[BAD | {"quote": "無い文"}]] * 3)
    assert [p.quote for p in ask(llm, "s", "【台本】何か")] == ["無い文"]
    with pytest.raises(LLMError, match="答えを読めない"):
        ask(FakeJudge("a", "b", "c"), "s", "【台本】何か")


# --- 判定がいまの文へのものか --------------------------------------------------------


def test_a_change_of_words_needs_a_new_judgement(config):
    run(config, [])
    assert told(config).must == []
    # オーナーの返事の名前と日だけなら、判定は使える
    named = WHY.replace("取っておく, by: オーナー, at: 2026-12-30}", "取っておく}")
    write_why(config, named)
    assert told(config).must == []
    write_why(config, WHY.replace("少しずつ減ってきたのだ", "少しずつ減ったのである"))
    assert "文が変わった" in told(config).must[0]
    write_why(config)
    path = config / "stats.csv"  # 台帳の数の注が変わっても、見せる文が変わる
    path.write_text(path.read_text("utf-8").replace("確報の第2表", "速報の第1表"), "utf-8")
    assert "文が変わった" in told(config).must[0]


def test_a_broken_record_stops(config):
    record_path(config, "test").parent.mkdir(parents=True, exist_ok=True)
    record_path(config, "test").write_text('{"problems": [{"kind": 1}]}', "utf-8")
    with pytest.raises(WhyError, match="読めない"):
        told(config)


# --- コマンド -------------------------------------------------------------------


@pytest.fixture
def cli(config, settings_file, monkeypatch):
    """koten why … を、写しの config と偽の判定役で動かす。"""
    path = settings_in(config, settings_file)
    text = path.read_text("utf-8")
    path.write_text(text + "\n[episode]\nmin_sec = 60\nmax_sec = 900\nchars_per_min = 300\n")
    llm = FakeJudge([BAD], [])
    monkeypatch.setattr("koten.llm.make_llm", lambda conf, model=None: llm)

    def call(*argv):
        out = CliRunner().invoke(
            app, ["why", *argv, "--settings", str(path)], env={"COLUMNS": "200"}
        )
        return out.exit_code, out.output

    return call, llm, load_settings(path)


def test_commands_from_the_file_to_the_episode(cli, config):
    call, llm, s = cli
    code, out = call("list")
    assert code == 0 and "直す所 0・返事を待つこと 0・判定で止まる所 1" in out
    code, out = call("check", "--id", "test", "--show")
    assert "見る人が得るもの：自分のせいにしなくてすむ／明日のひと息を先に取っておける" in out
    assert code == 0 and "■ 1　" in out and "uv run koten why judge --id test" in out
    conn = _ledger_db(s.ssd_root, read_why(config, "test"), config)
    conn.close()
    code, out = call("build", "--id", "test")
    assert code == 2 and "判定がまだ" in out
    code, out = call("judge", "--id", "test")  # 1 度目：直すまで公開しない問題がある
    assert code == 1 and QUOTE in out
    code, out = call("judge", "--id", "test")  # 同じ文なら、AI をもう一度は呼ばない
    assert code == 1 and len(llm.asked) == 1
    code, out = call("build", "--id", "test")
    assert code == 2 and "推定を事実のように" in out
    write_why(config, WHY.replace(QUOTE, "仕事の量は、減っていないのではないか。"))
    assert call("judge", "--id", "test")[0] == 0 and len(llm.asked) == 2
    code, out = call("build", "--id", "test")
    assert code == 0 and "script_done" in out, out
    states = connect(s.ssd_root).execute("SELECT state FROM episodes").fetchall()
    assert [r["state"] for r in states] == ["script_done"]


def test_commands_say_what_is_missing(cli, config):
    call, llm, _ = cli
    assert call("check", "--id", "gone")[0] == 2
    write_why(config, WHY.replace("少しずつ減って", "年々減って"))
    code, out = call("check", "--id", "test")
    assert code == 1 and "年々" in out
    code, out = call("judge", "--id", "test")
    assert code == 2 and "先に直す" in out and not llm.asked
    write_why(config, TITLES_ONLY, name="next")
    code, out = call("list")
    assert "next　" in out and "題名の案だけ" in out
    assert "題名を選んでもらう" in call("check", "--id", "next")[1]
    assert call("judge", "--id", "next")[0] == 2


def test_todo_and_compare_before_the_episode(cli, config, tmp_path):
    """回にする前に、確かめていない行を書き出し、民間の調査の数字だけを見比べのページにする。"""
    call, _, s = cli
    path = config / "stats.csv"
    text = path.read_text("utf-8")
    old = "160.5,時間,毎月勤労統計調査,2025,https://www.mhlw.go.jp/toukei/list/30-1.html"
    assert text.count(old) == 1
    url = "https://rc.persol-group.co.jp/x.pdf"
    text = text.replace(old, f"160.5,時間,パーソル総合研究所「試し」,2025,{url}")
    path.write_text(text.replace("AI（調べ役と見直し役）", "オーナー", 1), "utf-8")  # 2018 年の行
    out = tmp_path / "todo.json"
    code, said = call("todo", "--id", "test", "--out", str(out))
    assert code == 0 and "民間の調査の数字 1" in said and "sources compare" in said, said
    todo = json.loads(out.read_text("utf-8"))
    assert todo["stats"] == ["hours_2025"] and todo["facts"] == ["F-x-cap"]
    page = tmp_path / "page" / "index.html"
    argv = ["sources", "compare", "--todo", str(out), "--out", str(page)]
    got = CliRunner().invoke(app, [*argv, "--settings", str(config / "settings.toml")])
    assert got.exit_code == 0 and "数字 1 個・資料 1 つ" in got.output, got.output
    html = page.read_text("utf-8")
    assert "160.5時間" in html and url in html and "167.5" not in html
    assert "動画「残業は減ったのに、なぜ息つくひまもないのか」で使う" in html


def test_todo_lists_the_rows_used_only_in_a_calculation(cli, config, tmp_path):
    """画面に計算の答えだけを出した数も、もとの行を確かめるまで一覧に残る。"""
    call, _, _ = cli
    row = next(x for x in WHY.splitlines() if x.startswith("> 数字：フルタイム"))
    write_why(config, WHY.replace(row, "> 計算：フルタイムで働く人のひと月の差　{{val:cut}}"))
    out = tmp_path / "todo.json"
    assert call("todo", "--id", "test", "--out", str(out))[0] == 0
    assert json.loads(out.read_text("utf-8"))["stats"] == ["hours_2018", "hours_2025"]


def test_todo_when_every_row_is_checked(cli, monkeypatch, tmp_path):
    """確かめる行が無いのに、ページを作るコマンドを案内しない。"""
    call, _, _ = cli
    nothing = {k: [] for k in ("stats", "series", "keys", "findings", "facts")}
    monkeypatch.setattr("koten.media.produce.unchecked_parts", lambda ep, config_dir: nothing)
    code, said = call("todo", "--id", "test", "--out", str(tmp_path / "todo.json"))
    assert code == 0 and "民間の調査の数字 0・ほかの数字 0" in said and "出来事 0" in said, said
    assert "koten sources" not in said


def test_todo_needs_a_script(cli, config, tmp_path):
    call, _, _ = cli
    write_why(config, TITLES_ONLY)
    out = tmp_path / "todo.json"
    assert call("todo", "--id", "test", "--out", str(out))[0] == 2 and not out.exists()
