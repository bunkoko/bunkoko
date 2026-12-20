# 回の入り方と数字の章の順を回ごとに変える ＋ あいまいな言い方の検査（2026-12-20 オーナー 質問2「はい」）

> 作る人へ：この計画は 1 人で上から順に作る（サブエージェントを作らない）。作業ごとにテストを足して通し、
> `git add` はファイルを名指しで（`-A`・`-f` を使わない。.superpowers/ を入れない）commit する。push はしない。
> 終わったら全部のテスト（`uv run pytest -q`）と `uv run ruff check .`・変えたファイルの `uv run ruff format`
> を通し、下の「渡すもの」を書く。

**目的**：形式 S の回の、はじめの章の入り方（3 つ）と、数字の 2 つの章の順（2 つ）を、直前の回と同じに
ならないように回す（案 docs/superpowers/specs/2026-12-20-opening-order-variety.md。オーナー「はい」）。あわせて、
オーナーの「曖昧さを残した文章は説明欄でもそうだが、動画中でも使わないでほしい」を、書き手の決まりと
プログラムの検査に入れる（CLAUDE.md の「説明欄と動画（語り・画面の文字）では、指すものがあいまいな言い方…」）。

**作り**：企画（koten plan、形式 S）が `plan_json["layout"] = {"opening": …, "order": …}` を選んで書き、
`order` が今→昔なら stats_now と stats_past の章を入れ替えてから章の ID（ch0…）を振る。書き手（新しい
script_v13）と s_writer の章ごとの手本は、layout で入り方・順に合う文を選ぶ。s_marks は入り方ごとに
はじめの章で使える記号・要る記号を変え、s_checks は例え話の断りを言う章を入り方で変える。判定役は新しい
judge_v10。あいまいな言い方の一覧は、もうある `src/koten/vague.py`（`vague_phrases(text) -> list[str]`）を使う。

**守ること**
- 出した版のプロンプト（script_v12.md・judge_v9.md など）は書き換えない。`prompts/script_v13.md`・
  `prompts/judge_v10.md` を、今の版を写して作り、`config/settings.toml` の `s_prompt`・`s_judge_prompt` と
  `src/koten/script/writer.py` の `ScriptConfig` の既定（`s_prompt`・`s_judge_prompt`）を替える（settings の
  注は今の行にならって 1 行足す）。
- 物語で振り返る章・答えのまとめ（recap）・おわりの章・対処法の章の位置は変えない。はじめの章はいつも最初。
  昔の人の話から入る型は作らない（オーナー「古典や小説は援用する程度」）。
- 数字・研究・事実は記号でだけ（今の決まりのまま）。新しい手本の文にも数字（0〜9・０〜９）を書かない。
- 押しつけない言い方（「〜のではないだろうか」「これは私の考えだが」）と例え話の入り（「たとえば〜という
  会社員がいるとしよう」）は、あいまいさの検査で止めない（vague.py はそうなっている。vague.py の一覧は
  変えない。足したいときは「渡すもの」に書く）。

## 決めた値（そのまま使う）

```python
# src/koten/plan/layout.py
OPENINGS = ("numbers", "scene", "question")
ORDERS = ("past_first", "now_first")
# 回す順（はじめての回はいちばん上＝今までと同じ形）
LAYOUTS = (
    ("numbers", "past_first"),
    ("scene", "now_first"),
    ("question", "past_first"),
    ("numbers", "now_first"),
    ("scene", "past_first"),
    ("question", "now_first"),
)
LEGACY = {"opening": "numbers", "order": "past_first"}  # layout の無い前の企画（今までの形）
OPENING_LABELS = {"numbers": "数字から", "scene": "人の一場面から", "question": "回の問いから"}
ORDER_LABELS = {"past_first": "昔と比べてから今", "now_first": "今を見てから昔と比べる"}
```

