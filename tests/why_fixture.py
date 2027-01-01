"""「なぜ」の回のテスト用の、小さな台本のファイルと、それが読む小さな台帳。

数・調査・昔の人の言葉は試しのもの（実の台帳の数ではない）。
"""

from __future__ import annotations

import csv
from pathlib import Path

from koten.db import STATS_COLUMNS
from koten.sayings import accept_sayings, write_sayings
from koten.shortlines import SHORT_COLUMNS, SHORT_FILE, base_rows, ref_sha_of
from koten.stats.series import POINTS_COLUMNS, POINTS_FILE, SERIES_COLUMNS, SERIES_FILE
from tests.s_fixture import _write_rows, config_copy
from tests.short_fixture import owner_row, write_short
from tests.stat_keys_fixture import point_row, series_row
from tests.test_sayings import saying

ANSWER = "短くなった時間の分を、ひと息つく時間を削って埋めてきたから（推定を足した答え）"
HEAD = f"""---
worry: W0007
persona: P13
theme: [仕事の量, 時間・忙しさ]
question: 残業は減ったのに、なぜ息つくひまもないのか
answer: {ANSWER}
titles:
  - 残業は減ったのに、なぜ息つくひまもないのか
  - 残業は減ったのに、なぜ毎日こんなに余裕がないのか
  - 空いた時間は、どこへ消えたのか
title: {{pick: 1, by: オーナー, at: 2026-12-30}}
"""
"""頭の、いつも要る所。"""

VIEWER = """viewer:
  before: 余裕が無いのは、自分の段取りが悪いからだ
  after: ひと息つく時間を削って、早く帰っていたのだ
  gets: [自分のせいにしなくてすむ, 明日のひと息を先に取っておける]
"""
"""見る人の、見る前・見たあと・得るもの（2027-01-01 オーナー）。"""

MORE = (
    """proposals:
  - {text: お茶一杯の分だけ先に取っておく, by: オーナー, at: 2026-12-30}
numbers:
  long_now: {calc: "[lfs_x@2025]", unit: "%", say: 四パーセントほど}
  cut: {calc: "[hours_2018] - [hours_2025]", unit: 時間, digits: 1, say: 七時間}
  days: {assume: 20, unit: 日, say: 二十日, why: ひと月に働く日の数を置いた}
  cut_day: {calc: cut * 60 / days, unit: 分, say: およそ二十分}
plain:
  六時: 例え話の時刻
  百年前: 1906年の言葉から、いままで
speech: [そろそろ帰ろう]
words: test-words.txt
thumbs: ["残業は減ったのに/*[息つくひま]も/ない"]
feel: 忙しさに追われて、朝から走りどおしの気分
"""
    + VIEWER
    + """comment: あなたの職場で、真っ先に消えたひと息は何だっただろう。
"""
)

