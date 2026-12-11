# Delegated checks for stats, series and findings — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the independent Opus the owner delegated to ("Claude（オーナーが任せた）") check the statistics, statistic series and research findings an episode uses, exactly as it already checks facts, synopses, scenes, targets and the thesis. Private surveys, paid papers, rows with a trend, short lines and senjin stay owner-only.

**Architecture:** Today, `merge_checks` refuses every delegated press on stats, series and findings, and each ledger treats only the owner's mark as "checked". This plan:
- makes `DELEGATED_CHECKER` a second "checked" value for these three ledgers: series `owner_ok`, the stats checked predicate, and findings `verified`;
- lets `merge_checks` write delegated rows through the same writers the owner uses, with the owner-only exceptions;
- extends the owner's todo page to drop rows the delegated check has already decided.

Trends stay owner-only in code. Only an owner row may hold a trend, and a delegated press on a row whose card offers a trend tick is refused.

**Tech Stack:** Python 3.13, typer, sqlite3, pytest, ruff (`uv run pytest`, `uv run ruff check .`).

**Spec:**
- docs/decisions.md, 「2026-12-11 オーナーの返事：統計と研究の確かめも任せる」: the owner's answer and Claude's rulings.
- CLAUDE.md, the 「絶対に守ること」 trend rule.
- The delegated-check rules already in force for facts and story rows (CLAUDE.md, the `--delegated` line; docs/sources_check.md, 「任せた確かめ」).

## Global Constraints

- Checker values are exact strings:
  - `HUMAN_CHECKER = "オーナー"`
  - `AI_CHECKER = "AI（調べ役と見直し役）"` (both in koten/db.py)
  - `DELEGATED_CHECKER = "Claude（オーナーが任せた）"`
  - `CHECKERS = (HUMAN_CHECKER, DELEGATED_CHECKER)`

  Move `DELEGATED_CHECKER` and `CHECKERS` into koten/db.py. koten/shortlines.py re-exports them, so every current import keeps working.
- A delegated press never rewrites an owner row:
  - stats: `checked_by == HUMAN_CHECKER`;
  - findings: `status == "verified"` and `checked_by == HUMAN_CHECKER`;
  - series: `checked_by == HUMAN_CHECKER`, whether or not the sha still matches.

  Skip such a press with `f"{name}：オーナーが確かめた行は書き換えない"`. An owner press may overwrite a delegated row.
- Delegated presses that stay refused, with these exact skipped texts:
  - `private_survey` and `paid_paper` leads: `f"{name}：民間の調査・有料の論文はオーナーが確かめる"`;
  - `short` and `senjin`: `f"{name}：短い言い方・先人は任せた確かめでは入れない"`;
  - a stat or series whose card offers a trend tick: `f"{name}：増え方のある行はオーナーが確かめる"`.
- Trend invariant (CLAUDE.md: 「増え続けています」は、増え方を人が確かめた統計の隣だけ):
  - a non-empty `trend` in stats.csv or stat_series.csv is valid only when `checked_by == HUMAN_CHECKER`;
  - writers keep a trend only for `HUMAN_CHECKER`;
  - series `trend_ok` needs `checked_by == HUMAN_CHECKER` as well as the sha match and `verify_trend`.
- A delegated "ok" needs the same ticks as an owner "ok":
  - finding: `read` and `retr`;
  - series: `joins` to keep the joins;
  - fact: `read` (already).
