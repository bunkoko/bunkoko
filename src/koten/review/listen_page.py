"""語りの声を通しで聞くページ（koten listen。docs/why_flow.md）。

台本が決まってから画面の絵を頼むまでのあいだに、オーナーが Mac のブラウザで開き、台本を見ながら
声を聞く。引っかかった文にチェックを入れると、Claude の会話に貼る文ができる。

- ページは SSD のファイルをじかに開いたもの（file://）。外のものは読まず、選んだ文はページの外へ送らない
- スクリプトは、このページに書いた 1 つだけを、ハッシュで許す
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping, Sequence
from datetime import datetime
from html import escape
from typing import Any

from koten.script.s_listener import CAT_PREFIX


def page(
    title: str,
    lines: Sequence[Mapping[str, Any]],
    *,
    sound: str,
    seconds: float,
    key: str,
    made_at: datetime,
) -> str:
    """lines は koten.media.produce.transcript の並び。sound は、ページから見た音声の場所。
    key は、ブラウザに残すチェックの名前（台本か声が変わったら、別の名前にする）。"""
    minutes, rest = divmod(round(seconds), 60)
    digest = base64.b64encode(hashlib.sha256(_SCRIPT.encode("utf-8")).digest()).decode()
    return _PAGE.format(
        csp=escape(_CSP.format(digest), quote=True),
        style=_STYLE,
        script=_SCRIPT,
        title=escape(title),
        key=escape(key, quote=True),
        sound=escape(sound, quote=True),
        length=f"{minutes}分{rest:02d}秒",
        made=f"{made_at:%Y年%-m月%-d日 %-H:%M}",
        rows=_rows(lines),
    )


def _rows(lines: Sequence[Mapping[str, Any]]) -> str:
    out: list[str] = []
    for x in lines:
        at = float(x["t0"])
        if "chapter" in x:
            name = str(x["chapter"]).partition(" ")[2] or str(x["chapter"])  # 章の番号は出さない
            out += ["</ol>"] if out else []
            out.append(
                f'<h3 data-t0="{at:.3f}"><button type="button">{escape(name)}</button></h3>\n<ol>'
            )
            continue
        kind = x.get("kind")
        cls = kind if kind in ("quote", "listener") else ""
        text = (CAT_PREFIX if kind == "listener" else "") + str(x["text"])
        out.append(
            f'<li class="{cls}" data-t0="{at:.3f}"><label><input type="checkbox" class="pick" '
            f'aria-label="引っかかった文"></label><button type="button"><time>{_clock(at)}</time> '
            f"<span>{escape(text)}</span></button></li>"
        )
    return "\n".join([*out, "</ol>"] if out else [])


def _clock(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    return f"{m}:{s:02d}"


_CSP = (
    "default-src 'none'; media-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'; "
    "form-action 'none'; script-src 'sha256-{}'"
)

_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 860px; padding: 24px 20px 64px; background: #1c2024;
  color: #eee7d8; font: 17px/1.75 "Hiragino Sans", "Hiragino Kaku Gothic ProN", "Noto Sans JP",
  sans-serif; }
h1 { font-size: 1.6em; line-height: 1.5; margin: 0; }
h2 { font-size: 1.2em; margin: 2em 0 .4em; color: #86cff5; }
h3 { font-size: 1em; margin: 1.8em 0 .3em; }
p { margin: .5em 0; }
small, .meta { color: #b9b3a6; font-size: .85em; }
.how { margin: .6em 0; padding-left: 1.6em; list-style: katakana; }
.bar { position: sticky; top: 0; z-index: 2; background: #1c2024; padding: 10px 0;
  margin-top: 1.4em; border-bottom: 1px solid #5a6068; }
audio { width: 100%; display: block; }
.tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 20px; margin-top: 8px; }
.tools button, #copy { font: inherit; font-weight: bold; color: #1c2024; background: #86cff5;
  border: 0; border-radius: 8px; padding: 8px 18px; min-height: 44px; cursor: pointer; }
input { accent-color: #86cff5; width: 1.15em; height: 1.15em; vertical-align: -.2em; }
main ol { list-style: none; margin: 0; padding: 0; }
main li { display: grid; grid-template-columns: 44px minmax(0, 1fr); border-radius: 8px; }
main li label { display: flex; align-items: flex-start; justify-content: center; padding-top: 9px;
  cursor: pointer; }
li button, h3 button { font: inherit; text-align: left; color: inherit; background: none; border: 0;
  padding: 6px 10px 6px 0; cursor: pointer; }
h3 button { font-weight: bold; color: #f0c46a; padding-left: 10px; }
time { color: #b9b3a6; font-size: .8em; margin-right: 4px; font-variant-numeric: tabular-nums; }
li.now { background: #2e3944; }
li.picked { box-shadow: inset 4px 0 #f0c46a; }
li.listener span { color: #86cff5; }
li.quote span { font-family: "Hiragino Mincho ProN", "Yu Mincho", "Noto Serif JP", serif; }
textarea { width: 100%; min-height: 5em; font: inherit; color: inherit; background: #262b31;
  border: 1px solid #5a6068; border-radius: 8px; padding: 10px 12px; }
#told { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; background: #111417;
  border: 1px solid #5a6068; border-radius: 8px; padding: 12px 14px; }
button:focus-visible, input:focus-visible, textarea:focus-visible { outline: 3px solid #f0c46a;
  outline-offset: 2px; }
"""

