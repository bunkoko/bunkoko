"""カードとサムネイルの画像（docs/m6_design.md・SPEC §8.10・§8.11）。

リポジトリの templates/ の HTML に中身を差し込み、Playwright の Chromium で撮る。

- 差し込みは string.Template（$name）。値はすべて html.escape する（一節・出典は本文のまま）
- 外のフォント・画像・スクリプトは読まない。文字は手元のフォントを font-family で並べ、写真は
  data: で渡す。念のため、ページからの通信はすべて止める
- 長い一節は、文字を段階的に小さくして枠（#fit）に収める。いちばん小さくしても収まらなければ、
  切らずにそのまま撮って、警告を出す
- 比べる2点の折れ線（line_chart）は、点の数から座標の文字をコードが作り、テンプレートの SVG に
  差し込む（line_chart_values。数の文字は DB のまま）
- いくつかの統計を 1 枚にまとめるグラフ（graph_card）は、SVG をコードが作る（koten.visuals.graphs）
- サムネイルは、ChatGPT の絵（koten.visuals.drawn がそろえた PNG）を全面に敷き、左の空いた所に
  確かめた文字を重ねる。絵がまだ無い回は、templates/thumb/ の場面の絵を使う
- 系列の数のカード（chart の系列の1点・line_chart）は、出典の下に画面の注（答えの
  screen_year_notes）を 1 行に 1 つ、小さい字で出す（screen_notes。2026-12-01 オーナー）
- ブラウザは1回だけ起こして、全部を撮る
"""

from __future__ import annotations

import base64
import html
import re
import string
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from koten.media.model import CardSpec, ThumbSpec
from koten.script.s_layers import SCREEN_KINDS
from koten.stats.series import note_lines, to_decimal
from koten.visuals.drawn import DrawnError, look, read_rgb
from koten.visuals.graphs import graph_svg

if TYPE_CHECKING:
    from koten.visuals.listener import CatFrame

CARD_TEMPLATES = {
    "quote_card": "quote_card.html",
    "title_card": "title_card.html",
    "chart": "chart_card.html",
    "line_chart": "line_chart_card.html",
    "graph_card": "graph_card.html",
    "screen_card": "screen_card.html",
}
OVERLAY_TEMPLATE = "listener_overlay.html"  # 聞き手の猫の重ね絵
# 引用カードの左右の余白。猫がいる回は、隅の猫の列（幅 176px）の外に文字を置く
QUOTE_SIDE, QUOTE_SIDE_CAT = "128px", "184px"
THUMB_TEMPLATE = "thumb.html"
THUMB_PARTS = "thumb"  # 絵の部品のフォルダ（場面と猫の SVG）
THUMB_CATS = {"number": "cat_side", "worry": "cat_sleep", "question": "cat_loaf"}  # 主役 → 猫の姿
THUMB_FLOOR = {"road", "spill"}  # 猫が床にいる場面（しっぽを垂らして寝そべる姿は使わず、座る）

# 文字の大きさ（--fs）の段。大きい順に試し、収まった最初の大きさで撮る。
# カードは高さ 1080 の画面のときの px（ほかの大きさでは画面ごと拡大・縮小して撮る）。
SIZES = {
    "tate": (72, 66, 60, 54, 48, 44, 40, 36, 33, 30, 27, 24),  # 縦書きの一節
    "yoko": (60, 54, 49, 44, 40, 36, 33, 30, 27, 24),  # 横書きの一節（英訳など）
    "title_card": (112, 100, 88, 78, 68, 60, 52, 46),
    "chart": (52, 48, 44, 40, 36, 32, 28, 25),
    "thumb": (84, 78, 72, 66, 61, 56, 51, 46),  # 行の区切りの無いサムネイルの文
}
# 画面の文字のカード（stat の行の大きさ）
SIZES["screen_card"] = (60, 54, 48, 43, 39, 35, 32, 29, 26, 23)
SIZES["listener"] = (38, 34, 30, 27, 24)  # 聞き手の猫の吹き出し
SIZES["line_chart"] = SIZES["chart"]  # 折れ線のカードの見出しと出典（線と点の大きさは決まり）
SIZES["graph_card"] = SIZES["chart"]  # いくつかの統計のグラフの、題と出典
DESIGN_HEIGHT = 1080  # カードのテンプレートの基準の高さ
THUMB_SIZE = (1280, 720)
THUMB_LEFT, THUMB_GAP = 48, 28  # 文字の左の余白・文字と絵のあいだ（px）
THUMB_PANEL = 640  # 文字を置く幅（場面の絵のとき。ChatGPT の絵のときも、これより広げない）
THUMB_BIG, THUMB_SMALL = 150, 0.62  # 大きい行の上限（px）・小さい行の上限（大きい行との比）
THUMB_READABLE = 40  # 小さい行がこれより小さいと、スマホの一覧で読めない

