# 資料の台帳と、時代の解釈・昔の辞書の入れ方（M8a）

- 方針：docs/sources_strategy_plan.md（§11 の直しを優先）と、docs/decisions.md の D-014〜D-019。
- ここに書くのは、オーナーが Mac で資料を1冊ずつ足す手順です。

## 何を入れるか

| 区分 | 中身 | 例 | 入れる CSV |
|---|---|---|---|
| S1 原文 | 古典そのもの | 論語の白文、百人一首 | renderings.csv（role=original） |
| S2 時代の解釈 | 保護期間の切れた訓読・訳・注釈 | 明治の訓読本、Legge・Long の英訳 | renderings.csv（role=kundoku・translation・commentary） |
| S2 昔の辞書 | 保護期間の切れた辞書の語釈 | 明治の国語辞典 | dict_entries.csv |

- 今の本（著作権のある訳・注釈・辞書。S4）は、どの CSV にも書きません。本文を持たず、クラウドの AI にも渡しません。照合のときだけ、本の該当箇所を手元の Ollama に渡し、判定だけを残します（D-017 で②に決定。docs/check_guide.md）。
- 本文は、ページの画像と照らし合わせて人が書き起こしたものだけです。使う所だけを書きます（解釈は800字、語釈は300字まで）。

## 手順

### 1. 資料を台帳に書く（config/ref_works.csv）

1冊（1冊ものでなければ、使う冊）を1行にします。

| 列 | 書くこと |
|---|---|
| ref_id | `R-` で始まる ID（例：`R-genkai-v4-1891`） |
| source_class | S1 か S2 |
| kind | original・dictionary・kundoku・translation・commentary |
| title・volume・edition | 書名・冊・版や刷り |
| pub_year | **取り込む刷りの刊行年**（画面の「○年の『…』」はこの年になる） |
| first_pub_year | その著作が最初に出た年（分かれば。団体名義の判定に使う） |
| publisher・credited_as | 出版者と、表紙・奥付の名義 |
| corporate | 団体の名義だけで出たものは yes |
| lang | ja・zh・en など |
| source | ndl・standardebooks・gutenberg・aozora・archive・owned |
| pid・url | NDL の PID、または取得元の URL |
| ndl_access・ndl_checked_at | NDL の資料は、公開範囲の表示と、それを見た日。使えるのは `internet_pd`（インターネット公開（保護期間満了））だけ |
| holder_allied | 1941年12月8日の権利者（出版社など）が連合国籍か。日本の出版社なら no。空は「不明」として厳しく扱う |
| tradition・based_on | 注の流れ（古注・新注・徂徠 など）と、元にした資料の ref_id（`;` 区切り）。同じ流れの資料が2つ合っても、別々に確かめたことにはならない |
| credit | 画面と説明欄に出す出典表記 |
| reviewed_* | 判定が NEEDS_REVIEW のとき、人が確かめた結果（下の 3） |

### 2. 関わった人を全員書く（config/ref_people.csv）

- 1人1行。著者・編者・編纂・校訂・訓読・訓点・注釈・講述・筆録・監修・序文・解説・増補・訳者・挿絵の全員です（role は author・editor・compiler・reviser・kundoku・kunten・annotator・lecturer・recorder・supervisor・preface・commentary・supplement・translator・illustrator）。
- 奥付と序文・解説を見て書き出し、没年は Web NDL Authorities などで確かめて、death_source に URL を書きます。紀元前は負の数（孔子なら -479）。名前の分からない人は「（不明）」と書き、没年を空にします（判定は UNKNOWN になります）。
- country が「日本」なら連合国籍ではないとします。外国の人は allied に yes・no を書きます（空は「不明」）。
- Standard Ebooks が足した手入れは CC0 なので、人には入れません。元の訳者と原著者を入れます。

### 3. 判定を見る

```sh
uv run koten ref check
```

