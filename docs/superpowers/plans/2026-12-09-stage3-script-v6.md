# 段3-2 台本 v6（語り・画面の文字・説明欄）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 形式 S の企画から、見本の 5 版と同じ並びの台本（語り・画面の文字・説明欄の 3 つの層）を作れるようにする。AI が書くのは語りのつなぎの文と例え話と章の見出しだけで、数字・研究・昔の人・問い・答え・提案・物語の原文は記号でプログラムが入れ、画面の文字と説明欄はプログラムが組む。書いたあとはプログラムの検査と別の AI（判定役）が確かめ、通らなければ書き直させ、直らなければ回を止める。

**Architecture:** 企画を版 1.6 にする（章の並びを見本に合わせ、3 つ目の対処法の章 `coping_extra` と、物語の前の「答えをまとめる」章 `recap` を足す）。台本の側は、今の A〜D の書き手（writer.py・gates の G1/G3）には手を入れず、形式 S だけの小さな部品を足す：記号の種類（placeholders.py）・章ごとに使える記号と要る記号（s_marks.py）・プログラムの検査（s_checks.py）・書き手（s_writer.py と prompts/script_v6.md）・判定役（s_judge.py と prompts/judge_v5.md）・画面の文字と説明欄（s_layers.py）・流れ（s_run.py）。`koten script` は形式 S の回をこの流れに渡す。確かめた短い言い方が足りなければ、AI を呼ぶ前に止まって足りない行を出す。

**Tech Stack:** Python 3.12・typer・pytest・jsonschema。新しい依存は入れない。

**Spec:** docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md の §8 の頭（「2026-12-09 見本で決めたこと」「2026-12-09 段3 の作り」「3 版への答えで決めたこと」「4 版への意見で決めたこと」）。手本は見本の 5 版（docs/research/2026-12-08-episode-sample/content5.py。オーナーが全体「good」）。決めの記録は docs/decisions.md の 2026-12-09 の項（見本の 1〜4 版への意見・オーナーの返事）。§8.1〜§8.5 のうち見本で置き換わった決めは、下の「§8 の読み替え」に従う。

## 段3 の残りの並び（この計画で 3-5 をまとめる）

1. 段3-1 短い言い方の台帳：済み。
2. **段3-2 台本 v6（この計画）**：もとの段3-5「対処法の部分の数」は、3 版への答え（質問2「はい」：対処法は 3 つ）で決まったので、企画の章の並びと一緒にこの計画の Task 1 に入れた（台本の書き手が章の役を知る必要があるため、先に企画を変える。Claude の判断）。
3. 段3-4 物語の章の材料（設計 §7。あらすじ・人物の状況・背景の事実）：この計画では、物語の章はあらすじ・人物の状況の記号なしで書く（記号の種類 `synopsis`・`scene` は段3-4 で足す）。
4. 段3-3 画面と説明欄（M6）：この計画が台本に入れる画面の文字（章ごとの `screen`）と説明欄（`description`）を、画面のカードと説明欄の文に使う。数字の画面は 1 つ 8 秒以上。M6 が台本を読むときも `EpisodeData.load` に config_dir を渡す（新しい記号を音声と画面で解くため）。
5. 受け入れ：Mac で W0007 を台本・音声・画面まで作り、オーナーが聞く（設計 §11）。

## §8 の読み替え（見本で置き換わった決め。実装はこちらに従う）

| 設計 §8.1〜§8.5 の決め | 見本で決まったこと（出どころ） |
|---|---|
| はじめに物語の予告の文（コード） | 予告しない（3 版への意見「これは不要かも」） |
| はじめに問い（コード）・扱わないことの断り | はじめは数字と、AI の問いかけと、例え話の人物の一日を思い浮かべる一言（見本 5 版のつかみ）。記号の問いは要らない |
| 章の並び：いま → 昔と比べると | 昔と比べる（stats_past）→ いま（stats_now）（見本の「時間は本当に減ったのか」→「それでも「量」は重い」） |
| 統計の 2 章は 150〜180 秒・120〜150 秒 | 見本の秒に合わせる（Task 1 の表） |
| 見出しはコードの決まった言い方 | AI が書く。数字・研究と調査の言葉を入れない（今の title_issues と HEADLINE_EVIDENCE で確かめる。見本の見出しを手本にする） |
| 研究の決まった言い方「{{finding_src}}は、「{{finding}}」と報告している」と限界の文を語る | 語りは「{{finding_src}}の研究によると、{{finding_say}}」の形（出典と確かめた短い一文が同じ文）。調べた人・限界の要点は画面、全文は説明欄（§8 の頭・CLAUDE.md） |
| 台帳の文を「」で括る（§8.2） | 括らない（見本） |
| 提案「ここからは私の考えだ。私は、…ことを提案する」 | 「これは私の考えだが、〜のがいいのではないだろうか」のような押しつけない形。章ごとに言い方を変える（3 版への意見「一辺倒」） |
| 提案ごとの確かめ方の文を読む | 読まない。おわりの章で一度だけ「明日、この中のどれか一つを試してみてほしい」（質問4「はい」） |
| 対処法の順（答え → なぜ → 試した方法 → … ）を決まった順で | 章ごとに並びを変えてよい。守るのは「問い → 答え → 提案」の順と、試した研究を提案より前に読むことだけ（見本の 3 つの章） |
| 物語の章の最後に筋の文（問いと答え）。summary の章は無い | 物語の前に「答えをまとめる」章（recap）を置き、物語のあとに問いと答えを置かない（4 版への意見「流れをぶった切ってしまう」） |
| 物語の章で「似ている所」を言う | 前の部分の名前で指さず、例え話の人物の場面を思い出せる文で言う（4 版への意見）。読む理由を崩す断りも足さない |
| 統計の 2 章で「それでも」「今も」「なお」「変わらず」を止める | 続いていることを言う言葉（今も・なお・変わらず・依然・相変わらず）は、統計の記号のある段落で止める。くらべるだけの「それでも」「それなのに」は通す（見本の見出し「それでも「量」は重い」とつかみ「それなのに」。オーナーが「good」。Claude の読み） |
| おわり：答えをもう一度（コード）・出典は説明欄 | おわりは例え話の人物の次の日と、一度だけの呼びかけ（見本 5 版）。答えの記号は置かない |
| 例え話の断りを画面に出す | 出さない。語りで例え話と分かる言い方にする（3 版への意見） |

これ以外の §8 の決め（である調・効き目の約束を止める・研究の話は記号の文でだけ・研究の所に感想を足さない・物語は証拠ではないと一度言う・G1 で直らなければ回を止める）はそのまま。

## Global Constraints

