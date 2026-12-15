# 台本と物語の選びの直し（Mac の 2026-12-15 の報告）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the causes of three flaws in episode E20261215-01:
- The story selector's 「この場面が見せること」 (shows) adds a feeling the text does not show (「焦燥感」). This is the third episode in a row. The independent check marked the episode's thesis card 「違う」, which blocks approval.
- The story chapter's last 「私の考え」 is tied to none of the episode's answers.
- The opening's narration uses the writer's own process words (「二つの数字を年と数まで読んでいく」).

**Architecture:**
- **Shows fix:**
  - New selector prompt `story_select_v3`. It restores "only what is written". v1 said 「描かれていること」, but v2 cut it to fit the 400-character system limit.
  - New code check: a feeling word in shows must also appear in the passage or the context window the selector saw.
  - The check goes in `koten.plan.targets.shows_problem`, through a new optional `source` argument. `Planner.story_pick` passes the picked candidate's text, so the existing retry loop (3 tries, then fallback) handles a miss.
- **Writer fix:**
  - The guide (`s_writer.py`) changes, and a new prompt version is made: `script_v9`.
  - The story chapter's notes list the episode's answers.
  - No judge change.

**Tech Stack:** Python 3.13, pytest, ruff.

**Spec:** the Mac report of 2026-12-15 (09:13〜09:45) and the delegated check of the thesis card (config/episode_checks.csv, E20261215-01, commit 067b29d). Binding rules from CLAUDE.md 「絶対に守ること」:
- Background and story retellings say only what the text says (story_overreach).
- Proposals keep their content.
- Promise no effect.

## Global Constraints

- **The report's two script flaws, verbatim:**
  1. 「ch8 の最後が「急ぐ姿を段取りの悪さのしるしとは思いたくない」で、ch7 の答え 3 つのどれにもつながらない。前の版の「塚本の日暮れは空が決めるが、Aさんの日暮れは、Aさんが決める」のほうがつながっていた。」
  2. 「ch1 の「二つの数字を年と数まで読んでいく」が不自然。」
- **The check's finding, verbatim:** 「違うのは「この場面が見せること」の「焦燥感」。……あせりやいらだちの気持ちはどこにも書かれていない。」 The same finding hit E20261214-02 (12-14) and E20261210-02.
- **Root causes:**
  - **Shows:**
    - story_select_v2 says only 「状態と答えに重なる」. v1 also said 「描かれていること」, but v2 cut it for length.
    - No code check compares shows with the text.
    - The selector also sees the AI summary (要旨). Feeling words there are not evidence, so the code check compares against the passage and context only, never the summary.
  - **Story ending:**
    - `_STORY_TAIL` says 「私の考えを一言で言う」 with one example. It does not say the line must tie to an answer.
    - The story chapter's notes do not list the answers.
  - **Process words:** the opening guide says 「この章では数と年を読まない（数と年は、次の…章で読む）」. The writer turned the guide's word 「読む」 into narration.
- **Limits:**
  - The selector system prompt must stay ≤ 400 characters with rules filled in (`tests/test_story_search.py` asserts it; R2-10). Use the exact v3 text in Task 1. It measures exactly 400.
  - Released prompts are never edited. Make new files: `prompts/story_select_v3.md` and `prompts/script_v9.md`.
- **Problem-line format:** shows_problem returns a short Japanese 直し方 string, like its other returns. That string is not sent back to the LLM; the loop re-asks with the same prompt.

## Review Focus

1. **Old-kana spelling in the source.**
   - If shows uses a feeling word that the text spells differently (寂し vs 淋し), the pick is rejected and retried.
   - Expected: that is a retry, never a crash. After 3 misses the existing fallback runs (first candidate, empty shows, weak-story note).
   - Test: a source holding 淋し lets 淋し pass, and 寂し is still rejected.
2. **Calls without a source.**
   - `shows_problem(text, blocked=…)` with no `source` must behave as before, so callers and tests that pass no source keep passing.
   - Test: a feeling word with `source=None` returns None.
