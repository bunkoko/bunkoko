# 段3-4 物語の章の材料 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 形式 S の物語の章に、作品のあらすじ（`{{synopsis:ID}}`）と一節の人物の状況（`{{scene:ID}}`）を、AI が本文から下書きし、別の AI が本文と照らし、オーナーがスマホで確かめた文として入れる。あわせて、背景の事実を AI が下書きし別の AI が確かめた行として台帳に入れ、回で使った事実・あらすじ・状況・的・この回の筋をオーナーがスマホで確かめるまで承認を止める。

**Architecture:** 新しいパッケージ `src/koten/story/` に、2 つの台帳（config/synopses.csv・scenes.csv）の読み書きと SSD の表（`koten story build`）、HDD の本文から材料を組む部品、shiyaku と同じ流れ（Opus の下書き → コードの確かめ → Sonnet の 1 文ずつの判定 → コードが結果を決める → 2 回まで書き直し）を置く。`koten story draft --episode latest`（Mac だけ）が企画の物語の作品と一節の行を作る。企画は行の ID と指紋を章に入れ、台本は 2 つの記号を物語の章でだけ使う。確かめのページには「事実」「あらすじ」「人物の状況」「的」「この回の筋」のカードを足し、`sources todo`・`sources merge`・承認の止めが同じ「回で使った行」を数える。

**Tech Stack:** Python 3.12・typer・pyarrow・SQLite・pytest。新しい依存は入れない。

**Spec:** docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md §7 (and the sections it cites)（§7.1〜§7.6。引く節：§6.1 物語の章・§6.5 物語を探す・§6.12 的の一覧・§8.2 台帳の文と「」・§8.3 story・§8.5 検査・§9 誰がどこで）。段3-2 で置き換わった §8 の決めは docs/superpowers/plans/2026-12-09-stage3-script-v6.md の「§8 の読み替え」に従う。

## 段3 の残りの並び

1. 段3-1 短い言い方の台帳：済み。
2. 段3-2 台本 v6：作った（Mac の確かめはまだ）。
3. **段3-4 物語の章の材料（この計画）**：設計 §7。あらすじ・人物の状況・背景の事実の AI の確かめと、回で使った行のスマホの確かめ・承認の止め。
4. 段3-3 画面と説明欄（M6）：この計画は音声・画面を作らない。3-3 が使う所は下の「段3-3 へ渡すもの」。
5. 受け入れ：Mac で W0007 を台本・音声・画面まで作り、オーナーが聞く（設計 §11）。

## §7 の行と作業（設計が黙っている所の決めを含む）

| 設計の決め | この計画での形（作業） |
|---|---|
| §7.1 synopses.csv・scenes.csv の列 | 列は設計のとおり。足す列：synopses に `work_id`・`windows`（区切りの数。カードに出す）・`checked_sha`、scenes に `candidate_id`・`work_id`・`checked_sha`（Claude の判断：§7.4 の work_id の表と、文が変わったら確かめを外す今の台帳の決まり）（作業 1） |
| §7.1 kind：NDC 913 は synopsis、ほかと canon は about | `ndc_kind(ndc) == "小説"`（NDC 9x3。913 を含む）は synopsis（作業 3。下の「設計の食い違い」2） |
| §7.1 status：draft／ai_checked／verified | draft＝判定を通っていない・オーナーが「違う」を押した（台本で使えない）。ai_checked＝コードの確かめと判定役を通った（使えるが承認を止める）。verified＝オーナーが「合っている」を押した（作業 1・8） |
| §7.2-1 行が無い・draft・sha が変わったものを作る | `rows_to_make`（作業 5） |
| §7.2-2 材料・［c番号］・30,000 字の区切り・前 6,000 字と後 300 字・古典 | `koten.story.material`（作業 3）。作品の終わりのチャンク（`ending_chunks`）は、あらすじの材料に入れない（Claude の判断：「結末は書かない」をコードで守る） |
| §7.2-3 Opus／Sonnet・判定役は区切りの本文をまるごと | `draft_row`（作業 4）。1 文の根拠は 1 つの区切りの中だけ（Claude の判断：判定役がいつも区切りまるごとで 1 文を照らせるように） |
| §7.2-4 コードの確かめ | `story_issues`・`support_issues`（作業 4） |
| §7.2-7 ClaudeCLILLM の大きさの確かめ | 作業 4 |
| §7.3 sources todo に synopses・scenes・カード・違う＋ひとこと | 作業 8。違うと押した行は draft に戻り、ひとことを `note` に「オーナー：…」で残し、次の `story draft` の書き直しに渡す |
| §7.3 forget-works --changed --apply で draft に戻す | 作業 5 |
| §7.3 この回の筋のカード・押すまで承認できない | 押した結果は新しい台帳 config/episode_checks.csv（Claude の判断：クラウドの merge が書け、Mac が git pull で読める所）（作業 8・9） |
| §7.3 同じ筋を script --show のいちばん上に（並びはカードと同じ） | `--show` の頭を `thesis_card` の行にする（dry-run は今の 4 行のまま）（作業 8）。review.html は段3-3 |
| §7.3 的のカード（§6.12） | 押した「合っている」は `accept_targets`（`koten targets accept` と同じ書き方）（作業 8） |
| §7.4 安全・SSD の表の work_id と issues | 作業 1（表）・作業 2（企画が外す。状況が安全でない一節も外す）・作業 4（書き手が「避けられない」と答えたら「安全：」） |
| §7.5 AI が確かめた事実 | facts.csv の `checked_by` が「AI（調べ役と見直し役）」の行（作業 7）。承認の止めは作業 9 |
| §7.6 受け入れ | 偽の LLM のテストは作業 1・4・7・9。クラウドと Mac の受け入れは作業 10 |
| §8.2・§8.3・§8.5 記号の置き方 | 作業 6。物語の章の並びは 12-09 の形（背景 → なぜ読むか → あらすじ → 人物の状況 → 原文 → 言い直し → 似ている所 → 私の考え） |

## 2026-12-10 オーナーの返事（この計画に入れた）

- 「1.はい。しかし⑧なども独立したOpusが判断して良いです」：スマホのカード（事実・あらすじ・人物の状況・的・この回の筋。作業 7・8）は、オーナーの代わりに**独立した Opus** が確かめてよい。
  - 独立した Opus は、クラウドの controller が新しく呼ぶサブエージェント（model opus）。その回の下書き・判定・調べ役・見直し役のどれにも関わっていないもの。
  - 押した印は checked_by「Claude（オーナーが任せた）」（`koten.shortlines.DELEGATED_CHECKER` と同じ文。短い言い方の任せた確かめと同じ印）。オーナーの印（「オーナー」）とは分けて残す。
  - 任せた確かめを通った行は、オーナーが押した行と同じく承認を止めない。
  - 独立した Opus が迷う行は押さずに残し、オーナーのページ（`sources page --todo`）に出す。
  - オーナーが押した印は、任せた確かめで上書きしない。オーナーが後から押せば、オーナーの印が上に来る。
  - 統計・研究・系列・短い言い方・先人（今の `sources todo` の部分）は、この計画では変えない。今までどおりオーナー（短い言い方は今の任せた確かめ）。任せた確かめの `merge` は、これらの部分の押しを入れない（`skipped`：「{ID}：統計・研究はオーナーが確かめる」）。（Claude の判断：「⑧なども」の「など」の範囲は、オーナーに別に確かめる）
- 「2.はい」：本文に出てくる実在の人の名前は、あらすじ・状況に書ける。本文に無い名前は、作者の名前でもコードが止める（作業 4 のとおり）。

## Global Constraints

- 1 回に 1 作品（2026-11-29 オーナー：物語は 1 つ）。作るのは、回が使う作品と一節の分だけ。
- text_ja は **である調**。synopsis・about は 2〜4 文で、synopsis は 200 字まで、about は 150 字まで。scenes は 1〜2 文・120 字まで。「」『』を使わない（§8.2：語りの文としてそのまま置く）。
- あらすじは、始まりの状況・主な人物・主な出来事まで。**結末は書かない**。about は、本の文から分かること（形・語り手・話題）だけ。成り立ち・作者・時代は書かない（それは事実の台帳。R6）。人物の状況は、誰が・どこで・直前に何があったか。一節を言い直さない。
- 下書きは Opus（`[llm.story_draft]`）、見直しは Sonnet（`[llm.story_judge]`）。同じモデルなら動かさない（D-023）。判定役は、その文が根拠にしたチャンクの区切りの本文をまるごと（30,000 字まで）見る。
- ウィキペディアは下書きにも判定にも渡さない（R2）。
- HDD を読むのは `koten story draft` だけ（Mac だけ。企画・台本・API の途中では動かない）。クラウドでは HDD を読むコマンドを動かさない。
- オーナーの確かめは、台本のあと・音声の前に 1 回、回で使った行だけ。文は直さない（違うなら draft に戻す）。事実・あらすじ・人物の状況・的・この回の筋は、オーナーの代わりに独立した Opus が確かめてよい（印は「Claude（オーナーが任せた）」。2026-12-10 オーナー）。
- AI が確かめただけの行（あらすじ・状況・事実・統計・研究）は台本で使ってよいが、承認を止める。止めが外れるのは、オーナーが押した行と、任せた確かめ（独立した Opus）を通った行（事実・あらすじ・状況・的・筋だけ）。
- issues に「安全：」で始まる問題が 1 つでもある作品は、企画が外す。
- 背景の事実の確かめに使ってよい資料：国・自治体・公的機関・記念館・文学館・大学・出版社の公式のページ、国立国会図書館のデータ、青空文庫の図書カード（底本・初出）、保護期間の切れた本文そのもの。使わない資料：ウィキペディアとその写し、コトバンクなど今の辞書・事典のウェブ版（S4）、今の本。カードには資料の文を写さない（写してよいのは、保護期間の切れた本文と、政府の資料だけ）。
- 権利判定（src/koten/license.py、SPEC §3 の R1〜R8）を緩めない・迂回しない。著作権のある今の辞書・訳・注釈書（S4）の本文は保存せず、AI に渡さず、書名を出さない。
- 外部サイトへのアクセスは必ず src/koten/net.py（レート制限とキャッシュ）を通す。
- 大きなデータは Git に入れない（台帳の evidence は 1 文に 160 字までの抜き出し 2 つまで）。
- 台帳の CSV は全部か何もしないかで読む（1 行でも決まりに合わなければ、行番号つきの問題を全部出して止める）。
- コマンドは `uv run pytest`・`uv run ruff check .`。`git add -A` は使わない（ファイルを名前で足す）。
- 文書・メッセージ・コメントは日本語。コードの名前は英語。

## Review Focus

