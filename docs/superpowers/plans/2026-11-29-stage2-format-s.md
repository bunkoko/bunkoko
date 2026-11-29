# 段2 形式 S の企画 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 悩みから統計の流れ（今の値と、昔と比べる2点の組）を選び、同じ場面を描いた物語1〜2つと対処法の枠を付けた形式 S の企画（plan_json 1.4）を `koten plan --format S --dry-run` で出し、その統計の記号を台本・承認・確かめのページ・説明欄・カードが同じ答えで扱えるようにする。

**Architecture:** 統計の記号（`<stat_id>`・`<series_id>@<年>`・`<series_id>@<年1>~<年2>`）は新しい src/koten/stats/keys.py が読む。答えは純粋な関数 `series_entry` が作り、SSD（Mac の企画・台本）も CSV（クラウドの確かめのページ）も同じ関数を通す。文は placeholders.py の format_stat・format_compare がコードで書く。企画は plan/storyline.py（コードだけ）が統計の流れと数の無い要約（brief）を作り、brief で物語を探して新しいプロンプトの選び役に1〜2つ選ばせ、研究の台帳の新しい列（use・approach）で対処法の枠を埋める。A〜D は今のまま（版 1.3）。

**Tech Stack:** Python 3.12・sqlite3・typer・pytest・Playwright（確かめのページとカード）。依存は足さない。

**Spec:** docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md（段2 は §6。§2・§3・§5.10・§6.1〜§6.11・§9・§10 が当たる。§6.10・§6.11 は 2026-11-29 にオーナーが承認）。段1 の決めと持ち越しは docs/superpowers/plans/2026-11-26-stage1-ledger.md（末尾の「段2 に持ち越すもの」と parked の行）。

**この計画に入れないもの：** §7（あらすじ・人物の状況・背景の事実。段3a）と §8（script_v6・judge_v5・である調・章ごとの書き方。段3b）。S の章を台本に書く所（writer の ROLE_NAMES・ROLE_GUIDE、判定役の見せ方、§8.3 の物語の章での統計の置き直し）も段3。段2 の受け入れは `plan --dry-run` と、保存した S の企画を EpisodeData が読めること（R2-26）。自動の企画で上位5件より先の悩みを探すこと、段1 の parked で「あとで見る」とした行（flush の get→set、抜き出しの括弧、年のセルの年度の字、ページが受けて取り込みが断る label の直し、M4 の秘密の経路のテスト）も入れない。

## Global Constraints

- 企画の版：A〜D は `PLAN_SCHEMA_VERSION = "1.3"` のまま、S は新しい `PLAN_SCHEMA_VERSION_S = "1.4"`。refresh_facts は版を書き換えない。1.3 を確かめる今のテスト（test_plan.py:91・test_facts.py:302・test_script_refs.py:184・:365）は変えない（R2-1）。
- 形式の文字は A・B・C・D・S だけ。ほかは PlanError（D に回さない。R2-2）。自動の企画の形式は settings の `[episode] default_format`（config/settings.toml は `"S"`）、鍵が無ければ今の A〜D の回し方（テストの settings には無い。R2-3）。
- 1 回は 720 秒（EPISODE_TOTAL_SEC）。stats_now＋stats_past の秒 ≥ story＋story_short の秒（§6.1）。
- 統計の数字の個数＝今の値の数＋昔と比べる組の数×2（組は 2 つの年の数字。設計 §2 の数え方）。既定は組 2・今の値 3（7 個）。最大（組 3・今の値 4）は片方が足りずに 7 個に届かないときだけ。最低は 5 個で、組 1 つ以上・今の値 2 つ以上（2026-11-29 オーナー：案C。統計の 2 章の 4 分半〜6 分半を、1 つ 1 分以内で話せる数）。足りなければ PlanError「統計が足りない」で CLI は次の悩みへ（R2-4）。
- 「6 年以内」＝最新の年 ≥ 企画の now の年 − 6。昔の点は最新の点の 5 年以上前（R2-5）。調査ごとの上限（組 1・今の値 2）は norm_survey の名前で、2 つの台帳をまたいで数える（R2-6）。
- 数は series.to_decimal か value_num で読み、文と画面は value の文字のまま（段1 の持ち越し・R6）。Decimal(value) にも float にも直接しない。
- LLM に数・年・増え方を書かせない。brief に値・期（年・年度）を入れない（R2-9）。比べる文はコードが書く（§6.3）。続く動き（増え続け・年々）は trend_ok の隣だけ（D-035）。
- 物語は 1 回 2 つまで（作品も人も別）。選び役の候補は 6、S の選び役のプロンプトは 3,500 字まで、[llm.retrieve] num_ctx は 4096 のまま（R2-10）。プロンプトは新しいファイル（prompts/story_query_v1.md・story_select_v1.md）で、今のものは書き換えない（§3・R2-25）。
- 検索と企画で HDD を読まない（SSD だけ）。外へのアクセスは net.py。権利判定（license.py）・G1 の「統計の隣だけ」・除外カテゴリを緩めない。
- 臨床の言葉：患者・診断・うつ病・治療・服薬・薬物療法・臨床・patient・clinical・diagnos・depress・therapy と blocked_keywords.yaml。treatment・健康は入れない（R2-19）。
- e-Stat の API のクレジットは estat.ESTAT_API_CREDIT「このサービスは、政府統計総合窓口(e-Stat)のAPI機能を使用していますが、サービスの内容は国によって保証されたものではありません。」。グラフは「「調査名」（作成機関）を加工して作成」。説明欄は 5,000 字まで・調査の数値を書かない（D-036）。
- カードのテンプレートに http・`<script`・`url(` を入れない。差し込みは fill()（全部エスケープ）だけ。
- config/stats.csv・load_stats・stats 表・53 行は変えない（段1）。stat_series.csv は手で書かない（sources merge・stats hold・stats fetch）。台帳にある series_id の選び方は変えない（R21）。KOTEN_ESTAT_APPID の値はどこにも出さない。
- オーナーが確かめた 2 行の checked_sha（lfs_long_hours 5102a8a17e53eefc・anzen_strong_stress a50408e2d06dca8f）を外さない。新しい欄は、あるときだけ check_sha に入れる（R2-22）。
- 文書・メッセージ・コメントは日本語。報告は「やったこと」「わかったこと／問題」「次にやること」。今のテストは 1674 件（段1 の最後：1673 passed, 1 skipped）。どの task の後も失敗 0・減らない。

## Review Focus

1. 企画のあとで `stats fetch --refresh` → `db init` があり、S の回の数が変わった・区切りが増えた → 数だけなら「企画のあとで統計の文が変わった（今の文を使う）」の注意（承認は止めない）、比べられなくなった記号は止める（Task 2 の test_a_changed_number_warns_and_a_new_break_blocks）。
2. 台本を書く LLM が記号を崩す（`〜`・`～`・空白・章に渡していない記号）→ 近い別の数にならず、EpisodeData と G1 が止める（Task 2 の test_loose_keys_never_resolve）。
3. 既定が S の自動の企画で、上位5件の悩みのテーマに系列が無い → 悩みごとに「統計が足りない」と出して次へ進み、全部だめなら選び方の案内つきで止まる（Task 7 の test_cli_auto_s_moves_on_when_stats_are_short）。
4. 年度の系列（社会・人口統計体系の 1986年度・2021年度）→ 説明欄の行とカードの出典でも「年度」のまま（Task 9 の test_kit_lists_each_series_once_with_the_years_read）。
5. 取り直しで数だけが変わり、選ぶ系列は同じ → brief が同じで、物語の検索の控え（query_cache の `story:<brief の sha>`）をそのまま使う（Task 5 の test_brief_is_the_same_when_only_numbers_change）。

## 決め（コントローラーの判断。tasks はこの番号で引く。Task 12 で decisions.md に写す）

- R2-1 版：A〜D は 1.3、S は 1.4（別の定数）。refresh_facts は各企画の版を残す。R2-2 経路：S は `_plan_s`、ほかの文字は PlanError。R2-3 既定の形式：上のとおり。`--format` が無く `--theme` か `--work` があるときは、今の A〜D の回し方（allowed_formats）。S のときは同じ形式の決まり（allowed_formats）を使わない（§6.9）。`--format A〜D` は今どおり。
- R2-4 数え方・R2-5 6 年：上のとおり。R2-6 調査の名前：NFKC → 終わりの `（…）`・`(…)` を外す → 空白を除く。stats.csv の行は、選んだ系列の記号と同じ調査・同じ年なら飛ばす（anzen_r7_amount と anzen_stress_workload@2025 のような同じ数）。
- R2-7 最近：直近 5 回の plan_json（1.4 の stats と chapters[].stat_ids）を parse_key で読み、その系列は後ろに回す（外さない。新しい表は作らない）。R2-8 分母：storyline は割合の分母を単独で選ばない。§6.10 の前は settings `[storyline] skip_series`（config は `["lfs_at_work_employees"]`）、§6.10 のあとは割合の系列の分母も外す。
- R2-9 brief：値・期・年／年度の字なし。label は最後の「のうち、」より後ろ・80 字まで。brief は 600 字まで。R2-10 選び役：候補 6、1 行は一節 120 字・要旨 60 字・前 120 字・後 60 字（SSD の context_text から。canon は無し）。
- R2-11 研究：統計の 2 章で association 1 件まで（合わせて）。coping は §6.6 の順で考え方・習慣の枠。story・story_short・summary・opening・ending は無し。A〜D の take_findings は今のまま。run.py の S の許す章は coping と統計の 2 章。coping の ID も chapters[].finding_ids に入れる。 R2-12 trend：point の記号は持たない。compare は trend_ok で、2 つの年が trend_from〜trend_to の中のときだけ。R2-13 stale：storyline は外す。resolve_key は断らず注を足す。
- R2-14 比べる文：`{label}は、{期1}の{値1}{単位}から、{期2}には{値2}{単位}に{動き}（{調査名}）`。変わらなかったときは `{label}は、{期1}の{値1}{単位}から、{期2}も{値2}{単位}で、変わらなかった（{調査名}）`（2 つの年と数は並べたまま。Q1 の a。Claude の判断として D-041 でオーナーに見せる）。動き：単位に % かポイント、または label（終わりの （…） を外す）が「割合」「率」で終わる → 上がった・下がった、ほかは 増えた・減った、Decimal で同じなら 変わらなかった。単位が「指数」で始まれば値に単位を付けず、基準の括弧を閉じ括弧の頭へ（「…2018年の96.6から、2025年には106.8に増えた（2020年平均＝100。毎月勤労統計調査）」）。year_notes（§6.11）は閉じ括弧の中に「。1995年は兵庫県を除く」。
- R2-15 期：format_stat・カードの stat_source・説明欄は系列の period_label。stats.csv の行は「年」のまま。R2-16 承認と todo：unchecked_sources は owner_ok でない系列の ID を返し、sources todo は todo の "series" に書く（割合は割合と分子・分母）。承認は確かめるまで止まる。
- R2-17 段3a の欄：synopsis_ids・scene_ids は []。あらすじの表が無いうちは安全の除外は何もしない。R2-18 研究のデータ：FN-anger-reappraisal-2019 → intervention・mindset、FN-detachment-offhours-2017 → association・routine、ほか → association・空。text_sha は今のまま。R2-19 臨床の除外：上の言葉を population_ja・title・claim_ja に当て、当たる行は対処法に使わず intervention にもできない。
- R2-20 段1 の持ち越しは 1 つの task（Task 8）。R2-21 説明欄とグラフ（§5.10）は Task 9。R2-22 §6.10・§6.11 はそれぞれ最後のほうの task（2026-11-29 にオーナーが承認）。前の task は頼らない。R2-23 受け入れは Mac。CI は合成のデータ、実の台帳のゆるい test は 1 つ（sha を守る確かめは別）。R2-24 テストのデータ：系列は tests/test_stat_series_db.py の作り方、FakePlanLLM は S を覚えるが A〜D の出力は変えない、近さは Planner.encoder と cfg.query_prefix（テストは HashEncoder）で同点を分けるだけ。R2-25 transform_query と llm_select はキーワード引数で広げる。R2-26 §7・§8 は段3。

---

### Task 1: 統計の記号と比べる文（stats/keys.py・format_compare）

**Files:**
- Create: `src/koten/stats/keys.py`、`tests/test_stat_keys.py`
- Modify: `src/koten/script/placeholders.py:53-59`（format_stat。下に format_compare・move_word・index_base）
- Modify: `docs/decisions.md`（要確認の一覧に D-041「比べる文の動きの言葉」：Q1 の a と R2-14。変わらなかったときの文「{label}は、{期1}の{値1}{単位}から、{期2}も{値2}{単位}で、変わらなかった（{調査名}）」は Claude の判断としてオーナーに見せる）

**Interfaces:**
- Consumes: series.py の `Series`・`Point`・`comparable`（:1075）・`segments`（:1036）・`value_num`（:719）・`to_decimal`（:709）・`period_label`（:726）・`norm_unit`（:83）・`survey_cycle`（:1128）、db.py の `HUMAN_CHECKER`・`AI_CHECKER`、`koten.facts.store.text_sha`。
- Produces（keys.py）:
  - `class KeyFormatError(ValueError)`、`@dataclass(frozen=True) class StatKey: text: str; kind: str; ident: str; year1: str = ""; year2: str = ""`（kind は "stat"・"point"・"compare"）
  - `parse_key(text: str) -> StatKey`：前後の空白を取る。`@` が無ければ stat（stats.csv の行）。`@` があれば `[a-z0-9][a-z0-9_]*@[0-9]{4}(?:~[0-9]{4})?` に全部が当たるときだけ point・compare、ほかは KeyFormatError「記号の形が違う（<series_id>@<年> か <series_id>@<年1>~<年2>）」。
  - `series_from_ssd(row: Mapping[str, Any]) -> Series`（SSD の stat_series の行。themes は JSON の配列なので parse_series に渡さない）
  - `series_entry(key: StatKey, s: Series, points: list[Point], *, owner_ok: bool, trend_ok: bool, stale: bool) -> tuple[dict[str, Any] | None, str]`：(答え, 問題の文。無ければ "")。
  - `resolve_key(conn: sqlite3.Connection, key: str) -> tuple[dict[str, Any] | None, str]`：stat は `dict(SELECT * FROM stats …)` そのまま。系列は stat_series と stat_points の行（value の文字。value_num の列は使わない）、owner_ok・trend_ok・stale は SSD の列。例外を出さない：形の違う記号は `(None, str(KeyFormatError))`＝「記号の形が違う（<series_id>@<年> か <series_id>@<年1>~<年2>）」。parse_key は今どおり KeyFormatError を出す（recent_stat_sources は飛ばす）。
  - `key_sha(d: dict[str, Any]) -> str` = `text_sha(format_stat(d))`
  - 答え（point）：`{"stat_id": 記号, "kind": "point", "series_ids": [sid], "unchecked": owner_ok でなければ [sid], "label", "value", "unit", "survey", "publisher", "year", "period_kind", "period_label", "url", "source_kind", "uses_api": source_kind == "estat_api", "trend": "", "trend_note": "", "status": "", "checked_by": owner_ok なら HUMAN_CHECKER でなければ AI_CHECKER, "checked_at", "notes": []}`。compare はさらに `"year1", "year2", "value1", "value2", "period_label1", "period_label2", "move", "points": [{"period", "label", "value"}]`（2 つの年と同じ区切りの点を年の順。印の年は value ""）と `"cycle": survey_cycle(その点)`。year・value・period_label は後の年のもの。
  - 問題の文：「統計の系列に無い（stat_series.csv から消えた）」・「保留になった（台本では使わない）」・点と数と区切りは comparable の文のまま・「前の年を先に書く（{年1}~{年2}）」・stats.csv の行は今の data.py の「統計の表に無い（stats.csv から消えた）」「{status}になった（台本では使わない）」。stale は断らず notes に「元の資料に新しい年がある（{latest_known}。uv run koten stats fetch --refresh）」（R2-13）。trend は R2-12。
