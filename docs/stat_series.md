# 統計の系列（e-Stat から複数年の数を取る）

段1 の手順です。回で「今と昔の数」を比べるための、年ごとの数の台帳を作ります。
（回の企画・台本・グラフ・説明欄に使うのは 段2 です。ここは台帳づくりまで）

## 系列とは

- 系列 ＝ 1つの調査 × 1つの問い × 1つの集団 × 1つの単位 を、年ごとに並べたもの。
- 例：国民生活基礎調査の「生活が苦しいと感じる世帯の割合」を、年ごとに並べる。
- **数はプログラムが写します**（e-Stat の API か、e-Stat のファイル）。AI は数を打ちません。API の系列は、調査名・作成機関・表の題・単位も、e-Stat のとおりにプログラムが写します。
- Claude が書くのは「どの表のどの分類・どのセルか」と「何の数か（label）」と「調べ方の変わり目（breaks）」と「見出しの言い方だけが違う年の境（joins）」と「年ごとの注（year_notes）」だけです。別の AI の見直し役が確かめます。
- あなたが確かめるのは、**回で使った系列を、1系列ずつ、スマホで**。
  - 何の数か（label）
  - 分類（どの集団・どの問いか）
  - 調べ方の変わり目（この年から方法が違う、など）
  - つないだ境（見出しの言い方だけが違う年）の根拠
  - 年ごとの注（その年の数にだけ当てはまること）
  - 回で読む文
- 数そのものは確かめません（プログラムが写したものだからです）。

## どこに何があるか

| 場所 | 中身 | 書く人 |
|---|---|---|
| config/stat_series.csv | 系列の台帳（label・単位・調査名・作成機関・選び方・変わり目・確かめの状態） | `koten sources merge`（Claude の下書きの取り込み）・`koten stats fetch`（e-Stat の調査名・作成機関・表の題・単位を写す）・`koten stats hold`（保留）。**手で開いて書かない**（Numbers や Excel で保存すると壊れることがある） |
| config/stat_points.csv | 年ごとの数 | **`koten stats fetch` だけ**（手で書かない） |
| docs/estat/<系列の ID>.json | 表の情報（調査名・作成機関・表題・最終更新日・選んだ分類）。系列ごとに1つ | `koten stats meta`・`stats fetch` |
| HDD の raw/estat | e-Stat から取ったままの応答とファイル（Mac のキャッシュ。Git に入れない） | net.py |
| data/estat-cache | HDD が無いときのキャッシュ（クラウドと、HDD をつないでいない Mac。Git に入れない） | net.py |
| SSD の stat_series・stat_points | 上の CSV から作る表（区切り・確かめの状態・古さを計算） | `koten db init` |

### e-Stat の ID（appId）

- 名前は `KOTEN_ESTAT_APPID`。**Mac の .env にだけ**書きます（.env.example に名前だけあります）。
- チャット・GitHub・ログには貼りません。プログラムも、取得の記録・キャッシュの名前・エラーの文・docs/estat・CSV に出しません。台帳のどの欄に `appId=` があっても、取り込みと `db init` が断ります。下書きの系列のどの欄（evidence・check_note・where・note・url・selector・series_id など）にあっても、`sources page` はページを作らず、`sources merge` はその系列を入れません。`stats meta --drafts`・`stats fetch --drafts` は、e-Stat に聞く前に止まります（どれも値は出しません）。
- e-Stat の表を Claude に伝えるときは、API の URL（appId つき）でなく、e-Stat のサイトの表の URL（`https://www.e-stat.go.jp/dbview?sid=…` など）を伝えます。
- `uv run koten doctor` は「設定済み」か「未設定」だけを出します（値は出しません）。
- クラウドには ID がありません。API の系列を取るのは Mac だけです。
- **数を書くのは Mac だけ**です（API もファイルも）。クラウドの Claude は、ファイルの系列を `stats fetch --check`・`--drafts` で確かめるだけにします（書かない）。

### クラウドの連絡先（KOTEN_CONTACT）

- e-Stat のファイルを取るとき（`stats fetch --check`・`--drafts`・`sources page`）は、User-Agent に連絡先が要ります。
- クラウドの Claude は、個人の情報を含まない汎用の連絡先を使います（R10）。値は次のとおりです：

  ```sh
  export KOTEN_CONTACT=https://claude.com/claude-code
  ```

- Mac では、.env の KOTEN_CONTACT（メールアドレスか URL）を使います。

## 下書きの系列の項目

下書きは `docs/research/<日付>-source-drafts.json` の `series` です（統計・研究の下書きと同じファイル。形は src/koten/sources/check.py の先頭）。Claude がファイル名を伝えます。

