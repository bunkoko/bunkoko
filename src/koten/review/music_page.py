"""音楽の聞き比べのページ（koten music try。docs/music.md）。

オーナーが Mac のブラウザで開き、同じ語りを、音楽なしと、曲ごと・大きさごとに聞き比べる。選んだ
結果は、ターミナルに貼る 1 行（koten music choose）になる。

- 音は、動画と同じ重ね方（koten.render.music）で作った wav。語りと音楽を足してあり、ページは音を
  入れ替えて、語りの同じ所から続けるだけ
- ページは HDD のファイルをじかに開いたもの（file://）。fetch・Web Audio は使えないので、ふつうの
  <audio> 1 つで流す
- 場面は 2 つ：動画の始めと、引用の言葉を読む所（音楽が消えて戻る。曲のいちばん大きい所を、言葉の
  すぐ前に置く）。終わり方の見本は、質問と一緒に別に置く
"""

from __future__ import annotations

import html
import json
import shlex
import shutil
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import numpy as np

from koten.media.model import VoiceManifest
from koten.music import LEVELS, MUSIC_FILE, NORMAL, Song, songs_mark
from koten.render.music import (
    FADE_END,
    QUIET_FADE,
    RATE,
    BedMaker,
    Play,
    Tune,
    quiet_spans,
    save_wav,
)

OPENING = 60.0  # 「動画の始め」：この時刻に読んでいる段落の終わりまで（秒）
AROUND = 12.0  # 「引用の言葉を読む所」：言葉の前と後ろに、少なくともこれだけ（秒）
ENDING = 15.0  # 「動画の終わり」：最後の言葉が終わる前に、少なくともこれだけ（秒）
REST = 5.0  # 「動画の終わり」の見本で、最後の言葉のあとに残す余韻（秒）
TAIL = 0.5  # 段落の終わりのあとに残す間（秒）
CUT = 0.3  # 動画の途中を切り出した場面で、曲を出す・消す長さ（秒。ぷつっと鳴らさない）


@dataclass(frozen=True)
class Scene:
    """聞き比べる場面。時刻は動画の頭からの秒。"""

    key: str  # 音のファイルの名前に使う
    label: str  # ページに出す名前
    start: float
    end: float
    quiet: tuple[float, float] | None = None  # この場面で聞く、音楽が消えるあいだ
    silent: tuple[tuple[float, float], ...] = ()  # 場面の中の、音楽が消えるあいだの全部


def scenes(manifest: VoiceManifest) -> list[Scene]:
    """聞き比べる場面：動画の始めと、引用の言葉を読む所（あれば、いちばん短いもの）。"""
    spans = _paragraphs(manifest)
    total = manifest.total_sec
    end = next((b for _, b in spans if b >= OPENING), spans[-1][1])
    out = [Scene("start", "動画の始め", 0.0, min(end + TAIL, total))]
    found = []
    for a, b in quiet_spans(manifest, ("quote",)):
        before = [x for x, _ in spans if x <= a - AROUND]
        after = [y for _, y in spans if y >= b + AROUND]
        if before and after:
            until = min(min(after) + TAIL, total)
            found.append(Scene("quote", "引用した言葉を読む所", max(before), until, (a, b)))
    if found:
        out.append(min(found, key=lambda x: x.end - x.start))
    hush = quiet_spans(manifest)
    inside = [tuple((a, b) for a, b in hush if a < s.end and b > s.start) for s in out]
    return [replace(s, silent=x) for s, x in zip(out, inside, strict=True)]


def _paragraphs(manifest: VoiceManifest) -> list[tuple[float, float]]:
    return [(c.offset + x.start, c.offset + x.end) for c in manifest.chapters for x in c.segments]


def sound_name(scene: str, n: int = 0, level: str = "") -> str:
    """音のファイルの名前。n が 0 なら音楽なし。"""
    return f"{scene}-{n}-{LEVELS.index(level)}.wav" if n else f"{scene}-0.wav"


