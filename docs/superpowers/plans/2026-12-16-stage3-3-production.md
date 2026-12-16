# 段3-3 形式 S の音声・画面・説明欄・確認画面 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 形式 S の台本（語り・画面の文字・説明欄の 3 つの層）から、`koten produce --episode latest` で音声 → 画面 → 動画 → 説明欄 → 確認画面まで作れるようにする。画面の文字はカードに、説明欄の層は説明欄に入り、数字の画面は 8 秒以上出る。

**Architecture:** M6 の流れ（src/koten/media/produce.py の step_voice・step_visuals・step_render・step_kit・step_review と blockers_for）はそのまま使い、形式 S のときだけ違う所を足す。読み込みに config_dir を渡して形式 S の記号（短い言い方・先人・的）を解けるようにし、画面は台本の `screen` の層から作る新しい部品（src/koten/media/s_screens.py）、説明欄は台本の `description` の層を新しい節にする。AI はどこでも呼ばない（段3-3 はプログラムだけ）。A〜D の出力は変えない。

**Tech Stack:** Python 3.12・typer・pytest・Playwright（カード）・ffmpeg（動画）・httpx（VOICEVOX）。新しい依存は入れない。

**Spec:** docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md の §8 の頭（「2026-12-09 見本で決めたこと」「2026-12-09 段3 の作り」「3 版への答え」「4 版への意見」）と §5.10・§11。M6 の作りは docs/m6_design.md（受け渡しの形は src/koten/media/model.py）。前の計画が段3-3 へ渡したもの：docs/superpowers/plans/2026-12-09-stage3-script-v6.md の「段3 の残りの並び」4、docs/superpowers/plans/2026-12-10-stage3-story-materials.md の「段3-3 へ渡すもの」。オーナーの返事：docs/decisions.md「2026-12-16 オーナーの返事（今の回はそのまま・段3-3 を作る）」。今のコードの地図（計画を書く前に調べたもの）：形式 S の回を偽の VOICEVOX・本物の ffmpeg・Playwright で流すと、config_dir を渡せば 5 つの段がどれも最後まで通り、渡さないと音声の段で止まる。

## Global Constraints

- 権利判定（src/koten/license.py、SPEC R1〜R8）を緩めない。説明欄の古典の節（④）の検査はそのまま。
- 数字・研究・昔の人・問い・答え・提案・物語の文は、台本の記号を DB と台帳から解いた文だけを出す。段3-3 は AI を呼ばない。
- カード・確認画面の HTML に入れる文は必ず html.escape する。テンプレートは外のフォント・画像・スクリプトを読まない（docs/m6_design.md「共通の決まり」）。
- VOICEVOX の audio_query と synthesis には同じ speaker ID を渡す（今の voicevox.py のまま）。
- 数字の画面は 1 つ 8 秒以上出す。読み上げがそれより長ければ読み終わるまで出す（設計 §8 の頭「段3 の作り」）。秒は settings の `[video] number_screen_sec = 8`。
- 説明欄には、統計の正確な文（調べた人の範囲まで）と区切りの年の断り、研究の全文・調べた人・限界を必ず出す（CLAUDE.md「絶対に守ること」2026-12-09）。
- 形式 A〜D の出力（音声・カード・説明欄・確認画面・G7）は変えない。形式で分けるのは `script.get("format") == "S"`。
- テストはネットにつながない。VOICEVOX は httpx.MockTransport の偽物（tests/test_voice_synth.py の FakeEngine）。ffmpeg と Playwright の要るテストは、使えなければ skip する（今の tests/test_produce.py と同じ）。
- 画面・エラー・注の文は日本語で、今の文と同じ調子（何をすればよいかを括弧で書く）。
- コミットはタスクごと。`git add` は変えたファイルだけ（`-A`・`-f` は使わない）。

## Review Focus

