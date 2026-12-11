# Task 3 report: docs

Tests: 2485 passed, 1 skipped; ruff clean. Changed lines (file:line, new-file numbering from diff hunks):

```
+++ b/CLAUDE.md
@@ -75,2 +75,2 @@
+++ b/docs/decisions.md
@@ -1441 +1441 @@
+++ b/docs/findings.md
@@ -13,2 +13,2 @@
@@ -44 +44 @@
@@ -90 +90 @@
+++ b/docs/sources_check.md
@@ -11,2 +11,3 @@
@@ -17 +18 @@
@@ -86 +87 @@
@@ -90 +91,6 @@
@@ -92,3 +98,10 @@
@@ -99 +112,2 @@
@@ -124 +138 @@
+++ b/docs/stat_series.md
@@ -60 +60 @@
@@ -210 +210 @@
@@ -357,2 +357,2 @@
@@ -385 +385 @@
@@ -402 +402 @@
```

Notes: CLAUDE.md lines 75-76 only (統計と研究の候補 clause; delegated line). 「絶対に守ること」 untouched. stat_series.md:385 now quotes the real message 「確かめ済みの系列なので、下書きでは書き換えなかった：…」 (cli.py:3264). Plan file untouched.

## Fix round 1

- docs/story.md:97: 「統計・系列・研究・短い言い方・先人は、任せない」 replaced with: stats, series and CC BY/CC0 research may be delegated (2026-12-11); not delegated: 民間の調査・有料の論文・CC BY でない研究・増え方のある行・短い言い方・先人.
- Ran `uv run pytest -q tests/test_story_ledger.py` and `uv run ruff check .`: see the commit message of the fix commit; ruff "All checks passed!".
