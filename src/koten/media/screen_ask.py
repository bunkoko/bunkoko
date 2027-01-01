"""画面の絵を、Mac から ChatGPT にまとめて頼む（koten scenes ask。docs/chatgpt_screens.md）。

2027-01-01 オーナー「2.はい」：台本が決まったあと、画面の絵を、Claude がオーナーの Mac から
ChatGPT に直接頼む。使うのは、オーナーが「はい」と言った絵だけ。

1. `koten scenes ask --ideas`：「場面：おまかせ」の画面の全部について、どんなたとえの絵にするかを、
   1 回の会話で 1 行ずつ決めてもらう（絵は作らない）。絵は 1 枚ずつ別の会話で頼むので、先に決めて
   おかないと、同じたとえが重なる。docs/screens/<回>-ideas.md に書き、Claude が読んで直せる
2. `koten scenes ask`：まだ絵の無い画面を、1 枚ずつ別の会話で頼む（同時に 3 枚まで）。できた絵は
   koten scenes put と同じ形にそろえて置く。時間の上限で止まり、もう一度動かすと続きから頼む

使うのは、OpenAI の Codex というコマンド（ChatGPT の Mac のアプリの中にあり、オーナーの ChatGPT の
サインインで動く）。渡すのは、一覧の文と見本の絵だけ。空のフォルダで動かし、コマンドを動かす機能・
ネットを調べる機能・ほかのアプリとつなぐ機能は切る。絵は、Codex が自分で Mac に保存する。

使用量は、オーナーの ChatGPT のプランに入る。上限に届いたら、新しく頼むのをやめて知らせる。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections import deque
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from koten.media.screen_brief import OPEN
from koten.visuals.drawn import DrawnError
from koten.visuals.screens import ScreenSet, put_screen, spans

CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
SAMPLES = ("scene_bicycle.jpg", "scene_counter.jpg")  # docs/brand/img の下。描き方の見本
OFF = ("shell_tool", "unified_exec", "apps", "plugins", "computer_use", "browser_use")
AT_ONCE = 3
FIRST = 75.0  # 1 枚にかかる秒の見込み（試しでは 1 分足らず）。もっと長い絵があれば、それに合わせる
PATIENCE = 300.0  # 1 枚をあきらめるまでの秒
GRACE = 30.0  # 時間の上限を、いちばん長くてこれだけ過ぎる（Mac でのコマンドは 10 分で止まるため）
FULL = "使用量の上限に届いた"
TIME = "時間の上限に届いた"
TROUBLE = "続けて 2 回、絵を受け取れなかった"

OUTDATED = "まだ使わない"  # 前の台本の一覧に、Claude が付ける印
_BOX = re.compile(r"^## .+?\n\n```text\n(.*?)\n```$", re.M | re.S)
_SCREEN = re.compile(r"^【画面(\d+)】.*?(?=\n\n【画面\d+】|\Z)", re.M | re.S)
_IDEA = re.compile(r"^[ \t]*[-・*]?[ \t]*【?画面[ \t]*(\d+)】?[ \t]*[：:][ \t]*(.+?)[ \t]*$", re.M)
_KEPT = re.compile(r"^- 画面(\d+)：(.+)(?:\n  - 語り：(.+))?$", re.M)
_TALK = re.compile(r"^session id: ([0-9a-f-]{36})$", re.M)
_LIMIT = re.compile(
    r"usage limit|rate limit|generation limit|quota|too many requests|\b429\b|上限に(?:達|届)", re.I
)

# 「枠1」の、手で貼るときの進め方（「次」と送って 1 枚ずつ）。まとめて頼むときは別の文に替える
_BY_HAND = re.compile(
    r"^このあと、画面ごとの要素を番号の順に送るので、.*\n絵を作る前に、画面の番号と、.*$", re.M
)
_ONE = (
    "作るのは、いちばん下に書いた【画面{n}】の絵1枚だけです。絵を作る機能を使ってください。"
    "作ったあとの加工や描き直しはしないでください。ファイルやコマンドは使わないでください。\n"
    "終わりに「画面{n}のたとえ」があるときは、そのたとえで描いてください（細かい所は、あなたが"
    "決めてよい）。「画面{n}の注文」があるときは、守ってください。\n"
    "絵を作ったら、どんな絵にしたかを、会話の文で1行だけ書いてください（絵の中には書かないで"
    "ください）。"
)
_IDEAS = (
    "今回は、絵を作りません。ファイルやコマンドも使わないでください。下に書いた画面の絵は、"
    "このあと1枚ずつ、別々の会話で頼みます。その前に、どんなたとえの絵にするかを決めてください。\n"
    "決めるのは、画面{numbers} です。1つの画面に1行ずつ、「画面{first}：描く物と、そのようす」の"
    "形で、60字くらいで書いてください。ほかの文は書かないでください。\n"
    "どの2枚をくらべても、使う物と構図が重ならないようにしてください。「場面」が書いてある画面とも"
    "重ならないようにしてください。となり合う画面では、見せ方（大きな物を一つだけ・手元だけ・遠くから"
    "など）も変えてください。"
)


class AskError(RuntimeError):
    pass


# --- 一覧を読む・頼む文を作る -------------------------------------------------


def read_page(page: str) -> tuple[str, dict[int, str]]:
    """koten scenes brief の一覧から、はじめに貼る文と、画面の番号ごとの要素。"""
    boxes = _BOX.findall(page)
    blocks = {int(m[1]): m[0] for box in boxes[1:] for m in _SCREEN.finditer(box)}
    if not blocks:
        raise AskError("画面の一覧を読めません（uv run koten scenes brief で書き直す）")
    return boxes[0], blocks


def open_numbers(blocks: Mapping[int, str]) -> list[int]:
    """場面を ChatGPT に任せる画面の番号。"""
    return [n for n, x in blocks.items() if f"\n場面：{OPEN}\n" in x]


def read_ideas(text: str, wanted: Collection[int]) -> dict[int, str]:
    """「画面3：…」の行を読む。一覧に無い番号と、ほかの文は読まない。"""
    found = {int(n): idea for n, idea in _IDEA.findall(text.replace("**", ""))}
    return {n: found[n] for n in wanted if n in found}


def _steps(head: str, steps: str) -> str:
    out, n = _BY_HAND.subn(lambda _: steps, head)
    if n != 1:
        raise AskError("「枠1」の、進め方の 2 行が変わっていて、直接頼む文を作れません")
    return out


def _used(title: str, ideas: Mapping[int, str]) -> list[str]:
    """ほかの画面のたとえ。同じたとえの絵を、くり返さないため。"""
    lines = [f"・画面{n}：{x}" for n, x in ideas.items()]
    return ["\n".join([f"【{title}】ここにある物と構図は、使わない", *lines])] if lines else []


def ideas_prompt(
    head: str, blocks: Mapping[int, str], numbers: Sequence[int], ideas: Mapping[int, str]
) -> str:
    """numbers の画面のたとえを、全部の画面を読んで決めてもらう文。ideas は、もうある案。"""
    steps = _IDEAS.format(numbers=spans(numbers), first=numbers[0])
    known = _used("もう決まっているたとえ", ideas)
    return "\n\n".join([_steps(head, steps), *known, *blocks.values()]) + "\n"


def one_prompt(head: str, blocks: Mapping[int, str], n: int, ideas: Mapping[int, str]) -> str:
    """画面 n の絵を 1 枚だけ頼む文。ほかの画面のたとえは、使わないように渡す。"""
    others = _used("ほかの画面で使うたとえ", {k: x for k, x in ideas.items() if k != n})
    block = blocks[n]
    if n in ideas:
        name = "たとえ" if f"\n場面：{OPEN}\n" in block else "注文"
        block += f"\n画面{n}の{name}：{ideas[n]}"
    return "\n\n".join([_steps(head, _ONE.format(n=n)), *others, block]) + "\n"


def ideas_markdown(title: str, ideas: Mapping[int, str], found: ScreenSet, *, day: str) -> str:
    """案を、語りと並べて書く（読んで直すため。一覧を書き直したときは、語りで結び直す）。"""
    talk = {p.n: p.text for p in found.pictures}
    lines = [
        f"# 画面の絵の案：{title}",
        "",
        f"- 「場面：おまかせ」の画面のたとえ。ChatGPT が決めた（書いた日：{day}）。",
        "- 絵は 1 枚ずつ別の会話で頼むので、同じたとえが重ならないように、先に全部を決めておく。"
        "絵を頼むときは、ほかの画面の案も「使わないたとえ」として渡す。",
        "- 直したい案は、行を書き替える。場面が書いてある画面に注文を足すときは、"
        "「- 画面5：…」の形の行を足す。",
        "",
    ]
    for n in sorted(ideas):
        lines += [f"- 画面{n}：{ideas[n]}", f"  - 語り：{talk[n]}"]
    return "\n".join([*lines, ""])


def kept_ideas(text: str, found: ScreenSet) -> dict[int, str]:
    """ideas_markdown の案。番号ではなく語りで結び、語りが変わった画面の案は使わない。"""
    at = {p.text: p.n for p in found.pictures}
    got = {at.get(talk, 0) if talk else int(n): idea for n, idea, talk in _KEPT.findall(text)}
    return {p.n: got[p.n] for p in found.pictures if p.n in got}


# --- Codex を呼ぶ -------------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    text: str = ""
    picture: Path | None = None
    problem: str = ""
    full: bool = False  # 使用量の上限に届いた


def _environment() -> dict[str, str]:
    """Codex に渡す環境変数。ほかの用の鍵と連絡先は渡さない。

    OpenAI の鍵があると、プランの使用量ではなく、料金のかかる API に切り替わるおそれもある。"""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("KOTEN_") and not k.endswith("_API_KEY")
    }


@dataclass(frozen=True)
class Codex:
    command: Path
    home: Path  # サインインと、できた絵（generated_images）がある所。中身は読まない（絵だけを見る）
    work: Path  # 頼む文・答え・記録を置く所

    def ask(
        self,
        place: Path,
        text: str,
        images: Sequence[Path] = (),
        *,
        effort: str = "",
        timeout: float = PATIENCE,
    ) -> Answer:
        """新しい会話で 1 回だけ頼む。place は、頼む文・答え・記録の名前の始め（E…/03 など）。"""
        place.parent.mkdir(parents=True, exist_ok=True)
        empty = self.work / "empty"
        empty.mkdir(parents=True, exist_ok=True)
        asked, answer, log = (
            place.with_name(place.name + end) for end in ("-ask.txt", "-answer.md", "-log.txt")
        )
        asked.write_text(text, "utf-8")
        answer.unlink(missing_ok=True)
        args = [str(self.command), "exec", "--ignore-user-config", "--skip-git-repo-check"]
        args += ["--sandbox", "read-only", "--web-search", "disabled"]
        args += ["--no-subagents", "--no-read-memories"]
        args += [x for name in OFF for x in ("--disable", name)]
        args += ["--effort", effort] if effort else []
        args += [x for image in images for x in ("-i", str(image))]
        args += ["-C", str(empty), "-o", str(answer)]
        with log.open("wb") as err:
            try:
                code = subprocess.run(
                    args,
                    input=text.encode(),
                    stdout=subprocess.DEVNULL,
                    stderr=err,
                    timeout=timeout,
                    env=_environment(),
                    check=False,
                ).returncode
            except subprocess.TimeoutExpired:
                return Answer(problem=f"{timeout:.0f} 秒待っても答えが無い")
        said = answer.read_text("utf-8").strip() if answer.is_file() else ""
        written = log.read_text("utf-8", "replace")
        if code:
            last = [x.strip() for x in written.splitlines() if x.strip()][-3:]
            problem = " ".join(last)[-400:]
            return Answer(said, problem=problem, full=bool(_LIMIT.search(problem)))
        return Answer(said, self._picture(written))

    def _picture(self, log: str) -> Path | None:
        """記録に書いてある会話の番号の絵。描き直していれば、いちばん新しいもの。"""
        talk = _TALK.search(log)
        found = list((self.home / "generated_images" / talk[1]).glob("*.png")) if talk else []
        return max(found, key=lambda p: p.stat().st_mtime) if found else None


# --- まとめて頼む -------------------------------------------------------------


@dataclass
class Asked:
    done: list[int] = field(default_factory=list)
    failed: dict[int, str] = field(default_factory=dict)
    left: list[int] = field(default_factory=list)  # まだ頼んでいない画面
    stopped: str = ""  # 途中で止めたわけ


def ask_ideas(
    found: ScreenSet, page: str, ideas: Mapping[int, str], codex: Codex, *, samples: Sequence[Path]
) -> tuple[dict[int, str], Answer]:
    """まだ案の無い「おまかせ」の画面のたとえを決めてもらう。足りない画面は、もう一度だけ聞く。

    返すのは、いまある案も入れた全部の案と、終わりの答え。"""
    head, blocks = read_page(page)
    _same_list(found, page, blocks)
    out, answer = dict(ideas), Answer()
    for n in (1, 2):
        missing = missing_ideas(blocks, out)
        if not missing:
            break
        place = codex.work / found.episode_id / f"ideas-{n}"
        text = ideas_prompt(head, blocks, missing, out)
        answer = codex.ask(place, text, samples, effort="high", timeout=PATIENCE - GRACE)
        if answer.problem:
            break
        out |= read_ideas(answer.text, missing)
    return out, answer


def missing_ideas(blocks: Mapping[int, str], ideas: Mapping[int, str]) -> list[int]:
    """たとえがまだ決まっていない、「おまかせ」の画面の番号。"""
    return [n for n in open_numbers(blocks) if n not in ideas]


def _same_list(found: ScreenSet, page: str, blocks: Mapping[int, str]) -> None:
    """ChatGPT に渡す一覧と、絵を受け取る一覧が、同じ台本のものかを確かめる。"""
    if OUTDATED in page[: page.index("## ")]:
        raise AskError(
            f"画面の一覧に「{OUTDATED}」とあります（uv run koten scenes brief --force で書き直す）"
        )
    off = [p.n for p in found.pictures if not blocks.get(p.n, "").endswith(f"語り：{p.text}")]
    off += [n for n in blocks if n > len(found.pictures)]
    if off:
        raise AskError(
            f"画面の一覧と、絵を受け取る一覧（index.json）の語りが違います：画面{spans(off)}"
            "（uv run koten scenes brief で書き直す）"
        )


def ask_screens(
    found: ScreenSet,
    page: str,
    ideas: Mapping[int, str],
    codex: Codex,
    *,
    samples: Sequence[Path],
    numbers: Sequence[int] = (),
    at_once: int = AT_ONCE,
    seconds: float = 540.0,
    log: Callable[[str], None] = print,
    clock: Callable[[], float] = time.monotonic,
) -> Asked:
    """まだ絵の無い画面（numbers があれば、その画面）の絵を頼み、できた絵をそろえて置く。

    使用量の上限に届いたとき、続けて 2 回受け取れなかったとき、次の 1 枚が seconds に間に合わない
    ときは、新しく頼まない。頼んである絵は、待って受け取る。"""
    head, blocks = read_page(page)
    _same_list(found, page, blocks)
    if off := [n for n in numbers if n not in blocks]:
        raise AskError(f"画面{spans(off)} はありません（1〜{len(found.pictures)}）")
    todo = list(dict.fromkeys(numbers)) or [p.n for p in found.pictures if found.issues(p)]
    out = Asked()
    if not todo:
        log("どの画面にも、受け取った絵があります")
        return out
    place = codex.work / found.episode_id
    waiting, running = deque(todo), {}
    start, longest, misses = clock(), FIRST, 0

    def begin(pool: ThreadPoolExecutor) -> None:
        now = clock()
        if now - start + longest * 1.3 > seconds:
            out.stopped = TIME
            return
        n = waiting.popleft()
        text = one_prompt(head, blocks, n, ideas)
        left = min(PATIENCE, seconds + GRACE - (now - start))
        job: Future[Answer] = pool.submit(
            codex.ask, place / f"{n:02d}", text, samples, timeout=left
        )
        running[job] = (n, now)

    with ThreadPoolExecutor(max(1, at_once)) as pool:
        while True:
            while waiting and not out.stopped and len(running) < max(1, at_once):
                begin(pool)
            if not running:
                break
            for job in wait(running, return_when=FIRST_COMPLETED).done:
                n, began = running.pop(job)
                longest = max(longest, clock() - began)
                answer = job.result()
                if problem := _take(found, n, answer, place, log):
                    log(f"画面{n}：受け取れなかった（{problem}）")
                    if answer.full or _LIMIT.search(answer.text):
                        out.stopped = FULL
                        out.left.append(n)
                        continue
                    out.failed[n] = problem
                    misses += 1
                    if misses >= 2 and out.stopped != FULL:
                        out.stopped = TROUBLE
                else:
                    out.done.append(n)
                    misses = 0
    out.left = sorted([*out.left, *waiting])
    out.done.sort()
    return out


def _take(found: ScreenSet, n: int, answer: Answer, place: Path, log: Callable[[str], None]) -> str:
    """届いた絵を、画面 n に置く。置けなかったら、そのわけ。"""
    if answer.problem:
        return answer.problem
    if answer.picture is None:
        return f"絵が無い。答え：{answer.text[:200] or '（空）'}"
    kept = place / f"{n:02d}.png"
    shutil.copyfile(answer.picture, kept)
    try:
        _, notes = put_screen(found, n, kept)
    except DrawnError as e:
        return str(e)
    first = answer.text.splitlines()[0] if answer.text else ""
    log("　".join([f"画面{n}：{first}", *(f"注意：{x}" for x in notes)]))
    return ""