def write_sounds(
    maker: BedMaker,
    tunes: Sequence[Tune],
    under_db: Mapping[str, float],
    out: Path,
    log: Callable[[str], None] = print,
) -> list[Scene]:
    """聞き比べの音を out に書き、場面を返す。under_db は、大きさ → 語りより何 dB 小さくするか。"""
    found = scenes(maker.manifest)
    voices = {s.key: maker.voice_piece(s.start, s.end) for s in found}
    for s in found:
        save_wav(out / sound_name(s.key), [voices[s.key]])
    for i, tune in enumerate(tunes, start=1):
        log(f"聞き比べの音を作っています：{tune.n} 番「{tune.title}」（{i} / {len(tunes)}）")
        for s in found:
            plays = _around_quiet(maker, tune, s) if s.quiet else None
            for level in LEVELS:
                one = replace(tune, under_db=under_db[level], level=level)
                bed = np.concatenate(list(maker.bed([one], start=s.start, end=s.end, plays=plays)))
                down = np.linspace(1, 0, round(CUT * RATE))[:, None]
                bed[-len(down) :] = bed[-len(down) :] * down
                mixed = _add(voices[s.key], bed)
                save_wav(out / sound_name(s.key, tune.n, level), [mixed])
    _write_endings(maker, replace(tunes[0], under_db=under_db[NORMAL], level=NORMAL), out)
    return found


def _around_quiet(maker: BedMaker, tune: Tune, scene: Scene) -> list[Play]:
    """引用の言葉の前は、曲のいちばん大きい 3 秒が真ん中に来るように流す（語りがいちばん
    聞き取りにくい所を聞いてもらう）。言葉のあとは、曲の頭から。"""
    assert scene.quiet
    a, b = scene.quiet
    song, before = maker.opened(tune), a - scene.start
    skip = song.size.loudest_end - 1.5 - (before - QUIET_FADE) / 2
    skip = min(max(0.0, skip), max(0.0, song.seconds - before))
    return [Play(0, scene.start, a, CUT, 0.0, skip), Play(0, b, scene.end, 0.0, 0.0)]


def _write_endings(maker: BedMaker, tune: Tune, out: Path) -> None:
    """動画の終わりの 2 通り：今のまま（最後の言葉のあと、章の間だけで終わる）と、余韻を残す。"""
    m = maker.manifest
    spans, total = _paragraphs(m), m.total_sec
    last = spans[-1][1]
    start = max((x for x, _ in spans if x <= last - ENDING), default=0.0)
    voice = maker.voice_piece(start, total)
    for name, end in (("end-now", total), ("end-rest", max(total, last + REST))):
        skip = max(0.0, min(30.0, maker.opened(tune).seconds - (end - start)))
        plays = [Play(0, start, end, CUT, FADE_END, skip)]
        bed = np.concatenate(list(maker.bed([tune], start=start, end=end, plays=plays)))
        save_wav(out / f"{name}.wav", [_add(voice, bed)])


def _add(voice: np.ndarray, bed: np.ndarray) -> np.ndarray:
    """語りと音楽を足す。語りのあとに音楽だけが続いてもよい。"""
    out = bed.astype(np.int32)
    n = min(len(voice), len(out))
    out[:n] += voice[:n]
    return np.clip(out, -32768, 32767).astype("<i2")


# --- ページ --------------------------------------------------------------------


def command_parts(repo: Path, songs: Iterable[Song], voice: float) -> tuple[str, str]:
    """ターミナルに貼る 1 行の、始めと終わり（あいだに、選んだ曲の番号が入る）。

    選んだ結果を一覧に書き、一覧だけを GitHub に入れる。もう一度貼っても困らない。語りの大きさ
    （LUFS）は、commit の言葉で Claude に伝える（音は GitHub に入らないため）。"""
    where, name = shlex.quote(str(repo)), f"config/{MUSIC_FILE}"
    message = f"音楽の曲を選んだ・語りの大きさ{voice:.1f}LUFS"
    return (
        f"cd {where} && uv run koten music choose --page {songs_mark(songs)}",
        f" && git add {name}"
        f" && {{ git diff --cached --quiet -- {name} || git commit -qm {message} -- {name}; }}"
        " && git pull -q --no-rebase --no-edit && git push -q && echo 終わりました",
    )


