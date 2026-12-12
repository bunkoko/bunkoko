# 物語の章の材料（あらすじ・人物の状況）

段3-4 で作った。コード：src/koten/story/ の ledger.py・material.py・checks.py・flow.py・draft.py・thesis.py。AI の指示文は prompts/story_draft_v2.md（v1 に、作中の「私」を書かない・誰がしたことか分かるように書く・自死・心中・自傷の場面は safety に理由を書く、を足した。2026-12-12）・story_notes_v1.md・story_judge_v1.md。計画：docs/superpowers/plans/2026-12-10-stage3-story-materials.md。決めた理由は docs/decisions.md の「2026-12-10 段3-4 で決めたこと」。もとの設計は設計書（docs/superpowers/specs/2026-11-26-stats-first-episodes-design.md）の §7。

形式 S の物語の章（なぜ読むかの文 → あらすじ → 人物の状況 → 物語の一節）で語る「あらすじ」と「人物の状況」は、AI が自由に書かない。AI が本文から下書きし、別の AI が 1 文ずつ本文と照らし、コードが合否を決めた文を台帳に入れる。台本は台帳の文を記号で差し込む。

## 1. 台帳の列と状態

2 つの台帳（Git の CSV。LF 改行）。

- config/synopses.csv：作品ごとに 1 行。ID は `SY-` と work_id（`:` は `-`）。
- config/scenes.csv：物語の一節ごとに 1 行。ID は `SC-` と候補の ID（`:`・`#`・`/` は `-`）。

| 列 | 中身 |
|---|---|
| text_ja | 文（である調）。あらすじは 2〜4 文・200 字まで。作品の紹介（about）は 2〜4 文・150 字まで。人物の状況は 1〜2 文・120 字まで |
| kind | あらすじの台帳だけ。synopsis（小説）か about（随筆・日記・詩・哲学・論語や自省録などの古典）。NDC の 9x3（913 を含む）が小説。古典は about |
| support | 文ごとの、根拠にした本文のチャンクの番号 |
| evidence | 文ごとの、本文から写した抜き出し（スマホのカードに出す）。判定役が返し、本文に無ければその文は根拠なし |
| source_sha（あらすじ）・span_sha（人物の状況） | 材料にした本文の指紋。本文が変わると下書きし直す |
| windows | あらすじの本文の区切りの数 |
| span | 人物の状況の、本文の位置 |
| drafter・judge | 下書きと判定に使ったモデル |
| status | draft・ai_checked・verified |
| issues | コードの確かめと判定役の問題（「；」でつなぐ） |
| checked_by・checked_at・checked_sha | 確かめた人・日・そのときの文の指紋 |
| note | 「違う」のひとこと（頭は「オーナー：」か「Claude（オーナーが任せた）：」） |

3 つの状態：

| status | 意味 | 台本で使えるか | 承認 |
|---|---|---|---|
| draft | コードの確かめか判定役を通っていない・「違う」と押された・安全の問題（「安全：」）がある | 使えない（台本は AI を呼ぶ前に止まる） | ― |
| ai_checked | コードの確かめと判定役を通った | 使える | 止まる（人がスマホで確かめるまで） |
| verified | オーナーか、オーナーが任せた Claude（印は「Claude（オーナーが任せた）」）が押した。checked_sha が今の文の指紋と合う | 使える | 通る |

- verified でも、checked_by が上の 2 つでない・文が変わって checked_sha が合わない行は、ai_checked として扱う（確かめ直し）。
- 古典の一節の人物の状況だけ、本文から分からなければ空の文を ai_checked で残す（企画は記号を渡さず、カードも承認の止めも無い）。
- 台帳の読み込みは全部か何もしないか。1 行でも決まりに合わなければ、全部を止める（short_lines.csv と同じ）。

`uv run koten story build`：台帳から SSD の表（synopses・scenes）を作り直す（HDD は読まない）。`uv run koten story list`：ID・kind・状態・文の頭 40 字・問題を見る。スマホで確かめていない行には「スマホで確かめる」、確かめたあとで文が変わった行には「確かめ直し」と出る。

## 2. 材料と区切り

材料は HDD の本文（texts.parquet・chunks.parquet）から組む。HDD は材料を組むときだけ読む（検索・API の処理中は読まない）。本文は［c番号］の印でチャンクごとに区切り、下書き役と判定役の両方に同じ材料を見せる。

- あらすじ：作品の本文を 30,000 字までの区切りに分ける。作品の終わりのチャンク（結末）は入れない。区切りが 2 つ以上の長い作品は、区切りごとに根拠つきの覚え書きを作り、下書きには本文の代わりに覚え書きを渡す。
- 人物の状況：引いた一節の前 6,000 字と後 300 字（場面を確かめるためだけ）。
- 古典（論語・自省録など）：その一節の本文、確かめ済みの訳・解釈（SSD の renderings）、同じ作品の前の 3 節。古い英訳は番号を付けない別の欄に入れ、根拠・抜き出しにしない。
- 今の辞書・訳・注釈書（S4）の本文、ウィキペディアの文は材料に入れない（R2・R8）。

