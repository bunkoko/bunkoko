# 対処法の2本立てと「先人のやり方」の台帳 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 形式 S の回で、対処法を「仕事面の手 → 気持ちの面の手」の2本立てにし、悩みの文に近い型を選び、オーナーが確かめた先人のやり方を手の前に置けるようにする。

**Architecture:** 型の一覧（config/coping_targets.yaml）に `side`・`with` を足し、選び方は近さ（e5）を並びに入れ、選んだ型から組（`Pick`）を作る。先人は新しい小さな台帳 config/senjin.csv（`koten.senjin`）で、確かめのページに「先人」のカードを足し、押した行だけを merge が書く。企画（planner）は組から coping_work と coping の2章を作り、型ごとに先人を 1 つ選んで章に付け、企画の JSON を 1.5 にする。

**Tech Stack:** Python 3.12・typer・PyYAML・SQLite（SSD）・pytest・Playwright（確かめのページのテスト）。新しい依存は入れない。

**Spec:** docs/superpowers/specs/2026-12-04-two-part-coping-and-senjin-design.md（2026-12-05 オーナー承認。以下「設計」）。土台は docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md（「S の設計」）。

## Global Constraints

- 回の問い・答え・提案・確かめ方・先人の行いの文は、台帳（型の一覧・senjin.csv）からコードが写す。LLM に書かせない・言い換えさせない（CLAUDE.md）。
- 読み込みは全部か何もしないか：型の一覧も senjin.csv も、問題が 1 つでもあれば全部の問題を 1 つの例外（`TargetsError`・`SenjinError`）にして止める。
- `side`・`with` を書いていない型の sha は変えない（オーナーの印を外さない）。`side: work` の型だけ、`side` と `with` を sha の材料に入れる。
- 仕事面の型だけの回は作らない（どの道でも、仕事面の型は組の気持ちの面の型と一緒に使う）。
- 2本立ての回の問いと答えは、気持ちの面の型から取る（2026-12-05 オーナー「はい」。設計 §6.2）。
- 確かめ方は、2本立ての回では気持ちの面の章に 1 回だけ（設計 §6.3 の 7）。
- 先人の行は、オーナーが確かめた行（checked_by がオーナーで、checked_sha が今の sha）だけを企画が選ぶ。`sources merge --accept-rest` は先人の行を入れない。AI が確かめた行という段は作らない。
- 先人の原文・訳は `interp_id`（config/renderings.csv の ID。`RENDERING_ID` の形）で指すだけ。自由な原文・訳を台帳に書かない。
- 先人の text_ja：120 字まで、効き目の言葉・研究と調査の言葉・除外カテゴリの言葉・です・ます を書かない。rights が copyrighted なら「」の引用を書かない。
- 物語の選び役の入力は 3,072 トークン以下のまま（選び役に渡すのは気持ちの面の型の文だけ）。
- 秒：coping_work は `target_sec: [75, 105]`・`tested_sec: [30, 30]`・`finding_sec: [30, 60]`・`senjin_sec: [20, 30]`。coping に `senjin_sec: [20, 30]` を足す。senjin_sec は企画の秒に入れない（段3 の G7 で使う）。全体は 720 秒を目安にし、章の下の端の和が 720 を超えるときは統計の 2 章を下の端より短くせず、合計が 720 を超えてよい。
- 版 1.4 の企画（今までに作った回）は今のまま読める（dry-run の表示・最近の数え方・`refresh_facts`）。
- コマンドは `uv run pytest`・`uv run ruff check .`。`git add -A` は使わない（ファイルを名前で足す）。
- 文書・メッセージ・コメントは日本語。

## Review Focus

1. 版 1.4 の企画（`thesis.work`・章の `senjin_id`・回の `senjin` が無い）を、最近の型・最近の先人の数え方、`refresh_facts`、dry-run の表示に通しても止まらず、`refresh_facts` は版を 1.4 のままにする（Task 5 の Step 1 のテスト `test_old_14_plan_still_reads`）。
2. `--question` に仕事面の型の鍵を渡しても組になり、言い回しの番号（`--question 2`）は気持ちの面の型の問いに当たる（Task 2 の `test_question_key_of_work_target_pairs`・Task 5 の `test_question_number_is_for_mind`）。
3. 組の片方だけが悩みのテーマと重なる（気持ちの面だけ重なる・仕事面だけ重なる）ときも組になり、片方が出ないことは無い（Task 2 の `test_pair_when_only_one_side_matches_theme`）。
4. 章の下の端の和が 720 を超える回（2本立てで両方に試した研究と、物語に事実）：合計は 720 を超え、統計の 2 章は下の端（150・120）より短くない。超えない回は今と同じく合計 720（Task 5 の `test_seconds_floor_keeps_stats`）。
5. 同じ先人の行が組の両方の型に付いている（targets が `a;b`）：1 回の中で 1 度だけ使い、2 つ目の章は次の行か無し（Task 6 の `test_same_senjin_row_used_once`）。