- 1冊ずつ、使えるか（PD_JP）と理由を出します。書き込みはしません。
- いちばん厳しい結果を採ります：関わった人全員の没年（1968年以降の没者がいれば保護中）、連合国籍か国籍不明で1955年以降の没者（確認へ）、団体名義（確認へ）、1968年以降の版（確認へ）、NDL の公開範囲。
- NEEDS_REVIEW になった資料は、確かめてから ref_works.csv に次を書きます。
  - reviewed_license：PD_JP（使える）か COPYRIGHTED（使えない）
  - reviewed_hash：`ref check` が出す「確認の印」（8字）。確かめた理由と結び付けるためです。あとで台帳が変わり、確認が要る理由が変わると（たとえば注釈者を足して戦時加算の確認が増えると）、前の確認は使われず NEEDS_REVIEW に戻ります。新しい理由を確かめ直して、印を書き直します
  - reviewed_by・reviewed_at・review_note（何を見て決めたか）
- UNKNOWN と COPYRIGHTED は、人の確認では使えるようにできません。データを直して判定し直します。
- NDL の資料（pid・ndl_access・ndl_checked_at・NDL の URL のどれかがある行）は、source を ndl にします。そうしないと止まります（公開範囲の判定を飛ばさないため）。

### 4. 本文を書き起こす

**時代の解釈（config/renderings.csv）**

| 列 | 書くこと |
|---|---|
| rendering_id | `I-` で始まる ID（例：`I-kanbuntaikei-lunyu-1.1`） |
| passage_key・passage_to | 一節の番号（config/canon.yaml の付け方。論語の学而第一の第1章は `lunyu:1.1`）。注が何章かをまとめて扱うときは passage_to に終わりの番号 |
| ref_id・role | 台帳の資料と、役割（original・kundoku・translation・commentary） |
| text | 資料のままの本文 |
| display_text | 旧字を新字に直すなど、表記を改めて画面に出すときだけ |
| reading | 読み上げの読み（かなだけ）。日本語の本文には必須。文語やカタカナ書きは、VOICEVOX がそのままでは読めないため |
| locator | 資料の中の場所。NDL の資料は「コマ12」のようにコマ番号を入れる |
| status | transcribed（書き起こした）か verified（画像と照らし合わせた）。台本で使えるのは verified だけ |
| checked_by・checked_at | verified にした人と日 |

**昔の辞書（config/dict_entries.csv）**

- entry_id は `J-` で始めます。headword は今の表記の見出し語（例：普通）、headword_kana は辞書の見出しのかな、sense は語義番号です。
- そのほかの列は renderings.csv と同じです。

### 5. SSD に入れて読む

```sh
uv run koten ref build
uv run koten ref show --word 普通
uv run koten ref show --passage lunyu:1.1
```

- 1行でもおかしければ、1件も入れ替えません。使えない資料の本文を書いた行があっても止まります（R2）。
- HDD（SD カード）が無くても動きます。そのときは、取り込んだ古い英訳は SSD にあるもの（使える資料の分）を残します。
- `ref show` は verified だけを出します。確かめ中のものも見るときは `--all` を付けます。
- 台帳を厳しくしたら（関わった人を足した、NDL の公開範囲が違ったなど）、すぐに `ref build` をしてください。台本が読むのは SSD なので、作り直すまでは前の判定のままです。
  - `ref build` は、使えなくなった資料を、ほかの行に問題があって止まるときも先に SSD で使えなくし、本文を外します。
  - `ref check` は、SSD でまだ使える扱いの資料があれば知らせます。

### 6. 先人の古典の本文を照らす（docs/senjin.md）

先人の台帳の古典の行（era が classic）の、行いの文が出典に書いてあるかは、カードの「出典を開く」（source_url）から青空文庫のページ（徒然草など）を開いて、スマホでも Mac でも確かめます。

- `ref show --passage tsurezure:52` は、この確かめには使えません。出るのは、上の 4・5 で renderings.csv に書き起こし、verified にして `ref build` した時代の解釈だけです。徒然草の解釈はまだ無いので、何も出ません。青空文庫の本文を HDD から出すコマンドはありません。
- 回の中で原文や訳を読ませられるのは、先人の行の interp_id（確かめ済みの renderings.csv の行）を通したものだけです。原文を回で読ませたいときは、先にその一節を 4・5 で書き起こして `ref build` をします。
- 一節の番号（`tsurezure:52` など）は、下書きの passage_id と同じ config/canon.yaml の付け方です。
- 確かめたら、スマホのカードで確かめた印を付けます。