1. 30,000 字を超える作品（W0007 の『虚構の春』もそうなる見込み）で、あらすじの 1 文が 2 つの区切りのチャンクを根拠にした・作品の終わりのチャンクや渡していない番号を根拠にした：判定役を呼ばずにコードの問題として書き直させ、区切りの一部だけで「合っている」としない（作業 4 の `test_support_across_windows_is_an_issue`・作業 3 の `test_long_work_is_cut_into_windows_without_the_ending`）。
2. オーナーがあらすじのカードで「違う＋ひとこと」を押した：行が draft に戻り、次の `koten script` は AI を呼ぶ前に止まって `story draft` を出し、`story draft` はひとことを書き直しに渡す（作業 8 の `test_merge_ng_synopsis_back_to_draft_with_note`・作業 6 の `test_draft_synopsis_stops_before_ai`・作業 5 の `test_story_draft_passes_owner_note`）。
3. ページを作ったあとで Mac が行を書き直し、オーナーが古いカードで「合っている」を押した：新しい文を verified にしない（鍵に文の指紋が入る。作業 8 の `test_stale_story_press_is_unknown`）。
4. 判定役が本文に無い抜き出し（作り話の引用）を根拠に返した：その文は根拠なしとして書き直させ、カードに作り話を出さない（作業 4 の `test_judge_evidence_not_in_text_is_unsupported`）。
5. クラウドの事実の下書きの出典がウィキペディアの写し・コトバンク、または出典の文を写した：merge が何も書かずに止める（作業 7 の `test_ai_fact_from_wikipedia_or_kotobank_is_refused`・`test_ai_fact_excerpt_only_from_pd_or_government`）。

---

### Task 1: あらすじ・人物の状況の台帳と `koten story build`

**Files:**
- Create: `src/koten/story/__init__.py`（空）・`src/koten/story/ledger.py`・`config/synopses.csv`・`config/scenes.csv`（見出しの行だけ）
- Modify: `src/koten/cli.py`（`story_app`：`build`・`list`）
- Test: `tests/test_story_ledger.py`（新規）

**Interfaces:**
- Consumes：`koten.facts.store.text_sha`・`koten.db.HUMAN_CHECKER`。
- Produces（作業 2〜9 が使う）：
  - `SYNOPSES_FILE = "synopses.csv"`・`SCENES_FILE = "scenes.csv"`
  - `SYNOPSIS_COLUMNS = ("synopsis_id", "work_id", "kind", "text_ja", "support", "evidence", "source_sha", "windows", "drafter", "judge", "status", "issues", "checked_by", "checked_at", "checked_sha", "note")`
  - `SCENE_COLUMNS = ("scene_id", "candidate_id", "work_id", "text_ja", "span", "span_sha", "support", "evidence", "drafter", "judge", "status", "issues", "checked_by", "checked_at", "checked_sha", "note")`
  - `STATUSES = ("draft", "ai_checked", "verified")`・`KINDS = ("synopsis", "about")`
  - `LIMITS = {"synopsis": (2, 4, 200), "about": (2, 4, 150), "scene": (1, 2, 120)}`（文の数の下・上、字数の上）
  - `SAFETY = "安全："`・`OWNER_NOTE = "オーナー："`・`ISSUE_SEP = "；"`（CSV と SSD の issues は「；」でつなぐ。今の `unsafe_story_works` のテストと同じ）
  - `def synopsis_id(work_id: str) -> str`（`"SY-" + work_id.replace(":", "-")`）・`def scene_id(candidate_id: str) -> str`（`"SC-"` + `:`・`#`・`/` を `-` に）
  - `@dataclass(frozen=True) class StoryRow`：`row_id: str`・`part: str`（"synopsis"／"scene"）・`work_id: str`・`candidate_id: str`（synopsis は ""）・`kind: str`（synopsis／about／scene）・`text_ja: str`・`support: list[list[int]]`・`evidence: list[list[str]]`・`source_sha: str`（scene は span_sha）・`span: str`（synopsis は ""）・`windows: int`（scene は 1）・`drafter: str`・`judge: str`・`status: str`・`issues: list[str]`・`checked_by: str`・`checked_at: str`・`checked_sha: str`・`note: str`。プロパティ：`text_sha`（`text_sha(text_ja)`）・`state`（status が verified でも checked_by がオーナーでない・checked_sha が text_sha と違えば "ai_checked"。ほかは status）・`unsafe`（issues のどれかが SAFETY で始まる）・`usable`（state が ai_checked か verified で、unsafe でない）・`owner_ok`（state が verified）・`empty`（text_ja が ""）
  - `class StoryError(ValueError)`
  - `def read_synopses(config_dir: Path) -> dict[str, StoryRow]`・`def read_scenes(config_dir: Path) -> dict[str, StoryRow]`：全部か何もしないか。問題の文は「synopses.csv {行}行目（{ID}）：…」。確かめること：見出しが列のとおり・ID が `synopsis_id(work_id)`／`scene_id(candidate_id)` と同じ・ID の重複・kind・status・support と evidence が JSON の「並びの並び」で、text_ja が空でなければ長さが文の数（`koten.script.gates.split_sentences`。関数の中で import する：作業 6 で script/data.py がこのモジュールを読むので、上で import すると data → ledger → gates → data の輪になる）と同じ・verified は checked_by がオーナーで checked_at が日付・draft でない行の text_ja が空なのは古典の一節の scene（candidate_id が `canon:` で始まる）だけ。ファイルが無ければ {}。
  - `def write_story(config_dir: Path, part: str, rows: Mapping[str, StoryRow]) -> None`：ID の順に、一時ファイルに書いてから置き換える（support・evidence は `json.dumps(..., ensure_ascii=False)`）。
  - `def build_story(conn: sqlite3.Connection, config_dir: Path) -> tuple[int, int]`：SSD の `synopses`・`scenes` の表を消して作り直し（このモジュールが持つ SCHEMA。列は CSV の列と `text_sha`。`synopses.work_id` と `issues` は今の `unsafe_story_works` がそのまま引く）、draft と安全の行も含めて全部入れる。返すのは行の数。
  - `def load_story(conn: sqlite3.Connection, ids: Iterable[str]) -> dict[str, StoryRow]`：両方の表から ID で引く（表が無ければ {}）。
- CLI：`koten story build`（「あらすじ {n}・人物の状況 {m} 行を SSD に入れました」）・`koten story list`（行ごとに ID・kind・state・文の頭 40 字・issues。verified でない行は「スマホで確かめる」、state と status が違う行は「確かめ直し」）。台帳が読めなければ赤で問題を出して exit 2。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_ids():
    assert synopsis_id("aozora:000289") == "SY-aozora-000289"
    assert scene_id("aozora:000289#6/q2") == "SC-aozora-000289-6-q2"
    assert scene_id("canon:lunyu:1.1") == "SC-canon-lunyu-1.1"

def test_read_and_states(tmp_path):            # ai_checked・verified・draft（安全）・古典の空の状況
    rows = read_synopses(cfg); scenes = read_scenes(cfg)
    assert rows["SY-aozora-101"].usable and not rows["SY-aozora-101"].owner_ok
    assert rows["SY-aozora-103"].unsafe and not rows["SY-aozora-103"].usable
    assert scenes["SC-canon-lunyu-1.1"].empty and scenes["SC-canon-lunyu-1.1"].usable

def test_verified_with_changed_text_is_ai_checked(tmp_path):
    assert read_synopses(cfg)["SY-aozora-101"].state == "ai_checked"   # checked_sha が古い

@pytest.mark.parametrize("cell,word", [("id", "ID"), ("status", "status"), ("support", "文の数"),
                                       ("checked_by", "オーナー"), ("dup", "重複"), ("empty", "空")])
def test_one_bad_row_stops_all(tmp_path, cell, word):
    with pytest.raises(StoryError, match=word) as e:
        read_synopses(cfg)
    assert "2行目" in str(e.value) or "3行目" in str(e.value)

def test_build_story_tables(s_env):
    assert build_story(conn, cfg) == (3, 2)
    assert unsafe_story_works(conn) == {"aozora:103"}
    assert set(load_story(conn, ["SY-aozora-101", "SC-aozora-101-2-q1"])) == {"SY-aozora-101", "SC-aozora-101-2-q1"}

def test_write_then_read_round_trip(tmp_path): ...

def test_cli_story_build_and_list(s_env): ...   # 「スマホで確かめる」が出る
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_story_ledger.py -q`
Expected: FAIL（`koten.story` が無い）

- [ ] **Step 3: `ledger.py`・cli.py・2 つの CSV（見出しだけ）を書く**

読み込みは `koten.shortlines` の `read_*` と同じ形（行ごとの問題を集め、最後にまとめて `StoryError`）。

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_story_ledger.py tests/test_story_search.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/story/__init__.py src/koten/story/ledger.py src/koten/cli.py config/synopses.csv config/scenes.csv tests/test_story_ledger.py
git commit -m "あらすじ・人物の状況の台帳と koten story build"
```

---

### Task 2: 企画が物語の章に ID と指紋を入れる

**Files:**
- Modify: `src/koten/plan/planner.py`（`_plan_s` の `synopses`・`scenes`、`_chapters_s` の story、`story_pick`、`unsafe_scene_candidates`・`story_ids_for`・`refresh_story` を足す）
- Modify: `src/koten/cli.py`（plan の dry-run の注）
- Test: `tests/test_plan_s.py`

**Interfaces:**
- Consumes：作業 1 の `synopsis_id`・`scene_id`・`load_story`・`StoryRow`。
- Produces（作業 5・6・8 が使う）：
  - `@dataclass(frozen=True) class StoryIds`：`synopsis_ids: list[str]`・`scene_ids: list[str]`・`synopses: dict[str, str]`・`scenes: dict[str, str]`（ID → 使える行なら `text_sha`、無い・使えない行なら ""）・`notes: list[str]`
  - `def story_ids_for(conn: sqlite3.Connection, candidate: Mapping[str, Any]) -> StoryIds`：synopsis_ids は `[synopsis_id(candidate["work_id"])]`。scene_ids は `[scene_id(candidate_id)]`。ただし行が使えて空（古典の空の状況）なら `[]`（scenes にも入れない）。注の文（dry-run と `story draft` が出す）：
    - 行が無い：「あらすじ {ID} はまだ無い（企画のあとで uv run koten story draft --episode latest）」（状況は「人物の状況 {ID} …」。以下同じ）
    - draft：「あらすじ {ID} は下書きのまま（{issues の 1 つ目}。uv run koten story draft --episode latest）」
    - ai_checked：「あらすじ {ID} は AI が確かめただけ（台本のあとでスマホで確かめる）」
  - story の章：`synopsis_ids`・`scene_ids` を `story_ids_for` から。企画の `synopses`・`scenes` も。`plan["notes"]` に注を足す。版は 1.6 のまま（欄の形は変わらない。Claude の判断）。
  - `def refresh_story(conn: sqlite3.Connection, plan: dict[str, Any]) -> dict[str, Any]`：物語の章の候補（`candidate_ids[0]` を `load_candidates` で）から `story_ids_for` を作り直し、章の 2 つの欄と企画の `synopses`・`scenes` を置き換えた写しを返す（一節は変えない。`refresh_facts` と同じ扱い）。
  - `def unsafe_scene_candidates(conn: sqlite3.Connection) -> set[str]`：SSD の `scenes` の表で issues に「安全：」のある行の candidate_id（表が無ければ空）。`story_pick` は `unsafe_story_works` の作品に加えて、この一節も外す。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_story_ids_filled_before_draft(s_plan):
    st = next(c for c in s_plan["chapters"] if c["role"] == "story")
    cid = st["candidate_ids"][0]
    assert st["synopsis_ids"] == [synopsis_id(cid.split("#")[0])]
    assert st["scene_ids"] == [scene_id(cid)]
    assert s_plan["synopses"] == {st["synopsis_ids"][0]: ""}
    assert any("まだ無い" in n and "story draft" in n for n in s_plan["notes"])