1. 台本のあとで短い言い方・先人・的の台帳の行が消えた・変わった回：produce は Python の traceback でなく、直し方の文で止まる。承認の止める理由にも出る（作業 1 のテスト）。
2. 1 つの段落に 2 つの数字があるとき：画面に 2 つとも出る（今は 1 つめだけ）（作業 3 のテスト）。
3. 短い数字の段落が章の最後にある・次も数字の段落のとき：どちらの画面も 8 秒以上（作業 2 のテスト）。
4. 説明欄：数字は新しい「くわしい説明」の節だけで通り、つかみ・問いかけでは今までどおり止まる。5000 字を超えれば今までどおり止まる（作業 4 のテスト）。
5. 旧仮名の物語の一節：画面は原文、読み上げは今の仮名（作業 2 のテスト）。画面の文に `<` `&` があってもカードと確認画面で崩れない（作業 3・5 のテスト）。

## 決め（Claude の判断。設計に無い所）

- R1 数字の画面の長さ：読み上げが 8 秒に足りない数字の段落は、段落のあとに無音を足して 8 秒にする（音声の段で足す。画面は段落の長さのまま切り替わる）。次の段落に画面を延ばす形は、次も数字の段落のときに 8 秒を守れないので採らない。形式 S だけ。
- R2 画面の作り方：形式 S のカードは台本の `screen` の層から作る（段落の `visual` は使わない）。数字の項目が 1 つだけの段落は、今のグラフのカード（比べる鍵は折れ線 `line_chart`、1 点は `chart`）にし、見出しは確かめた短い言い方（`{{stat_name:鍵}}`）。数字が 2 つ以上・数字とほかの項目が混ざる段落・数字の無い項目（研究・昔の人・問いと答え・物語の作品名・事実）の段落は、新しい文字のカード `screen_card` に、項目を層の順に並べる。項目の無い段落は今までどおり写真。
- R3 物語の一節のカード：同じ段落に付いた事実の項目（時代の言葉の補足。4 版への意見「画面上の補足で良い」）を、一節のカードの下に小さく出す（`note`）。
- R4 文字の項目は、写真に重ねず、1 枚のカードにする（v1。重ねる形はあとで）。
- R5 G7（長さ）：形式 S は、全体の長さ（settings の `[episode] min_sec`〜`max_sec`）だけを承認の止めにし、章の長さは台本の段と同じ目安（章の `target_sec` × (1 ± `[script] length_tolerance`)）から外れたら注にする（台本の段も章の長さは注で進む。docs/script_s.md）。
- R6 説明欄：台本の `description` の層を、⑤「この動画で使った調査・データ」のすぐ下の新しい節「▼数字と研究のくわしい説明」に入れる。この節だけは数字を書いてよい（D-036 の「説明欄に調査の数値を書かない」は、2026-12-09 のオーナーの決め（CLAUDE.md）で形式 S のこの節だけ置き換わる。decisions.md に書く）。物語の出典の行（`{{source:…}}`）は ④ に同じ出典があるので入れない。
- R7 つかみ（①）：形式 S は、最初の章の、統計・研究の記号（`{{stat…}}`・`{{finding…}}` で始まる記号）の無い最初の語りの段落の文。無ければつかみの節を出さない。
- R8 台帳の問題：確かめた短い言い方が足りない（`s_run.short_problems`）は承認の止め。先人の注（`senjin_issues`）と、企画のあとで変わった的（`target_issues`）は注。
- R9 物語の一節の読み方：形式 S も A〜D と同じ `writer.read_as(候補)`（新字新仮名の日本語は原文、旧字・旧仮名・外国語は読みだけ今の仮名。2026-11-20 の利用者の判断）。今は形式 S がいつも「原文」になっている。
- R10 やらないこと：VOICEVOX の辞書に昔の人・事実の人名を足すこと（読み違いは確認画面で聞いて config/readings.csv で直す）、BGM、棒グラフ（見本 5 版の bars）、形式 S のサムネイルの作り直し。

---

### Task 1: 形式 S の回を読み込み、台帳の問題で止め、長さを形式 S の決まりで見る

**Files:**
- Modify: `src/koten/media/produce.py`（`load_episode`・5 つの step・`step_render` の G7・`blockers_for`）
- Modify: `src/koten/media/prepare.py`（`chapter_ranges` に形式 S の範囲を足すか、新しい `s_chapter_ranges`）
- Modify: `src/koten/cli.py`（`_media_errors`・承認・`sources todo`・`_episode_claims`・画面の一覧の `load_episode`／`EpisodeData.load` の呼び出し）
- Create: `tests/test_produce_s.py`

