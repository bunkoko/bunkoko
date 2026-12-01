# 段2 形式 S の企画 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 悩みから統計の流れ（今の値と、昔と比べる2点の組）を選び、的の一覧（config/coping_targets.yaml。オーナーが一度確かめた文）から回の問いと答えを写し、同じ状態を描いた物語1つ（この場面が見せること）・「今の働く人では」の章・対処法の組（なぜ・試した・違う結果）を付けた形式 S の企画（plan_json 1.4）を `koten plan --format S --dry-run` で出し、その統計の記号を台本・承認・確かめのページ・説明欄・カードが同じ答えで扱えるようにする。

**Architecture:** 統計の記号（`<stat_id>`・`<series_id>@<年>`・`<series_id>@<年1>~<年2>`）は新しい src/koten/stats/keys.py が読む。答えは純粋な関数 `series_entry` が作り、SSD（Mac の企画・台本）も CSV（クラウドの確かめのページ）も同じ関数を通す。文は placeholders.py の format_stat・format_compare がコードで書く。企画は「統計 → 的と研究 → 物語」の順（2026-11-30 オーナー：提案 1 章）：plan/storyline.py（コードだけ）が統計の流れと数の無い要約（brief）を作り、新しい plan/targets.py が的の一覧から回の的・問い・答え・提案を選び、研究の台帳の新しい列（use・approach・target）で対処法の組と「今の働く人では」の研究を選ぶ。最後に brief と的の文で物語を探し、新しいプロンプトの選び役に1つ選ばせる（「この場面が見せること」はコードが確かめる）。A〜D の企画は今のまま（版 1.3。台本の G1 の新しい止めは A〜D にも当たる。R2-42）。

**Tech Stack:** Python 3.12・sqlite3・typer・pytest・Playwright（確かめのページとカード）。依存は足さない。

**Spec:** docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md（段2 は §6。§2・§3・§5.10・§5.12・§6.1〜§6.12・§9・§10・§13 が当たる。§6.10・§6.11 は 2026-11-29 にオーナーが承認）。2026-11-30 の作り直しは docs/superpowers/specs/2026-11-30-story-and-coping-proposal.md（以下「提案」。決め ①〜④ はすべて a）で、オーナーの決めは docs/decisions.md の「2026-11-29 骨子へのオーナーの意見」と「2026-11-30 オーナーに聞いていること（9つ…）」の結果（1a 2a 3a 4a 5a 6b 7a 8b 9b）と、「2026-12-01 オーナーの案「物語を最後のまとめに入れる」（決まり：a）」（a と語りの書き分け。R2-43・R2-44）。どれも設計 §13 にまとめてある。段1 の決めと持ち越しは docs/superpowers/plans/2026-11-26-stage1-ledger.md（末尾の「段2 に持ち越すもの」と parked の行）。

**この計画に入れないもの：** §7（あらすじ・人物の状況・背景の事実。段3a）と §8（script_v6・judge_v5・である調・章ごとの書き方。段3b）。S の章を台本に書く所（writer の ROLE_NAMES・ROLE_GUIDE、判定役の見せ方、§8.3 の物語の章での統計の置き直し）も段3。2026-11-30 の作り直しのうち、回の筋の文（問い・答え・提案・確かめ方・区切りの一文）を台本に差し込む記号とその検査（§8.3〜§8.5：記号の数と場所・数のあいだの言葉・眠りの言葉・足した効き目の言葉・研究が物語を確かめたと言う文）、研究の強さを台本の `{{finding_src:…}}` に入れる所、G7 の章の範囲の tested_sec・bare_sec（media/prepare.py の chapter_ranges）、スマホの「的」と「この回の筋」のカードと承認の止め（§6.12 の回ごとの確かめ・§7.3）、`script --show` と review.html の筋、企画の thesis.sha を台本のときに今の target_sha と比べて知らせる所（EpisodeData。§6.7 の「台本のときに sha が変わっていれば知らせる」。Claude の判断：S の台本を書くのが段3 のため）も段3。段2 で作るのは、的の一覧の読み込みと確かめ・企画・dry-run の4行・`koten targets`（一覧を見る・オーナーが確かめた印を付ける）まで。「誰に向くか」（同じ手を試して結果が違った研究）の台帳での結び方も入れない（当たる行が無い。§6.6）。段2 の受け入れは `plan --dry-run` と、保存した S の企画を EpisodeData が読めること（R2-26）。自動の企画で上位5件より先の悩みを探すこと、段1 の parked で「あとで見る」とした行（flush の get→set、抜き出しの括弧、年のセルの年度の字、ページが受けて取り込みが断る label の直し、M4 の秘密の経路のテスト）も入れない。ほかのテーマの系列の下書き（§5.12 の決めで行う）は段2 と並べる別の作業。

## Global Constraints

- file:line の行番号は、計画を書いたとき（3d60c33）のもの。前の task の変更で動く（例：Task 8 の check.py の todo_drafts は、Task 3 のあとでは別の行になる）ので、関数・定数の名前で探す。
- 企画の版：A〜D は `PLAN_SCHEMA_VERSION = "1.3"` のまま、S は新しい `PLAN_SCHEMA_VERSION_S = "1.4"`。refresh_facts は、S の企画に PLAN_SCHEMA_VERSION_S、ほかは今どおり PLAN_SCHEMA_VERSION を書く（planner.py:901 の行は消さない。1.0〜1.2 の古い企画に facts attach で事実を付けると、今どおり 1.3 に上がる）。1.3 を確かめる今のテスト（test_plan.py:91・test_facts.py:302・test_script_refs.py:184・:365）は変えない（R2-1）。
- 形式の文字は A・B・C・D・S だけ。ほかは PlanError（D に回さない。R2-2）。自動の企画の形式は settings の `[episode] default_format`（config/settings.toml は `"S"`）、鍵が無ければ今の A〜D の回し方（テストの settings には無い。R2-3）。
- S の章の順は opening・stats_now・stats_past・study（研究があるときだけ）・coping・story（物語で振り返る（まとめ））・ending。summary の章は無く、人の一言の枠（human_take）は story の章（2026-12-01 オーナー：a。human_take の置き場所は Claude の判断。R2-43）。1 回は 720 秒（EPISODE_TOTAL_SEC）。stats_now＋stats_past の秒 ≥ story の秒（§6.1。story は事実が付いても 200 秒までで、統計の 2 章の下の端の和 270 秒より短い）。720 秒に届かない分と丸めの差は統計の 2 章に回す（R2-38）。
- 統計の数字の個数＝今の値の数＋昔と比べる組の数×2（組は 2 つの年の数字。設計 §2 の数え方）。既定は組 2・今の値 3（7 個）。最大（組 3・今の値 4）は片方が足りずに 7 個に届かないときだけ。最低は 5 個で、組 1 つ以上・今の値 2 つ以上（2026-11-29 オーナー：案C。統計の 2 章の 4 分半〜6 分半を、1 つ 1 分以内で話せる数）。足りなければ PlanError「統計が足りない」で CLI は次の悩みへ（R2-4）。
- 「6 年以内」＝最新の年 ≥ 企画の now の年 − 6。昔の点は最新の点の 5 年以上前（R2-5）。調査ごとの上限（組 1・今の値 2）は norm_survey の名前で、2 つの台帳をまたいで数える（R2-6）。
- 数は series.to_decimal か value_num で読み、文と画面は value の文字のまま（段1 の持ち越し・R6）。Decimal(value) にも float にも直接しない。
- LLM に数・年・増え方を書かせない。brief に値・期（年・年度）を入れない（R2-9）。比べる文はコードが書く（§6.3）。続く動き（増え続け・年々）は trend_ok の隣だけ（D-035）。
- 回の問い・答え・提案・確かめ方の文は、的の一覧（config/coping_targets.yaml。Claude の下書き → オーナーが一度確かめる）からコードが写す。手元の AI（言い換え・選び役）にも台本の AI にも書かせない・言い換えさせない。`--question` は一覧の中から選ぶだけ（2026-11-30 オーナー：1a・2a。R2-29・R2-30）。
- 物語は 1 回 1 つで、回の最後の「物語で振り返る（まとめ）」の章（2026-11-29 オーナー・2026-12-01 オーナー：a。R2-27・R2-43）。物語の検索（言い換え）に渡すのは悩み・brief・的の文だけ、選び役に渡すのはそれと答えの一文（的の一覧の answer）だけで、研究の一文はどちらにも渡さない（R2-28・R2-45）。「この場面が見せること」（この回の問いと答えに重なる、場面が見せること。R2-45）は 60 字まで、数・年・増え方・研究の言葉・作者のねらい・除外カテゴリの言葉はコードが止める（R2-35）。選び役の候補は 6、S の選び役のプロンプトは 3,500 字まで（候補の行はどれも前120・後60 のまま。超えるときは最後の候補を外して測り直す。2026-12-01 裁き R6-0）、[llm.retrieve] num_ctx は 4096 のまま（R2-10）。プロンプトは新しいファイル（prompts/story_query_v1.md・story_select_v1.md）で、今のものは書き換えない（§3・R2-25）。
- 検索と企画で HDD を読まない（SSD だけ）。外へのアクセスは net.py。権利判定（license.py）・G1 の「統計の隣だけ」・除外カテゴリを緩めない。
- 形式 S で研究の一文を渡す章は study（今の働く人では）と coping だけ（2026-11-30 オーナー：提案 6 章。R2-11）。study と coping で使う研究は target が回の的の鍵で、臨床の言葉に当たらない（R2-19・R2-31・R2-32）。
- 臨床の言葉：患者・診断・うつ病・治療・服薬・薬物療法・臨床・patient・clinical・diagnos・depress・therapy と blocked_keywords.yaml。treatment・健康は入れない（R2-19）。
- e-Stat の API のクレジットは estat.ESTAT_API_CREDIT「このサービスは、政府統計総合窓口(e-Stat)のAPI機能を使用していますが、サービスの内容は国によって保証されたものではありません。」。グラフは「「調査名」（作成機関）を加工して作成」。説明欄は 5,000 字まで・調査の数値を書かない（D-036）。
- カードのテンプレートに http・`<script`・`url(` を入れない。差し込みは fill()（全部エスケープ）だけ。
- config/stats.csv・load_stats・stats 表・53 行は変えない（段1）。stat_series.csv は手で書かない（sources merge・stats hold・stats fetch）。台帳にある series_id の選び方は変えない（R21）。KOTEN_ESTAT_APPID の値はどこにも出さない。
- オーナーが確かめた 2 行の checked_sha（lfs_long_hours 5102a8a17e53eefc・anzen_strong_stress a50408e2d06dca8f）を外さない（コードの変更でも、注・say の取り込みでも外さない。オーナーの行の注・say は下書きに書き、確かめのページでオーナーがカードを押したときだけ台帳に入る。押すことが確かめ直しになり、押すまでは前の行のまま。§5.12・R2-34）。新しい欄は、あるときだけ check_sha に入れる（R2-22。区切りの say・年ごとの注の from も同じ。R2-34・R2-40）。
- 文書・メッセージ・コメントは日本語。報告は「やったこと」「わかったこと／問題」「次にやること」。今のテストは 1674 件（段1 の最後：1673 passed, 1 skipped）。どの task の後も失敗 0・減らない。

## Review Focus

1. 企画のあとで `stats fetch --refresh` → `db init` があり、S の回の数が変わった・区切りが増えた → 数だけなら「企画のあとで統計の文が変わった（今の文を使う）」の注意（承認は止めない）、比べられなくなった記号は止める（Task 2 の test_a_changed_number_warns_and_a_new_break_blocks）。
2. 台本を書く LLM が記号を崩す（`〜`・`～`・空白・章に渡していない記号）→ 近い別の数にならず、EpisodeData と G1 が止める（Task 2 の test_loose_keys_never_resolve）。
3. 既定が S の自動の企画で、上位5件の悩みのテーマに系列か的が無い → 悩みごとに「統計が足りない」か「的が無い」と出して次へ進み、全部だめなら選び方の案内つきで止まる（Task 7 の test_cli_auto_s_moves_on_when_stats_are_short・test_cli_auto_s_moves_on_when_a_target_is_missing）。
4. 年度の系列（社会・人口統計体系の 1986年度・2021年度）→ 説明欄の行とカードの出典でも「年度」のまま（Task 9 の test_kit_lists_each_series_once_with_the_years_read）。
5. 取り直しで数だけが変わり、選ぶ系列と的は同じ → brief と的の文が同じで、物語の検索の控え（query_cache の `story:<brief と的の文の sha>`）をそのまま使う（Task 5 の test_brief_is_the_same_when_only_numbers_change・Task 6 の test_story_query_is_cached_by_brief_and_target）。

## 決め（tasks はこの番号で引く。オーナーの決めは日付つき（2026-11-26・2026-11-29・2026-11-30・2026-12-01 オーナー）、ほかは Claude の判断。Task 12 で decisions.md に写す）

