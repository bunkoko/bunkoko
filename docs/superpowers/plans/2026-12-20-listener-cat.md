# 聞き手の猫の合いの手（形式 S）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> 作る人へ：サブエージェントを作らない。作業ごとにテストを足して通し、`git add` はファイルを名指しで（`-A`・`-f` を使わない。.superpowers/ を入れない）commit する。push はしない。commit の最後に次の 2 行を入れる：
> `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` と `Claude-Session: https://claude.ai/code/session_01JrevJT1Wk5mWTdYxx8aqmH`。

**Goal:** 形式 S の台本の決まった所に、聞き手の猫の短い言葉（猫使ビィの声）を入れ、画面を切り替えずに左下へ猫と言葉を重ね、字幕と説明欄のクレジットに出す（猫を入れると指定した回だけ）。

**Architecture:** 置き場所はプログラムが決め（新しい `src/koten/script/s_listener.py`）、言葉は書き手（AI）が章の JSON の `listener` に書く。台本の段に種類 `listener` を足し（台本の版 1.6）、検査（s_checks）・判定役（s_judge）・声（2 つ目の VoicevoxClient）・画面（ショットの重ね絵と ffmpeg の overlay）・説明欄（クレジット）・確認画面がそれを扱う。猫を入れない回は、書き手への指示・判定役への入力・台本・音声・画面が今と同じ。

**Tech Stack:** Python 3.13・uv・pytest・ruff（行 100 字）・Playwright（Chromium）・ffmpeg・VOICEVOX エンジンの HTTP API。

**Spec:** `docs/superpowers/specs/2026-12-20-listener-cat-design.md`（2026-12-20 オーナー「5.はい」。具体例はアーティファクト「聞き手の猫の合いの手の具体例」）

## Global Constraints

- 猫は説明しない：数字（0〜9・０〜９と数の言葉）・年・研究・調査・提案・事実（人名・作品名・地名・出来事）・評価（多い・少ない・効きそう）を言わない。猫の文に記号（`{{…}}`）を一つも入れない。
- 猫の文は 1 か所に 1〜2 文。字数の上限は無い（2026-12-20 オーナー「1箇所25字の制限はなくて良い」）。です・ます体にしない（くだけた言い方）。
- 置き場所は `open`（章の頭の素朴な問い）・`after_stat`（章で初めて数字が出た段落のあとの驚き）・`after_story`（物語の一節のあとの最初の語りの段落のあとの気持ち）の 3 種類だけ。はじめの章・おわりの章・答えをまとめる章（recap）には置かない。人の一言の章の最後の段落のあとには置かない。1 回に 8 か所まで。
- 猫の文で前を指さない（「さっき」「前の章」・こそあど言葉。`koten.vague.pointing_phrases`）。指すものがあいまいな言い方（`koten.vague.vague_phrases`）も使わない。
- 声：猫の声は猫使ビィのノーマル。speaker ID は 58（VOICEVOX の音声モデルの対応表 github.com/VOICEVOX/voicevox_vvm の README「13.vvm｜猫使ビィ｜ノーマル｜58」。Mac のエンジンの /speakers で確かめる）。audio_query と synthesis には、同じクライアントの同じ speaker ID を渡す（CLAUDE.md）。
- クレジット：猫を入れた回だけ、説明欄の行を `音声：VOICEVOX:青山龍星、VOICEVOX:猫使ビィ` にする（settings の `credit` と `listener_credit` を「、」でつなぐ）。
- 画面：猫の段で新しい画面を出さない。出ている画面の左下に猫の絵と言葉の枠を重ねる。字幕は猫の文の頭に `猫：`。
- 猫を入れない回は今と同じ（書き手の指示・出力の形・判定役の入力と答えの形・台本・音声・画面・説明欄）。
- 出した版のプロンプト（script_v11・judge_v8・script_v12・judge_v9・story_select_v3）は書き換えない。猫の指示はコードの文（`S_LISTENER_GUIDE`・`S_LISTENER_JUDGE_NOTE`）で、猫を入れる回だけに渡す。`prompts/script_v13.md`・`prompts/judge_v10.md` も変えない。
- コメントと利用者への文は日本語。新しい外部アクセスは作らない。

## 決めたこと（設計から変えた所。作る前に decisions.md に書く：Task 8）

