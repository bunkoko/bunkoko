# 台本の直し（Mac の 2026-12-14 の報告）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Mac's script for E20261214-02 (12-14) passed G1–G6, but showed four flaws. This plan fixes the cause of each:
- the planner picks a base-year index as a "now" number;
- the writer copies one bridge sentence into three chapters;
- the story chapter retells a "what A would do" scene as something A did;
- the recap sentence's subject and ending do not match.

**Architecture:**
- The index rule goes in `koten.plan.storyline.choose` (code only, no LLM).
- The two new program checks go in `koten.script.s_checks`, at chapter level, so the rewrite loop fixes them.
  - The repeat check needs the chapters written so far, so `s_chapter_issues` gains a `previous` argument and `s_run` passes it.
- The writer guide (`s_writer.py`) changes. The prompts get new versions, script_v8 and judge_v7, and settings and code defaults switch to them.

**Tech Stack:** Python 3.13, pytest, ruff.

**Spec:** the Mac report of 2026-12-14 (23:12–23:45), as relayed by the user (quoted in Global Constraints). The binding rules are in CLAUDE.md 「絶対に守ること」:
- statistics are read only through ledger marks;
- the break note goes with the number;
- the parable person is shown doing a proposal only as an example, with no promise that it works;
- proposals keep their content.

## Global Constraints

- The four flaws, verbatim from the report:
  1. 「ch2：「パートを除く労働者1人あたりの残業などの時間を、2020年を100とした指数は、2025年で106.8だ。」基準の 2020年が特に低い年（stat_points の maikin_overtime_index：2019年 115.0、2020年 100.0、2022年 111.3、2023年 110.9、2024年 109.0、2025年 106.8）。聞く人は「残業が増えた」と受け取る。指数を「100とした」と読むだけで 2020年との比べになり、同じ系列の区切りの断り（2024年より前の年とは比べない）と食い違う。案：基準年つきの指数は「今の値」に選ばない（昔と比べる組だけに使う）か、この系列を今の値から外す。」
  2. 「ch4・ch5・ch6：昔の人の話のあとの言い方が、3回とも「…にも重なるところがある」。回の中で同じつなぎを繰り返さないようにしてほしい。」
  3. 「ch8：「Aさんの手はなかなか動かなかった」のすぐあとに「あの朝、Aさんは、なくても困らない付箋を剥がし、…一枚目に手を付けた」。ch4 の「Aさんなら、あの朝…」（仮の話）が、実際にしたことになっている。」
  4. 「ch7：「私の答えは、量が多すぎる日は、どれからやるかより先に、どこまでやるかを決める。」の主語と文末がかみ合わない。「私の答えは、三つある。」のように文を切ってほしい。」
- Root causes found in the code:
  - **Flaw 1.** `storyline.choose` puts every series into the now-value order, index series included.
    - An index's value is itself a comparison with its base year.
    - Here the base year (2020) lies behind the series' latest break (2024), so reading it as "now" compares across the break.
  - **Flaw 2.** The writer's `_COPING` guide (shared by all three coping chapters) and script_v7 give one bridge example: 「これは、今の私たちの一日にも重なるところがある。」 No check compares chapters.
  - **Flaw 3.** The story guide's example (`_STORY_TAIL`) and script_v7's 「前の章の指し方」 example retell the coping chapter's proposal scene as a fact: 「風呂の中で、…頭を向ける。あのときのAさんと、同じ向きの話だと私は思う。」
  - **Flaw 4.** The recap guide's example is 「私の答えは、{{answer:鍵}}。そして、{{answer:次の鍵}}。」. Answers end in a verb or 「〜だ」, so 「私の答えは、〜決める。」 cannot be grammatical.