---

### Task 1: 型の一覧の `side`・`with`

**Files:**
- Modify: `src/koten/plan/targets.py`（`TARGET_KEYS`・`Target`・`_Reader.target`・`target_sha`・`read_targets`）
- Modify: `src/koten/cli.py`（`targets_list`）
- Test: `tests/test_targets.py`

**Interfaces:**
- Produces: `Target.side: str`（`"mind"` か `"work"`。YAML に無ければ `"mind"`）・`Target.partner: str`（YAML の `with`。mind の型は `""`）。`Target` の最後の 2 つの欄として、既定値つきで足す（ほかの所の `Target(...)` を壊さない）。`SIDES = ("mind", "work")`。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_targets.py。今のテストの、一覧を tmp に書いて読む形に合わせる）

```python
def test_side_and_with_are_read(...):
    ts = read_targets(conf)  # work_a（side: work, with: mind_a）と mind_a
    assert ts.get("work_a").side == "work" and ts.get("work_a").partner == "mind_a"
    assert ts.get("mind_a").side == "mind" and ts.get("mind_a").partner == ""

@pytest.mark.parametrize("patch, words", [
    ({"side": "other"}, "side は mind か work"),
    ({"side": "work"}, "with が無い"),                       # with なし
    ({"side": "work", "with": "nope"}, "with の nope が一覧に無い"),
    ({"side": "work", "with": "work_b"}, "with の work_b は仕事面"),
    ({"with": "mind_b"}, "気持ちの面の型に with は書かない"),
])
def test_side_and_with_are_refused(..., patch, words):
    with pytest.raises(TargetsError, match=words): read_targets(conf)

def test_two_work_targets_cannot_share_one_mind(...):
    # work_a と work_b が with: mind_a
    with pytest.raises(TargetsError, match="mind_a を 2 つの仕事面の型"): read_targets(conf)

def test_sha_unchanged_without_side(...):
    t = read_targets(conf).get("mind_a")
    old = {...今の target_sha の body の 10 個の鍵...}
    assert target_sha(t, forms) == text_sha(json.dumps(old, ensure_ascii=False, sort_keys=True))

def test_sha_covers_side_and_with_of_work(...):
    # 同じ文で with だけ変えた 2 つの仕事面の型の sha は違う
```

`targets list` の行のテスト（tests/test_targets.py の CLI のテストに足す）：仕事面の型の頭の行が `△ work_a［仕事の量］仕事面（組：mind_a）{target}` になる。気持ちの面の型の行は今と同じ。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_targets.py -q`（新しいテストが FAIL）

- [ ] **Step 3: 実装する**
  - `TARGET_KEYS` に `side`・`with`。`_Reader.target` で `side`（空なら `"mind"`）と `with` を読み、1 つの型だけで分かる決まり（side の値・work で with 無し・mind で with あり）を見る。
  - 型をまたぐ決まり（with の先が一覧にあり mind であること、1 つの mind を 2 つの work が指さないこと）は `read_targets` で全部の型を読んだあとに見て、同じ problems に足す。メッセージはテストの言葉を含める。
  - `target_sha`：`t.side == "work"` のときだけ body に `"side"` と `"with"` を足す（Claude の判断：`side: mind` を書いても書かなくても sha は同じ）。
  - `targets_list`：`t.side == "work"` なら頭の行の target の前に `仕事面（組：{partner}）`。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_targets.py -q` が PASS。`uv run koten targets list` で今の 7 つの型が読め、○ の 4 つは ○ のまま。

- [ ] **Step 5: Commit**

```bash
git add src/koten/plan/targets.py src/koten/cli.py tests/test_targets.py
git commit -m "型の一覧：side・with（仕事面の型と組の気持ちの面の型）"
```

### Task 2: 近さで選び、組（Pick）を作る ＋ 仕事面の型を一覧へ

**Files:**
- Modify: `src/koten/plan/targets.py`（`choose_target`・新しい `Pick`・`pair_for`）
- Modify: `src/koten/plan/planner.py`（`_plan_s` の型の選び方・`_pick_target`）
- Modify: `config/coping_targets.yaml`（work_overload に `side: work`・`with: overload_mind`。job_change_weekday を移す）
- Delete: `docs/research/2026-12-04-tenshoku-targets-held.yaml`（中身を一覧へ移したので）
- Modify: `docs/findings.md`（job_change_regret の行の、置き場の一文を消す）
- Test: `tests/test_targets.py`・`tests/test_plan_s.py`