- R1 `open` の位置：対処法の章（`COPING_ROLES`）は章の頭が問いなので、問いの前に置かず、提案の記号 `{{proposal:…}}` を含む最初の語りの段落の前に置く（その段落に `{{question:…}}`・`{{question2:…}}` もあれば置かない）。対処法の章では、企画の順で最初の対処法の章だけに置く。答えをまとめる章（回の問いを読む章）には置かない。オーナーに見せた具体例（例2・例3）と同じ並び。
- R2 書き手には、その章で置ける鍵だけを、出力の形（JSON Schema）の必須の鍵として渡す。ほかの鍵が来ても使わない（設計の「置けない鍵が来たら検査で止める」の代わり）。
- R3 猫を入れる指定は `koten script --listener`（`--no-listener` で外す）。企画の `listener` を書き換えて保存する（今の回でも試せる）。`koten plan --listener` は作らない。
- R4 声の分け方は段の種類（`Line.kind == "listener"`）で決める（`Line.speaker` は足さない）。音声の記録は `VoiceManifest.listener_speaker_id: int | None`（設計の `speakers` の代わり。前の記録も読める）。
- R5 重ね絵は `Shot.overlays`（ショットの頭からの秒で、いつからいつまで重ねるか）にし、ffmpeg の overlay（`enable='between(t,a,b)'`）で重ねる。
- R6 猫の絵は settings の `[listener] cat_image`（ChatGPT で作った透明な PNG をオーナーが置く。相対パスはリポジトリの頭から）。無いあいだは「猫」の名札つきの言葉の枠だけを重ね、画面の注意に書く（承認は止めない）。
- R7 置ける所に必ず書かせる（必須の鍵）。位置が見つからない所（下の Task 1）は黙って置かない。

## Review Focus

1. 猫の段が語りとして数えられる：今の検査（語りの文の検査・要る記号・繰り返し・「試してみてほしい」の数・章の字数）が猫の文で落ちたり数えたりしない（Task 3 のテスト）。
2. 位置が見つからない章：物語の一節のあとに語りが無い・人の一言の章で一節のあとの語りが最後の段落・提案と問いが同じ段落・数字の記号が無い章でも、落ちずに猫を置かない（Task 1 のテスト）。
3. 前の形のファイル：`listener_speaker_id` の無い音声の記録、`overlays` の無い shots.json、`listener` の無い企画が今までどおり読める（Task 1・6・7 のテスト）。
4. 数字の段落のすぐあとの猫：数字の画面を長めに出す無音（hold）が猫の前に入らず、猫の言葉も数字の画面の時間に数える（Task 6 のテスト）。
5. 猫を入れない回が今と同じ：書き手への指示と出力の形、判定役への入力と答えの形、台本の段の ID が変わらない（Task 2・4 のテスト）。

---

### Task 1: 置き場所と台本の形（s_listener・スキーマ）

**Files:**
- Create: `src/koten/script/s_listener.py`
- Modify: `src/koten/script/schema.json`、`src/koten/script/s_writer.py`（`S_SCHEMA_VERSION` だけ）
- Test: `tests/test_s_listener.py`

**Interfaces:**
- Produces（`koten.script.s_listener`）：
  - `LISTENER_KIND = "listener"`、`LISTENER_SLOTS = ("open", "after_stat", "after_story")`、`LISTENER_MAX = 8`、`CAT_PREFIX = "猫："`
  - `listener_on(plan: dict) -> bool`（`plan.get("listener") is True`）
  - `plan_slots(plan: dict) -> dict[str, tuple[str, ...]]`：企画の章の ID → その章で置ける鍵（企画の章の順。猫を入れない企画は空の dict）
  - `place(segments: list[dict], role: str, slots: tuple[str, ...], lines: dict[str, str], *, take_chapter: bool) -> list[dict]`：ID の無い段の並び（build の途中の形）に、`{"kind": "listener", "slot": 鍵, "text": 文}` を差し込んだ新しい並び
  - `is_listener(seg: dict) -> bool`
  - `S_SCHEMA_VERSION = "1.6"`（s_writer。形式 S の台本はいつも 1.6）

- [ ] **Step 1: 失敗するテストを書く**（`tests/test_s_listener.py`。企画は `{"listener": True, "chapters": [{"chapter_id": "ch0", "role": "opening"}, …]}` の最小の dict で作る）