BODY = """---
## なぜ｜早く帰れる日の重い足取り

六時を過ぎると、上司が席を回る。「そろそろ帰ろう」。

Aさんの足取りは、早く帰れるのに重い。

猫：残業は減ったのに？

残業は減ったのに、なぜ息つくひまもないのか。
> 問い：残業は減ったのに、なぜ息つくひまもないのか

## ほんとうか｜働く時間は短くなったのか

総務省の労働力調査を見ると、とても長く働く人は{{num:long_now}}になった。
> 数字：週に60時間以上働いた人　{{stat_value:lfs_x@2025}}（{{stat_year:lfs_x@2025}}）
> 注：雇われて働く人のうちの割合

長い残業をする人が、少しずつ減ってきたのだ。
> グラフ：lfs_x@2018~2025

毎月勤労統計調査では、働く時間も短くなった。ひと月あたりの差は{{num:cut}}になる。
> 数字：フルタイムで働く人のひと月　<hours_2018>→ <hours_2025>

## 理由｜短くなったのは時間だけ

{{fact:F-x-cap}}
> 出来事：{{fact:F-x-cap}}

仕事の量は、働く時間ほどには減っていないのだろう。

## 推定｜昼間から消えた時間

ここからは、私の推定で話す。ひと月に{{num:days}}働くとすれば、一日の分は{{num:cut_day}}だ。
> 推定：{{val:cut}} × 60分 ÷ {{val:days}}　{{val:cut_day}}

## 言葉｜昔の人が立てた「なぜ」

{{saying_about:MG-test-words}}

{{saying:MG-test-words}}

猫：百年前の人も、いそがしかったの？

## 明日ひとつ｜お茶一杯の分

これは私の考えだが、お茶一杯の分だけ先に取っておくのがいいのではないだろうか。
> 提案：お茶一杯の分だけ先に取っておく

## 答え｜ひと息つく時間を取り戻す

残業は減ったのに、なぜ息つくひまもないのか。私の推定を足すと、短くなった時間の分を、ひと息つく時間を削って埋めてきたからだ。
> 問い：残業は減ったのに、なぜ息つくひまもないのか
> 答え：短くなった時間の分を、ひと息つく時間を削って埋めてきたから（推定を足した答え）

明日、仕事を始める前に、お茶一杯の分だけ取っておいてみてほしい。
"""
for _key in ("hours_2018", "hours_2025"):  # 数と、いつの数か（1 行が長くなるので、あとで入れる）
    BODY = BODY.replace(f"<{_key}>", f"{{{{stat_value:{_key}}}}}（{{{{stat_year:{_key}}}}}）")

WHY = HEAD + MORE + BODY
TITLES_ONLY = HEAD.replace("title: {pick: 1, by: オーナー, at: 2026-12-30}\n", "") + "---\n"

WORDS = "　けれども実際はどうか？\n昔よりも生活が楽になっていなければならないはずであります。"
MHLW = "https://www.mhlw.go.jp/toukei/list/30-1.html"


def _stat(stat_id: str, value: str, year: str) -> dict[str, str]:
    return {
        "stat_id": stat_id,
        "theme": "時間・忙しさ",
        "label": "フルタイムで働く人が、ひと月に働いた時間の平均",
        "value": value,
        "unit": "時間",
        "survey": "毎月勤労統計調査",
        "year": year,
        "url": MHLW,
        "checked_by": "AI（調べ役と見直し役）",
        "checked_at": "2026-12-30",
        "where": "確報の第2表",
    }