def test_story_shas_from_usable_rows(s_env): ...          # ai_checked の行を書いて build_story → sha が text_sha
def test_draft_row_sha_is_empty_and_noted(s_env): ...     # draft の行は "" と「下書きのまま」
def test_unsafe_scene_candidate_is_skipped(s_env): ...    # 状況に「安全：」のある一節は選び役に出ない
def test_empty_canon_scene_is_dropped_from_plan(s_env):   # refresh_story：空で使える状況の行
    plan = refresh_story(conn, plan_with_canon_story)
    st = story_chapter(plan)
    assert st["scene_ids"] == [] and plan["scenes"] == {}
def test_refresh_story_keeps_the_passage(s_env): ...
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_plan_s.py -q`
Expected: 上の 6 つが FAIL

- [ ] **Step 3: planner.py・cli.py を直す**

`_plan_s` の `synopses={}`・`scenes={}` と、`_chapters_s` の `synopsis_ids=[]`・`scene_ids=[]` とそのコメント（「段3a（R2-17）」）を置き換える。dry-run は注をそのまま出す。

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_plan_s.py tests/test_story_search.py tests/test_plan.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/plan/planner.py src/koten/cli.py tests/test_plan_s.py
git commit -m "企画が物語の章にあらすじ・人物の状況の ID と指紋を入れる"
```

---

### Task 3: HDD の本文から材料を組む

**Files:**
- Create: `src/koten/story/material.py`
- Test: `tests/test_story_material.py`（新規。`s_env` の HDD の作品 101〜103 と、tests/test_shiyaku.py の `senv`・`ledger` の古典の台帳）

**Interfaces:**
- Consumes：`koten.parquet.data_files`・`pyarrow.parquet.read_table(..., filters=[("work_id", "==", id)])`・`koten.index.build.ending_chunks / ndc_kind`・`koten.ref.store.renderings_for_passage`・shiyaku/material.py が使う `usable_text`・`koten.facts.store.text_sha`。
- Produces（作業 4・5 が使う）：
  - `@dataclass(frozen=True) class Block`：`n: int`（［c番号］の番号。青空文庫はチャンクの seq、古典は 1 から）・`label: str`（カードに出す名前。章の題・「本文（I-…）」・「前の節 lunyu:1.2」）・`text: str`
  - `@dataclass(frozen=True) class Window`：`blocks: tuple[Block, ...]`。プロパティ `text`（`"".join(f"［c{b.n}］{b.text}")`）・`numbers: frozenset[int]`
  - `@dataclass(frozen=True) class StoryMaterial`：`row_id: str`・`part: str`・`kind: str`・`work_id: str`・`candidate_id: str`・`title: str`・`windows: tuple[Window, ...]`・`source_sha: str`・`span: str`・`passage: str`（状況のときの一節の本文。あらすじは ""）・`english: str`（古典の保護期間の切れた英訳。材料だけで番号を付けない）・`canon: bool`。プロパティ `all_text`（区切りの本文を全部つないだもの。数・人名の照らし合わせに使う）
  - `class MaterialError(ValueError)`
  - `def synopsis_kind(ndc: str, *, canon: bool) -> str`：canon なら "about"、`ndc_kind(ndc) == "小説"` なら "synopsis"、ほかは "about"
  - `def work_text(hdd_root: Path, work_id: str) -> tuple[str, list[dict[str, Any]]]`：texts.parquet の text_orig と、その作品のチャンク（seq の順）。無ければ `MaterialError("作品 {work_id} の本文が HDD に無い（uv run koten normalize aozora・chunk aozora）")`
  - `def windows_for(text: str, chunks: list[dict[str, Any]], *, limit: int, skip: Collection[str] = ()) -> tuple[Window, ...]`：skip のチャンクを除き、seq の順に、印を含めて limit 字を超えない所で区切る（1 つのチャンクが limit を超えれば `MaterialError`）。ブロックの文は `text[char_start:char_end]`。
  - `def synopsis_material(hdd_root: Path, work: Mapping[str, Any], *, limit: int = 30000) -> StoryMaterial`：skip は `ending_chunks(chunks, {work_id: work})`。source_sha は `text_sha(text_orig)`。windows は区切りの数。
  - `def scene_material(hdd_root: Path, candidate: Mapping[str, Any], *, before: int = 6000, after: int = 300) -> StoryMaterial`：範囲は `max(0, quote_start - before)`〜`min(len, quote_end + after)`。範囲に重なるチャンクを範囲で切ってブロックにし、区切りは 1 つ。span は `"{start}-{end}"`、source_sha は `text_sha(text[start:end])`、passage は quote_text。
  - `def canon_material(conn: sqlite3.Connection, candidate: Mapping[str, Any], *, part: str) -> StoryMaterial`：ブロックは ① 一節の本文（候補の source_id の時代の解釈）② 同じ一節の確かめ済み（verified）で使える日本語・漢文の時代の解釈 ③ 同じ作品の前の 3 節の本文（passage_key の数の並びで前の 3 つ）。英訳（lang が en で使えるもの）は `english` に入れ、番号を付けない（根拠・抜き出しにしない。Claude の判断）。part が synopsis なら row_id は `synopsis_id(work_id)`・kind は about、scene なら `scene_id(candidate_id)`。span は passage_key、source_sha は ①〜③ の文をつないだ `text_sha`。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_synopsis_material_marks_chunks_and_skips_ending(s_env):
    m = synopsis_material(hdd, work("aozora:101"))
    assert m.kind == "synopsis" and len(m.windows) == 1
    assert "［c1］" in m.windows[0].text and "［c3］" not in m.windows[0].text   # 3 つ目は作品の終わり
    assert synopsis_material(hdd, work("aozora:102")).kind == "about"           # 随筆（914）は終わりを外さない

def test_long_work_is_cut_into_windows_without_the_ending(s_env):   # Review Focus 1
    m = synopsis_material(hdd, work("aozora:102"), limit=80)
    assert len(m.windows) >= 2 and all(len(w.text) <= 80 for w in m.windows)
    assert sorted(n for w in m.windows for n in w.numbers) == [1, 2, 3]

def test_scene_material_span(s_env):
    m = scene_material(hdd, cand, before=10, after=5)
    assert m.span == f"{cand['quote_start'] - 10}-{cand['quote_end'] + 5}" and m.passage == cand["quote_text"]

def test_missing_text_is_an_error(s_env): ...            # MaterialError「HDD に無い」
def test_canon_material_blocks_and_english(senv):
    m = canon_material(conn, canon_cand, part="scene")
    assert m.windows[0].blocks[0].label.startswith("本文") and m.english and "Legge" not in m.windows[0].text
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_story_material.py -q`
Expected: FAIL

- [ ] **Step 3: `material.py` を書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_story_material.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/story/material.py tests/test_story_material.py
git commit -m "あらすじ・人物の状況の材料（本文の区切り・場面・古典）"
```

---

### Task 4: 下書きと判定の流れ（コードの確かめ・結果の決め方・ClaudeCLILLM の大きさ）

**Files:**
- Create: `src/koten/story/checks.py`・`src/koten/story/flow.py`・`prompts/story_draft_v1.md`・`prompts/story_notes_v1.md`・`prompts/story_judge_v1.md`
- Modify: `src/koten/llm.py`（`ClaudeCLILLM.complete`）
- Test: `tests/test_story_flow.py`（新規）・`tests/test_llm.py`（今のファイルに足す。無ければ新規）

**Interfaces:**
- Consumes：作業 1 の `LIMITS`・`SAFETY`・`StoryError`、作業 3 の `StoryMaterial`・`Window`。`koten.shiyaku.flow._ask / model_of / ShiyakuLLMError`・`koten.script.gates.split_sentences`・`koten.plan.targets.POLITE_END`・`koten.facts.model.DEATH_CAUSE`・`koten.worries.master.keyword_block`・`koten.check.compare.wording / is_close`・`koten.textnorm.normalize_for_match`・`koten.llm.load_prompt / fill`。
- Produces（作業 5 が使う）：
  - llm.py：`ARG_MAX_BYTES = 120_000`（1 つの引数。Linux の 128KiB の内側）・`ARGV_MAX_BYTES = 240_000`（引数の合計。macOS の内側）。`complete` は subprocess を呼ぶ前に UTF-8 の大きさを数え、超えれば `LLMError(f"Claude に渡す文が大きすぎる（{n:,} バイト。1 つの引数は {ARG_MAX_BYTES:,} バイトまで）")`。`OSError`（E2BIG など）も `LLMError(f"claude を起動できない（{e}）")` にする（今の `FileNotFoundError` の扱いはその前に残す）。
  - checks.py：
    - `def story_issues(text: str, kind: str, material: StoryMaterial, *, s4_titles: Sequence[str], names: Sequence[str], categories: Mapping[str, list[str]]) -> list[str]`。kind は synopsis／about／scene。問題の文（この形で）：
      - 「文が空」（古典の scene の "" は問わない）
      - 「長すぎる（{n}字。{上限}字まで）」・「文の数が{n}（{下}〜{上}文にする）」
      - 「です・ますで終わる文がある（である調で書く）」
      - 「「」『』を使わない（語りの文としてそのまま読む）」
      - 「記号や注を書かない（{語}）」（`{{`・`}}`・`※`・`（注`・`AI`）
      - 「数「{d}」が本文に無い」（`normalize_for_match` した all_text と比べる。shiyaku と同じ）
      - 「今の本の書名「{t}」を書かない（R8）」
      - 「人名「{n}」が本文に無い（作者や実在の人の話は事実の台帳で話す。R6）」：names（`koten.plan.targets.person_names(conn)`）のうち、文にあって all_text に無い名前（Claude の判断。質問1）
      - 「安全：死因・亡くなり方の言葉（{語}）」（`DEATH_CAUSE`）・「安全：除外カテゴリ「{カテゴリ}」の言葉（{語}）」（`keyword_block`）
      - 「本文の言い回しに近すぎる（{run}字が同じ並び）」（`wording(text, all_text)` が `is_close`）
    - `def support_issues(support: list[list[int]], n_sentences: int, material: StoryMaterial) -> list[str]`：
      - 「文の数と根拠の数が合わない（文 {n}・根拠 {m}）」・「文 {i} に根拠のチャンクが無い」
      - 「文 {i} の根拠［c{x}］は渡した本文に無い（作品の終わりは渡していない）」
      - 「文 {i} の根拠が 2 つの区切りにまたがる（1 つの区切りの中の出来事ごとに文を分ける）」
  - flow.py：
    - `DRAFT_SCHEMA`：`{"text": str, "support": [[int]], "safety": str}`（3 つとも必須）。`NOTES_SCHEMA`：`{"notes": [{"text": str, "support": [int]}]}`。`JUDGE_SCHEMA`：`{"sentences": [{"n": int, "verdict": "supported"|"divided"|"unsupported", "evidence": [str]（2 つまで）, "problem": str}], "problems": [str]}`（problems は文全体の問題：結末を書いている・一節を言い直している・about に作者や時代を書いた）
    - `EVIDENCE_MAX = 160`
    - `@dataclass class StoryFlowConfig`：`draft_prompt = "story_draft_v1"`・`notes_prompt = "story_notes_v1"`・`judge_prompt = "story_judge_v1"`・`retries = 2`・`window_chars = 30000`・`scene_before = 6000`・`scene_after = 300`
    - `class StoryLLMError(RuntimeError)`（`ShiyakuLLMError` を受けて言い直す）
    - `@dataclass class Drafted`：`text: str`・`support: list[list[int]]`・`evidence: list[list[str]]`・`status: str`（ai_checked／draft）・`issues: list[str]`・`drafter: str`・`judge: str`
    - `def story_verdict(material: StoryMaterial, n_sentences: int, support: list[list[int]], answers: Mapping[int, dict[str, Any]]) -> tuple[list[str], list[list[str]]]`：answers は区切りの番号（0 から）→ その区切りの判定役の答え。コードが決める：文 i は根拠のある区切りの答えに n=i が無ければ「文 {i} の判定が無い」、verdict が supported でなければ「文 {i}：{problem か「本文から言えない」}（{verdict}）」（divided も問題。Claude の判断）。抜き出しは 160 字で切り、`normalize_for_match` してその区切りの本文にあるものだけ残す。1 つも残らなければ「文 {i} の根拠の抜き出しが本文に見つからない」。problems は「判定役：{p}」。返すのは（問題, 文ごとの抜き出し）。
    - `def draft_row(material: StoryMaterial, drafter: ChatLLM, judge: ChatLLM, prompts_dir: Path, cfg: StoryFlowConfig, *, s4_titles: Sequence[str], names: Sequence[str], categories: Mapping[str, list[str]], feedback: Sequence[str] = (), log: Callable[[str], None] = lambda _: None) -> Drafted`