- どの系列も：`series_id`（英小文字・数字・_）・`themes`・`label`（年と数は入れない）・`unit`・`survey`・`publisher`・`table_title`・`source_kind`（`estat_api` か `estat_file`。割合の系列は `derived`。下の「割合の系列（derived）の下書き」）・`period_kind`（`年` か `年度`）・`url`（e-Stat のサイトの URL）・`latest_known`・`breaks`・`joins`（見出しの言い方だけが違う年の境。下の「見出しの言い方だけが違う年の境（joins）」）・`year_notes`（年ごとの注。下の「年ごとの注（year_notes）」）・`trend` など・`evidence`・`check_note`。
- `breaks`（調べ方の変わり目）：`[{"before": "2024", "note": "…", "say": "…"}]`。
  - `before`：新しい調べ方の最初の年。`note`：変わったことと根拠（出典も）。空にはできません。
  - `say`（任意。R2-34）：区切りの短い言い方。30 字まで・「た」で終える・数（算用数字。全角も）と、「三割」「半数」「二倍」のような数・割合・人数の言い方と、「。」を入れない（例「問いの形が一部変わった」。「一部」は数の言い方に入らない）。昔と比べられない今の値のあとに、台本で「この数は、2024年の調査で問いの形が一部変わったので、それより前の年とは比べない」と読みます。`say` が無ければ「調べ方が変わった」と言います（note は長く出典も入るので読みません）。
  - `say` も確かめの指紋（check_sha）に入ります。オーナーが確かめた系列に足すと、カードを押し直すまで前の行のままです（取り込みの `--accept-rest` では書き換わりません）。カードの「決めた区切り」に「言い方「…」」で出ます。
- API の系列（`estat_api`）：`stats_data_id`（表の番号）と、次のどちらか。
  - `selector_names`：分類の名前 → 項目の名前（同じ名前の項目が複数あるときは `"#符号"`）。
  - `selector`：`{"statsDataId": …, "cdTab": …, "cdCat01": …}` の符号。時間以外の分類ごとに1つ。
  - Mac の `stats meta` が表の情報を取って、名前から符号を決める（または符号を確かめる）。調査名・作成機関・表の題は docs/estat の表の情報と同じにします。
- ファイルの系列（`estat_file`）：`selector.parts` に、ファイルごとの部分を並べます。
  - `statInfId`・`fileKind`：半角の数字の文字（`"000040123456"`）。
  - `sheet`：xlsx・.xls のシート名（CSV は `""`。xlsx・.xls は必ず指す）。シート名の前後に空白があるもの（`' 第7表-4'` など）は、空白を付けても外しても読む（前後の空白を除くと同じ名前になるシートが2つあれば断る）。fileKind 4（EXCEL 閲覧用）は .xls のことも .xlsx のこともあり、どちらも読む（ファイルの種類は中身の先頭で決める）。Excel のエラーのセル（`#N/A` など）は、xlsx でも .xls でも、値・年の欄に来たら断る。数のセルは xlsx と同じに、Excel が見せるとおりの文字で読む（R43：区画が 4 つ未満で最後の区画に @ があれば、それは文字の区画で数には使わない。小数の # と ? の桁は末尾の 0 を出さない。`?` も数の桁で、`???` のような `?` だけの区画も数として読む）。
  - 年のセルは `2021年`・`平成25年度`・`1986(昭和61)年` の形を読む（括弧の和暦は西暦と同じ年でなければ断る）。年は 1868 年から今年の次の年まで（それ以外の 4 桁の数は、年のセルが1行（列）ずれて数の行を指したとみて断る）。見出しのセルの改行・空白の並びは 1 つの空白にし、空白と全角・半角の違いは見出しの変化に数えない。
  - `values`：数のセル（`"D12:R12"` のように行か列の一方向）。
  - `periods_cells`（年のセル。`values` と同じ列の行の範囲、または同じ行の列の範囲）か、`periods`（`["2021"]` のような 4 桁の年の文字の並び）。
  - `label_cells`（見出しのセルの並び）・`unit_cell`（単位のセル）・`updated`（公開日）は、書くなら文字で（null にしない）。

## 流れ

1. **クラウド（Claude）**：e-Stat のサイトで表やファイルを探し、系列の下書きを `docs/research/<日付>-source-drafts.json` の `series` に書きます。別の AI の見直し役が label と変わり目を確かめます。ファイルの系列は、取る前に確かめられます（書きません）。最後に下書きを GitHub に入れます（Mac の 2 の `git pull` で届くように）：

   ```sh
   git pull
   export KOTEN_CONTACT=https://claude.com/claude-code
   uv run koten stats fetch --drafts docs/research/<日付>-source-drafts.json
   git add docs/research/<日付>-source-drafts.json
   git commit -m "統計の系列の下書き"
   git push
   ```

2. **Mac（API の系列があるとき）**：分類の名前から符号を決めて、下書きに書き戻します。

   ```sh
   cd /Users/bunkoko/koten
   git pull
   uv run koten stats meta --drafts docs/research/<日付>-source-drafts.json
   git add docs/estat docs/research
   git commit -m "表の情報"
   git push
   ```

   - 名前が表の分類と合わない系列は、赤で候補の名前を出します。Claude に伝えれば下書きを直します。
3. **クラウド（Claude）**：下書きを台帳（config/stat_series.csv）に「AI が確かめた行」として入れ、GitHub に入れます。押した結果がまだ無いので、空の結果 `{}` を渡します。同じ下書きのファイルに統計・研究があれば、config/stats.csv・config/findings.csv にも書かれるので、3つとも入れます。

   ```sh
   git pull
   mkdir -p data && echo '{}' > data/no-taps.json
   uv run koten sources merge --from data/no-taps.json --accept-rest --drafts docs/research/<日付>-source-drafts.json
   git add config/stat_series.csv config/stats.csv config/findings.csv
   git commit -m "統計の系列の下書きを台帳に入れる"
   git push
   ```

   - 出力の「AI が確かめた行：…・統計の系列 N」の N が、入れた系列の数です。「統計の系列」が出なければ、系列は1つも入っていません。下書きのファイル名と、黄色の「入れなかった：…」の行を見直します。
