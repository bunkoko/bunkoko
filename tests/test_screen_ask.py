"""画面の絵を、Mac から ChatGPT にまとめて頼む（koten.media.screen_ask・koten scenes ask）。

2027-01-01 オーナー「2.はい」：台本が決まったあと、画面の絵を、Claude がオーナーの Mac から
ChatGPT に直接頼む。使用量の上限に届いたら止めて知らせる。

ここでは、Codex の代わりに、同じ形で答える小さなプログラムを動かす（外へは何も送らない）。
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.config import DEFAULT_CONFIG_DIR, REPO_ROOT
from koten.media import screen_ask as sa
from koten.media import screen_brief as sb
from koten.visuals import screens as sr
from koten.visuals.pictures import accept_pictures, estimate_timing, renew
from tests.s_fixture import settings_in
from tests.test_drawn import drawing
from tests.test_screen_brief import LINES, SPECS, line
from tests.test_screens import EID, REWRITTEN, art, listed

HEAD = (REPO_ROOT / "templates" / sb.HEAD_FILE).read_text("utf-8")
SAMPLES = [REPO_ROOT / "docs/brand/img" / x for x in sa.SAMPLES]

# 本物の Codex と同じ形：記録（標準エラー）のはじめに会話の番号、答えは -o のファイル、絵は
# CODEX_HOME/generated_images/（会話の番号）/ に置く。plan.json で、何回目にどう答えるかを決める
FAKE = """#!{python}
import json, os, pathlib, shutil, sys, time
here = pathlib.Path(__file__).parent
args, text = sys.argv[1:], sys.stdin.read()
n = len(list(here.glob("call-*.json"))) + 1
while True:
    try:
        with open(here / f"call-{{n}}.json", "x") as f:
            json.dump({{"args": args, "text": text, "env": sorted(os.environ)}}, f)
        break
    except FileExistsError:
        n += 1
plan = json.loads((here / "plan.json").read_text())
number = text.rsplit("【画面", 1)[1].split("】")[0] if "【画面" in text else "0"
what = plan.get(number, plan.get("all", "draw"))
talk = f"01a2cf29-1c0c-7493-bfee-{{n:012d}}"
head = f"OpenAI Codex\\n--------\\nmodel: x\\nsession id: {{talk}}\\n--------\\nuser"
print(head, text, sep="\\n", file=sys.stderr)
if what == "full":
    print("ERROR: You've hit your usage limit. Try again in 2 days.", file=sys.stderr)
    sys.exit(1)
if what == "broken":
    print("ERROR: stream disconnected", file=sys.stderr)
    sys.exit(1)
if what == "slow":
    time.sleep(30)
answer = plan.get("answer", f"画面{{number}}の絵を描きました。")
if what == "draw":
    place = pathlib.Path(os.environ["CODEX_HOME"]) / "generated_images" / talk
    place.mkdir(parents=True)
    shutil.copy(here / f"art-{{number}}.png", place / "exec-1.png")
elif what == "refuse":
    answer = "その絵は作れません。"