- Ruling for flaw 1 (Claude, like the 2026-12-04 「十人」 rule): a series whose unit (after `norm_unit`) starts with 「指数」 is never a now-value. It may still be a comparison pair, because a pair compares two years inside one segment.
- Problem lines start with `CHECK`（「検査：」）and end with `_q(s.raw)`, like the other checks in s_checks.
- Never edit generated scripts. Never loosen license.py or R1–R8. Do not touch config/*.csv ledgers.
- Prompt files are versioned. Never edit script_v7.md or judge_v6.md: copy each to the next version and edit the copy. Each new file's head comment says what changed.
- The judge's problem keys stay the same (no new keys in s_judge.py). Only their wording in judge_v7 changes.
- Commit trailer, exactly:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01JrevJT1Wk5mWTdYxx8aqmH
  ```
- Never `git add -A` / `-f`. Never commit `.superpowers/`. Do not push (the controller pushes).

## Review Focus

- A sentence that ends in a mark, or in a mark plus 「。」, is never compared for repeats. Only the writer's own words after the last mark count.
- Short shared endings (fewer than 10 characters of the writer's own words after the last mark, punctuation removed) never flag, e.g. 「〜と私は思う。」.
- The story passage (`kind: quote` segments) and headings (`kind: transition`) are never compared, in this chapter or in earlier ones.
- 「私の答えはこうだ。{{answer:x}}。」「まず、{{answer:x}}。」「私の答えは、{{answer:x}}、ということだ。」 all pass the answer check. Only 「答えは、」 directly followed by the answer mark and the end of the sentence (optionally 「だ」 or 「です」) is stopped.
- An index series with a pair inside one segment can still be picked as a comparison pair (its key is the 系列@年1~年2 form).

---

### Task 1: Storyline — an index series is never a now-value

**Files:**
- Modify: `src/koten/plan/storyline.py`
  - `_Cand`: new field `index: bool = False`.
  - `_series_cands`: sets `index` to whether `norm_unit(row["unit"] or "")` starts with 「指数」.
  - `choose`: the now-value order leaves out series candidates with `index`.
  - Update the module docstring and `choose`'s docstring with one line on the rule (2026-12-14 Claude の判断, the Mac report on E20261214-02).
- Test: `tests/test_stat_derived.py`, next to `test_storyline_never_picks_a_tens_unit_alone` (reuse its `load_s` / `HashEncoder` / `NOW` setup).
- Docs: `docs/decisions.md`. Add a new entry 「2026-12-14 Mac の報告（E20261214-02 の台本）で直したこと」 at the end of the file, with this rule as its first bullet:
  - Say why: an index is a comparison with its base year, and here the base year sits behind the break.
  - Say that pairs still may use an index.
  - Name the test.

**Interfaces:**
- Consumes: nothing new.
- Produces: the decisions entry heading above (Task 2 appends bullets to it).

- [ ] **Step 1: Write the failing test** `test_storyline_never_picks_an_index_as_a_now_value(tmp_path)`:
  - It loads a fake series `a_index` (themes 仕事の量, checked by `HUMAN_CHECKER`) twice.
  - With unit 「時間」 and points 2024・2025 only: `a_index@2025` is among `line.stats` (a now-value).
  - With unit 「指数（2020年平均＝100）」 and the same points: no key in `line.stats` has ident `a_index`.
  - With unit 「指数（2020年平均＝100）」 and points 2018・2025 in one segment (no breaks): the only `a_index` key in `line.stats` is the comparison key `a_index@2018~2025`.
- [ ] **Step 2: Run it and see it fail** — `uv run pytest tests/test_stat_derived.py -k index -q`. The index case fails: `a_index@2025` is picked.
- [ ] **Step 3: Implement the rule** in `storyline.py` as in Files.
- [ ] **Step 4: Run the storyline tests** — `uv run pytest tests/test_stat_derived.py tests/test_storyline.py -q` (whichever exist), then `uv run ruff check src tests`. Expected: pass.
- [ ] **Step 5: Commit** — `git add src/koten/plan/storyline.py tests/test_stat_derived.py docs/decisions.md`, message `storyline: an index series is never a now-value (its value compares with the base year)`.

---

### Task 2: Script — no repeated sentence endings across chapters, a whole answer sentence, a hypothetical stays hypothetical (script_v8, judge_v7)

**Files:**
- Modify: `src/koten/script/s_checks.py`
  - New `REPEAT_TAIL = 10`.
  - New `_repeat_issues(...)` and `_answer_sentence_issues(s)`.
  - `s_chapter_issues(chapter, data, previous: Sequence[dict[str, Any]] = ())` calls both.
  - Update the module docstring's list of checks.
- Modify: `src/koten/script/s_run.py` — in `attempt`, call `s_chapter_issues(draft.chapter, data, previous=list(done))`.
- Modify: `src/koten/script/s_writer.py`:
  - **`_COPING` bridge.** Keep 「これは、今の私たちの一日にも重なるところがある。」 as one of three examples. Add 「Aさんの机の上にも、似た迷いがある。」 and 「遠い昔の話だが、今の職場から遠い話でもない。」. Add the rule: the bridge must not repeat a way of speaking already used in the earlier chapters (an identical ending is stopped by the check), so vary it per chapter.
  - **`_COPING` parable scene.** After its example, add: this scene is a hypothetical (「Aさんなら」). Later chapters must not treat it as something done that day.
  - **`_STORY_TAIL` example.** Replace it with a recall of the trouble scene: 「帰りの電車でも、残った仕事のことを考えていたAさんと、同じところがあると私は思う。」.
  - **`_STORY_TAIL` rule.** Add: the coping chapters' 「Aさんなら〜」 is a hypothetical. Do not write that the person did the proposal (not 「あの朝、Aさんは〜した」). Recall the trouble scene, or keep the 「Aさんなら」 form. Do not write that a proposal made things go well (the hand moved, the work got done).
  - **`S_ROLE_GUIDE["recap"]` example.** 「私の答えは、三つある。まず、{{answer:鍵}}。次に、{{answer:次の鍵}}。そして、{{answer:最後の鍵}}。」. Match the count to the answers: with two, 「二つある」 and drop the 「次に」 sentence; with one, 「私の答えはこうだ。{{answer:鍵}}。」. Add the rule: never put the answer mark right after 「私の答えは、」 and end the sentence there.
  - Module docstring → script_v8.
- Create: `prompts/script_v8.md`, a copy of v7 with these changes:
  - 昔の人: the bridge rule and examples as in `_COPING`.
  - 問い・答え・提案: the answer-sentence rule.
  - 答えをまとめる章: the three-answer form.
  - 例え話の人物: one new rule. The proposal scene in the coping chapters is a hypothetical (「Aさんなら」). Later chapters never retell it as done that day. The person actually does the proposals only on the next day in the ending chapter. Never write that a proposal made things go well.
  - 前の章の指し方: the new trouble-scene example.
  - Bad patterns are written without a mark and without a closing 「。」 (the head-comment rule that tests/test_s_writer.py enforces).
- Create: `prompts/judge_v7.md`, a copy of v6 with:
  - `scene_mismatch` gains: writing a hypothetical 「Aさんなら〜」 scene from an earlier chapter as something the person did that day. Example: earlier 「Aさんなら、あの朝、〜から手を付ける」, now 「あの朝、Aさんは、〜から手を付けた」. The ending chapter's next-day scenes are not a problem.
  - `promise` gains: writing that the parable person's doing a proposal made the hand move, the work get done, or things go well.
  - In 問題としないもの, the bridge item notes that repeated wording is the program check's job.
- Modify: `src/koten/script/writer.py:114-115` defaults → `script_v8`, `judge_v7`. Modify `src/koten/script/s_judge.py`'s default and docstring → `judge_v7`.
- Modify: `config/settings.toml:73-74` → `script_v8`, `judge_v7`, with comments saying what v8 and v7 changed.
- Modify: tests that load v7 / v6 by name (tests/test_s_writer.py, tests/test_s_judge.py, the comment in tests/test_s_checks.py) → v8 / v7. Update fixtures that the answer check now stops: tests/test_s_checks.py's recap fixture 「私の答えは、{{answer:t_after}}。」, and tests/test_s_writer.py's expectation for the old recap example.
- Test: `tests/test_s_checks.py`, `tests/test_s_writer.py`, `tests/test_s_judge.py`, and the s_run tests (`tests/test_s_run.py` or wherever `run_script_s` is tested).
- Docs:
  - `docs/script_s.md`: prompt names; two new rows in its checks table (繰り返し・答えの文); one line on the hypothetical rule.
  - `docs/decisions.md`: bullets appended under Task 1's 2026-12-14 entry, one per flaw 2–4. Say what changed and that it was found in E20261214-02's script.

**Interfaces:**
- Consumes: Task 1's decisions entry heading.
- Produces: `s_chapter_issues(chapter, data, previous=())`. With `previous` empty, behaviour is the same as today plus the answer check.

**The two checks:**
- `_repeat_issues`:
  - For each narration sentence of this chapter (segments whose kind is neither `transition` nor `quote`; sentences from `sentences(text, resolver)`), take the writer's words after the last mark: `PLACEHOLDER.split(s.raw)[-1]`, then `_plain()` (normalize, drop punctuation).
  - If that is at least `REPEAT_TAIL` characters, its last `REPEAT_TAIL` characters are the sentence's ending.
  - Compute the endings of the narration sentences of every chapter in `previous` the same way. If this sentence's ending equals one of them, add:
    `f"{CHECK}繰り返し：前の章（{cid}）と同じ言い方で文を終えている（…{ending}）。同じつなぎを繰り返さず、言い方を変える{_q(s.raw)}"`
    where `cid` is the first earlier chapter with that ending.
  - Repeats inside the same chapter are not checked.
- `_answer_sentence_issues`:
  - If `s.raw.strip()` matches `答えは[、，,]?\s*\{\{answer:[^{}]+\}\}(?:だ|です)?[。．]?$`, add:
    `f"{CHECK}答えの文：「答えは、」のすぐあとに答えの記号を置いて文を終えると、主語と文末がかみ合わない。「私の答えはこうだ。{{{{answer:鍵}}}}。」や「私の答えは、三つある。まず、{{{{answer:鍵}}}}。」のように文を切る{_q(s.raw)}"`.
  - It runs on every chapter.

- [ ] **Step 1: Write the failing check tests** in tests/test_s_checks.py:
  - `test_a_bridge_ending_repeated_from_an_earlier_chapter_is_stopped`. The previous chapter (`chapter_id` ch4) has 「これは、今の私たちの一日にも重なるところがある。」. This chapter has 「これは、Aさんの朝にも重なるところがある。」. Expect one issue containing 「検査：繰り返し」 and 「ch4」.
  - `test_repeat_check_ignores_marks_quotes_headings_and_short_endings`:
    - a sentence ending in a mark plus 「。」 repeated across chapters → no repeat issue;
    - the same 10+ character ending inside a `quote` segment, earlier or here → none;
    - a `transition` heading → none;
    - 「Aさんは考える。」 in both → none;
    - with `previous=()` → none.
  - `test_an_answer_mark_right_after_kotae_wa_is_stopped`. 「私の答えは、{{answer:t_after}}。」 and 「答えは、{{answer:t_after}}だ。」 are stopped. 「私の答えはこうだ。{{answer:t_after}}。」「まず、{{answer:t_after}}。」「私の答えは、{{answer:t_after}}、ということだ。」 pass.
  - Use the module's existing fixtures for `data`.
- [ ] **Step 2: Run them and see them fail** — `uv run pytest tests/test_s_checks.py -k "repeat or answer_mark or bridge_ending" -q`.
- [ ] **Step 3: Implement the two checks and the `previous` argument** in s_checks.py.
- [ ] **Step 4: Write the failing s_run test.** The second chapter's first draft ends a sentence the same way as the first chapter. The writer's second call for that chapter gets feedback containing 「検査：繰り返し」, and its rewrite passes. Run it and see it fail. Then pass `previous=list(done)` in `s_run.attempt` and see it pass.
- [ ] **Step 5: Change the writer guide, create script_v8.md and judge_v7.md, switch the defaults and settings** as in Files. Update the tests that load prompts by name, and the fixtures the answer check now stops.
- [ ] **Step 6: Run the script tests** — `uv run pytest tests/test_s_checks.py tests/test_s_writer.py tests/test_s_judge.py tests/test_s_run.py -q` (the s_run file by its real name), then `uv run ruff check src tests`. Expected: pass. tests/test_s_writer.py runs every example sentence through its chapter's checks, so the new examples must pass the new checks.
- [ ] **Step 7: Docs** — docs/script_s.md and the decisions bullets, as in Files.
- [ ] **Step 8: Run the whole suite** — `uv run pytest -q`. Expected: all pass (apart from tests that were already skipped).
- [ ] **Step 9: Commit**
  - Run `git add` on: src/koten/script/s_checks.py, src/koten/script/s_run.py, src/koten/script/s_writer.py, src/koten/script/writer.py, src/koten/script/s_judge.py, prompts/script_v8.md, prompts/judge_v7.md, config/settings.toml, docs/script_s.md, docs/decisions.md, and the test files.
  - Message: `script: no sentence ending repeated from an earlier chapter, a whole answer sentence, the parable's 「Aさんなら」 stays hypothetical (script_v8, judge_v7)`.
