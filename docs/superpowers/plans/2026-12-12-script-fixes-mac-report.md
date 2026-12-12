# 台本の直し（Mac の 2026-12-12 の報告）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Mac's rebuild of E20261210-02 (12-12) passed G1–G6 but showed four flaws. This plan stops each one with a program check, and fixes the writer, judge and story-draft instructions that caused it.

**Architecture:**
- The checks go in `koten.script.s_checks` (chapter level, so the rewrite loop fixes them) and in `koten.story.checks.story_issues`.
- Prompt changes get new versions: script_v7, judge_v6 and story_draft_v2. Settings and the code defaults switch to them.

**Tech Stack:** Python 3.13, pytest, ruff.

**Spec:** the Mac report, 2026-12-12 16:47–17:14, as relayed by the user (quoted in Global Constraints). The binding rules are CLAUDE.md 「絶対に守ること」: background facts only through marks; parable people introduced so the listener knows they are made up; no fact outside marks.

## Global Constraints

- The four flaws, verbatim from the report:
  1. 「ch4：「ベンジャミン・フランクリンは、フランクリンは、小さな帳面に一日の時間割を書いた。」主語が二重。書き手が先人の名前を書いた直後に {{senjin:…}}（「フランクリンは、」で始まる）を置いた形。検査で止めてほしい。」
  2. 「ch6：「片づいたかどうかではなく、時刻のほうで、その日の仕事の終わりを決めていた、と言える。」が通った。12-10 の1回目では、ほぼ同じ文（「アシニウス・ポッリオは、仕事の終わりを時刻で決めていた、と言える。」）を判定役が「人・作品・時代の事実を、記号の外で言っている」で止めていた。ch4 の「手を動かす前に考える時間を、はじめから一日の中に取っていた、と言える。」も同じ形。」
  3. 「ch8：あらすじ・人物の状況の文の「二十一歳の私は、女を連れて鎌倉の名所をめぐっていた」の「私」が、語り手の「私」と混ざって聞こえる。「帰らないかと誘い、世間に隠れた身でもかまわないと言う女を冷たくあしらい」は誰が誘ったのか分かりにくい」
  4. 「ch0：「実在しない一人の会社員を例え話として思い浮かべ」（ch0 の書き直しの理由は「例え話の人物を、例え話と分からない形で出している」）と、ch2 の「たとえば、Aさんという会社員がいるとしよう」で、例え話の断りが2回。」
- Root causes found in the code:
  - Flaw 1: the writer's own template says 「{{senjin_who:ID}}{{senjin_name:ID}}は、{{senjin:ID}}。」 (s_writer.py `_COPING`, prompts/script_v6.md line 62). But the `senjin` text always opens with its own subject (docs/senjin.md: 「兼好は、〜と書いた。」). And `senjin_who` is a whole sentence ending 「〜人である。」 (docs/short_lines.md).
  - Flaw 2: the writer's own example is 「失敗を、自分を裁く材料ではなく、書き留めて正すものとして扱った、と言える。」, a new claim about the person, outside the marks.
  - Flaw 3: story_draft_v1 has no rule about a first-person 「私」 in the work.
  - Flaw 4: the opening guide asks for 「今回は、ある会社員の一日を思い浮かべながら考える。」. The judge sees no earlier chapters there and called it `parable_unmarked`, so the rewrite added a second disclaimer.