```python
def test_plan_slots_by_role():
    plan = {"listener": True, "chapters": [
        {"chapter_id": "ch0", "role": "opening"}, {"chapter_id": "ch1", "role": "stats_past"},
        {"chapter_id": "ch2", "role": "stats_now"}, {"chapter_id": "ch3", "role": "study"},
        {"chapter_id": "ch4", "role": "coping_work"}, {"chapter_id": "ch5", "role": "coping"},
        {"chapter_id": "ch6", "role": "recap"}, {"chapter_id": "ch7", "role": "story"},
        {"chapter_id": "ch8", "role": "ending"}]}
    assert plan_slots(plan) == {
        "ch1": ("open", "after_stat"), "ch2": ("open", "after_stat"), "ch3": ("open",),
        "ch4": ("open",), "ch7": ("open", "after_story")}
    assert sum(map(len, plan_slots(plan).values())) <= LISTENER_MAX
    assert plan_slots({**plan, "listener": False}) == {} and plan_slots({"chapters": []}) == {}

def test_place_open_after_title_and_after_stat():
    segs = [{"kind": "transition", "text": "いま"},
            {"kind": "narration", "text": "{{stat_value:k@2025}}だった。"},
            {"kind": "narration", "text": "では、どうするか。"}]
    out = place(segs, "stats_now", ("open", "after_stat"),
                {"open": "ほかにもいるのかな。", "after_stat": "へえ、そうなんだ。"}, take_chapter=False)
    assert [s["kind"] for s in out] == ["transition", "listener", "narration", "listener", "narration"]
    assert [s.get("slot") for s in out if is_listener(s)] == ["open", "after_stat"]

def test_place_open_before_proposal_not_before_question():
    segs = [{"kind": "transition", "text": "どうすれば"},
            {"kind": "narration", "text": "{{question:t}}"},
            {"kind": "narration", "text": "{{answer:t}}。{{proposal:t}}"}]
    out = place(segs, "coping_work", ("open",), {"open": "でも、怒られそうだな。"}, take_chapter=False)
    assert [s["kind"] for s in out] == ["transition", "narration", "listener", "narration"]
    same = [segs[0], {"kind": "narration", "text": "{{question:t}}{{proposal:t}}"}]
    assert not any(is_listener(s) for s in place(same, "coping_work", ("open",), {"open": "x"}, take_chapter=False))

def test_place_after_story_skips_last_paragraph_of_take_chapter():
    segs = [{"kind": "transition", "text": "物語"}, {"kind": "quote", "text": "{{quote:c}}"},
            {"kind": "narration", "text": "庄造はリリーを待つ。"}]
    lines = {"after_story": "わかる気がする。"}
    assert any(is_listener(s) for s in place(segs, "story", ("after_story",), lines, take_chapter=False))
    assert not any(is_listener(s) for s in place(segs, "story", ("after_story",), lines, take_chapter=True))
    assert not any(is_listener(s) for s in place(segs[:2], "story", ("after_story",), lines, take_chapter=False))

def test_place_ignores_empty_and_unknown_keys():
    segs = [{"kind": "transition", "text": "t"}, {"kind": "narration", "text": "a。"}]
    out = place(segs, "study", ("open",), {"open": "  ", "after_story": "x"}, take_chapter=False)
    assert out == segs

def test_schema_accepts_listener_segment_and_old_scripts():
    # 版 1.6 の台本に {"seg_id": "ch1-l1", "kind": "listener", "slot": "open", "text": "…"}（visual なし）
    # が通り、listener でない段に visual が無ければ通らない。版 1.5 の台本も通る
    ...
```
`test_schema_accepts_listener_segment_and_old_scripts` は、`tests/test_script_s.py` か今のスキーマのテストにある台本の作り方を使って書く（listener の段に `visual` があれば通らない・`slot` が無ければ通らない も足す）。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_s_listener.py -q` → ImportError で FAIL

- [ ] **Step 3: `s_listener.py` を作り、スキーマを直す**
  - `plan_slots`：役ごとの鍵は `stats_past`・`stats_now` → `("open", "after_stat")`、`study` → `("open",)`、`COPING_ROLES` → 企画の順で最初の 1 章だけ `("open",)`、`story` → `("open", "after_story")`。企画の最初の章と最後の章、`opening`・`ending`・`recap` は置かない。合計が `LISTENER_MAX` を超えたら、企画の後ろの章の鍵から外す。
  - `place` の位置：`open` は見出し（transition）のすぐあと（見出しが無ければ頭）。ただし `COPING_ROLES` は R1 の位置。`after_stat` は統計の記号（`koten.script.placeholders.STAT_KINDS`）を含む最初の語りの段落のすぐあと。`after_story` は最初の quote のあとの最初の語りの段落のすぐあと（その段落が並びの最後で `take_chapter` なら置かない）。位置が無い・文が空の鍵は置かない。`slots` に無い鍵は使わない。
  - schema.json：`schema_version` に `"1.6"`、段の `seg_id` を `^ch\d+-(s|l)\d+$`、`kind` に `"listener"`、`slot`（3 つの enum）を足す。`required` から `visual` を外し、`allOf` に「kind が listener なら `slot` が必須で `visual` を持たない、そうでなければ `visual` が必須」を足す。
  - `S_SCHEMA_VERSION = "1.6"`。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_s_listener.py tests/test_s_writer.py tests/test_script_s.py -q` → PASS（版 1.5 を決め打ちしたテストがあれば 1.6 に直す）

- [ ] **Step 5: Commit** — `git add src/koten/script/s_listener.py src/koten/script/schema.json src/koten/script/s_writer.py tests/test_s_listener.py`（直したテストも）→ `git commit -m "feat: listener slots and script shape for the listener cat"`

### Task 2: 書き手（指示・出力の形・段の ID）