**Interfaces:**
- Consumes: `EpisodeData.load(conn, ssd_root, episode_id, config_dir=None)`（src/koten/script/data.py）、`s_run.short_problems(data) -> list[str]`、`ShortLinesError`・`SenjinError`・`TargetsError`（今 cli.py の `script --show` が捕まえているもの）。
- Produces:
  - `load_episode(conn, ssd_root: Path, episode_id: str, config_dir: Path | None = None) -> Episode`。step_voice・step_visuals・step_render・step_kit・step_review と cli の承認・`sources todo`・`_episode_claims` は `s.config_dir` を渡す。
  - `s_chapter_ranges(script: dict, tolerance: float) -> dict[str, tuple[float, float]]`：形式 S の章ごとに `(target_sec × (1 − tolerance), target_sec × (1 + tolerance))`（`target_sec` が [下, 上] のときはその 2 つ）。
  - 形式 S の `verification["G7"]` は `{"ok", "issues", "notes", "total_sec"}`：`issues` は全体の長さだけ（`g7_issues(manifest, {}, total=…)`）、`notes` は章の長さの文（`g7_issues` の章の文と同じ書き方）。A〜D は今のまま（`notes` を書かない）。
  - `blockers_for` は、形式 S のとき `short_problems(ep.data)` を止める理由に、`ep.data.senjin_issues`・`ep.data.target_issues`・`verification["G7"]["notes"]` を注に足す。
  - tests/test_produce_s.py に、形式 S の台本まで済んだ回と、偽の VOICEVOX を使う settings を作るフィクスチャ `s_produce(tmp_path)`（作業 2〜5 も使う）。作り方：tests/test_placeholders_s.py の `s_env`・`planned`（autouse の `_targets_by_tier` も import する）と tests/test_script_s.py の `Writer`・`Judge`・`run()` で script_done まで進め、tests/test_produce.py の `_settings_for` と同じやり方で photos・`[voicevox]`・`[video]`（320×180・10fps）・`[episode] min_sec = 1`・`max_sec = 10000` を書き、VOICEVOX は `VoicevoxClient(ENDPOINT, 3, client=httpx.Client(transport=httpx.MockTransport(FakeEngine())))`。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_produce_s.py）
  - `test_voice_resolves_s_marks`：`step_voice` が通り、manifest のどの段落の display にも `{{` が無く、`stat_name` の記号の所に short_lines.csv の say_ja の文が入っている。
  - `test_short_line_removed_after_script_blocks`：台本のあとで config/short_lines.csv から回で使った行を 1 つ消す → `koten produce --episode <ID> --to voice` が終了コード 1 で、出力に「短い言い方」と `short todo` が入り、`Traceback` が入らない（typer の CliRunner）。
  - `test_broken_ledger_is_a_message`：config/coping_targets.yaml を読めない形にする → 同じコマンドが終了コード 1・`Traceback` なし。
  - `test_blockers_list_missing_short_line`：音声のあとで短い言い方の行を消し、`blockers_for(s, load_episode(…, s.config_dir), holds=[], media=…)` の止める理由に `short todo` の文がある。
  - `test_s_g7_chapter_lengths_are_notes`：`s_chapter_ranges({"chapters":[{"chapter_id":"ch0","target_sec":100}]}, 0.3) == {"ch0": (70.0, 130.0)}`。形式 S の回を音声・画面・動画まで作ると（ffmpeg・Playwright が無ければ skip）、章が目安から外れても `verification["G7"]["ok"]` は全体の長さだけで決まり、外れた章は `notes` と `blockers_for` の注に出る。