4. **Mac**：数を取って、DB に読み込みます。

   ```sh
   cd /Users/bunkoko/koten
   git pull
   uv run koten stats fetch
   uv run koten db init
   git add config/stat_points.csv config/stat_series.csv docs/estat
   git commit -m "統計の系列の数"
   git push
   ```

   - 系列ごとに、点の数・最新の年・抜けた年・mark・単位が出ます。5年ごとの調査のように、年の間がどれも同じ（1年より長い）系列は、あいだの年を抜けた年に数えず「抜けた年 なし（5年ごとの調査）」と出ます（1回でも抜けると間がそろわないので、抜けた年が出ます）。
   - 黄色の「…を e-Stat のとおりにする」は、台帳の調査名・作成機関・表の題・単位を、プログラムが e-Stat のとおりに直したという意味です（そのままで大丈夫です）。下書きは直さなくてかまいません。台帳にあって数のある API の系列は、あとの取り込みでもカードでも、台帳の調査名・作成機関・表の題・単位を使います（下書きの古い言葉は使いません）。e-Stat が単位を出さない系列は、下書きの unit を使います。
   - 赤い行が出たら（`stats fetch` でも `db init` でも）、その行を Claude に伝えます。
5. **回で使ったとき**：統計・研究と同じに、回ごとにスマホで確かめます（下の「回で使ったとき」）。

### 取る前に確かめるだけ（何も書かない）

```sh
uv run koten stats fetch --check
```

- 下書きの系列を確かめるときは `--drafts` を付けます。下書きは台帳に書かれません。

  ```sh
  uv run koten stats fetch --drafts docs/research/<日付>-source-drafts.json
  ```

- クラウドで動かすときは、先に `export KOTEN_CONTACT=https://claude.com/claude-code` をします（R10）。
- 1系列だけ取るときは `--series 系列の ID`（何度でも付けられます）。
- 一覧を見るには（SSD を読みます）：

  ```sh
  uv run koten stats list
  uv run koten stats list --theme 孤独
  uv run koten stats list --stale
  uv run koten stats list --unchecked
  ```

  - `--stale`：その調査に新しい年が出ているのに、台帳が古い系列。
  - `--unchecked`：あなたがまだ確かめていない系列（保留の系列は出しません）。
  - 保留の系列には `[保留]` が付きます。

## 回で使ったとき

- 統計・研究と同じ流れです（docs/sources_check.md の「回で使った行を確かめる」）。

  ```sh
  cd /Users/bunkoko/koten
  uv run koten sources todo --episode latest
  git add docs/checks
  git commit -m "確かめが要る行"
  git push
  ```

- 台本は、系列の数を記号で読みます（`<series_id>@<年>`＝1つの年の数、`<series_id>@<年1>~<年2>`＝2 つの年を比べる。文はプログラムが台帳から作ります）。あなたがまだ確かめていない系列の記号を使った回は、その系列を確かめるまで承認できません（確認画面に、その系列の ID が「人が元の資料で確かめていない統計・研究」として出ます）。
- `sources todo` は、回で使った記号を系列にまとめ、まだ確かめていない系列を todo の `series` に、その回で読んだ記号を `keys` に書きます（`{"episode_id", "made", "stats", "series", "keys", "findings"}`）。
- Claude が `sources page --todo` でその回の行だけのページを作り、あなたがスマホで押し、Claude が `sources merge --todo` で取り込みます。
- 系列のカードには、その回で読む文（今の値の文と比べる文）が全部出ます。見方は docs/sources_check.md の「系列のカード」。
- 一度確かめた系列は、数や名前が変わらないかぎり、ほかの回でもそのまま使えます。
- **今は、回の企画が系列を選ぶ部分がまだありません**（形式 S の企画。段2 で作っている途中）。
- 動画の説明欄の出典・グラフ・e-Stat のクレジットの文（API の系列を使った回）も 段2 で入れます。

## 段1 の確かめ（受け入れ）

段1 では、回がまだ無いので、Claude が台帳の系列から確かめのページを作ります。

1. **Mac**：上の流れの 4（数を取って push）までを済ませます。
2. **クラウド（Claude）**：確かめる系列を並べた JSON を作り、その系列だけのページを作って、アーティファクト「統計と研究の確かめ」に載せます。

   ```sh
   git pull
   export KOTEN_CONTACT=https://claude.com/claude-code
   mkdir -p docs/checks
   echo '{"episode_id": "段1", "series": ["API の系列の ID", "ファイルの系列の ID"]}' > docs/checks/stage1.json
   uv run koten sources page --todo docs/checks/stage1.json
   ```

3. **あなた**：スマホで、API の系列のカードとファイルの系列のカードを押します。
   - ▲（つないだ境）がある系列は、前と後の言い方と根拠を読み、「つないだ境の根拠も読んで、同じ問いだと確かめた」に印を付けてから「合っている」。印が無いと、つながずに入ります（ボタンの上にも出ます）。
   - 押し直すときは、全部押した画面の「押したものを開き直す」から1件を開きます。押し直しは、取り込みで台帳の行（ページの鍵）が変わらなかったあいだは、次の `sources merge --todo` で入ります。
