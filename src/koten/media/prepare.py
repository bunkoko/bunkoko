"""台本と DB から、M6 の部品に渡す形を作る（統合の側。docs/m6_design.md）。

- prepare_lines：読み上げる段落（Line）。画面の文は差し込んだ原文、読みは読みの直しを通した文
- card_specs：カードの中身（引用カード・章タイトル・統計。比べる2点は折れ線）
- kit_input：説明欄の材料（どれも検査を通った台本の文か、DB・設定の値。AI に新しく書かせない）
- chapter_ranges：G7 の章の長さの範囲（formats.yaml から）

ここで読むのは SSD の DB と台本だけ（HDD は読まない）。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from koten.authors import author_label, translator_label
from koten.findings import FINDING_SEC
from koten.media.details import detail_lines
from koten.media.model import CardSpec, ClassicSource, KitInput, Line, split_sentences
from koten.sayings import TRANSLATED, Saying
from koten.script.graphs import MADE
from koten.script.placeholders import (
    FINDING_SAY_KINDS,
    NUMBER_KINDS,
    SENJIN_KINDS,
    STAT_KINDS,
    STORY_KINDS,
    Resolver,
    format_source,
    is_saying,
    marks,
    short_section,
)
from koten.stats.keys import parse_key
from koten.stats.series import DERIVED
from koten.survey_publishers import Publishers, cite, credit
from koten.why.numbers import Number, ledger_keys

# 画面に出すライセンスの短い表示（R7。詳しくは説明欄）
LICENSE_NOTE = {
    "PD_JP": "著作権の保護期間満了",
    "CC0": "CC0",
    "CC_BY": "CC BY（改変なし）",
}

# 決まった注意書き（AI に書かせない。docs/research/2026-11-05-description-and-evidence.md §4）。
# 指すものは説明欄の見出しの名前で書く。「上の資料」「ある時期・ある人たち」のような、何を指すか
# 分からない言い方は使わない（2026-12-20 オーナー。koten.vague の検査がテストで通る）。
# 2026-12-23 オーナー「概要欄もyomiyasuで推敲してください」：約束の行と注意書きを yomiyasu 3.6.0 で
# 推敲した
DATA_HEADING = "「▼この動画で使った調査・データ」"
CLASSICS_HEADING = "「▼この動画で読んだ古典」"
BACKGROUND_HEADING = "「▼背景と昔の資料の出典」"
NOTICE_ALWAYS = "古典にはいくつもの読み方があります。この動画で話しているのはひとつの読み方です。"
# 2026-12-20 オーナー 質問1：説明欄の作り方の節をやめ、その 5 行目だった 1 行を注意書きに移した
NOTICE_ADVICE = "この動画は、医療・お金・法律・政治について助言するものではありません。"
NOTICE_DATA = (
    f"調査の数字と研究の結果は、{DATA_HEADING}に挙げた調査と論文で対象になった人と年のものです。"
    "ほかの人や年には当てはまらないことがあります。"
)
NOTICE_DATA_STATS = (
    f"調査の数字は、{DATA_HEADING}に挙げた調査で対象になった人と年のものです。"
    "ほかの人や年には当てはまらないことがあります。"
)
NOTICE_DATA_FINDINGS = (
    f"研究の結果は、{DATA_HEADING}に挙げた論文で対象になった人と年のものです。"
    "ほかの人や年には当てはまらないことがあります。"
)
NOTICE_CHART = f"グラフは{DATA_HEADING}に挙げた調査の数値をもとに、このチャンネルで作りました。"
NOTICE_REFS = (
    f"昔の辞書や注釈は、{BACKGROUND_HEADING}に挙げた本が書かれた時代の説明として紹介しています。"
)


def data_notice(*, stats: bool, findings: bool) -> str:
    """調査の数字・研究の結果の注意書き（使ったものだけを言う）。どちらも無ければ空。"""
    if stats and findings:
        return NOTICE_DATA
    if stats:
        return NOTICE_DATA_STATS
    return NOTICE_DATA_FINDINGS if findings else ""


def promise_line(worry: str, *, stats: bool, classics: bool, kind: str = "悩み") -> str:
    """説明欄の 2 行目（約束）。調査の数字が主で、古典の一節は手がかり（2026-12-20 オーナー「古典や
    小説は援用する程度」）。どの調査・古典かは見出しの名前で指す。「なぜ」の回は、悩みの代わりに
    回の問い（kind は「疑問」）。"""
    if not worry or not (stats or classics):
        return ""
    parts = [x for x, used in (("調査の数字", stats), ("古典の一節", classics)) if used]
    where = [
        x
        for x, used in (
            (f"使った調査は{DATA_HEADING}に", stats),
            (f"古典は{CLASSICS_HEADING}に", classics),
        )
        if used
    ]
    return (
        f"この動画では、「{worry}」という{kind}を、{'と'.join(parts)}をもとに考えます。"
        f"{'、'.join(where)}書いています。"
    )


# 系列の記号の答えの種類（1点・比べる2点。koten.stats.keys）
SERIES_KINDS = ("point", "compare")
# 比べる2点の折れ線のカードに渡す答えの欄（設計 §5.10。数は DB の文字のまま）
LINE_CHART_KEYS = (
    "label",
    "unit",
    "survey",
    "publisher",
    "value1",
    "value2",
    "period_label1",
    "period_label2",
    "year1",
    "year2",
    "points",
    "cycle",
)
# 系列の記号の答えの、画面に出す年ごとの注の欄（注があるときだけ答えにある。2026-12-01 オーナー）
SCREEN_NOTES = "screen_year_notes"


def _segments(script: dict[str, Any]):
    for ch in script["chapters"]:
        for seg in ch["segments"]:
            yield ch, seg


def prepare_lines(
    script: dict[str, Any],
    resolver: Resolver,
    overrides: dict[str, str] | None = None,
    words: list[tuple[str, str]] | None = None,
    *,
    number_hold: float = 0.0,
) -> list[Line]:
    """読み上げる段落の並び。

    - 一節（quote）：画面は原文。read_as が modern（旧字・旧仮名・外国語）なら、言葉は変えずに
      仮名づかいと字体を今に直して読む。古典の一節の日本語（{{quote_ja:}}。M8b）はその日本語を読む
    - 人が確かめた読み（昔の辞書・時代の解釈・古い日本語訳の reading）があれば、それで読む
      （Resolver.speak）。くの字点・踊り字は、どの段落でも開いて読む（speech_text）
    - 読みの直し（config/readings.csv）：key は「回の ID:段落の ID」（E20261107-01:ch2-s3。その回
      だけ）か候補の ID（どの回でも）。回の段落が先。sha の列があれば、画面の文がその sha のときだけ
    - 語ごとの読み（config/reading_words.csv。words）：段落の読みを丸ごと直していない段落で、
      読み違える語（層む→かさむ）を置き換える
    - 形式 S：画面の層（screen）に数字（kind が stat）の項目がある段落は hold_sec = number_hold
      （数字の画面を最低この秒出す。synthesize が無音で足す）。A〜D は 0
    - 人の一言（human_take）は、作り手が自分の声で録った wav があるときだけ、その章の最後に足す。
      無い回・「省く」の回・文字だけの一言（前の形）は足さない（2026-12-20 オーナー：一言は毎回
      オーナーの声で、無い場合でも動画は作れるように）
    """
    from koten.voice.reading import apply_word_readings, modernize, override_for, speech_text

    overrides = overrides or {}
    lines: list[Line] = []
    take = script.get("human_take") or {}
    is_s = script.get("format") == "S"
    for ch in script["chapters"]:
        number_segs = (
            {x["seg_id"] for x in ch.get("screen") or [] if x.get("kind") == "stat"}
            if is_s
            else set()
        )
        for seg in ch["segments"]:
            display = resolver.resolve(seg["text"])
            ref = (seg.get("visual") or {}).get("ref")
            reading = override_for(
                overrides, f"{script['episode_id']}:{seg['seg_id']}", display
            ) or (override_for(overrides, ref, display) if ref else None)
            if reading is None:
                spoken = resolver.speak(seg["text"])
                if (
                    seg["kind"] == "quote"
                    and not seg.get("translation")
                    and seg.get("read_as") == "modern"
                ):
                    spoken = modernize(spoken)
                reading = apply_word_readings(speech_text(spoken), words or [])
            lines.append(
                Line(
                    chapter_id=ch["chapter_id"],
                    seg_id=seg["seg_id"],
                    kind=seg["kind"],
                    display=display,
                    reading=reading,
                    visual=dict(seg.get("visual") or {}),
                    chapter_title=resolver.resolve(ch.get("title", "")),
                    role=ch.get("role", ""),
                    hold_sec=number_hold if seg["seg_id"] in number_segs else 0.0,
                )
            )
        if (
            take.get("chapter_id") == ch["chapter_id"]
            and take.get("audio_path")
            and not take.get("skip")
        ):
            text = (take.get("text") or "").strip()
            lines.append(
                Line(
                    chapter_id=ch["chapter_id"],
                    seg_id=f"{ch['chapter_id']}-take",
                    kind="human_take",
                    display=text,
                    reading=apply_word_readings(speech_text(text), words or []) if text else "",
                    visual={"type": "photo", "ref": None},
                    chapter_title=resolver.resolve(ch.get("title", "")),
                    role=ch.get("role", ""),
                    audio_path=take.get("audio_path") or None,
                )
            )
    return lines


def quote_card_spec(seg: dict[str, Any], c: dict[str, Any], note: str = "") -> CardSpec:
    """一節の段落の引用カード。画面はいつも原文（訳の段落でも）。note は一節の下に小さく出す補足
    （形式 S の事実の項目。A〜D は空）。"""
    tr = seg.get("translation") or {}
    return CardSpec(
        seg_id=seg["seg_id"],
        type="quote_card",
        text=c["quote_text"],
        source=format_source(c),
        label=tr.get("label") or "",
        license_note=LICENSE_NOTE.get(c.get("license") or "", ""),
        note=note,
    )


def saying_card_spec(seg: dict[str, Any], row: Saying) -> CardSpec:
    """短い言葉（名言）の引用カード。昔の言葉づかいの行は、今の言葉（gloss_ja）を下に小さく添える。
    最近の人の言葉（引用の行）は、「訳は筆者」と元の言葉を添える（権利の表示は無い）。"""
    return CardSpec(
        seg_id=seg["seg_id"],
        type="quote_card",
        text=row.shown,
        source=row.source_ja,
        license_note=LICENSE_NOTE.get(row.license, ""),
        label=TRANSLATED if row.quoted else "",
        note=row.original if row.quoted else row.gloss_ja,
    )


def title_card_spec(seg: dict[str, Any], resolver: Resolver) -> CardSpec:
    """章の頭（transition）の段落の章タイトルのカード。"""
    return CardSpec(seg_id=seg["seg_id"], type="title_card", title=resolver.resolve(seg["text"]))


def stat_card_spec(seg_id: str, s: dict[str, Any]) -> CardSpec:
    """統計の答え s のカード：比べる2点（compare）は折れ線、ほかは今の統計のカード（系列の1点は期の
    言い方 period_label も）。系列の答えの画面の注（screen_year_notes）はどちらにも渡す。"""
    if s.get("kind") == "compare":
        stat = {k: s.get(k) for k in LINE_CHART_KEYS}
        card = "line_chart"
    else:
        stat = {k: s.get(k) for k in ("label", "value", "unit", "survey", "year")}
        if s.get("kind") == "point":
            stat["period_label"] = s.get("period_label")
        card = "chart"
    if s.get("kind") in SERIES_KINDS and s.get(SCREEN_NOTES):
        stat[SCREEN_NOTES] = list(s[SCREEN_NOTES])
    return CardSpec(seg_id=seg_id, type=card, stat=stat)


def card_specs(script: dict[str, Any], resolver: Resolver) -> list[CardSpec]:
    """カードの中身。写真の段落には作らない。

    統計（visual が chart）：比べる2点の記号は折れ線のカード（line_chart。台本の visual は chart
    のままなので、ショットリストは変わらない）、ほかは今の統計のカード（系列の1点は期の言い方
    period_label も渡す）。系列の記号の答えに画面の注（screen_year_notes。from の注も）があれば、
    どちらのカードにも渡す（出典の下に出す。2026-12-01 オーナー）。stats.csv の行は今のまま。"""
    out: list[CardSpec] = []
    for _, seg in _segments(script):
        visual = seg.get("visual") or {}
        kind, ref = visual.get("type"), visual.get("ref")
        if kind == "quote_card" and ref in resolver.candidates:
            out.append(quote_card_spec(seg, resolver.candidates[ref]))
        elif kind == "title_card":
            out.append(title_card_spec(seg, resolver))
        elif kind == "chart" and ref in resolver.stats:
            out.append(stat_card_spec(seg["seg_id"], resolver.stats[ref]))
    return out


def uses_estat_api(stats: Iterable[dict[str, Any]]) -> bool:
    """e-Stat の API で取った系列の記号があるか（答えの uses_api）。渡すのは、台本で使った記号
    （used_ids の stats）の答え。あれば説明欄に e-Stat の API のクレジットを入れる（D-039）。"""
    return any(bool(s.get("uses_api")) for s in stats)


def used_ids(
    script: dict[str, Any], numbers: Mapping[str, Number] | None = None
) -> dict[str, list[str]]:
    """台本で使った一節・統計・事実・語釈と解釈・研究の ID（出てきた順。重ねない）。

    統計は、統計の段落の記号に加えて、語りなどの段落と章タイトルに書いた統計の記号も数える
    （{{stat:…}} と、形式 S の {{stat_name:…}}・{{stat_value:…}}・{{stat_year:…}}・
    {{stat_move:…}}・{{stat_src:…}}。どれも差し込まれて画面と読み上げに出る。設計 §6.2）。
    形式 S は、章の画面の文字（screen）の統計の記号も数える（語りで数を読まずに、画面と説明欄に
    出す統計。確かめが済んでいるかも、出典も、読んだ統計と同じに見る）。「なぜ」の回の計算した数
    （{{num:…}}・{{val:…}}）は、式のもとの統計を数える（numbers は、企画の numbers を読んだ形。
    回の Resolver が持っている）。
    研究は段落の findings に加えて、語りの形式 S の研究の記号（{{finding_say:…}} など）も数える。
    事実は段落の facts に加えて、章の画面の文字（screen）の {{fact:…}} も数える（物語の章で語らずに
    画面に出す事実。形式 S）。story は語りのあらすじ・人物の状況の記号の ID（段3-4）。sayings は
    章のはじめに読む昔の人の言葉（名言の台帳）の ID、senjin は語りで話した昔の人（先人の台帳）の
    ID。"""
    names = ("quotes", "sayings", "senjin", "stats", "facts", "refs", "findings", "story")
    out: dict[str, list[str]] = {k: [] for k in names}

    def add(key: str, ids: list[str]) -> None:
        for i in ids:
            if i and i not in out[key]:
                out[key].append(i)

    def add_stats(text: str) -> None:
        for kind, key in marks(text):
            if kind in STAT_KINDS:
                add("stats", [key])
            elif kind in NUMBER_KINDS:
                add("stats", ledger_keys(key, numbers or {}))

    for ch in script["chapters"]:
        add_stats(ch.get("title") or "")
        for seg in ch["segments"]:
            visual = seg.get("visual") or {}
            if seg["kind"] == "quote" and visual.get("ref"):
                add("sayings" if is_saying(seg) else "quotes", [visual["ref"]])
            if seg["kind"] == "stat" and visual.get("ref"):
                add("stats", [visual["ref"]])
            add_stats(seg.get("text") or "")
            add("facts", list(seg.get("facts") or []))
            add("refs", list(seg.get("refs") or []))
            add("findings", list(seg.get("findings") or []))
            says = marks(seg.get("text") or "")
            add("findings", [key for kind, key in says if kind in FINDING_SAY_KINDS])
            add("story", [key for kind, key in says if kind in STORY_KINDS])
            add("senjin", [key for kind, key in says if kind in SENJIN_KINDS])
        for item in ch.get("screen") or []:
            shown = marks(item.get("text") or "")
            add_stats(item.get("text") or "")
            add("facts", [key.partition(".")[0].strip() for kind, key in shown if kind == "fact"])
    return out


NUMBER_PLACEHOLDERS = ("{{stat:", "{{finding")
# 形式 S の記号は {{stat_name:… など（R7）。{{num:…}}・{{val:…}} は「なぜ」の回の言いかえた数
S_NUMBER_PLACEHOLDERS = ("{{stat", "{{finding", "{{num:", "{{val:")


def _hook(script: dict[str, Any], resolver: Resolver) -> str:
    """①つかみ：冒頭の章の最初の語りの、最初の1〜2文（検査を通った文）。

    統計・研究の記号が入った語りは使わない（説明欄に調査の数値を書かない。D-036）。
    形式 S の記号は {{stat_name:…}} のように {{stat や {{finding で始まる（R7）。
    名言から始まる回は、その言葉を頭に付ける（次の語りは「誰の言葉か」なので）。最近の人の言葉（引用の
    行）は、動画を見せるための看板にしないので、言葉と「誰の言葉か」の段落をとばす。
    """
    numbers = S_NUMBER_PLACEHOLDERS if script.get("format") == "S" else NUMBER_PLACEHOLDERS
    lead = ""
    for ch in script["chapters"]:
        for seg in ch["segments"]:
            if is_saying(seg):
                row = resolver.sayings.get(marks(seg["text"])[0][1])
                if row and row.quoted:
                    numbers = (*numbers, "{{saying_about:")
                else:
                    lead = f"「{resolver.resolve(seg['text'])}」"
            if seg["kind"] == "narration" and not any(p in seg["text"] for p in numbers):
                return lead + "".join(split_sentences(resolver.resolve(seg["text"]))[:2])
        break
    return ""


def kit_input(
    script: dict[str, Any],
    resolver: Resolver,
    *,
    fact_sources: dict[str, list[dict[str, Any]]],
    credits: list[str],
    hashtags: list[str],
    channel_name: str = "",
    books: list[dict[str, str]] | None = None,
    source_renderings: dict[str, dict[str, Any]] | None = None,
    publishers: Publishers | None = None,
    question: str = "",
) -> KitInput:
    """説明欄の材料。question は「なぜ」の回の問い（あれば、悩みの代わりに約束の行に入れる）。

    publishers：民間の調査の発行元の一覧（出典の決まった形・足す文。_data_lines）。

    source_renderings：古典の一節（canon。M8b）の画面の原文がどの版のものか（候補の source_id →
    renderings の行。ref_credit・ref_url・ref_pid・locator）。底本と URL の代わりに出す（R7）。
    """
    source_renderings = source_renderings or {}
    ids = used_ids(script, resolver.numbers)
    cands = [resolver.candidates[c] for c in ids["quotes"] if c in resolver.candidates]
    worry = next(iter(resolver.worries.values()), "")
    said = [resolver.sayings[m] for m in ids["sayings"] if m in resolver.sayings]
    old = [m for m in said if not m.quoted]
    promise = promise_line(
        question or worry,
        stats=bool(ids["stats"]),
        classics=bool(cands or old),
        kind="疑問" if question else "悩み",
    )

    classics: list[ClassicSource] = []
    seen_works: set[str] = set()
    labels = {}
    for _, seg in _segments(script):
        ref = (seg.get("visual") or {}).get("ref")
        if ref and (seg.get("translation") or {}).get("label"):
            labels[ref] = seg["translation"]["label"]
    for cid in ids["quotes"]:
        c = resolver.candidates.get(cid)
        if c is None:
            continue
        key = f"{c.get('work_id')}|{c.get('section')}"
        if key in seen_works:
            continue
        seen_works.add(key)
        base_book, url = c.get("base_book") or "", c.get("url") or ""
        r = source_renderings.get(c.get("source_id") or "")
        if r is not None:
            # 古典の一節：画面の原文の版（「國譯漢文大成」など）とその場所・URL
            parts = (r.get("ref_credit") or "", r.get("locator") or "")
            base_book = "　".join(x for x in parts if x)
            url = r.get("ref_url") or (
                f"https://dl.ndl.go.jp/pid/{r['ref_pid']}" if r.get("ref_pid") else ""
            )
        classics.append(
            ClassicSource(
                title=c["title"],
                authors=author_label(c),
                translator=translator_label(c),
                section=short_section(c.get("section") or ""),
                base_book=base_book,
                url=url,
                license=c.get("license") or "",
                label=labels.get(cid, ""),
            )
        )

    for m in old:
        book = ClassicSource(
            title=m.source_title,
            authors=m.author_ja,
            translator=m.translator_ja,
            base_book=m.base_book,
            url=m.source_url,
            license=m.license,
        )
        same = next((c for c in classics if replace(c, place="") == book), None)
        if same is None:
            classics.append(replace(book, place=m.source_where))
        elif m.source_where not in same.place.split("・"):  # 同じ作品は 1 行に、場所を並べる
            same.place = "・".join(x for x in (same.place, m.source_where) if x)

    data_sources = _data_lines(script, resolver, ids["stats"], publishers)
    for fid in ids["findings"]:
        f = resolver.findings.get(fid) or {}
        # 説明欄には書誌（著者 (年). 題. 雑誌, 巻(号). DOI）。語りの言い方（〇〇大学の研究）ではない
        label = f.get("citation") or f.get("source_label") or ""
        if label and label not in data_sources:
            data_sources.append(label)

    background: list[str] = []
    for fid in ids["facts"]:
        for src in fact_sources.get(fid, []):
            if src.get("role") != "confirm" or src.get("kind") == "wikipedia":
                continue  # ウィキペディアは手がかりだけ（R2）
            # クレジット（CC BY の資料は決まった書き方）とライセンス（R7）
            head = src.get("credit") or src.get("title") or ""
            lic = src.get("license") or ""
            if lic in ("PD_JP", "PD"):
                lic = ""  # 保護期間満了の資料は書き方の決まりが無い
            parts = [head, src.get("locator") or "", src.get("url") or ""]
            if lic and lic not in head:
                parts.append(lic)
            line = "　".join(p for p in parts if p)
            if line and line not in background:
                background.append(line)
    for sid in ids["senjin"]:  # 語りで話した昔の人：元の本と場所・版（訳した人と年）・URL（R5・R7）
        if s := resolver.senjin.get(sid):
            line = "　".join(p for p in (s.source_ja, s.edition, s.source_url) if p)
            if line not in background:
                background.append(line)
    from koten.ref.store import ref_source_label

    for rid in ids["refs"]:
        r = resolver.refs.get(rid)
        if r is None:
            continue
        url = r.get("ref_url") or (
            f"https://dl.ndl.go.jp/pid/{r['ref_pid']}" if r.get("ref_pid") else ""
        )
        parts = [r.get("ref_credit") or ref_source_label(r), r.get("locator") or "", url]
        line = "　".join(p for p in parts if p)
        if line not in background:
            background.append(line)

    notices = [NOTICE_ALWAYS, NOTICE_ADVICE]
    if note := data_notice(stats=bool(ids["stats"]), findings=bool(ids["findings"])):
        notices.append(note)
    # グラフを描いた回だけ（形式 S は画面の文字の層から実際に描くグラフ。A〜D は visual が chart）
    if _charted_series(script, resolver) or _graph_stats(script, resolver):
        notices.append(NOTICE_CHART)
    if ids["refs"]:
        notices.append(NOTICE_REFS)

    books = books or []
    amazon = (
        f"Amazonのアソシエイトとして、{channel_name}は適格販売により収入を得ています。"
        if books and channel_name
        else ""
    )
    return KitInput(
        episode_id=script["episode_id"],
        title=resolver.resolve(script.get("title") or ""),
        hook=_hook(script, resolver),
        promise=promise,
        classics=classics,
        quoted=[f"{m.source_ja}　{TRANSLATED}　{m.source_url}" for m in said if m.quoted],
        data_sources=data_sources,
        background_sources=background,
        books=books,
        amazon_notice=amazon,
        credits=[c for c in credits if c],
        notices=notices,
        # 問いかけ：検査を通った文。{{author:}}・{{title:}}・{{worry:}} は使ってよい（script_v5）
        question=resolver.resolve((script.get("comment_prompt") or "").strip()),
        hashtags=hashtags[:3],
        details=_details(script, resolver),
    )


def _details(script: dict[str, Any], resolver: Resolver) -> list[str]:
    """形式 S の「くわしい説明」：台本の説明欄の層の各行を差し込んだ文。出典の記号の行（{{source:）
    は入れない（R6）。同じ記号の行の繰り返しは台本の層（description_lines）が除いている。差し込んだ
    文が同じでも、研究ごとの調べた人・限界は消さない。頭の同じ統計は 1 行にまとめる（details）。
    A〜D は台本に層が無いので空。"""
    if script.get("format") != "S":
        return []
    raw = [x for x in script.get("description") or [] if "{{source:" not in x]
    return detail_lines(raw, resolver)


def _survey_head(s: dict[str, Any]) -> str:
    """系列の調査名と作成機関：「調査名」（作成機関）。"""
    publisher = str(s.get("publisher") or "").strip()
    head = f"「{str(s.get('survey') or '').strip()}」"
    return f"{head}（{publisher}）" if publisher else head


def _periods(s: dict[str, Any]) -> dict[str, str]:
    """系列の記号の期（年 → 期の言い方）。比べる2点は2つ。"""
    if s.get("kind") == "compare":
        pairs = [(s.get("year1"), s.get("period_label1")), (s.get("year2"), s.get("period_label2"))]
    else:
        pairs = [(s.get("year"), s.get("period_label"))]
    return {str(y or ""): str(label or "") for y, label in pairs if label}


def _charted_series(script: dict[str, Any], resolver: Resolver) -> list[dict[str, Any]]:
    """グラフになった統計の答え。形式 S は、画面の文字の層から実際に描くグラフ（s_card_specs と同じ
    段落）。A〜D は、visual が chart の段落の記号。"""
    if script.get("format") == "S":
        from koten.media.s_screens import s_chart_answers

        return s_chart_answers(script, resolver)
    out = []
    for _, seg in _segments(script):
        visual = seg.get("visual") or {}
        if visual.get("type") == "chart" and (s := resolver.stats.get(visual.get("ref") or "")):
            out.append(s)
    return out


def _graph_stats(script: dict[str, Any], resolver: Resolver) -> list[dict[str, Any]]:
    """いくつかの統計を 1 枚にまとめるグラフ（「なぜ」の回の折れ線・増減）に使った統計。"""
    if script.get("format") != "S":
        return []
    from koten.media.s_screens import s_graph_stats

    return s_graph_stats(script, resolver)


def _made(s: dict[str, Any]) -> str:
    """グラフにした統計・割って作った統計の「…を加工して作成」。"""
    if s.get("kind") in SERIES_KINDS:
        return f"{_survey_head(s)}{MADE}"
    return f"{cite(s.get('survey') or s.get('label') or '', s.get('url') or '')}{MADE}"


def _data_lines(
    script: dict[str, Any],
    resolver: Resolver,
    used: list[str],
    publishers: Publishers | None = None,
) -> list[str]:
    """説明欄の「この動画で使った調査・データ」の統計の行（設計 §5.10・D-039）。

    - stats.csv の行：今の行「調査名（年）　URL」。国の調査は「調査名（役所の名前、年）　URL」
      （survey_publishers.cite）。民間の調査は頭に「民間の調査：」を付け、発行元の決まった
      出典の形・足す文があれば従う（survey_publishers.credit）
    - 系列：系列ごとに1行「「調査名」（作成機関）使った期　URL」。使った期は、その系列の記号の期
      （比べる2点は2つ）を年の順に「・」で、重ねない
    - グラフ（visual が chart）の段落で使った系列は、全部の行のあとに、はじめて使った順で
      「「調査名」（作成機関）を加工して作成」を、調査と作成機関の組ごとに1回。いくつかの統計を
      1 枚にまとめるグラフは、stats.csv の行も「調査名（役所の名前）を加工して作成」を1回
    - 割合の系列（source_kind が derived。元の数を割って作った数）は、グラフがあってもなくても、
      そのあとに同じ文を、使った順で（同じ調査と作成機関では2回書かない。設計 §6.10・D-039）

    同じ文の行は1つにする（同じ表の系列で、使った期も同じときなど。build_description も同じ行を
    重ねない）。"""
    answers = [(sid, resolver.stats[sid]) for sid in used if sid in resolver.stats]
    periods: dict[str, dict[str, str]] = {}
    for sid, s in answers:
        if s.get("kind") in SERIES_KINDS:
            periods.setdefault(parse_key(sid).ident, {}).update(_periods(s))
    lines: list[str] = []
    for sid, s in answers:
        if s.get("kind") in SERIES_KINDS:
            read = "・".join(label for _, label in sorted(periods[parse_key(sid).ident].items()))
            line = f"{_survey_head(s)}{read}　{s.get('url') or ''}".strip()
        else:
            url, y = s.get("url") or "", str(s.get("year") or "").strip().removesuffix("年")
            line = f"{cite(s.get('survey') or s.get('label') or '', url, y)}　{url}".strip()
        lines += [x for x in credit(s, line, publishers) if x not in lines]
    charted = [s for s in _charted_series(script, resolver) if s.get("kind") in SERIES_KINDS]
    divided = [
        s for _, s in answers if s.get("kind") in SERIES_KINDS and s.get("source_kind") == DERIVED
    ]
    made = [_made(s) for s in (*charted, *_graph_stats(script, resolver), *divided)]
    return list(dict.fromkeys([*lines, *made]))


def s_chapter_ranges(script: dict[str, Any], tolerance: float) -> dict[str, tuple[float, float]]:
    """形式 S の章の長さの目安（G7 の注）。target_sec が数なら ±tolerance、[下, 上] ならその 2 つ。
    台本の段（s_writer._seconds）と同じ目安。"""
    out: dict[str, tuple[float, float]] = {}
    for ch in script["chapters"]:
        sec = ch.get("target_sec")
        if sec is None:
            continue
        if isinstance(sec, list | tuple):
            out[ch["chapter_id"]] = (float(sec[0]), float(sec[1]))
        else:
            out[ch["chapter_id"]] = (sec * (1 - tolerance), sec * (1 + tolerance))
    return out


def chapter_ranges(
    script: dict[str, Any], formats: dict[str, Any]
) -> dict[str, tuple[float, float]]:
    """G7 の章の長さの範囲。formats.yaml の役ごとの target_sec。背景の事実・語釈・研究が付いた章は、
    上の端に fact_sec・def_sec・finding_sec（研究1件ごと）の上の端を足す（長くなってよい。
    短くなるのは止めない）。
    役が formats.yaml に無い章は入れない。"""
    fmt = formats.get(script.get("format") or "", {})
    by_role = {c["role"]: c for c in fmt.get("chapters", [])}
    out: dict[str, tuple[float, float]] = {}
    for ch in script["chapters"]:
        conf = by_role.get(ch.get("role"))
        if conf is None:
            continue
        lo, hi = (float(x) for x in conf["target_sec"])
        has_facts = any(seg.get("facts") for seg in ch["segments"])
        has_refs = any(seg.get("refs") for seg in ch["segments"])
        if has_facts and conf.get("fact_sec"):
            hi += float(conf["fact_sec"][1])
        if has_refs:
            hi += float((conf.get("def_sec") or [20, 30])[1])  # 企画（planner.ref_sec）と同じ既定
        # 研究の一文と限界は台帳の決まった文で、書き手が短くできないので、使った研究の数だけ足す。
        # 研究の章（形式A）は、もともと研究を読む章の長さなので足さない
        findings = {f for seg in ch["segments"] for f in seg.get("findings") or []}
        if findings and ch.get("role") != "research":
            hi += len(findings) * float((conf.get("finding_sec") or FINDING_SEC)[1])
        out[ch["chapter_id"]] = (lo, hi)
    return out