- 数字・研究・昔の人の行いと「どんな人か」・問い・答え・提案・物語の原文・背景の事実は、記号でプログラムが入れる。AI はこの文を書かない・書き写さない・言い換えない（CLAUDE.md・§8 の頭）。
- 語りで使う研究・数字の名前・昔の人の「どんな人か」は、確かめた短い言い方（config/short_lines.csv の行で `checked_ok()` が真、ref_sha が今の元の行と同じ。`koten.shortlines.usable_lines`）だけ。回に要る行が 1 つでも足りなければ、AI を呼ぶ前に止め、足りない行と `uv run koten short todo --episode latest` を出す。
- 研究の話は、`{{finding_src:ID}}` と `{{finding_say:ID}}` が同じ文にある文でだけ（研究・実験・調査の言葉も）。調べた人・限界の要点は画面、全文（`{{finding:ID}}`・`{{finding_pop:ID}}`・`{{finding_limits:ID}}`）は説明欄に必ず出す。
- 統計の数と年は記号（`{{stat_value:鍵}}`・`{{stat_year:鍵}}`）、動きの言葉は `{{stat_move:鍵}}` だけ。正確な文（`{{stat:鍵}}`）と区切りの断り（企画の storyline の breaks の文）は説明欄、画面には出典。
- AI の文に数字（0-9・０-９）を書かない。`koten.number_words.NUMBER_CLAIM` の言い方（割合・倍・「○人に1人」など）も書かない。例え話の中も同じ。
- 効き目を約束しない（`koten.plan.targets.EFFECT_WORDS`）。提案の中身を変えない・足さない（判定役）。
- である調（`koten.plan.targets.POLITE_END` に当たる文末を AI の文に書かない）。
- 確かめ方の文（「比べてほしい」）は語りに入れない。「試してみてほしい」の呼びかけは、おわりの章に一度だけ。
- 例え話の人物は、語りで例え話と分かる言い方で出す。画面に「例え話の人物です」は出さない。
- 前の章を名前で指さない（「〜の部分で話した」「〜の章で」）。
- 物語の章に研究・統計・提案の記号を置かない。物語は証拠ではないと一度言う。
- 書き手は Mac の Claude（settings の [llm.script]）、判定役は [llm.judge]。プロンプトは prompts/script_v6.md・prompts/judge_v5.md。v5・v4・v1 はそのまま残す（A〜D は今のまま動く）。
- 検査と判定役の問題が書き直しで直らなかった章があれば回を止める（章を外して進めない）。長さの外れは書き直させるが、直らなくても止めず注にする（今の A〜D と同じ）。
- 1 つの研究は 1 回に 1 度（企画の決まり。3 つ目の対処法の章でも、前の 2 章の研究を使わない）。
- コマンドは `uv run pytest`・`uv run ruff check .`。`git add -A` は使わない（ファイルを名前で足す）。
- 文書・メッセージ・コメントは日本語。コードの名前は英語。

## Review Focus

1. 企画のあとで研究の行（claim_ja など）を直し、短い言い方の行が「確かめ直し」になった：`koten script` は AI を 1 回も呼ばずに止まり、その行と `short todo` のコマンドを出す（Task 8 の `test_s_script_stops_on_stale_short`）。
2. 版 1.5 の企画（対処法 2 つ・まとめの章なし）で `koten script` を動かした：状態を変えずに断り、企画のし直しのコマンドを出す（Task 8 の `test_s_script_refuses_old_plan`）。
3. 書き手が答え・提案の文を記号を使わずに書き写した（言い回しを少し変えたものも）：検査か判定役が止め、書き直させる（Task 4 の `test_copied_thesis_text_is_an_issue`・Task 6 の `test_judge_adds_action_is_an_issue`）。
4. 書き手が、企画の比べる 2 点のあいだの年（`系列@2019`）を記号で書いた：その章で使えない記号として止める（Task 3 の `test_endpoint_only_from_plan_keys`）。
5. 3 つ目の的が無い悩み・研究が無い回・先人の行が無い章：無い章は作らず、まとめの章は在る的の答えだけを求める（Task 1 の `test_no_extra_without_third_target`・Task 3 の `test_recap_needs_follow_chapters`）。

---

### Task 1: 企画の章の並び（版 1.6：見本の並び・3 つ目の対処法・答えをまとめる章）

**Files:**
- Modify: `config/formats.yaml`（S の chapters）
- Modify: `src/koten/plan/planner.py`（`_plan_s`・`_chapters_s`・`_pick_senjin` の呼び方・`_thesis_extra`・`used_target_ids`・`s_range`・`basis_chapter` を使う所）
- Modify: `src/koten/plan/targets.py`（`choose_target` に `exclude`）
- Modify: `src/koten/cli.py`（plan の dry-run の章の行：coping_extra と recap）
- Modify: `src/koten/findings.py`（`S_FINDING_ROLES` に coping_extra）
- Test: `tests/test_plan_s.py`・`tests/s_fixture.py`

**Interfaces:**
- Produces（Task 2〜8 が使う）：
  - `PLAN_SCHEMA_VERSION_S = "1.6"`
  - `COPING_ROLES = ("coping_work", "coping", "coping_extra")`（planner.py。`SENJIN_ROLES = COPING_ROLES`。今 `("coping", "coping_work")` と書いている所は全部これにする）
  - formats.yaml の S の章（この順）：

    | role | target_sec | ほか |
    |---|---|---|
    | opening | [30, 40] | |
    | stats_past | [40, 60] | |
    | stats_now | [45, 60] | |
    | study | [30, 60] | optional・finding_sec [20, 40] |
    | coping_work | [90, 120] | optional・tested_sec [15, 20]・finding_sec [20, 40]・senjin_sec [20, 30] |
    | coping | [90, 120] | tested_sec [15, 20]・bare_sec [60, 90]・finding_sec [20, 40]・senjin_sec [20, 30] |
    | coping_extra | [90, 120] | optional・tested_sec [15, 20]・finding_sec [20, 40]・senjin_sec [20, 30] |
    | recap | [25, 35] | |
    | story | [150, 190] | facts: 2・fact_sec [10, 20] |
    | ending | [25, 35] | |

    回の合計の目安は今の `EPISODE_TOTAL_SEC = 720` のまま（見本 5 版は 735 秒）。
  - 章の欄：coping_work・coping・coping_extra に `target_id: str`。recap に `target_ids: list[str]`（対処法の章の target_id を章の順に）。recap には stat_ids・finding_ids・ref_ids・candidate_ids を空で持たせる（ほかの章と同じ形）。人の一言の枠（`human_take`）は今のまま story。
  - `thesis["extra"]`：3 つ目の的の `thesis_body(...)` に `"sha": target_sha(extra, forms)`（`_thesis_work` と同じ形。確かめ方は持たない）。問いの言い回しは、取り消していない回のうち `thesis.extra.target_id` が同じ回の数 % 3 + 1 番目。
  - `choose_target(..., exclude: Collection[str] = ())`：exclude の鍵の的は候補にしない。
  - `Planner._pick_extra(targets: Targets, themes: list[str], pick: Pick, *, recent: set[str], blocked: dict[str, list[str]], worry_text: str) -> Target | None`：`choose_target` に `exclude = {pick.mind.target_id} ∪ {pick.work.target_id（あれば）} ∪ {仕事面（side == "work"）の的の鍵すべて}` を渡した結果（3 つ目は気持ちの面の的だけ）。無ければ None（coping_extra も無い）。
  - 3 つ目の章の研究は、`coping_basis(conn, extra)` を、coping_work と coping で読む研究を skip にして `basis_chapter` で付ける（1 つの研究は 1 回に 1 度）。「今の働く人では」の研究からも、3 つ目の章で読む研究を外す（`_study_s` の used に足す）。
  - 先人：`self._pick_senjin(targets, {"coping_work": work, "coping": target, "coping_extra": extra}, recent)`（章の順に選ぶ。同じ行は 1 回に 1 度）。同じ人（person_id。空なら person_ja）も 1 回に 1 度にする：前の章で選んだ人の行は、あとの章の候補から外す（今の台帳では、仕事面と気持ちの面の的の先人がどちらもマルクス・アウレリウスになり、同じ回に 2 度出る。decisions.md 2026-12-09「物語・長さ・段3 の作り」の気づき）。
  - `used_target_ids(plan)` は thesis・thesis.work・thesis.extra の target_id を返す。
  - 版 1.5 の企画（extra・recap の無い企画）も今までどおり読める（dry-run・episode list）。台本は Task 8 で断る。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_plan_s.py。`ROLES` を新しい並びにし、`s_fixture.py` の senjin.csv に T_AFTER・T_OTHER の行を 1 つずつ書く fixture を足す。既定の fixture では気持ちの面が t_after、3 つ目が t_other になる）