3. **A candidate with no context.**
   - `context_window` returns ("", "") when the context is empty or the quote is not found in it. The source is then the quote alone, never a KeyError.
   - Test: covered in Task 1 Step 1.
4. **The new guide example lines must pass the program checks** for their chapter (`tests/test_s_writer.py` runs guide examples through `s_chapter_issues`). For example, 「区切ったように」 must not hit the effect word 「区切れる」.
   - Test: the existing guide-example test, extended to the new lines (Task 2 Step 1).
5. **An episode with fewer than three answers.** The answers list in the story notes uses only the coping chapters present (the same rule as `episode_proposals`).
   - Test: Task 2 Step 1.

---

### Task 1: The story selector's shows says only what the text shows

**Files:**
- Create: `prompts/story_select_v3.md`
- Modify:
  - `src/koten/plan/targets.py` (`FEELING_WORDS`, and `shows_problem` gains `source`)
  - `src/koten/plan/planner.py` (`story_pick.check` passes the source; default `story_select_prompt`)
  - `src/koten/cli.py:1265` (default)
  - `config/settings.toml:164`
  - `docs/SPEC.md` (lines 336 and 578)
- Test: `tests/test_story_search.py`

**Interfaces:**
- Produces:
  - `FEELING_WORDS: tuple[str, ...]` in `koten.plan.targets`.
  - `shows_problem(text: str, *, blocked: dict[str, list[str]], source: str | None = None) -> str | None`.
    - If `source` is not None and a word in `FEELING_WORDS` is in `normalize_for_match(text)` but not in `normalize_for_match(source)`, it returns `f"本文に無い気持ちの言葉（「{word}」）を書かない"`.
    - It checks after all existing checks, taking the first word in tuple order.

- [ ] **Step 1: Write the failing tests** in `tests/test_story_search.py`:

```python
def test_shows_feeling_word_must_be_in_the_text():
    src = "日が暮れぬ間に仕事を片附けてしまはうと、手は休めずに畳を刺した。夢中で働いてゐる。"
    bad = "終わらせたいという焦燥感と、目の前の作業に没頭する様子"
    assert "焦燥" in (shows_problem(bad, blocked=B, source=src) or "")
    assert shows_problem(bad, blocked=B) is None  # source が無ければ前と同じ
    good = "日が暮れる前に片づけようと、手を休めずに目の前の作業に打ち込む様子"
    assert shows_problem(good, blocked=B, source=src) is None
    assert shows_problem("淋しさを抱えて歩く姿", blocked=B, source="淋しい夜道を歩く") is None
    assert "寂し" in (shows_problem("寂しさを抱えて歩く姿", blocked=B, source="淋しい夜道を歩く") or "")
```

  Add a story_pick test, in the style of the existing fake-LLM story_pick tests in this file:
  - The fake LLM's first answer is a shows with 「焦燥感」, a word not in the candidate's quote or context. Its second answer is a shows without it.
  - The pick uses the second answer, with `by_llm` True.
  - The candidate's `summary_ja` contains 「焦燥感」, which proves the summary is not used as the source.
  - Also: a candidate whose `context_text` is empty does not crash. Its source is the quote alone.

  Update the existing prompt test (around line 136) to `story_select_v3`:
  - Assert that `"本文に無い気持ち"` is in the system prompt.
  - Keep the `len(system) <= 400` assert.

- [ ] **Step 2: Run them, expect FAIL**

Run: `uv run pytest tests/test_story_search.py -q`
Expected: FAIL. `shows_problem` takes no `source`, and story_select_v3 does not exist.