## 国会図書館（NDL）の資料

方針（利用者）：NDL の資料は継続的には取りません。使う資料を一度にまとめて取り、そのあとは HDD の写しだけを使います。

### 公開範囲の確かめ方

- **画面で見る（必須）**：dl.ndl.go.jp/pid/（PID）を開き、画面の「公開範囲」が「インターネット公開（保護期間満了）」かを見ます。
  - 巻が分かれた資料（言海・漢文大系など）は、巻ごと（PID ごと）に見ます。巻によって公開範囲が違うことがあります。
  - 使うコマの画像も表示して見ます。資料全体が保護期間満了でも、中の画像に別の公開範囲が混じることがあると、NDL が案内しています。
  - 見た日を ref_works.csv の ndl_checked_at に、結果を ndl_access に書きます（internet_pd・internet_saitei・internet_kyodaku・kojin・kannai）。
- **機械でも確かめる**：`koten ref ndl-snapshot` が、IIIF のマニフェストにある公開範囲（Access Restrictions）を読みます。
  - 「PDM」か「インターネット公開（保護期間満了）」でなければ、画像は取りません。
  - 台帳の ndl_access と食い違うと、`ref build` が止まります。
- **公開の前にもう一度**：公開範囲は、あとから変わることがあります。動画を公開する前に、使うコマを人が画面でもう一度見ます。画面で見るのは API での取得ではないので、「継続的に取らない」方針とぶつかりません。
- このクラウドの環境からは、NDL のサイトにつながりません（ネットワークの設定で止められている）。Claude に確かめさせるには、環境の設定（Network access）で dl.ndl.go.jp・www.ndl.go.jp・lab.ndl.go.jp を許可します。手順は https://code.claude.com/docs/en/cloud-environments#network-access にあります。許可しても、最後の確認は人が画面で行います。

### 一度だけまとめて取る

```sh
uv run koten ref ndl-snapshot --ref R-genkai-v4 --koma all
```

- R-genkai-v4 は例です。台帳に書いた ref_id にしてください。
- 一度だけまとめて取る使い方は「継続的な利用」に当たらないと判断し、取得できるようにしてあります（D-003）。止めるときは settings.toml の `[ndl] fetch_enabled` を false にします。IIIF の「APIの利用について」（dl.ndl.go.jp/ja/help_iiif）の本文はまだ読めていないので、Mac のブラウザで一度目を通しておくと安心です。
- 動き：
  - マニフェストを1回取り、公開範囲を確かめます。
  - 指定したコマの画像を、1件ずつ3秒あけて取ります（net.py。国会図書館のホストは3秒）。
  - 403 が出たら止めます。続けて取ると止められた記録があるためです。しばらく待って同じコマンドを打つと、続きから取ります（取ったコマは取り直しません）。
- 取ったものと日時は、HDD の raw/ndl/（PID）/ に置きます（snapshot.json・manifest.json・images/）。
- `--koma` は 1-20,35 のように指定します。all で全部のコマです。省くとマニフェストだけを取ります。
- 量の目安：原寸の画像は1コマ約1.5MB です。1000コマで約1.5GB・約50分です。「一気に」は、速く並べて取ることではなく、間をあけて一度で取り終えることです。

### 出典の書き方（案。NDL の決まった書式は見つかっていない）

- 「出典：国立国会図書館デジタルコレクション『言海』第4冊（1891）https://dl.ndl.go.jp/pid/（PID） コマ12（切り抜き・書き起こし）」のように書きます。
- 映している画面の中に出します。
- 切り抜きや書き起こし、表記を改めたなど、手を加えたことも書きます。
- NDL が作った・保証したように見せません。

## 古い英訳（Standard Ebooks）を取る

いま取れるのは、George Long 訳『自省録』と James Legge 訳『論語』です（config/sources.yaml の standardebooks）。