def page(
    songs: Sequence[Song],
    found: Sequence[Scene],
    *,
    repo: Path,
    voice: float,
    per_episode: int,
    made_at: datetime,
    voiced_at: datetime,
    lost: Collection[int] = (),
    hidden: Sequence[int] = (),
) -> str:
    """songs はページに出す曲。lost はファイルが無くて聞けない曲の番号（選び直しはできる）、
    hidden は「使わない」と決めてあってページに出さない曲の番号。"""
    before, after = command_parts(repo, songs, voice)
    chosen = [s for s in songs if s.usable]
    level = next((s.level for s in chosen if s.level), NORMAL)
    data = {
        "songs": [{"n": s.n, "name": f"{s.n} 番「{s.title}」"} for s in songs],
        "levels": list(LEVELS),
        "each": per_episode,
        "before": before,
        "after": after,
    }
    rows = "\n".join(_row(s, s.n not in lost) for s in songs)
    return _PAGE.format(
        style=_STYLE,
        script=_SCRIPT,
        data=json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"),
        made=f"{made_at:%Y年%-m月%-d日 %-H:%M}",
        voiced=f"{voiced_at:%Y年%-m月%-d日}",
        scenes=_radios("scene", [(s.key, f"{s.label}（{_length(s)}）") for s in found], "start"),
        levels=_radios("level", [(x, x) for x in LEVELS], level),
        rows=rows,
        quote_note=_quote_note(found),
        hidden_note=(
            f"<p>「使わない」と決めた曲（{'・'.join(f'{n} 番' for n in hidden)}）は、出して"
            "いません。聞き直したいときは、Claude に伝えてください。</p>"
            if hidden
            else ""
        ),
        rest=round(REST),
    )


def _quote_note(found: Sequence[Scene]) -> str:
    """引用した言葉のあいだは、音楽が消えること。動画がその言葉から始まるなら、流れ始める時刻も
    （どの曲を押しても、初めは語りだけが聞こえるため）。"""
    if not any(s.silent for s in found):
        return ""
    text = "昔の人や有名な人の言葉を読むあいだは、音楽が消えます。"
    first = found[0]
    if first.silent and first.silent[0][0] <= first.start:
        text += (
            f"「{first.label}」では、言葉を読み終わる {first.silent[0][1] - first.start:.0f} 秒"
            "ごろから、音楽が流れ始めます。"
        )
    return f"<p>{text}</p>"


def _length(s: Scene) -> str:
    return f"{round(s.end - s.start)} 秒"


def _radios(name: str, items: Sequence[tuple[str, str]], on: str) -> str:
    return "".join(
        f'<label><input type="radio" name="{name}" value="{html.escape(value)}"'
        f"{' checked' if value == on else ''}> {html.escape(label)}</label>"
        for value, label in items
    )


def _row(s: Song, heard: bool) -> str:
    title, artist = html.escape(s.title), html.escape(s.artist)
    time = f"{s.seconds // 60} 分 {s.seconds % 60:02d} 秒"
    by = f"{artist}・{time}" if artist else time
    button = f'<button type="button" class="play" data-n="{s.n}">聞く</button>'
    if not heard:
        button = '<span class="lost">聞けない</span>'
        by = "ファイルが HDD に無いか、中身が替わっている。動画で使いたいときは、Claude に伝える"
    return (
        f'<li>{button}<span class="name">{s.n} 番「{title}」<small>{by}</small></span>'
        f'<label class="use"><input type="checkbox" data-use="{s.n}"'
        f"{' checked' if s.usable else ''}> 動画で使う</label></li>"
    )


def replace_folder(new: Path, out: Path) -> None:
    """作り終えたページのフォルダ new を、out に置き換える（途中で止まったページを残さない）。"""
    if out.exists():
        shutil.rmtree(out)
    new.rename(out)


_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 860px; padding: 24px 20px 48px; background: #1c2024;
  color: #eee7d8; font: 17px/1.75 "Hiragino Sans", "Hiragino Kaku Gothic ProN", "Noto Sans JP",
  sans-serif; }