def _add_rows(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open(encoding="utf-8", newline="") as f:
        columns = csv.DictReader(f).fieldnames or []
    with path.open("a", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=columns, restval="").writerows(rows)


def more_stats(config_dir: Path, *rows: tuple[str, str, str]) -> None:
    """why_config の数字の一覧に、同じ調査の行（ID・数・年）を足す。"""
    _add_rows(config_dir / "stats.csv", [_stat(*row) for row in rows])


def words_row(*, accepted: bool = True, **vals):
    """昔の人の言葉の行（accepted は、オーナーが「はい」と押したか）。"""
    row = saying(
        saying_id="MG-test-words",
        targets=(),
        themes=("時間・忙しさ",),
        text_ja="昔よりも生活が楽になっていなければならないはずであります。",
        **vals,
    )
    return accept_sayings([row], [row.saying_id], day="2026-12-30")[0] if accepted else row


def write_why(config_dir: Path, text: str = WHY, name: str = "test") -> Path:
    path = config_dir / "whys" / f"{name}.md"
    path.write_text(text, "utf-8")
    return path


STUDY = "FN-s-study1"  # 番号に数字のある研究
STUDY_CARD = f"> 研究：{STUDY}\n"
STUDY_TALK = (
    f"{{{{finding_how:{STUDY}}}}}{{{{finding_by:{STUDY}}}}}ものだ。{{{{finding_say:{STUDY}}}}}\n"
)
"""研究を話す段落（誰に何をしたか・どこの誰が何年に・何が分かったか）と、その画面。"""


def with_study(config_dir: Path, *, talk: str = STUDY_TALK, card: str = STUDY_CARD) -> Path:
    """why_config の写しに、研究の短い言い方と、理由の段で研究を話す段落を足す。"""
    base = base_rows(config_dir)[f"finding:{STUDY}"]
    rows = []
    for kind, vals in (
        (
            "finding_how",
            {"say_ja": "ヨーロッパの会社員に、仕事のあとの過ごし方をたずねた研究がある。"},
        ),
        (
            "finding",
            {
                "say_ja": "メールを読む人ほど、仕事から気持ちを離しにくい傾向があった。",
                "pop_point_ja": "ヨーロッパの会社員300人",
                "limits_point_ja": "日本の働く人に当てはまるかは不明",
            },
        ),
    ):
        row = dict.fromkeys(SHORT_COLUMNS, "")
        row.update(short_id=f"{kind}:{STUDY}", kind=kind, ref_id=STUDY, **vals)
        row["ref_sha"] = ref_sha_of(kind, base)
        rows.append(owner_row(row))
    with (config_dir / SHORT_FILE).open(encoding="utf-8", newline="") as f:
        write_short(config_dir, [*csv.DictReader(f), *rows])
    line = "仕事の量は、働く時間ほどには減っていないのだろう。\n"
    write_why(config_dir, WHY.replace(line, f"{line}\n{talk}{card}", 1))
    return config_dir


def why_config(tmp_path: Path, text: str = WHY, *, accepted: bool = True) -> Path:
    """config の写しに、試しの台帳と台本のファイル（whys/test.md）を置く。"""
    config_dir = config_copy(tmp_path)
    _write_rows(
        config_dir / "stats.csv",
        (*STATS_COLUMNS, "where", "note"),
        [_stat("hours_2018", "167.5", "2018"), _stat("hours_2025", "160.5", "2025")],
    )
    row = series_row(
        series_id="lfs_x",
        label="雇われて働く人のうち、週60時間以上働いた人の割合",
        unit="%",
        survey="労働力調査",
        publisher="総務省",
        latest_known="2025",
    )
    _write_rows(config_dir / SERIES_FILE, SERIES_COLUMNS, [row])
    points = [("2018", "6.9"), ("2019", "6.4"), ("2020", "5.1"), ("2025", "4.2")]
    _write_rows(
        config_dir / POINTS_FILE, POINTS_COLUMNS, [point_row("lfs_x", y, v) for y, v in points]
    )
    sid = "series:lfs_x"
    short = dict.fromkeys(SHORT_COLUMNS, "")
    short.update(short_id=sid, kind="series", ref_id="lfs_x", say_ja="週60時間以上働いた人の割合")
    short["ref_sha"] = ref_sha_of("series", base_rows(config_dir)[sid])
    write_short(config_dir, [owner_row(short)])
    fact = {
        "fact_id": "F-x-cap",
        "subject_type": "era",
        "scope": "era",
        "kind": "era_event",
        "text_ja": "2019年4月、残業に罰則の付いた上限ができた。",
        "slots": '{"year": "2019", "month": "4"}',
        "date": "2019-04",
        "sensitive": "none",
        "interest": "2",
        "checked_by": "AI（調べ役と見直し役）",
        "checked_at": "2026-12-30",
        "links": "[]",
    }
    source = {
        "fact_id": "F-x-cap",
        "seq": "1",
        "kind": "web",
        "role": "confirm",
        "title": "厚生労働省「上限規制の解説」",
        "url": "https://www.mhlw.go.jp/hatarakikata/x.pdf",
        "locator": "表紙",
        "license": "政府標準利用規約",
    }
    _add_rows(config_dir / "facts.csv", [fact])
    _add_rows(config_dir / "fact_sources.csv", [source])
    write_sayings(config_dir, [words_row(accepted=accepted)])
    (config_dir / "whys").mkdir(exist_ok=True)
    (config_dir / "whys" / "test-words.txt").write_text(WORDS, "utf-8")
    write_why(config_dir, text)
    return config_dir