**Interfaces:**
- Consumes: Task 1 の `Target.side`・`Target.partner`。
- Produces:
  - `choose_target(conn, targets, themes, *, recent: set[str], blocked, worry_text: str = "", encoder: Encoder | None = None, query_prefix: str = "") -> Target | None`。並びは `(テーマの順位, 鍵が recent にある, -近さ, 研究の段, 鍵)`。近さは `encoder.encode([query_prefix + worry_text, *(query_prefix + t.target for t in 候補)])` の内積（storyline.choose と同じ）。encoder が None なら近さは 0。
  - `@dataclass(frozen=True) class Pick: mind: Target; work: Target | None`
  - `pair_for(targets: Targets, t: Target) -> Pick`：t が work なら `Pick(targets.get(t.partner), t)`、mind ならその鍵を partner に書いた work（無ければ None）と組む。
  - `Planner._pick_target(...) -> Pick`（今の `Target` を返す所を `Pick` に）。
  - `used_target_ids(plan: dict) -> list[str]`（planner のモジュールの関数）：`thesis.target_id` と、あれば `thesis.work.target_id`。最近の型の数え方はこれを使う（2本立ての回は 2 つとも最近に数える。設計 §5）。

- [ ] **Step 1: 失敗するテストを書く**

```python
# tests/test_targets.py
def test_closeness_before_research_tier(...):
    # 同じテーマの 2 つの型。研究の段は b が上、悩みの文に近いのは a（内積を決められる偽の encoder）
    t = choose_target(conn, ts, ["仕事の量"], recent=set(), blocked={}, worry_text="w",
                      encoder=FakeEncoder({...}), query_prefix="query: ")
    assert t.target_id == "a"

def test_without_encoder_order_is_tier_then_id(...):   # encoder=None は今の並び（近さ 0）

def test_pair_for_both_directions(...):
    assert pair_for(ts, ts.get("work_a")) == Pick(ts.get("mind_a"), ts.get("work_a"))
    assert pair_for(ts, ts.get("mind_a")) == Pick(ts.get("mind_a"), ts.get("work_a"))
    assert pair_for(ts, ts.get("mind_b")) == Pick(ts.get("mind_b"), None)

def test_pair_when_only_one_side_matches_theme(...):   # Review Focus 3
    # work_a だけが悩みのテーマと重なる → Pick(mind_a, work_a)。mind_a だけが重なる → 同じ組

# tests/test_plan_s.py
def test_question_key_of_work_target_pairs(...):        # Review Focus 2
    pick = planner._pick_target(ts, worry, themes, "work_a", recent=set(), blocked={})
    assert pick.mind.target_id == "mind_a" and pick.work.target_id == "work_a"

def test_recent_counts_both_targets_of_a_pair(...):
    assert used_target_ids({"thesis": {"target_id": "m", "work": {"target_id": "w"}}}) == ["m", "w"]
    assert used_target_ids({"thesis": {"target_id": "m"}}) == ["m"]   # 版 1.4
```

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_targets.py tests/test_plan_s.py -q`

- [ ] **Step 3: 実装する**
  - `choose_target` に近さを足す。仕事面の型も候補（テーマで）。
  - `_pick_target`：`--question` の鍵なら、その型のテーマが悩みのテーマと重なるかを今のとおり見てから `pair_for`。鍵が無ければ `choose_target`（`worry_text=worry["text_general"]`・`encoder=self.encoder`・`query_prefix=self.cfg.query_prefix`）のあと `pair_for`。
  - `_plan_s` は `pick.mind` を今の `target` の所に使う（2本立ての章は Task 5）。`choose_target` に渡す最近の型は `used_target_ids` で数える。`_thesis` の数え方は今のまま `thesis.target_id` で数える（確かめ方の形は回ごとに 1 つ進む。2本立ての回で 2 つ進めない）。
  - config：work_overload に `side: work`・`with: overload_mind`。job_change_weekday をコメントごと held ファイルから一覧（job_change_regret の前）へ移し、`side: work`・`with: job_change_regret` を足して、held ファイルを `git rm`。docs/findings.md の job_change_regret の行の「仕事面の job_change_weekday（…）は、…置く。」を「仕事面の job_change_weekday（ふつうの平日どうしを比べる）と組で読む（2本立て）。」に直す。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest -q` 全部が PASS。`uv run koten targets list` で work_overload と job_change_weekday が「仕事面（組：…）」で出る。

- [ ] **Step 5: Commit**