_SCRIPT = """
(() => {
  const $ = (id) => document.getElementById(id);
  const voice = $("voice"), rows = [...document.querySelectorAll("li[data-t0]")];
  const at = rows.map((x) => parseFloat(x.dataset.t0)), key = document.body.dataset.key;
  const box = (x) => x.querySelector(".pick");
  let now = -1;
  const save = () => {
    const picked = rows.flatMap((x, i) => (box(x).checked ? [i] : []));
    try { localStorage.setItem(key, JSON.stringify({ picked, memo: $("memo").value })); } catch { }
  };
  const write = () => {
    const lines = rows.filter((x) => box(x).checked).map((x) =>
      `・${x.querySelector("time").textContent}　${x.querySelector("span").textContent}`);
    rows.forEach((x) => x.classList.toggle("picked", box(x).checked));
    const memo = $("memo").value.trim();
    $("told").textContent = [
      `「${document.body.dataset.title}」の声を聞きました。`,
      lines.length ? `引っかかった文は ${lines.length} つです。` : "引っかかった文はありません。",
      ...lines,
      ...(memo ? [`ほかに気づいたこと：${memo}`] : []),
    ].join("\\n");
    $("copied").textContent = "";
  };
  const play = (x) => { voice.currentTime = parseFloat(x.dataset.t0); voice.play(); };
  voice.addEventListener("timeupdate", () => {
    let i = at.length - 1;
    while (i >= 0 && at[i] > voice.currentTime + 0.05) i--;
    if (i === now) return;
    if (now >= 0) rows[now].classList.remove("now");
    now = i;
    if (i < 0) return;
    rows[i].classList.add("now");
    if ($("follow").checked) rows[i].scrollIntoView({ block: "center", behavior: "smooth" });
  });
  rows.forEach((x) => {
    x.querySelector("button").addEventListener("click", () => play(x));
    box(x).addEventListener("change", () => { write(); save(); });
  });
  document.querySelectorAll("h3[data-t0]").forEach((x) =>
    x.addEventListener("click", () => play(x)));
  $("here").addEventListener("click", () => {
    if (now < 0) return;
    box(rows[now]).checked = true;
    write();
    save();
  });
  $("memo").addEventListener("input", () => { write(); save(); });
  $("copy").addEventListener("click", async () => {
    const range = document.createRange(), chosen = getSelection();
    range.selectNodeContents($("told"));
    chosen.removeAllRanges();
    chosen.addRange(range);
    let done = false;
    try { done = document.execCommand("copy"); } catch { }
    if (!done) {
      try { await navigator.clipboard.writeText($("told").textContent); done = true; } catch { }
    }
    $("copied").textContent = done
      ? "コピーしました。Claude の会話に貼ってください。"
      : "コピーできませんでした。青く選ばれた文を、手でコピーしてください。";
  });
  try {
    const old = JSON.parse(localStorage.getItem(key) || "{}");
    (old.picked || []).forEach((i) => { if (rows[i]) box(rows[i]).checked = true; });
    $("memo").value = old.memo || "";
  } catch { }
  write();
})();
"""

# 文の途中で行を変えると、ページではすき間に見えるので、1 つの文は 1 行に書く
_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>声で聞く：{title}</title>
<style>{style}</style>
</head>
<body data-key="{key}" data-title="{title}">
<header>
<h1>「{title}」を声で聞く</h1>
<p>動画の語りの声だけを、通しで聞くページです（{length}）。絵、数字の画面、音楽は、まだ入っていません。</p>
<ol class="how">
<li>再生を押して、終わりまで聞いてください。</li>
<li>分かりにくい文、読み方のちがう文、間の悪い所があれば「いま聞いた文にチェック」を押してください。文の左の四角を押しても、チェックが入ります。</li>
<li>聞き終わったら、ページの終わりの「Claude に貼る文」をコピーして、Claude の会話に貼ってください。</li>
</ol>
<p class="meta">文を押すと、押した文から聞けます。声は {made} に作りました。</p>
</header>
<div class="bar">
<audio id="voice" controls preload="metadata" src="{sound}"></audio>
<div class="tools"><button type="button" id="here">いま聞いた文にチェック</button><label><input type="checkbox" id="follow" checked> 読んでいる文に合わせて動かす</label></div>
</div>
<main>
<h2>台本</h2>
{rows}
<h2>Claude に貼る文</h2>
<p><label for="memo">ほかに気づいたこと（書かなくてもかまいません）</label></p>
<textarea id="memo"></textarea>
<pre id="told"></pre>
<p><button type="button" id="copy">コピー</button> <output id="copied" role="status"></output></p>
</main>
<script>{script}</script>
</body>
</html>
"""  # noqa: E501