PHOTO_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

HELP = (
    "カードを画像にするための Playwright（Chromium）が使えません。"
    "uv sync --extra ml --extra video のあと、"
    "uv run playwright install chromium を一度だけ打ってください"
)

# 枠（#fit）の中身が、はみ出さずに収まっているか
_FITS_JS = """() => {
  const box = document.getElementById('fit');
  const el = box && box.firstElementChild;
  if (!el) return true;
  const b = box.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  const w = Math.max(r.width, el.scrollWidth);
  const h = Math.max(r.height, el.scrollHeight);
  return w <= b.width + 1 && h <= b.height + 1;
}"""
_SET_SIZE_JS = "px => document.documentElement.style.setProperty('--fs', px + 'px')"
# サムネイルの行：幅いっぱいになる大きさを測って決め、高さが余らなければ同じ比で縮める
_FIT_ROWS_JS = """([most, ratio]) => {
  const root = document.documentElement.style, box = document.getElementById('fit');
  const set = (big, small) => {
    root.setProperty('--big', big + 'px'); root.setProperty('--small', small + 'px');
  };
  const widest = rows => Math.max(1, ...[...box.querySelectorAll(rows)].map(e => e.scrollWidth));
  set(100, 100);
  let big = Math.min(most, box.clientWidth / widest('.row.big') * 100);
  let small = Math.min(big * ratio, box.clientWidth / widest('.row:not(.big):not(.label)') * 100);
  set(big, small);
  const shrink = Math.min(1, box.clientHeight / box.firstElementChild.offsetHeight);
  set(big *= shrink, small *= shrink);
  return box.querySelector('.row:not(.big):not(.label)') ? small : big;
}"""


class CardError(RuntimeError):
    """カードを作れないとき（Playwright・ブラウザが無い、テンプレートが無い、中身が足りない）。"""


def fill(template: str, values: dict[str, Any], *, raw: tuple[str, ...] = ()) -> str:
    """テンプレートの $name に値を差し込む。値はすべてエスケープする。

    raw に挙げた名前だけは、呼び出し側がエスケープして組んだ HTML としてそのまま入れる
    （screen_card の行の並び。screen_lines が文を 1 つずつエスケープする）。"""
    safe = {
        k: str(v) if k in raw else html.escape("" if v is None else str(v), quote=True)
        for k, v in values.items()
    }
    try:
        return string.Template(template).substitute(safe)
    except (KeyError, ValueError) as e:
        raise CardError(f"テンプレートの差し込みに失敗しました（{e}）") from e


def is_yoko(text: str) -> bool:
    """横書きにする一節か。ラテン文字（英訳など）が日本語の字より多ければ横書きにする。"""
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    cjk = sum(1 for c in text if ord(c) >= 0x3000)
    return latin > cjk


def stat_source(stat: dict[str, Any]) -> str:
    """統計の出典の1行：「出典：調査名（年）」。説明欄と同じ書き方。

    系列の1点（period_label がある）は「出典：調査名（期の言い方）」（2021年度 など。R2-15）。"""
    survey = str(stat.get("survey") or "").strip()
    if not survey:
        return ""
    period = str(stat.get("period_label") or "").strip()
    if period:
        return f"出典：{survey}（{period}）"
    year = str(stat.get("year") or "").strip().removesuffix("年")
    return f"出典：{survey}（{year}年）" if year else f"出典：{survey}"


