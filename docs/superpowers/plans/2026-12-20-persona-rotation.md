# 例え話の人物を回ごとに変える（質問3「はい」2026-12-20）

> 作る人へ：この計画は 1 人で上から順に作る（サブエージェントを作らない）。終わったら全部のテストと ruff を通し、
> 下の「渡すもの」を書く。

**目的**：形式 S の回の例え話の人物（今は台本の手本どおり、毎回「Aさんという会社員」）を、呼び名・年代・仕事・
暮らしの場面ごと回ごとに変える。YouTube の収益化の決まりの「同じ人物が同じ状況に置かれ、同じ結末になる」に
近づかないため（docs/research/2026-12-20-youtube-ai-policy-check.md ①）。

**作り**：人物の台帳 config/personas.yaml をプログラムが読み、企画（koten plan、形式 S）で最近の回と違う人を
1 人選んで plan_json の `persona` に写す。人物の無い前の企画は、koten script が書く前に選んで plan_json に
書き足す（今の試しの回 E20261215-02 を `koten script --episode latest --force` で作り直せるように）。書き手
（script_v12）と s_writer の手本は「Aさん」「会社員」を差し込みの `{persona_name}`・`{persona_job}` に置き換え、
章ごとの材料に人物の欄を足す。プログラムの検査が別の呼び名を止め、判定役（judge_v9）が人物と食い違う文を止める。

**守ること**（CLAUDE.md の決まりから）
- 出した版のプロンプト（script_v11.md・judge_v8.md）は書き換えない。新しく script_v12.md・judge_v9.md を作り、
  config/settings.toml の `s_prompt`・`s_judge_prompt` を替える（注の書き方は今の行にならう）。
- 例えの中に統計と紛れる数を書かない（今の検査のまま）。年代は台帳にだけ持ち、語りでは数で言わない
  （「二十代」とも言わない。暮らしの様子で分かるようにする）。年代別の統計と紛れるため。
- 人物は実在しない人。呼び名は「名字＋さん」。医療・お金・法律の助言をする仕事（医師・看護師・弁護士・
  税理士・銀行の窓口など）と公務員は使わない（今の統計の多くは民間の働く人を調べたもの）。
- 台帳の文に数字（0〜9・０〜９）を書かない（書き手が写すため）。

---

## 作業1：人物の台帳と選び方 `src/koten/plan/persona.py`

**ファイル**：作る `config/personas.yaml`・`src/koten/plan/persona.py`・`tests/test_persona.py`

台帳の形（12 人。下の並びのまま。年代と仕事が隣と続かないように並べてある）：