4. **クラウド（Claude）**：押した結果を JSON にして取り込み、GitHub に入れます。

   ```sh
   uv run koten sources merge --todo docs/checks/stage1.json --from 押した結果の JSON
   git add config/stat_series.csv docs/checks
   git commit -m "段1 の系列を確かめた"
   git push
   ```

5. **Mac**：取り込んで、確かめが入ったかを見ます。

   ```sh
   cd /Users/bunkoko/koten
   git pull
   uv run koten db init
   uv run koten stats list
   ```

   - 押した系列に「確かめ オーナー」が付けば、確かめは入っています。
6. **Mac**：HDD をつないだまま、下の「段1 の受け入れ」のコードをそのまま貼ります。最後に「合格」と出れば、段1 の受け入れは全部済みです（「ID の字数」と「見つかったファイル」の数だけを Claude に伝えます）。

## 決まり

### 選び方は変えない（R21）

- 台帳にある series_id の「選び方」（API なら分類の符号、ファイルならどのセルを読むか）は、あとから変えません。
- 変えたいときは、**新しい series_id で下書きし直します**。古いほうは保留にします（Claude が行います。CSV は手で書きません）：

  ```sh
  uv run koten stats hold --series 古い系列の ID --note "新しい系列の ID に替えた"
  git add config/stat_series.csv
  git commit -m "古い系列を保留にする"
  git push
  ```

- `uv run koten stats fetch` は、保留の系列を飛ばします（「保留なので飛ばす」）。`--series 系列の ID` で名前を挙げたときだけ取ります。
- 保留を外すときは `uv run koten stats hold --series 系列の ID --release` です。

### スマホで「違う」を押した系列は保留にする

- 台帳にある系列のカードで「違う」を押すと、その系列は保留になります（台本で使わず、`stats fetch` も飛ばします）。メモに書いたことは台帳の note に残ります。
- あなたが確かめた系列で「違う」を押すと、あなたの確かめも外れます（AI が確かめた行に戻り、増え方も外れます）。保留を外しても（`stats hold --release`）、回で使う前にもう一度確かめます。
- あとで下書きを AI の行として取り込み直しても（`--accept-rest`）、台帳の note（「違う」のメモ・`stats hold --note` の理由）は消えません。下書きの note は、台帳の note にまだ無いときだけ、うしろに「 ／ 」で1回足します。
- 保留の系列のカードには「保留中」と出ます。「合っている」を押しても保留のままです（外すのは `stats hold --release`）。押しても台帳の note は消えず、押したときのメモはうしろに足します（note は足すだけです）。

### e-Stat のファイルは年ごとに増える（R22・R23）

- 調査によっては、年ごとに別のファイルが出ます。そのときは、同じ series_id に「部分」を足して増やします。
- 許されること：
  - 部分を最後に足す。
  - 既存の部分の `updated`（公開日）・`label_cells`・`unit_cell` を直す。
- すでに数を取った部分は動かせません。数をまだ取っていない部分は、あとの下書きで直したり外したりできます。
- 部分がほかの部分と同じセル・同じ年に当たると、取り込みを断ります（「足した部分が前の部分と重なる」。新しい系列でも同じ）。
- 部分を足す下書きで台帳に入るのは、選び方（selector）・latest_known・breaks・joins・year_notes・where だけです。label などは台帳のまま（あなたが直した言い方を残す。「ラベルは台帳のまま」と出ます）。note は置き換えず、台帳の note のうしろに「 ／ 」で足します（保留の理由や「違う」のメモは消えません）。
- 増やす手順：
  1. **クラウド（Claude）**：最新を取り込んでから、部分を足した下書きを作り、取れるかを確かめ、取り込んで GitHub に入れます。

     ```sh
     git pull
     export KOTEN_CONTACT=https://claude.com/claude-code
     uv run koten stats fetch --drafts docs/research/<日付>-source-drafts.json
     mkdir -p data && echo '{}' > data/no-taps.json
     uv run koten sources merge --from data/no-taps.json --accept-rest --drafts docs/research/<日付>-source-drafts.json
     git add config/stat_series.csv config/stats.csv config/findings.csv docs/research
     git commit -m "統計の系列に部分を足す"
     git push
     ```

  2. **Mac**：足した部分の数を取って、GitHub に入れます。

     ```sh
     cd /Users/bunkoko/koten
     git pull
     uv run koten stats fetch
     uv run koten db init
     git add config/stat_points.csv config/stat_series.csv docs/estat
     git commit -m "統計の系列の数"
     git push
     ```

- 気をつけること：
  - クラウドの取り込みは、GitHub の config/stat_points.csv（どの部分の数をもう取ったか）を見て、変えてよい部分を決めます。Mac で取った数をまだ push していないうちに取り込むと、古い数で決めてしまいます。**Mac の push が済んでから、クラウドで取り込みます**（同時にしない）。
  - あなたが確かめ済みの系列に部分を足すと、確かめは「AI が確かめた」に戻ります（年が増えたため、もう一度見るため）。