```python
ROLES = ["opening", "stats_past", "stats_now", "study", "coping", "coping_extra", "recap", "story", "ending"]

def test_s_plan_order_and_version(s_plan):          # 既定の W0007 の企画
    assert [c["role"] for c in s_plan["chapters"]] == ROLES
    assert s_plan["schema_version"] == "1.6"

def test_extra_target_and_recap(s_plan):
    ex = next(c for c in s_plan["chapters"] if c["role"] == "coping_extra")
    assert ex["target_id"] == "t_other"
    assert s_plan["thesis"]["extra"]["answer"] == T_OTHER["answer"]
    recap = next(c for c in s_plan["chapters"] if c["role"] == "recap")
    assert recap["target_ids"] == ["t_after", "t_other"]

def test_no_extra_without_third_target(...):        # 的の一覧が [T_AFTER, T_LONELY] だけ
    roles = [c["role"] for c in plan["chapters"]]
    assert "coping_extra" not in roles and "extra" not in plan["thesis"]
    assert recap["target_ids"] == ["t_after"]

def test_extra_skips_work_side_and_used_findings(...):  # 仕事面の的 work_a（with: mind_a）がある一覧
    assert ex["target_id"] not in {"work_a", "mind_a"}
    assert not set(ex["finding_ids"]) & {f for c in plan["chapters"] if c["role"] in ("coping_work", "coping") for f in c["finding_ids"]}

def test_extra_senjin_picked(s_plan_with_senjin):
    assert ex["senjin_id"] == "SJ-other-test"

def test_same_person_not_twice(s_plan_same_person):  # t_after と t_other の先人の行が同じ人（別の行）
    people = [senjin_person(c["senjin_id"]) for c in plan["chapters"] if c.get("senjin_id")]
    assert len(people) == len(set(people))
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_plan_s.py -q`
Expected: 上の 5 つが FAIL（役の並び・coping_extra が無い）。

- [ ] **Step 3: formats.yaml・planner.py・targets.py・findings.py・cli.py を直す**

`_chapters_s` は formats.yaml の並びのまま章を作る（recap は target_ids を付けるだけ）。`s_range` の対処法の判定は `ch["role"] in COPING_ROLES`。`spill_to_stats` は今のまま統計の 2 章に回す。dry-run の章の行は、coping_extra を「もう一つの対処法：的 {target_id}」、recap を「答えをまとめる：{target_ids を「・」で}」と出す。

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_plan_s.py tests/test_plan.py -q && uv run ruff check .`
Expected: PASS（並びを決め打ちしていた今のテストは、新しい並びに直す）。

- [ ] **Step 5: Commit**

```bash
git add config/formats.yaml src/koten/plan/planner.py src/koten/plan/targets.py src/koten/findings.py src/koten/cli.py tests/test_plan_s.py tests/s_fixture.py
git commit -m "企画の版 1.6：見本の章の並び・3 つ目の対処法・答えをまとめる章"
```

---

### Task 2: 形式 S の記号の種類と、台本で使うデータ

**Files:**
- Modify: `src/koten/script/placeholders.py`（記号の種類と Resolver）
- Modify: `src/koten/script/data.py`（EpisodeData）
- Modify: `src/koten/script/gates.py`（`resolver_for` が新しいデータを渡す）
- Test: `tests/test_placeholders_s.py`（新規）

**Interfaces:**
- Consumes：Task 1 の企画の欄（`thesis.extra`・章の `target_id`・`senjin_id`）。`koten.shortlines.usable_lines / short_todo / ShortLine / short_id`・`koten.senjin.read_senjin / senjin_sha / Senjin`・`koten.stats.keys.parse_key / resolve_key`。
- Produces：
  - `PLACEHOLDER` に足す種類：`stat_name`・`stat_value`・`stat_year`・`stat_move`・`stat_src`・`finding_say`・`finding_pop_point`・`finding_limits_point`・`senjin`・`senjin_name`・`senjin_who`・`senjin_src`・`question`・`question2`・`answer`・`proposal`。
  - `STAT_KINDS = ("stat", "stat_name", "stat_value", "stat_year", "stat_move", "stat_src")`・`FINDING_KINDS`（今の 4 つと新しい 3 つ）・`SENJIN_KINDS`・`THESIS_KINDS = ("question", "question2", "answer", "proposal")`
  - `def marks(text: str) -> list[tuple[str, str]]`：文の中の記号（種類, 鍵）。出てきた順・前後の空白を取る・重ねない。
  - `def stat_refs(text: str) -> list[str]`：STAT_KINDS の記号の鍵（今の `stat_keys` は `{{stat:}}` だけのまま残す）。
  - `Resolver.__init__` に `short: dict[str, ShortLine] | None = None`・`senjin: dict[str, Senjin] | None = None`・`targets: dict[str, dict[str, Any]] | None = None`（的の鍵 → thesis_body の形）を足す。
  - 答え（どれも speech と resolve で同じ）：

    | 記号 | 入る文 | 入らないとき（UnresolvedPlaceholder の文） |
    |---|---|---|
    | `stat_name:鍵` | 短い言い方 `series:系列` か `stat:行` の say_ja | 「確かめた短い言い方が無い（uv run koten short todo --episode latest）」 |
    | `stat_value:鍵` | 1 点（point）と stats.csv の行の値と単位（指数の単位は `format_stat` と同じ扱い） | 比べる記号なら「比べる記号の数は、年の記号（系列@年）で入れる」 |
    | `stat_year:鍵` | point は period_label、行は「{year}年」 | 年が無い行 |
    | `stat_move:鍵` | 比べる記号の move | 比べる記号でない |
    | `stat_src:鍵` | 「{survey}（{publisher}）」（publisher が無ければ survey だけ） | |
    | `finding_say`・`finding_pop_point`・`finding_limits_point` | 短い言い方 `finding:ID` の say_ja・pop_point_ja・limits_point_ja | 確かめた短い言い方が無い |
    | `senjin:SJ` | 先人の行の text_ja | 「この回の企画に無い先人の行」 |
    | `senjin_name`・`senjin_src` | person_ja・source_ja | 同上 |
    | `senjin_who:SJ` | 短い言い方 `senjin:SJ` の who_ja | 確かめた短い言い方が無い |
    | `question`・`question2`・`answer`・`proposal`（鍵は的の鍵） | thesis の question_first・question_second・answer・proposal.text | 「この回の企画に無い的」 |

  - `EpisodeData` に足す欄：`short: dict[str, ShortLine]`・`short_missing: list[dict[str, str]]`（`short_todo` の答え）・`senjin: dict[str, Senjin]`・`senjin_issues: list[str]`・`targets: dict[str, dict[str, Any]]`（thesis・thesis.work・thesis.extra を的の鍵で）。
  - `EpisodeData.load(conn, ssd_root, episode_id, config_dir: Path | None = None)`：形式 S で config_dir があるときだけ、短い言い方・先人の行（企画の章の senjin_id。`plan["senjin"]` の sha と今の `senjin_sha` が違えば senjin_issues に「企画のあとで先人の行が変わった（今の行を使う）」、行が無ければ「先人の台帳に無い」）・的を読む。比べる記号（`系列@年1~年2`）があれば、その 2 つの年の 1 点の記号（`系列@年1`・`系列@年2`）も `resolve_key` で stats に入れる（入らなければ stat_issues）。
  - `gates.resolver_for(data, script=None)` は data.short・data.senjin・data.targets を Resolver に渡す。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_placeholders_s.py。SSD は s_fixture の `load_s` の系列と、tmp の config に short_lines.csv を `owner_row` で書く）

```python
def test_stat_marks(s_data):                      # 企画の鍵 lfs_x@2018~2025 と anzen_y
    r = resolver_for(s_data)
    assert r.resolve("{{stat_year:lfs_x@2025}}") == "2025年"
    assert r.resolve("{{stat_move:lfs_x@2018~2025}}") == "減った"
    assert r.resolve("{{stat_name:lfs_x@2025}}") == SHORT_SAY["series:lfs_x"]
    with pytest.raises(UnresolvedPlaceholder, match="年の記号"):
        r.resolve("{{stat_value:lfs_x@2018~2025}}")