h1 { font-size: 1.6em; margin: 0; }
h2 { font-size: 1.2em; margin: 2em 0 .4em; color: #86cff5; }
p { margin: .5em 0; }
small, .meta { color: #b9b3a6; font-size: .85em; }
fieldset { border: 0; margin: .6em 0; padding: 0; display: flex; flex-wrap: wrap;
  align-items: baseline; gap: 4px 20px; }
legend { float: left; font-weight: bold; margin-right: 6px; }
label { cursor: pointer; }
input { accent-color: #86cff5; width: 1.1em; height: 1.1em; vertical-align: -.15em; }
ul { list-style: none; margin: .8em 0; padding: 0; }
li { display: flex; align-items: center; gap: 14px; padding: 8px 12px; margin: 6px 0;
  background: #262b31; border: 2px solid transparent; border-radius: 10px; }
li.now { border-color: #86cff5; }
.lost { min-width: 6.2em; text-align: center; color: #b9b3a6; }
.name { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.name small { display: block; }
.use { white-space: nowrap; }
button { font: inherit; font-weight: bold; color: #1c2024; background: #eee7d8; border: 0;
  border-radius: 8px; padding: 6px 14px; min-width: 6.2em; cursor: pointer; }
li.now button { background: #86cff5; }
button:focus-visible, input:focus-visible { outline: 3px solid #f0c46a; outline-offset: 2px; }
audio { width: 100%; margin-top: 4px; }
#line { display: block; font: 14px/1.6 Menlo, Consolas, monospace; background: #111417;
  border: 1px solid #5a6068; border-radius: 8px; padding: 12px; overflow-wrap: anywhere;
  user-select: all; -webkit-user-select: all; }
[hidden] { display: none !important; }
"""

_SCRIPT = """
(() => {
  const D = JSON.parse(document.getElementById("data").textContent);
  const $ = (id) => document.getElementById(id);
  const picked = (name) => document.querySelector(`input[name="${name}"]:checked`);
  const audio = $("audio");
  const rows = [...document.querySelectorAll("li")].filter((x) => x.querySelector(".play"));
  const uses = [...document.querySelectorAll("[data-use]")];
  let now = "";      // 流している行（"0" は音楽なし、"end-now" は終わり方の見本）
  let waiting = 0;   // 入れ替えた音の、続きから流す所（秒）。頭からなら 0

  const isEnding = (n) => n.startsWith("end");
  const file = (n) => {
    if (isEnding(n)) return `${n}.wav`;
    const scene = picked("scene").value;
    return n === "0" ? `${scene}-0.wav`
      : `${scene}-${n}-${D.levels.indexOf(picked("level").value)}.wav`;
  };
  const name = (n) => {
    if (n === "end-now") return "動画の終わり・今のまま";
    if (n === "end-rest") return "動画の終わり・余韻を足す";
    const scene = picked("scene").parentElement.textContent.trim();
    if (n === "0") return `音楽なし・${scene}`;
    return `${D.songs.find((x) => String(x.n) === n).name}・${picked("level").value}・${scene}`;
  };

  // 音を入れ替える。at 秒から続ける。go なら流す
  function swap(n, at, go) {
    now = n;
    waiting = at;
    audio.src = file(n);
    if (go) audio.play().catch(() => {});
    mark();
  }
  const at = () => (audio.ended ? 0 : waiting || audio.currentTime);
  audio.addEventListener("loadedmetadata", () => {
    if (waiting) audio.currentTime = waiting;
    waiting = 0;
  });

  function mark() {
    for (const row of rows) {
      const button = row.querySelector(".play");
      const on = button.dataset.n === now;
      row.classList.toggle("now", on);
      button.textContent = on && !audio.paused ? "止める" : "聞く";
    }
    $("now").textContent = now ? `流す音：${name(now)}` : "";
  }
  for (const type of ["play", "pause", "ended"]) audio.addEventListener(type, mark);
  audio.addEventListener("playing", () => { $("trouble").hidden = true; });
  audio.addEventListener("error", () => { $("trouble").hidden = !audio.getAttribute("src"); });

  for (const row of rows) {
    const button = row.querySelector(".play");
    button.addEventListener("click", () => {
      const n = button.dataset.n;
      if (n === now && !audio.paused) audio.pause();
      else if (n === now && !audio.error) audio.play().catch(() => {});
      else swap(n, now && isEnding(n) === isEnding(now) ? at() : 0, true);
    });
  }
  // 場面を替えたら頭から、大きさを替えたら同じ所から。流しているときだけ、続けて流す
  for (const x of document.querySelectorAll('input[name="scene"]'))
    x.addEventListener("change", () => {
      if (now && !isEnding(now)) swap(now, 0, !audio.paused);
    });
  for (const x of document.querySelectorAll('input[name="level"]'))
    x.addEventListener("change", () => {
      if (now && now !== "0" && !isEnding(now)) swap(now, at(), !audio.paused);
      write();
    });

  function write() {
    const on = uses.filter((x) => x.checked).map((x) => x.dataset.use);
    const off = uses.filter((x) => !x.checked).map((x) => x.dataset.use);
    const none = $("none").checked;
    $("ready").hidden = !(none || on.length);
    $("not-ready").hidden = none || on.length > 0;
    $("copied").hidden = true;
    const k = D.each;
    const some = `選んだ曲：${on.length} 曲。`;
    const more = `${2 * k} 曲以上を選ぶと、続けて出す動画で、ちがう曲が流れます。`;
    $("count").textContent = none ? "選んだ曲：なし。動画の音は、語りだけになります。"
      : !on.length ? some
      : on.length <= k ? `${some}どの動画でも、同じ曲が流れます。${more}`
      : on.length < 2 * k ? `${some}1 本の動画で流れるのは ${k} 曲です。${more}`
      : `${some}1 本の動画で流れるのは ${k} 曲です。続けて出す動画では、ちがう曲が流れます。`;
    const parts = on.map((n) => ` --use ${n}`).concat(off.map((n) => ` --drop ${n}`));
    if (on.length) parts.push(` --level ${picked("level").value}`);
    $("line").textContent = D.before + parts.join("") + D.after;
  }
  for (const x of uses)
    x.addEventListener("change", () => { if (x.checked) $("none").checked = false; write(); });
  $("none").addEventListener("change", () => {
    if ($("none").checked) for (const x of uses) x.checked = false;
    write();
  });

  $("copy").addEventListener("click", async () => {
    const range = document.createRange();
    range.selectNodeContents($("line"));
    const chosen = getSelection();
    chosen.removeAllRanges();
    chosen.addRange(range);
    let done = false;
    try { done = document.execCommand("copy"); } catch { /* 下の clipboard で写す */ }
    if (!done) {
      try { await navigator.clipboard.writeText($("line").textContent); done = true; } catch { }
    }
    $("copied").hidden = !done;
    $("by-hand").hidden = done;
  });
  write();
  mark();
})();
"""

# 文の途中で行を変えると、ページではすき間に見えるので、1 つの文は 1 行に書く
_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>音楽の聞き比べ</title>
<style>{style}</style>
</head>
<body>
<h1>音楽の聞き比べ</h1>
<p class="meta">ページを作った日時：{made}　語りの声：{voiced}に作った声</p>

<h2>ア　曲を聞いて、動画で使う曲にチェックを入れる</h2>
<p>いつも動画を見るときの音量で聞いてください。語りが聞き取りにくくなる曲は、選ばないでください。</p>
<p>ほかの曲の「聞く」を押すと、語りの続きから、押した曲に替わります。</p>
<fieldset><legend>場面：</legend>{scenes}</fieldset>
<fieldset><legend>音楽の大きさ：</legend>{levels}</fieldset>
<ul>
<li><button type="button" class="play" data-n="0">聞く</button>
<span class="name">音楽なし<small>語りだけ</small></span></li>
{rows}
</ul>
{hidden_note}
<audio id="audio" controls preload="auto"></audio>
<p id="now" aria-live="polite"></p>
<p id="trouble" hidden>音を開けません。外付けの HDD がつながっているかを確かめて、「聞く」をもう一度押してください。</p>
{quote_note}
<p>「音楽の大きさ」は、どの曲も同じです。最後に選んである大きさで、動画を作ります。</p>
<p><label><input type="checkbox" id="none"> どの曲も使わない（音楽なしで動画を作る）</label></p>
<p id="count" aria-live="polite"></p>

<h2>イ　動画の終わり方を聞く</h2>
<p>質問1：動画の最後に、{rest} 秒の余韻を足してよいですか？</p>
<ul>
<li><button type="button" class="play" data-n="end-now">聞く</button>
<span class="name">今のまま（いいえ）
<small>最後の言葉のあと、1 秒ほどで動画が終わる</small></span></li>
<li><button type="button" class="play" data-n="end-rest">聞く</button>
<span class="name">余韻を足す（はい）
<small>最後の言葉のあと、最後の画面を {rest} 秒残し、音楽が少しずつ消える</small></span></li>
</ul>
<p>余韻を足すと、2 本目の動画からは、足した {rest} 秒に、前の動画への案内（YouTube の「終了画面」）を出せます。</p>
<p>「余韻は、はい」か「余韻は、いいえ」と、Claude に伝えてください。</p>

<h2>ウ　選んだ曲を伝える</h2>
<p id="not-ready">曲にチェックを入れるか、「どの曲も使わない」にチェックを入れると、ターミナルに貼る 1 行が出ます。</p>
<div id="ready" hidden>
<p><button type="button" id="copy">コピー</button>
<span id="copied" hidden>コピーしました。ターミナルに貼って、Enter を押してください。</span>
<span id="by-hand" hidden>コピーできませんでした。枠の中の文字を選んで、⌘C でコピーしてください。</span></p>
<code id="line"></code>
<p>台本を作り直す 1 行など、ほかの 1 行がターミナルで動いているあいだは、終わるのを待ってから貼ってください。</p>
<p>「終わりました」と出たら、Claude に伝えてください。HDD は、ページを閉じてから取り外してください。</p>
</div>
<script type="application/json" id="data">{data}</script>
<script>{script}</script>
</body>
</html>
"""  # noqa: E501