- 流れ（`draft_row`）：
  1. `model_of(drafter) == model_of(judge)` なら `StoryError("下書きと判定役が同じモデル（{m}）。settings の llm.story_judge を別のモデルにする（D-023）")`（AI を呼ばない）。
  2. あらすじ・about で区切りが 2 つ以上：区切りごとに notes のプロンプトで覚え書き（根拠の番号つき）を作り、下書きのプロンプトには本文の代わりに覚え書きを渡す。区切りが 1 つなら本文をまるごと渡す。
  3. 1 + retries 回まで：下書き（feedback は前の回の問題と、渡された feedback）→ safety が空でなければ status draft・issues `[f"安全：{safety}"]` で終える（書き直さない・判定役を呼ばない）→ 古典の scene で text が "" なら status ai_checked・空のまま終える → `story_issues` ＋ `support_issues` → 問題があれば次の回へ（判定役は呼ばない）→ 根拠に当たる区切りごとに判定役（その区切りの本文をまるごと・文の番号と文と根拠の番号）→ `story_verdict` → 問題が無ければ status ai_checked で終える。
  4. 回数を使い切れば status draft・最後の問題。
- プロンプト（`# system`／`# user`。`load_prompt`・`fill`）：下書きは §7.2-5 の書き方の決まり（kind ごと）・である調・文の数と字数・「」を使わない・根拠は文ごとの［c番号］の並び・作品の主な出来事が除外カテゴリ（自死・自傷・病気・死因など）の話で避けられないときは safety に理由を書く。判定役は、文ごとに区切りの本文だけで確かめ、抜き出しは本文から写す（言い換えない）。どちらにもウィキペディアの文や作品の外の知識を使わせない。

- [ ] **Step 1: 失敗するテストを書く**（偽の LLM は呼ばれた system と user を残し、決めた答えを順に返す）

```python
def test_claude_cli_refuses_too_large_argument(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("呼ばない"))
    with pytest.raises(LLMError, match="大きすぎる"):
        ClaudeCLILLM("sonnet").complete("sys", "あ" * 50_000)

def test_claude_cli_oserror_is_llm_error(monkeypatch):
    def boom(*a, **k): raise OSError(7, "Argument list too long")
    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(LLMError, match="起動できない"):
        ClaudeCLILLM("sonnet").complete("sys", "短い")

@pytest.mark.parametrize("text,word", [
    ("男は町に住む。男は働きます。", "です・ます"), ("男は「帰る」と言う。男は帰る。", "「」"),
    ("男は3人と住む。男は働く。", "数「3」"), ("男は自殺を考える。男は働く。", "安全："),
    ("男は町に住む。", "文の数"), ("男は町に住む。" * 40, "長すぎる"), (COPIED, "近すぎる")])
def test_story_issues_catch_each_rule(material, text, word): ...

def test_person_name_only_when_in_text(material):
    assert any("人名「太宰治」" in x for x in story_issues(T, "synopsis", material, names=["太宰治"], ...))
    assert not any("人名" in x for x in story_issues(T, "synopsis", with_name, names=["太宰治"], ...))

def test_support_across_windows_is_an_issue(two_windows):   # Review Focus 1
    assert any("2 つの区切りにまたがる" in x for x in support_issues([[1, 3], [3]], 2, two_windows))
    assert any("渡した本文に無い" in x for x in support_issues([[9], [1]], 2, two_windows))

def test_judge_evidence_not_in_text_is_unsupported(material):   # Review Focus 4
    issues, ev = story_verdict(material, 1, [[1]], {0: answer(evidence=["本文に無い作り話"])})
    assert issues == ["文 1 の根拠の抜き出しが本文に見つからない"] and ev == [[]]

def test_verdict_divided_and_problems_are_issues(material): ...
def test_flow_passes_and_records_models(material): ...       # status ai_checked、evidence は 160 字まで
def test_flow_refuses_the_same_model(material): ...          # StoryError、呼んだ数 0
def test_flow_rewrites_with_feedback_then_drafts(material):
    d = draft_row(material, bad_drafter, judge, ...)
    assert d.status == "draft" and bad_drafter.calls == 3 and "文の数" in bad_drafter.seen[1][1]
def test_owner_feedback_reaches_the_first_draft(material): ...  # feedback=["オーナーのひとこと：…"]
def test_safety_answer_stops_without_judge(material):
    d = draft_row(material, safety_drafter, judge, ...)
    assert d.status == "draft" and d.issues[0].startswith("安全：") and judge.calls == 0
def test_long_work_notes_then_combine_and_judge_per_window(two_windows):
    assert drafter.prompts_used == ["story_notes_v1", "story_notes_v1", "story_draft_v1"]
    assert all(w.text in judge.seen[i][1] for i, w in enumerate(two_windows.windows))
def test_empty_canon_scene_is_ai_checked_without_judge(canon_scene): ...
def test_wikipedia_never_in_prompts(material): ...           # どの system・user にも「wikipedia」「ウィキペディア」の文が無い
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_story_flow.py tests/test_llm.py -q`
Expected: FAIL

- [ ] **Step 3: llm.py・checks.py・flow.py・3 つのプロンプトを書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_story_flow.py tests/test_llm.py tests/test_shiyaku.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/llm.py src/koten/story/checks.py src/koten/story/flow.py prompts/story_draft_v1.md prompts/story_notes_v1.md prompts/story_judge_v1.md tests/test_story_flow.py tests/test_llm.py
git commit -m "あらすじ・人物の状況の下書きと判定の流れ（Claude に渡す大きさの確かめも）"
```

---

### Task 5: `koten story draft`（Mac だけ）と `forget-works` で draft に戻す

**Files:**
- Create: `src/koten/story/draft.py`
- Modify: `src/koten/cli.py`（`story draft`、`forget-works` の `--apply`）・`config/settings.toml`
- Test: `tests/test_story_draft.py`（新規。`s_env` に形式 S の企画を保存し、偽の LLM を差し込む）

**Interfaces:**
- Consumes：作業 1〜4 のすべて。`koten.script.data.load_candidates`・`koten.plan.targets.person_names`・`koten.worries.master.load_blocked_keywords`。
- Produces：
  - settings（`[story]` は使わない。§14）：

    ```toml
    [llm.story_draft]   # provider claude_cli・model opus・effort xhigh・extra_args ["--safe-mode"]・timeout_sec 1200（llm.shiyaku と同じ）
    [llm.story_judge]   # model sonnet・effort high（ほかは同じ。下書きとは別のモデル。D-023）
    [story_ledger]      # StoryFlowConfig の鍵：draft_prompt・notes_prompt・judge_prompt・retries・window_chars・scene_before・scene_after
    ```
  - `def rows_to_make(ids: Sequence[str], ledger: Mapping[str, StoryRow], materials: Mapping[str, StoryMaterial], *, redo: bool) -> list[str]`：行が無い・status が draft・`material.source_sha != row.source_sha`・redo のどれか。verified で sha が同じ行は作らない（ほかの回でも使う）。
  - `def reset_story(config_dir: Path, work_ids: Collection[str], *, day: str) -> list[str]`：その作品の synopses と scenes の行を status draft にし、checked_by・checked_at・checked_sha を空、note を「本文が変わった（{day}）」にして書く。返すのは戻した ID。
  - `@dataclass class DraftReport`：`made: list[str]`（ai_checked）・`left: list[str]`（draft のまま。「{ID}（{問題}）」）・`kept: list[str]`・`failed: list[str]`・`unsafe_works: list[str]`・`plan_refreshed: bool`・`notes: list[str]`
  - `def run_story_draft(conn: sqlite3.Connection, ssd_root: Path, hdd_root: Path, config_dir: Path, prompts_dir: Path, episode_id: str, drafter: ChatLLM, judge: ChatLLM, cfg: StoryFlowConfig, *, redo: bool = False, ids: Collection[str] = (), force: bool = False, log: Callable[[str], None] = lambda _: None) -> DraftReport`
- 流れ：回の企画を読み（形式 S でなければ `StoryError`）、物語の章の候補を `load_candidates` で引く。章に ID が無い企画（作業 2 の前に作った回。E20261210-02 など）は `story_ids_for` で決める。scene の ID は、状況の行がまだ無ければ作る対象に入れる。`ids` があれば、その ID だけ（回の ID でなければ `StoryError("{ID} はこの回の物語の行ではない")`）。行ごとに材料（青空文庫は `synopsis_material`・`scene_material`、古典は `canon_material`）→ `rows_to_make` → `draft_row`（feedback：行の note が OWNER_NOTE で始まれば `[f"オーナーのひとこと：{note の残り}"]`）→ **1 行ずつ**台帳に書く（あとの行の失敗で、使った利用枠を捨てない）。ai_checked になった行は note を空にする。`StoryLLMError`・`MaterialError` は failed に入れて次の行へ。終わりに `build_story`、回の状態が planned／error（または force）なら `refresh_story` で企画を付け直す（それ以外は notes に「台本と合わせるには uv run koten story draft --episode {ID} --force のあと uv run koten script --episode {ID} --force」）。安全で draft になったあらすじ・状況の作品は unsafe_works。
- CLI：`koten story draft --episode latest [--redo] [--id ID]... [--force]`。HDD が無ければ赤で「HDD が要る（Mac で動かす）」exit 2。出す文：「作った（AI が確かめた）：…」「下書きのまま：…」「安全：{作品}は使えない。uv run koten plan --worry {悩み} --force で作り直す（この作品は外れる）」「次：uv run koten script --episode latest（台本のあとで uv run koten sources todo --episode latest）」。failed があれば最後に exit 1。
- `forget-works --changed --apply`（`--work` でも）：今の処理のあとに `reset_story(s.config_dir, targets, day=今日)`、戻した行があれば「あらすじ・人物の状況 {n} 行を draft に戻しました（git add config/synopses.csv config/scenes.csv → commit → push）」。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_draft_makes_rows_and_refreshes_plan(s_env, eid):
    r = run_story_draft(...)
    rows = read_synopses(cfg) | read_scenes(cfg)
    assert {x.state for x in rows.values()} == {"ai_checked"} and r.plan_refreshed
    plan = plan_of(s_env, eid)
    assert plan["synopses"] == {sid: rows[sid].text_sha for sid in plan["synopses"]}
    assert load_story(conn, list(rows))                       # build_story も済む

def test_draft_skips_good_rows_and_redoes_changed_source(s_env, eid): ...  # 2 回目は 0 行、HDD の本文を変えると作り直す、--redo
def test_story_draft_passes_owner_note(s_env, eid):          # Review Focus 2
    set_row(cfg, sid, status="draft", note="オーナー：主人公は作家ではない")
    run_story_draft(...)
    assert "主人公は作家ではない" in drafter.seen[0][1] and read_synopses(cfg)[sid].note == ""
def test_old_plan_without_ids_is_drafted(s_env, eid): ...    # 章の ID が [] の企画も作る
def test_llm_failure_keeps_other_rows(s_env, eid): ...       # 状況で失敗してもあらすじの行は残る
def test_unsafe_work_is_reported(s_env, eid): ...
def test_cli_story_draft_needs_hdd(s_env, eid): ...          # exit 2・「HDD が要る」
def test_forget_works_resets_story_rows(s_env): ...          # verified → draft・checked_by 空
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_story_draft.py -q`
Expected: FAIL