- [ ] **Step 2: テストが失敗するのを確かめる**：`uv run pytest tests/test_produce_s.py -v` → `test_voice_resolves_s_marks` が `UnresolvedPlaceholder`（確かめた短い言い方が無い）で失敗。
- [ ] **Step 3: 作る**：上の Interfaces のとおり。`_media_errors` に 3 つのエラーを足し、今の文（`script --show` と同じ）で出す。`tolerance` は `ScriptConfig` と同じ settings の `[script] length_tolerance`。
- [ ] **Step 4: 確かめる**：`uv run pytest tests/test_produce_s.py tests/test_produce.py tests/test_approve_story.py tests/test_render.py -q` が通る。`uv run ruff check .` がきれい。
- [ ] **Step 5: コミット**：`git add src/koten/media/produce.py src/koten/media/prepare.py src/koten/cli.py tests/test_produce_s.py` → `git commit -m "produce: load format S episodes with ledgers, stop on missing short lines, S chapter lengths as notes"`

### Task 2: 音声：物語の一節の読み方と、数字の画面の 8 秒

**Files:**
- Modify: `src/koten/script/s_writer.py`（一節の段落の `read_as`）
- Modify: `src/koten/media/model.py`（`Line.hold_sec`）
- Modify: `src/koten/media/prepare.py`（`prepare_lines`）
- Modify: `src/koten/voice/synth.py`（`synthesize` の無音）
- Modify: `src/koten/media/produce.py`（`step_voice` が秒を渡す）
- Modify: `config/settings.toml`（`[video] number_screen_sec = 8`）
- Test: `tests/test_s_writer.py`・`tests/test_media_prepare.py`・`tests/test_voice_synth.py`・`tests/test_produce_s.py`

**Interfaces:**
- Consumes: `writer.read_as(candidate: dict) -> str`（src/koten/script/writer.py）。作業 1 の `s_produce`。
- Produces:
  - `Line.hold_sec: float = 0.0`（この段落の音声を、次の段落の頭までで最低この秒にする。0 なら何もしない）。
  - `prepare_lines(script, resolver, overrides, words, *, number_hold: float = 0.0) -> list[Line]`：形式 S の台本で、その段落の `screen` の項目に kind が `stat` のものがあれば `hold_sec = number_hold`。A〜D と項目の無い段落は 0。
  - `synthesize(...)` は、`hold_sec > 0` の段落のあと、`段落の読み上げの長さ + 次の無音（章の最後の段落なら pause_chapter、ほかは pause_segment）` が `hold_sec` に足りなければ、その差の無音を足す。
  - `step_voice` は `float(s.section("video").get("number_screen_sec", 8))` を `number_hold` に渡す（形式 S だけ効く）。

- [ ] **Step 1: 失敗するテストを書く**
  - tests/test_s_writer.py `test_quote_read_as_follows_kana_type`：候補の `kana_type` が「新字旧仮名」なら一節の段落の `read_as` は `modern`、「新字新仮名」の日本語なら `original`。
  - tests/test_voice_synth.py `test_hold_pads_short_segment`：短い文の段落（hold 8.0）と次の段落 → 次の段落の start − この段落の start ≥ 8.0（1 フレームの誤差まで）。`test_hold_at_chapter_end`：章の最後の段落（hold 8.0）→ 章の duration − その段落の start ≥ 8.0。`test_no_hold_unchanged`：hold 0 の段落の時刻は今と同じ。`test_long_segment_not_padded`：読み上げが 8 秒より長い段落には無音を足さない。
  - tests/test_media_prepare.py `test_number_hold_only_for_s_stat_screens`：形式 S の台本で、screen に `stat` の項目がある段落だけ `hold_sec == 8.0`、研究だけの段落・項目の無い段落は 0。A〜D の台本（tests/test_media_prepare.py の今のフィクスチャ）はどの段落も 0。
  - tests/test_produce_s.py `test_old_kana_quote_read_modern`：物語の一節の候補を旧仮名（例「思ふ」を含む）にした回で `step_voice` → その段落の display は原文のまま、reading は「思う」。
- [ ] **Step 2: 失敗を確かめる**：`uv run pytest tests/test_s_writer.py tests/test_voice_synth.py tests/test_media_prepare.py tests/test_produce_s.py -q`。
- [ ] **Step 3: 作る**：上の Interfaces のとおり。s_writer は `read_as(data.candidates.get(ref, {}))` を使う（候補が無ければ今の `writer.read_as` の既定どおり）。
- [ ] **Step 4: 確かめる**：同じテストと `tests/test_produce.py`（A の回の時刻が変わらない）が通る。ruff がきれい。
- [ ] **Step 5: コミット**：`git commit -m "voice: S quotes follow kana type; number screens hold 8 s with trailing silence"`（変えたファイルだけ add）