def test_endpoint_keys_loaded(s_data):
    assert {"lfs_x@2018", "lfs_x@2025"} <= set(s_data.stats)

def test_missing_short_line(s_data_without_finding_short):
    assert {"short_id": "finding:FN-a", "kind": "finding", "ref_id": "FN-a", "state": "missing"} in s_data_without_finding_short.short_missing
    with pytest.raises(UnresolvedPlaceholder, match="短い言い方"):
        resolver_for(s_data_without_finding_short).resolve("{{finding_say:FN-a}}")

def test_thesis_and_senjin_marks(s_data):
    r = resolver_for(s_data)
    assert r.resolve("{{answer:t_other}}") == T_OTHER["answer"]
    assert r.resolve("{{proposal:t_after}}") == s_data.plan["thesis"]["proposal"]["text"]
    assert r.resolve("{{senjin_name:SJ-after-test}}") == SENJIN_ROWS["SJ-after-test"]["person_ja"]

def test_changed_senjin_is_an_issue(s_data_senjin_edited):
    assert any("先人の行が変わった" in x for x in s_data_senjin_edited.senjin_issues)

def test_marks_order_and_dedup():
    assert marks("{{answer:a}}と{{stat_value:x@2020}}、{{answer:a}}") == [("answer", "a"), ("stat_value", "x@2020")]
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_placeholders_s.py -q`
Expected: FAIL（記号の種類が無い）。

- [ ] **Step 3: placeholders.py・data.py・gates.resolver_for を直す**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_placeholders_s.py tests/test_script.py tests/test_placeholders.py -q && uv run ruff check .`
Expected: PASS（A〜D の今のテストも通る）。

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/placeholders.py src/koten/script/data.py src/koten/script/gates.py tests/test_placeholders_s.py
git commit -m "形式 S の記号（統計の名前・数・年・動き、研究の短い一文、先人、問い・答え・提案）"
```

---

### Task 3: 章ごとに使える記号と、要る記号（`s_marks.py`）

**Files:**
- Create: `src/koten/script/s_marks.py`
- Test: `tests/test_s_marks.py`

**Interfaces:**
- Consumes：Task 2 の `marks`・`Resolver`・`EpisodeData`、Task 1 の章の欄。
- Produces（Task 4〜7 が使う）：
  - `@dataclass(frozen=True) class Need: kinds: tuple[str, ...]; key: str; why: str` ― kinds のどれかの記号が、その鍵で章の語りにあれば満たす（統計は、鍵が比べる記号なら、その 2 つの年の 1 点の記号でも満たす）。why は書き直しの指示に出す日本語。
  - `def stat_keys_for(chapter: dict, plan: dict) -> list[str]`：章で使える統計の鍵（章の stat_ids と、比べる記号の 2 つの年の 1 点の記号。opening は stats_past・stats_now の章の鍵すべて）。
  - `def allowed_marks(chapter: dict, data: EpisodeData) -> dict[str, str]`：その章で使える記号の文（`"{{answer:t_after}}"` など）→ 差し込まれる文。
  - `def needs(chapter: dict, data: EpisodeData) -> list[Need]`
  - `def sentences(text: str, resolver: Resolver) -> list[Sentence]`、`@dataclass class Sentence: raw: str（記号のまま）; ai: str（記号を除いた AI の文）; marks: list[tuple[str, str]]` ― 「。！？」と、答えが「。」で終わる記号（finding_say・senjin・senjin_who）のあとで文を切る。記号の中では切らない。
  - 章の役ごとの表（使える記号／要る記号）：

    | role | 使える記号 | 要る記号 |
    |---|---|---|
    | opening | stats_past・stats_now の鍵の stat_name・stat_value・stat_year・stat_move・stat_src | 統計の記号 1 つ以上 |
    | stats_past | 章の鍵の stat_* | 鍵ごとに stat_name。比べる記号は 2 つの年の stat_value と stat_year |
    | stats_now | 章の鍵の stat_* と、stats_past の鍵の stat_name | 鍵ごとに stat_name と stat_value |
    | study | 章の研究の finding_say・finding_src | 研究ごとに finding_say と finding_src（同じ文。Task 4 が見る） |
    | coping_work・coping・coping_extra | 章の target_id の question・question2・answer・proposal。章の研究の finding_say・finding_src。章の senjin_id の senjin・senjin_name・senjin_who・senjin_src | question・answer・proposal。研究ごとに finding_say と finding_src。senjin_id があれば senjin と senjin_name |
    | recap | target_ids の的の question・question2・answer | target_ids の的ごとに answer。question は 1 つ以上 |
    | story | 章の候補の quote・title・author。章の fact_ids の fact（`{{fact:ID}}`・`{{fact:ID.項目}}`） | quote |
    | ending | なし | なし（呼びかけは Task 4 が見る） |

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_coping_extra_allows_its_target_only(s_data):
    ch = chapter(s_data, "coping_extra")
    allowed = allowed_marks(ch, s_data)
    assert "{{answer:t_other}}" in allowed and "{{answer:t_after}}" not in allowed

def test_endpoint_only_from_plan_keys(s_data):     # 企画は lfs_x@2018~2025
    allowed = allowed_marks(chapter(s_data, "stats_past"), s_data)
    assert "{{stat_value:lfs_x@2018}}" in allowed and "{{stat_value:lfs_x@2019}}" not in allowed

def test_recap_needs_follow_chapters(s_data):
    assert {n.key for n in needs(chapter(s_data, "recap"), s_data) if n.kinds == ("answer",)} == {"t_after", "t_other"}

def test_sentences_split_after_finding_say(s_data):
    text = "{{finding_src:FN-a}}の研究によると、{{finding_say:FN-a}}だから答えはこうだ。"
    ss = sentences(text, resolver_for(s_data))
    assert [s.marks for s in ss] == [[("finding_src", "FN-a"), ("finding_say", "FN-a")], []]
    assert ss[1].ai == "だから答えはこうだ。"
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_s_marks.py -q`
Expected: FAIL（モジュールが無い）。