## 3. 下書きと判定の流れ

`uv run koten story draft --episode latest [--redo] [--id SY-… --id SC-…] [--force]`。Mac だけ（HDD の本文を読む）。形式 S の回だけ。

1. 企画の物語の章の作品と一節について、行が無い・draft・材料の指紋が変わったものを作る。確かめ済み（verified）で指紋が同じ行は、ほかの回でも使うので作り直さない。「安全：」の問題のある行は、`--redo` のときだけ作り直す（draft でも、指紋が変わっても作らない）。`--redo` は確かめ済みの行も作り直す。`--id` はその行だけ。`--force` は script_done などの回にも企画を付け直す。
2. Opus が下書きする（文と、文ごとの根拠のチャンクの番号と、安全の答え）。
3. コードの確かめ（下の 4）。当たれば、問題を渡して書き直させる。
4. 通ったら、Sonnet の判定役が、文が根拠にした区切りの本文をまるごと見て 1 文ずつ「合っている・分かれる・根拠なし」を返し、本文からそのまま写した抜き出しを付ける。
5. 合否はコードが決める。問題があれば書き直しに渡す。書き直しは 2 回まで（settings の `story_ledger.retries`）。通らなければ draft のまま台帳に残る。
6. 台帳は 1 行作るたびに書く（あとの行の失敗で、使った利用枠を捨てない）。

- 下書きと判定役が同じモデルなら止まる（D-023）。モデルは settings の `llm.story_draft`・`llm.story_judge`。
- 「違う」を押された行のひとこと（note）は、次の下書きに渡る。オーナーのひとことは「オーナーのひとこと：…」、任せた確かめのひとことは「確かめ役のひとこと：…」。
- 書き終えると、回が planned か error（`--force` なら script_done なども）のとき、企画の物語の章を台帳の今の状態に付け直す。そうでない回は「台本と合わせるには `story draft --episode … --force` のあと `script --episode … --force`」と出る。

## 4. コードの確かめの一覧

story/checks.py。どれかに当たれば判定役の前に書き直させる。

- 空・長さ（字数の上）・文の数
- です・ますで終わる文（である調で書く）
- 「」『』を使う（台本は記号の文をそのまま読む）
- 記号や注（`{{`・`}}`・※・（注・AI）
- 本文に無い数字
- 今の本（S4）の書名
- 本文に無い人名（人名の表の名前）。作品の本文に出てくる実在の人の名前は書いてよい（2026-12-10 オーナー「はい」）。作者の名前でも、本文に無ければ止まる。作者や実在の人の話は、確かめた事実の記号で話す（R6）
- 作中の一人称の「私」（私・わたし・わたくしのあとに は・が・を・に・の・も・と・へ・や・で・だ・か・から・より・まで・自身・たち・ども・、 が続く形。「私立」「私的」「私語」「公私」は当たらない。動画の語り手の「私」と紛れるため、「語り手の男」のように呼ばせる。2026-12-12）
- 死因・亡くなり方の言葉と、除外カテゴリの言葉（頭は「安全：」）
- 本文の言い回しに近すぎる：渡した本文のどこかと 12 字以上同じ並びが続く。または、文の 4 字の並びの 35% 以上が、その文が根拠にしたチャンクの本文にある（文ごとに比べる。長い作品の本文のまるごとと比べると、自分の言葉でまとめた文でも並びの多くがどこかにあるため）
- 根拠：文ごとにチャンクの番号がある・渡した本文の番号である（作品の終わりは渡していない）・1 つの文の根拠が 2 つの区切りにまたがらない

## 5. 止まるとき

- 「安全：」の問題が出た行は、書き直さず・判定役を呼ばず、draft で終える。その作品は台本に使わない。`story draft` が「安全：○○は使えない。`uv run koten plan --worry … --force` で作り直す（この作品は外れる）」と出す。
- 「安全：」の問題がすでにある行（AI の下書きの答えでも、人や確かめ役が本文で確かめて台帳に書いたものでも）は、次の `story draft` でも作り直さず、「下書きのまま」と上の「安全：○○は使えない」を出す。`--redo` で作り直しても、前の行の「安全：」の問題はみな残し、行は draft のまま（「前の安全の理由を残した」と出る）。安全の理由を外すのは、人が台帳（config/synopses.csv・config/scenes.csv）の issues から消したときだけ。
- 企画は、あらすじに「安全：」のある作品をまるごと外し、人物の状況に「安全：」のある一節は、同じチャンクの一節（候補の ID の「/q番号」の前が同じもの）をみな外す。
- 新しく作った形式 S の企画で、あらすじ・人物の状況の行が無いか使えないとき、`uv run koten script --episode latest` は AI を呼ぶ前に「物語の材料が使えない：…」で止まる。先に `story draft` する。古い企画（物語の ID が空）は今までどおり。
- `story draft` が HDD の無い所で動くと「HDD が要る（Mac で動かす）」で止まる。
- 材料が作れないとき（本文が HDD に無いなど）は、その行を「失敗：」と出して先へ進み、最後に終了コード 1 で終わる。
- 台帳を読めないとき（列・ID・状態・文の数と根拠の長さが合わないなど）は、全部を止める。