- Produces（placeholders.py）: `format_stat(s) -> str`（kind の無い行は今の文。point は `{label}は{値}（{survey}、{period_label}）`、compare は format_compare）、`format_compare(s) -> str`（R2-14。変わらなかったときは「{label}は、{期1}の{値1}{単位}から、{期2}も{値2}{単位}で、変わらなかった（{調査名}）」）、`move_word(label: str, unit: str, value1: str, value2: str) -> str`、`index_base(unit: str) -> str | None`（「指数（2020年平均＝100）」→「2020年平均＝100」。指数で始まらなければ None）。

- [ ] **Step 1: Write the failing tests**（fixture `kdb(settings_file, tmp_path)`：settings の ssd_root に connect し、tmp の config（themes.yaml に 仕事の量・時間・忙しさ、空の blocked_keywords.yaml、stats.csv に old_stat 1 行）に estat_file の系列（tests/test_sources.py の FILE_SELECTOR の形）を書いて load_stats・load_series。`SimpleNamespace(conn, ssd, config)`。`rewrite(kdb, *, value=…, held=…, latest_known=…, breaks=…)` で書き直して読み直す。系列：work_rate（就業している人の割合・`％`・労働力調査・breaks 2019「調べ方が変わった」・latest_known 2024・2014 "9.8"・2016 "10.1"・2019 "11.0"・2020 "11"・2021 印 "…"・2024 "12.5"）、hours_fy（年度・1日に仕事をした時間の平均・分・社会・人口統計体系・1986 "444"・2021 "387"）、idx（所定外労働時間の指数・`指数（2020年平均＝100）`・毎月勤労統計調査・2018 "96.6"・2025 "106.8"）、people（週60時間以上働いた人の数（年平均）・万人・労働力調査・2018 "1,398"・2025 "253"）、trend_rate（オーナーの行。checked_sha は check_sha。trend 増加 2016〜2018・2015 "1"〜2018 "4"））

```python
def test_parse_key_forms():
    assert parse_key(" old_stat ") == StatKey("old_stat", "stat", "old_stat")
    assert parse_key("work_rate@2019~2024") == StatKey("work_rate@2019~2024", "compare", "work_rate", "2019", "2024")
    for bad in ("work_rate@24", "work_rate@2019〜2024", "work_rate@2019～2024", "work_rate@2019 ~2024", "Work_rate@2019", "work_rate@2019~2024~2025"):
        with pytest.raises(KeyFormatError):
            parse_key(bad)
def test_sentences(kdb):
    say = lambda k: format_stat(resolve_key(kdb.conn, k)[0])
    d, why = resolve_key(kdb.conn, "work_rate@2024")
    assert why == "" and (d["value"], d["period_label"], d["unchecked"], d["checked_by"], d["trend"]) == ("12.5", "2024年", ["work_rate"], AI_CHECKER, "")
    assert say("work_rate@2024") == "就業している人の割合は12.5％（労働力調査、2024年）"
    assert say("work_rate@2019~2024") == "就業している人の割合は、2019年の11.0％から、2024年には12.5％に上がった（労働力調査）"
    assert [p["period"] for p in resolve_key(kdb.conn, "work_rate@2019~2024")[0]["points"]] == ["2019", "2020", "2021", "2024"]
    assert resolve_key(kdb.conn, "work_rate@2019~2020")[0]["move"] == "変わらなかった"  # 11.0 と 11
    assert say("work_rate@2019~2020") == "就業している人の割合は、2019年の11.0％から、2020年も11％で、変わらなかった（労働力調査）"
    assert say("hours_fy@1986~2021") == "1日に仕事をした時間の平均は、1986年度の444分から、2021年度には387分に減った（社会・人口統計体系）"
    assert say("idx@2018~2025") == "所定外労働時間の指数は、2018年の96.6から、2025年には106.8に増えた（2020年平均＝100。毎月勤労統計調査）"
    assert say("idx@2025") == "所定外労働時間の指数は106.8（2020年平均＝100。毎月勤労統計調査、2025年）"
    assert "2018年の1,398万人から、2025年には253万人に減った" in say("people@2018~2025")
def test_refusals(kdb):
    for key, why in {"work_rate@2016~2024": "調べ方が変わっている", "work_rate@2021": "2021 は数が無い（…）",
                     "work_rate@2023": "2023 の点が無い", "work_rate@2024~2019": "前の年を先に書く", "work_rate@2024~2024": "前の年を先に書く",
                     "nope@2024": "統計の系列に無い（stat_series.csv から消えた）", "gone": "統計の表に無い（stats.csv から消えた）"}.items():
        d, got = resolve_key(kdb.conn, key)
        assert d is None and got.startswith(why), (key, got)
    assert resolve_key(kdb.conn, "old_stat") == (dict(kdb.conn.execute("SELECT * FROM stats WHERE stat_id = 'old_stat'").fetchone()), "")
    assert resolve_key(kdb.conn, "work_rate@2019 ~2024") == (None, "記号の形が違う（<series_id>@<年> か <series_id>@<年1>~<年2>）")
    rewrite(kdb, held="work_rate")
    assert resolve_key(kdb.conn, "work_rate@2024") == (None, "保留になった（台本では使わない）")
def test_sha_follows_the_numbers_and_stale_is_a_note(kdb):
    a = key_sha(resolve_key(kdb.conn, "work_rate@2019~2024")[0])
    rewrite(kdb, value={("work_rate", "2024"): "12.6"}, latest_known={"work_rate": "2025"})
    d, why = resolve_key(kdb.conn, "work_rate@2019~2024")
    assert why == "" and key_sha(d) != a and d["notes"] == ["元の資料に新しい年がある（2025。uv run koten stats fetch --refresh）"]
```
  ほかに：test_move_words（`move_word("…の割合（年平均）", "人", "1", "2") == "上がった"`・`("取得率", "件", "2", "1") → "下がった"`・`("差", "ポイント", "1", "2") → "上がった"`・`("人の数（年平均）", "万人", "2", "1") → "減った"`）、test_trend_only_inside_the_checked_range（trend_rate の @2016~2018・@2015~2018・@2018 の trend が "増加"・""・""）。

- [ ] **Step 2:** Run `uv run pytest tests/test_stat_keys.py -v` → FAIL（`koten.stats.keys` が無い）。
- [ ] **Step 3: Implement** keys.py と placeholders.py（Interfaces のとおり）。point は `comparable(s, points, y, y)` で点と数を見る。compare は年の順を先に見てから `comparable(s, points, y1, y2)`（同じ年・逆の年でも True を返すため）。move_word は to_decimal で比べ、単位は norm_unit、label の終わりの `（…）`・`(…)` を何度でも外してから「割合」「率」を見る。point の文の指数も R2-14 と同じ形にする（Claude の判断）。kind の無い行の format_stat は1字も変えない（test_resolver・page.html の statLine と同じ文）。
- [ ] **Step 4:** Run `uv run pytest tests/test_stat_keys.py tests/test_script.py::test_resolver tests/test_speech_resolve.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：統計の記号（系列の1点・比べる2点）を読み、比べる文をコードで書く"`

### Task 2: 台本の側で記号を読む（data.py・used_ids・G1）

**Files:**
- Modify: `src/koten/script/data.py:77`（stat_notes）・`:89-105`（統計の読み込み）、`src/koten/stats/keys.py`（stat_numbers）、`src/koten/media/prepare.py:145-163`（used_ids）
- Modify: `src/koten/script/gates.py:865-874`（offered_stats）・`:889-891`（stat_values）・`:896-903`（章タイトル）・`:904-985`（段落の統計の記号）、`src/koten/script/run.py:184-205`（attempt_chapter が企画の章の stat_ids を渡す）
- Modify: `src/koten/media/produce.py:544-557`（stat_notes を注意に）、`src/koten/cli.py:1762-1770`（script --show）
- Test: `tests/test_script_series.py`（新）

**Interfaces:**
- Consumes: Task 1 の `resolve_key`・`key_sha`・`format_stat`、fixture `kdb`・`rewrite`。
- Produces:
  - `EpisodeData.stat_notes: list[str] = field(default_factory=list)`（stat_issues の次。止めない注意）、`keys.stat_numbers(d: dict[str, Any]) -> list[str]`（value・value1・value2 の `str()` のうち数字を含むものと、その `,` を除いた形。重ねない）
  - EpisodeData.load：章の stat_ids を resolve_key で読む。問題は stat_issues に「{記号}：{問題}」（形の違う記号も。resolve_key の問題の文のまま）。plan の `stats` の sha が key_sha と違えば「{記号}：企画のあとで統計の文が変わった（今の文を使う）」（produce.py:552 の「変わった（今の」で注意になる）。notes は stat_notes に「{記号}：{注}」。stats の無い企画（A〜D）は sha を見ない。
  - used_ids の stats：kind=stat の段落の visual.ref に加えて、どの段落の text と章の title の `{{stat:…}}` も（出てきた順・重ねない。返す 5 つの鍵は今のまま）。
  - `gates.g1_chapter(…, *, offered_stats: set[str] | None = None)`（今の引数の後に足すキーワード）：None なら `data.plan["chapters"]` から `chapter["chapter_id"]` の章を探してその stat_ids（企画と台本の章の ID は同じ `ch<i>`）、見つからなければ set()。stat_values は全部の答えの stat_numbers。章タイトルとつなぎ（transition）の `{{stat:…}}` は「{id}：章タイトル・つなぎの文に統計の記号を使わない（数が目次と説明欄に出る）」。語りの `{{stat:K}}` で K が offered_stats に無ければ「{seg_id}：この章に渡していない統計 {K} を語りで使っている」。
  - run.py の attempt_chapter：`offered_stats=set(chapter.get("stat_ids") or [])` を渡す（chapter は企画の章。run.py:184 の fact_ids と同じ）。
  - blockers_for は stat_notes を「統計の注意：{x}」として warnings に。script --show は「※統計 {x}」を黄色で。
  - test の helper：`episode(kdb, chapters, *, stats=None, fmt="A") -> str`（W0007 を worries に入れ（tests/m4_corpus.py:241 と同じに text_raw と text_general は同じ文・status 'active'。2 回目からは入れない（INSERT OR IGNORE）。status の既定は 'new' で、active でない悩みは g5_safety（gates.py:1053）が止め、run_script は章を書く前に error で返る（run.py:147-157）。text_general が空だと g1_chapter が TypeError（gates.py:820・:887））、plan_json（format は fmt・format_name「テスト」・theme []・selection []・worries [{"worry_id": "W0007", "text": "仕事の量が多すぎて業務が終わらない"}]・chapters・stats）の回を episodes に入れる（列の format は fmt・worry_ids ["W0007"]・state planned。episode_id は呼ぶたびに別）。format_name・theme・worries の text は run_script が直に引く（writer.py:309・:315・:514）、state は run.py:134 が見る。chapter_id の無い企画の章には f"ch{i}"）、`chapter(*segments, chapter_id="ch0", title="")`（台本の章の形。stat_ids の鍵は持たない。schema.json が余計な鍵を許さない）・`stat(text)`・`narr(text)`。

- [ ] **Step 1: Write the failing tests**

```python
def test_a_changed_number_warns_and_a_new_break_blocks(kdb):  # Review Focus 1
    key = "work_rate@2019~2024"
    eid = episode(kdb, [{"stat_ids": [key, "old_stat"]}], stats={key: key_sha(resolve_key(kdb.conn, key)[0])})
    assert set(EpisodeData.load(kdb.conn, kdb.ssd, eid).stats) == {key, "old_stat"}
    rewrite(kdb, value={("work_rate", "2024"): "12.6"})
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    assert key in data.stats and data.stat_issues == [f"{key}：企画のあとで統計の文が変わった（今の文を使う）"]
    rewrite(kdb, breaks={"work_rate": ["2019", "2020"]})
    data = EpisodeData.load(kdb.conn, kdb.ssd, eid)
    assert key not in data.stats and data.stat_issues[0].startswith(f"{key}：調べ方が変わっている")
def test_loose_keys_never_resolve(kdb):  # Review Focus 2
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": ["work_rate@2019 ~2024"]}]))
    assert data.stats == {} and "記号の形が違う" in data.stat_issues[0]
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": ["work_rate@2019~2024"]}]))
    # 台本の章 ch0 は stat_ids を持たない。渡した記号は保存した企画の ch0 から読む
    issues = gates.g1_chapter(chapter(stat("{{stat:work_rate@2019〜2024}}"), narr("{{stat:work_rate@2019~2020}}を見る")), data, [])
    assert any("この回の統計にない" in x for x in issues) and any("この章に渡していない統計 work_rate@2019~2020" in x for x in issues)
def test_g1_checks_every_number_and_titles(kdb):
    data = EpisodeData.load(kdb.conn, kdb.ssd, episode(kdb, [{"stat_ids": ["people@2018~2025"]}]))
    issues = gates.g1_chapter(chapter(narr("1398万人もいた"), narr("今は253万人"), title="{{stat:people@2018~2025}}"), data, [])
    assert any("統計の数字「1398」" in x for x in issues) and any("統計の数字「253」" in x for x in issues)
    assert any("章タイトル・つなぎの文に統計の記号を使わない" in x for x in issues)
def test_run_passes_the_plan_chapters_stats(kdb, monkeypatch):
    # 形式 A の回。企画の章（FakeScriptLLM が書ける形）の stat_ids は ["old_stat"]
    eid = episode(kdb, [{"role": "opening", "target_sec": 60, "candidate_ids": [], "stat_ids": ["old_stat"]}], fmt="A")
    seen, real = {}, gates.g1_chapter
    def spy(ch, *a, offered_stats=None, **kw):
        seen[ch["chapter_id"]] = offered_stats
        return real(ch, *a, offered_stats=offered_stats, **kw)
    monkeypatch.setattr(gates, "g1_chapter", spy)
    cfg = ScriptConfig()  # tests/test_script.py の run と同じ偽の台本作家と判定役
    run_script(kdb.conn, kdb.ssd, eid, ScriptWriter(FakeScriptLLM(), PROMPTS, cfg), gates.FaithfulnessJudge(FakeJudge(), PROMPTS), CATEGORIES, cfg)
    assert seen["ch0"] == {"old_stat"}
```
  ほかに：test_used_ids_counts_keys_in_narration（語りの段落「そこで{{stat:work_rate@2024}}を見る」だけの台本 → `used_ids(script)["stats"] == ["work_rate@2024"]`）、test_a_stale_series_is_a_note_not_a_blocker（latest_known 2025 → stat_issues は []、stat_notes は ["work_rate@2024：元の資料に新しい年がある（2025。uv run koten stats fetch --refresh）"]）、test_resolver_speaks_a_compare_key_like_the_screen（`r.speak(t) == r.resolve(t) == format_stat(data.stats[key])`）。