def screen_notes(stat: dict[str, Any]) -> str:
    """出典の下に出す画面の注（調査の名前と、答えの screen_year_notes の文。note_lines）を改行で
    つないだ文字。テンプレートは white-space: pre-line で 1 行に 1 つ出す（差し込みは fill の
    エスケープのまま）。注の無いカード（stats.csv の行も）は ""（欄ごと出さない）。"""
    return "\n".join(note_lines(stat))


# 折れ線の枠（line_chart_card.html の SVG の座標。1920×1080 の基準）
LINE_X0, LINE_X1 = 100, 1460  # 左の端・右の端
LINE_BOTTOM, LINE_TOP = 640, 80  # 下の端・上の端（SVG は下ほど y が大きい）
LINE_TEXT_ABOVE = 40  # 数の文字は点のこれだけ上
_TENTH = Decimal("0.1")


def _coord(d: Decimal) -> str:
    """座標の文字（小数1桁）。"""
    return str(d.quantize(_TENTH, rounding=ROUND_HALF_UP))


def line_chart_values(stat: dict[str, Any]) -> dict[str, str]:
    """比べる2点の折れ線のカードに差し込む文字（設計 §5.10。形は点の数からコードが作る）。

    - 横軸：x(年)＝100＋(年−最初の年)÷(最後の年−最初の年)×1360（1年だけなら 780）
    - 縦軸：下の端はどの単位も 0（負の数があればその最小。小さい差を大きく見せない）、上の端は
      数の最大×1.1（0 以下なら 0。上下の端が同じなら 下の端＋1）。y(数)＝640−(数−下)÷(上−下)×560
    - path：年の順に「M x,y」で始め、次の点を「L x,y」。数の無い点（印）か、前の点との年の間が
      刻み（cycle。0 なら 1）より長いところで、次の数のある点を新しい「M」にする（つながない）
    - dots：数のある点ごとに「M x,y h0」（端の丸い線で点にする）
    - x1,y1・x2,y2 は比べる2点、ty は y−40。v1・v2 は DB の文字のまま。p1・p2・first・last は
      期の言い方（first・last は横軸の両端の点）

    数は to_decimal で読む（数として読めない点は印と同じ）。点が無い・比べる2点の数が読めない・
    年が読めないときは CardError。"""
    try:
        pts = [(int(str(p["period"])), p) for p in stat.get("points") or []]
        y1, y2 = int(str(stat.get("year1"))), int(str(stat.get("year2")))
    except (KeyError, TypeError, ValueError) as e:
        raise CardError(f"折れ線の年が読めません（{e}）") from e
    pts.sort(key=lambda yp: yp[0])
    v1, v2 = str(stat.get("value1") or "").strip(), str(stat.get("value2") or "").strip()
    n1, n2 = to_decimal(v1), to_decimal(v2)
    nums = {y: to_decimal(str(p.get("value") or "")) for y, p in pts}
    have = [n for n in nums.values() if n is not None]
    if not pts or n1 is None or n2 is None:
        raise CardError("折れ線の点か、比べる2点の数がありません")
    lo = min([Decimal(0), *have, n1, n2])
    hi = max([*have, n1, n2]) * Decimal("1.1")
    hi = max(hi, Decimal(0))
    if hi <= lo:
        hi = lo + 1
    first, last = pts[0][0], pts[-1][0]
    width, height = LINE_X1 - LINE_X0, LINE_BOTTOM - LINE_TOP

    def x(year: int) -> Decimal:
        if first == last:
            return Decimal(LINE_X0 + LINE_X1) / 2
        return LINE_X0 + Decimal(year - first) / (last - first) * width

    def y(n: Decimal) -> Decimal:
        return LINE_BOTTOM - (n - lo) / (hi - lo) * height

    step = int(stat.get("cycle") or 0) or 1
    path: list[str] = []
    dots: list[str] = []
    down, prev = False, None
    for year, _ in pts:
        n = nums[year]
        if n is None:
            down = False  # 印の年は空ける
            continue
        if prev is not None and year - prev > step:
            down = False  # 調査の刻みより長く抜けた年も空ける
        at = f"{_coord(x(year))},{_coord(y(n))}"
        path.append(f"{'L' if down else 'M'} {at}")
        dots.append(f"M {at} h0")
        down, prev = True, year
    labels = {yr: str(p.get("label") or "") for yr, p in pts}
    survey = str(stat.get("survey") or "").strip()
    publisher = str(stat.get("publisher") or "").strip()
    head = f"「{survey}」" + (f"（{publisher}）" if publisher else "")
    return {
        "label": str(stat.get("label") or "").strip(),
        "unit": str(stat.get("unit") or "").strip(),
        "source": f"出典：{head}を加工して作成",
        "path": " ".join(path),
        "dots": " ".join(dots),
        "x1": _coord(x(y1)),
        "y1": _coord(y(n1)),
        "x2": _coord(x(y2)),
        "y2": _coord(y(n2)),
        "ty1": _coord(y(n1) - LINE_TEXT_ABOVE),
        "ty2": _coord(y(n2) - LINE_TEXT_ABOVE),
        "v1": v1,
        "v2": v2,
        "p1": str(stat.get("period_label1") or ""),
        "p2": str(stat.get("period_label2") or ""),
        "first": labels[first],
        "last": labels[last],
    }