dry-run（と保存のとき）の行：`  入り方：人の一場面から／数字の順：今を見てから昔と比べる`
（`例え話の人物：` の行のすぐ下。cli.py の `if persona := result.get("persona"):` の所）。

## Review Focus（テストで押さえる、まちがえやすい所）

1. 前の回が layout の無い企画（None）のとき：今までの形（LEGACY）として扱い、次は入り方も順も違うものになる。
2. 回の問いの記号が無い企画（thesis が無い・的の問いが無い）では、「回の問いから」を選ばない。
3. 今→昔の企画で、章の ID が新しい並びの順（ch0 はじめ、ch1 いま、ch2 昔…）で振られ、recap の target_ids・
   秒の割り振り（spill_to_stats）が今までどおり合う。
4. 「人の一場面から」の回：例え話の断りは、はじめの章では通り、いまの数字の章では止まる。人物の呼び名は
   はじめの章といまの数字の章の両方に要る。「数字から」「回の問いから」の回は今までどおり（断りはいまの
   数字の章だけ）。
5. 前の企画（layout が無い）で koten script を動かすと、章を並べ替えずに、入り方だけ選んで（順は
   past_first）plan_json に書き足す（章の ID と付けた事実・語釈が変わらない）。

---

## 作業1：入り方と順の選び方 `src/koten/plan/layout.py`

**ファイル**：作る `src/koten/plan/layout.py`・`tests/test_layout.py`

- 上の「決めた値」を置く。
- `class LayoutError(ValueError)`。
- `normalize_layout(raw: object) -> dict[str, str]`：dict で opening・order が上の値なら写しを返す。None は
  LEGACY の写し。それ以外の形は LayoutError。
- `choose_layout(recent: list[dict | None], *, question: bool) -> dict[str, str]`：
  - recent は前の形式 S の企画の layout（新しい順。None は LEGACY）。
  - 候補は LAYOUTS のうち、question が False なら opening が "question" のものを除いたもの。
  - recent があれば、直前（recent[0]）と opening も order も違うものだけにする（残らなければ、order だけ
    違うもの。それも無ければ全部）。
  - 候補を「recent の中でいちばん最近に使った位置」が遠い順（使っていないものが先、次に古いもの）に並べ、
    同じなら LAYOUTS の順で最初のものを返す（dict の写し）。
- `choose_opening(recent: list[dict | None], *, question: bool) -> dict[str, str]`：前の企画に書き足す用。
  order は "past_first" に決め、opening だけ直前と違うものを、上と同じ並べ方で選ぶ（question が False なら
  "question" を除く）。
- `layout_line(layout: dict) -> str`：`入り方：{OPENING_LABELS}／数字の順：{ORDER_LABELS}`。

テスト（tests/test_layout.py）：
- `test_first_episode_keeps_the_current_form`：`choose_layout([], question=True) == {"opening": "numbers", "order": "past_first"}`。
- `test_legacy_previous_counts_as_numbers_past_first`：`choose_layout([None], question=True) == {"opening": "scene", "order": "now_first"}`。
- `test_twelve_episodes_never_repeat_the_last_opening_or_order`：前の結果を recent の頭に足しながら 12 回選ぶ。
  続く 2 回で opening も order も違う。はじめの 6 回は 6 通り全部で、重ならない。
- `test_no_question_opening_without_a_question`：question=False で 12 回回して "question" が出ない。続く 2 回で
  order は違う。
- `test_choose_opening_for_old_plans`：`choose_opening([None], question=True) == {"opening": "scene", "order": "past_first"}`。
- `test_normalize_layout`：None → LEGACY、正しい dict はそのまま、`{"opening": "story"}` などは LayoutError。
- `test_layout_line`：`layout_line({"opening": "scene", "order": "now_first"}) == "入り方：人の一場面から／数字の順：今を見てから昔と比べる"`。

## 作業2：企画で選んで並べる（planner・cli）

**ファイル**：`src/koten/plan/planner.py`・`src/koten/cli.py`・tests（今の企画のテストのファイルに足す。
`grep -n "persona" tests/test_plan*.py` で人物のテストの場所を見る）