```bash
git add src/koten/plan/targets.py src/koten/plan/planner.py config/coping_targets.yaml docs/findings.md tests/test_targets.py tests/test_plan_s.py
git rm docs/research/2026-12-04-tenshoku-targets-held.yaml
git commit -m "型の選び方：悩みの文との近さ・仕事面と気持ちの面の組。work_overload と job_change_weekday を仕事面に"
```

### Task 3: 先人の台帳 `koten.senjin`

**Files:**
- Create: `src/koten/senjin.py`
- Create: `config/senjin.csv`（列の行だけ）
- Modify: `src/koten/cli.py`（`koten senjin list`）
- Test: `tests/test_senjin.py`

**Interfaces:**
- Produces（`koten.senjin`）：
  - `SENJIN_FILE = "senjin.csv"`、`SENJIN_COLUMNS = ("senjin_id", "targets", "person_ja", "person_id", "era", "text_ja", "interp_id", "passage_id", "source_ja", "source_title", "source_where", "edition", "source_url", "rights", "evidence", "status", "checked_by", "checked_at", "checked_sha", "note")`
  - `ID = re.compile(r"SJ-[0-9a-z][0-9a-z-]*$")`、`ERAS = ("classic", "modern")`、`RIGHTS = ("public_domain", "copyrighted")`、`STATUSES = ("verified", "draft")`、`TEXT_MAX = 120`、`PERSON_MAX = 20`、`SOURCE_MAX = 30`
  - `class SenjinError(ValueError)`
  - `@dataclass(frozen=True) class Senjin`：列ごとの欄（`targets: tuple[str, ...]`、ほかは `str`）と `def owner_ok(self) -> bool`（checked_by がオーナーで checked_sha == `senjin_sha(self)`）。
  - `senjin_sha(s: Senjin) -> str`：checked_by・checked_at・checked_sha・status・note を除いた欄の JSON の `text_sha`。
  - `senjin_text_problem(text: str, *, blocked: dict[str, list[str]], quotes_ok: bool) -> str | None`
  - `read_senjin(config_dir: Path, *, target_ids: Collection[str]) -> list[Senjin]`（ファイルが無い・列の行だけなら `[]`）
  - `row_of(s: Senjin) -> dict[str, str]`（CSV に書く 1 行。Task 4 が使う）
- `person_id` は設計 §7.1 に無い列（Claude の判断）：物語から外す人の ID（`aozora:person:000000` か `canon:person:名前`）。空でよい。空で passage_id があれば、企画が canon.yaml の作品の作者から出す（Task 6）。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_senjin.py。tmp の config に canon.yaml・blocked_keywords.yaml を写して使う）

```python
def test_reads_a_good_row(...): rows = read_senjin(conf, target_ids={"work_a"}); assert rows[0].targets == ("work_a",)

@pytest.mark.parametrize("patch, words", [
    ({"senjin_id": "S-x"}, "SJ- で始まる"),
    ({"targets": "nope"}, "型の一覧に無い"),
    ({"era": "old"}, "era は classic か modern"),
    ({"rights": "free"}, "rights は public_domain か copyrighted"),
    ({"text_ja": "あ" * 121}, "120字まで"),
    ({"text_ja": "毎朝の段取りで仕事が改善した"}, "効き目"),
    ({"text_ja": "研究によれば朝に計画した"}, "研究と調査"),
    ({"text_ja": "朝に計画しました"}, "です・ます"),
    ({"rights": "copyrighted", "text_ja": "「点と点」を語った"}, "引用"),
    ({"interp_id": "X-1"}, "interp_id"),
    ({"passage_id": "nowork:1"}, "作品記号"),
    ({"source_url": "https://ja.wikipedia.org/wiki/x"}, "ウィキペディア"),
    ({"evidence": ""}, "evidence が空"),
    ({"person_id": "someone"}, "person_id"),
])
def test_refused(..., patch, words): ...

def test_all_or_nothing(...):   # 2 行の片方が悪い → SenjinError で何も返さない。メッセージに両方の問題
def test_owner_ok_breaks_when_text_changes(...):
def test_empty_file_is_empty(...): assert read_senjin(conf, target_ids=set()) == []
```