- [ ] **Step 3: `s_marks.py` を書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_s_marks.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/s_marks.py tests/test_s_marks.py
git commit -m "形式 S の章ごとに使える記号と要る記号"
```

---

### Task 4: プログラムの検査（`s_checks.py`）

**Files:**
- Create: `src/koten/script/s_checks.py`
- Test: `tests/test_s_checks.py`

**Interfaces:**
- Consumes：Task 3 の `allowed_marks`・`needs`・`sentences`、`gates` の `RESEARCH_CLAIM`・`NEVER_RESEARCH`・`SURVEY_CLAIM`・`NEVER_EVIDENCE`・`HEARSAY`・`TRENDS`・`PERSONAL_TREND`・`QUANT_CLAIM`、`koten.number_words.NUMBER_CLAIM`、`koten.plan.targets.EFFECT_WORDS`・`POLITE_END`、`koten.shortlines.CHANGE_WORDS`。
- Produces（Task 8 が使う）：
  - `CHECK = "検査："`（問題の頭）
  - `CALL_TO_TRY = re.compile(r"試して(?:みて)?ほしい")`
  - `def s_chapter_issues(chapter: dict, data: EpisodeData) -> list[str]`：1 章の語り（chapter["segments"] の narration と quote）の問題。空なら通る。
  - `def s_script_issues(chapters: list[dict]) -> list[str]`：回をまたぐ決まり（呼びかけはおわりの章に 1 回だけ）。
- 決まり（どれも問題 1 つにつき、直し方の分かる日本語 1 行。行の頭は `CHECK` と、決まりの番号ごとの頭：1 記号・2 要る記号・3 研究・4 調査・5 数字・6 動き・7 効き目・8 である調・9 書き写し・10 順・11 研究の所・12 名前で指さない・13 確かめ方（比べてほしい）／呼びかけ（試してみてほしい）・14 物語・15 提案の場所。例「検査：数字：AI の文に数字を書かない（「入社3年目のAさんの、月曜日だ。」）」。AI の文＝`Sentence.ai`）：
  1. 使えない記号・解けない記号（`allowed_marks` に無い・`Resolver.problems`）。
  2. 要る記号が無い（`needs`）。問題の文に、要る記号を `{{answer:t_other}}` の形で入れる。
  3. 研究：finding_say と finding_src は同じ鍵で同じ文に置く。finding_say のすぐあとは段落の終わりか次の文（「、」「と」「という」で続けない）。RESEARCH_CLAIM に当たる AI の文は、その文に finding_say と finding_src があるときだけ通す。NEVER_RESEARCH はいつも止める。
  4. 調査と統計の言葉：SURVEY_CLAIM・QUANT_CLAIM は、その文に統計の記号があるときだけ通す。NEVER_EVIDENCE・HEARSAY はいつも止める。
  5. 数字：AI の文に 0-9・０-９ を書かない。NUMBER_CLAIM に当たる言い方を書かない。
  6. 動き：TRENDS（PERSONAL_TREND の例外は今のまま）はいつも止める。統計の記号がある段落では、AI の文に CHANGE_WORDS を書かない（動きは `{{stat_move:}}`）。同じ段落で「今も」「なお」「変わらず」「依然」「相変わらず」を書かない。
  7. 効き目：AI の文に EFFECT_WORDS を書かない。提案の記号がある段落に「眠り」「睡眠」「寝つき」「体調」「健康」を書かない。
  8. である調：AI の文の文末が POLITE_END に当たれば止める。
  9. 書き写し：章で使える記号の差し込まれる文（問い・答え・提案・研究の短い一文・先人の行い・「どんな人か」）のどこかの 12 字続きが、記号の外の AI の文（句読点を除いて比べる）に出たら止める。
  10. 順：対処法の章で、最初の question・answer・proposal の記号がこの順。試した研究（企画の章の basis.tested）があれば、その finding_say は proposal より前。
  11. 研究の所の語り手の印：study の章の段落と、対処法の章で研究の記号がある段落に「私は」「私には」「私の考えでは」「私の見方では」「これは私の考え」を書かない。
  12. 前の章を名前で指さない：`(?:部分|章)で(?:話|言|見|触れ|述べ)` と「前の章」「さっきの部分」。
  13. 確かめ方：「比べてほしい」「見比べてほしい」を書かない。`CALL_TO_TRY` はおわりの章だけ（`s_script_issues` が回で 1 回だけを見る。おわりの章に無いのも問題）。
  14. 物語の章：quote の記号は段落にひとつだけで置く（段落がその記号だけ）。研究・統計・問い・答え・提案の記号を置かない。
  15. recap とおわり：proposal の記号を置かない。

- [ ] **Step 1: 失敗するテストを書く**（通すべき文は見本 5 版の語りから、止めるべき文は 1〜4 版で出た文から取る。GOOD の段落は、fixture のその章の要る記号（研究・先人の記号も）をすべて含むように書く）

```python
GOOD = {  # 役 → 段落（記号は s_data の鍵に合わせる）
    "study": "{{finding_src:FN-a}}の研究によると、{{finding_say:FN-a}}",
    "coping": "{{question:t_after}}。{{question2:t_after}}。\n私の答えはこうだ。{{answer:t_after}}。\nこれは私の考えだが、{{proposal:t_after}}のがいいのではないだろうか。",
    "ending": "Aさんの次の月曜日は、紙に書き出すところから始まる。\nあなたも、明日、この中のどれか一つを試してみてほしい。",
}
BAD = [  # (役, 段落, 問題に含まれる言葉)
    ("study", "Aさんの帰り道と重なる研究がある。{{finding_src:FN-a}}の研究によると、{{finding_say:FN-a}}", "研究"),
    ("stats_now", "ある一日を思い浮かべてみてほしい。入社3年目のAさんの、月曜日だ。{{stat_name:anzen_y}}は{{stat_value:anzen_y}}だ。", "数字"),
    ("stats_past", "{{stat_name:lfs_x@2025}}は、{{stat_year:lfs_x@2025}}には{{stat_value:lfs_x@2025}}だ。長く働く人は、はっきり減っている。", "動き"),
    ("story", "家に帰ってからの部分で話した、仕事でないことに頭を向けることと同じだ。\n{{quote:c1}}", "名前で指さない"),
    ("coping", "…{{proposal:t_after}}。提案を試した日と、試さない日で、時間を一言ずつ書いて比べてほしい。", "確かめ方"),
    ("coping", "…{{proposal:t_after}}。こうすれば、気持ちが楽になる。", "効き目"),
    ("coping", "…{{answer:t_after}}。…{{proposal:t_after}}。…{{question:t_after}}。", "順"),
    ("coping", "私の答えは、仕事は終わらなくても、仕事の終わりは決められる、ということだ。", "書き写し"),
    ("study", "{{finding_src:FN-a}}の研究によると、{{finding_say:FN-a}}と分かっている。", "研究"),
    ("recap", "{{answer:t_after}}。", "t_other"),
    ("ending", "Aさんは、次の月曜日も働く。", "呼びかけ"),
]
# BAD の「…」は、その役の要る記号をそろえた GOOD の段落の続き（問題がその決まりの 1 つだけになるように）

@pytest.mark.parametrize("role", GOOD)
def test_good_paragraphs_pass(s_data, role): ...

@pytest.mark.parametrize("role,text,word", BAD)
def test_bad_paragraphs_fail(s_data, role, text, word):
    issues = s_chapter_issues(chapter_with(s_data, role, text), s_data)
    assert any(word in i for i in issues)

def test_copied_thesis_text_is_an_issue(s_data): ...   # 上の「書き写し」の行と、答えの 12 字以上の一部の書き写し

def test_call_to_try_only_once(s_data):
    assert s_script_issues([coping_with_call, ending_with_call])  # 対処法の章の呼びかけは問題
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_s_checks.py -q`
Expected: FAIL（モジュールが無い）。

- [ ] **Step 3: `s_checks.py` を書く**（決まり 1〜15 を、`sentences` で切った文に当てる。gates の正規表現は import して使い、写さない）

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_s_checks.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/s_checks.py tests/test_s_checks.py
git commit -m "形式 S の台本のプログラムの検査"
```

---

### Task 5: 書き手（`s_writer.py` と prompts/script_v6.md）

**Files:**
- Create: `src/koten/script/s_writer.py`
- Create: `prompts/script_v6.md`
- Modify: `src/koten/script/writer.py`（`ScriptConfig` に `s_prompt: str = "script_v6"`・`s_judge_prompt: str = "judge_v5"`）
- Modify: `config/settings.toml`（[script] に s_prompt・s_judge_prompt）
- Test: `tests/test_s_writer.py`