- [ ] **Step 2:** Run `uv run pytest tests/test_script_series.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。stats.csv の記号の答えと問題の文は今と同じ（test_stat_held_after_planning_is_not_used がそのまま通る）。
- [ ] **Step 4:** Run `uv run pytest tests/test_script_series.py tests/test_evidence_gate.py tests/test_script.py tests/test_produce.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：台本で統計の記号を同じ答えで読む（企画の sha・語りの記号・G1 の数）"`

### Task 3: 承認の止めと、回の確かめのページの系列と読む文

**Files:**
- Modify: `src/koten/media/produce.py:594-609`（unchecked_sources）、`src/koten/cli.py:2588-2634`（sources todo）
- Modify: `src/koten/sources/check.py:381-389`（series_line）・`:637-692`（_series_item）・`:1438-1453`（todo_drafts の series）、`src/koten/sources/page.html:338-340`（seriesLine）・`:359-366`（cardSeries）
- Modify: `docs/sources_check.md`（回のページの系列のカード）、`docs/stat_series.md:149-166`（回で使ったとき）
- Test: `tests/test_sources.py`、`tests/test_sources_page.py`

**Interfaces:**
- Consumes: Task 1 の `parse_key`・`series_entry`・`format_stat`、Task 2 の EpisodeData.stats、series.py の `check_sha`・`owner_ok`・`verify_trend`・`is_stale`。
- Produces:
  - `produce.unchecked_parts(ep: Episode) -> dict[str, Any]`：`{"stats": [stats.csv の記号], "series": [系列の ID], "keys": {系列の ID: [その系列の記号]}, "findings": [研究の ID]}`（出てきた順）。series は答えの `unchecked`（R2-16）。`unchecked_sources(ep)` は stats＋series＋findings（今の test の ["s_ai", "FN-ai"] のまま）。
  - todo の JSON：`{"episode_id", "made", "stats", "series", "keys", "findings"}`。3 つの並びが全部空のときだけ「この回で使った統計・研究は、どれも人が確かめ済みです」。書いた知らせは「確かめが要る統計 {n}・系列 {m}・研究 {k} 件」。
  - todo_drafts：series の項目に `"keys": todo.get("keys", {}).get(id, [])`。_series_item：`"lines"`（keys ごとの文。owner_ok は check_sha と owner_ok、trend_ok は owner_ok かつ verify_trend、stale は is_stale で series_entry に渡して format_stat。読めない記号は「（{記号}：{問題}）」）と `"tails"`（文から「{label}は」を除いた残り）と `"moves"`（lines ごとに1つ。比べる文は `{"word": 動きの言葉, "dir": "up"|"down"|"same", "ratio_unit": bool}`（ratio_unit は単位が norm_unit で % かポイント）、今の値の文と読めない記号は `{}`）。keys が無ければ 3 つとも []。series_line も series_entry と format_stat で作る（今の文と同じ）。series_key は変えない（押した結果がそのまま使える）。
  - page.html cardSeries：lines があれば見出し「この回で読む文（今の値の文と比べる文）」で全部を出し、label を直すと全部を組み直す。比べる文は新しい label で動きの言葉を決め直し、tail の古い言葉を置き換える（label の終わりの （…）・(…) を何度でも外し、ratio_unit か label が「割合」「率」で終われば 上がった／下がった、ほかは 増えた／減った、same は 変わらなかった）。今の値の文は label だけを替える。無ければ今の1文。

- [ ] **Step 1: Write the failing tests**

```python
def test_unchecked_sources_lists_the_series_behind_unchecked_keys():
    # 段落：stat s_ai・stat p@2025・語り {{stat:q@2018~2025}}・研究 FN-ai（ai_checked）。stats は
    # {"s_ai": {"checked_by": AI_CHECKER}, "p@2025": {"kind": "point", "unchecked": ["p"]}, "q@2018~2025": {"kind": "compare", "unchecked": []}}
    assert unchecked_sources(ep) == ["s_ai", "p", "FN-ai"]
    assert unchecked_parts(ep) == {"stats": ["s_ai"], "series": ["p"], "keys": {"p": ["p@2025"]}, "findings": ["FN-ai"]}
def test_todo_card_shows_the_sentences_read_in_the_episode(sconf):
    todo = {"episode_id": "E1", "series": ["work_rate"], "keys": {"work_rate": ["work_rate@2019~2021", "work_rate@2021"]}}
    it = page_items(todo_drafts(_sdrafts(), todo, sconf))[0]
    assert it["lines"] == ["就業している人の割合は、2019年の10％から、2021年には12％に上がった（労働力調査）", "就業している人の割合は12％（労働力調査、2021年）"]
    assert it["tails"][0] == "、2019年の10％から、2021年には12％に上がった（労働力調査）"
def test_a_label_fix_recomputes_the_movement_word(browser, conf, tmp_path):  # tests/test_sources_page.py
    # unit「人」（ratio_unit でない）の work_rate の todo（@2019~2021・@2021）のページで、「言い方を直す」の label を
    # 「就業している人の割合」→「就業している人の数」。before・after はカードの文
    assert "に上がった（" in before and "に増えた（" in after and "上がった" not in after
```
  ほかに：test_sources_todo_writes_series_and_the_keys_read（台本の stat の段落が {{stat:work_rate@2019~2024}} の回を kdb の SSD に入れ、CLI に --out → todo の stats・series・keys・findings が `[]`・`["work_rate"]`・`{"work_rate": ["work_rate@2019~2024"]}`・`[]`、出力に「系列 1」）。tests/test_sources_page.py：その todo のページのカードに 2 つの文が出て、「言い方を直す」で label を変えると 2 つとも変わる。

- [ ] **Step 2:** Run `uv run pytest tests/test_sources.py tests/test_sources_page.py -v -k "unchecked or todo or movement_word"` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。
- [ ] **Step 4:** Run `uv run pytest tests/test_sources.py tests/test_sources_page.py tests/test_produce.py -v` → PASS（test_series_line_is_the_newest_numeric_point・test_todo_series_comes_from_the_ledger もそのまま）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：承認の止めと回の確かめに系列を入れ、カードに回で読む文を出す"`

### Task 4: 研究の台帳に use・approach を足す（§6.6 の台帳の側）

**Files:**
- Modify: `src/koten/findings.py:30-59`（COLUMNS）・`:60-107`（定数）・`:86`（finding_roles）・`:122-151`（Finding）・`:276-282`（原因の言い方）・`:324-335`（決まりの言葉）、`:453-465` の近く（findings_for の隣）に coping_slots・stats_association・allowed_findings を足す
- Modify: `config/findings.csv`（見出しと 22 行）、`docs/research/2026-11-21-source-drafts.json`（findings の 22 件）
- Modify: `src/koten/sources/check.py:3-23`・`:100-110`（LEAD_FINDING）・`:129-134`（finding_key）・`:728-786`・`:917-945`（_finding_row）・`:1324-1328`・`:1355-1365`（試しの読み込みに blocked_keywords.yaml）
- Modify: `src/koten/sources/page.html:400-430`（cardFinding）・`:454-494`（cardPaid・blocker）、`src/koten/script/run.py:24`・`:190`
- Modify: `docs/findings.md:7`・`:19-42`・`:47`・`:67`（と対処法の枠の節。「この変更の前に作ったページは作り直す（押した結果は鍵が合わない）」）、`docs/SPEC.md:257`、`docs/decisions.md`（D-042「研究が無い回の対処法と関係の研究の使い方」：Q2 の b・R2-18・R2-19。「text_sha は変えない」も）
- Test: `tests/test_findings.py`（GOOD:27-56 に `"use": "association", "approach": ""`。:117-119 の実験の行は intervention・mindset に直す）、`tests/test_sources.py`（FINDING:44-74 に同じ）

**Interfaces:**
- Produces（findings.py）:
  - COLUMNS の design のすぐ後に `"use"`・`"approach"`（Finding にも。SSD の表は SCHEMA が COLUMNS から作る）。`USES = ("association", "intervention")`、`USE_JA = {"association": "関係を調べた研究", "intervention": "試して確かめた研究"}`、`APPROACHES = ("", "mindset", "routine")`、`APPROACH_JA = {"mindset": "考え方（マインドセット）", "routine": "習慣・仕組み（ルーティン）"}`、`INTERVENTION_DESIGNS = CAUSAL_DESIGNS`
  - `CLINICAL_WORDS = ("患者", "診断", "うつ病", "治療", "服薬", "薬物療法", "臨床", "patient", "clinical", "diagnos", "depress", "therapy")`、`clinical_hit(row: Mapping[str, Any], blocked: dict[str, list[str]]) -> str | None`（population_ja・title・claim_ja を CLINICAL_WORDS（英字は小文字で比べる）と keyword_block で見る）
  - `S_FINDING_ROLES = {"stats_now", "stats_past", "coping"}`、`finding_roles(fmt: str) -> set[str]`（S なら S_FINDING_ROLES、ほかは FINDING_ROLES）、`allowed_findings(role: str, fmt: str, used: set[str], offered: set[str]) -> set[str]`（role が finding_roles(fmt) にあれば used ∪ offered、無ければ set()。run.py:190 が `data.plan["format"]` で呼ぶ。R2-11）
  - `coping_slots(conn, themes: list[str], *, blocked) -> dict[str, str | None]`：`{"mindset": …, "routine": …}`。枠ごとに、usable=1・テーマが重なる・approach がその枠・clinical_hit が無い行のうち ① intervention ② association の順、各段の中はテーマの順位（themes の何番目に当たるか）→ status verified が先 → finding_id。無ければ None（語り手の提案）。use の列の無い古い表なら両方 None。
  - `stats_association(conn, themes: list[str], *, blocked, exclude: set[str]) -> str | None`：use=association・テーマが重なる・clinical_hit が無い・exclude に無い行の、同じ並びの1つ目。use の列の無い古い表なら None（当て推量で使わない）。
- read_findings の決まり：use は USES のどれか（空も問題）、approach は APPROACHES、use=intervention は design が INTERVENTION_DESIGNS、「原因」などの言い方は use=intervention のときだけ（今の design の決まりを置き換える）、use=intervention か approach が空でない行は clinical_hit が無いこと（blocked は config_dir の blocked_keywords.yaml。無ければ臨床の言葉だけ）。
- check.py：finding_key に use・approach（分け直したら押し直し）。研究の項目（page_items・確かめの項目）に `"use": USE_JA.get(d.get("use", ""), "")`・`"approach": APPROACH_JA.get(d.get("approach", ""), "")`（use の無い下書き・古い表でも KeyError にしない）。LEAD_FINDING に use・approach（有料の論文で選ばなければ association・空）。page.html：研究のカードに「研究の種類：{use}／対処法の枠：{approach か なし}」、有料の論文のカードに use・approach の choice() と blocker「試して確かめた研究にできるのは、実験・現場での実験・メタ分析だけ」。

- [ ] **Step 1: Write the failing tests**

```python
bad_cases += [({"use": ""}, "use"), ({"use": "cause"}, "use"), ({"approach": "habit"}, "approach"),
              ({"use": "intervention", "approach": "mindset"}, "intervention"),  # survey は試して確かめていない
              ({"design": "meta_analysis", "claim_ja": "比べることが不満の原因になりました"}, "原因"),
              ({"design": "experiment", "use": "intervention", "approach": "mindset", "population_ja": "うつ病の患者40人"}, "臨床"),
              ({"approach": "routine", "title": "Therapy for clinical depression"}, "臨床")]
def test_coping_slots_fill_in_order(tmp_path):
    # build_findings：FN-m-int（experiment・intervention・mindset・仕事の量）、FN-m-assoc（association・mindset・仕事の量）、
    # FN-r-assoc（association・routine・時間・忙しさ）、FN-r-other（association・routine・孤独）
    themes = ["仕事の量", "時間・忙しさ"]
    assert coping_slots(conn, themes, blocked={}) == {"mindset": "FN-m-int", "routine": "FN-r-assoc"}
    assert stats_association(conn, themes, blocked={}, exclude={"FN-r-assoc"}) == "FN-m-assoc"
    # FN-m-int を外すと mindset は FN-m-assoc、blocked の言葉が FN-m-assoc の claim に当たれば None、行が無ければ両方 None
def test_the_ledger_rows_have_their_use():
    rows = {f.finding_id: (f.use, f.approach) for f in read_findings(DEFAULT_CONFIG_DIR)}
    assert rows.pop("FN-anger-reappraisal-2019") == ("intervention", "mindset")
    assert rows.pop("FN-detachment-offhours-2017") == ("association", "routine")  # ほかの行の決まりは read_findings が見る
def test_allowed_findings_by_format():  # run.py:190 の S の許す章
    used, offered = {"FN-a"}, {"FN-b"}
    assert allowed_findings("coping", "S", used, offered) == allowed_findings("summary", "A", used, offered) == {"FN-a", "FN-b"}
    assert allowed_findings("summary", "S", used, offered) == allowed_findings("coping", "A", used, offered) == set()
```
  ほかに：test_finding_roles_by_format（`finding_roles("S") == {"stats_now", "stats_past", "coping"}`・`finding_roles("A") == FINDING_ROLES`）。tests/test_sources.py：研究の項目に use・approach の言葉が出る／use を変えると finding_key が変わる／有料の論文は use を選ばなければ association／取り込みの試しの読み込みが blocked_keywords.yaml を読む（臨床の intervention の下書きは SourcesError で、何も書かない）。