- `_plan_s` で、章を組む前に layout を選ぶ：`recent = [p.get("layout") for p in self._recent_plans() if p.get("format") == "S"]`、
  `question` は、この企画の回の問い（thesis の的の問い。s_marks の `_main_target(plan)` が使う的）があるか。
  章の組み立て（planner.py の `for spec in self.formats["S"]["chapters"]:` の関数）に layout を渡し、order が
  "now_first" なら、yaml の並びの stats_past と stats_now の位置を入れ替えてから回す（ほかの章はそのまま）。
  章の ID の付け直し（`c["chapter_id"] = f"ch{i}"`）は今の所のまま、入れ替えたあとの並びで振られる。
- `plan["layout"] = layout` を、`plan["persona"]` を書く所の隣で書く。PLAN の schema の版は上げない
  （persona と同じく、無くてよい鍵）。
- cli.py の `例え話の人物：` を出す所のすぐ下に、`if layout := result.get("layout"):` で
  `typer.echo(f"  {layout_line(layout)}")`。
- テスト：
  - 前の企画が無い DB で企画すると layout が LEGACY と同じで、章の順は今までどおり（ch1 が stats_past）。
  - 前の企画（layout が past_first）があると、次の企画は now_first で、ch1 が stats_now・ch2 が stats_past、
    recap の target_ids と各章の秒が、past_first のときと同じ組（章の ID だけ違う）。
  - 回の問いの無い企画では opening が "question" にならない（Review Focus 2。作りにくければ `choose_layout`
    に渡す question の値を確かめるテストでよい）。
  - dry-run の出力に `入り方：` の行がある。

## 作業3：記号（s_marks）と画面（s_layers）

**ファイル**：`src/koten/script/s_marks.py`・`src/koten/script/s_layers.py`・tests（今の s_marks・s_layers の
テストのファイルに足す）

- layout は `normalize_layout(plan.get("layout"))` で読む（無い企画は LEGACY）。
- はじめの章（opening）で使える記号：
  - numbers：今のまま（`_opening_marks`）。要る記号も今のまま（動きの記号があれば stat_move を 1 つ以上、
    無ければ stat_name）。
  - scene：`_opening_marks` と同じものを使ってよいが、要る記号は無し（人物の呼び名は s_checks が見る）。
  - question：`_opening_marks` に、回の問い（`_main_target(plan)`）の `question`（と、その的に後半の問いが
    あれば `question2`）を足す。要る記号は `question`（後半があれば `question2` も。対処法の章と同じ決め方）。
    `answer`・`proposal` は使えない（足さない）。
- 画面：`s_layers.screen_items` で `question` の記号を画面の項目にするのは今は recap だけ。はじめの章の
  `question`・`question2` も、recap と同じ形で項目にする。
- テスト：
  - question の企画：はじめの章に `{{question:…}}` が使え、無ければ要る記号の不足になる。`{{answer:…}}` は
    使えない記号になる。
  - scene の企画：はじめの章に統計の記号が無くても、要る記号の不足にならない。
  - numbers・layout の無い企画：今のテストがそのまま通る（今の挙動が変わらない）。
  - question の企画の画面の層に、はじめの章の問いの項目が出る。

## 作業4：検査（s_checks）

**ファイル**：`src/koten/script/s_checks.py`・tests（今の s_checks のテストのファイルに足す）

- 例え話の人物を出す章 `intro_role`：layout の opening が "scene" なら "opening"、それ以外は "stats_now"。
  - `_parable_issues(s, role)` を、`role != intro_role` のときに止めるように変える（文の「いまの数字の章で
    一度だけ」は「人物を初めて出す章（{章の名前}）で一度だけ」に。章の名前は s_writer の `S_ROLE_NAMES`
    と同じ言い方で、はじめの章なら「はじめの章」）。
  - `_persona_intro_issues`：今は stats_now だけ。intro_role の章で呼ぶ。scene のときは、いまの数字の章でも
    人物の呼び名が要る（「人物に戻る」）。言葉は「いまの数字の章で、{呼び名}の一日に戻っていない」のように
    今の文にならう。