- 「下書きが台帳より古い」と出たら：下書きの部分が、台帳より少ないという意味です。Git の最新を取り込んでから、下書きを台帳に合わせて直します。

### 見出しの言い方だけが違う年の境（joins）

- 表の見出しのセルの言い方が年で変わっても、調査は同じ問いを聞いていることがあります（見出しのセルの分け方が変わった・注の印が付いた・言い回しを直した、など）。プログラムは見出しの文字が変わった年で区切る（その前の年と比べない）ので、そのままでは比べられません。
- 同じ問いだという根拠があるときだけ、下書きの `joins` に書きます（R44。2026-11-27 オーナーの決め）：

  ```json
  "joins": [{"before": "2023", "from": "前の言い方", "to": "新しい言い方", "note": "同じ問いである根拠"}]
  ```

  - `before`：新しい言い方の最初の年（その年の点の見出しが、新しい言い方）。
  - `from`・`to`：前の言い方と新しい言い方。`stats fetch --check`・`--drafts` が出す行「見出しの言い方が変わる境：年（'前の見出し' → '新しい見出し'）」の2つの見出しを写します（台帳の系列なら、config/stat_points.csv の src_label にも同じ文字があります。空白と全角・半角の違いは比べません）。breaks の年と、前の部分の見出しが空の境（R32）の年はつながない（その行が出ても joins には書かない）。
  - `note`：同じ問いである根拠（両方の年の調査票の問いの文、役所が注意なしに両方の年を比べている箇所など）。空にはできません。
- プログラムがすること：
  - その年では区切りません（前の言い方の年と比べられる）。
  - breaks の区切りと、見出しの分からない部分の境（R32）は、joins があっても今までどおり区切ります。breaks と同じ年には書けません。
  - 前の言い方と新しい言い方の両方を決めて書くので、あとで見出しがまた変わると、そのつなぎは使われなくなり（その年は joins が無いときと同じに区切る）、`stats fetch` が黄色で「つないだ境 … は使われていない」と出します。
- 根拠は、見直し役の AI が確かめます。
- あなたは、回で使う前にカードで確かめます。つないだ境の言い方と根拠を読み、同じ問いだと思えば「つないだ境の根拠も読んで、同じ問いだと確かめた」に印を付けて「合っている」。印を付けずに「合っている」を押すと、joins を外して入れます（その年で区切る。「つないだ境の「確かめた」に印が無いので、つながずに入れた」と出ます）。増え方にも印を付けていて、増え方の期間がその年をまたぐなら、増え方も入りません（「つないだ境をつながなかったので、増え方も入れなかった」と出ます）。
- どのつなぎもカードの数で使っていない系列（見出しが変わっていない・その年の点が無い、など）には、印が出ません。「合っている」を押すと、joins を外して入れます（年の分け方は変わりません。「使われていないつないだ境は入れなかった」と出ます）。

### 年ごとの注（year_notes）

- 1つの年の数にだけ当てはまることがあります（例：国民生活基礎調査の 1995 年は兵庫県を除いた数）。区切り（breaks。その年より前とは比べない）とは別で、**比べてよいが、注を添える年**です（設計 §6.11）。
- 下書きの `year_notes` に書きます：

  ```json
  "year_notes": [
    {"year": "1995", "note": "兵庫県を除く"},
    {"year": "2021", "note": "友達とのメール・SNSでのやり取りも入る", "from": true}
  ]
  ```

  - `year`：注の年（半角 4 桁。年度の系列なら年度の年）。同じ年は 1 つだけ。
  - `note`：注の短い文。空にはできません。年（「2011年」「平成23年」など）は入れません（年は `year` で持ちます）。「。」と括弧（「（」「）」「(」「)」）も書きません（注は文の終わりの括弧の中で読むので、「…。）」や「））」になる。書くと「注に「。」や括弧を書かない」）。台本では「{year}年は{note}」（年度の系列は「{year}年度は{note}」）と読みます。
  - `from`（任意。R2-40）：その年から後もずっと当てはまる注（例：その年から、ネットでも答えられるようになった）に `true` を付けます。台本では「{year}年から、{note}」と読みます。`true` 以外は書けません（当てはまらなければ書かない）。
- 台本の文（プログラムが書きます）：
  - 今の値の文：その年の点を読むとき、閉じ括弧の終わりに「。」でつなぎます。「…は52.6%（国民生活基礎調査、1995年。1995年は兵庫県を除く）」。`from` の注も、その年の点のときだけ（あとの年の点の文には付けない）。
  - 比べる文：比べる 2 つの年のどちらかに注があれば付けます。「…に上がった（国民生活基礎調査。1995年は兵庫県を除く）」。あいだの年の注（`from` でない）は付けません（その年の数は読まないため）。
  - `from` の注は、比べる 2 つの年のあいだにその年が入るとき（年1 < その年 ≤ 年2）に付けます。2 つの年がどちらもその年から後なら付けません。新しい年の点が足されても、注が黙って落ちません。
  - 指数の系列は、閉じ括弧の中が 基準・調査名・注 の順です。