# 画面の文の切れ目：読点・文の終わり・全角の空白のあと（すぐあとの閉じかっこまで）
_PHRASE = re.compile(r"[^、。！？　]*[、。！？　]+[」』）)]*|[^、。！？　]+")
_PHRASE_DOT = re.compile(r"[^、。！？　・]*[、。！？　・]+[」』）)]*|[^、。！？　・]+")
KEEP_CHARS = 26  # この字数までのまとまりは、途中で折り返さない（入らなければ文字を小さくする）


def phrases(text: str, *, dot: bool = False) -> str:
    """画面の文を、読点などで分けたまとまりの並びにした HTML（文はここでエスケープする）。

    1 行に入らない文が、「日数の／割合」のような所でなく、まとまりのあいだで折り返すようにする。
    dot は「・」でも分ける（調べた人・注意・出典のように、「・」で並べた行）。まとまりの終わりの
    全角の空白は、まとまりの外に置く（中に置くと、文字が空白の半分だけ右へずれる）。"""
    out = []
    for part in (_PHRASE_DOT if dot else _PHRASE).findall(text):
        body = part.rstrip("　")
        cls = "ph keep" if len(body) <= KEEP_CHARS else "ph"
        shown = f'<span class="{cls}">{html.escape(body, quote=True)}</span>' if body else ""
        out.append(shown + part[len(body) :])
    return "".join(out)


# 行の頭（koten.script.s_layers の *_HEAD）→ class。答えの画面で、どれが答えかを見せるため
_ROLES = {"問い：": "question", "答え：": "answer", "提案：": "proposal"}
_LINE_HEAD = re.compile(r'^(<span class="ph(?: keep)?">)([^<：]{1,24}：)')


def _line(kind: str, text: str) -> str:
    """画面の 1 行の HTML。数字の行は、数（num）と年（when）に、ほかの行は「調べた人：」のような
    頭（head）に印を付ける（絵に重ねるときの見た目 on_picture.css が使う）。"""
    if kind == "stat":
        name, gap, figures = text.rpartition("　")
        if gap:
            shown = re.sub(
                r"（[^（）]*）",
                r'<span class="when">\g<0></span>',
                html.escape(figures, quote=True),
            )
            return f'{phrases(name + gap)}<span class="ph keep num">{shown}</span>'
    body = phrases(text, dot=kind in ("finding", "source"))
    if kind in ("thesis", "finding", "senjin"):
        body = _LINE_HEAD.sub(r'\1<span class="head">\2</span>', body)
    return body