- Problem lines start with `CHECK`（「検査：」）and end with `_q(s.raw)`, like the other checks in s_checks.
- Never edit generated scripts. Never loosen license.py or R1–R8. Do not touch config/*.csv ledgers.
- Prompt files are versioned: never edit script_v6.md, judge_v5.md or story_draft_v1.md. Copy each to the next version and edit the copy. Each new file's head comment says what changed.
- Commit trailer, exactly:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01JrevJT1Wk5mWTdYxx8aqmH
  ```
- Never `git add -A` / `-f`. Never commit `.superpowers/`. Do not push (the controller pushes).

## Review Focus

- A `{{senjin:ID}}` after a harmless lead-in such as 「たとえば、」 or 「では、」 must still pass. Only a mark, or a subject ending in は／が／も, before it is stopped.
- 「〜と言える」 about the present (「今の私たちにも同じことが言える。」) must pass. Only the past form 「〜た、と言える」／「〜ていた、と言える」 is stopped.
- 「としよう」 used as 「見ていくとしよう」 must not count as a parable introduction. Only 例え話・たとえ話・実在しない・「がいるとしよう」 count.
- Words that merely contain 私, such as 私立 and 私的, must not trip the story check.
- tests/test_s_writer.py runs every example sentence in the writer's guide through that chapter's checks. The new checks must not break any example that is still correct, and the old senjin and 「扱った、と言える」 examples must be gone.

---

### Task 1: Script — senjin double subject, 「〜た、と言える」, one parable introduction (script_v7, judge_v6)

**Files:**
- Modify: `src/koten/script/s_checks.py` (new checks, called from `s_chapter_issues` per sentence)
- Modify: `src/koten/script/s_writer.py` (`_COPING` senjin template and the bridge example; `S_ROLE_GUIDE["opening"]`; the senjin note in the chapter notes near line 547; module docstring → script_v7)
- Create: `prompts/script_v7.md` (copy of v6; line 62's template and the bridge rule changed the same way as `_COPING`; a parable rule line)
- Create: `prompts/judge_v6.md` (copy of v5 with the changes below)
- Modify: `src/koten/script/writer.py:114-115` defaults → `script_v7`, `judge_v6`; `src/koten/script/s_judge.py` default and docstring → `judge_v6`
- Modify: `config/settings.toml:73-74` → `script_v7`, `judge_v6`, with comments saying what v7 and v6 changed
- Modify: tests that load v6 / v5 by name (`tests/test_s_writer.py:54`, `tests/test_s_judge.py:156,160,212`) → v7 / v6
- Test: `tests/test_s_checks.py`, `tests/test_s_writer.py`, `tests/test_s_judge.py`
- Docs: `docs/script_s.md` (prompt names, and the three checks in its list of checks)

**Interfaces:**
- Produces, in s_checks:
  - `SENJIN_LEAD = re.compile(r"(?:\{\{|[はがも]、?\s*$)")`. Applied to the raw text before `{{senjin:` in the same sentence.
  - `INFERENCE = re.compile(r"(?:た|ていた|でいた)、?と言える")`. Applied to `s.ai`.
  - `PARABLE_INTRO = re.compile(r"例え話|たとえ話|実在しない|がいるとしよう")`. Applied to `s.ai`.
  - `def _senjin_lead_issues(s: Sentence) -> list[str]`
  - `def _inference_issues(s: Sentence) -> list[str]`
  - `def _parable_issues(s: Sentence, role: str) -> list[str]`
  - All three are called for every sentence in `s_chapter_issues`, next to `_name_issues`.

- [ ] **Step 1: Write the failing tests** in `tests/test_s_checks.py`. Build each sentence with `sentences(text, resolver)` from the existing fixtures (the file already has a senjin fixture; reuse its ID).
  - `test_senjin_after_its_name_is_a_double_subject`: 「{{senjin_name:ID}}は、{{senjin:ID}}」 → one issue containing 「主語が二重」.
  - `test_senjin_after_a_subject_word_is_a_double_subject`: 「フランクリンは、{{senjin:ID}}」 → an issue. The name check may also fire; assert the new one is among them.
  - `test_senjin_at_the_head_or_after_a_lead_in_passes`: 「{{senjin:ID}}」, 「たとえば、{{senjin:ID}}」 and 「では、{{senjin:ID}}」 → no 「主語が二重」 issue.
  - `test_past_inference_about_a_person_is_stopped`, parametrized over 「片づいたかどうかではなく、時刻のほうで、その日の仕事の終わりを決めていた、と言える。」, 「手を動かす前に考える時間を、はじめから一日の中に取っていた、と言える。」 and 「失敗を、書き留めて正すものとして扱った、と言える。」 → an issue containing 「と言える」.
  - `test_present_inference_passes`: 「これは、今の私たちの一日にも同じことが言える。」 → no inference issue.
  - `test_parable_intro_only_in_stats_now`:
    - 「たとえば、Aさんという会社員がいるとしよう。」 → no issue for role `stats_now`; an issue containing 「いまの数字の章で一度だけ」 for role `opening`.
    - 「実在しない一人の会社員を例え話として思い浮かべてみる。」 → an issue for `opening`.
  - `test_shall_we_is_not_a_parable_intro`: 「では、数字を見ていくとしよう。」 with role `opening` → no parable issue.
  - In `tests/test_s_checks.py` or `tests/test_s_writer.py`, `test_writer_senjin_template_is_one_subject`: the senjin template sentence in `_COPING`, resolved with the fixture, has no 「主語が二重」 issue. `_COPING` must not contain 「}}は、{{senjin:」. `prompts/script_v7.md` must not contain 「}}は、{{senjin:」 either.

- [ ] **Step 2: Run them and see them fail**
  Run: `uv run pytest tests/test_s_checks.py -q -k "senjin or inference or parable or shall_we"`. Expected: FAIL (the names are undefined).

- [ ] **Step 3: Implement the three checks.** Problem texts (exact):
  - senjin: `f"{CHECK}昔の人の行い：{{{{senjin:…}}}} は「名前は、〜」で始まる一文なので、文の頭に置く（前に名前の記号や「〜は、」を置くと主語が二重になる）{_q(s.raw)}"`
  - inference: `f"{CHECK}昔の人：したことを記号の外で言い直さない（「〜た、と言える」と書かない。昔の人のしたことは {{{{senjin:…}}}} の文だけで言い、そのあとは今の私たちの話にする）{_q(s.raw)}"`
  - parable: `f"{CHECK}例え話：例え話の人物の断り（「{m.group(0)}」）は、いまの数字の章で一度だけ言う（この章では書かない）{_q(s.raw)}"`. Fires when `role != "stats_now"`.

- [ ] **Step 4: Change the writer guide (s_writer.py) and create script_v7.md** the same way:
  - Senjin template → 「ここで、{{senjin_name:ID}}という人の話をしよう。{{senjin_who:ID}}{{senjin:ID}}」, plus the words 「したことの記号は「名前は、〜」で始まる一文なので、文の頭に置く」.
  - Bridge rule → 「そのあと、今の私たちに引き寄せる一文を足してよい（手本：「これは、今の私たちの一日にも重なるところがある。」）。この一文で、昔の人が考えたこと・大事にしたこと・どう決めていたかを言い直さない（「〜た、と言える」と書かない）。」
  - Opening guide: after the 「ある会社員の一日を思い浮かべながら考える」 sentence add 「この章では「例え話」「実在しない」と書かない（例え話の断りは、いまの数字の章で一度だけ言う）。」
  - Chapter note near line 550: after 「名前と「どんな人か」を出す。」 add 「したことの記号は文の頭に置く。」
  - script_v7.md head comment: v7 = senjin template with one subject, no 「〜た、と言える」 about historical people, the parable disclaimer only in the stats_now chapter. Its 書かない言葉 list gains 「〜た、と言える」 if test_s_writer compares that list with the checks' words. Follow whatever that test requires.

- [ ] **Step 5: Create judge_v6.md** from v5:
  - `fact_unsupported` line: append 「記号の文を言い直して、昔の人が考えたこと・大事にしたこと・どう決めていたかを言う文も含む（例：「仕事の終わりを時刻で決めていた、と言える」）。」
  - `parable_unmarked` line: replace the second sentence with 「「前の章までの語り」にまだ出ていない人物を、名前や場面とともに、「たとえば〜という人がいるとしよう」のような言い方なしに出す。」
  - 問題としないもの, add two lines:
    - 「つかみの章で、このあと例え話の人物の一日を通して考えると予告するだけの文（例：「今回は、ある会社員の一日を思い浮かべながら考える。」。名前も場面も描かない文。人物は、いまの数字の章で例え話と分かる形で出す）。」
    - 「昔の人の記号の文のあとで、昔の人について新しいことを言わずに、今の私たちに引き寄せる文（例：「これは、今の私たちの一日にも重なるところがある。」）。」
  - Head comment: what v6 changed.

- [ ] **Step 6: Switch the defaults, settings and tests to v7/v6; update docs/script_s.md.**

- [ ] **Step 7: Run the checks**
  Run: `uv run pytest tests/test_s_checks.py tests/test_s_writer.py tests/test_s_judge.py tests/test_script_s_story.py -q && uv run ruff check .`. Expected: all pass, ruff clean.

- [ ] **Step 8: Commit** (only the files above) with the message `script: one subject for senjin, no past inference about historical people, parable disclaimer once (script_v7, judge_v6)` and the trailer.

### Task 2: Story drafts — no first-person 「私」, clear who did what, no suicide scenes (story_draft_v2, story_select_v2) + decisions entry

Added 2026-12-12 after the independent check. The quoted passage of SC-aozora-000289-53-q1 sits right before the two characters take poison together to die. The scene row carries the words 「一節のすぐあとが、二人で毒を呑んで死のうとする場面」. Neither the story selector nor the scene drafter flagged it. So this task also adds:
- `prompts/story_select_v2.md`: a copy of v1 plus one line in 守ること: 「一節か前後の文が、自死・心中・自傷を決める・図る場面の候補は選ばない（結末の近くでなくても）。」. Switch `src/koten/plan/planner.py:166`, `src/koten/cli.py:1265` and the `story_select_prompt` line in `config/settings.toml` to v2. A test checks that v2's system text contains 「自死・心中・自傷」.
- In story_draft_v2's safety section: 「人物の状況では、一節かそのすぐ前後（渡した本文）が、自死・心中・自傷を決める・図る場面なら、safety にその理由を書く（そのとき text は空でよい）。」. A test checks that v2's system text contains 「すぐ前後」 and 「心中」.
- The controller already put a 「安全：」 issue on that scene row (commit 116dd61), so the planner skips the passage. Leave config/scenes.csv alone.

**Files:**
- Modify: `src/koten/story/checks.py` (`FIRST_PERSON` and one issue in `story_issues`; module docstring list)
- Create: `prompts/story_draft_v2.md` (copy of v1 plus two rule lines)
- Modify: `src/koten/story/flow.py:109` default → `story_draft_v2`; `config/settings.toml:123` → `story_draft_v2`, with a comment
- Modify: `tests/test_story_flow.py` (PROMPT_NAMES and the `prompts_used` asserts → v2)
- Test: the story checks tests (`tests/test_story_draft.py` or wherever `story_issues` is tested; find it with grep)
- Docs: `docs/story.md` (prompt name; the new check in its list); `docs/decisions.md` (entry below)

**Interfaces:**
- Produces: `FIRST_PERSON = re.compile(r"(?:私|わたし)(?:は|が|を|に|の|も|と|へ|、|たち|ども)")` in koten.story.checks.

- [ ] **Step 1: Write the failing tests:**
  - `test_first_person_in_a_story_row_is_stopped`: text 「若い作家の名をかたっていた二十一歳の私は、女を連れて鎌倉の名所をめぐっていた。」, run through `story_issues` with the existing material fixture → an issue containing 「一人称の「私」」.
  - `test_words_containing_watashi_kanji_pass`: 「私立の学校」 and 「私的な手紙」 → no first-person issue.
  - `test_story_draft_v2_rules`: `prompts/story_draft_v2.md` system contains 「一人称の「私」」 and 「誰がしたことか」.

- [ ] **Step 2: Run them and see them fail** (`uv run pytest <those tests> -q`).

- [ ] **Step 3: Implement.**
  - Issue text (exact): 「作中の一人称の「私」を書かない（動画の語り手の私と紛れる。「語り手の男」「手紙の書き手」のように、どんな人かで呼ぶ）」.
  - story_draft_v2.md adds two lines to 必ず守ること:
    - 「作中の一人称の「私」（わたし）を書かない。動画の語り手も「私」と言うので紛れる。「語り手の男」「手紙の書き手」のように、どんな人かで呼ぶ。」
    - 「誰がしたことか・誰が言ったことかが分かるように書く。一つの文の中で、する人が変わるときは、文を分けるか、する人を書く（例：女が帰らないかと誘う。男はそれを冷たくあしらう。）。」
  - Head comment: what v2 changed.

- [ ] **Step 4: Switch the default, settings and tests to v2; update docs/story.md.**

- [ ] **Step 5: Add the decisions entry** to `docs/decisions.md`, in the file's existing style, after the newest entry: 「2026-12-12 Mac の報告（E20261210-02 の作り直し）で直したこと」. It covers:
  - the four flaws, in plain words;
  - each cause (the writer's own template and example; the opening's preview read as an unmarked parable person; no rule on 「私」);
  - each fix (the program checks, script_v7, judge_v6, story_draft_v2).
  - The independent check sent back the scene row SC-aozora-000289-53-q1 (「私」, unclear who invited whom) and the episode outline (the line on what the scene shows did not fit). It also found that the passage sits right before a suicide attempt. So the controller marked the row unsafe (116dd61), and the episode is planned again on the Mac with another passage.
  - The new selector rule (story_select_v2) and the new drafter safety rule (story_draft_v2).

- [ ] **Step 6: Run the checks**
  Run: `uv run pytest tests/test_story_flow.py tests/test_story_draft.py tests/test_story_ledger.py -q && uv run ruff check .`. Expected: pass, clean.

- [ ] **Step 7: Commit** (only the files above) with the message `story: no first-person 私 and clear who-did-what in drafts (story_draft_v2); decisions entry` and the trailer.