**Files:**
- Modify: `src/koten/script/s_writer.py`、`src/koten/script/s_listener.py`
- Test: `tests/test_s_writer.py`

**Interfaces:**
- Consumes: Task 1 の `plan_slots`・`place`・`is_listener`・`LISTENER_SLOTS`
- Produces:
  - `s_listener.S_LISTENER_GUIDE: str`、`s_listener.listener_guide(slots: tuple[str, ...]) -> str`（置ける鍵と、それぞれの位置の説明を足した文）
  - `s_listener.chapter_schema(base: dict, slots: tuple[str, ...]) -> dict`（`base` に必須の `listener` オブジェクト（鍵は slots、どれも必須の文字列、ほかの鍵は不可）を足した写し。slots が空なら `base` をそのまま返す）
  - `SWriter.build(chapter, raw, candidates=None, *, slots: tuple[str, ...] = (), take_chapter: bool = False) -> dict`：段の ID は、猫でない段が今までどおり `chN-s1…`、猫の段が `chN-l1…`

- [ ] **Step 1: 失敗するテストを書く**（今の `tests/test_s_writer.py` の偽の LLM と企画の作り方を使う）
  - `test_listener_guide_and_schema_only_when_on`：`listener` の無い企画では、LLM に渡る user の文に `S_LISTENER_GUIDE` の頭の文が無く、渡る schema が `S_CHAPTER_SCHEMA` と同じ。`listener: True` の企画の stats_now の章では、user の文に `listener_guide(("open", "after_stat"))` が入り、schema の `required` に `"listener"`、`properties.listener.required == ["open", "after_stat"]`、`properties.listener.additionalProperties is False`。
  - `test_build_places_listener_with_own_ids`：偽の LLM が `{"title": "いま", "paragraphs": ["{{stat_value:k@2025}}だった。", "では。"], "episode_title": "", "comment_prompt": "", "listener": {"open": "ほかにもいるのかな。", "after_stat": "へえ。"}}` を返すと、章の段の ID と種類が `[("ch2-s1","transition"),("ch2-l1","listener"),("ch2-s2","narration"),("ch2-l2","listener"),("ch2-s3","narration")]`。猫の段は `visual`・`facts`・`findings` を持たない。
  - `test_build_without_listener_keeps_ids`：`listener` の無い企画で同じ答え（`listener` の鍵つき）を返しても、猫の段は無く、ID は `ch2-s1…s3`。
  - `test_take_chapter_passed_for_human_take_chapter`：企画で `human_take: true` の物語の章では `take_chapter=True` で build される（物語の一節のあとの語りが最後の段落なら猫を置かない）。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_s_writer.py -q -k listener` → FAIL

- [ ] **Step 3: 作る**
  - `S_LISTENER_GUIDE`（日本語。決まった文）：聞き手の猫の役（見る人の驚き・気持ち・素朴な問いを先に口にする）、言ってよいこと（驚き・気持ち・素朴な問い）、言わないこと（Global Constraints の 1 行目の全部・語り手の言葉の言い直し・前を指す言い方・効き目・提案）、くだけた言い方で 1〜2 文、出力の `listener` の鍵ごとに書く、決まった言い回しを毎回使わない。手本の文を丸ごと書かない（写させないため）。
  - `listener_guide(slots)`：`S_LISTENER_GUIDE` に「この章で書く所：」と鍵ごとの位置の説明（open：章の頭（対処法の章は提案の前）・after_stat：数字のすぐあと・after_story：物語の一節のあとの語りのあと）を足す。
  - `write_chapter`：`slots = plan_slots(data.plan).get(chapter["chapter_id"], ())`。slots があれば `_guide(...)` の文の後ろに `listener_guide(slots)` をつないで user の `guide` に入れ、`chapter_schema(S_CHAPTER_SCHEMA, slots)` を渡す。無ければ今と同じ。`take_chapter` は企画の章の `human_take`（無ければ企画の最後の章。`assemble` と同じ決め方）。読めなかったときの build にも同じ引数を渡す。
  - `build`：今の段の並び（ID を振る前）を作ったあと、slots があれば `place(...)` に通し、猫でない段と猫の段を別々に数えて ID を振る。章の `facts`・`findings` の集め方は今のまま（猫の段は持たない）。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_s_writer.py tests/test_s_listener.py -q` → PASS

- [ ] **Step 5: Commit** — `git commit -m "feat: writer asks for listener lines only in listener episodes"`

### Task 3: プログラムの検査（猫の文・猫の段を語りに数えない）

**Files:**
- Modify: `src/koten/script/s_checks.py`、`src/koten/script/run.py`（`chapter_length_issue` だけ）
- Test: `tests/test_s_checks.py`

**Interfaces:**
- Consumes: Task 1 の `is_listener`
- Produces: `s_checks.listener_issues(seg: dict, data: EpisodeData, names: list[str]) -> list[str]`（頭は `CHECK + "猫："`）