1. 台帳に書きます（ref_works.csv に1行ずつ、ref_people.csv に原著者と訳者）。没年は自分で確かめて death_source を書きます。

   | ref_id | source_class | kind | title | pub_year | lang | source | holder_allied | credit |
   |---|---|---|---|---|---|---|---|---|
   | R-long-meditations | S2 | translation | Meditations | （下の注） | en | standardebooks | （確かめて） | George Long 訳『自省録』（Standard Ebooks 版） |
   | R-legge-analects | S2 | translation | The Analects | （下の注） | en | standardebooks | （確かめて） | James Legge 訳『論語』（Standard Ebooks 版） |

   - 使う前に、版の巻末の記録（colophon。リポジトリの src/epub/text/colophon.xhtml）で、元の本文が Project Gutenberg か影印（スキャン）であることを確かめます。Wikisource や Perseus が元の版は使いません（D-020）。確かめたことは review_note に書きます。
   - pub_year は「使う版」の年です。Standard Ebooks の版（colophon の年）を書くと、1968年以降の版なので NEEDS_REVIEW になります。Standard Ebooks の手入れが CC0 であることを確かめたら、reviewed_license に PD_JP、reviewed_hash に確認の印、review_note に理由を書きます。first_pub_year には訳が最初に出た年を書きます。
   - 人：原著者（マルクス・アウレリウス、孔子）と訳者（Long、Legge）。外国の人なので allied に yes か no を書きます。
2. 取って分けます。

   ```sh
   uv run koten ref check
   uv run koten ref fetch
   uv run koten ref build
   uv run koten ref show --passage lunyu:1.1 --all
   ```

   - `ref fetch` は、台帳で使える（PD_JP）と判定された資料だけを取ります。GitHub の raw ファイル（content.opf と本文）を net.py で1秒1件ずつ取り、HDD の raw/standardebooks/ に置きます。分けた本文は HDD の clean/ref/<ref_id>.parquet です。
   - 論語は Legge の章立て（chapter-篇-章）のまま `lunyu:篇.章` にします（499章）。
   - 『自省録』は、Standard Ebooks 版に節の番号が無く、段落と節が一致しません（第11巻は段落55・節39など）。節の番号を作らないよう、`meditations:巻.p段落`（例 `meditations:2.p1`）にします（505段落）。引用（blockquote）とそれをつなぐ短い段落は前の段落にまとめ、巻の終わりの場所の書き添え（「This in Carnuntum.」など）は除きます。節の番号は、番号のある版で人が確かめてから renderings.csv に書きます。
   - 取り込んだ本文の status は imported です。台本の引用には使わず、試訳（M8b）の材料にします。引用するときは、人が確かめて renderings.csv に verified で書きます。
   - 台帳で使えなくなった資料の、取り込んだ本文と原本は、次の `ref build` で消します（R2）。

## 手間の目安

- 資料1冊の権利の確認：30分〜2時間。2〜3割は UNKNOWN のまま残る見込みです。
- 辞書の見出し1つ（画像から書き起こし、読みを付ける）：10〜15分。
- 漢文の1章（白文と、PD の訓読・注1〜2種）：20〜40分。

## 台本で使う

- **昔の辞書の語釈**：悩みの文（一般化した悩み）に見出し語（2字以上）が出てくる、確かめ済み（verified）の語釈があれば、企画（`koten plan`）が「悩みの解像度を上げる」章に1つ付けます（古い辞書から。章の目安に20〜30秒を足す）。
- **時代の解釈**：一節と古典の対応はまだ自動ではないので、人が章に付けます。

  ```sh
  uv run koten ref attach --episode E20261101-01 --chapter ch2 --id I-kanbuntaikei-lunyu-1.1
  ```

  - 付けられるのは、確かめ済み（verified）で、台帳で使える資料のものだけです。外すときは `--remove` を付けます。
  - 台本ができた回に付けるときは `--force` を付け、そのあと `koten script --episode … --force` で作り直します。
- 台本では、本文は「」の中に記号だけを置き、同じ段落に出典の記号を置きます。差し込むと次のようになります。

  > 1891年（明治24年）の『言海』は、「普通」を「（語釈の本文）」と説明しています。

  - 出典の年は、取り込んだ刷りの刊行年です（Standard Ebooks など打ち直した電子版は、訳・著作が最初に出た年 first_pub_year）。1873年以降なら和暦を添えます。
  - 昔の説明は、その時代の説明として紹介します。今の意味・正しい意味とは言いません。
  - 「辞書では」「本来の意味」「語源」は、語釈・解釈の記号と同じ文のときだけ言えます。「本当の意味」「通説」「多くの学者」、今の辞書・訳注の名前（広辞苑など）、「明治の人は」のような言い方は G1 で止めます。