- あいまいな言い方：`_vague_issues(s) -> list[str]`（`s.ai`＝記号を除いた語りを `vague_phrases` で見る）を、
  `s_chapter_issues` の文ごとの検査（`_inference_issues` などを呼ぶ所）に足す。言葉：
  `f"{CHECK}{_q(s.raw)}に、指すものがあいまいな言い方（{'・'.join(found)}）がある。調査や研究は記号で名前を出し、"
  "ほかのものも何を指すかを名前で書く"`（`CHECK`・`_q` は今のもの）。
  - 章の見出し・回の題・コメントへの問いかけ（`headline_issues`）にも同じ検査を足す（画面の文字になる）。
- テスト：
  - scene：はじめの章の「たとえば、森さんという物流会社の事務員がいるとしよう。」は通り、いまの数字の章の
    同じ文は止まる。はじめの章に呼び名が無いと止まる。いまの数字の章に呼び名が無いと止まる。
  - numbers・question・layout の無い企画：今のとおり（はじめの章の断りは止まり、いまの数字の章で通る）。
  - 「ある研究によると、眠りは大事だ。」「元の資料を見てほしい。」が止まり、言葉に「あいまい」が入る。
    「悩みがある人たちは多い。」「これは私の考えだが、早めに帰るのがいいのではないだろうか。」
    「今回は、ある物流会社の事務員の一日を思い浮かべながら考える。」は止まらない。
  - 見出し「ある調査の話」が止まる。

## 作業5：書き手（s_writer・script_v13）

**ファイル**：`src/koten/script/s_writer.py`・作る `prompts/script_v13.md`・`config/settings.toml`・
`src/koten/script/writer.py`・tests（今の s_writer のテストのファイルに足す）

- `S_ROLE_GUIDE["opening"]` は「数字から」の文として残し、文の中の「次の昔と比べる数字の章で読む」を
  「このあとの数字の章で読む」に、「人物の紹介は、いまの数字の章でする」「例え話の断りは、いまの数字の章で
  一度だけ」はそのまま（数字からの回では正しい）。
- 足す手本（`S_OPENING_GUIDES = {"numbers": S_ROLE_GUIDE["opening"], "scene": …, "question": …}`）：
  - scene：
    「つかみ（最初の三十秒ほど）。見た人が「自分のことだ」と思うようにする。例え話の人物を、例え話だと
    分かる言い方で出す（手本：「たとえば、{persona_name}という{persona_job}がいるとしよう。」）。続けて、
    この回の悩みが表れる一場面を、目に浮かぶように二つか三つの文で描く（場面は材料の暮らしの場面から選ぶ）。
    段落を変えて、「この人だけだろうか。」のような問いかけを自分の言葉で一つ言い、数字はこのあと見ると一言で
    言う（手本：「数字で見てみる。」）。この章では数と年を読まない。統計の名前の記号は使ってよいが、無くて
    よい。例え話の断り（「たとえば〜がいるとしよう」）は、この章で一度だけ言う（ほかの章では言わない）。
    問い・答えの記号は使わない。物語や小説の予告はしない。挨拶・チャンネルの紹介・登録のお願いは入れない。
    例えの中に、年数・件数・時刻・人数のような数を書かない。」
  - question：
    「つかみ（最初の三十秒ほど）。この回の問いを、問いの記号で言う（手本：「{{question:鍵}}」。後半の問いが
    あれば続けて「{{question2:鍵}}」）。問いの記号の文の言い回しは変えず、前後に自分の言葉で一文ずつ足して
    よい（手本：「今回は、この問いから始めたい。」）。答えはまだ言わない（答えの記号は使えない。自分の言葉でも
    答えを先に言わない）。段落を変えて、「数字と、昔の人の言葉と、一つの物語で考えていく。」のように、
    この回で何を手がかりに考えるかを一言で言う。この章では数と年を読まない。最後に「今回は、ある
    {persona_job}の一日を思い浮かべながら考える。」のように、例え話の人物の一日を通して考えると言う（人物の
    紹介は、いまの数字の章でする。この章では「例え話」「実在しない」と書かない）。挨拶・チャンネルの紹介・
    登録のお願いは入れない。」