```yaml
# 例え話の人物の台帳（2026-12-20 オーナー：呼び名・年代・仕事・暮らしの場面を回ごとに変える）。
# 実在しない人。語りでは「たとえば、{name}という{job}がいるとしよう」の形で出す。
# age は選び方のためだけ（語りで言わない）。stage は年代を暮らしで伝える言い方、scenes は暮らしの場面。
personas:
  - id: P01
    name: 森さん
    job: 物流会社の事務員
    age: 二十代
    stage: 働きはじめて間もなく、一人で暮らしている
    scenes: [自転車で通う朝の道, 夜のコンビニ, 休みの日のコインランドリー]
  - id: P02
    name: 川村さん
    job: スーパーの店長
    age: 四十代
    stage: 子どもが中学生で、朝は家族の弁当を詰めてから出る
    scenes: [開店前の売り場, 車で帰る夜の道, 子どもの部活の送り迎え]
  - id: P03
    name: 野口さん
    job: 保育士
    age: 三十代
    stage: 仕事に慣れて、新しく入った人に教える立場になった
    scenes: [子どもたちが帰ったあとの部屋, 帰りのバス, 台所で明日の支度をする夜]
  - id: P04
    name: 石井さん
    job: 印刷会社の営業
    age: 五十代
    stage: 長く勤めて、親の家にも時々様子を見に寄る
    scenes: [得意先へ向かう電車, 親の家の居間, 休みの日の庭の手入れ]
  - id: P05
    name: 中川さん
    job: ソフトウェア会社のエンジニア
    age: 二十代
    stage: 働きはじめてまだ間もないが、一つの仕事を任された
    scenes: [家で仕事をする日の机, 昼の公園のベンチ, 夜のジム]
  - id: P06
    name: 松田さん
    job: 介護施設の職員
    age: 四十代
    stage: 交代で働き、夜の勤めのある週もある
    scenes: [夜明けの帰り道, 昼に眠る前の台所, 休みの日の商店街]
  - id: P07
    name: 青木さん
    job: 設計事務所の図面係
    age: 三十代
    stage: 小さい子を保育園に預けて働いている
    scenes: [保育園のお迎えに急ぐ夕方, 寝かしつけのあとの居間, 朝の満員電車]
  - id: P08
    name: 坂本さん
    job: 食品工場の班長
    age: 五十代
    stage: 現場が長く、班の若い人の相談にも乗る
    scenes: [交代の前の休憩室, 車で通う朝, 休みの日の釣り]
  - id: P09
    name: 西村さん
    job: ホテルのフロント係
    age: 二十代
    stage: 働きはじめて間もなく、休みが平日になることが多い
    scenes: [遅番のあとの最終電車, 平日の昼の部屋, 実家への電話]
  - id: P10
    name: 原田さん
    job: 住宅メーカーの営業
    age: 三十代
    stage: 家を建てたばかりで、週末も客との約束が入りやすい
    scenes: [展示場の事務室, 車の中で取る昼ごはん, 日曜の夜の居間]
  - id: P11
    name: 今井さん
    job: 大学の事務職員
    age: 四十代
    stage: 部署が変わったばかりで、新しい仕事を覚えている
    scenes: [窓口が閉まったあとの事務室, 帰りの駅のホーム, 休みの日の図書館]
  - id: P12
    name: 小林さん
    job: 物流倉庫の主任
    age: 五十代
    stage: 子どもが家を出て、夫婦二人で暮らしている
    scenes: [朝礼の前の倉庫, 夕食のあとの散歩, 休みの日のホームセンター]
```

（P11 は私立の大学の職員のつもり。台帳の検査（下）は「数年」「何年」も止める。）

`persona.py` に作るもの：

- `class PersonaError(ValueError)`
- `load_personas(config_dir: Path) -> list[dict[str, Any]]`：`personas.yaml` を読み、次を確かめて、だめなら
  PersonaError（ファイルの名前と何がだめかの 1 行）：
  - 項目 id・name・job・age・stage・scenes がそろう。scenes は 2〜4 個の文字列
  - id と name がそれぞれ重ならない。name は「さん」で終わる
  - どの値にも数字（0〜9・０〜９）と「数年」「何年」「何人」が無い
  - job に、医療・お金・法律の助言をする仕事の言葉（医師・看護師・薬剤師・弁護士・司法書士・税理士・
    銀行・証券・保険・公務員・役所・市役所）が無い
- `choose_persona(personas, recent: list[dict | None]) -> dict`：recent は最近の形式 S の企画の
  `persona`（新しい順。無い企画は None）。選び方：
  1. 直近 `RECENT_BLOCK = 5` 回で使った id は外す（全部外れたら、直前の 1 人だけ外す）
  2. 残りを次の順で並べ、先頭を返す：直前の人と年代が同じでないもの → 直前の人と job が同じでないもの →
     使ったことが無いもの（台帳の順）→ 使ったのが古いもの
  3. 返すのは台帳の行の写し（dict。plan_json にそのまま入れる）
- `persona_line(p) -> str`：dry-run・材料・判定役に出す 1 行。
  `"{name}（{job}。{stage}。暮らしの場面：{scenes を「・」でつなぐ}）"`。年代は出さない。