def screen_lines(lines: list[dict[str, str]]) -> str:
    """screen_card の行の並びの HTML。文はここで 1 つずつエスケープし、class に使うのは決まった
    kind の名前だけ（知らない kind は text）。空の文の行は出さない。"""
    out = []
    for item in lines:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        kind = item.get("kind")
        cls = kind if kind in SCREEN_KINDS else "text"
        role = next((v for k, v in _ROLES.items() if cls == "thesis" and text.startswith(k)), "")
        names = f"{cls} {role}".strip()
        out.append(f'<div class="line {names}">{_line(cls, text)}</div>')
    return "\n".join(out)


def card_page(spec: CardSpec, template: str, *, cat: bool = False) -> tuple[str, tuple[int, ...]]:
    """CardSpec から、差し込み済みの HTML と、試す文字の大きさの段を作る。

    cat は聞き手の猫がいる回：引用カードの左右の余白を、隅の猫に重ならない幅に広げる。"""
    if spec.type == "quote_card":
        text = spec.text.strip()
        if not text:
            raise CardError(f"{spec.seg_id}：引用カードの一節が空です")
        mode = "yoko" if is_yoko(text) else "tate"
        values = {
            "mode": mode,
            "text": text,
            "source": spec.source.strip(),
            "label": spec.label.strip(),
            "license": spec.license_note.strip(),
            "note": spec.note.strip(),
            "side": QUOTE_SIDE_CAT if cat else QUOTE_SIDE,
        }
        return fill(template, values), SIZES[mode]
    if spec.type == "title_card":
        title = spec.title.strip()
        values = {"title": phrases(title), "mode": "" if title else "empty"}  # 空なら色だけの画像
        return fill(template, values, raw=("title",)), SIZES["title_card"]
    if spec.type == "screen_card":
        body = screen_lines(spec.lines)
        if not body:
            raise CardError(f"{spec.seg_id}：画面の文字のカードに行がありません")
        return fill(template, {"lines": body}, raw=("lines",)), SIZES["screen_card"]
    if spec.type == "chart":
        stat = spec.stat or {}
        value = "" if stat.get("value") is None else str(stat["value"]).strip()
        source = stat_source(stat)
        if not value or not source:
            # 数字と出典のどちらかが無い統計は画面に出さない（数字は DB の値だけ。出典は必ず出す）
            raise CardError(f"{spec.seg_id}：統計のカードに数字か出典（調査名）がありません")
        values = {
            "label": phrases(str(stat.get("label") or "").strip()),
            "value": value,
            "unit": str(stat.get("unit") or "").strip(),
            "source": source,
            "notes": screen_notes(stat),
        }
        return fill(template, values, raw=("label",)), SIZES["chart"]
    if spec.type == "line_chart":
        stat = spec.stat or {}
        values_ok = all(str(stat.get(k) or "").strip() for k in ("value1", "value2"))
        if not values_ok or not str(stat.get("survey") or "").strip():
            # 今の統計のカードと同じ：数字と出典のどちらかが無ければ画面に出さない
            raise CardError(f"{spec.seg_id}：統計のカードに数字か出典（調査名）がありません")
        try:
            values = line_chart_values(stat)
        except CardError as e:
            raise CardError(f"{spec.seg_id}：{e}") from e
        values = {**values, "label": phrases(values["label"]), "notes": screen_notes(stat)}
        return fill(template, values, raw=("label",)), SIZES["line_chart"]
    if spec.type == "graph_card":
        stat = spec.stat or {}
        source = str(stat.get("source") or "").strip()
        if not stat.get("rows") or not source:
            raise CardError(f"{spec.seg_id}：グラフのカードに数字か出典がありません")
        values = {
            "label": phrases(str(stat.get("label") or "").strip()),
            "graph": graph_svg(stat),
            "source": phrases(source, dot=True),
            "notes": "\n".join(stat.get("notes") or []),
        }
        return fill(template, values, raw=("label", "graph", "source")), SIZES["graph_card"]
    raise CardError(f"{spec.seg_id}：カードの種類「{spec.type}」は作れません")