- 数字の章の手本（順が now_first のときだけ、`_guide` が今の手本の代わりに使う）：
  - stats_now（now_first）：今の stats_now の手本から「昔と比べた統計は、名前の記号 {{stat_name:…}} でだけ
    触れてよい（数・年は読まない）。」を外し、最後に「章の終わりに、昔はどうだったかを次に見ると一言で言う
    （手本：「では、昔はどうだったか。」）」を足す。
  - stats_past（now_first）：今の stats_past の手本から「例え話の人物はまだ出さない。」を外し、「章の初めの
    一文は、今の数字から昔へ移る言い方にする（手本：「では、昔と比べるとどうか。」）。例え話の人物の場面は
    この章では描かない（呼び名を一度出すのはよい）。」を足す。
- scene の回の stats_now：人物の紹介の手本（「ここで、ある一日を思い浮かべてみてほしい。たとえば、〜が
  いるとしよう。」とその後の場面）の代わりに、「数を読み終えたら段落を変え、はじめの章の{persona_name}の
  場面に戻る（手本：「{persona_name}の一日も、この数字の中にある。」）。紹介し直さない（「たとえば〜がいると
  しよう」と書かない）。はじめの章の場面と食い違わせず、その日の続きの場面を一つ足してよい。」とする
  （FIRST_SCENES と「場面は、この回の悩みに沿い…」以降は残す）。
- `_guide(chapter, data)` が layout（`normalize_layout(data.plan.get("layout"))`）で上を選ぶ。`with_persona` は
  今のまま通す。
- `prompts/script_v13.md`：script_v12.md を写し、次だけを変える。
  - 「## 例え話の人物」の 2 つ目の項目を「例え話の断り（「例え話」「実在しない」「がいるとしよう」）は、人物を
    初めて出す章で一度だけ言う。どの章かは、章ごとの書き方に書いてある（多くの回は、いまの数字の章。入り方が
    「人の一場面から」の回は、はじめの章）。ほかの章では書かない。」にする。
  - 新しい節「## 指すものをはっきり書く」：「説明欄と動画では、指すものがあいまいな言い方を使わない。「元の
    資料」「上の資料」「ある調査」「ある研究」「ある時期」「ある人たち」「一部の人」「専門家」「〜という説も
    ある」のように、何を指すか分からない書き方をしない。調査や研究は記号で名前を出し、時期は記号の年で言う。
    プログラムの検査が止める。押しつけない言い方（「これは私の考えだが」「〜のではないだろうか」）は、この
    決まりに当たらない。」
  - user の材料に「この回の入り方：{layout}」の行（`この回の例え話の人物：{persona}` の下）。{layout} は
    `layout_line(...)`。`s_writer` で fill する。
  - ほかの文は変えない。
- settings.toml・writer.py：`s_prompt = "script_v13"`（注に「script_v13（2026-12-20 オーナー：入り方・数字の
  章の順を回す。指すものをはっきり書く）」を今の注にならって 1 行）。