- 統計の流れ（形式 S の企画）は、昔と比べる組を選ぶとき、同じ区切りで 5 年以上前の点のうち、注の付かない組になるいちばん古い点を先に選びます（どの組にも注が付くなら、今までどおりいちばん古い点。注は文に付けます）。
- 注は確かめの指紋（check_sha）に入ります（注の無い系列の指紋は、注を足す前と同じ）。あなたが確かめた系列に注を足すと、カードを押し直すまで前の行のままです（取り込みの `--accept-rest` では書き換わりません）。カードの年ごとの表で、注のある年に「注：…」と出ます（表に無い年の注は、表の下に「表に無い年の注：…」）。
- AI の行（`--accept-rest`）は、下書きの `year_notes` のとおりに台帳を書き直します（下書きに書いていない注は消えるので、注を足すときは前の注も下書きに残します）。部分を足した下書き（growth）も、下書きに `year_notes` があれば、そのとおりに書き直します。

### 区切りにするか、年ごとの注にするか（§5.12。2026-11-30 オーナー：5a・6b・7a・8b・9b）

系列の下書きと見直しは、次の決めに合わせます。区切り（breaks）の年は、それより前の年と比べません。年ごとの注の年は比べてよいが、その年を使う文の終わりの括弧に注を入れます（比べる文と今の値の文は、終わりの括弧まで読み上げるので、注は語りで必ず断ります）。

- **推計のしかたが変わった年（5a）**：役所自身が、その年の結果の概要・概況や表で、同じ項目を前の年と並べて比べていれば、注を添えて比べる（`from` の注）。並べていなければ区切る。並べていても、役所が比べるときの注意（「単純な比較はできない」「段差を含む」など）を書いている年は区切る。段1 の台帳の系列で、区切りにしていない推計の変化にも、下書きで注を足す。
- **社会生活基本調査の「交際・付き合い」の時間（6b）**：2021 年から、この行に入れる例に友達とのメール・SNS でのやり取りが加わった。2021 年で区切らずに前の年と比べ、2021 年に `from` の注「友達とのメール・SNSでのやり取りも入る」を書く。ほかの系列で、問いの例や問いのまわりが変わった年は、そのつどオーナーに聞く。
- **郵送やネットの回答が加わった年（7a）**：区切らずに比べ、その年に `from` の注を書く（例「ネットでも答えられる」）。答え方そのものが替わった年（面接から郵送へ、調査員が聞いて書く形から本人が書く形へ）は、今までどおり区切る。各年の調査の概要の「調査の方法」で確かめる。段1 の台帳の系列で、回で比べる区間の中にその年があるものにも、下書きで注を足す。
- **集団や場所が回の悩みより広い数（8b・9b）**：label にその範囲を必ず書く（例「職場に限らない」「60歳以上」）。数を読む文はプログラムが label から作るので、数を読むたびに断ることになる。
- 段1 で決めた区切りは変えない（労働力調査のベンチマーク人口の切替えなど）。
- あなたが確かめた系列（オーナーの行）への注は、ほかの注と同じ下書きにまとめず、オーナーの行だけの下書き（例 docs/research/2026-11-30-owner-rows-drafts.json）に書きます。Claude が `sources page --drafts …` でその行のカードのページを作り、あなたが押したカードだけを `sources merge --drafts … --from …`（`--accept-rest` は付けない）で入れます。押すことが確かめ直しになり、押すまでは前の行のままです。

### 割合の系列（derived）の下書き

- 分子 ÷ 分母 × 100 を、プログラムが割り算して作る系列です（設計 §6.10。AI は割らない）。分子と分母は、台帳にある人数などの系列（同じ表・同じ単位・同じ年か年度）です。
- 下書きの書き方（ほかの系列と違う所だけ）：
  - `source_kind`：`derived`。
  - `selector`：`{"numerator": "分子の series_id", "denominator": "分母の series_id", "digits": 1}`。`digits` は小数の桁（0〜3 の整数。`"1"` の文字は断ります）。
  - `unit`：`%`。
  - `period_kind`・`survey`・`publisher`：分子と同じ。
  - `breaks`：分子と分母の区切りの年（before）を全部入れる（足りなければ「breaks に分子・分母の区切りの … が無い」）。
  - `joins`：`[]`（割合の系列はつながない）。
  - `year_notes`：分子と分母の年ごとの注（同じ `year`・`note`・`from`）を全部入れる。割合だけの注は足してよい（足りなければ「year_notes に分子・分母の … の … 年の注が無い」）。分子か分母に注を足す下書きでは、割合の行の `year_notes` にも同じ注を足します（オーナーの行に注を足すときは、押す前から割合の行に入っていてよい）。
  - `table_title`・`url`：分子の表のもの。`label` は今までどおり（年と数を入れない）。
  - `selector_names`・`stats_data_id` は要りません。docs/estat のファイルも作りません（`stats meta` は割合の下書きを飛ばします）。
- 点は、Mac の `uv run koten stats fetch` が、分子と分母を取ったあとに作って config/stat_points.csv に書きます（そのあと `uv run koten db init` → push）。クラウドでは `uv run koten stats fetch --check` で、台帳の点から作れる割合を確かめられます（書きません）。
- カードには、年ごとに分子・分母・割合が並びます。回で使ったときの確かめは、割合と、確かめていない分子・分母の行です。

## 出るメッセージの意味