`koten senjin list` のテスト：オーナーの行は `○ SJ-a［work_a］ベンジャミン・フランクリン（フランクリンの自伝）{text_ja}`、ほかは `△`。台帳に問題があれば赤で出して終わりの値 2。

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_senjin.py -q`

- [ ] **Step 3: 実装する**
  - CSV の読み方と問題の集め方は `koten.findings.read_findings` に合わせる（全部の問題を 1 つの `SenjinError`）。
  - 文の言葉は `koten.plan.targets` の `EFFECT_WORDS`・`RESEARCH_WORDS`・`POLITE_END` と、`koten.worries.master.keyword_block`（除外カテゴリ）。数字・年は止めない（行いの中の年は台帳の事実として差し込む。設計 §8）。
  - passage_id は `koten.ref.texts.load_canon` と `passage_problem`。interp_id は `koten.ref.texts.RENDERING_ID`。person_id は `^(?:aozora:person:\d+|canon:person:\S+)$`。
  - ウィキペディア：source_url のホストが `wikipedia.org` か、その下（`*.wikipedia.org`）なら断る。evidence は空を断り、`wikipedia.org` を含めば断る（Claude の判断：確かめた本文の場所を書く欄なので）。
  - status は verified（オーナーの行）か draft。checked_at は `YYYY-MM-DD` か空。
  - `koten senjin list`：`read_targets` の鍵を `target_ids` に渡す。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_senjin.py -q` が PASS。`uv run koten senjin list` が「先人の行はまだありません」の形で終わる。

- [ ] **Step 5: Commit**

```bash
git add src/koten/senjin.py config/senjin.csv src/koten/cli.py tests/test_senjin.py
git commit -m "先人のやり方の台帳 config/senjin.csv と koten senjin list"
```

### Task 4: 確かめのページの「先人」カードと `sources merge`

**Files:**
- Modify: `src/koten/sources/check.py`（`read_drafts`・`normalize_drafts`・`_ID_FIELDS`・新しい `senjin_key`・`page_items`・`build_page`・`MergeResult`・`merge_checks`）
- Modify: `src/koten/sources/page.html`（カードの種類・`cardSenjin`・押せる条件・押した結果）
- Modify: `src/koten/cli.py`（`sources page`・`sources merge` の表示）
- Test: `tests/test_sources.py`・`tests/test_sources_page.py`

**Interfaces:**
- Consumes: Task 3 の `Senjin`・`read_senjin`・`senjin_sha`・`row_of`・`SENJIN_COLUMNS`・`SENJIN_FILE`。
- Produces：下書きの JSON に `senjin` の並び（各要素は SENJIN_COLUMNS のうち status・checked_* を除く欄と、任意の `check_note`）。`senjin_key(d) -> str`（`_key("j", senjin_id, targets, person_ja, text_ja, interp_id, passage_id, source_ja, source_url)`）。ページの項目 `kind: "senjin"`。`MergeResult.senjin_added: list[str]`。

- [ ] **Step 1: 失敗するテストを書く**

```python
# tests/test_sources.py
def test_senjin_ok_becomes_owner_row(...):
    res = merge_checks(drafts, {key: {"v": "ok", "at": ms, "read": True}}, conf)
    row = read_senjin(conf, target_ids=...)[0]
    assert res.senjin_added == ["SJ-a"] and row.owner_ok() and row.status == "verified"

def test_senjin_fix_text_is_written_and_hashed(...):   # fix.text_ja を押したときの文で書き、sha もその文
def test_senjin_never_from_accept_rest(...):          # 押していない先人の行は --accept-rest でも書かない
def test_senjin_ng_not_written(...):
def test_bad_senjin_writes_no_ledger(...):            # 押した先人の行の文が決まりに合わない → SourcesError、stats.csv・findings.csv・senjin.csv のどれも変わらない
def test_page_items_senjin(...):                       # kind・id・text・interp_text（renderings.csv の文）・source・url・evidence

# tests/test_sources_page.py（Playwright。今のカードのテストの形）
def test_senjin_card_needs_the_read_tick(...):         # 「出典の本文で確かめた」に印を付けるまで「合っている」が押せない
```

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_sources.py tests/test_sources_page.py -q`

- [ ] **Step 3: 実装する**
  - `read_drafts`・`normalize_drafts` の部分に `senjin`、`_ID_FIELDS` に `senjin_id`。
  - `page_items(drafts, *, excerpt=None, renderings: Mapping[str, str] | None = None)`：先人の項目に、interp_id の文（renderings の `display_text`、空なら `text`）を `interp_text` として入れる。`build_page` と `sources page` が config/renderings.csv から渡す（`koten.ref.texts.read_renderings` を使う。読めなければ空の dict）。
  - page.html：カードの種類の並びに `["senjin", "先人のやり方", "出典を開き、行いの文が出典に書いてあることだけで、作り話や言い換えでないのを確かめたら「合っている」。"]`。`cardSenjin`：人・時代・行いの文（台本に入る形）・原文や訳（interp_text があるとき）・出典・書誌・URL を開く・確かめた場所（evidence）・見直し役のメモ・印「出典の本文で、行いの文が書いてあることだけだと確かめた」（`read`）・言い方を直す（`fix.text_ja`・メモ）。押せる条件は研究のカードと同じく `read` の印。押した結果の doc に `read`。
  - `merge_checks`：先人の行は、押した「合っている」だけを `row_of` の形で書く（checked_by オーナー・checked_at 押した日・status verified・checked_sha は fix を当てたあとの `senjin_sha`）。「違う」は `rejected`。押していない行は `accept_rest` でも書かない。書く前に、今の senjin.csv の行（同じ鍵は置き換え）と合わせた全部を `read_senjin` で確かめ、問題があれば `SourcesError` にして、どの台帳も書かない（今の一時ファイル → 置き換えの流れに senjin.csv を足す）。
  - `sources merge` の表示に「先人の行：{数}（{鍵}）」。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest tests/test_sources.py tests/test_sources_page.py -q` が PASS。

