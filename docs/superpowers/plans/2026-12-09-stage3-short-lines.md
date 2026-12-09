# 段3-1 短い言い方の台帳 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 研究の短い一文と画面の要点・数字の短い言い方・昔の人の「どんな人か」の一文を、Claude の下書き → 別の AI の確かめ → オーナーがスマホで確かめた行だけ、という流れで台帳に入れ、回に要る行のうち足りないものを Mac で書き出せるようにする。

**Architecture:** 新しい小さな台帳 config/short_lines.csv（`koten.shortlines`）を、研究・統計の系列・単独の統計・先人の 4 つの台帳の「隣の台帳」として作る。行は `種類:元の行の ID` で元の行を指し、元の行の文の指紋（ref_sha）を持つので、元の行が変わると使えなくなる。行が入るのは確かめのページでオーナーが「合っている」を押したときだけ（先人の台帳と同じ）。`koten short todo --episode latest` が、回の企画から要る行を数え、無い行・確かめ直しの行を docs/checks に書き出す。

**Tech Stack:** Python 3.12・typer・pytest・Playwright（確かめのページのテスト）。新しい依存は入れない。

**Spec:** docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md の §8 の頭（「2026-12-09 見本で決めたこと」と「2026-12-09 段3 の作り」）。決めの記録は docs/decisions.md「2026-12-09 オーナーの返事（物語・長さ・段3 の作り）と、見本の 3 版」。

## 段3 の全体の並び（この計画は 1 つ目）

段3 は大きいので、別々に試せる計画に分ける（どれも設計 §8 の頭に従う）。2 つ目からは、前の計画が済んでから詳しく書く。

1. **段3-1 短い言い方の台帳**（この計画）：台帳・確かめのカード・足りない行の書き出し・W0007 の分の下書き。
2. **段3-2 台本 v6（3 つの層）**：書き手が語り・画面の文字・説明欄を書く。数字・研究の短い一文・先人の行いと「どんな人か」・問い・答え・提案・物語の原文は記号でプログラムが入れ、AI はつなぎと例え話だけ。検査（入れた文の外の数字・研究／例え話の中の統計に紛らわしい数字／提案に無い行い／効き目の約束）と判定役。オーナーが確かめた短い言い方が足りなければ台本を作らない。
3. **段3-3 画面と説明欄**（M6）：画面の文字の層を画面に、説明欄の層を説明欄に。数字の画面は 1 つ 8 秒以上（読み上げが長ければ読み終わるまで）。「例え話の人物です」の画面。
4. **段3-4 物語の章の材料**（設計 §7。あらすじ・人物の状況・本の背景の事実）：3 版への答え（物語の形）で中身を決める。
5. **段3-5 対処法の部分の数**：3 版への答え（「家に帰ってから」の部分を足すか）で決める。足すなら企画が 3 つ目の的を選ぶ。
6. **受け入れ**：Mac で W0007 を台本・音声・画面まで作り、オーナーが聞く（設計 §11）。

## Global Constraints