| メッセージ | 意味・すること |
|---|---|
| …を e-Stat のとおりにする（黄色） | `stats fetch` が、台帳の調査名・作成機関・表の題・単位を e-Stat のとおりに直した。そのままでよい（下書きを直さなくても、あとの取り込みは台帳の言葉を使う。確かめ済みの系列は確かめが外れる） |
| オーナーの確かめが外れる | `stats fetch` で、数・名前・単位・表の情報が前の確かめと違った。確かめ済みの系列でも、もう一度確かめが要る |
| 確かめが外れた（`stats list`） | あなたが確かめたあと、中身が変わった系列。「未」（まだ確かめていない）とは別。回で使うなら、また確かめる |
| 数の単位が年ごとに違う | e-Stat の数の単位が年でそろっていない。その系列は取らない。Claude に伝える（表章項目か分類の選び方を見直す） |
| e-Stat の単位 … と unit … が違う | `db init`・取り込みが止まる。台帳の unit が、取った数の単位と違う（台帳を手で書き換えたなど。取り込みは、数のある API の系列の単位を台帳から取るので、下書きの単位では起きない。e-Stat が単位を出さない系列は、下書きの unit を使う）。Mac で `uv run koten stats fetch --series 系列の ID` を実行すると、e-Stat の単位を台帳に写す（続けて db init と git の add・commit・push） |
| … が表の情報の … と違う（`db init`・取り込み） | 台帳の調査名・作成機関・表の題が、docs/estat の表の情報と違う。まだ数の無い系列なら、Claude が下書きの名前を表の情報（docs/estat/<ID>.json）のとおりに直して取り込む。数のある API の系列は取り込みが台帳の名前を使うので、Mac で `uv run koten stats fetch --series 系列の ID` を実行して、e-Stat のとおりに写す |
| 前に数があった年が、取り直すと無い／数が1つも取れなかった | 取り直したら、前に数のあった年が消えた。その系列は書かない（前の数・確かめは残る）。表かセルの位置が変わったかもしれないので、赤い行を Claude に伝える |
| HTML（エラーやお知らせのページ）が返った／PDF が返った | e-Stat がファイルの代わりに別のものを返した。前のファイルと数は残る。時間をおいて取り直すか、Claude に伝える |
| 見出しが変わった | 取り直すと、同じ年の見出しのセルの文字が変わった。何の数かが変わったかもしれないので、Claude に伝える |
| 見出しの空白・全角半角だけが変わった | 取り直すと、同じ年の見出しのセルの文字が、空白か全角・半角だけ変わった。見出しの変化にも区切りにも数えないが、確かめ済みの系列は、確かめが外れる（「オーナーの確かめが外れる」のわけ）。回で使うなら、また確かめる |
| つないだ境（同じ問い）：… | 見出しの言い方だけが違う年を、joins のとおりにつないだ（その年では区切っていない）。そのままでよい |
| 見出しの言い方が変わる境：年（'前' → '後'） | その年で見出しの文字が変わり、そこで区切った（joins でつないでいない。区切り（breaks）の年でも出る）。同じ問いの言い方だけの違いなら、この2つの見出しを joins の from・to に写す（breaks の年と、前の部分の見出しが空の境（R32）の年はつながない） |
| つないだ境 … は使われていない（黄色） | joins の年で、見出しが from・to と違う・その年の前に区切りがある、などのわけで、つながなかった（その年は joins が無いときと同じに区切る。失敗ではなく、数は書く）。台帳の系列なら、その行を Claude に伝える。`--drafts` なら、下書きの joins を直す |
| つないだ境の「確かめた」に印が無いので、つながずに入れた | 取り込みで、つないだ境を1つでも使っていた系列が、つないだ境の印の無い「合っている」だった。その系列は joins を外して入れた（その年で区切る）。取り込んだあとは、同じページで押し直しても入らない（台帳の行が変わり、ページの鍵が合わない）。`--todo` のページは台帳から作るので、外した joins は出ない。つなぐなら、Claude がその系列だけの下書き（joins つき）を作り、`sources page --drafts …` のページであなたが印を付けて「合っている」を押し、Claude が `sources merge --drafts … --from …` で取り込む |
| 使われていないつないだ境は入れなかった | 下書きの joins のどれも、カードの数では使っていなかった（見出しが変わっていない・その年の点が無い、など。カードに印は出ない）。その系列は joins を外して入れた（年の分け方は変わらない）。joins が要るなら、Claude が下書きの joins を直す |
| つないだ境をつながなかったので、増え方も入れなかった | 増え方（trend）に印を付けたが、つないだ境の印が無かったので joins を外したら、増え方の期間が区切りをまたいで言えなくなった。増え方は入れなかった。言うなら、つないだ境にも印を付けて押し直す |
| 数字を含む印 | 数として読めなかったセル（△1.5・全角の数字など）。数は抜けている。Claude が CSV の版か別のセルを選ぶ |
| … に appId が入っている（e-Stat の API の URL は貼らない。dbview?sid= の URL にする） | 台帳か下書きの系列の欄に、API の URL（appId つき）がある。台帳なら `db init`・取り込みが止まる。下書きなら `sources page` はページを作らず、取り込みはその系列を入れず、`stats meta --drafts`・`stats fetch --drafts` は止まる。Claude が e-Stat のサイトの表の URL（dbview?sid=…）に直す（selector などの欄なら、その欄から appId を外す） |
| 403（「ID が違うか、使えなくなっている」） | appId が違うか、失効している。.env の KOTEN_ESTAT_APPID を見直す。e-Stat が自分のエラーの文を返したときは、その文を読む |
| 該当データなし（STATUS 1） | その選び方の数が無い。selector の符号と表の番号を Claude に見直してもらう（次の実行で取り直す） |
| 保留なので飛ばす | status が 保留 の系列。`--series 系列の ID` で名前を挙げたときだけ取る |
| selector がまだ無い（Mac で uv run koten stats meta --drafts <下書き>） | API の下書きに、分類の符号がまだ入っていない。Mac で `stats meta --drafts` を実行する |
| selector_names も、selector の符号も無い | `stats meta` が表の情報を書けない。Claude が下書きに selector_names か符号を書き足す |
| 台帳の … と選び方が違う。新しい series_id で下書きする | R21。台帳にある ID の選び方は変えられない。新しい series_id にして、古いほうを `stats hold` で保留にする |
| 足した部分が前の部分と重なる | 部分が、ほかの部分と同じセル・同じ年に当たる（新しい系列でも出る）。下書きを直す |
| ラベルは台帳のまま | 部分を足す下書きの label は入れなかった（台帳の言い方を残した） |
| 下書きが台帳より古い | 下書きの部分が台帳より少ない。台帳に合わせて下書きを直す |
| 年として考えられない：'…' | 年のセル（periods_cells）か periods が、1868 年から今年の次の年までの年でない。年のセルが1行（列）ずれて数の行を指していることが多い。Claude が下書きの selector を直す |
| シート … に当たるシートが2つある（前後の空白だけが違う） | 下書きのシート名の前後の空白を除くと、ファイルの2つのシートに当たる。Claude がシート名を空白まで同じに書く |
| あなたが確かめた系列なので、下書きでは書き換えなかった | `--accept-rest` の取り込みで、あなたが確かめた系列の下書きは入れなかった（AI の行で上書きしない）。下書きの直しを入れるなら、Claude がページを作り、あなたが押し直す |
| N 系列が失敗。赤の行を Claude に伝える | 赤い行の系列は取れなかった（ほかの系列は書いた）。赤い行を Claude に伝える |