- [ ] **Step 2:** Run `uv run pytest tests/test_findings.py tests/test_sources.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。COLUMNS・config/findings.csv・下書き・test の GOOD と FINDING は同じ commit で変える（findings.py:241 と check.py:1180 は見出しが同じでないと止まる。下書きに use・approach が無いと `merge --accept-rest` が AI の行を書き直して消す）。
- [ ] **Step 4:** Run `uv run pytest tests/test_findings.py tests/test_sources.py tests/test_sources_page.py tests/test_plan.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：研究の台帳に use・approach を足し、臨床の研究を対処法から外す"`

### Task 5: 統計の流れを選ぶ（plan/storyline.py）

**Files:**
- Create: `src/koten/plan/storyline.py`、`tests/s_fixture.py`、`tests/test_storyline.py`

**Interfaces:**
- Consumes: Task 1 の `resolve_key`・`parse_key`、`koten.worries.master.keyword_block`、`koten.db.human_checked`、`koten.embed.encoder.Encoder`。
- Produces:
  - 定数 `WINDOW_YEARS = 6`・`PAST_GAP_YEARS = 5`・`PAIRS = (1, 2, 3)`・`NOW = (2, 3, 4)`（最低・既定・最大）・`NUMBERS = (5, 7)`（数字の個数の最低・既定。今の値＋組×2）・`PAIR_PER_SURVEY = 1`・`NOW_PER_SURVEY = 2`・`BRIEF_MAX = 600`・`LABEL_MAX = 80`
  - `class StorylineError(ValueError)`（planner.py を import しない。_plan_s が PlanError にする）
  - `@dataclass(frozen=True) class Item: key: str; kind: str; source_id: str; label: str; years: str; move: str; survey: str; reason: str`（kind は "now"・"past"。label は short_label、years は period_label（組は「2018年→2025年」）、survey は norm_survey）
  - `@dataclass class Storyline: themes: list[str]; brief: str; items: list[Item]; stats: dict[str, dict]`（stats は記号 → resolve_key の答え）と `now_keys() -> list[str]`・`past_keys() -> list[str]`・`numbers() -> int`（今の値の数＋組の数×2）・`as_json() -> dict`（`{"themes", "brief", "items": [Item の dict]}`）
  - `norm_survey(text: str) -> str`・`short_label(label: str) -> str`（最後の「のうち、」より後ろ。そこに 4 桁の数（`[0-9０-９]{4}`）と「、」があり、最初の「、」までの頭の句に 4 桁の数があれば、その句を「、」ごと外す。そのあと LABEL_MAX で切る）・`make_brief(items: list[Item]) -> str`
  - `choose(conn, worry_text: str, themes: list[str], *, encoder: Encoder, query_prefix: str, recent: set[str], blocked: dict[str, list[str]], skip_series: set[str], now: datetime) -> Storyline`
  - tests/s_fixture.py：`S_SERIES`・`S_POINTS`・`S_STATS` と `load_s(conn, tmp_path, *, only: set[str] | None = None, extra_series: Iterable[dict] = (), extra_points: Iterable[tuple[str, str, str]] = (), stats=S_STATS) -> Path`（extra_series は S_SERIES と同じ形の行、extra_points は (series_id, 年, 値) で同じ年は置き換える。tmp の config に書いて load_series。themes.yaml・blocked_keywords.yaml は DEFAULT_CONFIG_DIR から。stats が None でなければ load_stats。オーナーの行の checked_sha は check_sha。系列は estat_file）。test 側の `sdb_of(tmp_path, **kw)` は load_s した SSD、`choose_s(sdb, **kw)` は Step 1 の既定で choose を呼ぶ。

選び方（テストで決まらない所）：
```
候補（SSD だけ）：系列は themes と重なる・status が空・stale=0・skip_series に無い・label と survey に keyword_block が当たらない・
  最新の数のある点（value_num が NULL でない最大の period）の年 ≥ now.year − 6。stats.csv の行は theme が themes にある・status が空・
  label と survey に keyword_block が当たらない・year ≥ now.year − 6。どちらも short_label に 4 桁の数（[0-9０-９]{4}）が
  残る候補は飛ばす（line.stats に入れない。R2-9）。
並べ方：(テーマの順位, 最近, owner_ok でない, −近さ, ID)。組の候補は (テーマの順位, trend_ok でない, 最近, owner_ok でない, −近さ, ID)。
  テーマの順位＝その行のテーマに当たる themes の最初の番号。最近＝ID が recent にある。stats.csv の行の owner_ok は human_checked。
  近さ＝encoder.encode([query_prefix + worry_text, *(query_prefix + label)]) の内積（1回で。同点を分けるだけ）。
組：系列の最新の点 P2 と、同じ区切り（segment）で P2 より 5 年以上前の数のある点のうちいちばん古い P1 → f"{sid}@{P1}~{P2}"。調査ごとに 1 組、まず 2 組。
今の値：組に使わなかった系列の f"{sid}@{P2}" を先に、そのあと stats.csv の行（記号は stat_id）。調査ごとに 2 点、まず 3 点。
  stats.csv の行は、選んだ系列の記号と同じ調査・同じ年（組は 2 つの年とも）なら飛ばす（R2-6）。
足す：数字が 7 個に届かないなら、今の値が 3 未満のときだけ組を 3 まで、組が 2 未満のときだけ今の値を 4 まで（R2-4）。
  組を足すときは、今の値に使っていない系列から選ぶ（同じ系列を今の値と組の両方に使わない）。
足りない：組 < 1・今の値 < 2・数字 < 5 のどれかなら StorylineError(f"統計が足りない（数字 {m} 個：昔と比べる組 {p}・今の値 {n}。組 1 つ以上・今の値 2 つ以上で 5 個が要る。テーマ：{'、'.join(themes)}）")（m は numbers()）。 記号はどれも resolve_key で読み、問題があればその候補を飛ばす。
理由：「テーマ「{テーマ}」」・「オーナーが確かめた」か「AI が確かめた」・最近なら「最近の5回で使った（後ろに回した）」・組で trend_ok なら「増え方を確かめてある」を「・」で。
brief：今の値ごとに「今の値：{label}」、組ごとに「昔と比べる：{label}は{move}」を改行でつなぐ。600 字を超える行からあとは入れない。
```

- [ ] **Step 1: Write the failing tests**（既定：now 2026-11-01・themes ["仕事の量", "時間・忙しさ"]・悩み「仕事の量が多すぎて業務が終わらない」・HashEncoder・query_prefix "query: "・recent set()・blocked {}・skip_series {"s_deno"}。S_SERIES：s_long（仕事の量;時間・忙しさ・労働力調査・万人・週60時間以上働いた人の数・2018 "398"・2021 "300"・2025 "253"・オーナー）、s_week（時間・忙しさ・労働力調査・時間・2015 "42.0"・2025 "39.0"）、s_leave（時間・忙しさ;仕事の量・就労条件総合調査・%・2015 "47.6"・2025 "66.9"）、s_stress（仕事の量・労働安全衛生調査（実態調査）・%・2024 "42.0"・2025 "39.5"）、s_over（時間・忙しさ・毎月勤労統計調査・時間・1か月の残業時間の平均・2024 "13.5"・2025 "13.2"）、s_held（保留）、s_stale（latest_known 2026・最新 2025）、s_deno（仕事の量;時間・忙しさ・労働力調査・万人・就業者の数（年平均）・2018 "5758"・2025 "5954"・AI）、s_old（仕事の量・2016 "5"・2019 "6"。組にならない）。S_STATS：l_stress（仕事の量・労働安全衛生調査（実態調査）・2025）、l_busy（時間・忙しさ・能力開発基本調査（令和7年度）・2025）。label に 4 桁の数と値の文字を入れない）

```python
def test_default_two_pairs_three_now(sdb):
    line = choose_s(sdb)
    assert line.past_keys() == ["s_long@2018~2025", "s_leave@2015~2025"]  # 労働力調査は1組（s_week は今の値へ）
    assert set(line.now_keys()) == {"s_stress@2025", "s_week@2025", "s_over@2025"}
    assert not {k.split("@")[0] for k in line.stats} & {"s_held", "s_stale", "s_deno", "s_old"}
    assert choose_s(sdb, recent={"s_long"}).past_keys() == ["s_leave@2015~2025", "s_long@2018~2025"]  # 後ろに回すだけ
    assert "s_over@2025" not in choose_s(sdb, blocked={"テスト": ["残業"]}).stats
def test_stats_rows_fill_in_without_double_numbers(tmp_path):
    line = choose_s(sdb_of(tmp_path, only={"s_long", "s_week", "s_stress"}))
    assert line.past_keys() == ["s_long@2018~2025"] and set(line.now_keys()) == {"s_stress@2025", "s_week@2025", "l_busy"}
    assert "l_stress" not in line.stats
    line = choose_s(sdb_of(tmp_path / "b", only={"s_long", "s_week", "s_stress", "s_over"}))
    assert len(line.past_keys()) == 1 and len(line.now_keys()) == 4  # 組が足りないので今の値を4まで
def test_a_series_is_never_both_a_now_value_and_a_pair(tmp_path):
    # c_pair（架空の調査C・時間・忙しさ（テーマの順位 1）・2015 "1"・2025 "2"。組にできる）、l_x（stats.csv の行：架空の調査D・仕事の量・2025）
    line = choose_s(sdb_of(tmp_path, only={"s_long", "s_leave"}, extra_series=[C_PAIR], extra_points=C_PAIR_POINTS, stats=[L_X]))
    assert line.past_keys() == ["s_long@2018~2025", "s_leave@2015~2025"] and set(line.now_keys()) == {"c_pair@2025", "l_x"}  # 4 点。c_pair は組に上げない
    assert not {k.split("@")[0] for k in line.past_keys()} & {k.split("@")[0] for k in line.now_keys()}
def test_shortage_and_the_six_year_window(tmp_path):
    with pytest.raises(StorylineError, match="統計が足りない"):
        choose_s(sdb_of(tmp_path, only={"s_long", "s_leave", "s_stress", "s_old"}, stats=()))
    line = choose_s(sdb_of(tmp_path / "b", only={"s_long", "s_leave", "s_stress", "s_old"}, stats=()), now=datetime(2025, 6, 1, tzinfo=UTC))
    assert "s_old@2019" in line.now_keys()
def test_brief_has_no_numbers_or_years(sdb):
    line = choose_s(sdb)
    vals = {str(d[k]) for d in line.stats.values() for k in ("value", "value1", "value2") if d.get(k)}
    assert not any(v in line.brief for v in vals) and not re.search(r"[0-9]{4}", line.brief) and len(line.brief) <= 600
    assert "昔と比べる：" in line.brief and "減った" in line.brief
def test_a_period_clause_never_reaches_the_brief(tmp_path):  # R2-9。「20代」「10人以上」のような数は残る（外すのは値と期）
    assert short_label("2024年度の1年間に、自己啓発をした労働者の割合") == "自己啓発をした労働者の割合"
    # L_YEAR：stats.csv の行（仕事の量・label「働く人のうち、2024年に休んだ人の割合」・架空の調査E・2025）。年が残らなければ l_busy より先に選ばれる
    line = choose_s(sdb_of(tmp_path, only={"s_long", "s_week", "s_stress"}, stats=(*S_STATS, L_YEAR)))
    assert "l_year" not in line.stats and not re.search(r"[0-9０-９]{4}", line.brief)
def test_brief_is_the_same_when_only_numbers_change(tmp_path):  # Review Focus 5
    assert choose_s(sdb_of(tmp_path / "b", extra_points=[("s_long", "2025", "250")])).brief == choose_s(sdb_of(tmp_path)).brief
def test_real_ledgers_give_enough_for_work_themes(tmp_path):  # 実の台帳のゆるい test（R2-23）
    # load_series(conn, DEFAULT_CONFIG_DIR, meta_dir_for(DEFAULT_CONFIG_DIR)) と load_stats(conn, DEFAULT_CONFIG_DIR / "stats.csv")
    line = choose_s(real, skip_series={"lfs_at_work_employees"}, now=datetime(2026, 11, 29, tzinfo=UTC))
    assert len(line.past_keys()) >= 1 and len(line.now_keys()) >= 2 and not any(k.startswith("lfs_at_work_employees") for k in line.stats)
```
  ほかに：test_four_numbers_are_not_enough（only={"s_long", "s_week", "s_stress"}・stats=() → 組 1・今の値 2 の数字 4 個で `StorylineError` の「統計が足りない（数字 4 個」。案C）、test_three_pairs_when_now_values_are_short（only={"s_long", "s_leave"}・stats=() に、今の値だけの c1・c2（架空の調査C）と組の c_pair（架空の調査C・テーマの順位 1）を足す → 組 3・今の値 2。c_pair の今の値は調査Cの2点で止まる）、test_closeness_only_breaks_ties（同じ順位の2系列は悩みの文と bigram の重なる label が先。オーナーの行は近さに関係なく先）、test_norm_survey（「毎月勤労統計調査（2025年分結果確報）」→「毎月勤労統計調査」・「就労条件総合調査(令和7年)」→「就労条件総合調査」・「労働安全衛生調査（実態調査）」→「労働安全衛生調査」・「日本財団18歳意識調査 第78回」→「日本財団18歳意識調査第78回」）。

- [ ] **Step 2:** Run `uv run pytest tests/test_storyline.py -v` → FAIL。
- [ ] **Step 3: Implement** storyline.py と tests/s_fixture.py（上の選び方のとおり）。
- [ ] **Step 4:** Run `uv run pytest tests/test_storyline.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：統計の流れ（今の値と昔と比べる組）と数の無い要約をコードで選ぶ"`

### Task 6: 物語を探して選ぶ（§6.5）