def thumb_page(spec: ThumbSpec, template: str, parts: Mapping[str, str]) -> str:
    """ThumbSpec から、差し込み済みの HTML を作る。parts は絵の部品（名前 → SVG の中身）。"""
    if spec.kind not in THUMB_CATS:
        raise CardError(f"サムネイルの種類「{spec.kind}」はありません（{'・'.join(THUMB_CATS)}）")
    if spec.picture:
        try:
            seen = look(read_rgb(Path(spec.picture)))
        except DrawnError as e:
            raise CardError(f"サムネイルの絵を使えません：{e}") from e
        art = f'<img class="art" alt="" src="{photo_data_uri(Path(spec.picture))}">'
        room = round(seen.left * THUMB_SIZE[0]) - THUMB_LEFT - THUMB_GAP
        panel, ground, dark, scene = min(room, THUMB_PANEL), seen.ground, seen.dark, "picture"
    else:
        if spec.scene not in parts:
            raise CardError(f"サムネイルの場面の絵がありません：templates/thumb/{spec.scene}.svg")
        cat = THUMB_CATS[spec.kind]
        cat = "cat_sit" if spec.scene in THUMB_FLOOR and cat == "cat_loaf" else cat
        art = (
            f'<svg viewBox="0 0 560 640">{parts[spec.scene]}<g class="pose">{parts[cat]}</g></svg>'
        )
        panel, dark, scene = THUMB_PANEL, spec.dark, spec.scene
        ground = "#161616" if dark else "#f2f2f0"
    rows = _thumb_rows(spec)
    values = {
        "mode": f"{spec.kind} {'dark' if dark else 'light'} {scene}",
        "layout": "words" if rows else "words free",
        "words": rows or html.escape(spec.text.strip()),
        "art": art,
        "panel": panel,
        "ground": ground,
        "year": spec.year,
        "source": spec.source,
    }
    return fill(template, values, raw=("words", "art"))


def _thumb_rows(spec: ThumbSpec) -> str:
    """サムネイルの文字の行。行の区切りが無ければ空（数字は、短い言い方と大きい数の 2 行）。"""
    if spec.lines:
        marked = re.sub(r"\[([^\]]*)\]", r"<mark>\1</mark>", html.escape(spec.lines))
        rows = re.split(r"(?<!<)/", marked)
        return "".join(
            f'<span class="row{" big" if x.startswith("*") else ""}">{x.removeprefix("*")}</span>'
            for x in rows
        )
    if spec.kind != "number":
        return ""
    value = re.sub(  # 数字だけに色を付け、単位は小さく（1時間54分 も同じ）
        r"([−-]?\d[\d.,]*)|([^\d−-]+)",
        lambda m: f"<mark>{m[1]}</mark>" if m[1] else f"<small>{html.escape(m[2])}</small>",
        spec.text.strip(),
    )
    label = f'<span class="row label">{html.escape(spec.label)}</span>' if spec.label else ""
    return f'{label}<span class="row big">{value}</span>'


def photo_data_uri(path: Path) -> str:
    """写真を data: URI にする（ページに外のファイルを読ませないため）。

    読めない形式か、ファイルが無ければ空。
    """
    mime = PHOTO_MIME.get(path.suffix.lower())
    if mime is None or not path.is_file():
        return ""
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def safe_name(seg_id: str) -> str:
    """ファイル名に使えない字を _ にする。"""
    return re.sub(r"[^\w.-]", "_", seg_id) or "card"


def _read_template(templates_dir: Path, name: str, cache: dict[str, str]) -> str:
    if name not in cache:
        path = templates_dir / name
        if not path.is_file():
            raise CardError(f"テンプレート {path} がありません")
        cache[name] = path.read_text("utf-8")
    return cache[name]


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


# --- ブラウザ -------------------------------------------------------------------