### Task 3: 画面：形式 S の画面の文字をカードにする

**Files:**
- Create: `src/koten/media/s_screens.py`
- Create: `templates/screen_card.html`
- Modify: `templates/quote_card.html`（`${note}`）
- Modify: `src/koten/media/model.py`（`CardSpec.lines`・`CardSpec.note`）
- Modify: `src/koten/visuals/cards.py`（`CARD_TEMPLATES` に `screen_card`、値の差し込み）
- Modify: `src/koten/media/produce.py`（`step_visuals` が形式 S なら `s_card_specs`）
- Test: `tests/test_s_screens.py`（新しい）・`tests/test_visuals.py`・`tests/test_produce_s.py`

**Interfaces:**
- Consumes: 台本の章の `screen`（`{"seg_id","kind","text"}`。kind は stat・finding・senjin・thesis・story・fact・source。text は記号のまま。src/koten/script/s_layers.py `screen_items`）、`Resolver.resolve(text)`、今の `prepare.card_specs` の一節・章の題・統計のカードの作り方（同じ値の作り方を使い回す。複製しない）。
- Produces:
  - `CardSpec.lines: list[dict[str, str]] = []`（screen_card：`{"kind": 項目の kind, "text": 差し込んだ文}` を層の順に）、`CardSpec.note: str = ""`（quote_card：一節の下に出す補足）。
  - `s_card_specs(script: dict, resolver: Resolver) -> list[CardSpec]`（src/koten/media/s_screens.py）：
    - `transition` の段落 → 今と同じ title_card。
    - 一節の段落（visual が quote_card で候補がある）→ 今と同じ quote_card。同じ段落の `fact` の項目の文を「　」でつないで `note`。
    - `stat` の項目がちょうど 1 つで、ほかの項目が `source` だけの段落 → 項目の文の最初の `{{stat_name:鍵}}` の鍵で、今と同じ統計のカード（比べる鍵は line_chart、1 点は chart）。`label` は `resolver.resolve("{{stat_name:鍵}}")`。
    - それ以外で項目のある段落 → `CardSpec(seg_id, "screen_card", lines=[…])`。
    - 項目の無い段落 → カードなし（写真）。
    - 解けない記号は `UnresolvedPlaceholder` のまま上げる（作業 1 の `_media_errors` が文にする）。
  - templates/screen_card.html：1920×1080。今の title_card と同じ色・フォントの並び。行ごとに `<div class="line ${kind}">`（差し込みはエスケープした HTML の行の並び 1 つ `${lines}`）。`stat` の行は大きく、`source` の行は下に小さく。長いときは quote_card と同じ文字の大きさの段（`#fit`）で収める。
  - `step_visuals`：`specs = s_card_specs(ep.script, ep.resolver) if ep.script.get("format") == "S" else card_specs(ep.script, ep.resolver)`。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_s_screens.py。台本は tests/test_s_layers.py の `s_script` か作業 1 の `s_produce` から）
  - `test_one_compare_stat_is_a_line_chart`：比べる鍵が 1 つの段落 → `type == "line_chart"`、`label` が短い言い方の文。
  - `test_two_stats_in_one_paragraph_show_both`：数字の項目が 2 つの段落 → `screen_card` 1 枚で、`kind == "stat"` の行が 2 つ、どちらも数（DB の文字）を含む。
  - `test_finding_screen`：研究の段落 → `screen_card` の行が「…の研究」・調べた人の要点・限界の要点の 3 つ（短い言い方の台帳の文）。
  - `test_quote_card_note_has_fact`：事実の項目が付いた一節の段落 → `quote_card` の `note` にその事実の文。
  - `test_plain_paragraph_has_no_card`：項目の無い語りの段落にはカードが無い。
  - `test_no_marks_left`：どの CardSpec の title・text・label・note・lines にも `{{` が無い。
  - tests/test_visuals.py `test_screen_card_renders_and_escapes`（Playwright が無ければ skip）：行に `<b>&` を入れた screen_card が PNG になり、テンプレートに渡る文字がエスケープされている（`_values` か差し込みの関数を直接見る）。`test_quote_card_note_escaped`：同じく note。
  - tests/test_produce_s.py `test_visuals_draw_s_screens`（skip の条件は同じ）：`step_visuals` のあと、研究の段落と数字 2 つの段落に cards/<seg_id>.png があり、shots.json のその段落のショットが still。