**Files:**
- Create: `prompts/story_query_v1.md`、`prompts/story_select_v1.md`、`tests/test_story_search.py`
- Modify: `src/koten/retrieve/search.py:40-101`（transform_query の extra）と context_window
- Modify: `src/koten/plan/planner.py:59-74`（PlanConfig）・`:261-308`（llm_select）・`:312-336`（plan の形式の止め。R2-2）、story_line・story_queries・story_picks・unsafe_story_works を足す
- Modify: `config/formats.yaml`（D の後に §6.1 の S をそのまま。A〜D は1字も変えない）
- Modify: `src/koten/cli.py:1233-1247`（_planner）、`config/settings.toml:130-135`（[retrieve]）
- Modify: `tests/m4_corpus.py:248-301`（FakePlanLLM）、`tests/s_fixture.py`（S_WORKS・S_FINDINGS・s_env）、`tests/test_canon.py`
- Modify: `docs/SPEC.md:319-326`（§8.6 に S の物語の探し方）、`docs/decisions.md`（D-043「物語に使う作品の範囲」：Q3 の c。NDC で絞らない。「段3a の SSD の synopses の表は work_id の列を持つ。issues に「安全：」で始まる問題が1つでもあれば（何番目でも）、その作品を物語に使わない」）

**Interfaces:**
- Consumes: Task 5 の `Storyline`、`koten.facts.store.text_sha`、`placeholders.short_section`、`koten.authors.author_label`。
- Produces:
  - `transform_query(conn, llm, prompts_dir, prompt, key, text, vocab, *, known_themes=(), retries=2, extra: dict[str, str] | None = None) -> Queries`：extra は user のひな形にだけ差し込む。控えの鍵は今の (key, text, llm, prompt) のまま。
  - `context_window(row: Mapping[str, Any], before: int = 120, after: int = 60) -> tuple[str, str]`：context_text の中の quote_text の位置から前・後を切る。空・見つからなければ ("", "")。
  - `Planner.llm_select(self, fmt, worries, shortlist, rules, check, fallback, *, prompt: str | None = None, extra: dict[str, str] | None = None, line: Callable[[Scored], str] | None = None)`（A〜D の呼び方と、位置引数の差し替え（test_plan.py:147・:458）はそのまま）
  - `Planner.story_line(self, s: Scored) -> str`：`- {cid}｜{title}（{author_label}）{short_section(section)}｜「{quote_text[:120]}」｜要旨：{summary_ja[:60]}`、前後の文があれば `｜前：{前}｜後：{後}`。
  - `Planner.story_queries(self, worry: dict, line: Storyline) -> Queries`：`transform_query(…, cfg.story_query_prompt, f"story:{text_sha(line.brief)}", worry["text_general"], vocab, known_themes=line.themes, extra={"brief": line.brief})`
  - `Planner.story_picks(self, worry: dict, line: Storyline, q: Queries) -> tuple[list[dict], bool]`：base_filter の exclude_work_ids に unsafe_story_works を足して（dataclasses.replace。base_filter(exclude_work_ids=…) は TypeError）search → `diverse(ranked, cfg.story_shortlist, key="person")` → 空なら PlanError「物語の候補が見つかりません（直近の回の作品・人と注意の印で外れた）」→ check（1〜2・作品が重ならない・_same_person でない・どの reason にも `[0-9０-９]` と `増え|減っ|減り|上が|下が|変わらな|続け|年々` が当たらない。当たれば断りの文を返し、LLM がやり直して、だめなら fallback）→ fallback `[self._auto_pick(shortlist[0], worry["worry_id"])]` → `llm_select("S", [worry], shortlist, rules, check, fallback, prompt=cfg.story_select_prompt, extra={"brief": line.brief}, line=self.story_line)` → `_index_rows(shortlist)`。rules は「- 1〜2個。2つなら別の作品・別の人（著者か訳者）\n- 合うのが1つなら1つだけ」。
  - `unsafe_story_works(conn) -> set[str]`（planner.py）：synopses の表が無ければ set()。あれば `SELECT work_id FROM synopses WHERE instr(issues, '安全：') > 0`（段3a の表の決まりは D-043。R2-17）。
  - PlanConfig：`story_query_prompt = "story_query_v1"`・`story_select_prompt = "story_select_v1"`・`story_shortlist = 6`。settings の [retrieve] に同じ名前の鍵（[story] は段3a が使う）。
  - `FakePlanLLM(broken_select=False, story_picks=2, story_reason: str | None = None)`：user に「候補：」があれば選ぶ（形式 S は作品も人も別に story_picks 件まで、reason「{title}が統計の場面に重なる」。story_reason があれば S のどの選びもその reason）。無くて「統計で見たこと：」があれば `calls["story_query"]` を数えて決まった言い換え（themes は []）。A〜D の出力は今と同じ。
  - tests/s_fixture.py：`S_WORKS`（仕事の量・時間・忙しさの作品 3 つ。aozora:101〜103、著者は別々）、`S_FINDINGS`（GOOD を元に FN-s-mind：experiment・intervention・mindset・仕事の量、FN-s-route：survey・association・routine・時間・忙しさ、FN-s-assoc：survey・association・空・仕事の量）、`s_env(settings_file, tmp_path) -> Settings`（m4 の build を works_def=WORKS＋S_WORKS で。W0007「仕事の量が多すぎて業務が終わらない」（仕事の量・時間・忙しさ）を足す。load_s（stats=None）。S_FINDINGS を build_findings）。
- プロンプト：user のひな形はこのまま（FakePlanLLM と test がこの見出しで見分ける）。story_query_v1 は「悩み：{text}\n統計で見たこと：\n{brief}」、story_select_v1 は「形式：{format_name}\n悩み：\n{worries}\n\n統計で見たこと：\n{brief}\n\n候補：\n{candidates}」。system は query_v1・select_v1 と同じ JSON の形で、query は paraphrase（物語の中でどんな場面になるか。{paraphrase_max}字以内）・hyde（その場面を描いた一節の要旨。{hyde_max}字以内）・どちらも数と年を書かず原文・作品名・著者名を作らない・themes は {themes} から 0〜3 個。select は候補の candidate_id だけ・統計で見たことと同じ状況・考えを人物の場面として描いた一節・reason は重なる点を一文で（60字以内・数を書かない）・{rules}。select の system は rules を入れて 330 字まで（3,500 字に収める）。

- [ ] **Step 1: Write the failing tests**（p・p1・p2・pb・pr は `make_planner(s_env, llm=FakePlanLLM(…))`（既定・story_picks=1・story_picks=2・broken_select=True・story_reason="2025年の統計と重なる"）、w は `p.worry("W0007")`、line は Task 5 の choose の答え、q は `p.story_queries(w, line)`）

```python
def test_story_select_prompt_shows_the_brief_and_fits(s_env):  # R2-10
    # 6 件：題 10 字・著者 3 字・章「第1章」・一節 120 字・要旨 60 字・前後に 200 字ずつの context。brief 600 字・悩み 25 字。
    # 渡った system と user を控える偽の LLM で llm_select を回す
    assert "統計で見たこと：\n" + brief in user and user.count("｜前：") == 6 and len(system) + len(user) <= 3500
    assert "｜前：" not in p.story_line(canon_scored)  # canon は context_text が空
def test_story_query_is_cached_by_brief(s_env):
    q1, q2 = p.story_queries(w, line), p.story_queries(w, line)
    assert llm.calls["story_query"] == 1 and q1 == q2 and q1.text == w["text_general"]
    assert conn.execute("SELECT count(*) FROM query_cache WHERE worry_key = ? AND prompt_ver = 'story_query_v1'",
                        (f"story:{text_sha(line.brief)}",)).fetchone()[0] == 1
    p.story_queries(w, replace(line, brief=line.brief + "\n今の値：x"))
    assert llm.calls["story_query"] == 2
def test_story_picks_are_one_or_two_different_people(s_env):
    picks, by_llm = p2.story_picks(w, line, q)  # FakePlanLLM(story_picks=2)
    assert by_llm and len(picks) == 2 and len({p2._row(x)["work_id"] for x in picks}) == 2 and not p2._same_person(picks)
    assert len(p1.story_picks(w, line, q)[0]) == 1  # story_picks=1
    picks, by_llm = pb.story_picks(w, line, q)  # broken_select=True
    assert not by_llm and len(picks) == 1 and picks[0]["reason"].startswith("検索の順位で選んだ")
    picks, by_llm = pr.story_picks(w, line, q)  # story_reason="2025年の統計と重なる"（数と年は断る）
    assert by_llm is False and picks[0]["reason"].startswith("検索の順位で選んだ")
def test_plan_refuses_unknown_letters_and_s_until_its_planner_exists(s_env):  # R2-2。Task 7 で S の行を消し、名前を test_plan_refuses_unknown_letters にする
    p.formats["E"] = p.formats["D"]
    for fmt, why in (("E", "形式 E はありません"), ("S", "形式 S の企画は、まだ作れません")):
        with pytest.raises(PlanError, match=why):
            p.plan(fmt, worry_id="W0007", now=NOW)
```
  ほかに：test_context_window（`{"context_text": "あ"*150 + "Q"*20 + "い"*100, "quote_text": "Q"*20}` → `("あ"*120, "い"*60)`、context が空・一節が見つからない → `("", "")`）、test_unsafe_story_works_and_the_intervals（表が無ければ `set()`。`CREATE TABLE synopses(work_id TEXT, issues TEXT)` に ('aozora:101', '安全：死因を避けられない') と、安全の問題が1つ目でない ('aozora:103', '長さ：…；安全：死因を避けられない') → `unsafe_story_works(conn) == {"aozora:101", "aozora:103"}` で、どちらも選ばれない。usage に直近の回で aozora:102 → aozora:102 も選ばれない）。tests/test_canon.py：test_format_s_can_pick_a_canon_passage（canon の索引を作り（test_candidates_reach_the_search_index と同じ）、load_s と W0007 を足し、`p.search` を canon:lunyu:1.1 が先の並びに差し替え、FakePlanLLM(story_picks=1) → `picks[0]["candidate_id"] == "canon:lunyu:1.1"`）。

- [ ] **Step 2:** Run `uv run pytest tests/test_story_search.py tests/test_canon.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces と 2 つのプロンプトのファイル。config/formats.yaml の D の後に §6.1 の `S:` をそのまま足す（A〜D は1字も変えない。allowed_formats は文字の "ABCD" を回すので、S を足しても A〜D の回し方は変わらない）。同じ commit で Planner.plan（planner.py:312-336）に止めを入れる：("A", "B", "C", "D", "S") に無いか self.formats に無い文字は PlanError「形式 {fmt} はありません（A〜D・S）」、fmt == "S" は PlanError「形式 S の企画は、まだ作れません」（一時の止め。Task 7 が _plan_s への道に置き換える）。
- [ ] **Step 4:** Run `uv run pytest tests/test_story_search.py tests/test_canon.py tests/test_plan.py -v` → PASS（test_query_transform_is_cached・test_fallback_and_d_needs_llm もそのまま）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：統計の要約で物語を探し、同じ場面の一節を1〜2つ選ぶ（新しいプロンプト）"`

### Task 7: 形式 S の企画（§6.1・§6.6 の枠・§6.7・§6.9）

**Files:**
- Modify: `src/koten/script/schema.json:12`（"S"）、`src/koten/db.py:52`（注に S）、`src/koten/script/run.py:116-130`（run_script の始めに形式 S の止め。段3 で外す）
- Modify: `src/koten/plan/planner.py:1-9`・`:41-48`・`:59-74`・`:846-902`（refresh_facts の 901 行を消す）、plan の S の行（Task 6 の一時の止めを _plan_s に）、story_picks に last_select_tokens、recent_stat_sources・_plan_s・_chapters_s を足す
- Modify: `src/koten/cli.py:1221-1265`（_planner）・`:1308-1390`（plan）、`config/settings.toml:168-178`（[episode]・[recency]）と [storyline]
- Modify: `docs/SPEC.md:96`（§3）・`:306-318`（§8.5 に S）・`:606`（§12）・`:630`（§14）、`docs/decisions.md`（D-040「形式 S を標準にし、形式の数の決まりを中身の変化で置き換える」：Q5 の a・§6.9）
- Test: `tests/test_plan_s.py`（新）、`tests/test_plan.py:38-48`（make_planner に cfg）、`tests/test_story_search.py`（Task 6 の test の S の行を消し、名前を直す）