**Interfaces:**
- Consumes：Task 3 の `allowed_marks`・`needs`、Task 2 の `Resolver`・`marks`、`koten.llm.ChatLLM / load_prompt / fill / parse_json_object`。
- Produces（Task 8 が使う）：
  - `S_SCHEMA_VERSION = "1.5"`
  - `S_ROLE_TITLES`（見出しが使えないときの仮の見出し。opening「はじめに」・stats_past「昔と比べると」・stats_now「いま」・study「今の働く人では」・coping_work／coping／coping_extra「どうすればいいか」・recap「答えをまとめる」・story「物語で振り返る」・ending「おわりに」）
  - `S_ROLE_GUIDE: dict[str, str]`（下の要点を、見本 5 版の該当の部分を手本に書く）
  - `S_CHAPTER_SCHEMA`：`{"title": str, "paragraphs": [str], "episode_title": str, "comment_prompt": str}`（どれも必須。episode_title は opening の章だけ、comment_prompt は ending の章だけ中身を求め、ほかは ""）
  - `@dataclass class SChapterDraft: chapter: dict; episode_title: str = ""; comment_prompt: str = ""`
  - `class SWriter`：`__init__(self, llm: ChatLLM, prompts_dir: Path, cfg: ScriptConfig)`、`write_chapter(self, chapter: dict, data: EpisodeData, *, previous: list[dict], feedback: list[str]) -> SChapterDraft`、`build(self, chapter: dict, raw: dict) -> dict`、`assemble(self, data: EpisodeData, drafts: list[SChapterDraft]) -> dict`
  - `build`：段落の頭に見出しの段落（kind transition・visual title_card）。段落がちょうど `{{quote:候補}}` なら kind quote（visual quote_card・ref 候補・read_as original）、ほかは narration。段落の `findings`・`facts` は記号から。visual は最初の記号の種類で：統計 → chart（ref は鍵）、研究 → finding_card（ref は ID）、事実 → fact_card、ほかは photo（ref null）。seg_id は今と同じ `chN-sM`。
  - `assemble`：今の台本 JSON の形に、schema_version "1.5"・format "S"。題は opening の episode_title（無ければ悩みの文）、comment_prompt は ending のもの（無ければ `S_FALLBACK_QUESTION = "この中で、明日試してみたいものはあっただろうか"`）。human_take は企画の story の章の枠を写す。章の `screen` と台本の `description` は Task 7 が足す（ここでは入れない）。
- プロンプト（script_v6.md の user の型）に入れるもの：`これから書く章：{chapter_id}（{role}）`（偽の LLM が読む印。今の v5 と同じ形）・章の役の名前と書き方（S_ROLE_GUIDE）・使える記号と差し込まれる文の一覧・要る記号の一覧（Need.why）・目安の字数（target_sec × chars_per_min / 60）・回の章の並び（役と見出し）・前の章までの語り（記号を差し込んだ文、6,000 字まで、古い章から切る）・書き直しの指示（feedback）。system には Global Constraints のうち書き手に要る決まりと、§8 の読み替えの表の右の列の書き方を、である調で書く。
- `S_ROLE_GUIDE` の要点（見本 5 版から）：
  - opening：数字で「へえ」と「なぜ？」を出す。最後に、ある会社員の一日を思い浮かべながら考える、と言う。物語の予告はしない。
  - stats_past：比べる 2 点を、名前・年・数の記号で読み、`{{stat_move:}}` で動きを言う。最後に、数字の上で何が言えるかを一言（動きの言葉を足さない）。
  - stats_now：今の値を読み、例え話の人物を「たとえば〜という会社員がいるとしよう」のように出し、その人の一日の困りごとを描く（例えの中に数字を書かない）。
  - study：例え話の場面から研究につなぎ、研究は「{{finding_src:}}の研究によると、{{finding_say:}}」の 1 文で読む。研究の所に感想を足さない。
  - 対処法の 3 つの章：問い → 答え → 提案の順は守り、昔の人の話・研究・例え話の置き場所は章ごとに変える（3 つの章で同じ並びにしない）。昔の人は前置きしてから名前と「どんな人か」を出す。提案は「これは私の考えだが、〜のがいいのではないだろうか」のような押しつけない形で、章ごとに言い方を変える。提案のあとに、例え話の人物が提案どおりにする場面を描く（提案に無い行いは足さない）。
  - recap：「ここまでを、まとめておく。」の形で、問いと 3 つの答えを記号で言う。
  - story：作品の背景を事実の記号で言い、なぜこの物語を読むのかを言い、原文を置き、原文のあとで場面を言い直し（原文と前後の文脈にあることだけ）、例え話の人物の場面（それまでの章のどこか）を思い出せる文で似ている所を言い、「これは小説で、何かを確かめたものではない」のように一度ことわってから私の考えを言う。前の章を名前で指さない。本文に無いことを言わず、読む理由を崩す断りも足さない。
  - ending：例え話の人物の次の日で 3 つの提案を見せ、「明日、この中のどれか一つを試してみてほしい」と一度だけ呼びかけ、コメントを募る。答え・提案の記号は置かない。

- [ ] **Step 1: 失敗するテストを書く**（偽の LLM は、プロンプトの「これから書く章：chN（role）」を読み、役ごとの決まった段落を返す）

```python
def test_prompt_lists_marks_needs_and_previous(s_data, fake):
    w = SWriter(fake, PROMPTS, ScriptConfig())
    w.write_chapter(chapter(s_data, "coping_extra"), s_data, previous=[done_stats_now], feedback=[])
    p = fake.prompts[-1]
    assert "これから書く章：ch5（coping_extra）" in p
    assert "{{answer:t_other}}" in p and T_OTHER["answer"] in p
    assert resolved_text_of(done_stats_now) in p

def test_build_quote_and_marks(s_data):
    ch = SWriter(...).build(chapter(s_data, "story"), {"title": "物語で振り返る", "paragraphs": ["最後に、小説の一場面を読む。", "{{quote:c1}}"], "episode_title": "", "comment_prompt": ""})
    assert [s["kind"] for s in ch["segments"]] == ["transition", "narration", "quote"]
    assert ch["segments"][2]["visual"] == {"type": "quote_card", "ref": "c1"}

def test_assemble_is_s_15(s_data, drafts):
    sc = SWriter(...).assemble(s_data, drafts)
    assert sc["schema_version"] == "1.5" and sc["format"] == "S"
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_s_writer.py -q`
Expected: FAIL