- [ ] **Step 5: Commit**

```bash
git add src/koten/sources/check.py src/koten/sources/page.html src/koten/cli.py tests/test_sources.py tests/test_sources_page.py
git commit -m "確かめのページに「先人」のカード。押した行だけを senjin.csv にオーナーの行として書く"
```

### Task 5: 企画の2本立て（章・回の筋・秒・研究・版 1.5・dry-run）

**Files:**
- Modify: `config/formats.yaml`（S の章）
- Modify: `src/koten/findings.py`（`S_FINDING_ROLES`）
- Modify: `src/koten/plan/planner.py`（`PLAN_SCHEMA_VERSION_S`・`_plan_s`・`_thesis`・新しい `_thesis_work`・`_chapters_s`・`s_range`・`spill_to_stats`・`refresh_facts`）
- Modify: `src/koten/cli.py`（`_echo_thesis`）
- Test: `tests/test_plan_s.py`

**Interfaces:**
- Consumes: Task 2 の `Pick`・`used_target_ids`。
- Produces:
  - `PLAN_SCHEMA_VERSION_S = "1.5"`。
  - formats.yaml の S：study のあと coping の前に `{role: coping_work, optional: true, target_sec: [75, 105], tested_sec: [30, 30], finding_sec: [30, 60], senjin_sec: [20, 30]}`。coping に `senjin_sec: [20, 30]`。
  - `S_FINDING_ROLES = {"study", "coping_work", "coping"}`。
  - `thesis["work"]`（2本立てのときだけ）：`{"target_id", "target", "question_no", "question_first", "question_second", "answer", "proposal": {"kind", "tested", "why", "text"}, "sha"}`。howto は持たない。
  - 章 coping_work：`finding_ids`・`basis`（coping と同じ形）。
  - `Planner._thesis_work(self, work: Target, basis: Basis, forms: tuple[str, ...]) -> dict[str, Any]`（上の `thesis["work"]` を返す）。
  - `spill_to_stats(chapters, total, *, floors: Mapping[str, int] | None = None) -> None`：差が負のとき、統計の 2 章を floors（その章の範囲の下の端）より下げない。
  - `s_range` は coping_work も coping と同じ規則（tested_sec・bare_sec・fact_sec）。

- [ ] **Step 1: 失敗するテストを書く**（tests/test_plan_s.py。今の 1 つの型の回のテストの形で、組のある一覧を使う）