**Interfaces:**
- Consumes: Task 1 の `key_sha`・`parse_key`、Task 4 の `coping_slots`・`stats_association`・`USE_JA`・`load_findings`、Task 5 の `choose`・`StorylineError`、Task 6 の `story_queries`・`story_picks`、`load_blocked_keywords(self.config_dir)`。
- Produces:
  - `PLAN_SCHEMA_VERSION_S = "1.4"`、PlanConfig の `stat_episodes: int = 5`・`skip_series: tuple[str, ...] = ()`
  - `Planner.plan`：S は worry() → force でなければ check_worry_cluster → _plan_s（Task 6 の一時の止めを置き換える。R2-2）。
  - `Planner.recent_stat_sources(self) -> set[str]`（R2-7。KeyFormatError の記号は飛ばす）
  - `Planner._plan_s(self, worry, now) -> dict`：`q = self.queries(worry)` → `choose(self.conn, worry["text_general"], q.themes, encoder=self.encoder, query_prefix=self.cfg.query_prefix, recent=self.recent_stat_sources(), blocked=load_blocked_keywords(self.config_dir), skip_series=set(self.cfg.skip_series), now=now)`（StorylineError は PlanError に）→ story_queries → story_picks → _chapters_s（themes=q.themes。中で `coping_slots(self.conn, q.themes, blocked=…)` と `stats_association(self.conn, q.themes, blocked=…, exclude={coping の空でない ID})`。blocked は choose と同じ。どれも同じ q.themes＝§6.4 の、悩みのテーマを合わせて 3 つまで・悩み自身のものが先）→ `_plan_json("S", [worry], q.themes, chapters, picks, by_llm, [q, sq], now)` に `schema_version "1.4"`・`storyline`（as_json）・`stats {記号: key_sha}`・`synopses {}`・`scenes {}` を足す。
  - `Planner._chapters_s(self, worries, line, picks, *, themes) -> list[dict]`：S の章の順に、どの章にも stat_ids・candidate_ids・worry_ids・finding_ids・ref_ids（cli.py:1381・:1384 が直に引く）。stats_now＝`line.now_keys()`・finding_ids は stats_association の1件（coping の ID を除く）。stats_past＝`line.past_keys()`。story＝candidate_ids [picks[0]]・synopsis_ids []・scene_ids []・_attach_facts。story_short は 2 つ選んだときだけ（candidate_ids [picks[1]]・synopsis_ids []）。coping＝`coping {"mindset", "routine"}` と、その空でない ID の finding_ids。summary に human_take。秒は formats.yaml の範囲と fact_sec だけ（refresh_facts と同じ計算）で `_assign_seconds(chapters, 720)`、章の ID は ch0〜。
  - `Planner.story_picks`（Task 6）：self.llm に `stats`（Counter。OllamaLLM）があれば、選ぶ呼び出し（llm_select）の前後の `llm.stats["prompt_tokens"]` の差を、同じ前後の `llm.stats["calls"]` の差で割った整数（1 回の入力のトークン。選び役が書き直すと同じプロンプトを何度か送るので、足した数では比べない）を `self.last_select_tokens` に残す（stats の無い LLM は None。`Planner.last_select_tokens: int | None` は初め None）。R2-10。
  - `run_script`（run.py:116）：始めに、企画の形式が S なら ScriptStateError「形式 S の台本は段3 で作れるようになります（今 台本まで作るなら --format A〜D で企画する）」。LLM は呼ばない。段3 で外す。
  - CLI plan：`--format` があればその文字。無くて `--theme` か `--work` があれば `p.allowed_formats()`（今どおり）。どちらも無ければ `s.section("episode").get("default_format")`、その鍵が無ければ `p.allowed_formats()`（R2-3）。help は「A〜D・S（省くと settings の episode.default_format。--theme・--work のときと、その鍵が無いときは A〜D を続かないように選ぶ）」。S の表示は `  統計の数字 {n} 個（今の値 {a}・昔と比べる組 {b}）`（n は line.numbers()）、項目ごとに `    今の値 {key}　{years}　{label}　理由：{reason}`・`    昔と比べる {key}　{years} {move}　{label}　理由：{reason}`、`  要約：{brief の行を「／」で}`、章の行は今の形、最後に `  対処法：考え方 {枠}／習慣 {枠}`（枠は `{id}（{USE_JA[use]}）` か「語り手の提案」）。dry run で `p.last_select_tokens` が None でなければ「  選び役の入力 {n} トークン（num_ctx 4096 − 出力 1024 = 3072 まで）」。自動の企画で試した悩みが全部「統計が足りない」なら最後に「  形式 S は、統計の系列があるテーマの悩みで作れます（uv run koten stats list と uv run koten worries list --status active で選び、--worry で渡す）」。
  - settings：`[episode] default_format = "S"`、`[recency] stat_episodes = 5`、`[storyline] skip_series = ["lfs_at_work_employees"]`（R2-8）。_planner が読む。

- [ ] **Step 1: Write the failing tests**（s_env・NOW・make_planner は tests/test_plan.py と同じ。make_planner に `cfg: PlanConfig | None = None` のキーワードを足す（今は無い）。この file の Planner は `cfg=S_CFG`（`S_CFG = PlanConfig(skip_series=("s_deno",))`）で作り、CLI の test の settings には `[storyline] skip_series = ["s_deno"]` を足す。`planned_s(s_env)` は W0007 の S の企画）

```python
@pytest.mark.parametrize("n", [1, 2])
def test_plan_s_shape(s_env, n):
    plan = make_planner(s_env, llm=FakePlanLLM(story_picks=n), cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert [c["role"] for c in plan["chapters"]] == ["opening", "stats_now", "stats_past", "story", *(["story_short"] * (n == 2)), "coping", "summary", "ending"]
    assert (plan["schema_version"], plan["format"], plan["format_name"]) == ("1.4", "S", "統計から考える")
    sec = {c["role"]: c["target_sec"] for c in plan["chapters"]}
    assert 600 <= plan["target_total_sec"] <= 900 and sec["stats_now"] + sec["stats_past"] >= sec["story"] + sec.get("story_short", 0)
    assert set(plan["stats"]) == {k for c in plan["chapters"] for k in c["stat_ids"]} and plan["storyline"]["brief"]
    story = next(c for c in plan["chapters"] if c["role"] == "story")
    assert len(story["candidate_ids"]) == 1 and story["synopsis_ids"] == story["scene_ids"] == [] and plan["synopses"] == plan["scenes"] == {}
    assert all({"stat_ids", "candidate_ids", "worry_ids", "finding_ids", "ref_ids"} <= set(c) for c in plan["chapters"])
    assert [c["role"] for c in plan["chapters"] if c.get("human_take")] == ["summary"]
def test_findings_go_only_to_stats_and_coping(s_env):
    ch = {c["role"]: c for c in planned_s(s_env)["chapters"]}
    assert ch["coping"]["coping"] == {"mindset": "FN-s-mind", "routine": "FN-s-route"} and ch["coping"]["finding_ids"] == ["FN-s-mind", "FN-s-route"]
    assert ch["stats_now"]["finding_ids"] == ["FN-s-assoc"] and all(ch[r]["finding_ids"] == [] for r in ("opening", "stats_past", "story", "summary", "ending"))
def test_refusals_and_versions(s_env):
    p = make_planner(s_env, cfg=S_CFG)
    p.formats["E"] = p.formats["D"]
    for fmt, wid, why in (("S", "W0001", "統計が足りない"), ("E", "W0007", "形式 E はありません")):
        with pytest.raises(PlanError, match=why):
            p.plan(fmt, worry_id=wid, now=NOW)
    assert refresh_facts(p.conn, planned_s(s_env), p.formats)["schema_version"] == "1.4"
    assert refresh_facts(p.conn, p.plan("A", worry_id="W0001", now=NOW), p.formats)["schema_version"] == "1.3"
def test_cli_default_format_s_and_the_dry_run(s_env, settings_file, monkeypatch):
    # test_cli_retrieve_and_plan と同じ書き換え（hash の model・bigram・偽の LLM）に [episode] default_format = "S" と [storyline] skip_series = ["s_deno"]
    r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
    assert r.exit_code == 0 and "形式S 統計から考える" in r.output and re.search(r"統計の数字 \d+ 個（今の値 \d・昔と比べる組 \d）", r.output)
    assert "s_long@2018~2025　2018年→2025年 減った" in r.output
    assert "対処法：考え方 FN-s-mind（試して確かめた研究）／習慣 FN-s-route（関係を調べた研究）" in r.output
def test_cli_auto_s_moves_on_when_stats_are_short(env, settings_file, monkeypatch):  # Review Focus 3
    # m4 の悩み（嫉妬・比較・孤独。系列なし）で default_format = "S" の自動の企画
    r = CliRunner().invoke(app, ["plan", "--dry-run", *st])
    assert r.exit_code == 2 and r.output.count("統計が足りない") == 5 and "--worry で渡す" in r.output
def test_cli_theme_without_format_keeps_the_a_to_d_rotation(env, settings_file, monkeypatch):  # R2-3
    # test_cli_auto_s_moves_on_when_stats_are_short と同じ settings（[episode] default_format = "S"）
    r = CliRunner().invoke(app, ["plan", "--theme", "孤独", "--dry-run", *st])
    assert r.exit_code == 0 and "形式C" in r.output
def test_script_refuses_an_s_plan_until_stage_3(s_env):  # 段3 で外す
    p = make_planner(s_env, cfg=S_CFG)
    eid = p.save(p.plan("S", worry_id="W0007", now=NOW))
    writer = FakeScriptLLM()  # tests/test_script.py の偽の台本作家
    with pytest.raises(ScriptStateError) as e:
        run(s_env, eid, writer_llm=writer)  # tests/test_script.py の run（run_script）
    assert str(e.value) == "形式 S の台本は段3 で作れるようになります（今 台本まで作るなら --format A〜D で企画する）" and writer.calls == 0
def test_story_picks_records_the_select_tokens(s_env):  # R2-10
    # CountingLLM：FakePlanLLM に stats = Counter() を持たせ、complete のたびに stats["calls"] に 1、stats["prompt_tokens"] に 100 を足す（OllamaLLM の形）
    p = make_planner(s_env, llm=CountingLLM(story_picks=1), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens == 100  # 選ぶ呼び出しの分だけ（言い換えは数えない）
    p = make_planner(s_env, llm=CountingLLM(story_picks=1, broken_select=True), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens == 100  # 3 回書き直しても 1 回分
    p = make_planner(s_env, llm=FakePlanLLM(story_picks=1), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens is None  # stats の無い LLM
def test_script_schema_accepts_format_s():
    script = {**MINIMAL_SCRIPT, "format": "S"}  # schema.json の必須の鍵だけの台本（章 3 つ・段落 1 つずつ）
    assert not [e for e in schema_errors(script) if e.startswith("format")]  # schema_errors は run.py:47
```
  ほかに：Task 6 の test_plan_refuses_unknown_letters_and_s_until_its_planner_exists から S の行を消し、名前を test_plan_refuses_unknown_letters にする（S は _plan_s に届く。test_refusals_and_versions の E の行はそのまま）。test_recent_stat_sources_reads_old_and_new_plans（保存した S の企画と、chapters の stat_ids が ["anzen_r7_amount"] の 1.3 の企画 → `{"s_long", "anzen_r7_amount"} <= p.recent_stat_sources()`）、test_saved_s_plan_reads_in_episode_data（`p.save(plan)` の回を EpisodeData.load → `set(data.stats) == set(plan["stats"])`・`data.stat_issues == []`。R2-26）。refresh_facts のあとも storyline・stats・coping はそのまま。

- [ ] **Step 2:** Run `uv run pytest tests/test_plan_s.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。
- [ ] **Step 4:** Run `uv run pytest tests/test_plan_s.py tests/test_story_search.py tests/test_plan.py tests/test_facts.py tests/test_findings.py tests/test_script_refs.py tests/test_media_prepare.py -v` → PASS（test_cli_retrieve_and_plan・test_allowed_formats_avoids_three_in_a_row は今のまま）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：形式 S の企画（統計の章・物語・対処法の枠・版 1.4）と、既定の形式を S に"`

### Task 8: 段1 の持ち越し（R2-20）

**Files:**
- Modify: `src/koten/sources/page.html:45`（main の余白）・`:92-96`・`:268-270`（webUrl）・`:391`（増え方の印の文）・`:653-676`（applyChecks）
- Modify: `src/koten/sources/check.py:605-634`（_point_rows）・`:1446-1453`（todo_drafts の keep）
- Modify: `src/koten/stats/series.py:522-523`（url）・`:638-639`（点の行の series_id）・`:1128-1139`（survey_cycle）、`src/koten/findings.py:345`（url）
- Modify: `src/koten/stats/report.py:39-47`（missing_years）・`:123-176`（report_lines・changed_units）、`src/koten/cli.py:4464-4475`（stats fetch が渡す）
- Modify: `docs/sources_check.md:49`・`:100`（と「この変更の前に作ったページは作り直す（押した結果は鍵が合わない）」）、`docs/stat_series.md:184`（押し直しの言い方）、`docs/decisions.md`
- Test: `tests/test_sources_page.py:35-95`（FAKE_DB に cache）・`:311-327`、`tests/test_sources.py`（:2433-2442 を直す・:2537 の近く）、`tests/test_stats_cli.py:1274-1287`（直す）と test_fetch_says_when_only_the_unit_text_changed、`tests/test_stat_series.py`、`tests/test_findings.py`

**Interfaces:**
- Produces:
  - applyChecks：snapshot の `metadata.fromCache === true`（か `fromCache === true`）なら、結果は取り込むが ready にしない。metadata の無い snapshot は保存先の答え（今の偽の保存先と同じ）。10 秒の timer は今のまま。FAKE_DB の cfg.cache は最初の1回を `metadata: {fromCache: true}` で届け、`window.__fake.release()` で保存先の答えを届ける。
  - main の下の余白は .actions の高さ＋16px（ResizeObserver。無い browser は今の 170px）。webUrl は `https://` だけ（どの種類のカードも）。系列のカードの増え方の印は「増え方（{trend}：{trend_from}〜{trend_to}{年か年度}）も確かめた：…」。
  - todo_drafts：台帳の行に trend が無ければ、下書きの trend・trend_from・trend_to・trend_note を取る（印は verify_trend が通るときだけ。取り込みは今どおり人の印と verify_trend のときだけ残す）。
  - `survey_cycle(points)`：数の年が 3 つ以上あり、続く年の間の最大公約数が 2 以上ならその数、ほかは 0。missing_years：刻みがあれば最初の年から刻みごとの年のうち点の無い年だけ。_point_rows：刻みがあれば刻みの年の抜けだけを行にする。
  - `report.changed_units(old: list[Point], new: list[Point]) -> list[str]`：同じ年の src_unit が変わったところ「'{前}' → '{今}'（{年・年}）」。`report_lines(…, units_changed: list[str] | None = None)` は「  単位の文字だけが変わった：{x}」を確かめが外れる行の前に出す（外れる行は最後のまま）。stats fetch が渡す。
  - series_problems の url は「url は https:// で始める」、findings.py も `https://`。stats.csv の決まり（db.stats_problems）は段1 の決まりで変えない（実のリンクは全部 https）。点の行の series_id に has_app_id が当たれば値を出さず「appId の入った series_id の点がある」。
  - 文書：押し直しは「取り込みで台帳の行（ページの鍵）が変わらなかったあいだは、次の `sources merge --todo` で入る」。decisions.md に決め：社会・人口統計体系の系列は e-Stat の年度の時間軸のまま（例：1981年度・1986年度）出す／社会・人口統計体系を出典にするときは e-Stat の政府統計名のまま「「社会・人口統計体系」（総務省）」（元の調査 社会生活基本調査 は note にだけ）。

- [ ] **Step 1: Write the failing tests**