@contextmanager
def _browser() -> Iterator[Any]:
    """Chromium を1つ起こす。使えなければ CardError（入れ方を案内する）。"""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as e:
        raise CardError(HELP) from e
    try:
        pw = sync_playwright().start()
    except Exception as e:  # Playwright のドライバが起きない
        raise CardError(f"{HELP}（{_first_line(e)}）") from e
    try:
        try:
            browser = pw.chromium.launch()
        except Error as e:
            raise CardError(f"{HELP}（{_first_line(e)}）") from e
        try:
            yield browser
        finally:
            browser.close()
    finally:
        pw.stop()


def _first_line(e: BaseException) -> str:
    return (str(e).strip().splitlines() or [type(e).__name__])[0]


def _new_page(browser: Any, width: int, height: int, design_height: int) -> Any:
    """基準の高さで組んだページを、width×height の画像に撮れるようにする。"""
    scale = height / design_height
    page = browser.new_page(
        viewport={"width": round(width / scale), "height": design_height},
        device_scale_factor=scale,
    )
    page.route("**/*", lambda route: route.abort())  # 外へは一切取りに行かない
    return page


def _shoot(
    page: Any, content: str, sizes: tuple[int, ...], *, transparent: bool = False
) -> tuple[bytes, bool]:
    """HTML を開き、収まるまで文字を小さくして撮る。収まったかも返す。

    transparent なら、ページの背景を透明にして撮る（重ね絵）。"""
    page.set_content(content, wait_until="load")
    page.evaluate("() => document.fonts.ready.then(() => true)")
    fitted = False
    for px in sizes:
        page.evaluate(_SET_SIZE_JS, px)
        if page.evaluate(_FITS_JS):
            fitted = True
            break
    return page.screenshot(type="png", omit_background=transparent), fitted


# --- 外から使う ------------------------------------------------------------------


def render_cards(
    specs: list[CardSpec],
    media: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    templates_dir: Path,
    cat: bool = False,
    warnings: list[str] | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, str]:
    """CardSpec ごとに cards/<seg_id>.png を書き、seg_id → media からの相対パスを返す。

    cat は聞き手の猫がいる回か（card_page）。
    収まらなかったカードの警告は log に出し、warnings（渡されたとき）にも足す。
    """
    if not specs:
        return {}
    cache: dict[str, str] = {}
    pages = []
    for spec in specs:  # 中身の誤りは、ブラウザを起こす前に見つける
        name = CARD_TEMPLATES.get(spec.type)
        if name is None:
            raise CardError(f"{spec.seg_id}：カードの種類「{spec.type}」は作れません")
        template = _read_template(templates_dir, name, cache)
        pages.append((spec, *card_page(spec, template, cat=cat)))
    out: dict[str, str] = {}
    with _browser() as browser:
        page = _new_page(browser, width, height, DESIGN_HEIGHT)
        for spec, content, sizes in pages:
            png, fitted = _shoot(page, content, sizes)
            rel = f"cards/{safe_name(spec.seg_id)}.png"
            _write(media / rel, png)
            out[spec.seg_id] = rel
            if not fitted:
                _warn(
                    f"{spec.seg_id}：文字をいちばん小さく（{sizes[-1]}px）しても枠に収まりません。"
                    f"切らずに撮りました。{rel} を見て、はみ出していれば一節を短くしてください",
                    warnings,
                    log,
                )
    return out


def render_scenes(
    scenes: Mapping[str, Path],
    media: Path,
    *,
    width: int = 1920,
    height: int = 1080,
) -> dict[str, str]:
    """場面の絵（名前 → SVG）を scenes/<名前>.png に撮り、名前 → media からの相対パスを返す。"""
    out: dict[str, str] = {}
    if not scenes:
        return out
    with _browser() as browser:
        page = _new_page(browser, width, height, DESIGN_HEIGHT)
        for name, svg in scenes.items():
            uri = "data:image/svg+xml;base64," + base64.b64encode(svg.read_bytes()).decode("ascii")
            page.set_content(
                "<style>html,body{margin:0;background:#1c2024}"
                "img{display:block;width:100vw;height:100vh;object-fit:cover}</style>"
                f'<img alt="" src="{uri}">',
                wait_until="load",
            )
            rel = f"scenes/{safe_name(name)}.png"
            _write(media / rel, page.screenshot(type="png"))
            out[name] = rel
    return out