pathlib.Path(args[args.index("-o") + 1]).write_text(answer)
"""


@pytest.fixture
def codex(tmp_path, monkeypatch) -> sa.Codex:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    place = tmp_path / "bin"
    place.mkdir()
    command = place / "codex"
    command.write_text(FAKE.format(python=sys.executable), "utf-8")
    command.chmod(command.stat().st_mode | stat.S_IXUSR)
    for n in range(1, 6):
        art(place / f"art-{n}.png", ink=f"#ee{n}{n}d8")
    say(tmp_path)
    return sa.Codex(command, tmp_path / "codex-home", tmp_path / "work")


def say(tmp_path: Path, **plan: str) -> None:
    """偽の Codex が、どの画面の絵にどう答えるか（"1": "full" など。書かない画面は絵を描く）。"""
    (tmp_path / "bin/plan.json").write_text(json.dumps(plan), "utf-8")


def calls(tmp_path: Path) -> list[dict]:
    found = sorted((tmp_path / "bin").glob("call-*.json"), key=lambda p: int(p.stem[5:]))
    return [json.loads(p.read_text()) for p in found]


def page(found: sr.ScreenSet, head: str = HEAD) -> str:
    """koten scenes brief が書く一覧。画面 1（昔の言葉）だけ、場面が書いてある。"""
    screens = sb.build_screens(estimate_timing(LINES, EID), SPECS)
    for x in screens:
        x.scene = sb.OPEN if x.n > 1 else "夜の電車で、隅に座る人"
        x.items = [] if x.n > 1 else ["電車の座席"]
    return sb.to_markdown("題", screens, head=head, day="2027-01-02", people={"Aさん": "セーター"})


def ready(tmp_path: Path) -> sr.ScreenSet:
    found = listed(tmp_path)
    renew(None, found)
    return found


IDEAS = {2: "巨大なおにぎりの上で働く人", 3: "砂時計の中の昼休み", 4: "伸びる影", 5: "空の弁当箱"}


def ask(found, codex, **kw):
    said: list[str] = []
    got = sa.ask_screens(
        found, page(found), kw.pop("ideas", IDEAS), codex, samples=SAMPLES, log=said.append, **kw
    )
    return got, "\n".join(said)


# --- 一覧を読む・頼む文を作る -------------------------------------------------


def test_reads_the_first_box_and_every_screen(tmp_path):
    found = ready(tmp_path)
    head, blocks = sa.read_page(page(found))
    assert head.startswith("YouTube チャンネル「黒猫の夜学」") and "・Aさん：セーター" in head
    assert list(blocks) == [1, 2, 3, 4, 5]
    assert blocks[1].startswith("【画面1】") and "入れる物：電車の座席" in blocks[1]
    assert all(blocks[p.n].endswith(f"語り：{p.text}") for p in found.pictures)
    assert sa.open_numbers(blocks) == [2, 3, 4, 5]


def test_one_screen_is_asked_with_its_idea_and_the_ideas_it_must_not_repeat(tmp_path):
    head, blocks = sa.read_page(page(ready(tmp_path)))
    text = sa.one_prompt(head, blocks, 3, IDEAS)
    # 手で貼るときの進め方（「次」と送る）は、1 枚だけ作る頼み方に替わる
    assert "「次」と送ったら" not in text and "まだ作らないでください" not in text
    assert "作るのは、いちばん下に書いた【画面3】の絵1枚だけです" in text
    others = text[text.index("【ほかの画面で使うたとえ】") : text.index("【画面3】", 400)]
    assert "画面2：巨大なおにぎりの上で働く人" in others and "砂時計" not in others
    assert text.count("砂時計の中の昼休み") == 1
    assert text.rstrip().endswith("砂時計の中の昼休み")
    # 場面が書いてある画面の行は、たとえではなく注文として渡す
    fixed = sa.one_prompt(head, blocks, 1, IDEAS | {1: "座席を大きく描く"})
    assert "画面1の注文：座席を大きく描く" in fixed and "画面3のたとえ：" in text
    # 案がまだ無くても頼める
    assert "【ほかの画面で使うたとえ】" not in sa.one_prompt(head, blocks, 1, {})


def test_stops_when_the_first_box_has_changed(tmp_path):
    with pytest.raises(sa.AskError, match="進め方の 2 行"):
        sa.one_prompt("別の文", {1: "【画面1】"}, 1, {})


def test_ideas_are_asked_for_the_open_screens_only(tmp_path):
    head, blocks = sa.read_page(page(ready(tmp_path)))
    text = sa.ideas_prompt(head, blocks, [2, 3, 4, 5], {})
    assert "今回は、絵を作りません" in text and "「次」と送ったら" not in text
    assert "画面2〜5" in text and all(x in text for x in blocks.values())
    got = sa.read_ideas(
        "画面2：巨大なおにぎり\n・画面3: 砂時計\n画面9：無い画面\nでは始めます", blocks
    )
    assert got == {2: "巨大なおにぎり", 3: "砂時計"}
    # もう決まっている案があれば、重ならないように一緒に渡す
    assert "もう決まっている" not in text
    more = sa.ideas_prompt(head, blocks, [4, 5], got)
    known = more[more.index("【もう決まっているたとえ】") : more.index("【画面1】")]
    assert "画面2：巨大なおにぎり" in known and "画面4〜5" in more


def test_ideas_stay_with_the_same_talk_when_the_numbers_move(tmp_path):
    found = ready(tmp_path)
    text = sa.ideas_markdown("題", IDEAS, found, day="2027-01-02")
    assert f"- 画面3：砂時計の中の昼休み\n  - 語り：{found.pictures[2].text}\n" in text
    assert sa.kept_ideas(text, found) == IDEAS
    # 台本が変わって画面が 1 枚減り、番号がずれた一覧。語りが同じ画面の案だけを使う
    lines = [LINES[0], line("ch0-s2", REWRITTEN), *LINES[2:]]
    moved = listed(tmp_path, lines)
    assert [p.text for p in moved.pictures[1:4]] == [p.text for p in found.pictures[2:5]]
    assert sa.kept_ideas(text, moved) == {2: IDEAS[3], 3: IDEAS[4], 4: IDEAS[5]}
    # 場面が書いてある画面に、手で足した注文（語りの行は無くてよい）
    assert sa.kept_ideas(text + "- 画面1：座席を大きく描く\n", found)[1] == "座席を大きく描く"


# --- まとめて頼む -------------------------------------------------------------


def test_every_missing_picture_is_asked_and_put_in_its_place(tmp_path, codex):
    found = ready(tmp_path)
    got, said = ask(found, codex)
    assert got.done == [1, 2, 3, 4, 5] and not got.failed and not got.left and not got.stopped
    assert [found.issues(p) for p in found.pictures] == [[]] * 5
    sent = calls(tmp_path)
    assert len(sent) == 5
    # 絵は、会話の番号で結ぶ。同時に頼んでも入れ替わらない
    for p in found.pictures:
        want = tmp_path / f"want-{p.n}"
        want.mkdir()
        other = sr.ScreenSet(EID, "", want, found.pictures)
        sr.put_screen(other, p.n, tmp_path / f"bin/art-{p.n}.png")
        assert other.path(p).read_bytes() == found.path(p).read_bytes()
    # 元の絵・頼んだ文・答えは、作業の場所に残す
    assert (codex.work / EID / "03.png").is_file()
    assert "画面3の絵を描きました" in (codex.work / EID / "03-answer.md").read_text("utf-8")
    # 渡すのは文と見本の絵だけ。コマンドを動かす機能・ネットを調べる機能は切る。空の場所で動かす
    args = sent[0]["args"]
    assert args[0] == "exec" and args[args.index("--sandbox") + 1] == "read-only"
    assert args[args.index("--web-search") + 1] == "disabled"
    off = {args[i + 1] for i, x in enumerate(args) if x == "--disable"}
    assert {"shell_tool", "unified_exec", "apps", "plugins", "computer_use", "browser_use"} <= off
    assert [args[i + 1] for i, x in enumerate(args) if x == "-i"] == [str(x) for x in SAMPLES]
    empty = Path(args[args.index("-C") + 1])
    assert empty.is_dir() and not list(empty.iterdir())
    # もう一度動かしても、絵のある画面は頼まない
    again, said = ask(found, codex)
    assert not again.done and len(calls(tmp_path)) == 5 and "どの画面にも" in said


def test_keys_and_the_contact_are_not_handed_over(tmp_path, codex, monkeypatch):
    for name in ("KOTEN_CONTACT", "KOTEN_ESTAT_APPID", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "x")
    ask(ready(tmp_path), codex, numbers=[1])
    names = calls(tmp_path)[0]["env"]
    assert "CODEX_HOME" in names and "PATH" in names
    assert not [x for x in names if x.startswith("KOTEN_") or x.endswith("_API_KEY")]


def test_chosen_numbers_are_asked_again(tmp_path, codex):
    found = ready(tmp_path)
    ask(found, codex, numbers=[2])
    accept_pictures(found, [2], day="2027-01-02")
    drawing(tmp_path / "bin/art-2.png", art=(940, 200, 1340, 740), ground=sr.GROUND, ink="#eeaad8")
    got, said = ask(found, codex, numbers=[2])
    assert got.done == [2] and len(calls(tmp_path)) == 2
    assert "前の絵を置き換えた" in said and not found.checked(found.pictures[1])
    with pytest.raises(sa.AskError, match="画面9 はありません"):
        ask(found, codex, numbers=[9])


def test_usage_limit_stops_everything(tmp_path, codex):
    found = ready(tmp_path)
    say(tmp_path, **{"2": "full"})
    got, said = ask(found, codex, at_once=1)
    assert got.done == [1] and got.left == [2, 3, 4, 5] and got.stopped == sa.FULL
    assert len(calls(tmp_path)) == 2  # 上限のあとは、新しく頼まない
    assert "usage limit" in said and "Try again in 2 days" in said


def test_two_failures_in_a_row_stop_but_one_does_not(tmp_path, codex):
    found = ready(tmp_path)
    say(tmp_path, **{"2": "refuse"})
    got, said = ask(found, codex, at_once=1)
    assert got.done == [1, 3, 4, 5] and list(got.failed) == [2] and not got.stopped
    assert "その絵は作れません。" in got.failed[2]
    say(tmp_path, **{"all": "broken"})
    found = ready(tmp_path / "b")
    got, said = ask(found, codex, at_once=1)
    assert list(got.failed) == [1, 2] and got.left == [3, 4, 5] and got.stopped
    assert "stream disconnected" in said


def test_a_slow_answer_is_given_up(tmp_path, codex):
    say(tmp_path, **{"1": "slow"})
    answer = codex.ask(tmp_path / "work/x", "【画面1】", timeout=1)
    assert answer.picture is None and "1 秒" in answer.problem


def test_no_new_picture_is_started_when_time_is_short(tmp_path, codex):
    found = ready(tmp_path)
    now = iter(range(0, 10_000, 100))  # 1 回見るたびに 100 秒進む時計
    got, said = ask(found, codex, at_once=1, seconds=450, clock=lambda: next(now))
    assert got.done and got.left and got.done + got.left == [1, 2, 3, 4, 5]
    assert got.stopped == sa.TIME and len(calls(tmp_path)) == len(got.done)


def test_waiting_is_cut_to_the_time_that_is_left(tmp_path):
    waited = []

    class Spy(sa.Codex):
        def ask(self, place, text, images=(), *, effort="", timeout=0.0):
            waited.append(timeout)
            return sa.Answer("絵は作れません")

    now = iter([0, 0, 50, 400, 450, 500])
    spy = Spy(tmp_path / "codex", tmp_path / "home", tmp_path / "work")
    got, said = ask(ready(tmp_path), spy, at_once=1, seconds=540, clock=lambda: next(now))
    assert waited == [300, 170]  # 540 秒を 30 秒過ぎるまでに、どの絵もあきらめる


def test_an_old_list_is_not_used(tmp_path, codex):
    found = ready(tmp_path)
    old = page(found).replace(
        "\n\n- 書いた日", "\n\n**まだ使わない。** 前の台本の文。\n\n- 書いた日", 1
    )
    with pytest.raises(sa.AskError, match="まだ使わない"):
        sa.ask_screens(found, old, {}, codex, samples=SAMPLES)
    changed = page(found).replace(f"語り：{found.pictures[1].text}", "語り：ほかの語り。")
    with pytest.raises(sa.AskError, match="語りが違います：画面2（"):
        sa.ask_screens(found, changed, {}, codex, samples=SAMPLES)
    assert not calls(tmp_path)


# --- コマンド -----------------------------------------------------------------


@pytest.fixture
def run(tmp_path, codex, monkeypatch):
    """写しの config で koten scenes ask を動かす。"""
    config = tmp_path / "config"
    config.mkdir()
    (config / "sources.yaml").write_text("{}", "utf-8")
    settings = settings_in(config, DEFAULT_CONFIG_DIR / "settings.toml")
    text = settings.read_text("utf-8")
    assert "[chatgpt]" in text and f'codex = "{sa.CODEX}"' in text
    text = text.replace(sa.CODEX, str(codex.command)).replace("~/koten-hot", str(tmp_path / "hot"))
    settings.write_text(text, "utf-8")
    found = ready(config)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / f"{EID}.md").write_text(page(found), "utf-8")

    def run(*args: str) -> tuple[int, str]:
        base = ["scenes", "ask", "--episode", EID, "--docs", str(docs), "--settings", str(settings)]
        res = CliRunner().invoke(app, [*base, *args])
        return res.exit_code, res.output

    run.docs, run.found = docs, found
    return run


def test_command_writes_the_ideas_first_and_then_asks_the_pictures(tmp_path, run):
    code, said = run()
    assert code == 2 and "--ideas" in said and not calls(tmp_path)  # 案が先
    lines = "\n".join(f"画面{n}：{x}" for n, x in IDEAS.items())
    say(tmp_path, answer=lines, all="talk")
    code, said = run("--ideas")
    assert code == 0, said
    ideas = (run.docs / f"{EID}-ideas.md").read_text("utf-8")
    assert "- 画面3：砂時計の中の昼休み" in ideas
    first = calls(tmp_path)[0]
    assert first["args"].count("-i") == 2 and "今回は、絵を作りません" in first["text"]
    # 案は、頼まれないかぎり書き直さない（Claude が直した行を消さないため）
    code, said = run("--ideas")
    assert code == 0 and len(calls(tmp_path)) == 1 and "そのまま" in said
    say(tmp_path)
    code, said = run("--n", "3")
    assert code == 0 and "砂時計の中の昼休み" in calls(tmp_path)[1]["text"]
    code, said = run()
    assert code == 0 and "新しく受け取った絵 4 枚" in said and "5 枚のうち 5 枚" in said
    assert all(not run.found.issues(p) for p in run.found.pictures)


def test_command_asks_again_for_missing_ideas_and_reports_a_full_plan(tmp_path, run):
    say(tmp_path, answer="画面2：巨大なおにぎり\n画面3：砂時計", all="talk")
    code, said = run("--ideas")
    assert code == 1 and "画面4〜5" in said and len(calls(tmp_path)) == 2
    again = calls(tmp_path)[1]["text"]
    assert "画面4〜5" in again and "画面2：巨大なおにぎり" in again
    say(tmp_path, all="full")
    code, said = run("--n", "1")
    assert code == 3 and "使用量の上限" in said


def test_command_says_when_codex_is_missing(tmp_path, run, codex):
    (run.docs / f"{EID}-ideas.md").write_text("- 画面2：あ\n", "utf-8")
    codex.command.unlink()
    code, said = run()
    assert code == 2 and "ChatGPT の Mac のアプリ" in said
