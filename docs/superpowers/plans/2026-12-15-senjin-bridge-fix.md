# 昔の人のまわりの橋渡しの文の直し（Mac の 2026-12-15 15:49 の報告）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop the coping chapters' lead-in and bridge sentences around an old person (先人) from being rejected by the judge as `fact_unsupported` again and again.
- In E20261215-02 this stopped the whole script at ch4 after 3 tries.
- It also cost rewrites in E20261214-02 and E20261215-01.

**Architecture:**
- **Writer side:**
  - The guide in `s_writer.py` `_COPING` loses the era-word example and gains a rule: the lead-in and the bridge say nothing about the old person's time, place, belongings or acts outside the marks.
  - A new program check in `s_checks.py` stops era words in coping chapters with a precise message. The writer gets that message on retry.
  - New prompt `script_v10`.
- **Judge side:** new prompt `judge_v8`.
  - Its exemption for bridges also covers a bridge that only reuses words already in the mark text (帳面).
  - Its `fact_unsupported` names the era and object additions explicitly.

**Tech Stack:** Python 3.13, pytest, ruff.

**Spec:** the Mac report of 2026-12-15 (15:37〜15:49), quoted in Global Constraints. Binding rule from CLAUDE.md 「絶対に守ること」: background facts (persons, eras, places) are spoken only through marks (SPEC R6). The old person's acts come only from `{{senjin:ID}}`.

## Global Constraints

- **The report, verbatim (the three tries at ch4, coping_work):**
  - 1回目：10文目「ここで、ずいぶん昔に生きた一人の名前を挙げたい。」／12文目「朝いちばんに手帳を開くAさんの手元にも、よく似た帳面がある。」
  - 2回目：8文目「どの行も同じ重さで抱えたままでは、夕方の手帳に、やり終えた手応えを探すのは難しい」（研究の所に感想）
  - 3回目：12文目「Aさんが月曜の朝に開く手帳と、どこか似た紙が、遠い昔の机の上にもあった。」
  - 前からの癖：先人の記号の前後の「橋渡しの文」が、毎回 fact_unsupported で書き直しになっている。
    - E20261214-02：ch4・ch6 で2回ずつ
    - E20261215-01：ch4・ch5 で1回、ch6 で2回
- **The old person in ch4** is `SJ-franklin-daily-scheme`. Its mark text: 「フランクリンは、小さな帳面に一日の時間割を書いた。…」.
  - 「ずいぶん昔に生きた」 and 「遠い昔の机の上にもあった」 add an era and an object outside the marks. That is a real `fact_unsupported`.
  - 「Aさんの手元にも、よく似た帳面がある」 only reuses 帳面 from the mark text. It adds no fact.
- **Root causes:**
  - The guide's bridge example 「遠い昔の話だが、今の職場から遠い話でもない。」 itself says an era outside the marks.
  - The guide never says the lead-in and the bridge must not describe the old person.
  - The repeat check (v8) makes the writer vary these sentences per chapter. With only these examples, it invents more specific ones.
  - judge_v7 exempts bridges that 「昔の人について新しいことを言わずに、今の私たちに引き寄せる」, but gives no example that reuses a mark word. Its rule 「迷うときは問題ありにする」 then rejects it.