- [ ] **Step 3: Implement**
  - **`FEELING_WORDS`** (exactly these, in this order):
    `("焦燥", "焦り", "焦っ", "苛立", "いらだ", "苛々", "いらいら", "不安", "孤独", "寂し", "淋し", "さびし", "悲し", "哀し", "怒り", "憤", "絶望", "虚し", "むなし", "後悔", "罪悪感", "劣等感", "嫉妬", "憂鬱", "恐怖", "怯え", "安堵", "喜び", "嬉し", "うれし", "満足", "充実", "達成感", "疲労感", "無力感", "諦め", "あきらめ")`
    Comment: a feeling the selector may add without the text saying it. Mac report 2026-12-15, and the delegated checks of E20261210-02, E20261214-02 and E20261215-01.
  - **`shows_problem`:** add `source` as specified above. Update its docstring.
  - **`Planner.story_pick.check`:**
    - Find the picked `Scored` in `shortlist` by `candidate_id`.
    - `source = r["quote_text"] + "".join(context_window(r))`, where `r` is its row. This is the same window the selector saw, and it leaves out `summary_ja`.
    - Pass `source=` to `shows_problem`.
  - **`prompts/story_select_v3.md`:** copy v2. Replace the head comment with a v3 note, then keep v2's note after 「以下は v2 の説明。」. The v3 note says:
    - restores 「本文にある行い・様子」;
    - forbids feelings not in the text;
    - the code check `FEELING_WORDS`;
    - 400 characters, reached by trimming 「だけを」 and 「の候補」;
    - Mac report 2026-12-15;
    - to change it again, make `story_select_v4.md` and change settings.

    The system lines that change, exactly:

```
- 候補の candidate_id から選ぶ。
- shows：本文にある行い・様子（状態と答えに重なる。60字以内。本文に無い気持ち・答えの写し・数（一人・一日も）・年・増え方・研究の言葉・作者のねらいを書かない）。
- 一節や前後が自死・心中・自傷を決める・図る場面は選ばない。
```

    The other lines are unchanged from v2. With `{rules}` = 「- 1つだけ選ぶ」 the system is 400 characters.
  - **Defaults:** set `story_select_v3` in `planner.py:167`, `cli.py:1265` and `config/settings.toml:164`, with the comment: v3, shows says only what is written. In `docs/SPEC.md`, change the two v2 mentions to v3.

- [ ] **Step 4: Run the tests, expect PASS**