- オーナーが確かめていない短い言い方は、台本で使わない（「回で使う前にオーナーがスマホのページで確かめる」。AI が確かめただけの段は作らない。先人の台帳と同じ）。台帳に入るのは、確かめのページでオーナーが「合っている」を押した行だけ。`sources merge --accept-rest` は短い言い方の行を入れない。
- 読み込みは全部か何もしないか：問題が 1 つでもあれば、全部の問題を 1 つの `ShortLinesError` にして止める。
- 元の行が変わったら（ref_sha が今の元の行の指紋と違う）、その行は使えない（読み込みは止めず、「確かめ直し」として数える）。オーナーの印（checked_sha）は、短い言い方の文・出典・ref_sha が変わると外れる。
- 研究の短い一文：である調・20〜90 字・「。」で終える・効き目の言葉（EFFECT_WORDS）と除外カテゴリの言葉を書かない・「」『』を書かない・数字は元の行（claim_ja・population_ja・limits_ja）にある数字だけ。
- 研究の画面の要点：調べた人の要点は 40 字まで、限界の要点は 80 字まで（「・」でつないでよい）。です・ますで終えない・「。」で終えない・数字は元の行にある数字だけ。
- 数字の短い言い方（系列・単独の統計）：40 字まで・名詞の形（「。」で終えない）・です・ますを書かない・増え方の言葉（増え・減っ・上が・下が・高ま・低下・上昇・減少・増加）を書かない・数字は元の行の label にある数字だけ。
- 昔の人の「どんな人か」：60 字まで・である調・「。」で終える・効き目と研究・調査の言葉（RESEARCH_WORDS）と除外カテゴリの言葉を書かない・出典の URL と確かめた場所（evidence、200 字まで）が要る・ウィキペディアは出典にも evidence にも使わない（SPEC R2。`koten.senjin.wikipedia_problems` を使う）。
- 下書きは docs/research/*-source-drafts.json の `short` の部分に書く（今の `collect_drafts`・`sources page`・`sources merge` の流れに乗せる）。
- 数字や研究の文は、ここでも LLM に作らせて台帳に入れない：短い言い方は Claude の下書きを人が確かめたものだけ（CLAUDE.md）。
- コマンドは `uv run pytest`・`uv run ruff check .`。`git add -A` は使わない（ファイルを名前で足す）。
- 文書・メッセージ・コメントは日本語。

## Review Focus

1. 元の研究の行の文（claim_ja など）をあとで直した：短い言い方の行は読み込みでは止まらず、「確かめ直し」になり、`short todo` に出る（Task 1 の `test_stale_when_base_changes`・Task 4 の `test_todo_lists_stale`）。
2. 下書きの `short` に、台帳に無い元の行（消えた研究の ID など）がある：ページを作るときに、どの行かを言って止まる（Task 2 の `test_page_refuses_unknown_ref`）。
3. 同じ元の行の短い言い方を言い直して下書きし直した：鍵が変わり、前に押した結果は新しい文に当たらない（Task 2 の `test_key_changes_with_text`）。
4. 「違う」を押した短い言い方・押していない短い言い方：台帳に入らない（`--accept-rest` でも）（Task 3 の `test_merge_only_tapped_ok` と `test_accept_rest_skips_short`）。
5. 回が使う統計の記号が、系列の記号（1 点・比べる 2 点）と単独の統計の記号の両方を含む：系列は series、単独は stat の行として 1 つずつ数え、同じ行を 2 度出さない（Task 4 の `test_needed_refs_dedup_kinds`）。

---
### Task 1: 短い言い方の台帳（`koten.shortlines`）

**Files:**
- Create: `src/koten/shortlines.py`
- Test: `tests/test_shortlines.py`

**Interfaces:**
- Consumes: `koten.facts.store.text_sha`・`koten.db.HUMAN_CHECKER`・`koten.findings.read_blocked`（と `FINDINGS_FILE`）・`koten.plan.targets.EFFECT_WORDS / RESEARCH_WORDS / POLITE_END`・`koten.worries.master.keyword_block`・`koten.senjin.wikipedia_problems / SENJIN_FILE`・`koten.stats.series.read_series_rows`。
- Produces（Task 2〜4 と段3-2 が使う）：
  - `SHORT_FILE = "short_lines.csv"`
  - `SHORT_COLUMNS = ("short_id", "kind", "ref_id", "say_ja", "pop_point_ja", "limits_point_ja", "who_ja", "source_url", "source_where", "evidence", "ref_sha", "status", "checked_by", "checked_at", "checked_sha", "note")`
  - `KINDS = ("finding", "series", "stat", "senjin")`・`KIND_JA = {"finding": "研究の短い言い方", "series": "数字の短い言い方", "stat": "数字の短い言い方", "senjin": "昔の人の「どんな人か」"}`
  - `TEXT_FIELDS = {"finding": ("say_ja", "pop_point_ja", "limits_point_ja"), "series": ("say_ja",), "stat": ("say_ja",), "senjin": ("who_ja", "source_url", "source_where", "evidence")}`（その種類で書く欄。ほかの欄は空でなければ問題）
  - `class ShortLinesError(ValueError)`
  - `@dataclass(frozen=True) class ShortLine`（SHORT_COLUMNS と同じ名前の str の欄）。`def owner_ok(self) -> bool`：status が verified・checked_by が `HUMAN_CHECKER`・checked_sha が `short_sha(self)`。
  - `def short_id(kind: str, ref_id: str) -> str` → `f"{kind}:{ref_id}"`
  - `def short_sha(s: ShortLine) -> str`：`status`・`checked_by`・`checked_at`・`checked_sha`・`note` を除いた欄の JSON（sort_keys）の `text_sha`。
  - `def base_rows(config_dir: Path) -> dict[str, dict[str, str]]`：`short_id` → 元の行（findings.csv・stat_series.csv・stats.csv・senjin.csv を CSV のまま読む。無いファイルは空）。
  - `def base_text(kind: str, row: Mapping[str, str]) -> str`：元の行のうち、短い言い方が言い直す文。finding＝claim_ja・population_ja・limits_ja、series・stat＝label・unit、senjin＝person_ja・text_ja・source_url を、この順に JSON（ensure_ascii=False）の配列にした文字列。
  - `def ref_sha_of(kind: str, row: Mapping[str, str]) -> str` → `text_sha(base_text(kind, row))`
  - `def short_problems(v: Mapping[str, str], *, base: Mapping[str, str] | None, blocked: dict[str, list[str]]) -> list[str]`：1 行の問題（下書きにも台帳にも使う。base は元の行で、無ければ「元の行が無い」）。
  - `def read_short_lines(config_dir: Path) -> list[ShortLine]`：全部か何もしないか。ファイルが無ければ `[]`。
  - `def usable_lines(config_dir: Path) -> dict[str, ShortLine]`：`owner_ok()` で、ref_sha が今の元の行の `ref_sha_of` と同じ行だけ（short_id → 行）。
  - `def line_state(s: ShortLine | None, base: Mapping[str, str] | None) -> str`：`"ok"`・`"missing"`（行が無い）・`"stale"`（元の行が変わった・印が外れた）・`"no_base"`（元の行が無い）。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_shortlines.py。tmp の config に findings.csv・stat_series.csv・stats.csv・senjin.csv を 1 行ずつ書く fixture `sconf` を作る。研究の元の行は claim_ja「その日の仕事をうまくやり終えたと思えなかった日ほど、その晩に仕事から気持ちを切り離しにくい傾向がありました」・population_ja「オランダの働く人86人」・limits_ja「5日間だけで、どちらが先かは分かっていません」）

```python
def test_owner_row_reads_and_is_usable(sconf):
    write_short(sconf, [owner_row(FINDING_ROW)])   # ref_sha と checked_sha を正しく付けた行
    rows = read_short_lines(sconf)
    assert rows[0].owner_ok() and "finding:FN-x" in usable_lines(sconf)

def test_stale_when_base_changes(sconf):            # Review Focus 1
    write_short(sconf, [owner_row(FINDING_ROW)])
    edit_finding(sconf, "FN-x", claim_ja="（直した文）")
    assert read_short_lines(sconf)[0].owner_ok()      # 読み込みは止めない
    assert usable_lines(sconf) == {}
    assert line_state(read_short_lines(sconf)[0], base_rows(sconf)["finding:FN-x"]) == "stale"

def test_edit_drops_owner_mark(sconf):
    row = owner_row(FINDING_ROW); row["say_ja"] = row["say_ja"].replace("傾向", "様子")
    write_short(sconf, [row])
    assert not read_short_lines(sconf)[0].owner_ok()

@pytest.mark.parametrize("patch, words", [
    ({"say_ja": "短い。"}, "20〜90字"),
    ({"say_ja": "切り離しにくい傾向がありました。"}, "です・ます"),
    ({"say_ja": "仕事をやり終えたと思えなかった日ほど、その晩に気持ちを切り離しにくく、効果があった。"}, "効き目"),
    ({"say_ja": "「仕事をやり終えたと思えなかった日」ほど、その晩に気持ちを切り離しにくかった。"}, "「」"),
    ({"say_ja": "120人の働く人では、やり終えたと思えなかった日ほど、その晩に切り離しにくかった。"}, "元の行に無い数字（120）"),
    ({"say_ja": "やり終えたと思えなかった日ほど、その晩に切り離しにくい傾向があった"}, "「。」で終える"),
    ({"pop_point_ja": "オランダの働く人86人に、5日間、毎晩、仕事のあとに尋ねた調査です"}, "40字まで"),
    ({"limits_point_ja": "どちらが先かは分からない。"}, "「。」で終えない"),
    ({"who_ja": "古代ローマの皇帝だ。"}, "who_ja は senjin の行だけ"),
])
def test_finding_row_problems(sconf, patch, words):
    write_short(sconf, [{**owner_row(FINDING_ROW), **patch}])
    with pytest.raises(ShortLinesError, match=re.escape(words)):
        read_short_lines(sconf)

@pytest.mark.parametrize("kind, patch, words", [
    ("series", {"say_ja": "週60時間以上働いた人の割合。"}, "名詞の形"),
    ("series", {"say_ja": "週60時間以上働いた人が減った割合"}, "増え方の言葉"),
    ("series", {"say_ja": "週70時間以上働いた人の割合"}, "元の行に無い数字（70）"),
    ("series", {"say_ja": "農業・林業以外の産業で働く15歳以上の雇われて働く人のうち週60時間以上働いた人の割合"}, "40字まで"),
    ("senjin", {"who_ja": "古代ローマの皇帝で、自分あての手記を書き続けた人だ。", "source_url": "https://ja.wikipedia.org/wiki/x"}, "ウィキペディア"),
    ("senjin", {"who_ja": "古代ローマの皇帝で、自分あての手記を書き続けた人だ。", "evidence": ""}, "evidence が空"),
    ("senjin", {"who_ja": "研究でも知られた皇帝だ。"}, "研究と調査の言葉"),
])
def test_other_kind_problems(sconf, kind, patch, words): ...

def test_whole_file_stops_and_lists_every_problem(sconf):
    write_short(sconf, [{**owner_row(FINDING_ROW), "say_ja": "短い。"}, {**owner_row(SERIES_ROW), "say_ja": "x。"}])
    with pytest.raises(ShortLinesError) as e:
        read_short_lines(sconf)
    assert "2行目" in str(e.value) and "3行目" in str(e.value)

def test_id_kind_ref_must_agree_and_be_unique(sconf): ...   # short_id が kind:ref_id でない・同じ short_id が 2 行・kind が KINDS に無い
def test_missing_base_is_a_problem(sconf): ...              # 元の行が無い short_id（"finding:FN-none"）は「元の行が無い」
def test_no_file_is_empty(tmp_path): assert read_short_lines(tmp_path) == []
def test_columns_must_match(sconf): ...                      # 列が SHORT_COLUMNS と違えば止める
```

- [ ] **Step 2: テストが落ちるのを確かめる**

Run: `uv run pytest tests/test_shortlines.py -q`
Expected: FAIL（`koten.shortlines` が無い）

- [ ] **Step 3: `src/koten/shortlines.py` を書く**

決まりは Global Constraints の数と言葉のとおり。数字の確かめは、文の中の数字の並び（`[0-9０-９]+(?:[.．][0-9０-９]+)?` を半角にしたもの）が、元の行の `base_text` の数字の並びに全部あること。増え方の言葉は `CHANGE_WORDS = ("増え", "減っ", "減り", "上が", "下が", "高ま", "低下", "上昇", "減少", "増加")`。senjin の行は `wikipedia_problems(source_url, evidence)` をそのまま使い、evidence は 200 字まで。checked_at は YYYY-MM-DD。status は `("verified", "draft")`。`read_short_lines` は列の名前が SHORT_COLUMNS と違えば止める・空の行は飛ばす・問題を「N行目：…」で全部集めてから 1 つの例外にする（`koten.senjin.read_senjin` と同じ形）。

- [ ] **Step 4: テストが通るのを確かめる**

Run: `uv run pytest tests/test_shortlines.py -q`
Expected: PASS

- [ ] **Step 5: コミット**

```bash
git add src/koten/shortlines.py tests/test_shortlines.py
git commit -m "短い言い方の台帳（config/short_lines.csv）の読み込みと決まり"
```

### Task 2: 確かめのページの「短い言い方」のカード

**Files:**
- Modify: `src/koten/sources/check.py`（`read_drafts`・`_ID_FIELDS`・`normalize_drafts` の部分の一覧に `short` を足す。`short_key`・`page_items` の short の項目）
- Modify: `src/koten/sources/page.html`（種類の説明の表に `short`、`cardShort`、押せる条件）
- Test: `tests/test_sources.py`・`tests/test_sources_page.py`

**Interfaces:**
- Consumes: Task 1 の `short_id`・`base_rows`・`base_text`・`short_problems`・`KIND_JA`・`TEXT_FIELDS`。
- Produces: `def short_key(d: dict[str, Any]) -> str`（`_key("short", kind, ref_id, say_ja, pop_point_ja, limits_point_ja, who_ja, source_url, source_where, evidence)`）。下書きの `short` の 1 行は `{"kind", "ref_id", "say_ja", "pop_point_ja", "limits_point_ja", "who_ja", "source_url", "source_where", "evidence", "check_note"}`（使わない欄は省いてよい）。`page_items(drafts, ..., config_dir: Path | None = None)` に引数を足し、short の項目は `{"k", "kind": "short", "short_kind", "id": short_id, "theme": KIND_JA[...], "base": [{"label", "text"}…], "say", "pop_point", "limits_point", "who", "url", "source_where", "evidence", "check_note", "f": {書く欄: 文}}`。`base` は今の台帳の元の行から（finding：元の文・調べた人・限界／series・stat：label と単位／senjin：人と行いの文）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_page_items_short_shows_base_and_texts(shconf):     # tests/test_sources.py
    items = page_items(_sh_drafts(SHORT_FINDING), config_dir=shconf)
    it = items[0]
    assert it["kind"] == "short" and it["id"] == "finding:FN-x"
    assert [b["label"] for b in it["base"]] == ["元の文", "調べた人", "限界"]
    assert it["say"] == SHORT_FINDING["say_ja"] and it["f"]["say_ja"] == SHORT_FINDING["say_ja"]

def test_page_refuses_unknown_ref(shconf):                  # Review Focus 2
    with pytest.raises(SourcesError, match="finding:FN-none"):
        page_items(_sh_drafts({**SHORT_FINDING, "ref_id": "FN-none"}), config_dir=shconf)

def test_page_refuses_draft_with_problems(shconf):         # 決まりに合わない下書きはページに出さない
    with pytest.raises(SourcesError, match="です・ます"):
        page_items(_sh_drafts({**SHORT_FINDING, "say_ja": "切り離しにくい傾向がありました。"}), config_dir=shconf)

def test_key_changes_with_text():                           # Review Focus 3
    assert short_key(SHORT_FINDING) != short_key({**SHORT_FINDING, "say_ja": SHORT_FINDING["say_ja"].replace("晩", "夜")})

def test_short_card_needs_the_compare_tick(browser, conf, tmp_path):   # tests/test_sources_page.py
    # 「元の文と比べ、言っていないことを足していない・大事な断りを落としていないと確かめた」に
    # チェックを入れるまで「合っている」を押せない。senjin の「どんな人か」は「出典を開いて確かめた」も要る
```

- [ ] **Step 2: テストが落ちるのを確かめる**

Run: `uv run pytest tests/test_sources.py -k short -q` と `uv run pytest tests/test_sources_page.py -k short -q`
Expected: FAIL

- [ ] **Step 3: 作る**

`page_items` は short の項目を作るときに `short_problems(d, base=..., blocked=read_blocked(config_dir))` を通し、問題があれば `SourcesError`（どの short_id か・問題）にする。カードの文：種類（KIND_JA）｜short_id、「元の行（今の台帳）」、「台本に入る形」、senjin は「出典を開く」と確かめた場所、見直し役のメモ、チェック「元の文と比べ、言っていないことを足していない・大事な断りを落としていないと確かめた」（senjin は「出典の本文で確かめた」も）、「言い方を直す」の入力（その種類の TEXT_FIELDS の文の欄だけ）。`build_page` にも `config_dir: Path | None = None` を足して `page_items` に渡し、`sources page` の CLI（`--drafts`・`--todo` のどちらも）は settings の config_dir を渡す。`config_dir` が None で short の行がある下書きは `SourcesError`（元の行が読めないため）。

- [ ] **Step 4: テストが通るのを確かめる**

Run: `uv run pytest tests/test_sources.py tests/test_sources_page.py -q`
Expected: PASS（前からのテストも）

- [ ] **Step 5: コミット**

```bash
git add src/koten/sources/check.py src/koten/sources/page.html src/koten/cli.py tests/test_sources.py tests/test_sources_page.py
git commit -m "確かめのページに「短い言い方」のカードを足す"
```

### Task 3: 押した結果を短い言い方の台帳に書く（`sources merge`）

**Files:**
- Modify: `src/koten/sources/check.py`（`MergeResult.short_added`・`merge_checks` の short・`_short_row`・`_short_text`・`collect_drafts` の部分に `short`）
- Modify: `src/koten/cli.py`（`sources merge` の報告の行に「短い言い方 N 件」）
- Test: `tests/test_sources.py`

**Interfaces:**
- Consumes: Task 1 の `ShortLine`・`short_sha`・`ref_sha_of`・`read_short_lines`・`SHORT_COLUMNS`・`SHORT_FILE`、Task 2 の `short_key`。
- Produces: `MergeResult.short_added: list[str]`（short_id）。台帳の行は「合っている」を押し、チェックが入った行だけ：status `verified`・checked_by `HUMAN_CHECKER`・checked_at（押した日、東京）・ref_sha（今の元の行の `ref_sha_of`）・checked_sha（`short_sha`）・note（押したときのメモ）。直した文（fix）があればそれを書く。同じ short_id は置き換え、ほかの行は残す。書く前に、足したあとの全部を `read_short_lines` で確かめ、問題があれば何も書かない（`_senjin_text` と同じ形）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_short_ok_becomes_owner_row(shconf):
    res = merge_checks(_sh_drafts(SHORT_FINDING), {short_key(SHORT_FINDING): _sh_tap()}, shconf)
    row = read_short_lines(shconf)[0]
    assert res.short_added == ["finding:FN-x"] and row.owner_ok() and "finding:FN-x" in usable_lines(shconf)

def test_short_fix_text_is_written_and_hashed(shconf): ...
def test_short_needs_the_compare_tick(shconf): ...          # チェックが無ければ skipped に入り、書かない
def test_merge_only_tapped_ok(shconf):                     # Review Focus 4
    res = merge_checks(_sh_drafts(SHORT_FINDING), {short_key(SHORT_FINDING): {"v": "ng", "at": 1}}, shconf)
    assert res.rejected == ["finding:FN-x"] and not (shconf / "short_lines.csv").exists()

def test_accept_rest_skips_short(shconf):                   # Review Focus 4
    res = merge_checks(_sh_drafts(SHORT_FINDING), {}, shconf, accept_rest=True)
    assert res.short_added == [] and res.unchecked == 1 and not (shconf / "short_lines.csv").exists()

def test_short_replaces_same_id_and_keeps_others(shconf): ...
def test_bad_short_writes_no_ledger(shconf): ...            # 直した文が決まりに合わなければ、何も書かない
def test_short_from_todo_page(shconf): ...                  # `--todo` の流れ（Task 4 のファイル）でも同じく書ける
```

- [ ] **Step 2: テストが落ちるのを確かめる**

Run: `uv run pytest tests/test_sources.py -k short -q`
Expected: FAIL

- [ ] **Step 3: 作る**（`merge_checks` の senjin の扱いに並べる。`--accept-rest` は short を数えるが書かない）

- [ ] **Step 4: テストが通るのを確かめる**

Run: `uv run pytest tests/test_sources.py -q`
Expected: PASS

- [ ] **Step 5: コミット**

```bash
git add src/koten/sources/check.py src/koten/cli.py tests/test_sources.py
git commit -m "押した短い言い方だけを config/short_lines.csv に書く"
```

### Task 4: 回に要る短い言い方を書き出す（`koten short todo`）

**Files:**
- Modify: `src/koten/shortlines.py`（`needed_refs`・`short_todo`）
- Modify: `src/koten/cli.py`（`short` の Typer と `short todo`）
- Modify: `src/koten/sources/check.py`（`todo_drafts` が todo の `short` を読み、今の台帳の元の行と、下書き（あれば）の短い言い方を項目にする）
- Test: `tests/test_shortlines.py`・`tests/test_sources.py`・`tests/test_cli_short.py`

**Interfaces:**
- Consumes: Task 1 の `base_rows`・`read_short_lines`・`line_state`・`short_id`、`koten.stats.keys.parse_key`（`StatKey.kind` が `"stat"` なら stats.csv の行、`"point"`・`"compare"` なら系列 `StatKey.ident`）、企画の JSON（episodes.plan_json。章の `stat_ids`・`finding_ids`・`senjin_id`）。
- Produces:
  - `def needed_refs(plan: Mapping[str, Any]) -> list[tuple[str, str]]`：章の順・章の中の順に、`("series", 系列の ID)`・`("stat", stat_id)`・`("finding", finding_id)`・`("senjin", senjin_id)`。同じものは 1 度だけ。章に無い欄・None は飛ばす（版 1.4 の企画も読める）。
  - `def short_todo(plan: Mapping[str, Any], config_dir: Path) -> list[dict[str, str]]`：要る行のうち、`line_state` が ok でないもの `{"short_id", "kind", "ref_id", "state"}`（state は missing・stale・no_base）。
  - CLI：`koten short todo --episode latest [--out PATH]`。足りない行があれば docs/checks/<回>-short.json に `{"episode_id", "made", "short": [...]}` を書き、「Claude に『この回の短い言い方を下書きして』と伝える」と出す。無ければ「この回の短い言い方は、どれもオーナーが確かめ済みです」。元の行が無い（no_base）ものがあれば赤で出して止める（git pull を勧める）。
  - `todo_drafts` は todo の `short`（short_id の並び）を読み、下書き（`collect_drafts` の short）にその short_id があれば項目にする。下書きに無い short_id は「まだ下書きが無い」として SourcesError（Claude が下書きしてからページを作る）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_needed_refs_dedup_kinds():                        # Review Focus 5
    plan = {"chapters": [
        {"role": "stats_now", "stat_ids": ["lfs_long_hours@2025", "anzen_r7_amount"]},
        {"role": "stats_past", "stat_ids": ["lfs_long_hours@2018~2025"]},
        {"role": "study", "finding_ids": ["FN-a"]},
        {"role": "coping_work", "finding_ids": [], "senjin_id": "SJ-x"},
        {"role": "coping", "finding_ids": ["FN-b"], "senjin_id": None},
        {"role": "story", "candidate_ids": ["c1"]},
    ]}
    assert needed_refs(plan) == [("series", "lfs_long_hours"), ("stat", "anzen_r7_amount"),
                                 ("finding", "FN-a"), ("senjin", "SJ-x"), ("finding", "FN-b")]

def test_todo_lists_missing_and_stale(sconf):              # Review Focus 1
    write_short(sconf, [owner_row(FINDING_ROW)])
    edit_finding(sconf, "FN-x", claim_ja="（直した文）")
    got = short_todo({"chapters": [{"role": "study", "finding_ids": ["FN-x"]},
                                    {"role": "coping", "finding_ids": [], "senjin_id": "SJ-x"}]}, sconf)
    assert [(g["short_id"], g["state"]) for g in got] == [("finding:FN-x", "stale"), ("senjin:SJ-x", "missing")]

def test_cli_short_todo_writes_file(...):                   # tests/test_cli_short.py。SSD に企画だけの回（planned）を作り、
    # `short todo --episode latest --out tmp/x.json` で short の並びが書かれる。全部 ok なら書かずに「確かめ済み」

def test_todo_page_has_short_items(shconf): ...             # tests/test_sources.py：todo の short と下書きから項目ができる
def test_todo_page_refuses_short_without_draft(shconf): ... # 下書きの無い short_id は止める
```

- [ ] **Step 2: テストが落ちるのを確かめる**

Run: `uv run pytest tests/test_shortlines.py tests/test_cli_short.py tests/test_sources.py -k "todo or needed" -q`
Expected: FAIL

- [ ] **Step 3: 作る**（CLI は `sources todo` と同じ形。回の企画は `SELECT plan_json FROM episodes WHERE episode_id = ?` で読む。SSD だけを読む）

- [ ] **Step 4: テストが通るのを確かめる**

Run: `uv run pytest -q`
Expected: PASS（全部）

- [ ] **Step 5: コミット**

```bash
git add src/koten/shortlines.py src/koten/cli.py src/koten/sources/check.py tests/test_shortlines.py tests/test_cli_short.py tests/test_sources.py
git commit -m "回に要る短い言い方を書き出す（koten short todo）"
```

### Task 5: 文書と決まり

**Files:**
- Create: `docs/short_lines.md`（台帳の列・種類ごとの書き方と決まり・流れ：Mac で `short todo` → push → Claude が下書き（調べ役）と見直し（見直し役）→ `sources page --todo` → オーナーが押す → `sources merge --todo … --from …` → push）
- Modify: `docs/sources_check.md`（「短い言い方」のカード）・`CLAUDE.md`（よく使うコマンドに `koten short todo`。「絶対に守ること」の研究の行の「（短い一文と要点の欄は段3 で足す…）」を「短い一文と要点は短い言い方の台帳 config/short_lines.csv の、オーナーが確かめた行」に）・`docs/decisions.md`（裁き：別の台帳にした理由・AI が確かめただけの段を作らない理由）
- Test: なし（文書）。`uv run pytest -q` と `uv run ruff check .` が通ること。

- [ ] **Step 1: 文書を書く**（どれも一般の言葉で。コマンドは `--episode latest` の形）
- [ ] **Step 2: 全部のテストと ruff**

Run: `uv run pytest -q && uv run ruff check .`
Expected: PASS・All checks passed

- [ ] **Step 3: コミット**

```bash
git add docs/short_lines.md docs/sources_check.md CLAUDE.md docs/decisions.md
git commit -m "短い言い方の台帳の文書と決まり"
```

### Task 6: W0007 の回に要る短い言い方の下書き（中身の作業。コードは書かない）

**Files:**
- Create: `docs/research/2026-12-09-short-source-drafts.json`（`{"made": "2026-12-09", "stats": [], "findings": [], "leads": [], "series": [], "senjin": [], "short": [...]}`）

W0007 の回（2 版・3 版の見本で使ったもの）の行：
- 研究（finding）：FN-task-accomplishment-2025・FN-self-coldness-stress-2018・FN-detachment-experiment-2020（と、W0007 の企画が study で選びうる仕事の量・時間のテーマの研究：FN-detachment-demands-2017・FN-detachment-offhours-2017・FN-unfinished-tasks-2017）
- 系列（series）：lfs_long_hours・lfs_long_hours_share・shuro_paid_leave・lfs_weekly_hours・anzen_strong_stress・anzen_stress_workload
- 単独の統計（stat）：anzen_r7_amount・anzen_r7_amount_20s
- 先人（senjin）：SJ-marcus-meditations-4-p26・SJ-marcus-meditations-5-p9・SJ-franklin-errata・SJ-franklin-daily-scheme・SJ-seneca-pollio-tenth-hour

- [ ] **Step 1: 下書き役（サブエージェント）が下書きする**：研究は台帳の claim_ja・population_ja・limits_ja だけを見て、短い一文（見本の水色の文の形）と画面の要点を書く。系列・統計は label と単位だけを見て名詞の形の短い言い方を書く。先人は、ウィキペディア以外の資料（保護期間の切れた本の序文・出版社や大学・公的機関のページ。設計 §7.5 の使ってよい資料）を開いて「どんな人か」を書き、URL・場所・evidence を付ける。
- [ ] **Step 2: 見直し役（別のサブエージェント）が確かめる**：元の文に無いことを足していないか・大事な断りを落としていないか・先人は資料を開き直して書いてあるか。直した所と理由を check_note に書く。
- [ ] **Step 3: 決まりに通るのを確かめる**：`uv run python -c` で `koten.shortlines.short_problems` を全部の行に当て、問題が 0 件。
- [ ] **Step 4: 確かめのページを作り、アーティファクト「統計と研究の確かめ」に載せる**：`uv run koten sources page --drafts docs/research/2026-12-09-short-source-drafts.json`（W0007 の企画がまだクラウドに無いので、この回だけ `--drafts` で全部の行を出す）。
- [ ] **Step 5: コミット**

```bash
git add docs/research/2026-12-09-short-source-drafts.json
git commit -m "W0007 の回に要る短い言い方の下書き（調べ役と見直し役）"
```