テスト（tests/test_persona.py）：
- 台帳そのものが load_personas を通る（12 人）
- 数字・「数年」・重なる id/name・「さん」で終わらない name・医療の仕事・scenes が 1 個、がそれぞれ PersonaError
- choose_persona：recent が空なら P01。直近 5 回の id を外す。直前と同じ年代・同じ job を後ろに回す。
  全部使った 12 回のあとでも 1 人を返し、直前の人を返さない。recent に None が混じっても動く
- persona_line に年代（「二十代」）が出ない

## 作業2：企画に人物を入れる（koten plan・koten script）

**ファイル**：`src/koten/plan/planner.py`（`_plan_s`・dry-run の行）、`src/koten/script/s_run.py`、テスト

- `_plan_s` の終わりで `plan["persona"] = choose_persona(load_personas(self.config_dir),
  [p.get("persona") for p in self._recent_plans() if p.get("format") == "S"])` を入れる。企画の版は上げない
  （任意の鍵として足す。台本は無ければ下のとおり補う）。
- dry-run（とふつうの plan の表示）に 1 行足す：`例え話の人物：{persona_line}`。今の dry-run の行の並びと
  書き方にならう。
- `run_s_script` で、AI を呼ぶ前（企画を読んだすぐあと、状態を確かめたあと）に、plan に `persona` が無ければ
  同じ選び方で選び、`UPDATE episodes SET plan_json = ?` で書き足してから進む（--force で作り直しても同じ人に
  なる）。選んだらログに `例え話の人物：…` を 1 行出す。
- テスト：形式 S の企画に persona が入る・前の回と違う人になる（2 回続けて作る）。persona の無い企画で
  koten script（AI はテストの偽物）を動かすと plan_json に persona が書き足され、もう一度動かしても同じ人。
  既存のテストの作り方（tests/test_plan_s*.py・tests/test_s_run.py など）にならう。

## 作業3：書き手（script_v12 と s_writer の手本）

**ファイル**：作る `prompts/script_v12.md`、変える `src/koten/script/s_writer.py`・`config/settings.toml`・
`tests/test_s_writer.py`

- `script_v12.md` は script_v11.md の写しから始め、頭の注に「v12：例え話の人物は回ごとに台帳から選んだ人
  （呼び名・仕事・暮らし）。手本の呼び名と仕事は差し込み（2026-12-20 オーナー）」を足す。本文の「Aさん」は
  すべて `{persona_name}`、「会社員」は手本の文の中のものだけ `{persona_job}` にする（「ほとんどの会社員は」
  のような量の言い方の例は会社員のまま）。
- 「## 例え話の人物」の節に足す：
  - この回の人物は、材料の「この回の例え話の人物」の人である。呼び名・仕事・暮らしの様子を変えない。家族や
    持ち物など、書いていないことは場面に合う範囲で足してよいが、仕事と暮らしの様子に食い違うことを足さない。
  - 年代は語りで言わない（「二十代」「三十代」とも書かない）。年代は暮らしの様子で分かるようにする。
  - 場面は、材料の暮らしの場面の中から、この回の悩みに合うものを選ぶ（全部使わなくてよい）。仕事の場面は
    その人の仕事に合わせる。
  - ほかの呼び名（「Aさん」など）を使わない。
- user のひな形に `{persona}` の欄を足す（「この回の例え話の人物：{persona}」。どの章にも出す）。
- `SWriter`：system を章ごとに `fill(self.system, persona_name=…, persona_job=…)` してから渡す。
  `user_prompt` に `persona=persona_line(data.plan["persona"])` を足す。plan に persona が無いときは
  ValueError（koten script が先に補うので、ここに来ない）。
- `s_writer.py` の手本（`_COPING`・`_STORY_TAIL`・`S_ROLE_GUIDE`）の「Aさん」を `{persona_name}`、
  「ある会社員の一日」「Aさんという会社員」の会社員を `{persona_job}` にし、`_guide` が返す前に同じ
  `fill` で差し込む（`{{記号:鍵}}` は `\{(\w+)\}` に当たらないので残る）。