- R2-1 版（Claude の判断）：A〜D は 1.3、S は 1.4（別の定数）。refresh_facts は、S の企画に 1.4、ほかは今どおり 1.3 を書く（planner.py:901 の行は消さない。1.0〜1.2 の古い企画に事実を付け直すと、今どおり 1.3 に上がる。2026-11-30 に「各企画の版を残す」から直した）。R2-2 経路（Claude の判断）：S は `_plan_s`、ほかの文字は PlanError。R2-3 既定の形式（形式の数の決まりを中身の変化で置き換えるのは 2026-11-26 オーナー：Q5 の a。自動の企画を S にするのは Claude の判断（設計 §6.1。2026-11-26 オーナーの Q5 の a は、この前提で聞いた問いへの答え）。`--theme`・`--work` のときの回し方は Claude の判断）：上のとおり。`--format` が無く `--theme` か `--work` があるときは、今の A〜D の回し方（allowed_formats）。S のときは同じ形式の決まり（allowed_formats）を使わない（§6.9）。`--format A〜D` は今どおり。
- R2-4 数え方（2026-11-29 オーナー：案C）・R2-5 6 年（Claude の判断。設計 §6.4）：上のとおり。R2-6 調査の名前（Claude の判断）：NFKC → 終わりの `（…）`・`(…)` を外す → 空白を除く。stats.csv の行は、選んだ系列の記号と同じ調査・同じ年なら飛ばす（anzen_r7_amount と anzen_stress_workload@2025 のような同じ数）。
- R2-7 最近（Claude の判断）：直近 5 回の plan_json（1.4 の stats と chapters[].stat_ids）を parse_key で読み、その系列は後ろに回す（外さない。新しい表は作らない）。R2-8 分母（Claude の判断）：storyline は割合の分母を単独で選ばない。§6.10 の前は settings `[storyline] skip_series`（config は `["lfs_at_work_employees"]`）、§6.10 のあとは割合の系列の分母も外す。
- R2-9 brief（Claude の判断）：値・期・年／年度の字なし。label は最後の「のうち、」より後ろ・80 字まで。brief は 500 字まで（2026-11-30 に 600 から直した。選び役に的の文を渡す分を空ける）。R2-10 選び役（Claude の判断：num_ctx 4096 のまま 3,500 字に収める）：候補 6、1 行は一節 120 字・要旨 60 字・前 120 字・後 60 字（SSD の context_text から。canon は無し）・題は先頭の 20 字・author_label は先頭の 12 字・章は short_section（31 字まで）（2026-11-30 に題と著者の上限を足した）。user に「この回で考える状態：{的の文}」（40 字まで）と、2026-12-01 からその次の行に「この回の答え：{答え}」（40 字まで。R2-45）。system は rules を入れて 400 字まで。story_pick は送る前に len(system)+len(user) を測り、3,500 字を超えれば、後ろの候補から 1 つずつ「｜後：」を外し、全部外しても超えれば後ろの候補から 1 つずつ「｜前：」を 60 字にし、それでも超えれば最後の候補を外す（収まるまで。2026-11-30 に足した。brief 500 字・的の文 40 字のとき、題 10 字・著者 3 字・章 3 字の 6 件でも ID が 19 字（aozora:000783#12/q1 の形）なら 3,502 字、題 30 字・著者 15 字・章 31 字なら 3,800 字ほどになり、超えると Ollama がプロンプトの頭（system の決まり）を切るため。設計 §6.5 の前 120 字・後 60 字は、収まるときの形。2026-12-01 に答えの行（改行と「この回の答え：」と答えで 48 字まで）を足したので、どれも 48 字まで長くなる。収める決まりは同じ。R2-45）。
- R2-11 研究（2026-11-30 オーナー：提案 6 章で直した。run.py と finding_ids の作りは Claude の判断）：形式 S で研究の一文を渡す章は study と coping だけ（統計の 2 章・物語で振り返る（まとめ）・はじめ・おわりには渡さない。前の「統計の 2 章に association 1 件まで」はやめた）。study は R2-32、coping は R2-31。A〜D の take_findings は今のまま。run.py の S の許す章は study と coping。coping の ID（basis の why・tested）も chapters[].finding_ids に入れる。R2-12 trend（Claude の判断。D-035 のまま）：point の記号は持たない。compare は trend_ok で、2 つの年が trend_from〜trend_to の中のときだけ。R2-13 stale（Claude の判断）：storyline は外す。resolve_key は断らず注を足す。
- R2-14 比べる文（動きの言葉をコードが書くのは 2026-11-26 オーナー：Q1 の a。文の形は Claude の判断）：`{label}は、{期1}の{値1}{単位}から、{期2}には{値2}{単位}に{動き}（{調査名}）`。変わらなかったときは `{label}は、{期1}の{値1}{単位}から、{期2}も{値2}{単位}で、変わらなかった（{調査名}）`（2 つの年と数は並べたまま。Q1 の a。Claude の判断として D-041 でオーナーに見せる）。動き：単位に % かポイント、または label（終わりの （…） を外す）が「割合」「率」で終わる → 上がった・下がった、ほかは 増えた・減った、Decimal で同じなら 変わらなかった。単位が「指数」で始まれば値に単位を付けず、基準の括弧を閉じ括弧の頭へ（「…2018年の96.6から、2025年には106.8に増えた（2020年平均＝100。毎月勤労統計調査）」）。year_notes（§6.11）は閉じ括弧の中に「。1995年は兵庫県を除く」。
- R2-15 期（Claude の判断）：format_stat・カードの stat_source・説明欄は系列の period_label。stats.csv の行は「年」のまま。R2-16 承認と todo（Claude の判断）：unchecked_sources は owner_ok でない系列の ID を返し、sources todo は todo の "series" に書く（割合は割合と分子・分母）。承認は確かめるまで止まる。
- R2-17 段3a の欄（Claude の判断）：synopsis_ids・scene_ids は []。あらすじの表が無いうちは安全の除外は何もしない。R2-18 研究のデータ（use・approach の分け方は Claude の判断。設計 §6.6）：FN-anger-reappraisal-2019 → intervention・mindset、FN-detachment-offhours-2017 → association・routine、ほか → association・空。target は FN-detachment-demands-2017・FN-detachment-offhours-2017 に after_work_mind（設計 §6.12 の例の鍵）、ほかは空（的を足すときに付ける。2026-11-30 オーナー：提案 6 章）。text_sha は今のまま。R2-19 臨床の除外（臨床の研究を使わないのは SPEC の決まり。言葉の並びと当てる欄は Claude の判断）：上の言葉を population_ja・title・claim_ja に当て、当たる行は study にも coping にも使わず（association も。§6.6）、intervention にも target 付きにもできない。
- R2-20 段1 の持ち越しは 1 つの task（Task 8。Claude の判断）。R2-21 説明欄とグラフ（§5.10）は Task 9（Claude の判断）。R2-22 §6.10・§6.11 はそれぞれ最後のほうの task（中身は 2026-11-29 にオーナーが承認。task の順は Claude の判断）。前の task は頼らない。R2-23 受け入れは Mac（Claude の判断）。CI は合成のデータ、実の台帳のゆるい test は 1 つ（sha を守る確かめは別）。R2-24 テストのデータ（Claude の判断）：系列は tests/test_stat_series_db.py の作り方、FakePlanLLM は S を覚えるが A〜D の出力は変えない、近さは Planner.encoder と cfg.query_prefix（テストは HashEncoder）で同点を分けるだけ。的の一覧は tests/s_fixture.py の write_targets で tmp の config に書く（s_env は DEFAULT_CONFIG_DIR の写し（tmp_path / "repo" / "config"。隣の tmp_path / "repo" / "prompts" に prompts の写し）を config_dir にする。統計の系列は load_s が tmp_path / "series" に書くので、同じ tmp_path でもぶつからない）。R2-25 transform_query と llm_select はキーワード引数で広げる（Claude の判断）。R2-26 §7・§8 は段3（Claude の判断。設計 §4 の段の分け方）。
- R2-27〜R2-41 は 2026-11-30 の作り直し（提案・1a〜9b）で足した決め（R2-42 は計画の見直しで足した。R2-43〜R2-46 は 2026-12-01 の決め（物語を最後のまとめの章に・語りの書き分け）で足した）。R2-27 物語は 1 つ（2026-11-29 オーナー。関数と偽の LLM の直し方は Claude の判断）：story_short の章をやめ、S の passages は {1, 1}。物語の章は、2026-12-01 から回の最後の「物語で振り返る（まとめ）」の章（2026-12-01 オーナー：a。章の順と秒は R2-43）。選び役は 1 つだけ選ぶ（rules は「- 1つだけ選ぶ」）。Planner.story_picks は story_pick（選び 1 つと by_llm を返す）にする。FakePlanLLM の story_picks を消す。試しは物語 1 つだけ（parametrize [1, 2] はやめる）。R2-28 決める順（2026-11-30 オーナー：提案 1 章。控えの鍵は Claude の判断）：統計の流れ（choose）→ 的（choose_target）→ 研究（coping_basis・study_findings）→ 物語（story_queries・story_pick）。物語の検索と選び役には悩み・brief・的の文を渡し、研究の一文は渡さない（物語の章に研究の言葉が入らないように）。物語の検索の控えの鍵は `story:{text_sha(brief + "\n" + 的の文)}`。2026-12-01：決める順（統計 → 的と研究 → 物語）は、物語の章が回の最後になってもこのまま。選び役には答えの一文も渡し、言い換えと控えの鍵は変えない（R2-45）。
- R2-29 的の一覧（一覧から写すのは 2026-11-30 オーナー：1a・2a。§6.12。決まりの細かい所は Claude の判断）：config/coping_targets.yaml（Git）。形は §6.12 の例のまま（頭に howto_forms 3 つ、targets の行ごとに id・target・themes・study_heading・questions・answer・proposal {why・untested・tested [{finding・text}]}・howto_note・checked_by・checked_at・checked_sha）。checked_by・checked_at・checked_sha の 3 つの鍵は、write_targets も実の一覧もいつも書き（空なら ''）、read_targets は無い鍵を '' と読む（§6.12 の例は checked_by の行だけ）。読み込み（read_targets）は全部か何もしないか。決まり：id は `[a-z][a-z0-9_]*`（英小文字で始める。数字だけの id だと `--question 3` が言い回しの番号か的の鍵か決まらないので、2026-11-30 に `[a-z0-9_]+` から直した。Claude の判断。設計 §6.12 も直した）で重ならない／themes は themes.yaml の 1〜3 個／questions はちょうど 3 つで first・second がそろう／howto_forms はちょうど 3 つで `{howto_note}` が 1 つずつ／target・問いの文・answer は 40 字まで、提案（untested・tested の text）は 80 字まで、howto_note は 30 字まで、howto_forms は `{howto_note}` を除いて 60 字まで、study_heading は 15 字まで（Claude の判断：選び役のプロンプトと見出しに収め、§6.12 の例が入る長さ）／文の終わりの「。」は外して読む／どの文にも、数字（算用数字・元号・「〇十年」）・移り変わりの言葉（増え・減っ・減り・減る・多くなっ・少なくなっ・高まっ・深まっ・上がっ・下がっ・昔より・年前・年々・この数十年）・効き目の言葉（効果・効く・効き・改善・解消・治る・治す・予防・楽になる・軽くなる・眠れる・消える・前向きになる と、2026-11-30 に足した 区切れる・手を離せる・頭から離れる・気にならなくなる・切り替えられる・置いて帰れる）・研究と調査の言葉（研究・調査・実験・論文・データ・専門家・統計・分析・科学・学者・医師）・除外カテゴリの言葉（blocked_keywords.yaml）・人名の表の名前（SSD の persons。length ≥ 3。data.py:126 と同じ。SSD があるときだけ）が無く、です・ますで終わらない（Claude の判断：台本の検査が止める言葉を、読み込みで先に止める。§6.12）／why は研究の台帳（config/findings.csv）の行で use association・target がこの鍵（台帳にこの的の association の行があれば空にできない）／tested の finding は use intervention・target がこの鍵／untested はいつも要る（Claude の判断：研究なしの対処法でも提案を一覧から写すため）。sha（target_sha）は鍵と文全部と howto_forms から作る（形を直すと全部の行を確かめ直す。Claude の判断）。owner_ok は checked_by がオーナーで checked_sha が今の sha のとき。オーナーがまだ確かめていない行も企画には使い、dry-run に注を出す（止めるのは段3 の承認）。
- R2-30 的の選び方と回し方（Claude の判断。§6.12・§6.9）：悩みのテーマ（q.themes の順）と themes が重なる的を、(テーマの順位, 最近の 5 回の企画で使った, 研究の段, 鍵) の順で 1 つ（研究で支えられる回を先に）。研究の段は一覧の欄ではなく、台帳を見る `coping_basis(conn, t, blocked=blocked)` の答えで決める：tested が None でなければ 0、why だけなら 1、どちらも None なら 2（§6.12 の「台帳に試した研究がある的」）。問いの言い回しは、同じ的を使った回（取り消した回を除く）の数 % 3 + 1 番目。確かめ方の形は、的を使った回（どの的でも）の数 % 3 + 1 番目。`--question` が数字だけ（`[0-9]+`）なら言い回しの番号（的は選び方のまま）、`[a-z][a-z0-9_]*` なら的の鍵（言い回しは回し方のまま。R2-29 の id の形なので、2 つの形は重ならない）。1〜3 でない数字・一覧に無い鍵（どちらの形でもない文字も）・悩みのテーマと重ならない的は PlanError（文にそれぞれ「1〜3」「一覧に無い」「テーマ」）。形式 S のほかに `--question` を付けたら PlanError「--question は形式 S だけ」。合う的が無ければ NoTargetError（PlanError の子）「的が無い（テーマ：{…}。問いは「{悩み}とき、何ができるのか」になる。Claude が config/coping_targets.yaml に的を下書きし、オーナーが確かめてから作る）」で、保存しない（Claude の判断：答えと提案の文を AI に書かせないため。§6.12）。自動の企画は次の悩みへ進む。
- R2-31 対処法の組（2026-11-30 オーナー：提案 3 章・2a。§6.6。選ぶ順と注の文は Claude の判断）：使う台帳の行は usable=1・target が的の鍵・clinical_hit が無いものだけ。why＝一覧の proposal.why（その行が use association で使えるときだけ。使えなければ None と注「なぜの研究 {ID} が使えない（台帳で使える行でない）」）。tested＝同じ的の intervention の行のうち、一覧の tested に組の提案がある行を、status verified が先 → finding_id の順で 1 つ（§6.6 の Claude の判断）。組の提案がある行が無ければ None で、intervention の行があれば注「的の一覧に、この試した研究の提案が無い（{ID}）」、無ければ注「試した研究なし」。differs はいつも None（台帳での結び方を、当たる行を足すときに決める。§6.6）。提案の文は、tested の組の text か untested。why も tested も無ければ研究なしの対処法（bare_sec）で、study の章も作らない（Claude の判断：提案のもとの研究が無いまま、関係の研究だけを先に読まないため）。
- R2-32 「今の働く人では」の章（role study。§6.1・§6.6。章を作るのは 2026-11-30 オーナー：提案 6 章、選ぶ順は Claude の判断）：同じ的の association の行のうち why・tested に使っていないものを、(最近の 5 回の企画で使った, status verified でない, finding_id) の順で 2 件まで（Claude の判断：オーナーが確かめた行を先に）。0 件なら章を作らない。章の heading に的の study_heading。R2-33 研究の強さ（§6.6。言い方は Claude の判断）：`strength_label(row)`。形式 S の dry-run と、段3 の `{{finding_src:…}}` の言い方。A〜D の source_label と text_sha は変えない。言い方（Claude の判断：設計の 2 つの例に合わせた）：association × meta_analysis「{who}による、関係を調べた多くの研究をまとめた分析（{year}年）」・association × survey「{who}の、関係を調べた調査（{year}年）」・association × longitudinal「{who}の、同じ人を長く追いかけて関係を調べた調査（{year}年）」・intervention × experiment「{who}が、組に分けて試した実験（{year}年）」・intervention × field_experiment「{who}が、職場などで組に分けて試した実験（{year}年）」・intervention × meta_analysis「{who}による、試した研究を多くまとめた分析（{year}年）」・ほかは source_label と同じ（who は affiliation_ja か authors_ja）。
- R2-34 区切りの一文（§6.4。一文を添えるのは 2026-11-30 オーナー：提案 2 章。say の形と付ける系列は Claude の判断）：breaks の項目に任意の `say`（30 字まで・「た」で終わる・数字と「。」を入れない。Claude の判断：「{say}ので」に入る形）。check_sha は say があるときだけ入れる（say の無い系列の sha は今のまま）。今の値の系列の点が、最新の区切りの中にその点より 5 年以上前の数のある点を持たず、その区切りが breaks で始まるとき（区切りの最初の点の年を y0、その前の点の年を y−（無ければ無し）として、y− < before ≤ y0 の breaks がある。2 つあれば新しいほう）、Item に break_year（before の period_label）と break_say（say か「調べ方が変わった」）。区切りが見出しの変化（R32）だけなら付けない（Claude の判断：言える区切りが台帳に無い）。文は「この数は、{break_year}の調査で{break_say}ので、それより前の年とは比べない」。同じ調査・同じ break_year・同じ break_say の今の値が 2 つ以上なら 1 文で「この{n}つの数は、…」（どれも単位が % かポイントか、label の終わりが「割合」「率」なら「この{n}つの割合は、…」。n は算用数字）。オーナーの行（lfs_long_hours・anzen_strong_stress）にも say を足す。オーナーの行は取り込み（--accept-rest）では書き換わらない（check.py の series_owner_kept。段1 の決まり）。そのため、オーナーの行の変更（§5.12 の注（7a・5a。R2-39）・say（Task 5 の Step 6）・anzen_strong_stress の 2013 年の注（Task 11 の Step 6））は 1 つの下書きにまとめ、確かめのページにその行のカードを出し、オーナーが押したときだけ台帳に入れる（押すことが確かめ直しになる。押すまでは前の行のまま。カードは 1 枚につき 1 度だけ。Claude の判断）。まとめるのは Task 11 の Step 6。docs/decisions.md に「{その日} オーナーに知らせること」の節を日付つきで作り、足したものと押してほしいカードを、問いではなく知らせとして書く。
- R2-35 「この場面が見せること」（§6.5。返させてコードが確かめるのは 2026-11-30 オーナー：提案 1 章。止める言葉の並びは Claude の判断）：選び役は shows を返す。`shows_problem(text, *, blocked)` が止める：空・60 字を超える・数字（算用数字・元号・「〇十年」）・移り変わりの言葉・研究と調査の言葉（R2-29 と同じ並び）・作者のねらいの言葉（作者・著者・ねらい・狙い・意図・伝えたかった・描きたかった・訴え・込め・見抜）・除外カテゴリの言葉（blocked_keywords.yaml を keyword_block で。2026-11-30 に足した。Claude の判断：shows は段3 で台本の書き手に渡るので、R2-29 の的の文と同じに見る。設計 §6.5 も直した）。止めたら check が断りの文を返し、llm_select が同じプロンプトで聞き直す（今の llm_select のまま 3 回まで。断りの文は LLM に渡らないので、止める主な言葉はプロンプトの reason と shows の行に書いておく。Task 6 のプロンプト）。だめなら検索の 1 位を使い、shows は空、注「物語の当たりが弱い（…）」（物語を外す形にはしない。提案 1 章）。
- R2-36 作品の終わり（§6.5。Claude の判断：狭く取る。結末を言わないためなので、筋のある小説だけ）：`koten index build` が HDD の chunks（chunk_id・work_id・seq・section の 4 列だけ）から、候補の行に ending を付ける。小説（ndc_codes の 1 つ目が 9x3）でチャンクが 3 つ以上の作品だけ、チャンクの数を N として、section が 2 つ以上あり、最後の section のチャンクが max(1, N // 5) 以下ならその section、ほかは seq が N − max(1, N // 10) より大きいチャンク。ほかの作品（短い詩や随筆を外さないため）・古典（canon）・HDD に chunks の無い作品は False。物語の検索だけ Filter(exclude_ending=True)。R2-37 物語の種類（§6.5・§6.9。Claude の判断：分け方）：`story_kind(row)`：canon（source_id がある）は「古典」。ほかは ndc_codes の 1 つ目で、1xx「哲学」・9x1「詩」・9x3「小説」・9x4「随筆」・9x5「日記」・ほかの符号「その他」、NDC が無ければ ""（回さない）。索引の行に ndc（WORK_FIELDS に足す）。直近の 2 つの S の企画の story の章の kind にある種類は、候補 6 の中で後ろに回す（同じ組の中は検索の順のまま。選び役が見る並びと、だめなときの 1 位がこの順）。古い索引（ndc・ending の列が無い）は回さず外さず、注「索引に作品の終わり・種類の印が無い（uv run koten index build で作り直す）」。
- R2-38 秒（§6.1。章と秒の目安は 2026-11-30 オーナー：提案 1〜4 章。story の場所と秒は 2026-12-01 オーナー：a（R2-43）。余りの回し方は Claude の判断）：章の範囲は formats.yaml。story は事実が付けば fact_sec を足す。coping は、研究なし（why も tested も None）なら bare_sec、tested があれば target_sec＋tested_sec、ほかは target_sec。study は target_sec。finding_sec は企画では足さない（G7 が足す。段3）。`_assign_seconds(…, 720)` のあと、720 との差（届かない分と丸め）を統計の 2 章に半分ずつ足す（端数は stats_now。上の端を超えてよい。Claude の判断：回し方。§6.1）。refresh_facts も同じ計算（s_range・spill_to_stats）。
- R2-39 系列の決め（2026-11-30 オーナー：5a・6b・7a・8b・9b。§5.12）：コードの決まりは変えず、系列の下書きと見直しで守る（Claude の判断。§5.12 の「系列の下書きと見直しは、これに合わせる」）。5a：推計のしかたが変わった年は、役所自身がその年の概要・表で同じ項目を前の年と並べていれば year_notes、並べていなければ breaks（並べていても比べるときの注意を書いていれば breaks。§5.12 の Claude の判断）。6b：社会生活基本調査の「交際・付き合い」は 2021 年で区切らず、2021 に from の注「友達とのメール・SNSでのやり取りも入る」（語りで必ず断ることになる）。7a：郵送・ネットの回答が加わった年は区切らず from の注（答え方そのものが替わった年は breaks のまま。Claude の判断。§5.12）。6b・7a と、段1 の系列に当てる 5a の注を from の注にする（Claude の判断。R2-40）。8b・9b：label に範囲（「職場に限らない」「60歳以上」）を書き、最後の「のうち、」より後ろにも入れる（brief の short_label で落ちないように。Claude の判断）。themes に「職場の人間関係」・「幸福」を足す。
- R2-40 年ごとの注の from（§6.11 の 2026-11-30 の追記。Claude の判断）：year_notes の項目に任意の `"from": true`。from の注は、比べる 2 つの年のあいだにその年が入るとき（年1 < その年 ≤ 年2）と、今の値の文でその年の点を読むときに足し、「{period_label}から、{note}」と書く（1 つの年の注は今のまま「{period_label}は{note}」）。check_sha は from があるときだけ入れる。storyline の「注の無い組」は、組の 2 つの年に 1 つの年の注が無く、from の注の年をまたがない組。R2-41 企画の JSON 1.4 の足し（§6.7。鍵の名前と形は Claude の判断）：storyline に `numbers`（Storyline.numbers() の値。dry-run の見出しの数。CLI は企画の JSON しか持たないので。2026-11-30 に足した）と `breaks [{keys, text}]`（R2-34）、`thesis {target_id, target, question_no, question_first, question_second, answer, proposal {kind: "tested" か "untested", tested, why, text}, howto_no, howto, sha}`・`notes`（dry-run の注の並び）。story の章に `shows`・`kind`、study の章（あるときだけ）に finding_ids と `heading`、coping の章に `basis {why, tested, differs}`。前の `coping {mindset, routine}` は作らない。
- R2-42 語りの統計の記号（Claude の判断。2026-11-30 の計画の見直しで足した。Task 2）：G1 の「この章に渡していない統計 {K} を語りで使っている」は、A〜D の台本にも当たる（企画の章の stat_ids に無い記号を語りで使うと止める。止める方向の変更で、今の A〜D のテストには当たる所が無い）。Architecture の「A〜D の企画は今のまま」は、企画の作りと版のこと。
- R2-43 章の順と、物語で振り返る章（章の順・物語の章が回のまとめを兼ねること・その秒 150〜200 秒・まとめの章を作らないことは 2026-12-01 オーナー：a（docs/decisions.md「2026-12-01 オーナーの案「物語を最後のまとめに入れる」（決まり：a）」）。ほかは Claude の判断。設計 §6.1）：S の章は opening・stats_now・stats_past・study（あるときだけ）・coping・story・ending の順。summary の章は作らない。role は `story` のまま（企画の JSON・story_pick・_attach_facts・段3a のあらすじと状況の台帳・段3b の判定の章が story で引くため）。formats.yaml の story は target_sec [130, 170]・facts 2・fact_sec [20, 30]（オーナーの 150〜200 秒を事実の秒を入れた長さと読み、ほかの形式と同じく事実が付いたときだけ fact_sec を足す）。人の一言の枠（human_take）は story の章に付ける（SPEC §8.7 の「まとめの章」を、まとめを兼ねる物語の章と読む。一言は章の最後、おわりの前に入る。A〜D は今のまま summary か compare）。前のまとめの、問いと答えを言い直す筋の文は story の章の最後の文、おわりは答えを一文でもう一度言って出典を言う（どちらも段3。設計 §8.3）。段2 の企画が持つのは、章の順・human_take・story の章の kind（段3 のはじめの予告の文「最後に、{種類}の中の同じ場面も読む」に使う）まで。秒の回し方は R2-38 のまま。統計の 2 章の下の端の和 270 秒 ≥ story の上の端 200 秒なので、refresh_facts で事実を付け直しても統計の 2 章 ≥ story。研究なしの回（coping 45〜75 秒・study なし）のほかに、関係の研究だけで study が無く事実も付かない回も 720 秒に届かず（上の端の和 695 秒）、残りは統計の 2 章に回る。
- R2-44 語りの書き分け（2026-12-01 オーナー「研究の話は客観的な視点で、小説などを引用するときは投稿者の視点で書いてもいいかも」。段2 の扱いは Claude の判断）：研究の所（study の章・coping のなぜ・試した方法・誰に向くか）は決まった言い方と限界・調べた人の文だけで、語り手の感想を足さない。物語の章は投稿者の視点（「私には…見える」「私は…思う」）で書いてよい。答えと提案は一覧の文で、語り手のものとして言う。新しい事実・数・研究はどの章でも足さない。台本の書き方と検査は段3（設計 §8.3〜§8.5。study の章の「私には、前の章の場面と同じ形に見える」もやめた）。段2 で守るのは、研究の一文を study と coping にだけ渡すこと（R2-11）と、物語の検索と選び役に研究の一文を渡さないこと（R2-28・R2-45）で、そのためのコードの変更は無い。
- R2-45 物語の選び方（2026-12-01 の章の順に合わせた。Claude の判断。設計 §6.5）：決める順は R2-28 のまま（物語は的と答えが決まってから探す）。選び役（story_select_v1）の user の「この回で考える状態：{target}」の次の行に「この回の答え：{answer}」（的の一覧の answer。40 字まで。オーナーが確かめた文。研究の一文ではない）を足す。言い換え（story_query_v1）には答えを渡さない（検索は的の状態で探す。答えを渡すと、答えをそのまま言う教訓・助言の場面に寄りやすい）ので、控えの鍵 `story:{text_sha(brief + "\n" + 的の文)}` は今のまま（答えだけが変わっても言い換えを作り直さない）。shows は「この回の問いと答えに重なる、場面が見せること」（物語の章で「今回話したことと似ている」と言う元。前は問いの前半への見立ての元）。場面に描かれていることを書かせ、答えの文を書き写させない（プロンプトで言うだけ）。長さ（60 字）と止める言葉（shows_problem）は R2-35 のまま。選び役の 4 つの条件も同じ。答えの行で選び役の user は 48 字まで長くなるが、3,500 字に収める決まりと、system の 400 字（R2-10）は同じ（shows の行が長くなった分は、system の言い方を詰めて収める）。
- R2-46 dry-run の 4 行の並び（Claude の判断。2026-12-01 の章の順に合わせた。設計 §6.7）：問い → 研究とその強さ → 提案とその根拠 → この場面が見せること（前は 問い → この場面が見せること → 研究とその強さ → 提案とその根拠）。段3 の「この回の筋」のカードと、script --show・review.html の筋も、回の章の順に並べる（設計 §7.3）。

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

- [ ] **Step 1: Write the failing tests**（fixture `kdb(settings_file, tmp_path)`：settings の ssd_root に connect し、tmp の config（themes.yaml に 仕事の量・時間・忙しさ、中身が `categories: {}` だけの blocked_keywords.yaml（load_blocked_keywords（worries/master.py:44）は data["categories"] を引くので、空のファイルでは TypeError になり load_series が落ちる）、stats.csv に old_stat 1 行）に estat_file の系列（tests/test_sources.py の FILE_SELECTOR の形）を書いて load_stats・load_series。`SimpleNamespace(conn, ssd, config)`。`rewrite(kdb, *, value=…, held=…, latest_known=…, breaks=…)` で書き直して読み直す。系列：work_rate（就業している人の割合・`％`・労働力調査・breaks 2019「調べ方が変わった」・latest_known 2024・2014 "9.8"・2016 "10.1"・2019 "11.0"・2020 "11"・2021 印 "…"・2024 "12.5"）、hours_fy（年度・1日に仕事をした時間の平均・分・社会・人口統計体系・1986 "444"・2021 "387"）、idx（所定外労働時間の指数・`指数（2020年平均＝100）`・毎月勤労統計調査・2018 "96.6"・2025 "106.8"）、people（週60時間以上働いた人の数（年平均）・万人・労働力調査・2018 "1,398"・2025 "253"）、trend_rate（オーナーの行。checked_sha は check_sha。trend 増加 2016〜2018・2015 "1"〜2018 "4"））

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
  - `gates.g1_chapter(…, *, offered_stats: set[str] | None = None)`（今の引数の後に足すキーワード）：None なら `data.plan["chapters"]` から `chapter["chapter_id"]` の章を探してその stat_ids（企画と台本の章の ID は同じ `ch<i>`）、見つからなければ set()。stat_values は全部の答えの stat_numbers。章タイトルとつなぎ（transition）の `{{stat:…}}` は「{id}：章タイトル・つなぎの文に統計の記号を使わない（数が目次と説明欄に出る）」。語りの `{{stat:K}}` で K が offered_stats に無ければ「{seg_id}：この章に渡していない統計 {K} を語りで使っている」（A〜D の台本にも当たる。止める方向の変更。R2-42）。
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

### Task 4: 研究の台帳に use・approach・target を足し、的の一覧を読む（§6.6・§6.12）

**Files:**
- Modify: `src/koten/findings.py:30-59`（COLUMNS）・`:60-115`（定数）・`:86`（FINDING_ROLES の隣に S_FINDING_ROLES）・`:122-151`（Finding）・`:168-182`（source_label の隣に strength_label）・`:276-282`（原因の言い方）・`:324-335`（決まりの言葉）
- Create: `src/koten/plan/targets.py`、`tests/test_targets.py`、`tests/s_fixture.py`（研究と的の一覧の試しのデータ。Task 5・6 が足す）
- Modify: `config/findings.csv`（見出しと 22 行）、`docs/research/2026-11-21-source-drafts.json`（findings の 22 件）
- Modify: `src/koten/sources/check.py:3-23`・`:100-110`（LEAD_FINDING）・`:129-134`（finding_key）・`:728-786`・`:917-945`（_finding_row）・`:1324-1328`・`:1355-1365`（試しの読み込みに blocked_keywords.yaml）
- Modify: `src/koten/sources/page.html:400-430`（cardFinding）・`:454-494`（cardPaid・blocker）、`src/koten/script/run.py:24`・`:190`
- Modify: `src/koten/cli.py:2255-2285`（findings list）の後に `targets list`・`targets accept`（findings の隣）
- Modify: `docs/findings.md:7`・`:19-42`・`:47`・`:67`・`:92-95`（「候補の探し方」に、的ごとの「探す研究」）と、的の一覧・「今の働く人では」の章・研究の強さの言い方・提案の作り方の節（「この変更の前に作ったページは作り直す（押した結果は鍵が合わない）」も）、`docs/SPEC.md:257`、`docs/decisions.md`（D-042「対処法の組と「今の働く人では」の章（研究の台帳の use・approach・target と的の一覧）」：Q2 の b・2026-11-30 オーナーの 2a・3a・4a・R2-18・R2-19・R2-29〜R2-33。「text_sha は変えない」も）
- Test: `tests/test_findings.py`（GOOD:27-56 に `"use": "association", "approach": "", "target": ""`。:117-119 の実験の行は intervention・mindset に直す）、`tests/test_sources.py`（FINDING:44-74 に同じ）
- Data（Step 6・7）：`docs/research/2026-11-30-source-drafts.json`（3a・4a の 3 行）、`config/findings.csv`、`config/coping_targets.yaml`（新）

**Interfaces:**
- Consumes: `koten.worries.master.keyword_block`・`load_blocked_keywords`、`koten.db.HUMAN_CHECKER`、`koten.facts.store.text_sha`。
- Produces（findings.py）:
  - COLUMNS の design のすぐ後に `"use"`・`"approach"`・`"target"`（Finding にも。SSD の表は SCHEMA が COLUMNS から作る）。`USES = ("association", "intervention")`、`USE_JA = {"association": "関係を調べた研究", "intervention": "試して確かめた研究"}`、`APPROACHES = ("", "mindset", "routine")`、`APPROACH_JA = {"mindset": "考え方（マインドセット）", "routine": "習慣・仕組み（ルーティン）"}`、`INTERVENTION_DESIGNS = CAUSAL_DESIGNS`、`TARGET_KEY = re.compile(r"(?:[a-z][a-z0-9_]*)?$")`（match で使う。空は的なし。的の一覧の id と同じ形で、英小文字で始める。R2-29）
  - `CLINICAL_WORDS = ("患者", "診断", "うつ病", "治療", "服薬", "薬物療法", "臨床", "patient", "clinical", "diagnos", "depress", "therapy")`、`clinical_hit(row: Mapping[str, Any], blocked: dict[str, list[str]]) -> str | None`（population_ja・title・claim_ja を CLINICAL_WORDS（英字は小文字で比べる）と keyword_block で見る）
  - `S_FINDING_ROLES = {"study", "coping"}`、`finding_roles(fmt: str) -> set[str]`（S なら S_FINDING_ROLES、ほかは FINDING_ROLES）、`allowed_findings(role: str, fmt: str, used: set[str], offered: set[str]) -> set[str]`（role が finding_roles(fmt) にあれば used ∪ offered、無ければ set()。run.py:190 が `data.plan["format"]` で呼ぶ。R2-11）
  - `strength_label(row: Mapping[str, Any]) -> str`（R2-33。Finding の row() でも SSD の行でも。text_sha には入れない）
- read_findings の決まり：use は USES のどれか（空も問題）、approach は APPROACHES、target は TARGET_KEY、use=intervention は design が INTERVENTION_DESIGNS、「原因」などの言い方は use=intervention のときだけ（今の design の決まりを置き換える）、use=intervention か approach か target が空でない行は clinical_hit が無いこと（blocked は config_dir の blocked_keywords.yaml。無ければ臨床の言葉だけ）。
- Produces（plan/targets.py。R2-29〜R2-32）:
  - `TARGETS_FILE = "coping_targets.yaml"`、`class TargetsError(ValueError)`、`@dataclass(frozen=True)` の `Question(first: str, second: str)`・`Tested(finding: str, text: str)`・`Target(target_id: str, target: str, themes: tuple[str, ...], study_heading: str, questions: tuple[Question, ...], answer: str, why: str, untested: str, tested: tuple[Tested, ...], howto_note: str, checked_by: str, checked_at: str, checked_sha: str)`・`Targets(howto_forms: tuple[str, ...], targets: tuple[Target, ...])`（`get(target_id) -> Target | None`）
  - `read_targets(config_dir: Path, *, names: Iterable[str] = ()) -> Targets`：R2-29 の決まり。ファイルが無ければ `Targets((), ())`。checked_by・checked_at・checked_sha の鍵が無い的は、その鍵を '' と読む（§6.12 の例の形）。研究の台帳は read_findings(config_dir) で見る（FindingsError は TargetsError に）。問題は全部を 1 つの TargetsError に。
  - `text_problem(text: str, *, blocked: dict[str, list[str]], names: Iterable[str] = ()) -> str | None`（R2-29 の言葉。返す文に「数」「移り変わり」「効き目」「研究」「除外」「人名」「です・ます」のどれか。言葉の並びは段3b の検査もそのまま使う）
  - `target_sha(t: Target, forms: tuple[str, ...]) -> str`（16 桁）・`owner_ok(t: Target, forms: tuple[str, ...]) -> bool`
  - `accept_targets(config_dir: Path, ids: list[str], *, day: str) -> dict[str, str]`（id → sha）：名前の行の `checked_by`（オーナー）・`checked_at`・`checked_sha` の 3 行だけを書き換え、コメントと並びは残す（YAML を作り直さない）。checked_at・checked_sha の行が無い的（§6.12 の例は checked_by の行だけ）は、無い行を checked_by の行のすぐ後に同じ字下げで足す。値は '…' で囲んで書く（YAML が日付・数に読まないように）。書く前に read_targets で読み、読めないか一覧に無い id、checked_by の行も無い的なら、何も書かずに TargetsError（Claude の判断：入れる場所が決まらないので、当て推量で足さない）。
  - `@dataclass(frozen=True) class Basis: why: str | None; tested: str | None; differs: None; kind: str; proposal: str; notes: tuple[str, ...]`（kind は "tested"・"untested"）と `coping_basis(conn, t: Target, *, blocked) -> Basis`（R2-31）
  - `study_findings(conn, target_id: str, *, blocked, exclude: set[str], recent: set[str]) -> list[str]`（R2-32）
  - `choose_target(conn, targets: Targets, themes: list[str], *, recent: set[str], blocked) -> Target | None`（R2-30。言い回しの番号は企画が決める）
  - SSD の findings の表に use の列が無い（古い表）なら、coping_basis は why・tested とも None、study_findings は []（当て推量で使わない）。
- check.py：finding_key に use・approach・target（分け直したら押し直し）。研究の項目（page_items・確かめの項目）に `"use": USE_JA.get(d.get("use", ""), "")`・`"approach": APPROACH_JA.get(d.get("approach", ""), "")`・`"target": d.get("target", "")`・`"src_s": strength_label(d)`（use の無い下書き・古い表でも KeyError にしない）。LEAD_FINDING に use・approach（有料の論文で選ばなければ association・空。target は下書き（lead）の target のまま）。page.html：研究のカードに「研究の種類：{use}／手の種類：{approach か なし}／的：{target か なし}」と「形式 S の出典の言い方：{src_s}」、有料の論文のカードに use・approach の choice() と blocker「試して確かめた研究にできるのは、実験・現場での実験・メタ分析だけ」。
- CLI：`koten targets list`（行ごとに ○（owner_ok）か △ と、鍵・テーマ・的の文、問い 3 つ・答え・なぜ・提案（試した研究が無いとき／{ID} を試したとき）・確かめ方の 3 つの形に howto_note を入れた文・見出し・sha。names は SSD があれば persons から。問題があれば赤で全部出して終わりの値 2）、`koten targets accept --id …`（何度でも書ける。日付は Asia/Tokyo の今日。書いた id と sha を出す）。

- [ ] **Step 1: Write the failing tests**（fixture `tconf`：tmp の config。DEFAULT_CONFIG_DIR の themes.yaml・blocked_keywords.yaml と、findings.csv に S_FINDINGS、coping_targets.yaml に [T_AFTER, T_OTHER, T_LONELY]。`conn` はその SSD に build_findings したもの。tests/s_fixture.py：`S_FINDINGS`（GOOD（tests/test_findings.py:27-56）を元に、FN-s-why（survey・association・空・t_after・仕事の量）、FN-s-try（experiment・intervention・mindset・t_after・仕事の量;時間・忙しさ）、FN-s-study1（survey・association・空・t_after）、FN-s-study2（longitudinal・association・空・t_after）、FN-s-study3（meta_analysis・association・空・t_after）、FN-s-free（survey・association・空・target 空）。どれも usable）、`QUESTIONS`（3 つ。1 つ目は §6.12 の例）・`PROPOSAL`・`TRY_TEXT`・`FORMS`（3 つ）・`T_AFTER`（§6.12 の例の形。themes 仕事の量・時間・忙しさ、why FN-s-why、tested は FN-s-try と TRY_TEXT）・`T_OTHER`（仕事の量。why 空・tested なし）・`T_LONELY`（孤独）（どれも dict）、`write_targets(config_dir, targets, *, forms=FORMS, owner=()) -> Path`（頭にコメント「# 的の一覧（試し）」、そのあとは yaml.safe_dump（allow_unicode=True・sort_keys=False。文を test で置き換えられるように）。どの的にも checked_by・checked_at・checked_sha の 3 つの鍵を書き（空なら ''）、owner の id にはオーナー・'2026-11-30'・target_sha の印）、`config_copy(tmp_path) -> Path`（DEFAULT_CONFIG_DIR を tmp_path / "repo" / "config" に copytree し、REPO_ROOT / "prompts" を tmp_path / "repo" / "prompts" に copytree する（tests/test_check.py:86-89 と同じ。cli.py の _planner は prompts を `s.config_dir.parent / "prompts"` から読むので、写しの隣に無いと、s_env の settings で動かす CLI の test が transform_query で FileNotFoundError になる）。写しの findings.csv に S_FINDINGS、coping_targets.yaml に [T_AFTER, T_OTHER, T_LONELY]（t_after はオーナーの印）。返すのは config の Path）、`settings_in(config_dir, settings_file) -> Path`（settings の中身をその写しの settings.toml に置く。load_settings の config_dir が写しになる。config.py:97））

```python
bad_cases += [({"use": ""}, "use"), ({"use": "cause"}, "use"), ({"approach": "habit"}, "approach"), ({"target": "After-Work"}, "target"), ({"target": "3"}, "target"),
              ({"use": "intervention", "approach": "mindset"}, "intervention"),  # survey は試して確かめていない
              ({"design": "meta_analysis", "claim_ja": "比べることが不満の原因になりました"}, "原因"),
              ({"design": "experiment", "use": "intervention", "approach": "mindset", "population_ja": "うつ病の患者40人"}, "臨床"),
              ({"approach": "routine", "title": "Therapy for clinical depression"}, "臨床"),
              ({"target": "after_work_mind", "population_ja": "うつ病の患者40人"}, "臨床")]  # association でも的には付けない
def test_coping_basis_by_target(tconf, conn):  # R2-31・R2-32。ここから tests/test_targets.py
    t = read_targets(tconf).get("t_after")
    assert coping_basis(conn, t, blocked={}) == Basis("FN-s-why", "FN-s-try", None, "tested", TRY_TEXT, ())
    used = {"FN-s-why", "FN-s-try"}
    assert study_findings(conn, "t_after", blocked={}, exclude=used, recent=set()) == ["FN-s-study1", "FN-s-study2"]
    assert study_findings(conn, "t_after", blocked={}, exclude=used, recent={"FN-s-study1"}) == ["FN-s-study2", "FN-s-study3"]
    b = coping_basis(conn, replace(t, tested=()), blocked={})
    assert (b.tested, b.kind, b.proposal, b.notes) == (None, "untested", PROPOSAL["untested"], ("的の一覧に、この試した研究の提案が無い（FN-s-try）",))
    b = coping_basis(conn, t, blocked={"テスト": [WHY_WORD]})  # WHY_WORD は FN-s-why の claim_ja にだけある言葉
    assert b.why is None and "なぜの研究 FN-s-why が使えない（台帳で使える行でない）" in b.notes
def test_read_targets_rules(tconf, tmp_path):
    assert read_targets(tmp_path / "none") == Targets((), ())  # 一覧が無ければ空（どの S の企画も「的が無い」）
    for change, word in [({"id": "After"}, "id"), ({"id": "3"}, "id"), ({"themes": ["未知"]}, "themes"), ({"questions": QUESTIONS[:2]}, "questions"),
                         ({"answer": "仕事の終わりを2つ決める"}, "数"), ({"answer": "昭和のころとは違う終わり"}, "数"),
                         ({"answer": "昔より終わりが見えない"}, "移り変わり"), ({"answer": "終わりを決めれば楽になる"}, "効き目"),
                         ({"answer": "研究では、終わりは決められる"}, "研究"), ({"answer": "終わりは決められます"}, "です・ます"),
                         ({"target": "あ" * 41}, "40字"), ({"proposal": {**PROPOSAL, "why": "FN-s-try"}}, "association"),
                         ({"proposal": {**PROPOSAL, "tested": [{"finding": "FN-s-why", "text": "時間を決める"}]}}, "intervention"),
                         ({"proposal": {**PROPOSAL, "why": ""}}, "why")]:  # 台帳に t_after の association の行がある
        write_targets(tconf, [{**T_AFTER, **change}])
        with pytest.raises(TargetsError, match=word):
            read_targets(tconf)
    write_targets(tconf, [T_AFTER], forms=FORMS[:2])
    with pytest.raises(TargetsError, match="howto_forms"):
        read_targets(tconf)
    write_targets(tconf, [{**T_AFTER, "answer": "甲乙丙の考える終わり"}])
    with pytest.raises(TargetsError, match="人名"):
        read_targets(tconf, names=["甲乙丙"])
def test_owner_check_follows_the_text(tconf):
    path = tconf / "coping_targets.yaml"
    edit = lambda old, new: path.write_text(path.read_text("utf-8").replace(old, new), "utf-8")
    write_targets(tconf, [T_AFTER, T_OTHER])
    assert set(accept_targets(tconf, ["t_after"], day="2026-11-30")) == {"t_after"}
    ts = read_targets(tconf)
    assert owner_ok(ts.get("t_after"), ts.howto_forms) and not owner_ok(ts.get("t_other"), ts.howto_forms)
    assert "# 的の一覧（試し）" in path.read_text("utf-8")  # コメントは残る
    edit(T_AFTER["answer"], "仕事の終わりは、自分で決められる")  # answer を直す → t_after は外れる
    ts = read_targets(tconf)
    assert not owner_ok(ts.get("t_after"), ts.howto_forms)
    write_targets(tconf, [T_AFTER, T_OTHER], owner=["t_after", "t_other"])
    ts = read_targets(tconf)
    assert all(owner_ok(t, ts.howto_forms) for t in ts.targets)
    edit(FORMS[2], "次の日に、{howto_note}を一言だけ書き留めてほしい")  # howto_forms の 1 つを直す → どの行も外れる
    ts = read_targets(tconf)
    assert not any(owner_ok(t, ts.howto_forms) for t in ts.targets)
    # §6.12 の例のように checked_by の行だけの的：無い鍵は '' と読み、accept は 2 行を checked_by の行のすぐ後に同じ字下げで足す
    write_targets(tconf, [T_AFTER, T_OTHER])
    path.write_text("".join(x for x in path.read_text("utf-8").splitlines(True) if not x.lstrip().startswith(("checked_at:", "checked_sha:"))), "utf-8")
    assert read_targets(tconf).get("t_after").checked_sha == ""
    accept_targets(tconf, ["t_after"], day="2026-11-30")
    ts, lines = read_targets(tconf), path.read_text("utf-8").splitlines()
    assert owner_ok(ts.get("t_after"), ts.howto_forms) and ts.get("t_other").checked_sha == ""
    i = next(i for i, x in enumerate(lines) if x.lstrip().startswith("checked_by:") and "オーナー" in x)
    ind = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
    assert lines[i + 1].startswith(ind + "checked_at:") and lines[i + 2].startswith(ind + "checked_sha:")
    with pytest.raises(TargetsError):
        accept_targets(tconf, ["nope"], day="2026-11-30")
def test_choose_target_order(tconf, conn):  # R2-30。T_AFTER（tested まで）・T_OTHER（研究なし）・T_LONELY（孤独）
    ts = read_targets(tconf)
    assert choose_target(conn, ts, ["仕事の量"], recent=set(), blocked={}).target_id == "t_after"  # 研究の段が先
    assert choose_target(conn, ts, ["仕事の量"], recent={"t_after"}, blocked={}).target_id == "t_other"
    assert choose_target(conn, ts, ["孤独", "仕事の量"], recent=set(), blocked={}).target_id == "t_lonely"  # テーマの順位が先
    assert choose_target(conn, ts, ["嫉妬・比較"], recent=set(), blocked={}) is None
def test_allowed_findings_by_format():  # run.py:190 の S の許す章（R2-11）
    used, offered = {"FN-a"}, {"FN-b"}
    assert allowed_findings("coping", "S", used, offered) == allowed_findings("study", "S", used, offered) == {"FN-a", "FN-b"}
    assert allowed_findings("summary", "A", used, offered) == {"FN-a", "FN-b"}
    assert allowed_findings("stats_now", "S", used, offered) == allowed_findings("coping", "A", used, offered) == set()
def test_strength_labels():  # R2-33
    row = {"use": "association", "design": "meta_analysis", "affiliation_ja": "ドイツ連邦労働安全衛生研究所", "authors_ja": "", "year": "2017"}
    assert strength_label(row) == "ドイツ連邦労働安全衛生研究所による、関係を調べた多くの研究をまとめた分析（2017年）"
    assert strength_label({**row, "use": "intervention", "design": "experiment", "affiliation_ja": "マンハイム大学など", "year": "2020"}) == \
        "マンハイム大学などが、組に分けて試した実験（2020年）"
    assert strength_label({**row, "design": "theory"}) == "ドイツ連邦労働安全衛生研究所が示した考え方（2017年）"  # ほかは source_label と同じ
def test_the_ledger_rows_have_their_use():
    rows = {f.finding_id: (f.use, f.approach, f.target) for f in read_findings(DEFAULT_CONFIG_DIR)}
    assert rows.pop("FN-anger-reappraisal-2019")[:2] == ("intervention", "mindset")
    assert rows.pop("FN-detachment-offhours-2017") == ("association", "routine", "after_work_mind")
    assert rows.pop("FN-detachment-demands-2017") == ("association", "", "after_work_mind")  # ほかの行の決まりは read_findings が見る
    read_targets(DEFAULT_CONFIG_DIR)  # 実の一覧（Step 7 で書く）は、あってもなくても読める
```
  ほかに：test_finding_roles_by_format（`finding_roles("S") == {"study", "coping"}`・`finding_roles("A") == FINDING_ROLES`）、coping_basis の残り（FN-s-try を台帳から外す → notes は「試した研究なし」。use の列の無い古い表 → why・tested は None、study_findings は []）、test_targets_cli_list_and_accept（config_copy と settings_in の settings で、`targets list` は t_after に ○・ほかに △ と、問い・提案・sha を出し、`targets accept --id t_other` は t_other だけに印を付ける。一覧に問題があれば終わりの値 2 で全部の問題を赤で出す）。tests/test_sources.py：研究の項目に use・approach・target・src_s が出る／use か target を変えると finding_key が変わる／有料の論文は use を選ばなければ association／取り込みの試しの読み込みが blocked_keywords.yaml を読む（臨床の intervention の下書きは SourcesError で、何も書かない）。

- [ ] **Step 2:** Run `uv run pytest tests/test_findings.py tests/test_sources.py tests/test_targets.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。COLUMNS・config/findings.csv・下書き・test の GOOD と FINDING は同じ commit で変える（findings.py:241 と check.py:1180 は見出しが同じでないと止まる。下書きに use・approach・target が無いと `merge --accept-rest` が AI の行を書き直して消す）。config/findings.csv の target は R2-18 の 2 行だけ。config/coping_targets.yaml はまだ作らない（Step 7）。
- [ ] **Step 4:** Run `uv run pytest tests/test_findings.py tests/test_targets.py tests/test_sources.py tests/test_sources_page.py tests/test_plan.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：研究の台帳に use・approach・target を足し、的の一覧を読む（臨床の研究は使わない）"`
- [ ] **Step 6:** 研究の下書き（3a・4a）を台帳に入れる（2026-11-30 オーナー：3a・4a。Step 5 のあと。オーナーの答えを待つあいだは Task 5 へ進んでよい。Task 5〜11 は Step 6・7 に頼らない。Task 12 の受け入れの前に済ませる）：
  1. docs/research/2026-11-30-source-drafts.json（36f9a52）の 3 行（FN-detachment-offhours-2017 の書き直し・FN-unfinished-tasks-2017（Weigelt と Syrek 2017）・FN-detachment-experiment-2020（Sonnentag と Niessen 2020））は、use・approach・target まで書いてある（association・routine／association・空／intervention・mindset。target はどれも的の鍵 `after_work_mind`）。Step 5 の列の決まり（read_findings）で読めることを確かめる。
  2. 別の AI の見直し役が、論文の本文（CC BY）と照らして一文・限界・調べた人・design・use・approach を確かめる（4a。確かめたことは下書きの check_note に書く）。
  3. FN-detachment-offhours-2017 はオーナーの行なので `--accept-rest` では書き換わらない。`uv run koten sources page --drafts docs/research/2026-11-30-source-drafts.json` でページを作り、アーティファクト「統計と研究の確かめ」に載せ、オーナーがその 1 枚を押す（本文と取り下げの印も。10 分）。
  4. `uv run koten sources merge --drafts docs/research/2026-11-30-source-drafts.json --from <押した結果の JSON（まだなら {} だけの JSON）> --accept-rest` → 新しい 2 行は AI が確かめた行（回で使ったら承認の前にオーナーが確かめる。4a）。押した結果があとから来たら、同じ下書きで `sources merge --from その JSON`（--accept-rest なし）。
  5. `uv run pytest -q`・`uv run ruff check .` → 失敗 0 → `git commit -m "段2：切り離しの研究を3行にする（書き直し1つ・CC BY の2つ）"` → push。Mac は `uv run koten findings build`。同じ論文の 2 行（ヴェンドシェら 2017）の出典の名前は下書きでそろえた（affiliation_ja「ドイツ連邦労働安全衛生研究所」。§6.6）。説明欄の書誌は同じ文なので kit_input（prepare.py:261-266）が 1 つにまとめる（今のまま）。
- [ ] **Step 7:** 受け入れの悩みのテーマの的を一覧に書き、オーナーが一度確かめる（2026-11-30 オーナー：1a・2a・提案 6 章。Step 6 のあと）：
  1. Claude が config/coping_targets.yaml を下書きする。頭に howto_forms 3 つ（1 つ目は §6.12 の例）。どの的にも checked_by・checked_at・checked_sha の 3 行を '' で書く（R2-29）。的は受け入れの悩み（Task 12 の W0007・W0005・W0009・W0013・W0008）のテーマごと：仕事の量・時間・忙しさは after_work_mind（文は §6.12 の例。問いの 2 つ目・3 つ目は Claude の下書き。proposal.why は FN-detachment-offhours-2017、tested は FN-detachment-experiment-2020 と §6.12 の例の文）、職場の人間関係・将来への不安・失敗・責任に 1 つずつ。why は、その的の状態を調べた association の行が台帳にあるときだけ（あればその行の target を同じ鍵にする。config/findings.csv と 2026-11-21 の下書きの両方で。文は変えない）。無ければ why は空で、untested は統計の章で見た数を前提にした提案（研究なしの対処法。物語の場面は対処法より後ろの章なので前提にしない。2026-12-01 Claude の判断・設計 §6.6。R2-31）にし、docs/findings.md の「候補の探し方」にその的の「探す研究」を足す（§6.6）。
  2. `uv run koten targets list` で全部が読めることを確かめる。別の AI の見直し役が、文が R2-29 の決まりと §6.6 の提案の決まり（研究が試した形より強く言わない・相手を広げない・効き目を約束しない）に合うかを確かめる。
  3. オーナーが一度確かめる：`targets list` の出力をスマホで読める形で渡す（GitHub のファイルでもよい）。オーナーは行ごとに「合っている／直す所」を答える（1 行 5 分ほど）。直す所は Claude が書き直し、もう一度見てもらう（一覧の文はオーナーが確かめた文だけを「確かめた」にする）。
  4. オーナーが合っていると答えた行だけ `uv run koten targets accept --id …`（オーナーの答えは docs/decisions.md に日付つきで写す）。`uv run pytest -q`・`uv run ruff check .` → 失敗 0 → `git commit -m "段2：的の一覧（受け入れの悩みのテーマ）と、オーナーが確かめた印"` → push。Mac は `uv run koten findings build`（target を直した行があるとき）。

### Task 5: 統計の流れを選ぶ（plan/storyline.py。今の値の区切りの一文の材料も）

**Files:**
- Create: `src/koten/plan/storyline.py`、`tests/test_storyline.py`
- Modify: `tests/s_fixture.py`（Task 4 が作った。S_SERIES・S_POINTS・S_STATS・load_s を足す）
- Modify（区切りの say。R2-34。2026-11-30 の作り直しで足した）：`src/koten/stats/series.py:124-130`（Break）・`:596-606`（breaks の決まり）・`:670-680`（parse_series）・`:1158-1179`（check_sha。say があるときだけ）、`src/koten/db.py:554-556`（SSD の breaks に say。あるときだけ）、`src/koten/stats/keys.py`（series_from_ssd が say を読む）、`src/koten/sources/check.py:671`（_series_item の breaks）、`src/koten/sources/page.html:373`（決めた区切りに言い方）、`docs/stat_series.md:51-66`（下書きの breaks の say）
- Data（Step 6）：`docs/research/2026-11-27-source-drafts.json`（AI の系列の breaks に say）

**Interfaces:**
- Consumes: Task 1 の `resolve_key`・`parse_key`・`series_from_ssd`、`koten.worries.master.keyword_block`、`koten.db.human_checked`、`koten.embed.encoder.Encoder`、series.py の `Break`（say を足す）。
- Produces:
  - 定数 `WINDOW_YEARS = 6`・`PAST_GAP_YEARS = 5`・`PAIRS = (1, 2, 3)`・`NOW = (2, 3, 4)`（最低・既定・最大）・`NUMBERS = (5, 7)`（数字の個数の最低・既定。今の値＋組×2）・`PAIR_PER_SURVEY = 1`・`NOW_PER_SURVEY = 2`・`BRIEF_MAX = 500`（R2-9）・`LABEL_MAX = 80`
  - `class StorylineError(ValueError)`（planner.py を import しない。_plan_s が PlanError にする）
  - `@dataclass(frozen=True) class Item: key: str; kind: str; source_id: str; label: str; years: str; move: str; survey: str; reason: str; break_year: str = ""; break_say: str = ""`（kind は "now"・"past"。label は short_label、years は period_label（組は「2018年→2025年」）、survey は norm_survey。break_year・break_say は昔と比べられない今の値の区切りの一文の材料。R2-34）
  - `@dataclass class Storyline: themes: list[str]; brief: str; items: list[Item]; stats: dict[str, dict]`（stats は記号 → resolve_key の答え）と `now_keys() -> list[str]`・`past_keys() -> list[str]`・`numbers() -> int`（今の値の数＋組の数×2）・`break_sentences() -> list[str]`（R2-34 の文。同じ調査・同じ break_year・同じ break_say の今の値は 1 文。「割合」かは stats の答えの unit と label で見る）・`as_json() -> dict`（`{"themes", "brief", "numbers": numbers(), "items": [Item の dict], "breaks": [{"keys": [その文の今の値の記号], "text": 文}]}`。numbers は dry-run の見出しの数（CLI は企画の JSON しか持たない。R2-41）。breaks は段3 が文を今の値のあとに置くため）
  - `norm_survey(text: str) -> str`・`short_label(label: str) -> str`（最後の「のうち、」より後ろ。そこに 4 桁の数（`[0-9０-９]{4}`）と「、」があり、最初の「、」までの頭の句に 4 桁の数があれば、その句を「、」ごと外す。そのあと LABEL_MAX で切る）・`make_brief(items: list[Item]) -> str`
  - `choose(conn, worry_text: str, themes: list[str], *, encoder: Encoder, query_prefix: str, recent: set[str], blocked: dict[str, list[str]], skip_series: set[str], now: datetime) -> Storyline`
  - tests/s_fixture.py（Task 4 が作った file に足す）：`S_SERIES`・`S_POINTS`・`S_STATS` と `load_s(conn, tmp_path, *, only: set[str] | None = None, extra_series: Iterable[dict] = (), extra_points: Iterable[tuple[str, str, str]] = (), stats=S_STATS) -> Path`（extra_series は S_SERIES と同じ形の行、extra_points は (series_id, 年, 値) で同じ年は置き換える。tmp_path / "series" / "config" に書いて（meta は tmp_path / "series" / "docs" / "estat"）load_series。config_copy（Task 4）の tmp_path / "repo" / "config" とは別の所なので、s_env が同じ tmp_path で両方を呼んでも、copytree が FileExistsError にならず、写しの台帳も上書きしない。返すのはその config の Path。themes.yaml・blocked_keywords.yaml は DEFAULT_CONFIG_DIR から。stats が None でなければ load_stats。オーナーの行の checked_sha は check_sha。系列は estat_file）。test 側の `sdb_of(tmp_path, **kw)` は load_s した SSD、`choose_s(sdb, **kw)` は Step 1 の既定で choose を呼ぶ。
  - 区切りの say（R2-34）：`Break` に `say: str = ""`。parse_series・series_from_ssd・load_series（SSD の breaks の JSON に、say があるときだけ `"say"`）が読み書きし、series_problems が R2-34 の決まりを見る（say は任意）。check_sha は say があるときだけ `[(b.before, b.say) for b in s.breaks if b.say]` を足す。確かめのカードの「決めた区切り」に「言い方「{say}」」（_series_item の breaks に say）。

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
brief：今の値ごとに「今の値：{label}」、組ごとに「昔と比べる：{label}は{move}」を改行でつなぐ。500 字を超える行からあとは入れない。
区切りの一文の材料：今の値の系列の点に R2-34 の break_year・break_say（stats.csv の行には付けない）。
```

- [ ] **Step 1: Write the failing tests**（既定：now 2026-11-01・themes ["仕事の量", "時間・忙しさ"]・悩み「仕事の量が多すぎて業務が終わらない」・HashEncoder・query_prefix "query: "・recent set()・blocked {}・skip_series {"s_deno"}。S_SERIES：s_long（仕事の量;時間・忙しさ・労働力調査・万人・週60時間以上働いた人の数・2018 "398"・2021 "300"・2025 "253"・オーナー）、s_week（時間・忙しさ・労働力調査・時間・2015 "42.0"・2025 "39.0"）、s_leave（時間・忙しさ;仕事の量・就労条件総合調査・%・2015 "47.6"・2025 "66.9"）、s_stress（仕事の量・労働安全衛生調査（実態調査）・%・breaks [{"before": "2024", "note": "設問の形が変わった", "say": "問いの形が一部変わった"}]・2024 "42.0"・2025 "39.5"）、s_over（時間・忙しさ・毎月勤労統計調査・時間・1か月の残業時間の平均・2024 "13.5"・2025 "13.2"）、s_held（保留）、s_stale（latest_known 2026・最新 2025）、s_deno（仕事の量;時間・忙しさ・労働力調査・万人・就業者の数（年平均）・2018 "5758"・2025 "5954"・AI）、s_old（仕事の量・2016 "5"・2019 "6"。組にならない）。S_STATS：l_stress（仕事の量・労働安全衛生調査（実態調査）・2025）、l_busy（時間・忙しさ・能力開発基本調査（令和7年度）・2025）。label に 4 桁の数と値の文字を入れない）

```python
def test_default_two_pairs_three_now(sdb):
    line = choose_s(sdb)
    assert line.past_keys() == ["s_long@2018~2025", "s_leave@2015~2025"]  # 労働力調査は1組（s_week は今の値へ）
    assert set(line.now_keys()) == {"s_stress@2025", "s_week@2025", "s_over@2025"}
    assert line.numbers() == line.as_json()["numbers"] == 7  # 今の値 3＋組 2×2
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
    assert not any(v in line.brief for v in vals) and not re.search(r"[0-9]{4}", line.brief) and len(line.brief) <= 500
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
def test_now_values_carry_the_break_sentence(tmp_path):  # R2-34
    # S_STRESS2：s_stress と同じ調査・同じ区切りと say の割合（仕事の量・2024 "30.1"・2025 "28.0"）
    line = choose_s(sdb_of(tmp_path, only={"s_long", "s_leave", "s_stress", "s_over"}, extra_series=[S_STRESS2], extra_points=S_STRESS2_POINTS))
    it = {i.key: i for i in line.items}
    assert (it["s_stress@2025"].break_year, it["s_stress@2025"].break_say) == ("2024年", "問いの形が一部変わった")
    assert line.break_sentences() == ["この2つの割合は、2024年の調査で問いの形が一部変わったので、それより前の年とは比べない"]
    assert it["s_over@2025"].break_year == ""  # 比べられないが、言える区切りが台帳に無い
```
  ほかに：test_four_numbers_are_not_enough（only={"s_long", "s_week", "s_stress"}・stats=() → 組 1・今の値 2 の数字 4 個で `StorylineError` の「統計が足りない（数字 4 個」。案C）、test_three_pairs_when_now_values_are_short（only={"s_long", "s_leave"}・stats=() に、今の値だけの c1・c2（架空の調査C）と組の c_pair（架空の調査C・テーマの順位 1）を足す → 組 3・今の値 2。c_pair の今の値は調査Cの2点で止まる）、test_closeness_only_breaks_ties（同じ順位の2系列は悩みの文と bigram の重なる label が先。オーナーの行は近さに関係なく先）、test_norm_survey（「毎月勤労統計調査（2025年分結果確報）」→「毎月勤労統計調査」・「就労条件総合調査(令和7年)」→「就労条件総合調査」・「労働安全衛生調査（実態調査）」→「労働安全衛生調査」・「日本財団18歳意識調査 第78回」→「日本財団18歳意識調査第78回」）、test_break_say_rules（say が 31 字・「た」で終わらない・数字・「。」を入れる → series_problems の問題。say の無い系列の check_sha は今のまま（tests/test_stat_series.py:740 の test_check_sha_of_a_series_without_joins_is_the_same_as_before がそのまま通る）で、say を足すと変わる。say は load_series → SSD → series_from_ssd を通っても残り、確かめのカードの「決めた区切り」に「言い方「…」」が出る）。

- [ ] **Step 2:** Run `uv run pytest tests/test_storyline.py tests/test_stat_series.py -v` → FAIL（`koten.plan.storyline` が無い・say の決まりが無い）。
- [ ] **Step 3: Implement** storyline.py・区切りの say と tests/s_fixture.py（上の選び方のとおり）。
- [ ] **Step 4:** Run `uv run pytest tests/test_storyline.py tests/test_stat_series.py tests/test_stat_series_db.py tests/test_stat_keys.py tests/test_sources.py tests/test_sources_page.py -v` → PASS。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：統計の流れ（今の値と昔と比べる組）・数の無い要約・区切りの一文の材料をコードで選ぶ"`
- [ ] **Step 6:** 区切りの言い方（say）の下書き（R2-34）：受け入れの悩みで今の値になりうる AI の系列（anzen_stress_workload・lfs_weekly_hours など）の breaks に、note と元の資料に合う say を Claude が下書きする（docs/research/2026-11-27-source-drafts.json を直す）→ 別の AI の見直し役が確かめる → `uv run koten sources merge --drafts docs/research/2026-11-27-source-drafts.json --from <{} だけの JSON> --accept-rest`（オーナーの行は書き換わらない）→ `uv run pytest -q`・`uv run ruff check .` → 失敗 0 → `git commit -m "段2：区切りの短い言い方（say）を AI の系列に足す"` → push。Mac の `uv run koten db init` で SSD に入る。オーナーの行（anzen_strong_stress・lfs_long_hours）の say は、ここでは足さず、Task 11 の Step 6 でほかのオーナーの行の変更とまとめて下書きに書き、オーナーがカードを押して入れる（Claude の判断。R2-34）。

### Task 6: 物語を1つ探して選ぶ（§6.5）

**Files:**
- Create: `prompts/story_query_v1.md`、`prompts/story_select_v1.md`、`tests/test_story_search.py`
- Modify: `src/koten/retrieve/search.py:40-101`（transform_query の extra）と context_window
- Modify: `src/koten/plan/planner.py:59-74`（PlanConfig）・`:261-308`（llm_select）・`:312-336`（plan の形式の止め。R2-2）、select_messages・story_line・story_queries・story_pick・story_kind・unsafe_story_works を足す、`src/koten/plan/targets.py`（shows_problem）
- Modify（作品の終わりと種類の印。R2-36・R2-37）：`src/koten/index/build.py:31-44`（WORK_FIELDS に ndc）・`:52-54`（CACHE_SCHEMA に ending）・`:72-108`（build_index）、`src/koten/index/search.py:25-34`（Filter）・`:45-67`（HotIndex）・`:89-108`（mask）
- Modify: `config/formats.yaml`（D の後に §6.1 の S をそのまま。A〜D は1字も変えない）
- Modify: `src/koten/cli.py:1223-1265`（_planner）、`config/settings.toml:130-135`（[retrieve]）
- Modify: `tests/m4_corpus.py:171-246`（build：作品の組の 6 つ目に ndc（無ければ今の "NDC 159"）。`chunks=True` なら HDD の chunks/aozora.parquet も書く）・`:248-301`（FakePlanLLM）、`tests/s_fixture.py`（S_WORKS・s_env・target_of）、`tests/test_canon.py`
- Modify: `docs/SPEC.md:319-326`（§8.6 に S の物語の探し方）、`docs/decisions.md`（D-043「物語に使う作品の範囲」：Q3 の c。NDC で絞らない。作品の終わりの部分を外し、物語の種類を回す（R2-36・R2-37）。「段3a の SSD の synopses の表は work_id の列を持つ。issues に「安全：」で始まる問題が1つでもあれば（何番目でも）、その作品を物語に使わない」）

**Interfaces:**
- Consumes: Task 4 の `Target` と言葉の並び（数・移り変わり・研究と調査）、Task 5 の `Storyline`、`koten.facts.store.text_sha`、`placeholders.short_section`、`koten.authors.author_label`、`koten.ingest.aozora.ndc_codes`、`koten.worries.master.keyword_block`・`load_blocked_keywords`。
- Produces:
  - `transform_query(conn, llm, prompts_dir, prompt, key, text, vocab, *, known_themes=(), retries=2, extra: dict[str, str] | None = None) -> Queries`：extra は user のひな形にだけ差し込む。控えの鍵は今の (key, text, llm, prompt) のまま。
  - `context_window(row: Mapping[str, Any], before: int = 120, after: int = 60) -> tuple[str, str]`：context_text の中の quote_text の位置から前・後を切る。空・見つからなければ ("", "")。
  - `Planner.llm_select(self, fmt, worries, shortlist, rules, check, fallback, *, prompt: str | None = None, extra: dict[str, str] | None = None, line: Callable[[Scored], str] | None = None, keep: tuple[str, ...] = ())`：keep は LLM の selected の項目から選びに写す鍵（S は ("shows",)）。送る system と user は、新しい `Planner.select_messages(self, fmt, worries, shortlist, rules, *, prompt=None, extra=None, line=None) -> tuple[str, str]` で作る（llm_select はこれを呼んで送るだけ。story_pick が同じ関数で長さを測る。A〜D の文は1字も変えない）。check が断りの文を返しても LLM には渡らず、同じプロンプトで聞き直す（今のまま 3 回まで）。A〜D の呼び方と選びの鍵、位置引数の差し替え（test_plan.py:147・:458）はそのまま。
  - `Planner.story_line(s: Scored) -> str`（staticmethod）：`- {cid}｜{title[:20]}（{author_label[:12]}）{short_section(section)}｜「{quote_text[:120]}」｜要旨：{summary_ja[:60]}`、前後の文があれば `｜前：{前}｜後：{後}`（`context_window(row)`、前120・後60。改行は空白にして 1 行に。R2-10。2026-12-01 裁き R6-0 で after=0・before=60 の道は無くした）。
  - `Planner.story_queries(self, worry: dict, line: Storyline, target: Target) -> Queries`：`transform_query(…, cfg.story_query_prompt, f"story:{text_sha(line.brief + '\n' + target.target)}", worry["text_general"], vocab, known_themes=line.themes, extra={"brief": line.brief, "target": target.target})`（R2-28。答えは渡さない。R2-45）
  - `story_kind(row: Mapping[str, Any]) -> str`（planner.py。R2-37）
  - `Planner.story_pick(self, worry: dict, line: Storyline, target: Target, q: Queries, *, recent_kinds: Collection[str] = ()) -> tuple[dict, bool]`：base_filter の exclude_work_ids に unsafe_story_works を足し、`exclude_ending=True` にして（dataclasses.replace。base_filter(exclude_work_ids=…) は TypeError）search → `diverse(ranked, cfg.story_shortlist, key="person")` → 空なら PlanError「物語の候補が見つかりません（直近の回の作品・人と注意の印で外れた）」→ recent_kinds にある story_kind の候補を後ろへ（R2-37）→ 長さを合わせる（R2-10・2026-12-01 裁き R6-0：`select_messages` で len(system)+len(user) を測り、3,500 字を超えれば最後の候補を外して測り直す。収まるまで。どの行も前後の文は削らない。残った並びが選び役の候補・選べないときの 1 位・_index_rows）→ check（ちょうど 1 つ・reason に `[0-9０-９]` と `増え|減っ|減り|上が|下が|変わらな|続け|年々` が当たらない・`shows_problem(shows, blocked=load_blocked_keywords(self.config_dir))` が None。当たれば断りの文を返し、llm_select が聞き直して、だめなら fallback）→ fallback `[self._auto_pick(shortlist[0], worry["worry_id"])]` → `llm_select("S", [worry], shortlist, "- 1つだけ選ぶ", check, fallback, prompt=cfg.story_select_prompt, extra={"brief": line.brief, "target": target.target, "answer": target.answer}, line=…, keep=("shows",))`（answer は 2026-12-01 に足した。R2-45。長さを測る select_messages にも同じ extra）（shortlist は合わせたあとの候補、line は候補ごとに決めた before・after で story_line を呼ぶ関数）→ `_index_rows(shortlist)`。返すのは（選び 1 つ（"shows" は無ければ ""）, by_llm）。R2-27・R2-35。
  - `shows_problem(text: str, *, blocked: dict[str, list[str]]) -> str | None`（targets.py。R2-35。返す文に「空」「60字」「数」「移り変わり」「研究」「作者のねらい」「除外」のどれか。除外は keyword_block(text, blocked) が当たるとき）
  - `unsafe_story_works(conn) -> set[str]`（planner.py）：synopses の表が無ければ set()。あれば `SELECT work_id FROM synopses WHERE instr(issues, '安全：') > 0`（段3a の表の決まりは D-043。R2-17）。
  - 索引（R2-36・R2-37）：WORK_FIELDS に `("ndc", pa.string())`、CACHE_SCHEMA に `("ending", pa.bool_())`。build_index は HDD の chunks を `pq.read_table(…, columns=["chunk_id", "work_id", "seq", "section"])` で読み（本文は読まない）、R2-36 で ending を付ける。`Filter.exclude_ending: bool = False`、`HotIndex.has_marks: bool`（候補表に ndc と ending の列がある）。mask は exclude_ending のとき ending の行を外す。
  - PlanConfig：`story_query_prompt = "story_query_v1"`・`story_select_prompt = "story_select_v1"`・`story_shortlist = 6`。settings の [retrieve] に同じ名前の鍵（[story] は段3a が使う）。
  - `FakePlanLLM(broken_select=False, story_reason: str | None = None, story_shows: str | None = None)`：complete に渡った (system, user) を `seen` に順に控える（test がプロンプトの中身を見るため。A〜D の出力は変えない）。user に「候補：」があれば選ぶ（形式 S は並びの 1 つ目だけ。reason「{title}が統計の場面に重なる」、shows「{title}の人物が、仕事を終えても気持ちを離せずにいる」。story_reason・story_shows があれば S の選びはその文）。無くて「統計で見たこと：」があれば `calls["story_query"]` を数えて決まった言い換え（themes は []）。A〜D の出力は今と同じ。story_picks は無くす（R2-27）。
  - tests/s_fixture.py：`S_WORKS`（仕事の量・時間・忙しさの作品 3 つ。aozora:101〜103、著者は別々。ndc は 101・103 が "NDC 913"、102 が "NDC 914"。どれも 3 章で、小説の 101・103 は 3 つ目の一節が作品の終わり）、`s_env(settings_file, tmp_path) -> Settings`（config_copy（Task 4）の写しに settings_in で settings を置いて読む（Settings.config_dir が写しになる）。m4 の build を works_def=WORKS＋S_WORKS・chunks=True で。W0007「仕事の量が多すぎて業務が終わらない」（仕事の量・時間・忙しさ。demand 3000 で自動の企画の上位5件に入る）を足す。load_s（stats=None）。S_FINDINGS を build_findings）、`target_of(d: dict) -> Target`（T_AFTER などの dict から、read_targets と同じ欄を写すだけ。確かめはしない。研究の台帳の無い config でも Target を作るため）。
- プロンプト：user のひな形はこのまま（FakePlanLLM と test がこの見出しで見分ける）。story_query_v1 は「悩み：{text}\n統計で見たこと：\n{brief}\nこの回で考える状態：{target}」、story_select_v1 は「形式：{format_name}\n悩み：\n{worries}\n\n統計で見たこと：\n{brief}\n\nこの回で考える状態：{target}\nこの回の答え：{answer}\n\n候補：\n{candidates}」（「この回の答え」の行は 2026-12-01 に足した。R2-45。story_query_v1 には足さない）。system は query_v1・select_v1 と同じ JSON の形で、query は paraphrase（「この回で考える状態」の中にいる人が、物語の中でどんな場面にいるか。{paraphrase_max}字以内）・hyde（その場面を描いた一節の要旨。{hyde_max}字以内）・どちらも数と年を書かず原文・作品名・著者名を作らない・themes は {themes} から 0〜3 個。select は候補の candidate_id から 1 つだけ・条件 4 つ（「この回で考える状態」の中にいる人の場面／数が数えない所（仕事のあと・家・頭の中・人との間）が描かれている／前後の文だけで状況が分かる／結末・教訓・助言の場面ではない）・reason の行は「重なる点を一文で（60字以内。数・年と、増え・減り・上がり・下がり・変わらない・続け・年々の言葉を書かない）」（check が止める言葉と同じ。止めても断りの文は LLM に渡らないので、プロンプトに書いておく。R2-35）・shows は「この場面が見せること」（2026-12-01 から、状態と答えに重なること。R2-45。60字以内。答えを書き写さない。数・年・増え方・研究の言葉・作者のねらいを書かない）・{rules}・返す形は `{"selected": [{"candidate_id": "…", "reason": "…", "shows": "…"}]}`。select の system は rules を入れて 400 字まで（R2-10。2026-12-01 に shows の行が 20 字ほど長くなったので、頭の役目の一文などを詰めて収める）。

- [ ] **Step 1: Write the failing tests**（p は `make_planner(s_env, llm=llm)`（llm は既定の FakePlanLLM。渡った文は llm.seen）、conn は p.conn、w は `p.worry("W0007")`、line は Task 5 の choose の答え、t は `read_targets(s_env.config_dir).get("t_after")`、q は `p.story_queries(w, line, t)`、B は `load_blocked_keywords(DEFAULT_CONFIG_DIR)`。long_line（brief 500 字の line）・long_t（target 40 字・answer 40 字（R2-29 の上限）の t。どちらも dataclasses.replace）・canon_scored は長さを決めた試しの値。S_FINDINGS は tests/s_fixture.py（Task 4）の研究の行。`six(title, author, section, cid)` は、作った 6 件の Scored を返す helper（title・author は題と著者の名前の字数、section は章の名前、cid は `cid.format(i=…)` に 1〜6 を入れた ID。著者の author_ids は別々・ndc "NDC 913"・source_id ""・一節 120 字・要旨 60 字・前後に 200 字ずつの context）

```python
def test_story_select_prompt_shows_the_brief_target_and_answer_and_fits(s_env, monkeypatch):  # R2-10・R2-28・R2-45
    # 悩みは W0007。p.search を six(…) を返す関数に差し替え、story_pick から回す（llm_select を直に呼ばない）
    # 題 3 字・著者 2 字：答えの行（48 字まで）を足しても、前後の文を全部入れて収まる長さ（2026-12-01 に題 10 字・著者 3 字から直した）
    monkeypatch.setattr(p, "search", lambda q, flt, **kw: six(title=3, author=2, section="第1章", cid="aozora:90{i}#1/q1"))
    p.story_pick(w, long_line, long_t, q)
    system, user = llm.seen[-1]  # 選ぶ呼び出し
    assert "この場面が見せること" in system and "増え・減り・上がり・下がり・変わらない・続け・年々" in system  # story_select_v1 の system
    assert "統計で見たこと：\n" + long_line.brief in user and "この回で考える状態：" + long_t.target + "\nこの回の答え：" + long_t.answer in user
    assert "{brief}" not in user and "{target}" not in user and "{answer}" not in user
    assert not any(f["claim_ja"] in system + user for f in S_FINDINGS)  # 研究の一文は渡さない
    assert user.count("｜前：") == user.count("｜後：") == 6 and len(system) + len(user) <= 3500
    # 本番の長さ：題 30 字・著者 15 字・章 40 字（short_section で 31 字）・ID 19 字（aozora:000783#12/q1 の形）の 6 件
    monkeypatch.setattr(p, "search", lambda q, flt, **kw: six(title=30, author=15, section="あ" * 40, cid="aozora:00078{i}#12/q1"))
    p.story_pick(w, long_line, long_t, q)
    system, user = llm.seen[-1]
    assert len(system) + len(user) <= 3500 and user.count("｜「") == 6 and user.count("｜後：") < 6  # 後ろの候補から「｜後：」を外して収める
    assert "｜前：" not in p.story_line(canon_scored)  # canon は context_text が空
def test_story_query_is_cached_by_brief_and_target(s_env):  # Review Focus 5・R2-28
    q1 = p.story_queries(w, line, t)
    system, user = llm.seen[-1]  # 言い換えの呼び出し（fill が {brief}・{target} を残さない＝extra を渡した）
    assert line.brief in user and t.target in user and "{brief}" not in user and "{target}" not in user
    assert t.answer not in user  # 言い換えに答えは渡さない（R2-45）
    q2 = p.story_queries(w, line, t)
    assert llm.calls["story_query"] == 1 and q1 == q2 and q1.text == w["text_general"]
    assert conn.execute("SELECT count(*) FROM query_cache WHERE worry_key = ? AND prompt_ver = 'story_query_v1'",
                        (f"story:{text_sha(line.brief + chr(10) + t.target)}",)).fetchone()[0] == 1
    p.story_queries(w, line, replace(t, answer="仕事の終わりは、自分で決められる"))
    assert llm.calls["story_query"] == 1  # 答えだけが変わっても控えを使う
    p.story_queries(w, line, replace(t, target="休みの日も、仕事の段取りを考えてしまう"))
    assert llm.calls["story_query"] == 2
def test_story_pick_is_one_with_what_the_scene_shows(s_env):  # R2-27・R2-35
    pick, by_llm = p.story_pick(w, line, t, q)
    assert by_llm and pick["reason"] and shows_problem(pick["shows"], blocked=B) is None
    for llm in (FakePlanLLM(broken_select=True), FakePlanLLM(story_reason="2025年の統計と重なる"), FakePlanLLM(story_shows="研究でも確かめられた重さ"),
                FakePlanLLM(story_shows="病院に通う姿")):  # 除外の言葉は、story_pick が config の blocked_keywords.yaml で止める
        pick, by_llm = make_planner(s_env, llm=llm).story_pick(w, line, t, q)
        assert not by_llm and pick["shows"] == "" and pick["reason"].startswith("検索の順位で選んだ")
def test_what_the_scene_shows_is_checked():  # R2-35
    assert shows_problem("家に帰っても、しなければならないことが頭を離れない姿", blocked=B) is None
    for bad, word in (("", "空"), ("あ" * 61, "60字"), ("2025年の重さ", "数"), ("昭和の働き方", "数"), ("昔より重くなった仕事", "移り変わり"),
                      ("研究でも確かめられた重さ", "研究"), ("漱石が伝えたかった重さ", "作者のねらい"), ("病院に通う姿", "除外")):
        assert word in shows_problem(bad, blocked=B), bad
def test_story_kinds_of_ndc():  # R2-37
    kinds = [story_kind({"ndc": n, "source_id": ""}) for n in ("NDC 913", "NDC K913", "NDC 933", "NDC 914", "NDC 915", "NDC 911", "NDC 159", "NDC 210", "")]
    assert kinds == ["小説", "小説", "小説", "随筆", "日記", "詩", "哲学", "その他", ""]
    assert story_kind({"ndc": "", "source_id": "legge-lunyu"}) == "古典"
def test_format_s_puts_the_story_last():  # R2-43。Step 3 で足す config/formats.yaml の S
    spec = yaml.safe_load((DEFAULT_CONFIG_DIR / "formats.yaml").read_text("utf-8"))["formats"]["S"]
    ch = {c["role"]: c for c in spec["chapters"]}
    assert [c["role"] for c in spec["chapters"]] == ["opening", "stats_now", "stats_past", "study", "coping", "story", "ending"]
    assert spec["passages"] == {"min": 1, "max": 1} and ch["study"]["optional"] and "summary" not in ch
    assert [a + b for a, b in zip(ch["story"]["target_sec"], ch["story"]["fact_sec"])] == [150, 200]  # 事実が付けば 150〜200 秒
    # 統計の 2 章の下の端の和（270）≥ 物語の章の上の端（事実の秒を足して 200）。どう割り振っても統計の 2 章 ≥ 物語の章
    assert ch["stats_now"]["target_sec"][0] + ch["stats_past"]["target_sec"][0] >= ch["story"]["target_sec"][1] + ch["story"]["fact_sec"][1]
def test_plan_refuses_unknown_letters_and_s_until_its_planner_exists(s_env):  # R2-2。Task 7 で S の行を消し、名前を test_plan_refuses_unknown_letters にする
    p.formats["E"] = p.formats["D"]
    for fmt, why in (("E", "形式 E はありません"), ("S", "形式 S の企画は、まだ作れません")):
        with pytest.raises(PlanError, match=why):
            p.plan(fmt, worry_id="W0007", now=NOW)
```
  ほかに：test_story_never_picks_a_work_ending_and_rotates_kinds（s_env の索引は has_marks で、`index.mask(Filter(exclude_ending=True))` は 101・103（小説）の 3 つ目の一節を外し、102（随筆）は外さない。`p.search` を、101#1（小説）・102#1（随筆）の順を返し、渡った Filter を控える関数に差し替え → `story_pick(w, line, t, q)[0]["candidate_id"] == "aozora:101#1/q1"`、`recent_kinds={"小説"}` なら "aozora:102#1/q1"。控えた Filter は exclude_ending=True）、test_index_marks_the_end_of_a_work（小説の chunks の作り：section が 1 つの 20 チャンク → seq 19・20 が ending。3 つの section で最後が 1 チャンク → その 1 つ。最後の section が 10 チャンク中 6 → seq 10 だけ。随筆（914）・チャンクが 2 つまでの小説・canon・chunks の無い作品は False）、test_an_old_index_has_no_marks（_rewrite_cache（test_plan.py:406）で ndc・ending の列を外した候補表 → has_marks は False で、exclude_ending でも何も外れない）、test_context_window（`{"context_text": "あ"*150 + "Q"*20 + "い"*100, "quote_text": "Q"*20}` → `("あ"*120, "い"*60)`、context が空・一節が見つからない → `("", "")`）、test_unsafe_story_works_and_the_intervals（表が無ければ `set()`。`CREATE TABLE synopses(work_id TEXT, issues TEXT)` に ('aozora:101', '安全：死因を避けられない') と、安全の問題が1つ目でない ('aozora:103', '長さ：…；安全：死因を避けられない') → `unsafe_story_works(conn) == {"aozora:101", "aozora:103"}` で、どちらも選ばれない。usage に直近の回で aozora:102 → aozora:102 も選ばれない）。tests/test_canon.py：test_format_s_can_pick_a_canon_passage（canon の索引を作り（test_candidates_reach_the_search_index と同じ）、load_s と W0007 を足し、`p.search` を canon:lunyu:1.1 が先の並びに差し替え、FakePlanLLM() → `p.story_pick(w, line, t, q)[0]["candidate_id"] == "canon:lunyu:1.1"`。t は `target_of(T_AFTER)`（kenv の config には S_FINDINGS が無いので、read_targets では作らない）。canon の ending は False）。

- [ ] **Step 2:** Run `uv run pytest tests/test_story_search.py tests/test_canon.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces と 2 つのプロンプトのファイル。config/formats.yaml の D の後に §6.1 の `S:` をそのまま足す（2026-12-01 の版：passages {1, 1}・study（optional）・coping の tested_sec・bare_sec・finding_sec・coping のあとに story（target_sec [130, 170]・facts 2・fact_sec [20, 30]）・summary の章なし。R2-43。A〜D は1字も変えない。allowed_formats は文字の "ABCD" を回すので、S を足しても A〜D の回し方は変わらない）。同じ commit で Planner.plan（planner.py:312-336）に止めを入れる：("A", "B", "C", "D", "S") に無いか self.formats に無い文字は PlanError「形式 {fmt} はありません（A〜D・S）」、fmt == "S" は PlanError「形式 S の企画は、まだ作れません」（一時の止め。Task 7 が _plan_s への道に置き換える）。
- [ ] **Step 4:** Run `uv run pytest tests/test_story_search.py tests/test_canon.py tests/test_plan.py tests/test_index_api.py tests/test_llm_cli_m2.py -v` → PASS（test_query_transform_is_cached・test_fallback_and_d_needs_llm もそのまま）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：統計の要約と的の文で物語を探し、同じ状態の一節を1つ選ぶ（作品の終わりを外し、種類を回す）"`

### Task 7: 形式 S の企画（§6.1・§6.6・§6.7・§6.9・§6.12）

**Files:**
- Modify: `src/koten/script/schema.json:12`（"S"）、`src/koten/db.py:52`（注に S）、`src/koten/script/run.py:116-130`（run_script の始めに形式 S の止め。段3 で外す）
- Modify: `src/koten/plan/planner.py:1-9`・`:41-48`・`:59-74`・`:846-902`（refresh_facts：901 行は消さずに、S は PLAN_SCHEMA_VERSION_S、ほかは今どおり PLAN_SCHEMA_VERSION。S の章は s_range と spill_to_stats）、plan の S の行（Task 6 の一時の止めを _plan_s に）と question、story_pick に last_select_tokens、StatsShortError・NoTargetError・_recent_plans・recent_stat_sources・_plan_s・_thesis・_chapters_s・s_range・spill_to_stats を足す
- Modify: `src/koten/cli.py:1223-1265`（_planner）・`:1308-1390`（plan。`--question` と dry-run の4行）、`config/settings.toml:168-178`（[episode]・[recency]）と [storyline]
- Modify: `docs/SPEC.md:96`（§3）・`:306-318`（§8.5 に S。表の S の行の中身は formats.yaml の description と同じ「統計で今と昔を知って問いを立て、研究と提案で答え、最後に物語の一つの場面で振り返る」・一節の数 1）・`:335`（§8.7 の人の一言の枠：形式 S は、まとめを兼ねる物語の章。R2-43）・`:606`（§12）・`:630`（§14）、`docs/decisions.md`（D-040「形式 S を標準にし、形式の数の決まりを中身の変化で置き換える」：Q5 の a・§6.9。2026-11-30 の足し（的と研究の最近 5 回・物語の種類・問いの言い回しと確かめ方の形の回し方。R2-30・R2-32・R2-37）も）
- Test: `tests/test_plan_s.py`（新）、`tests/test_plan.py:38-47`（make_planner に cfg。config_dir は s.config_dir）、`tests/test_story_search.py`（Task 6 の test の S の行を消し、名前を直す）

**Interfaces:**
- Consumes: Task 1 の `key_sha`・`parse_key`、Task 4 の `read_targets`・`TargetsError`・`choose_target`・`coping_basis`・`study_findings`・`owner_ok`・`target_sha`・`strength_label`・`APPROACH_JA`・`load_findings`、Task 5 の `choose`・`StorylineError`、Task 6 の `story_queries`・`story_pick`・`story_kind`、`load_blocked_keywords(self.config_dir)`。
- Produces:
  - `PLAN_SCHEMA_VERSION_S = "1.4"`、PlanConfig の `stat_episodes: int = 5`・`skip_series: tuple[str, ...] = ()`
  - `class StatsShortError(PlanError)`（StorylineError の文のまま）・`class NoTargetError(PlanError)`（R2-30 の文）
  - `Planner.plan(…, question: str | None = None)`：S は worry() → force でなければ check_worry_cluster → `_plan_s(worry, now, question=question)`（Task 6 の一時の止めを置き換える。R2-2）。S でない形式に question があれば PlanError「--question は形式 S だけ」。
  - `Planner._recent_plans(self, n: int) -> list[dict]`（取り消していない回の plan_json を新しい順に n 件。読めない JSON は飛ばす）。`Planner.recent_stat_sources(self) -> set[str]`（R2-7。KeyFormatError の記号は飛ばす）。最近の的と研究は同じ stat_episodes 件の thesis.target_id と chapters[].finding_ids（R2-30・R2-32）、最近の物語の種類は直近 2 つの S の企画の story の章の kind（R2-37）。
  - `Planner._plan_s(self, worry, now, *, question=None) -> dict`（R2-28 の順）：`q = self.queries(worry)` → `choose(self.conn, worry["text_general"], q.themes, encoder=self.encoder, query_prefix=self.cfg.query_prefix, recent=self.recent_stat_sources(), blocked=…, skip_series=set(self.cfg.skip_series), now=now)`（StorylineError は StatsShortError）→ targets＝`read_targets(self.config_dir, names=…)`（names は SSD の persons。data.py:126 と同じ。TargetsError は PlanError「的の一覧に問題がある（…）」）→ target＝`--question` の鍵か choose_target（無ければ NoTargetError）→ basis＝coping_basis、study＝study_findings（exclude は basis の why・tested）→ thesis＝`_thesis(worry, target, basis, targets.howto_forms, question)`（R2-30・R2-41）→ `sq = self.story_queries(worry, line, target)` → `pick, by_llm = self.story_pick(worry, line, target, sq, recent_kinds=…)` → `_chapters_s(…)` → `_plan_json("S", [worry], q.themes, chapters, [pick], by_llm, [q, sq], now)` に `schema_version "1.4"`・`storyline`（as_json）・`stats {記号: key_sha}`・`thesis`・`notes`・`synopses {}`・`scenes {}` を足す。blocked はどれも `load_blocked_keywords(self.config_dir)`、themes はどれも同じ q.themes（§6.4 の、悩みのテーマを合わせて 3 つまで・悩み自身のものが先）。
  - notes（この順で、あるものだけ）：basis.notes（R2-31）、「物語の当たりが弱い（選び役が選べず、検索の 1 位を使った。作り直すか、悩みを替えるかを決める）」（by_llm でないとき）、「的 {id} の文は、オーナーがまだ確かめていない（uv run koten targets list）」（owner_ok でないとき）、「索引に作品の終わり・種類の印が無い（uv run koten index build で作り直す）」（index.has_marks でないとき）。
  - `Planner._chapters_s(self, worries, line, pick, *, themes, target, basis, study) -> list[dict]`：S の章の順（formats.yaml の並び＝opening・stats_now・stats_past・study・coping・story・ending。R2-43）に、どの章にも stat_ids・candidate_ids・worry_ids・finding_ids・ref_ids（cli.py:1381・:1384 が直に引く）。worry_ids はどの章も `[worry_id]`（悩みの ID 1 つ）。candidate_ids は story だけ `[pick["candidate_id"]]`（dict でなく ID の文字。cli.py:1384-1385 は rows[cid] で ID から引く）で、ほかの章は []。stats_now＝`line.now_keys()`。stats_past＝`line.past_keys()`。study は study があるときだけ（finding_ids＝study・`heading`＝target.study_heading）。coping＝`basis {"why", "tested", "differs"}` と finding_ids（why・tested の空でないもの。この順）。story＝synopsis_ids []・scene_ids []・`shows`・`kind`（story_kind）・`_attach_facts(ch, spec, [pick], …)`・`human_take: True`（summary の章は無いので、まとめを兼ねる story に。R2-43。A〜D の _chapters の「summary か compare」は変えない）。秒は R2-38、章の ID は ch0〜。
  - `s_range(spec: dict, ch: dict) -> tuple[int, int]`・`spill_to_stats(chapters: list[dict], total: int) -> None`（planner.py。_chapters_s と refresh_facts が使う。R2-38）
  - `Planner.story_pick`（Task 6）：選ぶ呼び出し（llm_select）のあと、self.llm の `stats`（Counter）に `"prompt_tokens"` の鍵があるときだけ（OllamaLLM）、その前後の `llm.stats["prompt_tokens"]` の差を、同じ前後の `llm.stats["calls"]` の差で割った整数（1 回の入力のトークン。選び役が書き直すと同じプロンプトを何度か送るので、足した数では比べない）を `self.last_select_tokens` に残す。stats の無い LLM と、stats はあっても prompt_tokens を数えない LLM（ClaudeCLILLM は calls・費用・時間だけ。Counter なので無い鍵は 0 と読め、0 トークンと出てしまう）は None。`Planner.last_select_tokens: int | None` は初め None。R2-10。
  - `run_script`（run.py:116）：始めに、企画の形式が S なら ScriptStateError「形式 S の台本は段3 で作れるようになります（今 台本まで作るなら --format A〜D で企画する）」。LLM は呼ばない。段3 で外す。
  - CLI plan：`--format` があればその文字。無くて `--theme` か `--work` があれば `p.allowed_formats()`（今どおり）。どちらも無ければ `s.section("episode").get("default_format")`、その鍵が無ければ `p.allowed_formats()`（R2-3）。help は「A〜D・S（省くと settings の episode.default_format。--theme・--work のときと、その鍵が無いときは A〜D を続かないように選ぶ）」。`--question`（help「形式 S の問い：言い回しの番号（1〜3）か的の鍵（uv run koten targets list）」）を p.plan に渡す。S の表示は `  統計の数字 {n} 個（今の値 {a}・昔と比べる組 {b}）`（CLI は企画の JSON だけを持つので、n は `storyline["numbers"]`（Task 5 の as_json）、a・b は storyline の items の kind が now・past の数）、項目ごとに `    今の値 {key}　{years}　{label}　理由：{reason}`・`    昔と比べる {key}　{years} {move}　{label}　理由：{reason}`、storyline の breaks ごとに `    区切りの一文：{text}`、`  要約：{brief の行を「／」で}`、章の行は今の形（S の章は研究があれば `　研究 {ID}, …` を足す）。章のあとに 4 行（2026-11-30 オーナー：提案 2 章。§6.7。並びは回の章の順で、2026-12-01 に 問い → 研究 → 提案 → この場面 にした。R2-46）：
    - `  問い：{question_first}。{question_second}。（答え：{answer}。的 {target_id}・言い回し {question_no}）`
    - `  研究とその強さ：なぜ {ID}（{strength_label}）／試した方法 {ID}（{strength_label}。手：{APPROACH_JA}）／違う結果 {ID}（{strength_label}）／今の働く人では {ID}（{strength_label}）・…`（無い所は `なぜ なし`・`試した方法 なし（試した研究なし）`・`違う結果 なし（台帳に当たる行が無い。§6.6）`・`今の働く人では なし（章を作らない）`。違う結果の ID は basis.differs が None でないときだけで、段2 はいつも なし（R2-31））
    - `  提案とその根拠：{proposal.text}（試した研究 {tested} の手）`（untested は `（関係の研究 {why} から考えた手）`、why も無ければ `（研究なし）`）
    - `  この場面が見せること：{shows}`（空なら `  この場面が見せること：（無い。物語の当たりが弱い）`）
    そのあと notes を 1 つずつ `  ※{注}`（黄色）。dry run で `p.last_select_tokens` が None でなければ「  選び役の入力 {n} トークン（num_ctx 4096 − 出力 1024 = 3072 まで）」。自動の企画で試した悩みが全部 StatsShortError か NoTargetError なら最後に「  形式 S は、統計の系列があるテーマの悩みで作れます（uv run koten stats list と uv run koten worries list --status active で選び、--worry で渡す）」、NoTargetError が 1 つでもあれば続けて「  的の一覧に無いテーマの悩みは、Claude が config/coping_targets.yaml に的を下書きし、オーナーが確かめてから作れます（uv run koten targets list）」。
  - settings：`[episode] default_format = "S"`、`[recency] stat_episodes = 5`、`[storyline] skip_series = ["lfs_at_work_employees"]`（R2-8）。_planner が読む。

- [ ] **Step 1: Write the failing tests**（s_env・NOW・make_planner は tests/test_plan.py と同じ。make_planner に `cfg: PlanConfig | None = None` のキーワードを足し（今は無い）、config_dir は `s.config_dir`（env の settings は DEFAULT_CONFIG_DIR のまま。config.py:97）。この file の Planner は `cfg=S_CFG`（`S_CFG = PlanConfig(skip_series=("s_deno",))`）で作り、CLI の test は s_env の settings（config の写し）に `[storyline] skip_series = ["s_deno"]` を足す。`planned_s(s_env)` は W0007 の S の企画。的の一覧は `write_targets(s_env.config_dir, …)` で替える）

```python
def test_plan_s_shape(s_env):  # R2-43：物語は最後のまとめの章（2026-12-01 オーナー：a）
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert [c["role"] for c in plan["chapters"]] == ["opening", "stats_now", "stats_past", "study", "coping", "story", "ending"]
    assert [c["chapter_id"] for c in plan["chapters"]] == [f"ch{i}" for i in range(7)]
    assert (plan["schema_version"], plan["format"], plan["format_name"]) == ("1.4", "S", "統計から考える")
    sec = {c["role"]: c["target_sec"] for c in plan["chapters"]}
    assert plan["target_total_sec"] == sum(sec.values()) == 720 and sec["stats_now"] + sec["stats_past"] >= sec["story"]
    assert set(plan["stats"]) == {k for c in plan["chapters"] for k in c["stat_ids"]} and plan["storyline"]["brief"]
    story = next(c for c in plan["chapters"] if c["role"] == "story")
    lo, hi = (150, 200) if story["fact_ids"] else (130, 170)  # 物語で振り返る章：事実が付けば 150〜200 秒
    assert lo <= sec["story"] <= hi
    assert len(story["candidate_ids"]) == 1 and story["shows"] and story["kind"]  # 試しの作品はどれも NDC がある
    assert story["synopsis_ids"] == story["scene_ids"] == [] and plan["synopses"] == plan["scenes"] == {}
    assert all({"stat_ids", "candidate_ids", "worry_ids", "finding_ids", "ref_ids"} <= set(c) for c in plan["chapters"])
    assert [c["role"] for c in plan["chapters"] if c.get("human_take")] == ["story"]  # summary の章は無く、人の一言の枠は物語の章
def test_thesis_and_research_come_from_the_list(s_env):  # R2-29〜R2-32・R2-41
    plan = planned_s(s_env)
    th, ch = plan["thesis"], {c["role"]: c for c in plan["chapters"]}
    assert (th["target_id"], th["question_no"], th["howto_no"], th["question_first"]) == ("t_after", 1, 1, QUESTIONS[0]["first"])
    assert th["proposal"] == {"kind": "tested", "tested": "FN-s-try", "why": "FN-s-why", "text": TRY_TEXT} and "{howto_note}" not in th["howto"]
    assert ch["coping"]["basis"] == {"why": "FN-s-why", "tested": "FN-s-try", "differs": None} and ch["coping"]["finding_ids"] == ["FN-s-why", "FN-s-try"]
    assert ch["study"]["finding_ids"] == ["FN-s-study1", "FN-s-study2"] and ch["study"]["heading"] == "今の働く人では"
    assert all(ch[r]["finding_ids"] == [] for r in ("opening", "stats_now", "stats_past", "story", "ending"))
def test_coping_without_research_is_short_and_the_rest_goes_to_stats(s_env):  # R2-31・R2-38・R2-43
    write_targets(s_env.config_dir, [T_OTHER])  # 仕事の量・why 空・tested なし（台帳に t_other の行は無い）
    plan = make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert [c["role"] for c in plan["chapters"]] == ["opening", "stats_now", "stats_past", "coping", "story", "ending"]
    sec = {c["role"]: c["target_sec"] for c in plan["chapters"]}
    assert "study" not in sec and 45 <= sec["coping"] <= 75 and plan["target_total_sec"] == 720
    assert sec["stats_now"] + sec["stats_past"] > 180 + 150  # 上の端を超えて回る（上の端の和は事実が付いても 680 秒）
    assert sec["stats_now"] + sec["stats_past"] >= sec["story"]
    assert plan["thesis"]["proposal"]["kind"] == "untested" and "試した研究なし" in plan["notes"]
def test_question_rotates_and_can_be_chosen(s_env):  # R2-30
    p = make_planner(s_env, cfg=S_CFG)
    p.save(p.plan("S", worry_id="W0007", now=NOW))  # t_after・言い回し 1・確かめ方 1
    assert p.plan("S", worry_id="W0007", now=NOW, force=True)["thesis"]["target_id"] == "t_other"  # 最近の 5 回の的は後ろ
    th = p.plan("S", worry_id="W0007", now=NOW, force=True, question="t_after")["thesis"]
    assert (th["target_id"], th["question_no"], th["howto_no"]) == ("t_after", 2, 2)
    assert p.plan("S", worry_id="W0007", now=NOW, force=True, question="3")["thesis"]["question_no"] == 3
    for bad, why in (("4", "1〜3"), ("t_lonely", "テーマ"), ("nope", "一覧に無い"), ("After", "一覧に無い")):  # 鍵の形でない文字も
        with pytest.raises(PlanError, match=why):
            p.plan("S", worry_id="W0007", now=NOW, force=True, question=bad)
    with pytest.raises(PlanError, match="形式 S だけ"):
        p.plan("A", worry_id="W0001", now=NOW, question="2")
def test_no_target_is_refused(s_env):  # R2-30
    write_targets(s_env.config_dir, [T_LONELY])
    with pytest.raises(NoTargetError, match="的が無い") as e:
        make_planner(s_env, cfg=S_CFG).plan("S", worry_id="W0007", now=NOW)
    assert "「仕事の量が多すぎて業務が終わらないとき、何ができるのか」" in str(e.value)
def test_refusals_and_versions(s_env):
    p = make_planner(s_env, cfg=S_CFG)
    p.formats["E"] = p.formats["D"]
    for fmt, wid, why in (("S", "W0001", "統計が足りない"), ("E", "W0007", "形式 E はありません")):
        with pytest.raises(PlanError, match=why):
            p.plan(fmt, worry_id=wid, now=NOW)
    assert refresh_facts(p.conn, planned_s(s_env), p.formats)["schema_version"] == "1.4"
    assert refresh_facts(p.conn, p.plan("A", worry_id="W0001", now=NOW), p.formats)["schema_version"] == "1.3"
def test_cli_default_format_s_and_the_dry_run(s_env, monkeypatch):
    # s_env の settings に test_cli_retrieve_and_plan と同じ書き換え（hash の model・bigram・偽の LLM）と [episode] default_format = "S"・[storyline] skip_series = ["s_deno"]
    r = CliRunner().invoke(app, ["plan", "--worry", "W0007", "--dry-run", *st])
    assert r.exit_code == 0 and "形式S 統計から考える" in r.output and re.search(r"統計の数字 \d+ 個（今の値 \d・昔と比べる組 \d）", r.output)
    assert "s_long@2018~2025　2018年→2025年 減った" in r.output and "区切りの一文：この数は、2024年の調査で問いの形が一部変わったので" in r.output
    assert f"問い：{QUESTIONS[0]['first']}。{QUESTIONS[0]['second']}。（答え：{T_AFTER['answer']}。的 t_after・言い回し 1）" in r.output
    assert "この場面が見せること：" in r.output and "研究とその強さ：なぜ FN-s-why（" in r.output and "／試した方法 FN-s-try（" in r.output
    assert "／違う結果 なし" in r.output
    assert f"提案とその根拠：{TRY_TEXT}（試した研究 FN-s-try の手）" in r.output
    out = r.output  # 章の行と 4 行は、回の章の順（R2-43・R2-46）。物語の章（ch5）に人の一言の枠
    assert out.index("  ch3 study（") < out.index("  ch4 coping（") < out.index("  ch5 story（") < out.index("  ch6 ending（")
    assert re.search(r"  ch5 story（\d+秒）.*※人の一言", out) and "summary（" not in out
    assert out.index("  問い：") < out.index("  研究とその強さ：") < out.index("  提案とその根拠：") < out.index("  この場面が見せること：")
def test_cli_auto_s_moves_on_when_stats_are_short(env, settings_file, monkeypatch):  # Review Focus 3
    # m4 の悩み（嫉妬・比較・孤独。系列なし）で default_format = "S" の自動の企画
    r = CliRunner().invoke(app, ["plan", "--dry-run", *st])
    assert r.exit_code == 2 and r.output.count("統計が足りない") == 5 and "--worry で渡す" in r.output
def test_cli_auto_s_moves_on_when_a_target_is_missing(s_env, monkeypatch):  # Review Focus 3
    # s_env の一覧を [T_LONELY] だけにし、test_cli_default_format_s_and_the_dry_run と同じ settings で自動の企画
    r = CliRunner().invoke(app, ["plan", "--dry-run", *st])
    assert r.exit_code == 2 and "W0007：形式S は作れません：的が無い" in r.output and "config/coping_targets.yaml に的を下書き" in r.output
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
def test_story_pick_records_the_select_tokens(s_env):  # R2-10
    # CountingLLM：FakePlanLLM に stats = Counter() を持たせ、complete のたびに stats["calls"] に 1、stats["prompt_tokens"] に 100 を足す（OllamaLLM の形）
    p = make_planner(s_env, llm=CountingLLM(), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens == 100  # 選ぶ呼び出しの分だけ（言い換えは数えない）
    p = make_planner(s_env, llm=CountingLLM(broken_select=True), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens == 100  # 3 回書き直しても 1 回分
    p = make_planner(s_env, llm=FakePlanLLM(), cfg=S_CFG)
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens is None  # stats の無い LLM
    p = make_planner(s_env, llm=CallsOnlyLLM(), cfg=S_CFG)  # stats に calls だけを足す（ClaudeCLILLM の形）
    p.plan("S", worry_id="W0007", now=NOW)
    assert p.last_select_tokens is None  # prompt_tokens を数えない LLM は 0 でなく None
def test_script_schema_accepts_format_s():
    script = {**MINIMAL_SCRIPT, "format": "S"}  # schema.json の必須の鍵だけの台本（章 3 つ・段落 1 つずつ）
    assert not [e for e in schema_errors(script) if e.startswith("format")]  # schema_errors は run.py:47
```
  ほかに：Task 6 の test_plan_refuses_unknown_letters_and_s_until_its_planner_exists から S の行を消し、名前を test_plan_refuses_unknown_letters にする（S は _plan_s に届く。test_refusals_and_versions の E の行はそのまま）。test_recent_stat_sources_reads_old_and_new_plans（保存した S の企画と、chapters の stat_ids が ["anzen_r7_amount"] の 1.3 の企画 → `{"s_long", "anzen_r7_amount"} <= p.recent_stat_sources()`）、test_recent_findings_and_kinds_go_back（一覧が [T_AFTER] だけのとき、保存した S の企画のあとの企画（force）は study が FN-s-study3・FN-s-study1（R2-32）、story_pick に渡る recent_kinds は保存した企画の story の kind（R2-37））、test_saved_s_plan_reads_in_episode_data（`p.save(plan)` の回を EpisodeData.load → `set(data.stats) == set(plan["stats"])`・`data.stat_issues == []`。R2-26）。refresh_facts のあとも storyline・stats・thesis・basis・shows はそのまま、合計は 720（R2-38）。章の順と人の一言の枠（story）もそのままで、事実を付け直して story が延びても stats_now＋stats_past ≥ story（R2-43）。

- [ ] **Step 2:** Run `uv run pytest tests/test_plan_s.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。
- [ ] **Step 4:** Run `uv run pytest tests/test_plan_s.py tests/test_story_search.py tests/test_plan.py tests/test_facts.py tests/test_findings.py tests/test_targets.py tests/test_script_refs.py tests/test_media_prepare.py -v` → PASS（test_cli_retrieve_and_plan・test_allowed_formats_avoids_three_in_a_row は今のまま）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：形式 S の企画（統計の章・回の問いと答え・今の働く人では・対処法の組・最後に物語1つ・版 1.4）と、既定の形式を S に"`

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
- [ ] **Step 6:** 下書き lfs_long_hours_share（分子 lfs_long_hours・分母 lfs_at_work_employees・digits 1・label は Claude の下書き）を docs/research/2026-11-29-source-drafts.json に書き、別の AI の見直し役が label・区切りを確かめ、`uv run koten sources merge --drafts docs/research/2026-11-29-source-drafts.json --from <{} だけの JSON> --accept-rest` で AI の行として入れて push（Task 5 の Step 6 と同じ書き方。--from は省けない（cli.py の sources_merge に既定値が無い）。--drafts を省くと docs/research の下書きを全部取り込み、AI の行を全部の下書きで書き直す。`git commit -m "段2：週60時間以上の人の割合の系列を台帳に入れる"`）。Mac の `uv run koten stats fetch` → `uv run koten db init` → push で点ができる。

### Task 11: 年ごとの注（§6.11。2026-11-29 承認）

前の task はこれに頼らない（R2-22）。2026-11-30 に設計の §6.11 に from の注（Claude の判断）が足され、オーナーが系列の決め（5a・6b・7a・8b・9b。§5.12）をしたので、from の注（R2-40）と Step 6 の注を足した。

**Files:**
- Modify: `src/koten/stats/series.py:29-34`（SERIES_COLUMNS）・`:144-168`（Series）・`:670-692`（parse_series）・`:463` 以下（series_problems）・`:1158-1179`（check_sha）
- Modify: `src/koten/db.py:307-337`（列）・`:380`（_add_missing_columns）・`:482-570`（load_series。行を作る所は :550-564）、`config/stat_series.csv:1`（見出し）
- Modify: `src/koten/script/placeholders.py`（format_stat・format_compare）、`src/koten/stats/keys.py`（series_from_ssd が SSD の year_notes の JSON を YearNote の tuple に読む・series_entry）、`src/koten/plan/storyline.py`（組の P1）
- Modify: `src/koten/sources/check.py:976-1012`（_series_row）・`:1016`（GROWTH_FROM_DRAFT）・`:637-692`（_series_item）、`src/koten/sources/page.html`（cardSeries の注）
- Create: `tests/test_stat_year_notes.py`、`tests/data/owner_rows_20261129/` と `tests/owner_rows.py`（Task 10 と同じ凍らせた写しと helper。Task 10 がまだなら、ここで作る）
- Modify: `docs/stat_series.md`（year_notes と from の書き方、§5.12 の決め（R2-39））

**Interfaces:**
- Produces:
  - SERIES_COLUMNS の joins の後に `year_notes`（JSON `[{"year": "YYYY", "note": "…", "from": true}]`。from は任意。R2-40）。`@dataclass(frozen=True) class YearNote: year: str; note: str; since: bool = False`（since は JSON の from）。Series の最後（note の後）に `year_notes: tuple[YearNote, ...] = ()` を置く（SERIES_COLUMNS の並び（joins の後）とは別。joins のすぐ後ろに既定値つきで置くと、後ろの欄に既定値が無いので dataclass が作れない。既定値が無いと、Series(...) を全部の欄のキーワードで作る tests/test_stat_files.py:20 と tests/test_estat.py:131 が TypeError になる）。parse_series は year_notes の文字を YearNote の tuple にして渡す。series_problems：空か JSON の配列、year は 4 桁で重ならない、note は空でない・年を入れない（_LABEL_YEAR_RE）・appId なし、from は true か無し。
  - check_sha は year_notes があるときだけ入れ、from はあるときだけ足す（無い系列の sha は今と同じ。R2-22・R2-40）。SSD の stat_series に `year_notes TEXT`（_add_missing_columns で古い DB にも）。
  - 答え：使う年に注があれば `"year_notes": ["{period_label}は{note}", …]`（from の注は、年1 < その年 ≤ 年2 の比べる文と、その年の点を読む今の値の文に「{period_label}から、{note}」。R2-40）。format_compare・format_stat は閉じ括弧の終わりに「。」でつなぐ（指数の基準があれば 基準・調査名・注 の順。R2-14）。
  - storyline：組の P1 は、同じ区切りで 5 年以上前の数のある点のうち、注の無い組（R2-40）になるいちばん古い点を先に（無ければ今どおり）。取り込み：AI の行と growth は下書きの year_notes を入れる（GROWTH_FROM_DRAFT に足す）。カードの年ごとの表で、注のある年に注を出す。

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
def test_from_notes_follow_the_years(kdb):  # R2-40。kosai（分・社会生活基本調査・2016 "30"・2021 "25"・2025 "22"・year_notes [{"year": "2021", "note": "友達とのメール・SNSでのやり取りも入る", "from": true}]）
    assert say("kosai@2016~2021").endswith("（社会生活基本調査。2021年から、友達とのメール・SNSでのやり取りも入る）")
    assert say("kosai@2021").endswith("（社会生活基本調査、2021年。2021年から、友達とのメール・SNSでのやり取りも入る）")
    assert say("kosai@2021~2025").endswith("（社会生活基本調査）") and say("kosai@2025").endswith("（社会生活基本調査、2025年）")  # どちらの年もその年から後
```
  ほかに：test_check_sha_without_year_notes_is_unchanged（test_check_sha_of_a_series_without_joins_is_the_same_as_before と同じ形）・test_year_notes_rules（形・4桁・重なり・空の注・注の中の年）・test_storyline_prefers_a_pair_without_notes（2010 に注・2011 は注なし → 組は 2011~2025。2012 に from の注なら、2012~2025 を 2011~2025 より先に）・test_card_shows_the_year_notes（from の注は「{年}から、」で出る）。

- [ ] **Step 2:** Run `uv run pytest tests/test_stat_year_notes.py -v` → FAIL。
- [ ] **Step 3: Implement** as in Interfaces。config/stat_series.csv は手で書かない（Global Constraints）：`uv run python -c "from koten.config import DEFAULT_CONFIG_DIR as c; from koten.stats.series import read_series_rows as r, write_series_rows as w; w(c, r(c))"` で、新しい SERIES_COLUMNS で書き直す（どの行も year_notes は空。Task 10 の Step 6 のあとなら 12 行）。書いたあと、凍らせた写し（test_owner_rows_keep_their_sha_with_year_notes）と実の台帳（書き直す前と後で `owner_shas(REPO_ROOT)` が同じ）の両方で、オーナーの 2 行の check_sha が変わらないことを確かめる。test_columns_and_files（列の数 24 → 25）と test_the_repo_ledgers_have_the_current_columns を合わせて直す。
- [ ] **Step 4:** Run `uv run pytest tests/test_stat_year_notes.py tests/test_stat_series.py tests/test_stat_series_db.py tests/test_sources.py tests/test_stat_keys.py tests/test_storyline.py tests/test_stat_files.py tests/test_estat.py -v` → PASS（test_stat_files.py と test_estat.py は Series を全部の欄のキーワードで作る）。続けて `uv run pytest -q` → 失敗 0（件数は前の task より減らない）、`uv run ruff check .` → All checks passed。
- [ ] **Step 5:** Commit：`git commit -m "段2：年ごとの注（year_notes）を比べる文と今の値の文に添える（§6.11）"`
- [ ] **Step 6:** kokumin_seikatsu_kurushii の注（1995 兵庫県を除く・2011 岩手県・宮城県・福島県を除く・2012 福島県を除く・2016 熊本県を除く。行の note の「CSV の注1〜4」から）を、その系列の下書き（docs/research/2026-11-27-source-drafts.json）に書き、見直し役が確かめて `uv run koten sources merge --drafts docs/research/2026-11-27-source-drafts.json --from <{} だけの JSON> --accept-rest`（AI の行。Task 5 の Step 6 と同じ書き方。--drafts を省くと下書きを全部取り込む）→ push。郵送・ネットの回答が加わった年が比べる区間にあれば、その年に from の注（例「ネットでも答えられる」）も同じ下書きに足す。オーナーの行も、最新の区切りの中にその年があれば下書きに足す（2026-11-30 オーナー：7a。§5.12）。段1 の系列の note にある、区切りにしていない推計のしかたの変化のうち、役所がその年の概況・表で前の年と並べているもの（例：shuro_paid_leave の 2018 年）にも、その年に from の注を足す（2026-11-30 オーナー：5a。§5.12）。郵送・ネットの年（7a）も、台帳の note だけでなく、各年の調査の概要の「調査の方法」で確かめる（段1 の note は 5a・7a を決める前に書いた）。anzen_strong_stress（オーナーの行）の 2013 の注も足す。オーナーの行の変更（7a・5a の注、Task 5 の Step 6 の say、anzen_strong_stress の 2013 年の注）は 1 つの下書き（docs/research/2026-11-30-owner-rows-drafts.json）にまとめ、`uv run koten sources page --drafts docs/research/2026-11-30-owner-rows-drafts.json` でその行のカードのページを作ってアーティファクト「統計と研究の確かめ」に載せ、オーナーが押した結果を `uv run koten sources merge --drafts docs/research/2026-11-30-owner-rows-drafts.json --from 押した結果の JSON` で入れる（--accept-rest は付けない。押したカードだけが入る。Claude の判断。R2-34）。docs/decisions.md に「{その日} オーナーに知らせること」の節を日付つきで作り、足したものと確かめ直すカードを、問いではなく知らせとして書く。6b の社会生活基本調査の「交際・付き合い」の系列は、ほかのテーマの系列の作業で入れるときに 2021 の from の注「友達とのメール・SNSでのやり取りも入る」を付け、区切らない（R2-39）。

### Task 12: 文書と受け入れ（§6.8・§9・§10）

**Files:**
- Modify: `CLAUDE.md`（よく使うコマンドの plan の行：`--format` を省くと settings の episode.default_format（S）。統計の流れ・回の問いと答え・対処法の組・最後の物語1つを出し、`--question` で一覧の別の言い回しか別の的を選ぶ。`uv run koten targets list`／`targets accept --id …`（的の一覧。オーナーが確かめた行に印）の行を足す。「絶対に守ること」に「回の問い・答え・提案・確かめ方の文は、オーナーが確かめた的の一覧（config/coping_targets.yaml）からコードが差し込む。LLM に書かせない・言い換えさせない（2026-11-30 オーナー：1a・2a）」）
- Modify: `docs/SPEC.md` §4 の流れ・§5 の formats（形式 S：統計 → 問い → 研究 → 対処法 → 物語で振り返る（まとめ）。2026-12-01 オーナー：a。R2-43）と config/coping_targets.yaml・§7（episodes.format に S、findings の use・approach・target）・§11（settings の [episode] default_format・[retrieve] story_*・[recency] stat_episodes・[storyline] skip_series、CLI の plan（--question）と targets）。§2 の番組の説明の言い換えは段3b（§8.1）
- Modify: `docs/decisions.md`（状況の表の「統計から考える回（形式 S）段2 形式 S の企画」の行（計画のときに足した）を、作ったものと受け入れの条件（設計 §6.8）に書き直す。要確認の一覧に D-044「物語は 1 つ・物語の役目・回の問いと答え・対処法の順と的の一覧・物語は最後のまとめの章・語りの書き分け」（2026-11-29 オーナー：物語は 1 つ／2026-11-30 オーナー：1a・2a・3a・4a／2026-12-01 オーナー：a と語りの書き分け。R2-27〜R2-35・R2-38・R2-41・R2-43〜R2-46）と D-045「系列の区切りと年ごとの注の決め」（2026-11-30 オーナー：5a・6b・7a・8b・9b。R2-39・R2-40）を足す。末尾に「2026-11-29 段2 形式 S の企画で決めたこと」として R2-1〜R2-46 を日本語で（R2-27〜R2-41 は 2026-11-30 の作り直しの決め、R2-42 は計画の見直しで足した決め、R2-43〜R2-46 は 2026-12-01 の決め（物語を最後のまとめの章に・語りの書き分け）と書く）。R2 は 1 つずつ、オーナーの決めなら（2026-11-29 オーナー）か（2026-11-30 オーナー：1a など。Q1〜Q5 は 2026-11-26 オーナー：Q5 の a など）、ほかは（Claude の判断）と書く（計画の R2 に付けた印のまま。1 つの R2 に両方あれば、どこまでがオーナーの決めかを分けて書く））

- [ ] **Step 1:** 文書を書く（R2 の印は上のとおり。印の無い決めを書かない）。
- [ ] **Step 2:** Run `uv run pytest -q` → 失敗 0（1674 件より減らない）。Run `uv run ruff check .` → All checks passed。
- [ ] **Step 3:** Commit と push：`git commit -m "段2 形式 S の企画：手順と記録"` → `git push -u origin claude/koten-pipeline-m0-m1`。
- [ ] **Step 4:** オーナーに Mac のコマンドを渡す（受け入れは Mac。索引・悩み・SSD・e5・Ollama があるため。R2-23。Task 4 の Step 6・7 が済んでから）：

```sh
git pull
uv sync --extra ml
uv run koten db init
uv run koten findings build
uv run koten index build   # 作品の終わりと種類の印（R2-36・R2-37）。HDD をつなぎ、augment・update が動いていないときに
uv run koten targets list
for w in W0007 W0005 W0009 W0013 W0008; do uv run koten plan --worry $w --format S --dry-run --force; done
```
  悩みは W0007 と、W0005（休日も仕事のことが頭から離れない）・W0009（職場の人間関係がつらい）・W0013（将来が不安で何も手につかない）・W0008（仕事でミスをして上司に叱られ、引きずっている）（ID は config/worries_seed.csv の順）。どの回にもその悩みのテーマが出る（作れた回は見出しの行の「テーマ」、作れなかった回は「統計が足りない（…テーマ：…）」か「的が無い（テーマ：…）」）。受け入れは W0007 と、Step 5 を満たすほかの 2 つ。「統計が足りない」「的が無い」と出た悩みは数えないだけ。--force は 30 日の間隔のため（W0007・W0008・W0013 は 2026-12-24 ごろまで要る）。dry-run は何も保存しない。
- [ ] **Step 5:** 出力で確かめること（W0007 を含む 3 つ）：見出しの行に「（保存していません） 形式S 統計から考える」／「統計の数字 N 個（今の値 a・昔と比べる組 b）」で N が 5 以上／項目ごとに記号・期（年度の系列は「年度」）・組の動きの言葉・理由、昔と比べられない今の値には「区切りの一文」／章の行が opening・stats_now・stats_past・（study）・coping・story・ending の順で、ending のすぐ前の story の章に作品 1 つ（理由つき。物語は 1 つ。2026-11-29 オーナー。最後のまとめの章。2026-12-01 オーナー：a）と「※人の一言」、summary の章は無い（R2-43）／4 行（問い・研究とその強さ（なぜ・試した方法・違う結果・今の働く人では）・提案とその根拠・この場面が見せること。この順。§6.7・R2-46）があり、問い・答え・提案はオーナーが確かめた一覧の文のまま／「選び役の入力 n トークン」の n がどの悩みも 3072 以下／受け入れに数える 3 つの回には「作れません」が出ない（数えない悩みには「形式S は作れません：統計が足りない（…）」か「…：的が無い（…）」が出てよい）。※の注（「試した研究なし」「物語の当たりが弱い」「オーナーがまだ確かめていない」など）は出てよく、オーナーが読んで、作り直すか、悩みを替えるかを決める（提案 1 章）。W0007 なら、組に lfs_long_hours@2018~2025（2018年→2025年 減った・オーナーが確かめた（オーナーが注・say のカードを押す前なら、注の無い前の行のまま））、問い「仕事の重さは、働いている時間の中だけで終わるのか。終わらないなら、何ができるのか。」（的 after_work_mind・言い回し 1）、なぜ FN-detachment-offhours-2017、試した方法 FN-detachment-experiment-2020（手：考え方）、違う結果 なし、今の働く人では FN-detachment-demands-2017・FN-unfinished-tasks-2017、提案は一覧の tested の文（試した研究 FN-detachment-experiment-2020 の手）、労働安全衛生調査の今の値に区切りの一文、になるはず。数字が 5 個に届かない悩みは「統計が足りない」で作られないので数えない（将来への不安の W0013「将来が不安で何も手につかない」は 5〜6 個の見込み）。オーナーが貼った出力で合格を決め、decisions.md の状況の表に書いて push（`git commit -m "段2 形式 S の企画：受け入れの合格を記録する"`）。