```python
def test_two_part_chapters_in_order(...):
    roles = [c["role"] for c in plan["chapters"]]
    assert roles == ["opening", "stats_now", "stats_past", "study", "coping_work", "coping", "story", "ending"]
    assert plan["schema_version"] == "1.5"
    assert plan["thesis"]["target_id"] == "mind_a" and plan["thesis"]["work"]["target_id"] == "work_a"
    assert "howto" in plan["thesis"] and "howto" not in plan["thesis"]["work"]

def test_single_mind_plan_has_no_work(...):            # 組の無い気持ちの面の型：coping_work の章も thesis.work も無い

def test_question_number_is_for_mind(...):             # Review Focus 2：--question 2 → thesis.question_no == 2、work の言い回しは work を使った回の数 % 3 + 1

def test_study_takes_mind_first_up_to_two(...):
    # mind に関係の研究 1 件、work に 2 件 → study は [mind の 1 件, work の 1 件 目]、見出しは mind の study_heading
    # mind に 0 件、work に 1 件 → 見出しは work の study_heading

def test_same_why_read_once_in_work_chapter(...):      # 2 つの型の why が同じ研究（台帳を 2 つの的に結べないので、basis を作って _chapters_s に渡す単体のテスト）：coping_work に出て、coping の finding_ids と basis.why に出ない

def test_seconds_floor_keeps_stats(...):               # Review Focus 4
    # 2本立てで両方に試した研究、物語に事実 → sum > 720、stats_now >= 150、stats_past >= 120
    # 1 つの型の回 → sum == 720（今と同じ）

def test_old_14_plan_still_reads(...):                 # Review Focus 1
    plan14 = {...今のテストの版 1.4 の企画...}
    out = refresh_facts(conn, plan14, formats)
    assert out["schema_version"] == "1.4"
    # _echo_thesis(conn, plan14) が止まらず、今と同じ 4 行を出す

def test_dry_run_lines_two_part(...):
    # 「研究とその強さ（仕事面）：」「研究とその強さ（気持ちの面）：」「提案とその根拠（仕事面）：…（…。的 work_a）」「提案とその根拠（気持ちの面）：」の 4 行。1 つの型の回は今の 2 行のまま
```

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_plan_s.py -q`

- [ ] **Step 3: 実装する**
  - `_plan_s`：`pick.work` があれば `coping_basis` を work にも。研究は 1 回 1 度：work の why・tested を先に取り、mind の章からはそれと同じ ID を外す（mind の章の `basis.why`・`basis.tested` も None に。設計 §6.3）。
  - study：`study_findings(mind, exclude=使った全部)` のあと `study_findings(work, exclude=使った全部 + mind の分)` をつなぎ、先頭 2 件。見出しは 1 件目の研究の型の `study_heading`。
  - `_thesis_work`：言い回しの番号は、取り消していない全部の企画（`self._recent_plans()`）のうち `thesis.work.target_id` が同じ回の数 % 3 + 1（気持ちの面の `_thesis` と同じ数え方）。sha は `target_sha(work, forms)`。
  - `_chapters_s(..., work: Target | None = None, work_basis: Basis | None = None)`：coping_work は optional で、work があるときだけ作る。
  - 秒：`_chapters_s` と `refresh_facts` は floors に stats_now・stats_past の `target_sec` の下の端を渡す。
  - `refresh_facts`：形式 S の版は、企画の版が "1.4" か "1.5" ならそのまま（"1.4" の企画を 1.5 に上げない）。
  - notes：仕事面の型もオーナーが確かめていなければ、気持ちの面と同じ注を足す。
  - `_echo_thesis`：`thesis.work` があれば、研究と提案を（仕事面）（気持ちの面）の 2 行ずつ。仕事面の研究は coping_work の章の basis から。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest -q` 全部が PASS。

- [ ] **Step 5: Commit**

```bash
git add config/formats.yaml src/koten/findings.py src/koten/plan/planner.py src/koten/cli.py tests/test_plan_s.py
git commit -m "形式 S の企画：仕事面と気持ちの面の2本立て（章・回の筋・秒の下の端・研究・版 1.5・dry-run）"
```

### Task 6: 企画の先人（選び方・章の senjin_id・物語から外す・dry-run）

**Files:**
- Modify: `src/koten/senjin.py`（`choose_senjin`）
- Modify: `src/koten/plan/planner.py`（`_plan_s`・`_chapters_s`・`story_pick`）
- Modify: `src/koten/cli.py`（dry-run の先人の行）
- Test: `tests/test_senjin.py`・`tests/test_plan_s.py`

**Interfaces:**
- Consumes: Task 3 の `read_senjin`・`Senjin`・`senjin_sha`、Task 5 の章。
- Produces:
  - `choose_senjin(rows: Sequence[Senjin], target_id: str, *, recent: set[str], taken: set[str]) -> Senjin | None`：`owner_ok()` で、target_id が targets にあり、taken に無い行を、(recent にある, era が classic でない, senjin_id) の順で 1 つ。
  - 章 coping_work・coping に `senjin_id: str | None`。回に `senjin: {senjin_id: sha}`。
  - `Planner.story_pick(..., exclude_work_ids: Collection[str] = (), exclude_author_ids: Collection[str] = ())`：今の絞り込みに足す。

- [ ] **Step 1: 失敗するテストを書く**