- [ ] **Step 3: draft.py・cli.py・settings.toml を書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_story_draft.py tests/test_story_ledger.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/story/draft.py src/koten/cli.py config/settings.toml tests/test_story_draft.py
git commit -m "koten story draft と、本文が変わった作品の行を draft に戻す"
```

---

### Task 6: 台本の `{{synopsis:ID}}`・`{{scene:ID}}`

**Files:**
- Modify: `src/koten/script/placeholders.py`・`src/koten/script/data.py`・`src/koten/script/gates.py`（`resolver_for`）・`src/koten/script/s_marks.py`・`src/koten/script/s_checks.py`・`src/koten/script/s_writer.py`・`src/koten/script/s_judge.py`・`src/koten/script/s_layers.py`・`src/koten/script/s_run.py`・`src/koten/media/prepare.py`（`used_ids`）・`prompts/script_v6.md`（物語の章の並びの説明）
- Test: `tests/test_script_s_story.py`（新規。`s_env` の企画に作業 1 の行を書いて `build_story`）

**Interfaces:**
- Consumes：作業 1 の `load_story`・`StoryRow`、作業 2 の章の `synopsis_ids`・`scene_ids` と企画の `synopses`・`scenes`。
- Produces（作業 8・9 と段3-3 が使う）：
  - `PLACEHOLDER` に `synopsis`・`scene` を足す。`STORY_KINDS = ("synopsis", "scene")`。
  - `Resolver.__init__` に `story: Mapping[str, StoryRow] | None = None`。`{{synopsis:ID}}` は part が synopsis の行の text_ja、`{{scene:ID}}` は scene の行。入らなければ `UnresolvedPlaceholder("あらすじ・人物の状況の行が使えない（uv run koten story draft --episode latest）")`。speech と resolve は同じ文。
  - `EpisodeData` に `story: dict[str, StoryRow]`（使える行だけ）・`story_issues: list[str]`。形式 S の回なら config_dir が無くても SSD から読む（段3-3 の load_episode がそのまま使える）。問題の文：
    - 「{ID}：あらすじ・人物の状況の台帳に無い（uv run koten story draft --episode latest）」
    - 「{ID}：使えない（{state}{・安全の問題}。uv run koten story draft --episode latest）」
    - 「{ID}：企画のあとで文が変わった（今の文を使う）」（企画の sha が "" でなく、今の text_sha と違うとき。止めない）
  - `gates.resolver_for` は `story=data.story` を渡す。
  - s_marks：`SENTENCE_MARKS` に synopsis・scene を足す。story の `_allowed_pairs` に、章の ID のうち `data.story` にある行の `("synopsis", ID)`・`("scene", ID)`（空の行は入れない）。`needs` の story に `Need(("synopsis",), ID, "あらすじ（{{synopsis:ID}}）を、なぜ読むかの文のあと、一節の前に、それだけで 1 文として置く")`・`Need(("scene",), ID, "人物の状況（{{scene:ID}}）を、あらすじのあと、一節の前に、それだけで 1 文として置く")`。
  - s_checks：`COPY_KINDS` に `"synopsis": "あらすじ"`・`"scene": "人物の状況"`、`_copy_sources` に `data.story` の行。問題の文：
    - 物語の章の外：「{CHECK}物語の材料：あらすじ・人物の状況の記号 {記号} は物語の章でだけ使う」
    - 記号のある文の `Sentence.ai` が空でない（前後に言葉・「」に入れた）：「{CHECK}あらすじ・状況：{記号} は文の頭に置き、記号だけで 1 文にする（前後に言葉を足さない・「」に入れない）」
    - 章の中の順（最初のあらすじ → 最初の状況 → 一節の段落）が違う：「{CHECK}物語の順：あらすじ → 人物の状況 → 一節 の順に置く」
  - s_writer：`S_ROLE_GUIDE["story"]` を「事実の記号で作品を紹介 → なぜ読むか → {{synopsis}} → {{scene}} → 原文 → 言い直し → 似ている所 → ことわり → 私の考え」にし、章に行が無いとき（古い企画・空の状況）だけ今の「原文の前の場面を前後の文脈で短く」を使う。`_story_notes` に「あらすじ（{記号}。{n}字。語りの字数に入る）：{文}」・「人物の状況（…）：{文}」と「この 2 つは記号だけで 1 文にし、中身を自分の言葉で言い直さない」。`MARK_NAMES` に synopsis「あらすじ」・scene「人物の状況」。
  - s_judge：`_listing` は物語の章のあらすじ・状況を「〔{ID}〕{文}」で載せる（allowed_marks の同じ文は重ねない）。
  - s_layers：あらすじの記号のある段落に `{"kind": "story", "text": "{{title:候補}}"}`（一節の段落の同じ項目は重ねない。Claude の判断：何の作品のあらすじかを画面で分かるように）。説明欄には足さない。
  - s_run：AI を呼ぶ前の止めに `story_issues` のうち「企画のあとで」でないもの（error で保存。「物語の材料が使えない：{問題を「、」で}」）。
  - `used_ids` に `"story"`（語りの synopsis・scene の記号の ID）と、章の `screen` の項目の `{{fact:…}}`（画面に出す事実も使った事実。作業 7・9 が数える）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_resolver_speaks_synopsis_and_scene(s_story): ...
def test_story_needs_synopsis_and_scene_when_planned(s_story):
    assert Need(("synopsis",), SID, ANY) in needs(story_ch, data)   # why は問わない
def test_no_story_needs_without_ids(s_story): ...              # 古い企画（[]）は要らない・案内も今のまま
def test_synopsis_mark_mid_sentence_is_an_issue(s_story):
    assert any("文の頭" in x for x in issues_of("ある日、{{synopsis:SID}}"))
def test_synopsis_in_brackets_is_an_issue(s_story): ...
def test_synopsis_copied_without_mark_is_an_issue(s_story): ...
def test_synopsis_outside_story_is_an_issue(s_story): ...      # coping の章に置く
def test_story_order_issue(s_story): ...                       # 状況 → あらすじ → 一節
def test_judge_listing_shows_story_rows_with_ids(s_story):
    assert f"〔{SID}〕{row.text_ja}" in SJudge(...)._listing(story_ch, data, resolver)
def test_screen_shows_title_at_synopsis(s_story): ...
def test_draft_synopsis_stops_before_ai(s_story):              # Review Focus 2
    r = run_s_script(..., writer=SWriter(counting, ...))
    assert r.state == "error" and "story draft" in r.state_msg and counting.calls == 0
def test_used_ids_counts_story_marks_and_screen_facts(): ...
def test_s_script_reaches_script_done_with_story_marks(s_story): ...   # 偽の書き手が 2 つの記号を正しく置く
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_script_s_story.py -q`
Expected: FAIL

- [ ] **Step 3: 上の 11 ファイルを直す**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest -q && uv run ruff check .`
Expected: PASS（全部。今の形式 S のテストは、物語の行が無い企画として今のまま通る）

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/placeholders.py src/koten/script/data.py src/koten/script/gates.py src/koten/script/s_marks.py src/koten/script/s_checks.py src/koten/script/s_writer.py src/koten/script/s_judge.py src/koten/script/s_layers.py src/koten/script/s_run.py src/koten/media/prepare.py prompts/script_v6.md tests/test_script_s_story.py
git commit -m "台本の物語の章に、あらすじと人物の状況の記号"
```

---

### Task 7: AI が確かめた背景の事実と「事実」のカード

**Files:**
- Create: `src/koten/sources/fact_cards.py`
- Modify: `src/koten/facts/store.py`（`CONFIRM_KINDS`・`read_curated`・`ai_checked`）・`src/koten/sources/check.py`（下書きの parts・鍵・`MergeResult`・`page_items`・`merge_checks`・`todo_drafts` から呼ぶ所だけ）・`src/koten/sources/page.html`（「事実」のカード）・`src/koten/media/produce.py`（`unchecked_parts` の facts）・`src/koten/cli.py`（`sources merge` の出力・`sources todo` の facts・`facts todo` の書き出し）
- Test: `tests/test_sources_facts.py`（新規）・`tests/test_facts.py`