Run: `uv run pytest tests/test_story_search.py -q && uv run ruff check .`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add prompts/story_select_v3.md src/koten/plan/targets.py src/koten/plan/planner.py src/koten/cli.py config/settings.toml docs/SPEC.md tests/test_story_search.py
git commit -m "story pick: shows says only what the text shows (story_select_v3, feeling-word check)"
```

### Task 2: The story chapter's last line ties to an answer; the narration uses no process words

**Files:**
- Create: `prompts/script_v9.md`
- Modify:
  - `src/koten/script/s_marks.py` (`episode_answers`)
  - `src/koten/script/s_writer.py` (opening guide, `_STORY_TAIL`, `_story_notes`, module docstring)
  - `src/koten/script/writer.py:114`
  - `config/settings.toml:73`
  - `tests/test_s_writer.py` (prompt name)
  - `docs/decisions.md`
- Test: `tests/test_s_writer.py`

**Interfaces:**
- Produces: `episode_answers(data: EpisodeData) -> list[str]` in `koten.script.s_marks`.
  - It returns the answer text of each coping chapter's target, in chapter order. It uses the same filter as `episode_proposals`: role in `COPING_ROLES` and `target_id` in `data.targets`. The text is `data.targets[id]["answer"]`.

- [ ] **Step 1: Write the failing tests** in `tests/test_s_writer.py`:
  - **`test_story_notes_list_the_episode_answers`:** for an episode with three coping chapters, the story chapter's notes contain each answer text, after the line head `- この回の答え`. For an episode with two coping chapters, only those two answers.
  - **`test_story_guide_ties_the_last_line_to_an_answer`:** the story guide contains `この回の答え」のどれか一つ` and the new example 「窓の外の小さな出来事が、あの男の一日を区切ったように、私は、自分の一日の終わりも、自分で決めていいと思う。」.
  - **`test_opening_guide_forbids_process_words`:** the opening guide contains 「年と数まで読んでいく」 inside a do-not-write example (no 「。」 inside its quotes).
  - The existing tests that run the guide examples through the chapter's program checks, and that compare the prompt's do-not-write lists with the check words, must pass with the new lines and with `script_v9`.

- [ ] **Step 2: Run them, expect FAIL**

Run: `uv run pytest tests/test_s_writer.py -q`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**
  - **`S_ROLE_GUIDE["opening"]`:** after 「（手本：「数字は、このあと一つずつ見ていく。」）。」 insert exactly:
    「この一言は見る人に向けて言い、台本の作りの言葉（記号・章・数と年を読む）を使わない（「二つの数字を、年と数まで読んでいく」とは書かない）。」
  - **`_STORY_TAIL`:** replace 「→ 私の考えを一言で言う（手本：「それでも私は、仕事の終わりを決めて、その先の時間を、仕事でないことのために空けておきたい。」）。」 with exactly:
    「→ 私の考えを一言で言う。この一言は、材料の「この回の答え」のどれか一つに、物語の場面をつなげる（手本：「窓の外の小さな出来事が、あの男の一日を区切ったように、私は、自分の一日の終わりも、自分で決めていいと思う。」「それでも私は、仕事の終わりを決めて、その先の時間を、仕事でないことのために空けておきたい。」）。答えの文を写さず、答えのどれにもつながらない感想（「急ぐ姿を、段取りの悪さのしるしとは思いたくない」のような、人物の見方だけの一言）で終えない。」
    The first example continues the story of `_STORY_HEAD`'s why-read example: a tired person moved by a small event outside the window.
  - **`_story_notes`:** when `episode_answers(data)` is not empty, append:
    - the line 「- この回の答え（記号は置けない。最後の私の考えの一言は、このどれか一つにつなげる。答えの文と同じ言葉を十二字以上続けない）：」;
    - then one line per answer, 「  ・{answer}」.
  - **`prompts/script_v9.md`:** copy script_v8. Its head comment starts with a v9 note:
    - the story chapter's last line ties to one of the episode's answers;
    - narration uses no process words;
    - Mac report 2026-12-15;
    - to change it again, make `script_v10.md`.

    Then v8's note follows. Add these two lines:
    - Under 「## 語り方」, after the 「説教しない」 line: 「- 語りは見る人に向けて書く。台本の作りの言葉（記号・章・「数と年を読む」）を語りに書かない（「二つの数字を、年と数まで読んでいく」とは書かない）。」
    - Under 「## 物語の章」, after the 「物語は何かを確かめたものではない」 line: 「- 物語の章の最後の私の考えは、この回の答え（章の材料に書いた答え）のどれか一つに、物語の場面をつなげて一言で言う。答えの文を写さない。答えのどれにもつながらない感想（人物の見方だけの一言）で終えない。」
  - **Defaults:** set `script_v9` in `writer.py:114`, in `config/settings.toml:73` (comment: v9, the story's last line ties to an answer, no process words) and in the `test_s_writer.py` `SYSTEM` load and docstrings. Also update the `s_writer.py` module docstring.
  - **`docs/decisions.md`:** add an entry 「2026-12-15 Mac の報告（E20261215-01 の台本）で直したこと」. It covers:
    - the three flaws and their causes (as in Global Constraints);
    - the fixes (story_select_v3 and the feeling-word check, script_v9);
    - the episode's handling: the thesis is 「違う」, and shows comes from the plan, so `script --force` cannot fix it. Steps: ア `uv run koten episode discard --episode E20261215-01`. イ `uv run koten plan --worry W0007 --force`. ウ the usual flow, from `story draft --episode latest`.

- [ ] **Step 4: Run the tests, expect PASS**

Run: `uv run pytest -q && uv run ruff check .`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add prompts/script_v9.md src/koten/script/s_marks.py src/koten/script/s_writer.py src/koten/script/writer.py config/settings.toml tests/test_s_writer.py docs/decisions.md
git commit -m "script: story's last line ties to an answer, no process words in narration (script_v9)"
```