```python
# tests/test_senjin.py
def test_choose_owner_rows_classic_first(...):        # オーナーでない行は選ばない、classic が modern より先、recent は後ろ
def test_same_senjin_row_used_once(...):              # Review Focus 5：targets "work_a;mind_a" の 1 行 → work で選ぶと、mind は taken で次の行か None

# tests/test_plan_s.py
def test_senjin_ids_on_chapters(...):
    assert ch["coping_work"]["senjin_id"] == "SJ-w" and ch["coping"]["senjin_id"] == "SJ-m"
    assert plan["senjin"] == {"SJ-w": senjin_sha(w), "SJ-m": senjin_sha(m)}

def test_no_senjin_is_none(...):                       # オーナーの行が無い → senjin_id は None、senjin は {}

def test_senjin_person_and_work_left_out_of_story(...):
    # passage_id tsurezure:52 の行 → story_pick に canon:tsurezure と兼好の author_id（canon.yaml の作者から koten.canon.build.author_id）が渡る
    # person_id を書いた行 → その ID（_with_aliases を通す）

def test_missing_interp_is_noted(...):                 # interp_id が SSD の renderings の表に無い → 行は使い、notes に「先人 SJ-… の原文は飛ばす（時代の解釈 I-… が SSD に無い。uv run koten ref build）」

def test_dry_run_senjin_lines(...):
    # 2本立て：「先人（仕事面）：{人}（{出典}）{text_ja の頭 40 字}」「先人（気持ちの面）：…」
    # 無い：「先人：なし（台帳にオーナーが確かめた行が無い）」
```

- [ ] **Step 2: 走らせて落ちるのを見る** — `uv run pytest tests/test_senjin.py tests/test_plan_s.py -q`

- [ ] **Step 3: 実装する**
  - `_plan_s`：`read_senjin(self.config_dir, target_ids=一覧の鍵)`（`SenjinError` は `PlanError` に）。最近の先人は直近 `cfg.stat_episodes` 個の企画の章の `senjin_id`（版 1.4 の企画は無いので空）。work の章 → mind の章の順に `choose_senjin`、taken は共有。
  - 先人は物語より前に決め、外す作品は passage_id の作品記号から `canon:{作品記号}`、外す人は person_id か、無ければ canon.yaml の作品から `koten.canon.build.author_id`。どちらも `_with_aliases` を通す。最近の作品・人の数（usage の表）には入れない（設計 §6.4）。
  - interp_id が SSD の `renderings` の表に無ければ、上の注を notes に足す（行は使う）。
  - dry-run：章の senjin_id から台帳の行を引いて出す。版 1.4 の企画（senjin_id の鍵が無い）は先人の行を出さない。

- [ ] **Step 4: 走らせて通るのを見る** — `uv run pytest -q` が全部 PASS、`uv run ruff check .` がきれい。

- [ ] **Step 5: Commit**

```bash
git add src/koten/senjin.py src/koten/plan/planner.py src/koten/cli.py tests/test_senjin.py tests/test_plan_s.py
git commit -m "形式 S の企画：先人の行を型ごとに 1 つ選び、同じ回の物語から外す"
```

### Task 7: 文書と Mac の受け入れ

**Files:**
- Create: `docs/senjin.md`（台帳の列・書き方・下書き → 見直し → スマホで押す → merge の流れ・青空文庫の本文は Mac の `koten ref show --passage …` で照らすこと。設計 §7）
- Modify: `docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md`（§6.1・§6.6・§6.7・§6.12 の頭に「2本立てと先人は docs/superpowers/specs/2026-12-04-two-part-coping-and-senjin-design.md」の 1 行）
- Modify: `docs/ref_sources.md`（先人の古典の本文の照らし方の手順）
- Modify: `CLAUDE.md`（よく使うコマンドに `uv run koten senjin list` と、先人の下書きは `sources` の流れで押すこと）
- Modify: `docs/decisions.md`（「マイルストーンの状況」に、この計画の作業の終わりと、Mac の受け入れ待ち）

- [ ] **Step 1: 書く**（上のとおり。CLAUDE.md は 1〜2 行だけ足す）
- [ ] **Step 2: 確かめる** — `uv run pytest -q` が全部 PASS、`uv run ruff check .` がきれい、`uv run koten targets list` と `uv run koten senjin list` が止まらない。
- [ ] **Step 3: Commit**

```bash
git add docs/senjin.md docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md docs/ref_sources.md CLAUDE.md docs/decisions.md
git commit -m "文書：2本立てと先人の台帳"
```

- [ ] **Step 4: Mac の受け入れ（オーナーに渡すコマンド）** — 設計 §10：

```bash
git pull
uv run koten targets list
uv run koten plan --worry W0007 --format S --dry-run --force
uv run koten plan --worry W0011 --format S --dry-run --force
uv run koten plan --worry W0005 --format S --dry-run --force
```

見込み：W0007 は work_overload ＋ overload_mind、W0011 は job_change_weekday ＋ job_change_regret で「進路を選ぶ若い人では」の章がある、W0005 は after_work_mind だけ。章の順が設計 §6.1 のとおり。選び役の入力はどれも 3,072 トークン以下。先人はまだオーナーの行が無いので「先人：なし」。
