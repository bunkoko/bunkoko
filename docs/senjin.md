# 先人のやり方の台帳の書き方（設計 §7）

形式 S の対処法の章では、的（型）ごとに、歴史上の人が似た悩みに実際にしたことを1つだけ、提案の前に読みます（例「兼好は、〜した」）。読めるのは、この台帳（config/senjin.csv）の、**あなたが確かめた行だけ**です。AI が覚えている逸話や、作った逸話は台本に入りません。設計は docs/superpowers/specs/2026-12-04-two-part-coping-and-senjin-design.md の §7 です。

## 決まり

- 「その人が何をしたか」の事実だけです。効き目の約束（「うまくいった」「効く」など）と、研究・調査の話は書きません。除外カテゴリ（医療・自傷・お金の判断・法律相談など）の言葉も書きません。
- 出典が書いていることだけを書きます。作り話の疑いがある逸話は外します。
- ウィキペディアは、人や逸話を探す手がかりにだけ使います。source_url と evidence は、本人の書いたもの・古い記録など元の資料にします。ウィキペディアの URL（wikipedia.org）は source_url に書けず、evidence に「ウィキペディア」「wikipedia」（大文字小文字は問わない）という言葉が入っていても止まります（SPEC R2。読み込みで止まります）。
  - 2026-12-06 オーナー：「Wikipedia以外でのソースがある場合は使っても良い」。ウィキペディアだけの出典は使いません（今の決まりのまま）。元の資料のほかに、どんな資料まで出典にしてよいかは、Claude が条件を出してオーナーの返事を待っています（docs/decisions.md 2026-12-06）。
- 文（text_ja）に「」の引用を使えるのは、権利が切れた本文（rights が public_domain）の行だけです（era は問いません）。権利のある本（copyrighted）は引用せず、自分の言葉で書きます。evidence も同じで、copyrighted の行は「」を使えません。
- evidence は 200字までです（研究の台帳のメモと同じ）。
- 企画は、型ごとに1行まで選びます。同じ回の物語に使う作品とは重ねません。あなたが確かめた行が無い型は、dry-run に「先人：なし」と出て、その章は先人なしで作ります。最近の回で使っていない行が先に選ばれ、次に古典の人、次に senjin_id の順です。

## 台帳の列（config/senjin.csv）

| 列 | 書くこと |
|---|---|
| senjin_id | `SJ-` で始まる鍵（例：`SJ-kenko-tsurezure-52`）。小文字・数字・ハイフン。訳の `S-` と紛れないように |
| targets | 型の鍵（config/coping_targets.yaml の鍵）。`;` で区切って1つ以上 |
| person_ja | 語りで言う人の名前（20字まで） |
| person_id | 青空文庫の人なら `aozora:person:数字`、それ以外の古典の人なら `canon:person:名前`。無くてもよい |
| era | `classic`（古典の人）か `modern`（近代・現代の人） |
| text_ja | 行いの一文。である調で、過去の形（例：「兼好は、〜と書いた。」）。120字まで |
| interp_id | 原文や古い訳を読むときだけ：確かめ済みの時代の解釈・古い訳（config/renderings.csv の ID。`I-` で始まる）。空でよい。自由な原文や訳は台帳に書かない |
| passage_id | 古典の一節の ID（config/canon.yaml の形。例：`tsurezure:52`）。あれば |
| source_ja | 語りで言う出典（例：「徒然草の第52段」。30字まで） |
| source_title・source_where・edition・source_url | 書誌：題・章や頁・版・URL |
| rights | `public_domain` か `copyrighted` |
| evidence | 確かめた本文の場所と、作り話・言い換えでないことをどう確かめたか。空にはできない |
| status | `verified` か `draft`。draft の行は、オーナーの印があっても台本で使いません（verified で、印が今の行と合う行だけ） |
| checked_by・checked_at・checked_sha | オーナーが確かめた印。スマホで押すと merge が書く |
| note | メモ |

- 行は手で足しても、`sources merge` が足してもかまいません。ただし台本で使えるのは、status が verified で、checked_by が「オーナー」で、checked_sha が今の行の指紋と合う行だけです。文・出典などを直すと指紋が変わり、印は外れます（直したら押し直し）。
- 1行でも決まりに合わないと、`senjin list` も企画も、全部を赤で出して止まります。

## 下書きから台帳に入るまで

1. 下書き（Claude）：古典の人は権利の切れた本文で、近代・現代の人は本人の書いたもの・講演・残された記録で確かめて、docs/research/ の下書き（`2026-12-10-source-drafts.json` のようなファイル）の `senjin` の欄に、上の列の名前で書きます。
2. 見直し（Claude の別の担当）：出典を開き直して、行いの文が出典に書いてあることだけか確かめます。
3. スマホで押す：`uv run koten sources page --drafts docs/research/2026-12-10-source-drafts.json` で確かめのページを作り、アーティファクト「統計と研究の確かめ」に載せます。「先人」のカードに、行いの文・時代・出典・URL・確かめた場所・（あれば）原文が出ます。
   - 「出典の本文で確かめた印」を付けると、「合っている」を押せます。文の言い回しだけ直したいときは、カードで文を直せます。
   - 「違う」を押した行は入りません。
4. 取り込む：ページのデータベースを JSON にして `uv run koten sources merge --from その JSON`。**押した行（「合っている」）だけ**が config/senjin.csv に、オーナーが確かめた行として入ります。`--accept-rest` を付けても、先人の行は入りません。押していない行は何も書きません。取り込みで台帳が決まりに合わなくなるなら、何も書かずに止まります。
5. 確かめる：`uv run koten senjin list`（○ が確かめた行、△ がまだの行）。config/senjin.csv を commit・push します。

押した結果の鍵は、オーナーの印（checked_sha）が覆う欄と同じ、senjin_id・targets・person_ja・person_id・era・text_ja・interp_id・passage_id・source_ja・source_title・source_where・edition・source_url・rights・evidence です（印・状態・メモは除く）。これらのどれかを直した下書きは、押し直しになります（押したあとで直した下書きに、前の押した結果は当たらず、何も書きません）。

## 青空文庫の本文で確かめる古典

徒然草など、クラウドから青空文庫が開けないものは、カードの「出典を開く」（source_url）から青空文庫のページを開いて、スマホでも Mac でも、行いの文が書いてあることだけかを見ます。

- `uv run koten ref show --passage tsurezure:52` は、この確かめには使えません。`ref show --passage` が出すのは、renderings.csv に書き起こして verified にし、`ref build` で SSD に入れた時代の解釈だけです。徒然草の解釈はまだ無いので、何も出ません。青空文庫の本文を HDD から出すコマンドはありません。
- 確かめたら、カードの「出典の本文で確かめた印」を付け、evidence に、見た本文の場所（段・頁）を書いてもらいます。
- 回で原文や訳を読ませたいときは、interp_id（確かめ済みの renderings.csv の行）だけが通り道です。その一節がまだ renderings.csv に無ければ、先に docs/ref_sources.md の 4・5 の手順で書き起こして `ref build` をします。interp_id が空の行は、行いの文だけが台本に入ります。
- カードに interp_id があるのに本文が出ないときは、「原文や訳（I-…）：読めない」と出ます。renderings.csv に無いか、読み込めていません。