- [ ] **Step 2: 失敗を確かめる**：`uv run pytest tests/test_s_screens.py tests/test_visuals.py tests/test_produce_s.py -q`。
- [ ] **Step 3: 作る**：上の Interfaces のとおり。
- [ ] **Step 4: 確かめる**：同じテストと `tests/test_produce.py tests/test_media_prepare.py` が通る（A〜D のカードは変わらない）。ruff がきれい。
- [ ] **Step 5: コミット**：`git commit -m "visuals: draw format S screen layer (stat charts, text cards, quote notes)"`

### Task 4: 説明欄：形式 S の「くわしい説明」の節とつかみ

**Files:**
- Modify: `src/koten/media/model.py`（`KitInput.details`）
- Modify: `src/koten/media/prepare.py`（`kit_input` と `_hook`）
- Modify: `src/koten/publish_kit/kit.py`（`build_description` の新しい節、`_check`）
- Test: `tests/test_publish_kit.py`・`tests/test_media_prepare.py`・`tests/test_produce_s.py`

**Interfaces:**
- Consumes: 台本の `description`（記号のままの文の並び。src/koten/script/s_layers.py `description_lines`）。
- Produces:
  - `KitInput.details: list[str] = []`（差し込んだ文。形式 S だけ）。
  - `kit_input(...)` は形式 S のとき、`script["description"]` の各行を `resolver.resolve` して `details` に入れる。`{{source:` を含む行は入れない（R6）。同じ文は 1 回だけ。
  - `build_description`：⑤ の節のすぐ下に、`details` があれば「▼数字と研究のくわしい説明」と各行。無ければ節ごと出さない（A〜D は今と同じ文字列）。
  - `_check`：`SURVEY_NUMBER` を見る所に `details` は入れない（R6）。差し込み忘れの記号・`<` `>`・5000 字の上限は、今までどおり全文で見る。
  - `_hook`：形式 S は R7。A〜D は今のまま。

- [ ] **Step 1: 失敗するテストを書く**
  - tests/test_publish_kit.py `test_details_section_after_data`：`details=["週60時間以上…は2018年の…から2025年の…に減った。"]` の KitInput → 説明欄で「▼この動画で使った調査・データ」の節のあとに「▼数字と研究のくわしい説明」と その文。`DescriptionError` にならない。
  - `test_numbers_still_blocked_in_hook`：同じ KitInput で hook に「51.6%」→ `DescriptionError`（つかみ）。
  - `test_no_details_no_section`：`details=[]` → 見出しが出ない。A〜D の今の期待の文字列のテストが変わらず通る。
  - `test_details_over_limit`：長い details で 5000 字を超える → `DescriptionError`（上限の文）。
  - tests/test_media_prepare.py `test_s_details_resolved_without_source_lines`：形式 S の台本 → `details` に統計の正確な文・「調べた人：」・「限界：」の行があり、`{{` が無く、`{{source:` の行の文が無い。`test_s_hook_skips_stat_paragraphs`：最初の章の最初の段落に `{{stat_name:…}}` があり 2 つめに記号が無い → hook は 2 つめの段落の文。
  - tests/test_produce_s.py `test_kit_has_details`（skip の条件は作業 3 と同じ）：`step_kit` のあと kit/description.txt に「▼数字と研究のくわしい説明」と、研究の「限界：」の行。
- [ ] **Step 2: 失敗を確かめる**：`uv run pytest tests/test_publish_kit.py tests/test_media_prepare.py tests/test_produce_s.py -q`。
- [ ] **Step 3: 作る**：上の Interfaces のとおり。
- [ ] **Step 4: 確かめる**：同じテストと `tests/test_produce.py` が通る。ruff がきれい。
- [ ] **Step 5: コミット**：`git commit -m "kit: format S details section (exact stats, research population and limits) and hook"`