## 6. スマホのカードと承認

`uv run koten sources todo --episode latest` が、回で使った行のうちまだ確かめていない行を docs/checks/（回の ID）.json に書く。統計・系列・研究に加えて次の 5 つのカード（詳しくは docs/sources_check.md）。

- あらすじ・人物の状況：文ごとに根拠の抜き出しを出す。「合っている」か「違う」とひとこと。「違う」は draft に戻し、ひとことを note に残す。
- 背景の事実・的・この回の筋：それぞれのカード（事実は資料へのリンクとどこに書いてあるか。的は問い・答え・提案。この回の筋は問い・答え・提案・この場面が見せること）。

確かめは、オーナーがスマホで押すか、オーナーが任せた独立した Opus が `sources merge --todo … --from … --delegated` で入れる（印は「Claude（オーナーが任せた）」）。統計・系列・CC BY か CC0 の研究も任せてよい（2026-12-11 オーナー）。民間の調査・有料の論文・CC BY でない研究・短い言い方・先人は、任せない。増え方のある統計・系列は、Opus が年の数と増え方の根拠を確かめて増え方の印を押したときだけ増え方が入る（2026-12-12 オーナー）。オーナーの印の行（「違う」のひとことも）は書き換えない。

任せた確かめは、`uv run koten sources page --todo docs/checks/E….json --items カードの一覧の JSON` でページと同じカードの一覧を書き、カードの `k` を鍵にして `{k: {"v": "ok" か "ng", "note": …}}` の JSON で答える。事実のカード（`kind` が `fact`）は、資料を開いて確かめた印 `"read": true` も書く（無い「合っている」は入らない）。同じ docs/checks/E….json からオーナーのページを作り直すと、任せた確かめで決まった行は出ない（詳しくは docs/sources_check.md の「任せた確かめ」）。

`uv run koten episode approve --episode latest` は、次のどれかがあると「人がまだスマホで確かめていない：…」で止まる。オーナーの印も任せた確かめも、確かめ済みに数える。

- AI が確かめた事実（checked_by が「AI（調べ役と見直し役）」）
- ai_checked のあらすじ・人物の状況
- 確かめていない的
- 確かめていないこの回の筋

この回の筋が「違う」と押されているときは、別に「この回の筋に「違う」が押された」で止まる。台本を作り直しても、同じ筋のままなら止まり続けるので、`sources todo` で「この回の筋」を確かめ直す。

確かめたのに「人がまだスマホで確かめていない」で止まるときは、Mac で `git pull` のあと `uv run koten db init`・`findings build`・`facts build`・`story build` をしたかを見る（承認は SSD の事実・あらすじ・人物の状況を見る）。

## 7. 本文が変わったとき

正規化で本文が変わった作品は、`uv run koten forget-works --changed`（確かめる）→ `--apply`（実行）で、付加情報を取り除くのと一緒に、その作品のあらすじ・人物の状況の行を draft に戻す（確かめた人・日・指紋を空にする。オーナーと任せた確かめのひとことは残す）。`git add config/synopses.csv config/scenes.csv` → commit → push。そのあと `story draft` で作り直し、`story build` で SSD に入れる。

## 8. Mac の回の流れ

`git pull` → `uv run koten db init` → `uv run koten findings build` → `uv run koten facts build` → `uv run koten story build` → `uv run koten plan --worry …` → `uv run koten story draft --episode latest` → `uv run koten facts attach --episode latest` → `uv run koten script --episode latest` → `uv run koten sources todo --episode latest`（`git add docs/checks config/synopses.csv config/scenes.csv` → commit → push）→ 確かめ（スマホか任せた確かめ）→ `git pull` → `uv run koten db init`・`uv run koten findings build`・`uv run koten facts build`・`uv run koten story build`（確かめた印を SSD に入れる）→ `uv run koten produce --episode latest`。

「違う」と押された行があれば、produce の前に：下書きに戻ったあらすじ・人物の状況は `uv run koten story draft --episode latest --force` で書き直す。台帳から外れた事実は `uv run koten facts attach --episode latest --force` で企画から外す。そのあと `uv run koten script --episode latest --force`。書き直した行は、`sources todo` からもう一度確かめる。

## 9. 背景の事実との関係

物語の章の作者・作品の話は、あらすじ・人物の状況に書かず、確かめた事実の記号（`{{fact:ID.項目}}`）で話す（R6）。事実を AI が下書きし、別の AI がウィキペディア以外の資料と照らして台帳に入れる流れは docs/background_facts_plan.md の「AI が確かめた事実」。
