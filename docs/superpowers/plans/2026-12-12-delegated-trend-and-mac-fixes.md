# Delegated trend checks and two Mac-report fixes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the owner-delegated independent Opus confirm trend rows (「増え続けている」), and fix two problems from the Mac report: a repeated survey name on the screen source line, and an unreadable login-failure message.

**Architecture:**
- Trend: today trend is owner-only. Several places enforce that:
  - two ledger validators;
  - `trend_owner`;
  - two row writers;
  - the delegated refusal;
  - the trend-dropped report.

  Each moves from `== HUMAN_CHECKER` to `in CHECKERS`, and `trend_owner` is renamed `trend_checked`. The press must still carry `"trend": true`. AI rows never hold a trend.
- Screen source line: dedupe by the resolved survey and publisher instead of by mark.
- LLM error: read `result` from the JSON stdout on a non-zero exit.

**Tech Stack:** Python 3.13, uv, pytest, ruff, CSV ledgers, SQLite on the SSD.

**Spec:** docs/decisions.md entry 「2026-12-12 オーナーの返事：「増え続けている」と言える統計の確かめも任せる」. It records the question, the owner's 「1.はい」, the rule, what stays unchanged, and the Mac report items.

## Global Constraints

- Trend columns (stats: trend・trend_note; series: trend・trend_from・trend_to・trend_note) may be non-empty only on rows whose checked_by is 「オーナー」 or 「Claude（オーナーが任せた）」. Never on 「AI（調べ役と見直し役）」 rows or unchecked rows.
- A press keeps a trend only with `"trend": true`, and only when the code offers it (`trend_offered`; series also `verify_trend`). The same rule applies to both checkers.
- Never write checked_by 「オーナー」 for a row the owner did not press.
- Delegated presses stay refused for these (texts unchanged):
  - private surveys, paid papers, non-CC-BY/CC0 findings (LEAD_SKIP);
  - short lines and senjin (SHORT_SKIP);
  - owner rows (OWNER_SKIP);
  - held stats/series and draft findings (HELD_SKIP);
  - self-edits (FIX_SKIP).