- [ ] **Step 1: 失敗するテストを書く**
  - `test_listener_lines_that_pass`：`"仕事が終わらないのって、段取りが下手なせいなのかな。"`・`"へえ。自分だけかと思ってた。"`・`"でも、全部ちゃんとやらないと、怒られる気がするんだけど……。"`・`"昔の人も、何かを手放せなくて困ったりしたのかな。"`・`"なんだか、わかる気がする。"` は `listener_issues` が空。
  - `test_listener_lines_that_stop`（parametrize。どれも 1 つ以上の問題）：`"4割もいるんだね。"`（数）・`"多いね。"`（評価）・`"研究でもそう言われてるよね。"`（研究）・`"先に決めれば、きっと楽になるよ。"`（効き目・提案）・`"庄造も手放せなかったんだね。"`（名前。企画の候補か事実の名前の表に「庄造」がある data で）・`"さっきの数字、すごかったね。"`（前を指す）・`"それって本当かな。"`（こそあど）・`"{{stat_value:k@2025}}なんだ。"`（記号）・`"そうなんですね。"`（です・ます）・`"一つ目。二つ目。三つ目。"`（3 文）・`"やってみるといいよ。"`（提案の形）・`"私はそう思う。"`（語り手の言い方）・`"ある調査ではそうらしい。"`（あいまい・伝聞）。
  - `test_listener_segments_are_not_narration`：猫の段を足した章で、`s_chapter_issues` の答えが猫の段を除いた章の答えと同じ（猫の文が通る文のとき）、`chapter_length_issue` の字数に猫の文が入らない、`_call_count` が猫の段の「試してみてほしい」を数えない、`s_chapter_issues` が通らない猫の文（`"多いね。"`）に `CHECK + "猫："` の問題を返す。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_s_checks.py -q -k listener` → FAIL

- [ ] **Step 3: 作る**
  - `listener_issues`：記号（`PLACEHOLDER`）・`DIGIT`・`NUMBER_CLAIM`・`QUANT_CLAIM`・`RESEARCH_WORD`・`RESEARCH_CLAIM`・`SURVEY_WORD`・`SURVEY_CLAIM`・`EFFECT_WORDS`・`HEARSAY`・`PLAIN_HEARSAY`・`vague_phrases`・`NARRATOR`・`OPINION_ENDS`・提案の形（`のがいい|といい(?:よ|ね)?|べき|してみて|やってみて`）・評価の語（`多い|少ない|すごい|効きそう|効く`）・`names`（`_typed_names`）と `fact_leaks`（`_name_issues` と同じ表）・`NAMED_BACKREF`・`さっき|先ほど|さきほど`・`pointing_phrases(text)`・`POLITE_END`（文ごと）・3 文以上（`koten.media.model.split_sentences`）。問題の文は「猫：〜を言わない（理由）「文の頭」」の形で、直し方が分かるように書く。
  - `s_chapter_issues`：`body` から猫の段を除き、猫の段ごとに `listener_issues` を足す。`_repeat_issues`・`_opinion_repeat_issues`・`_call_count` も猫の段を見ない。
  - `chapter_length_issue`：猫の段を数えない。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_s_checks.py tests/test_script_s.py -q` → PASS

- [ ] **Step 5: Commit** — `git commit -m "feat: checks for listener lines; listener segments are not narration"`

### Task 4: 判定役（猫の文を番号つきで見せる）

**Files:**
- Modify: `src/koten/script/s_judge.py`
- Test: `tests/test_s_judge.py`

**Interfaces:**
- Consumes: Task 1 の `is_listener`・`CAT_PREFIX`
- Produces: `PROBLEMS` に `"listener_claim": "猫が、説明・数・研究・提案・事実・評価を言っている"`、`"listener_off": "猫の言葉が置き場所に合わない・前を指す・長い"`。`s_verdict(sents, got, resolver=None, *, listener: frozenset[int] = frozenset())`（`listener` は猫の文の番号。猫の文でない番号の `listener_*` は使わない）。`S_LISTENER_JUDGE_NOTE: str`。