### Task 5: 確認画面・CLI の案内・文書・Mac の受け入れの手順

**Files:**
- Modify: `src/koten/media/model.py`（`ReviewBundle.thesis`）
- Modify: `src/koten/media/produce.py`（`step_review`）
- Modify: `src/koten/review/page.py`（「この回の筋」の節、形式 S の台本の行）
- Modify: `src/koten/cli.py`（`koten script` のあとの案内）
- Modify: `docs/m6_design.md`・`docs/script_s.md`・`docs/decisions.md`
- Test: `tests/test_review.py`・`tests/test_produce_s.py`

**Interfaces:**
- Consumes: `koten.story.thesis.thesis_card(plan, strengths) -> ThesisCard(lines: list[tuple[str, str]], sha)`、`koten.findings.strength_label`、`s_run.render_s(script, data) -> list[str]`（語り・「画面：」の行・「説明欄：」の行）。
- Produces:
  - `ReviewBundle.thesis: list[tuple[str, str]] = []`。
  - `step_review`：形式 S のとき `thesis = thesis_card(ep.data.plan, {fid: strength_label(f) for fid, f in ep.data.findings.items()}).lines`、`script_lines = render_s(ep.script, ep.data)`。A〜D は今のまま。
  - `build_review_html`：`thesis` があれば、承認できない理由の節のすぐ下に「この回の筋」の節（`見出し：文` の行。エスケープ）。
  - `koten script` のあとの形式 S の案内（cli.py の「形式 S の確認画面は段3-3 で作る」の所）：`--show` の案内に続けて「確かめが済んだら uv run koten produce --episode latest で音声・画面・確認画面を作る」。
  - 文書：docs/m6_design.md に「形式 S」の節（R1〜R10 の要点・`s_card_specs`・`screen_card`・`details`・G7 の注）。docs/script_s.md の「音声と画面は 段3-3 のあと。」を、produce の流れと確認画面の見方に書き換える。docs/decisions.md に「2026-12-16 段3-3 で決めたこと」（R1〜R10。D-036 の形式 S の置き換え）と、マイルストーンの表に「統計から考える回（形式 S）段3-3 音声・画面・説明欄」の行（状況・残りの Mac の受け入れ）。

- [ ] **Step 1: 失敗するテストを書く**
  - tests/test_review.py `test_thesis_section_escaped`：`thesis=[("問い", "<b>仕事は</b>")]` の ReviewBundle → HTML に「この回の筋」と `&lt;b&gt;` があり、`<b>仕事は` が無い。`test_no_thesis_no_section`：空なら節が無い。
  - tests/test_produce_s.py `test_review_page_shows_s_layers`（skip の条件は作業 3 と同じ）：`produce` の 5 つの段のあと、exports/<回>/review.html に「この回の筋」「画面：」「説明欄：」があり、`{{` が無い。
- [ ] **Step 2: 失敗を確かめる**：`uv run pytest tests/test_review.py tests/test_produce_s.py -q`。
- [ ] **Step 3: 作る**：上の Interfaces のとおり。
- [ ] **Step 4: 確かめる**：`uv run pytest -q`（全部）と `uv run ruff check .`。
- [ ] **Step 5: コミット**：`git commit -m "review: format S page (thesis, screen and description layers); docs for stage 3-3"`
- [ ] **Step 6: Mac での受け入れ（オーナーの作業。報告で頼む。設計 §11）**：`git pull` → `uv sync --extra ml --extra video` → `uv run koten db init && uv run koten findings build && uv run koten facts build && uv run koten story build` → `uv run koten script --episode latest --force`（E20261215-02 を作り直す。2026-12-16 の質問1「はい」で、動画を作る直前に作り直すと決めた）→ `uv run koten sources todo --episode latest`（変われば commit・push → 確かめ）→ `uv run koten produce --episode latest` → HDD の exports/<回>/review.html を開いて聞く。オーナーが聞いて、直す点を次の版に（設計 §11）。