- `config/settings.toml`：`s_prompt = "script_v12"`。注の頭に「v12：例え話の人物は回ごとに台帳から（呼び名・
  仕事・暮らし）。」を足し、今の注は残す。
- テスト：tests/test_s_writer.py の手本の検査は、差し込みの後の文（台帳の P03 などで fill した文）で通す
  ように直す（今の「手本の文をその章のプログラムの検査に通す」「一覧を検査の言葉と比べる」は残す）。
  `SYSTEM = load_prompt(PROMPTS, "script_v12")[0]` にする。ほかに：user の文に「この回の例え話の人物：」と
  人物の行が入る。system と手本に「Aさん」「{persona_」が残らない（差し込み後）。年代が user の文に出ない。

## 作業4：検査と判定役

**ファイル**：`src/koten/script/s_checks.py`、作る `prompts/judge_v9.md`、変える `src/koten/script/s_judge.py`・
`config/settings.toml`・テスト（tests/test_s_checks.py・tests/test_s_judge.py）

- s_checks に検査「例え話の人物」を足す（今の検査の書き方・止める文の頭「検査：例え話の人物：…」にならう。
  記号の外の文だけを見る）：
  - いまの数字の章（stats_now）に、この回の人物の呼び名が無ければ止める（「いまの数字の章で、例え話の人物
    を『{name}』の呼び名で出す」）
  - どの章でも、ほかの呼び名を止める：ローマ字一文字＋さん（`[A-Za-zＡ-Ｚａ-ｚ]さん`）と、台帳のほかの人の
    呼び名。止める文に、この回の呼び名を書く
  - どの章でも、この回の人物の年代（台帳の age）を書いたら止める
  - 検査に要る人物は、今の検査がデータを受け取る形にならって渡す（plan の persona と台帳の呼び名の一覧）
- docs/script_s.md の検査の表に「例え話の人物」の行を足す（今の行の書き方にならう）。
- judge_v9.md は judge_v8.md の写しから始め、頭の注に v9 を足す：
  - user のひな形に「この回の例え話の人物：{persona}」を足す
  - scene_mismatch に足す：この回の例え話の人物の仕事・暮らしの様子と食い違うことを言う（例：人物が保育士
    なのに、会社の会議の場面を、その人の仕事として描く）。
  - 問題としないものに足す：人物の台帳に無い家族・持ち物・場面を、仕事と暮らしの様子に食い違わない範囲で
    描く文。
  - 本文の手本の「Aさん」は「森さん」のような台帳の呼び名でなく、`{persona_name}` にして s_judge が差し込む
    （system も fill する）
- s_judge：`persona=persona_line(...)` と system の fill を足す。
- `config/settings.toml`：`s_judge_prompt = "judge_v9"`（注の頭に v9 を足す）。
- テスト：上の 3 つの止め方と、止めない場合（この回の呼び名だけ・上司や同僚のような名前の無い人）。判定役の
  user の文に人物の行が入る。

## 作業5：説明書

- docs/script_s.md：例え話の人物の節（今の「例え話」の説明のあたり）に、台帳・選び方・差し込み・検査を短く
  足す。
- CLAUDE.md の「よく使うコマンド」の `koten plan` の行に「例え話の人物は config/personas.yaml から、最近の回と
  違う人を選ぶ」を短く足す。
- docs/decisions.md の「## 2026-12-20 サムネイルの調べと…」の質問3 の行の下に、作ったこと（台帳・選び方・
  v12・v9・検査）を 1〜2 行で足す。

## 渡すもの

- コミットは作業ごとに、変えたファイルを名前で `git add` して作る（`git add -A`・`-f` を使わない。
  `.superpowers/` を入れない）。メッセージは日本語で、最後に
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01JrevJT1Wk5mWTdYxx8aqmH
  ```
  push はしない（頼んだ側がする）。
- 終わったら `uv run pytest -q` と `uv run ruff check .` と `uv run ruff format --check src tests`（変えた
  ファイル）を通す。
- 報告：コミットの一覧、テストの数、決めたこと（計画に無かった所をどう決めたか）、気になること。