- [ ] **Step 1: 失敗するテストを書く**（今の偽の LLM を使う）
  - `test_judge_input_unchanged_without_listener`：猫の段の無い章では、LLM に渡る user の文と schema が今と同じ（`S_JUDGE_SCHEMA` の enum に `listener_*` が無い）。
  - `test_judge_numbers_listener_lines`：語り 2 文・猫 1 文の章（並びは語り・猫・語り）で、番号つきの文が `"1. …\n2. 猫：…\n3. …"`、user の文の後ろに `S_LISTENER_JUDGE_NOTE`、schema の enum に `listener_claim`・`listener_off` がある。
  - `test_listener_problem_only_on_cat_lines`：答えが `[{"n":1,"problems":["listener_claim"]},{"n":2,"problems":["listener_off"]},{"n":3,"problems":[]}]` なら、問題は 2 文目の `listener_off` だけ。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_s_judge.py -q -k listener` → FAIL

- [ ] **Step 3: 作る**：`judge` は段の順に語りと猫の文を集め（猫の文の番号を覚え）、猫の文があるときだけ、番号の行に `CAT_PREFIX` を付け、`sentences` の後ろに `S_LISTENER_JUDGE_NOTE`（「猫：」の文は聞き手の猫の言葉。猫の文だけ listener_claim・listener_off も見る。中身は Global Constraints の 1〜4 行目）をつなぎ、enum に 2 つを足した schema を渡す。`PROBLEMS` の今の鍵と `S_JUDGE_SCHEMA` は変えない。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_s_judge.py -q` → PASS

- [ ] **Step 5: Commit** — `git commit -m "feat: judge sees listener lines with two extra problem keys"`

### Task 5: 流れとコマンド（`koten script --listener`・確認用の表示）

**Files:**
- Modify: `src/koten/script/s_run.py`、`src/koten/cli.py`
- Test: `tests/test_script_s.py`

**Interfaces:**
- Consumes: Task 1〜4
- Produces: `run_s_script(..., listener: bool | None = None, ...)`（None なら企画のまま。True/False なら企画の `listener` を書き換えて、人物・入り方の書き足しと同じ所で保存し、ログに「聞き手の猫：入れる／入れない」）。`koten script --listener/--no-listener`（既定は企画のまま）。

- [ ] **Step 1: 失敗するテストを書く**（`tests/test_script_s.py` の偽の書き手・判定役で台本を最後まで作るテストにならう）
  - `test_listener_flag_saves_plan_and_places_lines`：`listener=True` で作ると、企画の `plan_json["listener"] is True`、台本に種類 `listener` の段が 1 つ以上あり、台本がスキーマを通って `script_done`。
  - `test_no_listener_flag_keeps_plan`：`listener=None` の企画（`listener` の鍵なし）は、台本に猫の段が無く、企画に `listener` の鍵が足されない。
  - `test_render_s_shows_cat_lines`：`render_s` の行に `"  猫：へえ。"` の形の行がある。
  - CLI：`koten script --episode latest --listener --settings …` が `run_s_script` に `listener=True` を渡す（今の CLI のテストの作り方で）。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_script_s.py -q -k listener` → FAIL

- [ ] **Step 3: 作る**：`render_s` は猫の段を `f"  {CAT_PREFIX}{text}"` で出す。CLI の `script` に `listener: Annotated[bool | None, typer.Option("--listener/--no-listener", help="聞き手の猫を入れる（形式 S。試しの回だけ）")] = None` を足し、形式 S のときだけ渡す（A〜D で指定したら赤で断る）。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_script_s.py tests/test_s_writer.py -q` → PASS

- [ ] **Step 5: Commit** — `git commit -m "feat: koten script --listener for format S"`

### Task 6: 声（猫使ビィ・数字の画面の長さ）

**Files:**
- Modify: `config/settings.toml`、`src/koten/media/model.py`（`VoiceManifest`）、`src/koten/voice/synth.py`、`src/koten/media/produce.py`（`step_voice`）
- Test: `tests/test_voice_synth.py`、`tests/test_produce.py`（猫の段がある回の声の段）

**Interfaces:**
- Consumes: 台本の段 `kind == "listener"`（`prepare_lines` はそのまま `Line(kind="listener", visual={})` にする）
- Produces: `synthesize(lines, out_dir, client, *, listener_client: VoicevoxClient | None = None, ...)`、`VoiceManifest.listener_speaker_id: int | None = None`、settings の `[voicevox] listener_speaker_id = 58`・`listener_credit = "VOICEVOX:猫使ビィ"`