```python
def test_buttons_stay_closed_on_a_cached_first_answer(browser, conf, tmp_path):
    page = _open(browser, html, {"cache": True})
    assert page.is_disabled("#yes") and page.text_content("#why") == "保存先に接続中…"
    page.evaluate("window.__fake.release()")
    page.wait_for_function("() => !document.getElementById('yes').disabled")
def test_the_note_by_the_buttons_never_hides_the_card(browser, conf, tmp_path):
    # つないだ境の印の無い系列のカード（ボタンの上に知らせが出る）を下までスクロール
    assert page.evaluate("[...document.querySelectorAll('#main .state')].pop().getBoundingClientRect().bottom") \
        <= page.evaluate("document.querySelector('.actions').getBoundingClientRect().top")
def test_a_survey_every_five_years_shows_only_the_missing_round():  # test_a_survey_every_five_years_has_no_missing_years を直す
    gone = _year_points([y for y in FIVE_YEARLY if y != "2001"])
    assert survey_cycle(gone) == 5 and rp.missing_years(gone) == ["2001"]
    assert "抜けた年 2001（5年ごとの調査）" in rp.report_lines(s, gone, units=set(), diffs=[], changed=[])[0]
def test_unit_only_change_says_why_the_check_lapses():  # old・new は 2021・2022 の点で、src_unit だけが '（単位：％）' と '（単位：%）'
    lines = rp.report_lines(s, new, units=set(), diffs=[], changed=[], lapsed=True, units_changed=rp.changed_units(old, new))
    assert rp.changed_units(old, new) == ["'（単位：％）' → '（単位：%）'（2021・2022）"]
    assert "  単位の文字だけが変わった：'（単位：％）' → '（単位：%）'（2021・2022）" in lines and lines[-1].startswith("  オーナーの確かめが外れる")
def test_fetch_says_when_only_the_unit_text_changed(env, monkeypatch):  # tests/test_stats_cli.py
    monkeypatch.setenv("KOTEN_ESTAT_APPID", SECRET)
    owner_checked(env)  # オーナーの行
    env.state["values"] = [{**x, "@unit": "％"} for x in VALUES]  # 数は同じで、点の src_unit の文字だけが変わる（norm_unit は同じ）
    out = stats(env, "fetch", "--check", "--refresh").output
    assert "  単位の文字だけが変わった：" in out and out.index("  単位の文字だけが変わった：") < out.index("  オーナーの確かめが外れる")
def test_withdrawal_sentence_and_series_unconfirmed(sconf):
    # オーナーの行に「違う」→ merge_checks と sources merge の CLI（作りは test_ng_on_an_owner_row_withdraws_the_owner_check_even_after_a_release と同じ）
    assert res.series_unconfirmed == ["work_rate"] and "あなたの確かめも外した（戻しても、回で使う前にもう一度確かめる）。" in r.output
```
  ほかに：test_episode_page_offers_the_series_trend_tick（台帳の行は trend なし（AI の行）、下書きは API_SERIES（増加 2019〜2021）→ `page_items(todo_drafts(_sdrafts(API_SERIES), {"episode_id": "E1", "series": ["work_rate"]}, sconf))[0]` の trend・trend_from・trend_to が "増加"・"2019"・"2021"）、test_every_link_is_https（今の test_every_link_is_http_or_https を直す。bad に "http://www.e-stat.go.jp/x" も足し、どの href も `https://` で始まる）、test_a_five_yearly_series_card_draws_no_missing_rows を直す（gap の年は ["2001"] だけ、行は 9）、test_urls_must_be_https_and_point_rows_hide_an_app_id（`srow(url="http://www.e-stat.go.jp/x")` → 「url は https:// で始める」、`prow(series_id="x_appid=abc")` の問題の文に "abc" が無い、findings.py の http:// は FindingsError）、年度の系列のカードの増え方の印に「2019〜2021年度」（tests/test_sources_page.py）。

- [ ] **Step 2:** Run `uv run pytest tests/test_sources_page.py tests/test_sources.py tests/test_stats_cli.py tests/test_stat_series.py tests/test_findings.py -v -k "cache or note_by or https or trend_tick or five or unit_only or unit_text or withdrawal or app_id"` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。
- [ ] **Step 4:** Run `uv run pytest tests/test_sources_page.py tests/test_sources.py tests/test_stats_cli.py tests/test_stat_series.py tests/test_stat_series_db.py tests/test_findings.py -v` → PASS（I4 の test・幅の test もそのまま）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：段1 の持ち越し（キャッシュの答えで開けない・余白・https・1回抜けた年だけ・単位の理由・取り消しの文）"`

### Task 9: 説明欄・クレジット・折れ線のカード（§5.10）

**Files:**
- Create: `templates/line_chart_card.html`
- Modify: `src/koten/media/prepare.py:138-141`（card_specs）・`:251-260`（系列の行と加工して作成）、uses_estat_api を足す
- Modify: `src/koten/visuals/cards.py:26-41`（CARD_TEMPLATES・SIZES）・`:92-98`（stat_source）・`:101-134`（card_page）、line_chart_values を足す
- Modify: `src/koten/media/produce.py:422-440`（_kit）・`:576-586` の後（e-Stat のクレジットの止め）、`src/koten/media/model.py:185-199`（CardSpec の注）
- Modify: `docs/SPEC.md:361-382`（§8.10・§8.11）、`docs/m6_design.md:96-104`、`docs/m6_guide.md`（説明欄の調査の行）
- Test: `tests/test_media_prepare.py`、`tests/test_visuals.py`、`tests/test_publish_kit.py`、`tests/test_produce.py`

**Interfaces:**
- Consumes: Task 1 の答え（kind・period_label・publisher・url・uses_api、compare の points・cycle・value1・value2・period_label1・period_label2）、`koten.stats.estat.ESTAT_API_CREDIT`、Task 8 の survey_cycle（最大公約数の決まり）。
- Produces:
  - `stat_source(stat)`：period_label があれば「出典：{survey}（{period_label}）」、無ければ今のまま（R2-15）。card_specs：point の chart の stat に period_label を足す。compare の記号の chart の段落は `CardSpec(type="line_chart", stat={label, unit, survey, publisher, value1, value2, period_label1, period_label2, year1, year2, points, cycle})`（台本の visual は chart のままなので shots.py は変えない）。
  - kit_input の data_sources：stats.csv の行は今の行。系列は系列ごとに1行「「{survey}」（{publisher}）{使った期}　{url}」（使った期は、その系列の記号の期（compare は 2 つ）を年の順に「・」で、重ねない）。chart の段落で使った系列は、全部の系列の行のあとに、はじめて使った順で「「{survey}」（{publisher}）を加工して作成」を（調査と作成機関の組ごとに）1回ずつ（§5.10・D-039）。
  - `uses_estat_api(stats: Iterable[dict[str, Any]]) -> bool`（prepare.py。渡すのは `used_ids(script)["stats"]` の記号の答え＝resolver の答え）。_kit は uses_api の記号があれば credits の VOICEVOX の次に ESTAT_API_CREDIT。`estat_credit_blocker(ep: Episode, desc: Path) -> str | None`（produce.py）：uses_api の記号があり、説明欄があって ESTAT_API_CREDIT を含まなければ「説明欄に e-Stat の API のクレジットが無い（koten produce --episode {eid} --from kit）」。blockers_for が足す。
  - `CARD_TEMPLATES["line_chart"] = "line_chart_card.html"`、`SIZES["line_chart"] = SIZES["chart"]`。`line_chart_values(stat: dict[str, Any]) -> dict[str, str]`：鍵は label・unit・source・path・dots・x1・y1・x2・y2・ty1・ty2・v1・v2・p1・p2・first・last。source は「出典：「{survey}」（{publisher}）を加工して作成」。card_page の line_chart は fill() で差し込む（SVG はテンプレートの中、差し込むのは座標の文字と DB の文字だけ。xmlns を書かない＝「http」を入れない。font-family の並びは今の決まり）。数か出典が無ければ今の chart と同じ CardError。

折れ線の形（コードが数から作る）：
```
枠：x 100〜1460、y 640（下の端）〜80（上の端）。上の端の数＝数の最大×1.1（全部 0 なら 1）。
  縦軸の下の端は、どの単位も 0（負の数があればその最小）。% だけでなく、指数・分・万人も 0 から（Claude の判断：小さい差を大きく見せない）。
x(年)＝100＋(年−最初の年)÷(最後の年−最初の年)×1360（1年だけなら 780）。y(数)＝640−(数−下の端)÷(上の端−下の端)×560。座標は小数1桁。
path：年の順に「M x,y」で始め、次の点を「L x,y」。数の無い点（印）か、前の点との年の間が刻み（cycle。0 なら 1）より長いところで、
  次の数のある点を新しい「M」にする（線でつながない）。dots：数のある点ごとに「M x,y h0」（端の丸い線で点にする）。
x1,y1・x2,y2 は比べる2点、ty は y−40。v1・v2 は DB の文字のまま。p1・p2・first・last は period_label。
```

- [ ] **Step 1: Write the failing tests**（`compare_stat(点の dict, (年1, 年2), *, unit="%", label="年次有給休暇の取得率")` は Task 1 の compare の答えの形（就労条件総合調査・厚生労働省・値の空は印）を作る helper。cycle はその点から本物の survey_cycle（Task 8）で出す（手で渡さない）。ep は SimpleNamespace（episode_id E1・data.stats に uses_api の答え・script にその stat の段落）、ep_file_only は uses_api の無い答え、desc_with・desc_without は ESTAT_API_CREDIT のある・無い kit/description.txt）

```python
def test_kit_lists_each_series_once_with_the_years_read():  # Review Focus 4
    # 答え：hours_fy@1986~2021（compare・社会・人口統計体系・総務省・年度・url https://www.e-stat.go.jp/dbview?sid=0000010113・uses_api）
    # と hours_fy@2021（point）。compare の段落は visual chart
    kit = kit_input(script, resolver, fact_sources={}, credits=[], hashtags=[])
    assert kit.data_sources == ["「社会・人口統計体系」（総務省）1986年度・2021年度　https://www.e-stat.go.jp/dbview?sid=0000010113",
                                "「社会・人口統計体系」（総務省）を加工して作成"]
    assert stat_source({"survey": "社会・人口統計体系", "year": "2021", "period_label": "2021年度"}) == "出典：社会・人口統計体系（2021年度）"
def test_approval_needs_the_estat_credit(tmp_path):
    assert estat_credit_blocker(ep, desc_without) == "説明欄に e-Stat の API のクレジットが無い（koten produce --episode E1 --from kit）"
    assert estat_credit_blocker(ep, desc_with) is None and estat_credit_blocker(ep_file_only, desc_without) is None
def test_line_chart_leaves_gaps_open():
    v = line_chart_values(compare_stat({"2015": "47.6", "2016": "48.7", "2017": "", "2018": "51.1", "2025": "66.9"}, ("2015", "2025"), unit="%"))
    assert v["path"].count("M") == 3  # 2017 の印と、2018→2025 の抜けで切る
    assert (v["v1"], v["v2"], v["p1"], v["p2"]) == ("47.6", "66.9", "2015年", "2025年") and all(80 <= float(v[k]) <= 640 for k in ("y1", "y2"))
    years = [str(y) for y in range(1986, 2022, 5)]
    assert line_chart_values(compare_stat({y: "400" for y in years}, ("1986", "2021")))["path"].count("M") == 1  # survey_cycle は 5
    assert line_chart_values(compare_stat({y: "400" for y in years if y != "2001"}, ("1986", "2021")))["path"].count("M") == 2  # 1回抜けても 5
```
  ほかに：test_api_series_bring_the_estat_credit_and_pass_the_number_check（uses_api の記号のある回の credits に ESTAT_API_CREDIT、ファイルの系列だけなら無し。系列 11 本の行とクレジットの説明欄を build_description → DescriptionError にならず 5000 字まで）、test_card_specs_choose_the_line_chart_for_compare_keys（compare は line_chart、point は chart で stat に period_label）、test_line_chart_page_is_filled_and_escaped（label "<b>" → ページに "&lt;b&gt;"、`'<path class="line" d="M'` がある）。test_templates_load_nothing_from_outside・test_fill_escapes_every_value は登録したテンプレートにもそのまま当たる。

- [ ] **Step 2:** Run `uv run pytest tests/test_media_prepare.py tests/test_visuals.py tests/test_produce.py -v -k "series or estat or years or line_chart"` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。A〜D の stats.csv の行の説明欄の行・NOTICE_CHART・クレジット・chart のカードは今のまま。
- [ ] **Step 4:** Run `uv run pytest tests/test_media_prepare.py tests/test_visuals.py tests/test_publish_kit.py tests/test_produce.py tests/test_estat.py -v` → PASS（Chromium のある環境では render の test も）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：説明欄の系列ごとの出典・加工して作成・e-Stat のクレジットと、比べる組の折れ線のカード"`

2026-11-29 にオーナーが §6.10・§6.11 を承認した。Task 10・11 も行う（Task 9 のあと、Task 12 の前）。

### Task 10: 割合の系列（§6.10。2026-11-29 承認）

前の task はこれに頼らない（R2-22）。

**Files:**
- Modify: `src/koten/stats/series.py`（series_problems の derived の決まり・derive_points）、`src/koten/stats/keys.py`（series_entry の inputs）、`src/koten/plan/storyline.py`（分母を外す）、`src/koten/cli.py:4333-4531`（stats fetch）
- Modify: `src/koten/sources/check.py:286-348`（with_series_data）・`:605-692`、`src/koten/sources/page.html:341-350`（pointTable）、`src/koten/media/prepare.py`（kit_input の加工の行）
- Modify: `docs/decisions.md`（§6.10 の読み方：「割合の系列の入力（分子・分母）は、オーナーが確かめ済みなら並べない（§5.6）」）
- Create: `tests/test_stat_derived.py`、`tests/data/owner_rows_20261129/`（凍らせた写し：b90ddec の版（`git show b90ddec:config/stat_series.csv` などで写す。作業中の台帳からは写さない）の `config/stat_series.csv` の見出しとオーナーの 2 行（lfs_long_hours・anzen_strong_stress）、`config/stat_points.csv` のその 2 系列の点の全部（15 点と 11 点）、`docs/estat/lfs_long_hours.json`（anzen_strong_stress はファイルの系列で docs/estat のファイルが無い））、`tests/owner_rows.py`（OWNER_ROWS・OWNER_SHAS・owner_shas。test_stat_derived.py と test_stat_year_notes.py が import する）
- Data: `docs/research/2026-11-29-source-drafts.json`（series に lfs_long_hours_share）