**Interfaces:**
- Consumes：作業 6 の `used_ids`（screen の事実も）。`koten.db.AI_CHECKER / HUMAN_CHECKER`・`koten.facts.store.FACT_COLUMNS / SOURCE_COLUMNS / text_sha / _is_wikipedia`・check.py の `_key / _read_csv / _csv_text / _replace_all / _day`。
- Produces（作業 8・9 が使う）：
  - facts/store.py：`CONFIRM_KINDS` に `"aozora_card"` を足す（§7.5 の図書カード（底本・初出）。`LEAD_KINDS` からは外す）。`read_curated(config_dir, known_subjects: set[str] | None, blocked=...)`：None なら書誌に有るかを見ない（クラウドの merge の試し読み）。AI の行（checked_by が AI_CHECKER）は、確かめた出典の URL のホストが `BANNED_FACT_HOSTS = ("wikipedia.org", "wikiwand.com", "weblio.jp", "kotobank.jp")` で終われば「{where}：確かめた出典に {host} は使えない（ウィキペディアとその写し・今の辞書）」、excerpt が空でないのに kind が aozora_text・aozora_csv・aozora_card でなく license に「政府標準利用規約」「PDL」も無ければ「{where}：資料の文は写さない（保護期間の切れた本文と政府の資料だけ）」。
  - `def ai_checked(f: Fact) -> bool`：`f.origin == "curated" and f.checked_by == AI_CHECKER`（人の行は checked_by が AI_CHECKER でないすべて。自動の事実 A-… は承認を止めない。Claude の判断）。
  - 下書きの `facts` の部分（docs/research/*-source-drafts.json。`read_drafts`・`normalize_drafts`・`collect_drafts`（ID は fact_id）・`_ID_FIELDS` に fact_id）。1 件の形：FACT_COLUMNS の欄（slots は JSON のオブジェクト、links は並び）と `sources: [{kind, role, title, url, locator, excerpt, license, credit}]`・`check_note`（見直し役のメモ）。
  - `def fact_key(d: Mapping[str, Any]) -> str`（`_key("fact", fact_id, text_sha(text_ja))`）
  - fact_cards.py：`def fact_items(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]`（ページの項目：`k`・`kind: "fact"`・`id`・`subject`・`text`・`sources: [{title, url, locator, kind, excerpt}]`（excerpt は上の写してよい資料だけ）・`check_note`）、`def fact_todo_rows(ids: Sequence[str], config_dir: Path) -> list[dict[str, Any]]`（facts.csv・fact_sources.csv から。無い ID は `SourcesError("台帳に無い事実があります（…）：git pull してから作り直す")`）、`def merge_facts(items: Mapping[str, Mapping[str, Any]], checks: Mapping[str, Any], config_dir: Path, *, accept_rest: bool, day: str, ai_day: str, res: MergeResult) -> list[tuple[Path, str]]`。
  - merge の決め：「合っている」は `read` の印（「資料を開いて、どこに書いてあるかを確かめた」）があるときだけオーナーの行（checked_by オーナー・checked_at 押した日）。印が無ければ skipped「{ID}：資料を開いて確かめた印が要る」。「違う」は台帳の行と出典の行を消す（facts_removed。台帳に無ければ rejected）。押していない行は accept_rest のとき AI の行（checked_by AI_CHECKER・checked_at 下書きの made）。ただし台帳の人の行は AI の行で書き換えない。書く前に一時フォルダで `read_curated(trial, None, blocked)`（blocked_keywords.yaml を写して）を通し、問題があれば何も書かずに `SourcesError("facts.csv に問題が出るので書きません：…")`。書く所は今の `_replace_all` の一回にまとめる。
  - `MergeResult` に `facts_added`・`facts_ai`・`facts_removed: list[str]`。
  - `unchecked_parts(ep)` に `"facts"`：`used_ids(ep.script)["facts"]` のうち `ai_checked(ep.data.facts[id])` のもの。`sources todo` の JSON にも facts を書く。
  - page.html：PARTS に `["fact", "背景の事実", "資料を開き、文がそこに書いてあることだけなら「合っている」。違えば「違う」（その事実は台帳から外れる）。"]`、`cardFact`（文・何の事実か・資料ごとに「資料を開く」とどこに書いてあるか・見直し役のメモ・`read` の印）、`blocker` と `answer` に fact の `read`。
  - `facts todo` は今の表示に加えて `docs/checks/{回}-facts.json`（`{"episode_id", "made", "subjects": [{"subject_id", "subject_type", "name", "card_url", "curated", "auto"}]}`）を書く（`--out` で替える）。最後の行は「GitHub に入れて、Claude に「この回の事実を調べて」と伝える」。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_ai_fact_merge_writes_ai_rows(config_dir):
    res = merge_checks(drafts_with_facts, {}, config_dir, accept_rest=True)
    facts, _ = read_curated(config_dir, None)
    assert res.facts_ai == ["F-dazai-born"] and facts[0].checked_by == AI_CHECKER

def test_owner_ok_needs_read_tick_and_writes_owner(config_dir): ...
def test_owner_ng_removes_the_fact_and_sources(config_dir): ...
def test_ai_fact_from_wikipedia_or_kotobank_is_refused(config_dir):   # Review Focus 5
    for url in ("https://ja.wikipedia.org/wiki/x", "https://kotobank.jp/word/x", "https://www.wikiwand.com/ja/x"):
        with pytest.raises(SourcesError, match="使えない"):
            merge_checks(draft_with_url(url), {}, config_dir, accept_rest=True)
        assert read_text(config_dir / "facts.csv") == HEADER_ONLY
def test_ai_fact_excerpt_only_from_pd_or_government(config_dir): ...
def test_owner_row_not_overwritten_by_ai(config_dir): ...
def test_fact_card_has_links_and_place_not_copied_text(config_dir): ...
def test_unchecked_parts_lists_ai_facts_used():
    assert unchecked_parts(SimpleNamespace(script=script_with_fact, data=data_with_ai_fact))["facts"] == ["F-ai"]
def test_aozora_card_is_a_confirm_kind(tmp_path): ...          # tests/test_facts.py
def test_facts_todo_writes_the_subjects_file(...): ...          # tests/test_facts.py
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_sources_facts.py tests/test_facts.py -q`
Expected: FAIL

- [ ] **Step 3: store.py・fact_cards.py・check.py・page.html・produce.py・cli.py を直す**

check.py には、下書きの parts と鍵と、fact_cards.py を呼ぶ所だけを足す（2,000 行を超えたファイルに中身を足さない）。

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_sources_facts.py tests/test_facts.py tests/test_sources.py tests/test_sources_page.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/facts/store.py src/koten/sources/fact_cards.py src/koten/sources/check.py src/koten/sources/page.html src/koten/media/produce.py src/koten/cli.py tests/test_sources_facts.py tests/test_facts.py
git commit -m "AI が確かめた背景の事実と、確かめのページの「事実」のカード"
```

---

### Task 8: あらすじ・人物の状況・的・この回の筋のカードと `sources todo`

**Files:**
- Create: `src/koten/story/thesis.py`・`src/koten/sources/story_cards.py`・`config/episode_checks.csv`（見出しの行だけ）
- Modify: `src/koten/sources/check.py`（parts・`MergeResult`・`page_items`・`merge_checks`・`todo_drafts` から呼ぶ所だけ）・`src/koten/sources/page.html`・`src/koten/media/produce.py`（`unchecked_parts`）・`src/koten/plan/targets.py`（`checked_ok`・`accept_targets` の checker）・`src/koten/plan/planner.py`（的の注を `checked_ok` に）・`src/koten/cli.py`（`sources todo`・`sources merge` の出力と `--delegated`・`targets list` の印・`script --show` の頭）
- Test: `tests/test_sources_story.py`（新規）・`tests/test_script_s.py`（`test_cli_script_and_show` に筋の行）

**Interfaces:**
- Consumes：作業 1 の台帳と `write_story`、作業 6 の `used_ids()["story"]`・`EpisodeData.story`、作業 7 の parts の足し方。`koten.plan.targets.read_targets / target_sha / owner_ok / accept_targets`・`koten.plan.planner.used_target_ids`・`koten.findings.load_findings / strength_label`。
- Produces（作業 9 と段3-3 が使う）：
  - thesis.py：
    - `EPISODE_CHECKS_FILE = "episode_checks.csv"`・`EPISODE_CHECK_COLUMNS = ("episode_id", "thesis_sha", "verdict", "note", "checked_by", "checked_at")`（verdict は ok／ng。1 回に何行でも。いちばん下の行が今の答え）
    - `@dataclass(frozen=True) class ThesisCard`：`lines: list[tuple[str, str]]`・`sha: str`
    - `def thesis_card(plan: Mapping[str, Any], strengths: Mapping[str, str]) -> ThesisCard`：対処法の章の順（coping_work・coping・coping_extra）に、的ごとに「問い」（question_first と question_second をつないだ文）・「答え」・「提案」（`{提案の文}（試した研究 {ID}（{強さ}））`、試した研究が無ければ `（試した研究なし）`。研究の ID は章の basis の tested）。的が 2 つ以上なら見出しに（仕事の面）（気持ちの面）（もう一つ）を付ける。最後に「この場面が見せること」（物語の章の shows。空なら「（空。物語の当たりが弱い）」）。sha は strengths を {} にした行の `text_sha(json.dumps(..., ensure_ascii=False))`（強さの言い方が変わっても確かめは外さない。Claude の判断）。
    - `def read_episode_checks(config_dir: Path) -> dict[str, dict[str, str]]`（回 → いちばん下の行。全部か何もしないか）・`def thesis_checked(config_dir: Path, episode_id: str, plan: Mapping[str, Any]) -> bool`（verdict ok で thesis_sha が今の sha）・`def thesis_ng_note(config_dir: Path, episode_id: str, plan: Mapping[str, Any]) -> str | None`（今の sha に「違う」が押されていればそのひとこと）
  - story_cards.py：
    - 鍵：`story_key(part: str, row_id: str, text: str) -> str`（`_key(part, row_id, text_sha(text))`）・`target_key(target_id: str, sha: str) -> str`・`thesis_key(episode_id: str, sha: str) -> str`
    - `def story_todo_parts(todo: Mapping[str, Any], config_dir: Path) -> dict[str, list[dict[str, Any]]]`：todo の synopses・scenes・targets・thesis から、今の台帳（synopses.csv・scenes.csv・coping_targets.yaml）の文でページの材料を作る。台帳に無い ID は `SourcesError("台帳に無い行があります（…）：git pull してから作り直す")`。
    - `def story_page_items(parts: Mapping[str, Any]) -> list[dict[str, Any]]`：
      - synopsis／scene：`k`・`kind`・`id`・`title`・`author`・`quote`（scene）・`sentences: [{"text", "evidence": [...]}]`・`windows`（2 以上ならカードに「長い作品なので、本文を {n} つに区切って、文ごとにその区切りの本文と照らした」）・`state`
      - target：`k`・`kind: "target"`・`id`・`target`・`questions`・`answer`・`proposal`（提案の文と試した研究の ID）
      - thesis：`k`・`kind: "thesis"`・`id`（回の ID）・`lines`
    - `def merge_story(items: Mapping[str, tuple[str, Mapping[str, Any]]], checks: Mapping[str, Any], config_dir: Path, *, day: str, res: MergeResult) -> tuple[list[tuple[Path, str]], list[str]]`（書くもの、オーナーが確かめた的の ID）：
      - synopsis／scene の「合っている」：status verified・checked_by オーナー・checked_at 押した日・checked_sha 今の text_sha。「違う」でひとことが空なら skipped「{ID}：違うときは、ひとことを書く」。「違う」：status draft・note `OWNER_NOTE + ひとこと`・issues の頭に「オーナー：違う（{ひとこと}）」・checked の 3 列を空。
      - target の「合っている」：返す ID に入れる。merge_checks が `_replace_all` のあとで `accept_targets(config_dir, ids, day=day)` を呼ぶ。「違う」は rejected（「的 {ID}：{ひとこと}」）。
      - thesis：「合っている」「違う」（ひとことが要る）とも episode_checks.csv に 1 行足す。
    - `MergeResult` に `synopses_verified`・`synopses_back`・`scenes_verified`・`scenes_back`・`targets_accepted`・`thesis_checked: list[str]`。
    - 任せた確かめ（2026-12-10 オーナー）：`merge_story(..., checker: str = HUMAN_CHECKER)`・`merge_checks(..., checker: str = HUMAN_CHECKER)`・作業 7 の事実のカードの merge も同じ `checker`。`checker` が `DELEGATED_CHECKER` のとき：
      - 「合っている」は、オーナーの印と同じ書き方で checked_by だけ「Claude（オーナーが任せた）」（あらすじ・状況は status verified、的は `accept_targets(config_dir, ids, day=day, checker=DELEGATED_CHECKER)`、筋は episode_checks.csv の checked_by、事実は checked_by）。
      - 今の印がオーナーの行は書き換えない（`skipped`：「{ID}：オーナーが確かめた行は変えない」）。
      - 統計・系列・研究・短い言い方・先人の押しは入れない（`skipped`：「{ID}：統計・研究はオーナーが確かめる」）。
      - 「違う」は、オーナーの「違う」と同じ（draft に戻す・ひとことを note に残す）。ひとことの頭は「Claude（オーナーが任せた）：」。
    - `koten.plan.targets`：`def checked_ok(t: Target, forms: tuple[str, ...]) -> bool`（checked_by がオーナーか「Claude（オーナーが任せた）」で、checked_sha が今の sha）。`owner_ok` はオーナーだけのまま。企画の注「的 … の文は、オーナーがまだ確かめていない」と承認の止めは `checked_ok` を使う。`accept_targets(..., checker: str = HUMAN_CHECKER)`。`targets list` は、オーナーの行に ○、任せた確かめの行に ◇、まだの行に △ を付ける（見出しの説明の文も足す）。
    - CLI：`koten sources merge --todo … --from … --delegated`（`checker=DELEGATED_CHECKER`）。出力の頭に「任せた確かめ（Claude（オーナーが任せた））として入れました」。
  - `unchecked_parts(ep, config_dir: Path | None = None)` に足す鍵：`"synopses"`・`"scenes"`（`used_ids(ep.script)["story"]` の行のうち空でなく owner_ok でないもの。行の title・author・quote は `ep.data.candidates` から `[{"id", "title", "author"}]`・`[{"id", "title", "quote"}]`）、`"targets"`（config_dir があるとき：`used_target_ids(plan)` のうち `owner_ok` でない的）、`"thesis"`（config_dir があり `thesis_checked` でないとき `{"sha", "lines"}`、ほかは `None`）。`unchecked_sources` は今のまま（統計・系列・研究）。
  - `sources todo`：`unchecked_parts(ep, s.config_dir)` を書き、「どれも確かめ済み」の判定にすべての部分を入れる。出力は「…あらすじ {a}・人物の状況 {b}・事実 {c}・的 {d}・この回の筋 {0か1} 件を書きました。git add docs/checks config/synopses.csv config/scenes.csv → commit → push して、Claude に「この回の確かめのページを作って」と伝える」。
  - page.html：PARTS に synopsis「あらすじ」・scene「人物の状況」・target「的（回の問い・答え・提案）」・thesis「この回の筋」（ヒント：文ごとの抜き出しと見比べて、本文に書いてあることだけなら「合っている」。違えばひとことを書いて「違う」（文は直さない））。カード `cardStory`（synopsis と scene で共通）・`cardTarget`・`cardThesis`。synopsis・scene・thesis は「違う」にひとことが要る（空なら押せず「違うときは、ひとことを書いてから押す」）。
  - `script --show`（形式 S）：いちばん上の「この回の筋：」の下を `thesis_card(plan, strengths)` の行（「{見出し}：{文}」）にする。dry-run は今の `_echo_thesis` のまま。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_thesis_card_order_and_untested():
    card = thesis_card(plan_one_target, {})
    assert [l for l, _ in card.lines] == ["問い", "答え", "提案", "この場面が見せること"]
    assert card.lines[2][1].endswith("（試した研究なし）")
def test_thesis_sha_ignores_strength(): ...
def test_todo_writes_story_target_and_thesis_parts(s_story_done): ...  # unchecked_parts(ep, cfg) の 5 つの部分
def test_synopsis_card_shows_sentences_with_evidence_and_windows(config_dir): ...
def test_merge_ok_verifies_synopsis_row(config_dir): ...
def test_merge_ng_synopsis_back_to_draft_with_note(config_dir):      # Review Focus 2
    merge_checks(todo_drafts(..), {key: {"v": "ng", "note": "主人公は作家ではない"}}, config_dir)
    row = read_synopses(config_dir)[SID]
    assert row.status == "draft" and row.note == "オーナー：主人公は作家ではない" and row.issues[0].startswith("オーナー：違う")
def test_ng_without_note_is_skipped(config_dir): ...
def test_stale_story_press_is_unknown(config_dir):                   # Review Focus 3
    key = story_key("synopsis", SID, OLD_TEXT)                       # ページのあとで文が変わった
    res = merge_checks(drafts_now, {key: {"v": "ok"}}, config_dir)
    assert res.unknown == [key] and read_synopses(config_dir)[SID].state == "ai_checked"
def test_target_ok_accepts_the_target(config_dir): ...               # coping_targets.yaml の checked_by がオーナー
def test_thesis_press_is_recorded_and_sha_bound(config_dir): ...     # 企画の答えを変えると thesis_checked が偽
def test_page_has_story_cards(config_dir): ...                       # build_page の HTML に 4 つの部分の名前
def test_delegated_press_records_claude_checker(config_dir):         # 2026-12-10 オーナー：任せた確かめ
    res = merge_checks(drafts, {syn_key: {"v": "ok"}}, config_dir, checker=DELEGATED_CHECKER)
    row = read_synopses(config_dir)[SID]
    assert row.status == "verified" and row.checked_by == "Claude（オーナーが任せた）"
def test_delegated_does_not_overwrite_owner(config_dir): ...         # オーナーの印の行は skipped
def test_delegated_refuses_stats_and_findings(config_dir): ...       # 統計・研究の押しは skipped・台帳は変わらない
def test_delegated_target_is_checked_but_not_owner_ok(config_dir): ...  # checked_ok は真・owner_ok は偽・targets list に ◇
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_sources_story.py tests/test_script_s.py -q`
Expected: FAIL

- [ ] **Step 3: thesis.py・story_cards.py・episode_checks.csv・check.py・page.html・produce.py・cli.py を書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/story/thesis.py src/koten/sources/story_cards.py config/episode_checks.csv src/koten/sources/check.py src/koten/sources/page.html src/koten/media/produce.py src/koten/cli.py tests/test_sources_story.py tests/test_script_s.py
git commit -m "確かめのページにあらすじ・人物の状況・的・この回の筋のカード"
```

---

### Task 9: 承認の止め

**Files:**
- Modify: `src/koten/media/produce.py`（`blockers_for`・`unchecked_story` を足す）
- Test: `tests/test_approve_story.py`（新規。tests/test_script_series.py の `test_approval_warns_on_notes…` と同じく、本当の `blockers_for` を呼ぶ）

**Interfaces:**
- Consumes：作業 7 の `ai_checked`・`unchecked_parts(...)["facts"]`、作業 8 の `unchecked_parts(ep, config_dir)`・`thesis_ng_note`、作業 6 の `EpisodeData.story_issues`。
- Produces（段3-3 の確認画面も使える）：
  - `def unchecked_story(ep: Episode, config_dir: Path) -> list[str]`：「事実 {ID}」・「あらすじ {ID}」・「人物の状況 {ID}」・「的 {ID}」・「この回の筋」を、この順に。オーナーの印と任せた確かめ（「Claude（オーナーが任せた）」）の印は、どちらも確かめ済みとして数える（的は `checked_ok`）。
  - `blockers_for` に足す止め：
    - `unchecked_story` があれば「人がまだスマホで確かめていない：{…を「・」で}（koten sources todo --episode {回} で GitHub に入れ、Claude に確かめのページを頼む）」
    - `thesis_ng_note` があれば「この回の筋に「違う」が押された（{ひとこと}）：台本を作り直す（筋そのものが違えば企画から：koten plan --question … か物語を選び直す）」
    - 今の「台本のあとで使えなくなった／変わった」の並びに `ep.data.story_issues` を足す（「企画のあとで」の文は注意、ほかは止め）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_episode_with_ai_fact_cannot_be_approved(env):             # §7.6 のテスト
    blockers, _ = check(ep_using(fact_ai))
    assert any(b.startswith("人がまだスマホで確かめていない：事実 F-ai") for b in blockers)
def test_owner_fact_and_auto_fact_do_not_block(env): ...
def test_ai_checked_synopsis_blocks_until_verified(env): ...
def test_unconfirmed_target_and_unpressed_thesis_block(env): ...   # 「的 t_after」「この回の筋」
def test_thesis_ng_blocks_with_the_note(env): ...
def test_empty_canon_scene_does_not_block(env): ...
def test_story_row_gone_after_script_blocks(env): ...              # 台本のあとで行が draft に戻った
def test_delegated_checks_do_not_block(env): ...                   # 任せた確かめの事実・あらすじ・状況・的・筋は止めない
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_approve_story.py -q`
Expected: FAIL

- [ ] **Step 3: produce.py を直す**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/media/produce.py tests/test_approve_story.py
git commit -m "AI が確かめただけの事実・あらすじ・状況と、確かめていない的・筋で承認を止める"
```

---

### Task 10: 文書と受け入れ（クラウド・Mac）

**Files:**
- Create: `docs/story.md`（台帳の列と状態・ID・材料と区切り・下書きと判定の流れ・コードの確かめの一覧・止まるとき・スマホのカード・本文が変わったとき）
- Modify: `CLAUDE.md`：
  - 「絶対に守ること」の背景の行を「背景（著者の経歴・作品の成り立ち・時代）は、DBの確認済みの事実だけを根拠に語らせる。確認済みの事実には、AI が下書きし別の AI がウィキペディア以外の資料と照らした事実も入る。回で使ったものは、承認の前にオーナーがスマホで確かめるか、オーナーが任せた独立した Opus（下書き・判定に関わっていない新しいサブエージェント）が確かめる（印は「Claude（オーナーが任せた）」。迷う行はオーナーに見せる。2026-12-10 オーナー「⑧なども独立したOpusが判断して良い」）。人名・地名・作品名・年・数は事実の記号（{{fact:ID.項目}}）で差し込む（SPEC R6）」に。`sources todo` の行にも、事実・あらすじ・状況・的・この回の筋は任せた確かめ（`sources merge --todo … --from … --delegated`）で入れてよいこと、統計・研究は今までどおりオーナーが確かめることを書く。
  - よく使うコマンドに `uv run koten story build`・`uv run koten story draft --episode latest [--redo] [--id …] [--force]`（Mac だけ）・`uv run koten story list`。facts の行に「クラウドの下書き → sources merge（AI の行）」の流れと `facts todo` の書き出し。`sources todo` の行に、あらすじ・状況・事実・的・この回の筋。Mac の回の流れ（設計 §9）。
- Modify: `docs/SPEC.md`（R6 の表の行：AI が確かめた事実と、承認の前の人の確かめ）・`docs/decisions.md`（D-012 の行の書き換えの記録・「2026-12-10 段3-4 で決めたこと」（この計画の「§7 の行と作業」の Claude の判断と、下の設計の食い違いの決め）・マイルストーンの状況に「統計から考える回（形式 S）段3-4 物語の章の材料」の行）・`docs/script_s.md`（記号の表・物語の章の要る記号と並び・検査）・`docs/sources_check.md`（5 つのカード）・`docs/background_facts_plan.md`（AI の行の流れ）・設計 §7 の頭に「段3-4 の計画：docs/superpowers/plans/2026-12-10-stage3-story-materials.md」の 1 行

- [ ] **Step 1: 文書を書く**
- [ ] **Step 2: 確かめる**

Run: `uv run pytest -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add docs/story.md CLAUDE.md docs/SPEC.md docs/decisions.md docs/script_s.md docs/sources_check.md docs/background_facts_plan.md docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md
git commit -m "物語の章の材料と AI が確かめた事実の文書"
```

- [ ] **Step 4: クラウドの受け入れ（この計画を動かす controller がする）**
  - ア. 対象は W0007 の回（いちばん新しい回 E20261210-02）の 太宰治（`aozora:person:000035`）と『虚構の春』（`aozora:000289`。tests/eval/retrieval.csv の `aozora:000289#6/q2` と図書カードの番号で確かめる）。
  - イ. 事実を 3 つ以上下書きする（作品の初出・作者の生まれた年と所など。死因・亡くなり方は書かない）。資料は Global Constraints の使ってよい資料だけを、net.py（`koten.net`。KOTEN_CONTACT は個人の情報を含まない汎用の https://claude.com/claude-code）で開く。この環境の通信先に無い資料のホストは、要るときに許可先に足すお願いを出す（§7.5）。下書きは docs/research/2026-12-1x-source-drafts.json の `facts`（出典の URL・ページの名前・どこに書いてあるか。資料の文は写さない）。
  - ウ. 別の見直し役（サブエージェント）が同じ資料を開き直して確かめ、`check_note` に書く。合わない行は下書きから外す。
  - エ. `uv run koten sources merge --drafts その下書き --from {} だけの JSON --accept-rest` → facts.csv・fact_sources.csv に「AI（調べ役と見直し役）」の行が 3 つ以上入る。
  - オ. `uv run koten sources page --drafts その下書き` → アーティファクト「統計と研究の確かめ」に載せ、「背景の事実」のカードが 3 枚以上あり、どれも資料へのリンクとどこに書いてあるかが出るのを見る。
  - カ. commit・push（下書き・config/facts.csv・config/fact_sources.csv）。
- [ ] **Step 5: Mac の受け入れ（オーナーの作業。報告で頼む。どれも `--episode latest`）**
  - ア. `git pull` → `uv run koten db init` → `uv run koten findings build` → `uv run koten facts build` → `uv run koten story build`
  - イ. `uv run koten story draft --episode latest --force`（『虚構の春』のあらすじと、選んだ一節の人物の状況）→ `uv run koten facts attach --episode latest --force` → `uv run koten script --episode latest --force` → `uv run koten script --episode latest --show`（いちばん上に「この回の筋」、物語の章にあらすじと人物の状況）
  - ウ. `uv run koten sources todo --episode latest` → `git add docs/checks config/synopses.csv config/scenes.csv` → commit → push
  - エ. Claude が独立した Opus（新しいサブエージェント。下書き・判定・調べ役・見直し役に関わっていない）に、todo の「あらすじ」「人物の状況」「事実」「的」「この回の筋」の行を確かめさせる。
    - あらすじ・状況は、台帳の文ごとの抜き出しと、青空文庫の本文（net.py で開く）と照らす。
    - 事実は、資料を開き直して照らす。
    - 的と筋は、企画の問い・答え・提案と研究の台帳と照らす。
    - 結果を `{鍵: {"v": "ok"|"ng", "note": …}}` の JSON にし、迷う行は入れない。`uv run koten sources merge --todo docs/checks/E20261210-02.json --from その JSON --delegated` で入れる。
    - 迷う行と統計・研究の行だけを `uv run koten sources page --todo …` のページにし、オーナーがスマホで押す。押した結果は `uv run koten sources merge --todo … --from …` で入れる。
    - ページの「あらすじ」「人物の状況」「事実」「的」「この回の筋」のカードが出ることも見る。

---

## 段3-3 へ渡すもの

- `load_episode(conn, ssd_root, eid)` は、形式 S のあらすじ・状況の行を config_dir なしで読む（作業 6）。音声と画面は `gates.resolver_for(data, script)` で `{{synopsis:ID}}`・`{{scene:ID}}` を差し込める。短い言い方・先人・的の記号には、今までどおり `EpisodeData.load` に config_dir を渡す（段3-2 の計画のとおり）。
- 確認画面（review.html）のいちばん上の「この回の筋」は `koten.story.thesis.thesis_card(plan, strengths)` の行を、この順のまま出す（§7.3）。
- 画面：あらすじの段落に作品名の項目（kind "story"）が付く（作業 6）。あらすじ・状況は語りとして読み、画面に文を出さない。
- 承認：`blockers_for` が `unchecked_story(ep, s.config_dir)` で止める（作業 9）。確認画面に同じ一覧を出すなら、この関数を使う。

## 設計の食い違いと、この計画の決め

1. §7.1 の 3 つの状態と §7.3「AI が確かめただけの行は使ってよいが承認を止める」：ai_checked（コードの確かめと判定役を通った）は台本で使え、承認を止める。verified はオーナーが押した行だけ。draft は使えない（台本は AI を呼ぶ前に止まる）。
2. §7.1「NDC 913 は synopsis」と、括弧の「小説」：NDC の 9x3（913 を含む。翻訳の小説 933 なども）を synopsis にする。作品の終わりを外す決まり（`ending_chunks`）が 9x3 を小説としているので、それにそろえた。
3. §7.2-4「人名の表の名前」を止めることと、本文に実在の人の名前が出てくる作品（『虚構の春』は太宰治にあてた手紙の形）：本文に無い人名だけを止める（質問1）。
4. §7.2-4「空」を止めることと、§7.2-2 古典の状況は「無ければ空でよい」：古典の一節の状況だけ、空の行を ai_checked で残す（企画は記号を渡さず、カードも承認の止めも無い）。
5. §7.5-4「回で使った事実は sources todo に入る」と、青空文庫のデータから自動で作る事実（A-…）：止めるのは AI の行（checked_by が「AI（調べ役と見直し役）」）だけ。自動の事実と人が Mac で確かめた行は、今までどおり止めない。
6. §7.5 の確かめに使ってよい資料「青空文庫の図書カード（底本・初出）」と、今のコードで図書カードが手がかり（`LEAD_KINDS`）だけなこと：図書カード（`aozora_card`）を確かめた出典に使えるようにする（§7.5 のとおり。D-012 の書き換えに入れる）。
7. §7.3「同じ筋を script --show にも（並びはカードと同じ）」と、今の `--show` が dry-run の 4 行の並び（問い → 研究 → 提案 → 場面）なこと：`--show` はカードの並び（問い → 答え → 提案 → 場面）にし、dry-run は今のまま。

## Owner questions

- （2026-12-10 答え済み：はい。下の質問1 の答えも「はい」。上の「2026-12-10 オーナーの返事」）
- まだ：任せた確かめ（独立した Opus）を、統計・研究の確かめ（今の `sources todo` の部分）にも広げるか。この計画は広げない形で書いた。
- 質問1（答え済み）：あらすじの中に、作品の本文に出てくる実在の人の名前を書いてよいことにしますか。今回の『虚構の春』は、作家「太宰治」にあてた手紙を並べた形の小説なので、あらすじで「太宰治のもとに届いた手紙」のように書きたくなります。はい＝本文にその名前が出てくるときだけ書ける（本文に無い名前は、作者の名前でもプログラムが止める）。いいえ＝実在の人の名前はあらすじに一切書かない（『虚構の春』は「主人公の作家」のように言い換え、作者の話は今までどおり確かめた事実の記号だけで話す）。いいえのときは、作業 4 の人名の確かめから「本文にあれば通す」を外す（1 か所）。

## 自分で確かめたこと（設計との突き合わせ）

- §7.1 → 作業 1・2・3（ID・列・状態・kind）。§7.2-1〜7 → 作業 3・4・5。§7.3 → 作業 2（企画の指紋）・5（forget-works・オーナーのひとこと）・6（必ず使う）・8（カード・todo・merge・筋・`--show`）・9（承認）。§7.4 → 作業 1・2・4。§7.5 → 作業 7・9・10。§7.6 → 偽の LLM のテスト（作業 4・5）・全部か何もしないかの読み込み（作業 1・7・8）・大きさ（作業 4）・AI の事実の承認（作業 9）・受け入れ（作業 10）。§6.5 の最後の行 → 作業 2。§6.12 の的のカード → 作業 8。§8.2・§8.5 → 作業 6。§9 の Mac の流れ → 作業 10。
- 型：`StoryRow`・`StoryMaterial`・`StoryIds`・`Drafted`・`ThesisCard` と、`used_ids()["story"]`・`unchecked_parts(ep, config_dir)` の鍵（stats・series・keys・findings・facts・synopses・scenes・targets・thesis）は、作った作業と使う作業で同じ名前。