def render_overlays(
    frames: Sequence[CatFrame],
    media: Path,
    *,
    cats: Mapping[str, Path],
    width: int = 1920,
    height: int = 1080,
    templates_dir: Path,
    warnings: list[str] | None = None,
    log: Callable[[str], None] = print,
) -> list[str]:
    """聞き手の猫の重ね絵（透明な PNG）を、CatFrame ごとに書いて、media からの相対パスを返す。

    cats は姿 → 猫の絵。その姿の絵が無ければ idle の絵、どれも無ければ、「猫」の名札つきの
    吹き出しだけにする。置き場所（left・right・top）の形はテンプレートが持つ。
    """
    if not frames:
        return []
    uris = {pose: photo_data_uri(path) for pose, path in cats.items()}
    template = _read_template(templates_dir, OVERLAY_TEMPLATE, {})
    out: list[str] = []
    with _browser() as browser:
        page = _new_page(browser, width, height, DESIGN_HEIGHT)
        for f in frames:
            cat = uris.get(f.pose) or uris.get("idle") or ""
            mode = " ".join(
                [f.place, *(() if f.text else ("quiet",)), *(() if cat else ("no-cat",))]
            )
            content = fill(template, {"text": f.text, "cat": cat, "mode": mode})
            png, fitted = _shoot(page, content, SIZES["listener"], transparent=True)
            _write(media / f.image, png)
            out.append(f.image)
            if f.text and not fitted:
                _warn(
                    f"{f.name}：猫の言葉が枠に収まりません。切らずに撮りました。"
                    f"{f.image} を見て、はみ出していれば猫の文を短くしてください",
                    warnings,
                    log,
                )
    return out


def render_thumbnails(
    specs: list[ThumbSpec],
    media: Path,
    *,
    templates_dir: Path,
    warnings: list[str] | None = None,
    log: Callable[[str], None] = print,
) -> list[str]:
    """サムネイル（1280×720）を kit/thumb_<n>.png（n は 1 から）に書く。前に作った残りは消す。

    media からの相対パスを返す。
    """
    parts = {p.stem: p.read_text("utf-8") for p in (templates_dir / THUMB_PARTS).glob("*.svg")}
    template = _read_template(templates_dir, THUMB_TEMPLATE, {}) if specs else ""
    pages = [thumb_page(spec, template, parts) for spec in specs]
    for old in (media / "kit").glob("thumb_[0-9]*.png"):
        old.unlink()
    if not pages:
        return []
    width, height = THUMB_SIZE
    out: list[str] = []
    with _browser() as browser:
        page = _new_page(browser, width, height, height)
        for n, content in enumerate(pages, start=1):
            rel = f"kit/thumb_{n}.png"
            _write(media / rel, _shoot_thumb(page, content, rel, warnings, log))
            out.append(rel)
    return out


def _shoot_thumb(
    page: Any, content: str, rel: str, warnings: list[str] | None, log: Callable[[str], None]
) -> bytes:
    """サムネイルを 1 枚撮る。行の大きさは、文字を置ける幅と高さに合わせる。"""
    if '<div class="words free">' in content:
        png, fitted = _shoot(page, content, SIZES["thumb"])
        if not fitted:
            _warn(f"{rel}：言葉が長く、いちばん小さい文字でも枠に収まりません", warnings, log)
        return png
    page.set_content(content, wait_until="load")
    page.evaluate("() => document.fonts.ready.then(() => true)")
    if page.evaluate(_FIT_ROWS_JS, [THUMB_BIG, THUMB_SMALL]) < THUMB_READABLE:
        _warn(f"{rel}：文字が小さく、スマホの一覧では読みにくいかもしれません", warnings, log)
    return page.screenshot(type="png")


def _warn(msg: str, warnings: list[str] | None, log: Callable[[str], None]) -> None:
    if warnings is not None:
        warnings.append(msg)
    log(msg)