- **Released prompts are never edited.** script_v9 and judge_v7 ran on the Mac. Make `prompts/script_v10.md` and `prompts/judge_v8.md`.
- **Problem-line format:** lines start with `CHECK`（「検査：」）and end with `_q(s.raw)`, like the other checks in s_checks.
- **`OLD_TIME` words** (exact, in this order): `遠い昔|ずいぶん昔|大昔|昔に生き|当時|何百年|世紀`.
  - They are checked only in `s.ai` (the writer's words, outside marks) and only in coping chapters (`COPING_ROLES`).
  - 「昔の人」 and 「昔と比べる」 are not in the list.

## Review Focus

1. **Era words inside a mark** (for example 「当時」 in a `{{senjin:…}}` text or a `{{senjin_who:…}}` text) must not trip the new check. Only the writer's own words count.
   - Test: Task 1 Step 1, a sentence whose 当時 is only inside a mark passes.
2. **Era words in non-coping chapters** must not trip the check. The story chapter may retell 「当時」 from its context, and the stats-past chapter says 「昔と比べる」.
   - Test: Task 1 Step 1, a story-role sentence with 当時 passes.
3. **The guide's examples must pass the program checks**, including the new one (`tests/test_s_writer.py` runs them).
   - Test: the existing guide-example test.
4. **Prompt and check parity:** every `OLD_TIME` word appears in script_v10's system prompt, so the writer is told what the check stops.
   - Test: Task 1 Step 1.
5. **The judge exemption must not let real additions through.** judge_v8 must still name 「ずいぶん昔に生きた」 and 「遠い昔の机の上にもあった」 as `fact_unsupported` examples.
   - Test: Task 2 Step 1.

---

### Task 1: Writer side — the lead-in and the bridge say nothing about the old person

**Files:**
- Create: `prompts/script_v10.md`
- Modify:
  - `src/koten/script/s_checks.py` (`OLD_TIME`, `_old_time_issues`, call in `s_chapter_issues`)
  - `src/koten/script/s_writer.py` (`_COPING`, module docstring)
  - `src/koten/script/writer.py:114`
  - `config/settings.toml:73`
- Test:
  - `tests/test_s_checks.py`, or the file that tests s_checks sentence checks (find it with `grep -l "_inference_issues\|言い直し" tests/`)
  - `tests/test_s_writer.py`

**Interfaces:**
- Produces:
  - `OLD_TIME: re.Pattern[str]` in `koten.script.s_checks`.
  - `_old_time_issues(s: Sentence, role: str) -> list[str]`. It returns one problem line when `role in COPING_ROLES` and `OLD_TIME.search(s.ai)`. Otherwise it returns `[]`.

- [ ] **Step 1: Write the failing tests**

  In the s_checks test file, build the chapters the way the neighbouring tests do. Each case is checked through `s_chapter_issues`, looking for `"昔の人の時代"` in the issues:

  | Role | Sentence | Expect |
  |---|---|---|
  | coping_work | 「ここで、ずいぶん昔に生きた一人の名前を挙げたい。」 | a line containing 「昔の人の時代」 and 「ずいぶん昔」 |
  | coping | 「Aさんが開く手帳と、どこか似た紙が、遠い昔の机の上にもあった。」 | 「遠い昔」 |
  | coping_work | `{{senjin_who:ID}}{{senjin:ID}}`, with test data whose mark texts contain 当時 | no 「昔の人の時代」 |
  | story | 「当時の庄造は、…」 (use whatever story sentence the fixtures allow) | no 「昔の人の時代」 |

  In `tests/test_s_writer.py`:
  - Load `SYSTEM` from `script_v10`.
  - Add `test_prompt_names_every_old_time_word`: each alternative of `OLD_TIME.pattern.split("|")` appears in `SYSTEM`. For 「昔に生き」, the prompt text 「昔に生きた」 contains it.
  - Add `test_coping_guide_has_no_era_bridge_example`:
    - The `_COPING` guide does not contain 「遠い昔の話だが」.
    - It contains the new example 「Aさんにも、身に覚えのある迷いだと思う。」.
    - It contains the rule head 「前置きとこの一文では、昔の人の時代」.

- [ ] **Step 2: Run them, expect FAIL**

Run: `uv run pytest tests/test_s_writer.py <the s_checks test file> -q`
Expected: FAIL. There is no `OLD_TIME`, no script_v10, and the old example is still in the guide.

- [ ] **Step 3: Implement**
  - **`s_checks.py`:**
    - Add `OLD_TIME = re.compile(r"遠い昔|ずいぶん昔|大昔|昔に生き|当時|何百年|世紀")`, with the comment: the old person's era is spoken only by `{{senjin_who}}` and `{{senjin}}` (Mac report 2026-12-15).
    - Add `_old_time_issues(s, role)`. Its message, exactly:
      `f"{CHECK}昔の人の時代：時代の言葉（「{m.group(0)}」）を記号の外で書かない。どんな人かは {{{{senjin_who:…}}}}、したことは {{{{senjin:…}}}} が言う。前置きは「ここで、{{{{senjin_name:…}}}}の話をしよう。」のように名前の記号で出し、そのあとの一文は今の私たちか例え話の人物のことだけを言う{_q(s.raw)}"`
    - Call it in `s_chapter_issues` next to `_inference_issues(s)`.
  - **`s_writer.py` `_COPING`:**
    - Replace the example 「遠い昔の話だが、今の職場から遠い話でもない。」 with 「Aさんにも、身に覚えのある迷いだと思う。」.
    - Right after the sentence ending 「（「〜た、と言える」と書かない）。」, insert exactly:
      「前置きとこの一文では、昔の人の時代（遠い昔・ずいぶん昔・大昔・昔に生きた・当時・何百年・世紀）・国や場所・持ち物・したことを、記号の文の外で言わない（どんな人かは {{senjin_who:ID}}、したことは {{senjin:ID}} が言う。「ずいぶん昔に生きた一人」「似た紙が、昔の机の上にもあった」とは書かない）。この一文は、今の私たちか例え話の人物のことだけを言い、記号の文にある物を例え話の人物の側に持ち込んで比べない。」
  - **`prompts/script_v10.md`:**
    - Copy script_v9. Its head comment starts with a v10 note: the lead-in and bridge around an old person say nothing about the person outside the marks; era words are stopped by the check; Mac report 2026-12-15 15:49; to change it again, make `script_v11.md`. v9's note follows.
    - Under 「## 昔の人」, replace the example 「遠い昔の話だが、今の職場から遠い話でもない。」 with 「Aさんにも、身に覚えのある迷いだと思う。」.
    - Add a new line after the 「そのあと、今の私たちに引き寄せる一文」 line:
      「- 前置きと、今の私たちに引き寄せる一文では、昔の人の時代（「遠い昔」「ずいぶん昔」「大昔」「昔に生きた」「当時」「何百年」「世紀」）・国や場所・持ち物・したことを、記号の文の外で言わない。どんな人かは {{senjin_who:ID}}、したことは {{senjin:ID}} が言う。プログラムの検査が時代の言葉を止める。「ずいぶん昔に生きた一人」「似た紙が、昔の机の上にもあった」とは書かない。引き寄せる一文は、今の私たちか例え話の人物のことだけを言い、記号の文にある物を例え話の人物の側に持ち込んで比べない。」
  - **Defaults:** set `script_v10` in `writer.py:114` and `config/settings.toml:73` (comment: v10, the lead-in and bridge around an old person say nothing about the person). Update the docstrings in s_writer.py and test_s_writer.py.

- [ ] **Step 4: Run the tests, expect PASS**

Run: `uv run pytest -q && uv run ruff check .`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add prompts/script_v10.md src/koten/script/s_checks.py src/koten/script/s_writer.py src/koten/script/writer.py config/settings.toml tests/<s_checks test file> tests/test_s_writer.py
git commit -m "script: lead-in and bridge around an old person say nothing about the person (script_v10, era-word check)"
```

### Task 2: Judge side — pass bridges that add no fact; name the real additions

**Files:**
- Create: `prompts/judge_v8.md`
- Modify:
  - `src/koten/script/s_judge.py` (default, docstring)
  - `src/koten/script/writer.py:115`
  - `config/settings.toml:74`
  - `docs/decisions.md`
- Test: `tests/test_s_judge.py` (or the file that loads judge_v7; find it with `grep -rl judge_v7 tests/`)

**Interfaces:**
- Consumes: Task 1's `OLD_TIME` (only named in the decisions entry).
- Produces: `judge_v8`, the default judge prompt.

- [ ] **Step 1: Write the failing test** in the judge test file:
  - Load judge_v8's system.
  - Assert it contains 「ずいぶん昔に生きた一人」, 「似た紙が、遠い昔の机の上にもあった」 and 「Aさんの手元にも、よく似た帳面がある。」.
  - Update every existing `judge_v7` load in tests to `judge_v8`.

- [ ] **Step 2: Run it, expect FAIL**

Run: `uv run pytest <the judge test file> -q`
Expected: FAIL, because judge_v8 is missing.

- [ ] **Step 3: Implement**
  - **`prompts/judge_v8.md`:** copy judge_v7. Its head comment starts with a v8 note: a bridge that only reuses words of the mark text is not `fact_unsupported`; era, place, object and act additions are named as `fact_unsupported`; Mac report 2026-12-15 15:49; to change it again, make `judge_v9.md`. v7's note follows. Then:
    - At the end of the `fact_unsupported` line, append exactly:
      「昔の人の時代・国や場所・持ち物・したことを、記号の文に無い言葉で言い足す文も含む（例：「ここで、ずいぶん昔に生きた一人の名前を挙げたい。」「Aさんの手帳と似た紙が、遠い昔の机の上にもあった。」）。」
      Include the substrings 「ずいぶん昔に生きた一人」 and 「似た紙が、遠い昔の机の上にもあった」 exactly as the test asserts. Adjust the second example's wording so that it contains that exact substring.
    - In 「問題としないもの」, after the bullet about 「昔の人の記号の文のあとで、…今の私たちに引き寄せる文」, add a new bullet, exactly:
      「- 昔の人の記号の文にある言葉（たとえば記号の文が「帳面に書いた」と言うなら「帳面」）だけを使って、今の私たちや例え話の人物に引き寄せる文（例：「Aさんの手元にも、よく似た帳面がある。」）。新しい事実を言っていないので、fact_unsupported にしない。ただし、記号の文に無い時代・場所・物・行いを足していれば fact_unsupported にする。」
    - Also add a bullet: 「- 昔の人の記号の前で、名前の記号で人を出すと言うだけの前置き（例：「ここで、{{senjin_name:ID}}の話をしよう。」の〔 〕の外の言葉）。」
  - **Defaults:** set `judge_v8` in `s_judge.py:125` (and its docstring line 1), `writer.py:115` and `config/settings.toml:74` (comment: v8, a bridge that only reuses mark words is not fact_unsupported; era and object additions are).
  - **`docs/decisions.md`:** add an entry 「2026-12-15 Mac の報告（E20261215-02 の台本が ch4 で止まった）で直したこと」, in plain Japanese, in the style of the entry above it. It covers:
    - the three tries;
    - the cause (the guide's era example, no rule on describing the old person, the judge's missing example);
    - the fixes (script_v10 and the era-word check, judge_v8);
    - the episode's handling. The plan and the thesis do not change, and a script that ended in error can be re-run without `--force`. Steps: ア `git pull`, イ `uv run koten script --episode latest`, ウ the usual flow from `sources todo --episode latest`.

- [ ] **Step 4: Run the tests, expect PASS**

Run: `uv run pytest -q && uv run ruff check .`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add prompts/judge_v8.md src/koten/script/s_judge.py src/koten/script/writer.py config/settings.toml docs/decisions.md tests/<judge test file>
git commit -m "judge: bridges that only reuse mark words pass; era and object additions are fact_unsupported (judge_v8)"
```