- Delegated rows count as checked everywhere the owner's do: approval blockers, `sources todo`, the planner's "checked first" ordering, `stats list --unchecked` and the owner's todo page.
- `merge_checks` with `checker=DELEGATED_CHECKER` and `accept_rest=True` raises `SourcesError`. The CLI already refuses this; the function must refuse it too.
- Never `git add -A`. Commit trailer, after a blank line:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01JrevJT1Wk5mWTdYxx8aqmH
  ```
- Do not touch license.py or R1–R8. Do not touch the e-Stat API code paths (`stats fetch`, `estat.py`) beyond the `lapsed` predicate named in Task 1.

## Review Focus

1. **A lapsed owner series.** The owner checked it, then a refetch changed its sha, and the todo lists it again. A delegated "ok" must be skipped as an owner row and stay on the owner's page. It must not silently become a delegated row.
2. **A delegated "違う" on an AI series** puts it on hold (保留) with the delegated note. On an owner series it is skipped. On a delegated series it downgrades to AI, just as an owner row does today.
3. **A delegated "ok" on a CC BY finding** writes `status verified` with checked_by delegated. The next AI import (`--accept-rest`) must not overwrite it. A later owner "ok" replaces it with checked_by オーナー.
4. **A hand-edited or old row with a trend and a non-owner checked_by** must fail `db init` (stats_problems or series_problems) with a clear message. It must never reach a script as an allowed 「増え続けています」.
5. **The whole sequence:**
   - delegated merge on one stat, one series and one finding (one of them 違う);
   - the owner page from the same todo shows only the undecided rows: the trend row, the private survey and the owner series;
   - the owner merge exits 0;
   - `unchecked_parts` is then empty for the delegated rows.

---

### Task 1: Delegated rows count as checked in the ledgers and their readers

**Files:**
- Modify:
  - src/koten/db.py: constants, `human_checked`, `stats_problems`, `load_series` (trend_ok);
  - src/koten/shortlines.py: re-export;
  - src/koten/stats/series.py: `series_problems` (around :865-883) and `owner_ok` (:1564);
  - src/koten/plan/planner.py: `_stats_for` (:1220-1232);
  - src/koten/plan/storyline.py: :362 and :407;
  - src/koten/media/produce.py: `unchecked_parts` (:727) and the blocker text (:585-592);
  - src/koten/script/run.py: :651;
  - src/koten/cli.py:
    - `stats list` (:5575-5625);
    - `stats fetch` lapsed (:5365);
    - `findings list` mark (:2665);
    - `findings build` message (:2619).
- Test:
  - tests/test_stat_series.py
  - tests/test_stat_series_db.py
  - tests/test_stats_cli.py
  - tests/test_findings.py
  - tests/test_produce.py, or the file that pins `unchecked_parts` for stats (tests/test_sources.py `test_unchecked_sources_lists_cited_rows_without_a_human_check`)
  - tests/test_storyline.py

**Interfaces:**
- Produces:
  - `koten.db.DELEGATED_CHECKER`, `koten.db.CHECKERS`.
  - `koten.db.checked(row) -> bool`: `checked_by.strip() in CHECKERS`.
  - `human_checked` stays, owner only, for any caller that needs owner-only.
  - `koten.stats.series.owner_ok(s, sha) -> bool`: now `s.checked_by in CHECKERS and s.checked_sha == sha`. The name is kept, and the docstring says it counts the delegated check, the same as `StoryRow.owner_ok`.
  - `koten.stats.series.trend_owner(s) -> bool`: `s.checked_by == HUMAN_CHECKER`.
  - `db.load_series`: `trend_ok = bool(s.trend) and owner_ok(s, sha) and trend_owner(s) and verify_trend(...)[0]`.

- [ ] **Step 1: Write the failing tests**
  - `test_series_problems_accepts_the_delegated_checker`: a series row with checked_by `DELEGATED_CHECKER` and a date has no checked_by problem.
  - `test_series_trend_needs_an_owner_row`: a series row with a valid trend and checked_by `AI_CHECKER` or `DELEGATED_CHECKER` gets a problem containing `"増え方（trend）はオーナーが確かめた行だけ"`. With `HUMAN_CHECKER` it gets none.
  - `test_stats_trend_needs_an_owner_row`: the same for `stats_problems`.
  - `test_delegated_series_is_owner_ok_but_not_trend_ok` (test_stat_series_db.py): load a delegated series with the matching sha. The SSD `owner_ok` is 1 and `trend_ok` is 0.
  - `test_stats_list_marks_a_delegated_series`: `stats list` shows `確かめ 任せた` for a delegated series at the current sha, and `--unchecked` hides it. The help text for `--unchecked` says `まだ確かめていない系列だけ（オーナーか任せた確かめ）`.
  - `test_lapsed_counts_a_delegated_check`: `stats fetch` reports a lapse for a delegated row whose sha changed. Model it on `test_list_shows_a_lapsed_owner_check`.
  - `test_unchecked_parts_counts_delegated_stats_as_checked`: a stat cited by the episode with checked_by `DELEGATED_CHECKER` is not in `unchecked_parts(...)["stats"]`. An AI stat still is.
  - `test_findings_list_marks_delegated_rows`: `findings list` shows `◇` for `status verified` with checked_by `DELEGATED_CHECKER`, `○` for the owner, `△` for ai_checked and `×` for not usable.
  - `test_planner_puts_delegated_stats_with_the_owner_ones`: `_stats_for` orders a delegated stat before an AI stat.
  - Update the tests that pin the old wording:
    - produce blocker: `人が元の資料で確かめていない統計・研究` → `まだ確かめていない統計・研究（オーナーか任せた確かめが要る）`;
    - storyline why: `オーナーが確かめた` → `確かめてある` for an owner or delegated row; `AI が確かめた` is unchanged.

- [ ] **Step 2: Run them and see them fail**

  Run `uv run pytest tests/test_stat_series.py tests/test_stat_series_db.py tests/test_stats_cli.py tests/test_findings.py tests/test_storyline.py -q`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement**
  - Constants:
    - Move `DELEGATED_CHECKER` and `CHECKERS` into db.py and re-export them from shortlines.py.
    - Add `checked` and `trend_owner`.
  - `series_problems`:
    - The allowed `checked_by` values are `("", AI_CHECKER, HUMAN_CHECKER, DELEGATED_CHECKER)`.
    - Add the trend-owner problem.
  - `stats_problems`: add the trend-owner problem.
  - Change `owner_ok`, and the `trend_ok` expression in `load_series`.
  - `produce.unchecked_parts`: stats use `checked`. Findings stay `status != "verified"`, because delegated findings are written verified in Task 2. Series follow `owner_ok` through keys.py with no change.
  - Planner: `ORDER BY COALESCE(checked_by,'') IN (?, ?) DESC, stat_id`, passing `CHECKERS`.
  - storyline: `owner=checked(row)` and the why text `確かめてある`.
  - run.py:651: `"本文で確かめてある"` when the status is verified.
  - `stats list`:
    - marks: `確かめ オーナー` / `確かめ 任せた` / `確かめが外れた` (checked_by in CHECKERS, not owner_ok) / `確かめ AI` / `確かめ 未`;
    - `--unchecked` help as in the test.
  - `stats fetch` lapsed: `t.checked_by in CHECKERS and …`.
  - `findings list`: the marks as in the test.
  - `findings build`: no change; delegated rows are verified.

- [ ] **Step 4: Run the full suite and ruff**

  Run `uv run pytest -q` and `uv run ruff check .`. Expected: all pass, ruff clean. Run `uv run koten db init` against the repo config (the cloud SSD path from settings) and check that the real ledgers still load. No current row has a trend, so the invariant holds.

- [ ] **Step 5: Commit**

  Commit the changed files by path, with a Japanese message of the form 「統計・系列・研究で、任せた確かめを確かめ済みに数える（増え方はオーナーの行だけ）」.

---

### Task 2: `sources merge --delegated` writes stats, series and findings; the owner page drops decided rows

**Files:**
- Modify:
  - src/koten/sources/check.py:
    - `merge_checks` (around :1713-2092);
    - the refusal at :1841-1844;
    - the protection sets at :1808-1813;
    - `_stat_row` (:1299-1319), `_finding_row` (:1322-1353), `_series_row` (:1571-1606), `_held_row` (:1645-1660);
    - `_series_item` (:896-962) and the stat item (:996-997), to share the trend-offered test;
    - `todo_drafts` (:2136-2262, `undecided_only`).
  - src/koten/cli.py: `sources merge` option and docstring text (:3141-3158), and the result wording (:3190-3300: use the existing `who` for stats, findings and series lines).
- Test:
  - tests/test_sources.py
  - tests/test_sources_story.py: replace `test_delegated_refuses_stats_and_findings` (:869).

**Interfaces:**
- Consumes: Task 1's `CHECKERS`, `checked`, `owner_ok` and `trend_owner`.
- Produces: `trend_offered(kind: str, d: Mapping[str, Any]) -> bool` in check.py.
  - For a stat: `d.get("trend") in TRENDS and str(d.get("trend_note") or "").strip()`.
  - For a series: the `_series_item` `ok_trend` test.
  - Used by the page items and by the delegated refusal.

- [ ] **Step 1: Write the failing tests**
  - `test_delegated_ok_writes_a_stat_series_and_finding`. Delegated "ok" on:
    - an AI stat: written with checked_by `DELEGATED_CHECKER`, checked_at the press day, and no trend;
    - an AI series with numbers: written with checked_by delegated and `checked_sha` equal to `check_sha(...)`. `owner_ok` is True and `trend_ok` is False after `load_series`;
    - a CC BY finding with `read` and `retr`: `status verified`, checked_by delegated, `retraction_checked_at` the press day.

    `res.stats_added`, `findings_added` and `series_added` list them.
  - `test_delegated_skips_owner_rows`: delegated "ok" and "ng" on an owner stat, an owner finding and an owner series, the last with a lapsed sha, are skipped with `：オーナーが確かめた行は書き換えない`. The ledgers are unchanged.
  - `test_delegated_refuses_leads_short_senjin_and_trend_rows`: each gets its exact skipped text from Global Constraints, and nothing is written for them.
  - `test_delegated_ng_holds_an_ai_series_and_downgrades_a_delegated_one`:
    - "ng" on an AI ledger series → status 保留, with the note from `join_note` carrying the delegated note;
    - "ng" on a delegated series → checked_by `AI_CHECKER`, `checked_sha` "" (as `_held_row` does for owner rows today).
  - `test_delegated_finding_needs_read_and_retr`: without the ticks it is skipped with the existing 「本文の結果の節と、取り下げ・訂正を確かめた印が要る」.
  - `test_accept_rest_keeps_delegated_rows`: after a delegated merge, an `accept_rest` merge with the drafts does not overwrite the delegated stat, finding or series.
  - `test_owner_ok_replaces_a_delegated_stat`: a later owner "ok" writes checked_by オーナー.
  - `test_merge_refuses_accept_rest_with_the_delegated_checker`: `SourcesError`.
  - `test_owner_page_after_delegation_shows_only_undecided_stats` (Review Focus 5), through the CLI with the todo flow as in `test_owner_merge_after_delegated_ng_on_fact_and_synopsis`.
    - Start from a todo with: an AI stat, an AI series, an AI finding, a stat with a trend candidate, a private survey lead and a lapsed owner series.
    - Run the delegated merge. Then build `sources page --todo … --items`: it lists only the trend stat, the private survey and the owner series.
    - The owner merges those with `ok` (with the trend tick) and the command exits 0.
    - `unchecked_parts` for an episode citing all of them is then empty.
  - Update `test_delegated_refuses_stats_and_findings` into the tests above (remove its old assertion that stats are refused).

- [ ] **Step 2: Run them and see them fail**

  Run `uv run pytest tests/test_sources.py tests/test_sources_story.py -q`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement**
  - In `merge_checks`, replace the blanket refusal with the ordered checks for a delegated press:
    - kind `private_survey` or `paid_paper` → refuse;
    - kind `short` or `senjin` → refuse;
    - an owner row → skip;
    - `trend_offered` → refuse;
    - otherwise fall through to the owner path with `by=checker`.
  - Raise `SourcesError` for `accept_rest` with a delegated checker.
  - Protection sets for `accept_rest`, growth and ng include delegated rows:
    - `human_stats`: checked_by in CHECKERS;
    - `human_series`: checked_by in CHECKERS;
    - `human_findings`: status verified, as today.
  - The skip-owner-row test for a delegated press uses `HUMAN_CHECKER` only.
  - Writers:
    - `_stat_row`: checked_by=`by`; the trend only for `HUMAN_CHECKER`.
    - `_finding_row`: `human = by in CHECKERS`, so status is verified and `retraction_checked_at` is the press day.
    - `_series_row`:
      - joins rule and `checked_sha` for `by in CHECKERS`;
      - the trend only for `HUMAN_CHECKER`.
    - `_held_row`: downgrade when `prev checked_by in CHECKERS`.
  - `todo_drafts(undecided_only=True)` also drops:
    - stats whose ledger row is `checked`;
    - series that are `owner_ok` at the current sha;
    - findings whose ledger status is verified.
  - CLI:
    - The `--delegated` help and docstring name the kinds it now enters and the ones it leaves to the owner.
    - The result lines for stats, findings and series use `who` (「任せた確かめ」 vs 「あなた」/「人」) the way facts and story lines already do.

- [ ] **Step 4: Run the full suite and ruff**

  Run `uv run pytest -q` and `uv run ruff check .`. Expected: all pass, ruff clean. tests/test_sources_page.py can time out under full-suite load; if it does, re-run it alone.

- [ ] **Step 5: Commit**

  Commit with a message of the form 「任せた確かめで統計・系列・研究を入れる（民間の調査・有料の論文・増え方の行はオーナー）」.

---

### Task 3: Docs and rules

**Files:**
- Modify:
  - CLAUDE.md: only these lines:
    - the 「統計と研究の候補」 line's 「回で使った AI の行は承認の前に人が確かめる」 clause;
    - the 「回で使った事実・あらすじ…」 delegated line;
    - nothing in 「絶対に守ること」 (the trend rule stays as written).
  - docs/sources_check.md:
    - the table of states (:12-17);
    - 「### 任せた確かめ」 (:84-99): remove 「統計・研究の確かめにも広げるかは、まだ…」.
  - docs/stat_series.md: the check_sha / owner line (~:60).
  - docs/findings.md: the verified and ai_checked lines (:14, :44, :101-104, :159-160).
  - docs/decisions.md: under 「2026-12-10 段3-4 で決めたこと」, mark the 「まだ（オーナーへの確かめが残る）」 bullet as answered, pointing to the 2026-12-11 entry.
- Test: none. Run the full suite once to confirm nothing reads the docs.

- [ ] **Step 1: Write the docs**
  - In plain Japanese, the same style as the surrounding lines.
  - The delegated-check section of docs/sources_check.md says what the independent Opus checks per card:
    - **統計**: opens the source URL through koten.net, or reads the page image from `sources locate`, and confirms the number, unit, year, survey name and the scope sentence. Never the e-Stat API host from the cloud.
    - **系列**: compares the label and unit with the table title and the chosen category names in docs/estat and the card's numbers. It may open www.e-stat.go.jp pages through koten.net if reachable, but never api.e-stat.go.jp. If unsure, it leaves the row to the owner.
    - **研究**: opens the paper and checks the short sentence, who was studied, the limits and retractions. It answers with `"read": true, "retr": true`. Papers that are not CC BY or CC0 are read, not saved.
    - **事実**: `"read": true`, as already documented.
  - The reply shape is `{k: {"v": "ok"|"ng", "note": …, ticks}}`.
  - Rows it refuses (民間の調査・有料の論文・増え方のある行・短い言い方・先人) and rows it is unsure about go to the owner's page.
  - `stats list` marks: オーナー / 任せた / 外れた / AI / 未. `findings list`: ○ owner, ◇ delegated, △ AI, × not usable.

- [ ] **Step 2: Run `uv run pytest -q` and `uv run ruff check .`**

  Expected: all pass.

- [ ] **Step 3: Commit and push**

  Commit with a message of the form 「文書：統計と研究も任せた確かめで（2026-12-11 オーナー）」, then push with the retry loop:
  ```bash
  for i in 1 2 3 4; do git push -q -u origin claude/koten-pipeline-m0-m1 && break; sleep $((2**i)); done
  ```