- [ ] **Step 1: 失敗するテストを書く**
  - `test_listener_lines_use_listener_speaker`：FakeEngine で、語りの client（speaker 13）と猫の client（speaker 58）を渡し、猫の段の文の `/audio_query` と `/synthesis` はどちらも speaker 58、語りの文はどちらも 13。`manifest.listener_speaker_id == 58`、`manifest.speaker_id == 13`。
  - `test_listener_line_without_client_is_an_error`：猫の段があって `listener_client=None` なら、合成を始める前に ValueError（「猫の声」を含む文）。FakeEngine への `/audio_query` が 0 回。
  - `test_number_hold_counts_listener_speech`：hold_sec 8 の数字の段落のすぐあとが猫の段なら、数字の段落と猫の段のあいだの無音は `pause_segment` だけで、猫の段のあとで、数字の段落の頭から 8 秒に足りない分を足す（次の段落の start − 数字の段落の start ≥ 8 − 誤差）。
  - `test_old_manifest_loads`：`listener_speaker_id` の無い dict を `VoiceManifest.from_dict` で読めて None。
  - produce：猫の段がある回で settings に `listener_speaker_id` が無ければ、`step_voice` が ProduceError（settings の名前を言う）。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_voice_synth.py -q -k listener` → FAIL

- [ ] **Step 3: 作る**
  - settings.toml の `[voicevox]` に `listener_speaker_id = 58` と `listener_credit = "VOICEVOX:猫使ビィ"`（注：「聞き手の猫の声：猫使ビィのノーマル（voicevox_vvm の README で 58。Mac のエンジンの /speakers で確かめる。2026-12-20 オーナー「はい、良いです」）。audio_query と synthesis に同じ ID を渡す」）と、`[listener]` に `cat_image = ""`（注：ChatGPT で作った猫の透明な PNG。相対パスはリポジトリの頭から。空なら言葉の枠だけ）。
  - `synthesize`：猫の段は `listener_client` の作り置き（`_Cache` をもう一つ）で読む。hold は、数字の段落の次が猫の段なら、猫の段のあとで、数字の段落の頭から測って足す。
  - `step_voice`：台本に猫の段があれば `VoicevoxClient(endpoint, int(conf["listener_speaker_id"]))` を作って渡す（鍵が無ければ ProduceError）。辞書の語は語りの client で一度だけ足す（エンジンは同じ）。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_voice_synth.py tests/test_produce.py -q` → PASS（test_produce は Playwright と ffmpeg のある所で。無ければ飛ばされることをログで確かめ、この作業の報告に書く）

- [ ] **Step 5: Commit** — `git commit -m "feat: listener voice with its own VOICEVOX speaker"`

### Task 7: 画面（切り替えない・左下に重ねる）

**Files:**
- Create: `templates/listener_overlay.html`
- Modify: `src/koten/visuals/shots.py`、`src/koten/media/model.py`（`Shot`）、`src/koten/visuals/cards.py`、`src/koten/render/ffmpeg.py`、`src/koten/media/produce.py`（`step_visuals`）
- Test: `tests/test_shots.py`（無ければ今の shots のテストのファイル）、`tests/test_render.py`、`tests/test_cards.py`（今のカードのテストのファイル）

**Interfaces:**
- Produces:
  - `Shot.overlays: list[dict[str, Any]] = field(default_factory=list)`（どれも `{"image": media からの相対パス, "start": ショットの頭からの秒, "end": 秒}`）
  - `build_shots(manifest, cards, photos, *, overlays: dict[str, str] | None = None, ...)`（`overlays` は猫の段の seg_id → 重ね絵の相対パス）
  - `render_overlays(items: list[tuple[str, str]], media: Path, *, cat_image: Path | None, width: int, height: int, templates_dir: Path) -> dict[str, str]`（`(seg_id, 猫の文)` → `overlays/<seg_id>.png`。背景は透明）
  - `_encode_shot(..., overlays: list[tuple[Path, float, float]] = ())`

- [ ] **Step 1: 失敗するテストを書く**
  - `test_listener_segment_extends_previous_shot`：数字のカードの段・猫の段・写真の段の章で、猫の段の時間はカードのショットに入り（カードのショットの長さが猫の段の終わりの次の段の start まで）、猫の段の頭で新しいショットが始まらない。章の頭の見出しのカードのあとの猫の段も、見出しのカードのショットに入る。
  - `test_overlay_times_are_relative_to_shot`：猫の段が 10.0〜12.5 秒、そのショットが 8.0 秒から始まるなら、`overlays == [{"image": "overlays/ch1-l1.png", "start": 2.0, "end": 4.5}]`。写真の区切りをまたぐ猫の段は、両方のショットに切って入る。
  - `test_old_shots_json_loads`：`overlays` の無い shots.json を `ShotList.from_dict` で読めて空のリスト。
  - `test_render_overlays_transparent`（Playwright のある所だけ。今のカードのテストの飛ばし方にならう）：猫の絵なしで PNG ができ、左上の画素の透明度が 0、左下の枠の所の透明度が 0 より大きい。`cat_image` に小さな PNG を渡すと、その絵が入る（左下の枠の左に不透明な画素がある）。
  - `test_encode_shot_overlay_only_in_window`（ffmpeg のある所だけ）：赤一色の画像に、白一色の重ね絵を 0.5〜1.0 秒だけ重ねて 2 秒（fps 10）のショットを作り、0.2 秒のフレームの真ん中は赤、0.7 秒のフレームの真ん中は白。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_render.py tests/test_shots.py -q -k "listener or overlay"` → FAIL

- [ ] **Step 3: 作る**
  - `_runs`：猫の段（`SegmentTiming.kind == "listener"`）は、前の区間があれば、カードでも写真でもその区間を延ばす（章の頭の猫の段は今までどおり写真の区間）。
  - `build_shots`：ショットを作ったあと、`overlays` にある猫の段ごとに、時間の重なるショットへ、ショットの頭からの秒に直して足す（切り口は 3 桁に丸める）。
  - `listener_overlay.html`：1920×1080 の透明なページ。左下に、猫の絵（`${cat}` に data URI。空なら「猫」の名札）と、白に近い地の言葉の枠（`${text}`）。書体と色は今のカード（title_card.html・screen_card.html）にそろえる。
  - `render_overlays`：今の `_browser`・`_new_page`・`fill` を使い、`page.screenshot(type="png", omit_background=True)` で撮る。
  - `_encode_shot`：重ね絵があれば、`-loop 1 -framerate fps -i 重ね絵` を足し、`-filter_complex` で `[0:v]今の vf,setsar=1[b0];[1:v]scale=w:h[o1];[b0][o1]overlay=0:0:enable='between(t,a,b)'[b1];…;[bN]format=yuv420p[v]` を作って `-map [v]`。重ね絵が無いときのコマンドは今と同じ。
  - `render_episode`：ショットの `overlays` の画像があるかを、ショットの画像と同じく確かめ（無ければ RenderError「koten visuals をやり直してください」）、`_encode_shot` に渡す。
  - `step_visuals`：台本の猫の段を集め、`[listener] cat_image`（相対パスはリポジトリの頭から。今の `TEMPLATES` の親）を読み、`render_overlays` → `build_shots(..., overlays=…)`。絵が無いときは警告「猫の絵がまだありません（settings の [listener] cat_image）。言葉の枠だけを重ねました」を画面の注意（`_save_warnings`）に足す。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_render.py tests/test_shots.py tests/test_produce.py -q` → PASS

