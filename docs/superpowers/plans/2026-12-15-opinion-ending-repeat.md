# 語り手の考えの文末を、回の中で繰り返さない Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 形式 S の台本で、語り手の考えを言う文末（「〜と私は思う」「〜と私は考えている」「〜のではないだろうか」「〜のではないか」）を、回の中で同じ形のまま二度使わせない。

**Architecture:** プログラムの検査（`koten.script.s_checks`）に、前の章とこの章の前の文で使った「考えの文末の形」を数える検査を足す。書き手の指示文は新しい版（script_v11）にして、同じ決まりを一行足す。判定役は変えない。

**Tech Stack:** Python 3.13、pytest、ruff。

**Spec:** CLAUDE.md の「絶対に守ること」の提案の書き方（2026-12-09 オーナー「これは私の考えだが、〜〜が良いのではない？という文体の方が良いと思った」「一辺倒である」＝提案ごとに同じ形を繰り返さない）と、Mac の報告（2026-12-15 21:02、E20261215-02：「〜と私は思う」が ch4・ch5・ch6・ch8 に 5 回、ch6 に「〜と私は考えている」）。

## Global Constraints

- リリース済みの指示文（script_v10.md・judge_v8.md）は書き換えない。書き手の指示を変えるときは prompts/script_v11.md を作り、`src/koten/script/writer.py:114` と `config/settings.toml:73` の既定を script_v11 にする。
- 検査の文は既存と同じ形：頭に `CHECK`、終わりに `_q(s.raw)`。一般の日本語で、書き手が直し方を分かるようにする。
- 「」『』の中（会話・原文）の言い方は数えない（既存の `_outside_brackets` を使う）。
- 見出し（transition）と物語の一節（quote）の段落は見ない（既存の `_tails` と同じ）。
- 既存の繰り返しの検査（`_repeat_issues`：前の章と末尾 10 字が同じ）はそのまま残す。

## Review Focus

- 「〜と思う」のように「私は」の無い形も、「〜と私は思う」と同じ形として数える（どちらも「思う」）。
- 「〜と私は考える」「〜と私は考えている」は同じ形。
- 記号のすぐあとの文末（「{{answer:…}}と私は思う。」）も数える（最後の記号のあとの AI の言葉で見る）。
- 「どうだろうか」は「ではないだろうか」と別の形（書き手の手本に両方ある）。
- 書き手の手本の文（tests/test_s_writer.py がその章の検査に通す）が、新しい検査で止まらない。

---

### Task 1: 考えの文末の繰り返しの検査と script_v11

**Files:**
- Modify: `src/koten/script/s_checks.py`（`_repeat_issues` の隣に新しい検査。`s_chapter_issues` の `issues += _repeat_issues(...)` の次で呼ぶ）
- Create: `prompts/script_v11.md`（script_v10.md の写し。頭の版の説明に v11 を足し、提案の書き方の段落に一行足す）
- Modify: `src/koten/script/writer.py:114`、`config/settings.toml:73`（既定を script_v11。settings のコメントに v11 の一言）
- Modify: `docs/script_s.md`（指示文の名前を v11 に。検査の表があれば「考えの文末」の行を足す）、`docs/decisions.md`（末尾に「2026-12-15 Mac の報告（E20261215-02 の「と私は思う」5 回）で直したこと」）
- Test: `tests/test_s_checks.py`、`tests/test_s_writer.py`（既定の版名を見るテストがあれば合わせる）

**Interfaces:**
- Produces: `OPINION_ENDS: tuple[tuple[str, re.Pattern[str]], ...]`（形の名前と、AI の言葉の文末に当てる正規表現）と `_opinion_repeat_issues(chapter: dict[str, Any], previous: Sequence[dict[str, Any]], resolver: Resolver) -> list[str]`。

形（名前と、句読点を除いた最後の記号のあとの AI の言葉の末尾に当てる形）：

| 名前 | 当てる形 |
|---|---|
| と私は思う | `と(?:私は)?思う$` |
| と私は考えている | `と(?:私は)?考え(?:る|ている)$` |
| のではないだろうか | `の?ではないだろうか$` |
| のではないか | `の?ではないか$` |