- 判定役（prompts/judge_v3.md）は、語釈・解釈の本文と出典を見て1文ずつ確かめます。語釈・解釈のせいで通らない章は、それを外して書き直します（「視聴の注意」に残ります）。
- `koten script --episode … --show` は、語釈・解釈を使った段落に【資料｜ID】を付け、最後に資料のままの本文・出典とコマ・表記を改めたか・読み上げの読みを並べます。
- NDL の資料の本文を使った回は、G6 で人の確認になります（画面のページ画像と照らし合わせる）。
- 企画のあとで本文が変わった・使えなくなった・確かめ中に戻った語釈・解釈も、人の確認になります。

## まだ無いもの（このあと）

- 古典の一節（論語の章など）を検索の候補にすること。今は、時代の解釈を人が章に付ける
- 試訳（M8b）：取り込んだ英訳（imported）を材料に、AI が下書きし、判定役と人が確かめる
- NDL からの OCR・画像の取得（M8a では人が画像から書き起こす）
- 画面の資料カード（資料のまま・出典・ページ画像）と、読み上げの読みの差し込み（M6）

## 青空文庫で没年が空の人（D-029）

青空文庫の作品CSVで、著者・訳者の没年が空の人は、次のどれかに当たれば満了とします（利用者の決まり）。どれにも当たらなければ判定不能で、本文を保存しません。

| 当たるとき | 例 | 台帳に書くか |
|---|---|---|
| 作品CSVの生年が1845年まで（1967年より後まで生きていない） | 菅原孝標女（1008年生まれ） | 要らない（自動） |
| その人の作品の初出・底本・親本の年が1900年より前（1900年より前に名前が出ている） | 明治の本が底本の作品 | 要らない（自動） |
| 1900年より前に名前が出ている（作品CSVに年が無い） | 紫式部（1008年。紫式部日記） | early の行を書く（紫式部は書いてある） |
| 没年が分かる | — | death の行を書く |
| 作者不詳で、作品（訳・版を含む）の初出・底本・親本の年が1967年まで | 尾崎士郎訳『平家物語』（親本1960）、実語教（底本1820） | 要らない（自動） |
| 作者不詳で、作品CSVに年が無い | — | anonymous の行を書く |

台帳（config/aozora_review.csv）の列：

| 列 | 書くこと |
|---|---|
| kind | death（没年）・early（1900年より前に名前が出ている）・anonymous（作者不詳の作品の公表の年） |
| name | 作品CSVの名前（姓名を空白なしで）。anonymous は 作者不詳 など |
| title | anonymous のときだけ。作品CSVの作品名（同じ作品名の巻・章すべてに効く）。death・early では空 |
| year | death は没年（はっきりしないときは遅いほうの年）、early は名前が出ている年（1900年より前）、anonymous は公表の年 |
| basis | 根拠（辞典・研究書の名前と項目・ページなど） |
| checked_by・checked_at | 確かめた人と日（2026-11-01 のように） |
| note | メモ（任意） |

例：

```csv
kind,name,title,year,basis,checked_by,checked_at,note
early,紫式部,,1008,『紫式部日記』（寛弘5年〔1008〕の記事）と『源氏物語』の作者,Claude（利用者の決まり D-029 で追加）,2026-10-29,
```

- 作者不詳の作品は、公表から数えます（著作権法52条）。1967年までの公表は満了、1968年からの公表は公表後70年まで保護中です。訳が公表されれば、元の作品も公表されたとみなします（4条4項）。
- 台帳は、没年が空か読めない人だけに効きます。作品CSVに年がある人は、台帳に書いても上書きしません。
- 訳者も同じ決まりで判定します（訳者の没年が空なら、上の表で決めます）。
- 行を消すと、元の判定に戻ります（次の `koten ingest aozora` で、使えなくなった作品の本文も消します）。
- 書いたら `uv run koten ingest aozora --dry-run` で「没年が空で判定不能」の人が減ったかを見ます。そのあと `uv run koten update --index` で取り直します。