**Interfaces:**
- Produces:
  - source_kind `derived`、selector `{"numerator": id, "denominator": id, "digits": 0〜3 の整数}`。series_problems：分子・分母が台帳にあり derived でない・別の ID・period_kind と単位（norm_unit）が同じ・estat_api なら statsDataId が同じ。unit は `%`、survey・publisher は分子と同じ、breaks は分子と分母の breaks の before を全部含む、joins は空。docs/estat の表の情報は要らない。
  - `derive_points(s: Series, num: list[Point], den: list[Point], *, fetched_at: str) -> list[Point]`：同じ年で両方に数があり分母が 0 でない年だけ、分子 ÷ 分母 × 100 を Decimal で digits の桁に ROUND_HALF_UP。src_label「{分子の見出しか ID} ÷ {分母の見出しか ID}」、src_unit `%`、part ""、src_sha は 2 つの値の文字の sha256 の頭 16 桁。
  - stats fetch：分子・分母を取ったあと（この回で取らなかった系列は台帳の点）に derived の点を作り、ほかと同じに報告して書く（--check は書かない。derived は e-Stat に聞かない）。
  - `series_entry(…, inputs: dict[str, tuple[bool, str]] | None = None)`（ID → (owner_ok, source_kind)）：derived なら series_ids＝[割合, 分子, 分母]、unchecked は [割合, 分子, 分母] から owner_ok のものを除いたもの（§6.10 の「割合・分子・分母の 3 つの行」を、オーナーが確かめ済みの行は並べない（§5.6）と読む）、uses_api は分子か分母が estat_api。resolve_key は分子・分母の行も SSD から読む。
  - todo（Task 3 の unchecked_parts）：`keys` は記号の系列（StatKey.ident＝割合）にだけ並べる。series にある入力（分子・分母）の keys は [] で、カードは今の1文（series_line）のまま。
  - kit_input：使った derived の系列ごとに「「{survey}」（{publisher}）を加工して作成」を、グラフがあってもなくても1回（Task 9 の加工の行と同じ文・同じ場所。同じ調査と作成機関では2回書かない。§6.10・D-039）。
  - storyline：derived の分母の系列は単独で選ばない（skip_series に無くても）。カード：derived は年ごとに「分子・分母・割合」の表（with_series_data が分子・分母の点を付ける）。

- [ ] **Step 1: Write the failing tests**（`share(digits)` は derived の Series（分子 num・分母 den）、`pts(sid, {年: 値})` は点（"…" は印）。kdb には num（オーナー・estat_api）・den（AI・estat_api）と、その docs/estat/<id>.json、share（点は derive_points で作って stat_points.csv に書く）を足す。tests/owner_rows.py に置く：`OWNER_ROWS = Path(__file__).parent / "data" / "owner_rows_20261129"`、`OWNER_SHAS = {"lfs_long_hours": "5102a8a17e53eefc", "anzen_strong_stress": "a50408e2d06dca8f"}`、`owner_shas(root)` は root/config の 2 つの CSV を新しいコードで読み（parse_series・parse_points）、ID ごとに、その系列の点だけ（db.py:536-546 と同じに series_id で分ける。check_sha は渡した点を全部指紋に入れる）で `check_sha(s, pts, load_meta(meta_dir_for(root / "config"), s.series_id))`。実の台帳の 2 行は、あとの `stats fetch --refresh` で決まりどおりオーナーの確かめが外れることがあるので、sha を守る test は実の台帳を読まない）

```python
def test_share_points_are_decimal_and_half_up():
    got = derive_points(share(digits=1), pts("num", {"2011": "…", "2018": "398", "2025": "253"}), pts("den", {"2011": "…", "2018": "5758", "2025": "5954"}), fetched_at="t")
    assert [(p.period, p.value, p.src_unit) for p in got] == [("2018", "6.9", "%"), ("2025", "4.2", "%")]
    assert derive_points(share(digits=0), pts("num", {"2020": "1"}), pts("den", {"2020": "8"}), fetched_at="t")[0].value == "13"
    assert derive_points(share(digits=1), pts("num", {"2020": "1"}), pts("den", {"2020": "0"}), fetched_at="t") == []
def test_a_share_key_lists_all_three_series(kdb):
    d, _ = resolve_key(kdb.conn, "share@2018~2025")  # 分子はオーナーの行
    assert d["series_ids"] == ["share", "num", "den"] and d["unchecked"] == ["share", "den"] and d["uses_api"]
def test_owner_rows_keep_their_sha_with_derived_rules():  # 凍らせた写しを新しいコードで読む（実の台帳は読まない）
    assert owner_shas(OWNER_ROWS) == OWNER_SHAS
def test_input_cards_keep_their_one_sentence(sconf):  # 台帳に share・num（オーナー）・den。ep は段落 {{stat:share@2018~2025}} の回
    assert unchecked_parts(ep)["series"] == ["share", "den"] and unchecked_parts(ep)["keys"] == {"share": ["share@2018~2025"]}
    todo = {"episode_id": "E1", "series": ["share", "den"], "keys": {"share": ["share@2018~2025"]}}
    items = {it["id"]: it for it in page_items(todo_drafts(drafts, todo, sconf))}
    assert items["share"]["lines"] and items["den"]["lines"] == [] and items["den"]["line"] == den_line  # den_line：今の series_line の1文
def test_a_share_brings_the_processed_line_without_a_chart():
    # 答え：share@2025（point・source_kind derived・労働力調査・総務省）を語りの段落の {{stat:share@2025}} だけで使う（chart の段落は無い）
    kit = kit_input(script, resolver, fact_sources={}, credits=[], hashtags=[])
    assert kit.data_sources.count("「労働力調査」（総務省）を加工して作成") == 1
```
  ほかに：test_derived_rows_follow_the_rules（分母が無い・分子が derived・unit が % でない・breaks が足りない・joins がある → それぞれ問題）・test_storyline_never_picks_a_denominator_alone・test_fetch_writes_the_share_after_its_inputs（tests/test_stats_cli.py の偽の e-Stat）・test_card_shows_numerator_denominator_and_share。

- [ ] **Step 2:** Run `uv run pytest tests/test_stat_derived.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。
- [ ] **Step 4:** Run `uv run pytest tests/test_stat_derived.py tests/test_stat_series.py tests/test_stat_series_db.py tests/test_stats_cli.py tests/test_sources.py tests/test_storyline.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：割合の系列（分子÷分母をプログラムが Decimal で出す。§6.10）"`
- [ ] **Step 6:** 下書き lfs_long_hours_share（分子 lfs_long_hours・分母 lfs_at_work_employees・digits 1・label は Claude の下書き）を docs/research/2026-11-29-source-drafts.json に書き、別の AI の見直し役が label・区切りを確かめ、`uv run koten sources merge --accept-rest` で AI の行として入れて push（`git commit -m "段2：週60時間以上の人の割合の系列を台帳に入れる"`）。Mac の `uv run koten stats fetch` → `uv run koten db init` → push で点ができる。

### Task 11: 年ごとの注（§6.11。2026-11-29 承認）

前の task はこれに頼らない（R2-22）。

**Files:**
- Modify: `src/koten/stats/series.py:29-34`（SERIES_COLUMNS）・`:144-168`（Series）・`:670-692`（parse_series）・`:463` 以下（series_problems）・`:1158-1179`（check_sha）
- Modify: `src/koten/db.py:307-337`（列）・`:380`（_add_missing_columns）・`:482-570`（load_series。行を作る所は :550-564）、`config/stat_series.csv:1`（見出し）
- Modify: `src/koten/script/placeholders.py`（format_stat・format_compare）、`src/koten/stats/keys.py`（series_entry）、`src/koten/plan/storyline.py`（組の P1）
- Modify: `src/koten/sources/check.py:976-1012`（_series_row）・`:1016`（GROWTH_FROM_DRAFT）・`:637-692`（_series_item）、`src/koten/sources/page.html`（cardSeries の注）
- Create: `tests/test_stat_year_notes.py`、`tests/data/owner_rows_20261129/` と `tests/owner_rows.py`（Task 10 と同じ凍らせた写しと helper。Task 10 がまだなら、ここで作る）

**Interfaces:**
- Produces:
  - SERIES_COLUMNS の joins の後に `year_notes`（JSON `[{"year": "YYYY", "note": "…"}]`）。`@dataclass(frozen=True) class YearNote: year: str; note: str`、Series に `year_notes: tuple[YearNote, ...]`。series_problems：空か JSON の配列、year は 4 桁で重ならない、note は空でない・年を入れない（_LABEL_YEAR_RE）・appId なし。
  - check_sha は year_notes があるときだけ入れる（無い系列の sha は今と同じ。R2-22）。SSD の stat_series に `year_notes TEXT`（_add_missing_columns で古い DB にも）。
  - 答え：使う年に注があれば `"year_notes": ["{period_label}は{note}", …]`。format_compare・format_stat は閉じ括弧の終わりに「。」でつなぐ（指数の基準があれば 基準・調査名・注 の順。R2-14）。
  - storyline：組の P1 は、同じ区切りで 5 年以上前の数のある点のうち、注の無いいちばん古い点を先に（無ければ今どおり）。取り込み：AI の行と growth は下書きの year_notes を入れる（GROWTH_FROM_DRAFT に足す）。カードの年ごとの表で、注のある年に注を出す。

- [ ] **Step 1: Write the failing tests**

```python
def test_year_notes_go_inside_the_closing_parentheses(kdb):  # say は Task 1 と同じ
    # kokumin（%・国民生活基礎調査・1995 "52.6"・2025 "55.4"・year_notes [{"year": "1995", "note": "兵庫県を除く"}]）
    assert say("kokumin@1995~2025").endswith("1995年の52.6%から、2025年には55.4%に上がった（国民生活基礎調査。1995年は兵庫県を除く）")
    assert say("kokumin@1995").endswith("は52.6%（国民生活基礎調査、1995年。1995年は兵庫県を除く）")
def test_owner_rows_keep_their_sha_with_year_notes(tmp_path):  # OWNER_ROWS・OWNER_SHAS・owner_shas は tests/owner_rows.py から import（実の台帳は読まない）
    assert owner_shas(OWNER_ROWS) == OWNER_SHAS
    # 写しをもう1つ tmp_path に作り、stat_series.csv の見出しの joins の後に year_notes を足す（2 行の year_notes は空）
    assert owner_shas(copy_with_year_notes_column(OWNER_ROWS, tmp_path)) == OWNER_SHAS
```
  ほかに：test_check_sha_without_year_notes_is_unchanged（test_check_sha_of_a_series_without_joins_is_the_same_as_before と同じ形）・test_year_notes_rules（形・4桁・重なり・空の注・注の中の年）・test_storyline_prefers_a_pair_without_notes（2010 に注・2011 は注なし → 組は 2011~2025）・test_card_shows_the_year_notes。

- [ ] **Step 2:** Run `uv run pytest tests/test_stat_year_notes.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。config/stat_series.csv は見出しだけ足し（どの行も year_notes は空。Task 10 の Step 6 のあとなら 12 行）、test_columns_and_files（列の数 24 → 25）と test_the_repo_ledgers_have_the_current_columns を合わせて直す。
- [ ] **Step 4:** Run `uv run pytest tests/test_stat_year_notes.py tests/test_stat_series.py tests/test_stat_series_db.py tests/test_sources.py tests/test_stat_keys.py tests/test_storyline.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：年ごとの注（year_notes）を比べる文と今の値の文に添える（§6.11）"`
- [ ] **Step 6:** kokumin_seikatsu_kurushii の注（1995 兵庫県を除く・2011 岩手県・宮城県・福島県を除く・2012 福島県を除く・2016 熊本県を除く。行の note の「CSV の注1〜4」から）を下書きにし、見直し役が確かめて `sources merge --accept-rest`（AI の行）→ push。anzen_strong_stress（オーナーの行）の 2013 の注は、足すとオーナーの確かめが外れるので足さず、オーナーに聞く。

### Task 12: 文書と受け入れ（§6.8・§9・§10）

**Files:**
- Modify: `CLAUDE.md`（よく使うコマンドの plan の行：`--format` を省くと settings の episode.default_format（S）。統計の流れ・物語・対処法の枠を出す）
- Modify: `docs/SPEC.md` §4 の流れ・§5 の formats（形式 S：統計 → 物語 → 対処法）・§7（episodes.format に S）・§11（settings の [episode] default_format・[retrieve] story_*・[recency] stat_episodes・[storyline] skip_series、CLI の plan）。§2 の番組の説明の言い換えは段3b（§8.1）
- Modify: `docs/decisions.md`（状況の表の「統計から考える回（形式 S）段2 形式 S の企画」の行（計画のときに足した）を、作ったものと受け入れの条件（設計 §6.8）に書き直す。末尾に「2026-11-29 段2 形式 S の企画で決めたこと」として R2-1〜R2-26 を日本語で）

- [ ] **Step 1:** 文書を書く。
- [ ] **Step 2:** Run `uv run pytest -q` → 失敗 0（1674 件より減らない）。Run `uv run ruff check .` → All checks passed。
- [ ] **Step 3:** Commit と push：`git commit -m "段2 形式 S の企画：手順と記録"` → `git push -u origin claude/koten-pipeline-m0-m1`。
- [ ] **Step 4:** オーナーに Mac のコマンドを渡す（受け入れは Mac。索引・悩み・SSD・e5・Ollama があるため。R2-23）：

```sh
git pull
uv sync --extra ml
uv run koten db init
uv run koten findings build
for w in W0007 W0005 W0009 W0013 W0008; do uv run koten plan --worry $w --format S --dry-run --force; done
```
  悩みは W0007 と、W0005（休日も仕事のことが頭から離れない）・W0009（職場の人間関係がつらい）・W0013（将来が不安で何も手につかない）・W0008（仕事でミスをして上司に叱られ、引きずっている）（ID は config/worries_seed.csv の順）。どの回にもその悩みのテーマが出る（作れた回は見出しの行の「テーマ」、作れなかった回は「統計が足りない（…テーマ：…）」）。受け入れは W0007 と、Step 5 を満たすほかの 2 つ。「統計が足りない」と出た悩みは数えないだけ。--force は 30 日の間隔のため（W0007・W0008・W0013 は 2026-12-24 ごろまで要る）。dry-run は何も保存しない。
- [ ] **Step 5:** 出力で確かめること（W0007 を含む 3 つ）：見出しの行に「（保存していません） 形式S 統計から考える」／「統計の数字 N 個（今の値 a・昔と比べる組 b）」で N が 5 以上／項目ごとに記号・期（年度の系列は「年度」）・組の動きの言葉・理由／ch3 story に作品1つ（理由つき。2つ目があれば story_short）／「対処法：考え方 …／習慣 …」の行／「選び役の入力 n トークン」の n がどの悩みも 3072 以下／受け入れに数える 3 つの回には「作れません」が出ない（数えない悩みには「形式S は作れません：統計が足りない（…）」が出てよい）。W0007 なら、組に lfs_long_hours@2018~2025（2018年→2025年 減った・オーナーが確かめた）、習慣の枠に FN-detachment-offhours-2017（関係を調べた研究）、考え方の枠は語り手の提案になるはず。数字が 5 個に届かない悩みは「統計が足りない」で作られないので数えない（将来への不安の W0013「将来が不安で何も手につかない」は 5〜6 個の見込み）。オーナーが貼った出力で合格を決め、decisions.md の状況の表に書いて push（`git commit -m "段2 形式 S の企画：受け入れの合格を記録する"`）。