- Numbers and survey names reach the screen only as marks resolved from the DB. Never write resolved text into the script.
- Never `git add -A`, never `git add -f`, never stage `.superpowers/`.
- End every commit message with exactly:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01JrevJT1Wk5mWTdYxx8aqmH
  ```

## Review Focus

1. A delegated 合っている with `"trend": true` on a trend series whose joins are unticked, where the trend needs the joins. The trend is dropped and the series is listed in `series_trend_dropped`, the same as for the owner.
2. `db init` / `load_series` / `load_stats` on ledgers with a delegated trend row: loads, and `trend_ok` is true. An AI row with a trend is still a ledger problem.
3. A 違う on a delegated trend stat: held, with the trend cleared (the existing C1 path stays green).
4. After a delegated press decides a trend row, `todo_drafts(undecided_only=True)` no longer shows it on the owner page.
5. A delegated `"trend": true` on a stat whose trend_note is empty (not offered): the trend is not written.

---

### Task 1: Trend rows may be confirmed by the delegated check

**Files:**
- Modify: `src/koten/db.py` (comment ≈:423, `TREND_OWNER_PROBLEM` ≈:428, `stats_problems` ≈:479, `load_series` ≈:566)
- Modify: `src/koten/stats/series.py` (`series_problems` ≈:889, `trend_owner` ≈:1578 → `trend_checked`)
- Modify: `src/koten/sources/check.py` (import, `_read_lines` ≈:601, `_stat_row`, `_series_row` ≈:1632, `TREND_SKIP` and `_delegated_refusal` ≈:1798-1833, the trend-dropped report ≈:2143, docstrings that say the trend is owner-only)
- Modify: `src/koten/cli.py` (any merge or `stats list` wording that says the trend is owner-only)
- Test: `tests/test_sources.py`, `tests/test_stat_series.py`, `tests/test_stat_series_db.py`

**Interfaces:**
- Produces: `koten.stats.series.trend_checked(s: Series) -> bool`, true when `s.checked_by in CHECKERS`. It replaces `trend_owner`; update every caller and test.
- Produces: `TREND_OWNER_PROBLEM` (keep the name) with the exact text 「増え方（trend・trend_from・trend_to・trend_note）はオーナーか任せた確かめが確かめた行だけ。消すか、確かめのページで増え方に印を付ける（checked_by は手で書き換えない）」.
- Removes: the `TREND_SKIP` constant and its refusal branch. `trend_offered` stays; the page still uses it.

- [ ] **Step 1: Write the failing tests** (in `tests/test_sources.py` unless noted; reuse the existing delegated-merge helpers such as `_delegate`, `_keys`, `PLAIN_STAT`, and the trend stat and trend series fixtures already used by the T2 whole-sequence test):
  - `test_delegated_trend_tick_keeps_the_trend_on_stats_and_series`: a delegated ok with `"trend": true` on a trend stat and a trend series. The stats.csv row keeps trend and trend_note with checked_by DELEGATED. The series row keeps trend, trend_from, trend_to and trend_note with the checked_sha written. `res.skipped == []`.
  - `test_delegated_ok_without_trend_tick_clears_the_trend`: the same cards without `"trend"`. Trend columns are empty and the rows are still checked by DELEGATED.
  - `test_delegated_trend_on_unoffered_stat_is_not_written` (Review Focus 5): a stat with trend but an empty trend_note, delegated `"trend": true`. Trend columns are empty.
  - `test_delegated_trend_dropped_when_joins_unticked_is_reported` (Review Focus 1): mirror the existing owner `series_trend_dropped` test with `checker=DELEGATED_CHECKER`. The series is in `res.series_trend_dropped` and its trend columns are empty.
  - `test_owner_page_drops_trend_rows_the_delegated_check_decided` (Review Focus 4): after the delegated tick, `todo_drafts(..., undecided_only=True)` has neither card.
  - In `tests/test_stat_series_db.py` (Review Focus 2): `test_delegated_trend_series_loads_with_trend_ok`. A ledger series checked_by DELEGATED with a valid trend and matching sha loads, and `trend_ok` is 1. The same row with checked_by AI_CHECKER is refused with `TREND_OWNER_PROBLEM`.
  - In `tests/test_stat_series.py`: `series_problems` accepts a trend on a DELEGATED row and rejects it on AI and on empty checked_by. Do the same for `stats_problems` (wherever the existing stats trend-invariant test lives).
  - Update the existing tests that asserted `TREND_SKIP` or "delegated never writes trend". They now assert the new behaviour; do not delete them.

- [ ] **Step 2: Run the new tests and see them fail**
  Run: `uv run pytest -q tests/test_sources.py tests/test_stat_series.py tests/test_stat_series_db.py -k "trend"`
  Expected: the new tests fail (trend cleared, or TREND_SKIP in skipped).

- [ ] **Step 3: Implement.** In each enforcement site, change the owner-only check to `in CHECKERS`:
  - `stats_problems` and `series_problems`: `!= HUMAN_CHECKER` → `not in CHECKERS`;
  - `_stat_row`: `by != HUMAN_CHECKER` → `by not in CHECKERS`. Leads (`from_lead`) still never keep a trend;
  - `_series_row`: `by == HUMAN_CHECKER` → `by in CHECKERS`;
  - the trend-dropped report: `checker == HUMAN_CHECKER` → any checker;
  - `load_series` and `_read_lines`: use `trend_checked`.

  Delete the `TREND_SKIP` branch in `_delegated_refusal` and fix its docstring order list. Update every comment and docstring that says 増え方はオーナーの行だけ to say オーナーか任せた確かめ.

- [ ] **Step 4: Run the tests and see them pass**
  Run: `uv run pytest -q tests/test_sources.py tests/test_stat_series.py tests/test_stat_series_db.py tests/test_stats_cli.py`
  Expected: PASS.

- [ ] **Step 5: Real-ledger check.** Copy config/settings.toml to a scratch copy pointing at a temp SSD dir, then run `uv run koten db init` with it, as the earlier tasks did. Expected: it loads (53 stats, 18 series, 278 points) with no problems.

- [ ] **Step 6: Commit** (`git add` the touched src and test files by name). Subject: 「増え方のある統計・系列も任せた確かめで（2026-12-12 オーナー「はい」）」.

### Task 2: Screen source line names each survey once; login failures show the reason

**Files:**
- Modify: `src/koten/script/s_layers.py` (≈:117-171, `stat_src` collection)
- Modify: `src/koten/llm.py` (≈:332-334, the non-zero exit branch)
- Test: `tests/test_s_layers.py`, `tests/test_llm.py`

**Interfaces:**
- Consumes: the resolver behind `{{stat_src:KEY}}` in `src/koten/script/placeholders.py` ≈:493-497. It uses survey and publisher from the episode's stat entry. Find how s_layers reaches that entry for a chart key (the same `data` lookup `_stat_lines` uses).

- [ ] **Step 1: Write the failing tests**
  - `tests/test_s_layers.py::test_source_line_names_a_survey_once_when_two_series_share_it`: one chapter uses two stat keys whose entries have the same survey 「労働安全衛生調査（実態調査）」 and publisher 「厚生労働省」, plus a third with 「労働力調査」 and 「総務省」. The single 出典 screen item has exactly two marks: the first key of the shared survey, then the third. When resolved, it reads 「出典：労働安全衛生調査（実態調査）（厚生労働省）・労働力調査（総務省）」.
  - `tests/test_llm.py::test_failure_shows_the_result_field_first`: the fake `claude` exits 1 with stdout `{"type":"result","is_error":true,"duration_api_ms":0,"result":"Failed to authenticate: this login reached its time limit"}`. The LLMError message contains 「Failed to authenticate」 and starts with 「… が失敗しました（終了コード 1）：Failed to authenticate」. A non-JSON stderr failure keeps today's message.

- [ ] **Step 2: Run them and see them fail**
  Run: `uv run pytest -q tests/test_s_layers.py tests/test_llm.py -k "once or result_field"`

- [ ] **Step 3: Implement.**
  - s_layers: keep a seen set of `(survey, publisher)` from each key's stat entry, and append the `stat_src` mark only for a new pair. If a key has no entry, keep its mark, so the resolver still raises its usual error.
  - llm.py: on a non-zero exit, try `json.loads(proc.stdout)`. If it gives a dict with a non-empty `result`, use `str(result)[:300]` as the message. Otherwise use `(proc.stderr or proc.stdout).strip()[:300]` as today.

- [ ] **Step 4: Run them and see them pass**
  Run: `uv run pytest -q tests/test_s_layers.py tests/test_llm.py tests/test_llm_cli_m2.py`

- [ ] **Step 5: Commit.** Subjects: 「画面の出典：同じ調査の名前は1回」 and 「claude の失敗の知らせ：result 欄を先に出す」 (two commits).

### Task 3: Docs and rules

**Files:**
- Modify: `CLAUDE.md`: the 絶対に守ること line 「「増え続けています」は、増え方を人が確かめた統計（trend）の隣だけ。」 and the two よく使うコマンド lines that list trend rows among what is not delegated (統計と研究の候補…, 回で使った事実…).
- Modify: `docs/sources_check.md`: the delegated section. Add the trend tick: what the Opus checks before `"trend": true` (the card's year numbers against the source, and the trend_note basis: year range, same survey, same question; joins ticked when the trend needs them). Remove trend from the refusal list and the state table.
- Modify: `docs/stat_series.md`: trend rules, the error table row for `TREND_OWNER_PROBLEM`, and the stats list marks.
- Modify: `docs/story.md` ≈:97: the delegation list.
- Modify: `docs/findings.md`: only if it mentions trend as owner-only.

- [ ] **Step 1: Edit.**
  - The CLAUDE.md rule becomes: 「「増え続けています」は、増え方をオーナーか、オーナーが任せた独立した Opus が確かめた統計（trend）の隣だけ（2026-12-12 オーナー「1.はい」）。」
  - The command lines drop 「増え方のある行」/「増え方（trend）のカードが出る統計と系列」 from the not-delegated lists, and add that the Opus presses `"trend": true` after checking the year numbers and the basis.
  - Keep every other owner-only item unchanged.

- [ ] **Step 2: Check.**
  - `grep -rn "増え方" CLAUDE.md docs/sources_check.md docs/stat_series.md docs/story.md docs/findings.md`: no remaining text says the trend is owner-only, except history in docs/decisions.md.
  - `uv run pytest -q` and `uv run ruff check .` pass. tests/test_sources_page.py has one known order-dependent failure (`test_the_note_by_the_buttons_never_hides_the_card`, present before this plan); it is not this plan's.

- [ ] **Step 3: Commit.** Subject: 「文書：増え方のある統計も任せた確かめで（2026-12-12 オーナー）」.