- [ ] **Step 5: Commit** — `git commit -m "feat: listener overlay on the current screen"`

### Task 8: 説明欄・字幕・確認画面・文書

**Files:**
- Modify: `src/koten/media/produce.py`（`_kit` のクレジット・`blockers_for`）、`src/koten/publish_kit/kit.py`（`build_srt`）、`src/koten/review/page.py`（`_sync` と台本の全文）、`docs/m6_guide.md`、`docs/script_s.md`、`docs/superpowers/specs/2026-12-20-listener-cat-design.md`、`docs/decisions.md`、`CLAUDE.md`（よく使うコマンドの `koten script` の行に `--listener`）
- Test: `tests/test_publish_kit.py`、`tests/test_produce.py`、今の確認画面のテスト

**Interfaces:**
- Consumes: Task 6 の settings の `listener_credit`、台本の猫の段
- Produces: なし（ここで終わり）

- [ ] **Step 1: 失敗するテストを書く**
  - `test_srt_prefixes_cat_lines`：猫の段の文の字幕が `猫：` で始まり、語りの字幕は変わらない（`build_srt` は段の `kind` を見る）。
  - produce：猫の段のある回の説明欄に `音声：VOICEVOX:青山龍星、VOICEVOX:猫使ビィ` の行があり、猫の段の無い回は `音声：VOICEVOX:青山龍星` のまま。猫の段のある回で `listener_credit` が空なら、承認の止めに「猫の声のクレジットが空」、説明欄に猫のクレジットが無ければ「説明欄に猫の声のクレジットが無い」が出る。
  - 確認画面：猫の文が `猫：` 付きで、`class="listener"` の行になる（台本の全文と、聞きながら読む所の両方）。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_publish_kit.py tests/test_produce.py -q -k listener` → FAIL

- [ ] **Step 3: 作る**
  - `_kit`：台本に猫の段があれば `credits[0]` を `f"音声：{credit}、{listener_credit}"` にする。
  - `blockers_for`：猫の段があれば `listener_credit` が空でないこと・説明欄にあることを確かめる（今の `credit` の確かめと同じ形の文）。
  - `build_srt`：`seg.kind == "listener"` の文は `CAT_PREFIX` を頭に付けてから行に分ける。
  - 確認画面：`.listener` の色（今の `.quote` の行にならい、色だけ変える）。
  - 文書：m6_guide.md に「聞き手の猫を試す」の節（`uv run koten script --episode latest --listener --force` → `uv run koten produce --episode latest`、猫の絵は settings の `[listener] cat_image`、Mac のエンジンの /speakers で猫使ビィのノーマルが 58 かを確かめる）。script_s.md に猫の段の形。設計の文書に「決めたこと」R1〜R7 を写す。decisions.md の 2026-12-20 の節に、作ったこと（commit の範囲）と R1〜R7 を書く。

- [ ] **Step 4: 全部を通す** — `uv run pytest -q`（Playwright と ffmpeg のある所で）→ 全部 PASS。`uv run ruff check .` → All checks passed。変えた .py を `uv run ruff format`。

- [ ] **Step 5: Commit** — `git commit -m "feat: listener credit, subtitles and review page; docs"`