- [ ] **Step 3: `s_writer.py`・`prompts/script_v6.md`・ScriptConfig・settings を書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_s_writer.py tests/test_script.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/s_writer.py src/koten/script/writer.py prompts/script_v6.md config/settings.toml tests/test_s_writer.py
git commit -m "形式 S の台本の書き手（script_v6）"
```

---

### Task 6: 判定役（`s_judge.py` と prompts/judge_v5.md）

**Files:**
- Create: `src/koten/script/s_judge.py`
- Create: `prompts/judge_v5.md`
- Test: `tests/test_s_judge.py`

**Interfaces:**
- Consumes：Task 3 の `sentences`・`allowed_marks`、Task 2 の `Resolver`。
- Produces（Task 8 が使う）：
  - `JUDGE = "判定："`（問題の頭）
  - `PROBLEMS = {"adds_action": "提案に無い行いを足している", "promise": "効き目を約束している", "research_overreach": "研究が示していないことを、示したように言っている（研究が物語を確かめたと言うのも）", "research_opinion": "研究の所に、語り手の感想・評価を足している", "number_confusion": "例えの中の数が、統計と紛れる", "fact_unsupported": "人・作品・時代の事実を、記号の外で言っている", "parable_unmarked": "例え話の人物を、例え話と分からない形で出している", "broader_group": "統計や研究を、調べた人より広い人の話にしている", "story_overreach": "物語の言い直しが、原文と前後の文脈に無いことを言っている", "compare_wrong": "差し込まれた数どうしの比べ方が違う"}`
  - `S_JUDGE_SCHEMA`：`{"sentences": [{"n": int, "problems": [PROBLEMS の鍵]}]}`
  - `class SJudge`：`__init__(self, llm: ChatLLM, prompts_dir: Path, prompt: str = "judge_v5")`、`judge(self, chapter: dict, data: EpisodeData, *, previous_text: str) -> list[str]`
  - `def s_verdict(sents: list[Sentence], got: dict) -> list[str]`：AI の文（`Sentence.ai` に字があるもの）に番号を振って渡し、答えの problems があれば「判定：{n}文目「{記号を差し込んだ文の頭 40 字}」：{PROBLEMS の日本語}」。答えに無い番号は「判定：{n}文目の答えが無い」。
- 判定役に渡すもの：番号つきの AI の文（記号を差し込み、差し込んだ所を〔〕で囲む）・その章の差し込まれる文の一覧（問い・答え・提案・研究の短い一文と全文・先人の行い・統計の正確な文）・物語の章なら原文と前後の文脈（候補の context_text）・前の章までの語り（例え話の人物がもう出ているかを見るため。4,000 字まで）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_judge_sends_only_ai_sentences(s_data, fake_judge):
    SJudge(fake_judge, PROMPTS).judge(chapter_with(s_data, "study", GOOD["study"] + "\n仕事が終わらない日は、夜まで続くのかもしれない。"), s_data, previous_text="")
    p = fake_judge.prompts[-1]
    assert "1. 仕事が終わらない日は" in p and "2." not in p

def test_judge_adds_action_is_an_issue(s_data, fake_judge):
    fake_judge.answer = {"sentences": [{"n": 1, "problems": ["adds_action"]}]}
    issues = SJudge(fake_judge, PROMPTS).judge(coping_chapter, s_data, previous_text="")
    assert issues == ["判定：1文目「…」：提案に無い行いを足している"]

def test_missing_answer_is_an_issue(...): ...
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_s_judge.py -q`
Expected: FAIL

- [ ] **Step 3: `s_judge.py` と `prompts/judge_v5.md` を書く**（judge_v5 の system には、止める例「研究でも確かめられた」「漱石は見抜いていた」「興味深い研究だ」と、§8.5 の「統計の数を label の集団より広い人の話にする」例を入れる）

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_s_judge.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/s_judge.py prompts/judge_v5.md tests/test_s_judge.py
git commit -m "形式 S の台本の判定役（judge_v5）"
```

---

### Task 7: 画面の文字と説明欄（`s_layers.py`）

**Files:**
- Create: `src/koten/script/s_layers.py`
- Modify: `src/koten/script/schema.json`（版 1.5：章の `screen`・台本の `description`）
- Test: `tests/test_s_layers.py`

**Interfaces:**
- Consumes：Task 2 の `marks`、Task 5 の段落の形、企画の `storyline.breaks`（`{"keys": [...], "text": ...}`）。
- Produces（Task 8 と段3-3 が使う）：
  - `def screen_items(chapter: dict, data: EpisodeData) -> list[dict]`：`{"seg_id", "kind", "text"}`（text は記号のまま。kind は stat・finding・senjin・thesis・story・fact・source）。章の中で同じものは 1 度だけ、その記号が初めて出た段落の seg_id で：
    - 統計の 1 点・行：「{{stat_name:鍵}}　{{stat_value:鍵}}（{{stat_year:鍵}}）」。比べる記号の 2 つの年をどちらも使った段落：「{{stat_name:年2の鍵}}　{{stat_value:年1の鍵}}（{{stat_year:年1の鍵}}）→ {{stat_value:年2の鍵}}（{{stat_year:年2の鍵}}）」。答えの screen_year_notes があれば続けて 1 行ずつ。章の最後に「出典：」＋使った鍵の `{{stat_src:}}` を「・」でつないだ 1 行（kind source）。
    - 研究：「{{finding_src:ID}}の研究」「{{finding_pop_point:ID}}」「{{finding_limits_point:ID}}」の 3 行。
    - 先人：「{{senjin_name:ID}}：{{senjin_who:ID}}」「出典：{{senjin_src:ID}}」。
    - 答え：「{{answer:鍵}}」（thesis）。recap の章だけ「問い：{{question:鍵}}」も。
    - 物語：原文の段落に「{{title:候補}}」と「出典：{{source:候補}}」（story・source）。章の fact_ids のうち語りで使わなかった事実は、原文の段落に「{{fact:ID}}」（fact。見本の奉公の補足）。
  - `def description_lines(script: dict, data: EpisodeData) -> list[str]`：章の順に、使った統計の正確な文（比べる記号の 2 つの年を使ったなら比べる記号の `{{stat:鍵}}`、ほかは 1 点の `{{stat:鍵}}`）と、その鍵の区切りの断りの文、研究ごとに「{{finding_src:ID}}：{{finding:ID}}」「調べた人：{{finding_pop:ID}}」「限界：{{finding_limits:ID}}」、先人ごとに「{{senjin_name:ID}}：{{senjin:ID}}（{{senjin_src:ID}}）」、物語の「{{source:候補}}」。同じ行は 1 度だけ。
  - schema.json：`schema_version` に "1.5"。章に任意の `screen`（`{"seg_id": "^ch\\d+-s\\d+$", "kind": enum, "text": minLength 1}` の配列）、台本に任意の `description`（文字の配列）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_every_finding_on_screen_and_description(s_script, s_data):
    used = {k for ch in s_script["chapters"] for seg in ch["segments"] for kind, k in marks(seg["text"]) if kind == "finding_say"}
    for fid in used:
        texts = [i["text"] for ch in s_script["chapters"] for i in screen_items(ch, s_data)]
        assert f"{{{{finding_limits_point:{fid}}}}}" in texts
        assert f"限界：{{{{finding_limits:{fid}}}}}" in description_lines(s_script, s_data)

def test_compare_on_one_screen_line(stats_past_chapter, s_data):
    assert screen_items(stats_past_chapter, s_data)[0]["text"] == "{{stat_name:lfs_x@2025}}　{{stat_value:lfs_x@2018}}（{{stat_year:lfs_x@2018}}）→ {{stat_value:lfs_x@2025}}（{{stat_year:lfs_x@2025}}）"

def test_break_sentence_in_description(s_script, s_data):
    assert s_data.plan["storyline"]["breaks"][0]["text"] in description_lines(s_script, s_data)

def test_unread_fact_goes_to_story_screen(story_chapter_without_fact_mark, s_data): ...

def test_schema_accepts_layers(s_script_with_layers):
    assert schema_errors(s_script_with_layers) == []
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_s_layers.py -q`
Expected: FAIL