検査の文（`{form}` は名前、`{where}` は「前の章（ch4）」か「この章の前の文」）：

`{CHECK}考えの言い方の繰り返し：「〜{form}」は{where}でも使った。語り手の考えを言う文末は、回の中で同じ形を繰り返さない（「〜と私は思う」「〜と私は考えている」「〜のではないだろうか」「〜のではないか」「私なら、〜」のうち、まだ使っていない言い方にする）{_q(s.raw)}`

- [ ] **Step 1: 失敗するテストを書く**（tests/test_s_checks.py。既存の `_repeat_issues` のテストの作り方に合わせる）
  - `test_opinion_end_repeat_across_chapters`：前の章の語りに「早めに切り上げても遅くないと私は思う。」、この章に「その記録は判決ではなく記録だと私は思う。」→ 問題が 1 つで、「と私は思う」「前の章（」を含む。
  - `test_opinion_end_repeat_same_chapter`：同じ章の中に「〜と私は思う。」が 2 文 → 2 文目だけに問題（「この章の前の文」を含む）。
  - `test_opinion_end_without_watashi_counts`：前の章「〜と思う。」、この章「〜と私は思う。」→ 問題 1 つ。
  - `test_opinion_end_kangaeru_family`：前の章「〜と私は考える。」、この章「〜と私は考えている。」→ 問題 1 つ。
  - `test_opinion_end_different_forms_pass`：章ごとに「〜と私は思う。」「〜のではないだろうか。」「〜のではないか。」「私なら、〜してみたい。」「〜のは、どうだろうか。」→ 問題なし。
  - `test_opinion_end_inside_quote_ignored`：前の章の「」の中に「と思う」、この章で「〜と私は思う。」→ 問題なし。
  - `test_opinion_end_after_mark`：前の章「{{answer:…}}と私は思う。」（答えの記号が使える章の材料で）、この章「〜と私は思う。」→ 問題 1 つ。
- [ ] **Step 2: テストを流して失敗を見る**：`uv run pytest tests/test_s_checks.py -k opinion_end -q` → FAIL
- [ ] **Step 3: `OPINION_ENDS` と `_opinion_repeat_issues` を書き、`s_chapter_issues` から呼ぶ**。文末は `_plain(_outside_brackets(PLACEHOLDER.split(s.raw)[-1]))` で取り、`END_TRIM` の句読点を除いてから当てる（既存の `_tail` と同じ取り方。ただし 10 字に切らない）。
- [ ] **Step 4: テストを流して通るのを見る**：`uv run pytest tests/test_s_checks.py -q` → PASS
- [ ] **Step 5: script_v11.md を作り、既定を変える**。script_v10.md を写し、頭のコメントに「v11：語り手の考えを言う文末（〜と私は思う・〜と私は考えている・〜のではないだろうか・〜のではないか）は、回の中で同じ形を二度使わない（前の章で使った形は検査が止める。Mac の報告 2026-12-15 21:02）。」を足す。提案の書き方の段落（「提案は、押しつけない形で言う。」で始まる行）の終わりに「語り手の考えを言う文末（〜と私は思う・〜と私は考えている・〜のではないだろうか・〜のではないか）は、提案でない文も含めて、回の中で同じ形を二度使わない（前の章で使った形は検査が止める）。」を足す。コメントの終わりの「script_v11.md を作り」は「script_v12.md を作り」にする。
- [ ] **Step 6: 全体を流す**：`uv run pytest -q` と `uv run ruff check .` → すべて PASS。書き手の手本のテスト（tests/test_s_writer.py）が止まったら、手本を直さずに報告する。
- [ ] **Step 7: docs を直して commit**

```bash
git add src/koten/script/s_checks.py prompts/script_v11.md src/koten/script/writer.py config/settings.toml docs/script_s.md docs/decisions.md tests/test_s_checks.py tests/test_s_writer.py
git commit -m "script: opinion endings (と私は思う etc.) are not repeated within an episode (script_v11)"
```