## 取り直し

- 月に1回ほど、または企画をまとめて作る前に、Mac で取り直します。

  ```sh
  cd /Users/bunkoko/koten
  git pull
  uv run koten stats fetch --refresh
  uv run koten db init
  git add config/stat_points.csv config/stat_series.csv docs/estat
  git commit -m "統計の系列の取り直し"
  git push
  ```

- 変わった数は `stats fetch` の表示に出ます（「前から変わった数」「オーナーの確かめが外れる」）。数が変わった系列は、あなたの確かめが自動で外れます。
- 変わったものが無いと、git commit が「nothing to commit」と出ますが、そのままで大丈夫です。
- `koten update` には入れていません（手で行う）。

## 段1 の受け入れ

- Mac で、API の系列 3 つ以上とファイルの系列 3 つ以上を取り、`uv run koten db init` で読める。
- 国民生活基礎調査の系列で、2020 年の抜けが分かる（調査を中止した 2020 年は、印「…」の年として入れた。2026-11-28 オーナーの決め）。
- スマホで、API の系列のカードとファイルの系列のカードを1枚ずつ確かめ、取り込める（上の「段1 の確かめ（受け入れ）」）。
- appId の値が、リポジトリ・HDD の取得の記録・キャッシュのどこにも無い（ファイルの名前にも中身にも）。HDD をつないだ Mac で、次をそのまま貼って確かめます（値は画面に出ません）。

```sh
cd /Users/bunkoko/koten
uv run python - <<'EOF'
import os
from pathlib import Path
from koten.config import load_settings
s = load_settings()  # .env も読む
v = os.environ.get("KOTEN_ESTAT_APPID", "").strip()
ok = bool(v)
roots = [("リポジトリ", Path("."))]
if s.hdd_root.exists():
    roots.append(("HDD の取得の記録・キャッシュ", s.hdd_root / "raw" / "estat"))
else:
    print(f"HDD（{s.hdd_root}）：つながっていない。確かめになっていない（HDD をつないでやり直す）")
    ok = False
seen, hits = set(), []
for name, root in roots:
    if not root.exists():
        print(f"{name}（{root}）：まだ無い（探すものが無い）")
        continue
    print(f"{name}（{root}）：探した")
    for p in root.rglob("*"):
        if not p.is_file() or {".git", ".venv"} & set(p.parts) or p.name == ".env":
            continue
        key = p.resolve()
        if key in seen:
            continue
        seen.add(key)
        try:
            if v and (v in str(p) or v.encode() in p.read_bytes()):
                hits.append(str(p).replace(v, "***"))
        except OSError:
            pass
print("ID の字数:", len(v))
print("ID が見つかったファイル:", len(hits))
for h in hits:
    print(" ", h)
print("合格" if ok and not hits else "合格ではない（上の行を見る）")
EOF
```

- 最後に「合格」と出れば合格です。「ID の字数」が 0 なら、.env に ID が無いので確かめになっていません。HDD がつながっていないときも、確かめになっていません。
- 見つかったファイルがあれば、その名前を Claude に伝えます（名前の中の ID は *** に置き換えて出ます。値は貼らないでください）。