- [ ] **Step 3: `s_layers.py` と schema.json を書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest tests/test_s_layers.py tests/test_script.py -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/s_layers.py src/koten/script/schema.json tests/test_s_layers.py
git commit -m "形式 S の台本の画面の文字と説明欄"
```

---

### Task 8: 流れ（`s_run.py`）・`koten script`・`--show`

**Files:**
- Create: `src/koten/script/s_run.py`
- Modify: `src/koten/script/run.py`（形式 S の断りの文を「形式 S は run_s_script で作る」に。CLI からは呼ばれない）
- Modify: `src/koten/cli.py`（script：形式 S なら run_s_script。`--show` で 3 つの層。`_echo_script_hint`）
- Test: `tests/test_script_s.py`（新規）、`tests/test_plan_s.py`（`test_script_refuses_an_s_plan_until_stage_3` を消し、`test_attach_commands_do_not_send_an_s_plan_to_the_script` は今の意味のまま直す）

**Interfaces:**
- Consumes：Task 2〜7 のすべて。`run.py` の `ScriptResult`・`ScriptStateError`・`RUNNABLE_STATES`・`chapter_length_issue`・`length_estimate`・`schema_errors`・`_save`、`gates.g5_safety / g2_license / g4_recency / g6_review / title_issues / question_issues / _gate / summarize`、`run.py` の `findings_record`・`facts_record`。
- Produces：
  - `MIN_PLAN_VERSION = "1.6"`
  - `def run_s_script(conn, ssd_root: Path, config_dir: Path, episode_id: str, writer: SWriter, judge: SJudge, categories: dict[str, list[str]], cfg: ScriptConfig, *, work_episodes: int = 10, author_episodes: int = 5, force: bool = False, log: Callable[[str], None] = lambda _: None, now: datetime | None = None) -> ScriptResult`
- 流れ：
  1. 回が無い・形式 S でない・状態が planned/error でない（--force なし）→ `ScriptStateError`（状態は変えない）。企画の schema_version が 1.6 より前 → `ScriptStateError`「企画が古い版（{版}）。uv run koten plan --worry {悩み} で作り直す」。
  2. `EpisodeData.load(..., config_dir=config_dir)`。G5・G2・G4（今のまま。だめなら error で保存）。
  3. AI を呼ぶ前の止め（だめなら error で保存し、AI は呼ばない）：`short_missing`（「確かめた短い言い方が足りない：{short_id と state を「、」で}（uv run koten short todo --episode latest）」）・`stat_issues`・`finding_issues`・`senjin_issues` のうち、記号が解けなくなるもの（無い・使えない）。文が変わっただけの注は止めず G6 の確かめに回す（今の A〜D と同じ）。
  4. 章ごと（企画の章の順）に、1 + cfg.retries 回まで：`writer.write_chapter(previous=書き終えた章, feedback=前の問題)` → `s_chapter_issues` → 長さ（`chapter_length_issue`）→ 問題が無ければ `judge.judge`。検査と判定役の問題があれば次の回に渡す。回数を使い切って検査か判定役の問題が残れば、回を error で保存（「{chapter_id}（{role}）：{問題}」。verification の G1 にプログラムの検査、G3 に判定役）。長さだけが残ったら注にして進む。
  5. `writer.assemble` → `s_script_issues`（だめなら error）→ 章ごとに `screen = screen_items(...)`、台本に `description = description_lines(...)` → 題と問いかけを `title_issues`・`question_issues` で確かめ（だめなら仮の題・`S_FALLBACK_QUESTION`）→ G6・長さの見積もり・研究と事実の記録 → `schema_errors` → script_done で保存。
- CLI：`koten script --episode E…` は回の形式を読み、S なら `SWriter(make_llm(llm.script), prompts, cfg)`・`SJudge(make_llm(llm.judge), prompts, cfg.s_judge_prompt)` で `run_s_script`。`--show` は形式 S の台本なら、章ごとに見出し・語り（記号を差し込んだ文）・「画面：」の行を出し、最後に「説明欄：」の行を出す（いちばん上に今の「この回の筋」）。

- [ ] **Step 1: 失敗するテストを書く**（偽の書き手は役ごとに Task 4 の GOOD に当たる段落を返し、偽の判定役はいつも問題なし。CountingLLM で呼んだ数を数える）

```python
def test_s_script_reaches_script_done(s_env_planned):
    r = run_s_script(...)
    assert r.state == "script_done"
    assert [c["role"] for c in r.script["chapters"]] == ROLES
    assert r.script["schema_version"] == "1.5" and r.script["description"]
    assert all("screen" in c for c in r.script["chapters"])

def test_s_script_stops_on_stale_short(s_env_planned):   # Review Focus 1：findings.csv の claim_ja を直す
    r = run_s_script(..., writer=SWriter(counting, ...))
    assert r.state == "error" and "short todo" in r.state_msg and counting.calls == 0

def test_s_script_refuses_old_plan(s_env_planned_v15):  # Review Focus 2
    with pytest.raises(ScriptStateError, match="古い版"):
        run_s_script(...)
    assert state_of(conn, eid) == "planned"

def test_s_script_retries_then_errors(s_env_planned):   # 書き手がいつも「入社3年目」を書く
    r = run_s_script(..., cfg=ScriptConfig(retries=1))
    assert r.state == "error" and "数字" in r.state_msg and fake.calls_for("ch2") == 2

def test_judge_problem_blocks(s_env_planned): ...       # 判定役がいつも adds_action

def test_cli_script_and_show(s_env_planned, runner):
    assert runner.invoke(app, ["script", "--episode", "latest"]).exit_code == 0
    out = runner.invoke(app, ["script", "--episode", "latest", "--show"]).output
    assert "画面：" in out and "説明欄：" in out
```

- [ ] **Step 2: テストを動かし、失敗を見る**

Run: `uv run pytest tests/test_script_s.py -q`
Expected: FAIL

- [ ] **Step 3: `s_run.py`・run.py・cli.py を書く**

- [ ] **Step 4: テストを動かし、通るのを見る**

Run: `uv run pytest -q && uv run ruff check .`
Expected: PASS（全部）

- [ ] **Step 5: Commit**

```bash
git add src/koten/script/s_run.py src/koten/script/run.py src/koten/cli.py tests/test_script_s.py tests/test_plan_s.py
git commit -m "形式 S の台本を koten script で作る（足りない短い言い方があれば止まる）"
```

---

### Task 9: 文書と、Mac での確かめの手順

**Files:**
- Create: `docs/script_s.md`（形式 S の台本の作り：記号の一覧・章ごとの表（Task 3）・検査の決まり（Task 4）・判定役の問題（Task 6）・画面と説明欄（Task 7）・止まるとき）
- Modify: `CLAUDE.md`（よく使うコマンドの plan の行「形式 S の台本は段3 から（今は koten script が断る）」を「形式 S の台本は koten script で作る。確かめた短い言い方が足りなければ止まる（short todo）。docs/script_s.md」に。script の行に `--show` の 3 つの層）
- Modify: `docs/decisions.md`（「2026-12-09 段3-2 で決めたこと」：§8 の読み替えの表の要約・3-5 をまとめたこと・画面と説明欄はプログラムが組むこと。マイルストーンの状況の段3 の行）
- Modify: `docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md`（§8 の頭に「段3-2 の計画で読み替えた決め：docs/superpowers/plans/2026-12-09-stage3-script-v6.md の表」の 1 行）

- [ ] **Step 1: 文書を書く**
- [ ] **Step 2: 確かめる**

Run: `uv run pytest -q && uv run ruff check .`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add docs/script_s.md CLAUDE.md docs/decisions.md docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md
git commit -m "形式 S の台本の文書"
```

- [ ] **Step 4: Mac での確かめ（オーナーの作業。報告で頼む）**：`git pull` → `uv run koten plan --worry W0007`（保存）→ `uv run koten short todo --episode latest`（足りない行があれば push。Claude が確かめて `short accept`）→ `uv run koten script --episode latest` → `uv run koten script --episode latest --show`。音声と画面は段3-3 のあと。