- テスト：
  - 3 つの入り方と 2 つの順で `_guide` の文が変わる（scene のはじめの章に「がいるとしよう」、question に
    「{{question:」、now_first の stats_past に「では、昔と比べるとどうか。」）。layout の無い企画は今の文。
  - script_v13 を fill したあと、`{persona_name}` `{layout}` のような差し込み忘れの `{名前}` が残らない
    （今の script_v12 のテストにならう）。
  - 手本の文（S_ROLE_GUIDE・S_OPENING_GUIDES・now_first の手本）に `vague_phrases` が当たらない。

## 作業6：判定役（judge_v10）と前の企画への書き足し（s_run）

**ファイル**：作る `prompts/judge_v10.md`・`src/koten/script/s_judge.py`・`config/settings.toml`・
`src/koten/script/writer.py`・`src/koten/script/s_run.py`・tests

- `prompts/judge_v10.md`：judge_v9.md を写して、次だけを変える。
  - 問題でない例の、つかみの章の予告の項目の隣に「入り方が「人の一場面から」の回は、はじめの章で例え話の
    断りとともに人物を出す。いまの数字の章では、その人に戻るだけで、紹介し直さない（断りが無くても
    parable_unmarked ではない）。」
  - 新しい問題 `vague_reference`：「指すものがあいまいな言い方。何の調査・研究・資料・時期・人たちかを名前で
    言わず、「元の資料」「ある調査」「いろいろな調査で」「昔からよく言われるように」のように書く。押しつけない
    言い方（「〜のではないだろうか」）と、例え話の入り（「たとえば〜がいるとしよう」）は問題でない。」
  - 新しい問題 `early_answer`：「はじめの章で、この回の問いの答え（答えの記号の中身や提案）を先に言っている。」
- `s_judge.py` の問題の言葉の表（`PROBLEMS` など、今の `scene_mismatch` の隣）に 2 つを足す：
  `vague_reference`：「指すものがあいまいな言い方がある（何を指すかを名前で書く）」、`early_answer`：
  「はじめの章で答えを先に言っている」。
- settings.toml・writer.py：`s_judge_prompt = "judge_v10"`（注を 1 行）。
- s_run：人物を書き足す所（`recent_personas` を使う所）の隣で、企画に `layout` が無ければ
  `choose_opening(recent_layouts, question=…)` で選び、plan_json に書き足して保存する（章は並べ替えない）。
  `recent_layouts` は `recent_personas` と同じ SQL で layout を返す関数 `recent_layouts(conn, episode_id)` を
  足す。ログに `{layout_line(...)}（入り方を選んで企画に書き足した）`（見直しで直した）。
- テスト：
  - judge_v10 が読め、`vague_reference`・`early_answer` の言葉が出る（今の s_judge のテストにならう）。
  - 設定の既定が script_v13・judge_v10。
  - layout の無い前の企画で `run_s_script` を動かすと、plan_json に layout（order は past_first）が入り、
    章の ID の並びが変わらない（Review Focus 5）。

## 作業7：説明書

**ファイル**：`docs/script_s.md`・`docs/decisions.md`・`CLAUDE.md`・
`docs/superpowers/specs/2026-12-20-opening-order-variety.md`

- script_s.md：入り方 3 つ・順 2 つ・回し方・どの章で人物を出すか・はじめの章の記号・あいまいな言い方の検査
  （src/koten/vague.py）を、今の書き方にならって 1 節。
- decisions.md：2026-12-20 の節の「オーナーの返事（2026-12-20 のあと…）」の下に「作ったこと」の 1 項目
  （script_v13・judge_v10、layout の鍵、前の企画は順を変えず入り方だけ書き足す）。
- CLAUDE.md：「よく使うコマンド」の koten plan の行の「例え話の人物（…）」の後ろに「・入り方と数字の章の順
  （直前の回と違うもの。2026-12-20 オーナー）」を足す（ほかの行は変えない）。
- spec：頭の「オーナーに聞く前」を「2026-12-20 オーナー「はい」。作った（計画
  docs/superpowers/plans/2026-12-20-opening-order-variety.md）」に変える。

## 渡すもの

報告のファイルは作らない。最後の返事に次を書く：作ったコミットの一覧（ハッシュと題）、全部のテストの数と
ruff の結果、計画と違えた所とその理由、迷った所、vague.py に足したほうがよいと思った言い方（足してはいない）。
