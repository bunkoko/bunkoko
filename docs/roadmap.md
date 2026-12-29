# 今後やること（2026-10-29。4TB の HDD が届いたあとの版）

> 2026-10-29 の古い版。いまの残りの仕事は [tasks](tasks.md) にある。

- 決まっている順番は次のとおりです（D-016）。
  1. M8a（時代の解釈と昔の辞書）を受け入れる
  2. M8b（試訳）
  3. M8c（今の意味）
  4. M6（1本を手で通す）
  5. M7（n8n）
  6. M9（振り返り）
- 進み具合は docs/decisions.md の「マイルストーンの状況」に書きます。
- このページは、誰が何をするかの一覧です。判断の中身と根拠は docs/decisions.md、調べの全文は docs/research/ にあります。

## 0. 今すぐ：SD カードの中身を全部 HDD へ移して、HDD で始める（D-031・D-033）

新しい HDD は `/Volumes/HD-NRLD-A` です。SD カードの中身を、次のように写します。SD カードの中身は、写したあとも消さずに残します（片付けるのは、HDD で問題なく動いたのを確かめてから。下の 8）。

| SD カード | HDD |
|---|---|
| 古典×悩み（koten のデータ） | koten（`/Volumes/HD-NRLD-A/koten`。日本語と × の無い名前にする。D-031） |
| ほかのもの全部 | いちばん上に、同じ名前・同じ並びで（空のフォルダ・リンクも。ファイルとフォルダのタグなどの付帯情報、更新日・作成日もいっしょに写ります） |
| ゴミ箱の中身、Mac と Windows の管理用のもの（.Spotlight-V100 など）、`._` で始まるファイル、.DS_Store、koten backup の控え（koten-backup） | 写さない |

1. 動いている augment と update を止めます。それぞれの窓で Ctrl-C を押します。ここまでの結果は保存され、あとで続きから再開します。

2. SD カードのゴミ箱を見ます。ゴミ箱の中身は写しません。Finder でゴミ箱を開き、SD カードから捨てたもので残したいものがあれば、右クリック →「戻す」で SD カードに戻します。

3. HDD の形式を確かめます。

   ```sh
   diskutil info /Volumes/HD-NRLD-A | grep -E "Personality|Read-Only"
   ```

   - 「File System Personality」が `APFS` か `Journaled HFS+` で、「Volume Read-Only」が `No` なら、4 へ進みます。
   - `NTFS`（買ったときの形式。Mac からは書き込めません）・`ExFAT`・`MS-DOS FAT32`、または NTFS 用の追加のソフトの名前（UFSD_NTFS など）なら、Mac 用に整えます。**HDD の中身は全部消えます**。
     - **先に SD カードを取り出します**。Finder の左の「SDカード」の横の ⏏ を押してから抜きます（間違えて SD カードを消さないため）。
     - `ls -la /Volumes/HD-NRLD-A` で、HDD に残したいものが入っていないことを確かめます。
     - 「ディスクユーティリティ」を開く →「表示」→「すべてのデバイスを表示」
     - 左の一覧の「外部」で、下に HD-NRLD-A がある装置のいちばん上の行を選ぶ（右に「4 TB」と出ることを確かめる）→「消去」
     - 名前：`HD-NRLD-A`（同じ名前にすると、場所が /Volumes/HD-NRLD-A のまま変わりません）、フォーマット：「APFS」（「暗号化」や「大文字/小文字を区別」の付かないもの）、方式：GUID パーティションマップ →「消去」
     - Time Machine に使うかを聞かれたら「使用しない」
     - 消し終えたら、上の diskutil のコマンドをもう一度打ち、`APFS` と `No` が出ることを確かめます。
   - 形式を確かめ忘れても、次の hdd-copy が写す前に形式を見て、合わなければ止まります。

4. SD カードを挿して（3 で取り出したときは挿し直して）、最新を取り込み、SD カードの中身を HDD へ写します。SD カードは挿したままにします。中身の量によって数時間かかります。

   ```sh
   cd /Users/bunkoko/koten
   git pull
   caffeinate -i uv run koten hdd-copy --from "/Volumes/SDカード/古典×悩み" --whole-card 2>&1 | tee -i -a ~/koten-hdd-copy.log
   ```

   - 始めに「数えています」と出ます。数分たってから、写すファイルの数と大きさ、SD カードのいちばん上にあるものの名前、HDD の空きが出て、そのまま写し始めます。並んでいるものが思っていたものと違うときは、Ctrl-C で止めて（SD カードの中身は変わりません）、その画面を Claude に貼ってください。
   - 最後に「前の置き場所（SD カード）はそのまま残します」と出れば終わりです。
   - 止まったときや「写せない」と出たときは、同じコマンドをもう一度打つと続きから写します。写し終えた分は、2回目からは「写し終えています」と出て、写さずに HDD にあるかだけを確かめます。それで大丈夫です。何度打っても同じファイルで止まるときは、その行を Claude に貼ってください。
   - 同じコマンドを2つの窓で同時に打たないでください（2つ目は「ほかの窓で hdd-copy が動いています」と出て止まります）。
   - Mac は電源につなぎ、ふたを開けたままにします。

5. 確かめます。HDD の行が `/Volumes/HD-NRLD-A/koten` で「OK」なら大丈夫です。

   ```sh
   cd /Users/bunkoko/koten
   uv run koten doctor
   ```

   - **これからは、SD カードに新しいものを入れたり、中のファイルを直したりしないでください**（HDD のほうを使います）。ほかのアプリ（写真の取り込みなど）が SD カードの場所を使っていたら、その設定を HDD の場所に変えます。

6. 止めた作業を、HDD で再開します（新しい窓で。数日かかります）。

   ```sh
   cd /Users/bunkoko/koten
   caffeinate -i uv run koten update --index 2>&1 | tee -i -a ~/koten-update.log
   ```

   - 有名な作家と古典の訳を足し、残りの augment（前の分と増えた分）→ 埋め込み → 索引まで、1つで進めます。
   - Mac は電源につなぎ、HDD をつないだまま、ふたを開けたままにします。
   - 進み具合は `tail -n 30 ~/koten-update.log` で見ます。
   - 6 と並べて、別の窓で、写真と BGM を HDD に移します（D-032。下の「写真と BGM を HDD に移す」）。

7. 控えを取ります（週1回。update が動いていても、別の窓で取れます）。

   ```sh
   cd /Users/bunkoko/koten
   uv run koten backup --to "/Volumes/SDカード/koten-backup"
   ```

   - augment・埋め込み（作り直しに日数がかかるもの）・自分の写真と BGM・SSD の DB・config の台帳を写します。2回目からは変わったものだけを写します。最後に「控えを … に取りました」と出れば終わりです。
   - SD カードには前の中身が残っているので、空きが足りないと、写す前に「空きが足りません」と出て止まります。そのときは、8 の片付けが済むまで、控えは取らずに進めます（SD カードの「古典×悩み」が、引っ越しの前の控えの代わりになります）。8 で「古典×悩み」を消したあとにこの表示が出たときは、SD カードのものは消さずに、その画面を Claude に貼ってください。
   - 控えは、HDD とは別のドライブに置きます（HDD の中を指すと止まります）。同じコマンドを2つの窓で同時に打つと、2つ目は止まります。
   - 「書き込めません」と出たら、SD カードの横の書き込み禁止のつまみ（LOCK）を確かめます。

8. SD カードを片付けます（HDD で1〜2週間問題なく動いたのを確かめてから）。
   1. SD カードのものが全部 HDD にもあるかを確かめます。最後に `--check` が付いているので、写さずに確かめるだけです（HDD で消したり直したりしたものを、SD カードの古いもので戻さないため）。HDD には何も書きません。ファイルが多いと数分かかります（1万ファイルごとに「確かめました」と出ます）。

      ```sh
      cd /Users/bunkoko/koten
      caffeinate -i uv run koten hdd-copy --from "/Volumes/SDカード/古典×悩み" --whole-card --check 2>&1 | tee -i -a ~/koten-hdd-copy.log
      ```

      最後に「前の置き場所（SD カード）はそのまま残します」と出たときだけ、次へ進みます。「HDD に無い」「HDD と違う」の行が出て止まったら、何も消さずに、その画面を Claude に貼ってください（HDD で消したり、名前を変えたり、直したりしたものも、この行に出ます）。
   2. まず、SD カードの「古典×悩み」フォルダだけを消します（控えのための空きができます）。Finder で SD カードを開き、「古典×悩み」を選んでから、option キーを押しながら「ファイル」メニューを開き「すぐに削除…」を選びます（⌥⌘⌫）。ゴミ箱は使いません（ゴミ箱を空にすると、Mac のほかの場所から捨てたものも消えます）。「koten-backup」は消しません。
      消したら、すぐに 7 のコマンドで控えを取り、最後に「控えを … に取りました」と出ることを確かめます（それまでは、augment と埋め込みが HDD にしかありません）。それでも「空きが足りません」と出たら、SD カードのほかのものは消さずに、その画面を Claude に貼ってください。
   3. SD カードのほかのもの（写真や書類など）は、入りきるなら SD カードにも残しておくのを勧めます。koten backup が写すのは koten のものだけです。SD カードから消すと HDD にしか無くなり、HDD が壊れると戻せません。消すときは、先に別のドライブかクラウドにも写してください。

### 写真と BGM を HDD に移す（D-032。4 が終わってから。6 と並べてかまいません）

置き場所は `/Volumes/HD-NRLD-A/koten/media/bg`（写真）と `/Volumes/HD-NRLD-A/koten/media/bgm`（BGM）です。settings.toml はもう書き換えてあります。

1. 最新を取り込み、HDD にフォルダを作ります。

   ```sh
   cd /Users/bunkoko/koten
   git pull
   mkdir -p /Volumes/HD-NRLD-A/koten/media/bg /Volumes/HD-NRLD-A/koten/media/bgm
   ls ~/Pictures/koten-bg ~/Music/koten-bgm
   ```

   - 最後のコマンドで、両方とも「No such file or directory」と出たら、移すものはありません。これで終わりです。

2. ある方を写します（無い方の行は打たなくてかまいません）。「ターミナルが…フォルダにアクセスしようとしています」と出たら「許可」を押します。

   ```sh
   ditto ~/Pictures/koten-bg /Volumes/HD-NRLD-A/koten/media/bg
   ditto ~/Music/koten-bgm /Volumes/HD-NRLD-A/koten/media/bgm
   ```

3. 数が合うかを確かめます。上と下の数が同じなら大丈夫です。

   ```sh
   find ~/Pictures/koten-bg -type f | wc -l
   find /Volumes/HD-NRLD-A/koten/media/bg -type f | wc -l
   find ~/Music/koten-bgm -type f | wc -l
   find /Volumes/HD-NRLD-A/koten/media/bgm -type f | wc -l
   ```

4. 元の写真と BGM（内蔵 SSD のもの）は、次に 7 の控えが「控えを … に取りました」で終わってから消します（それまでは、HDD のほかに写しがありません）。Finder でフォルダを選び、option キーを押しながら「ファイル」メニューを開き「すぐに削除…」（⌥⌘⌫）。ゴミ箱は使いません。
   - 7 の控えが「空きが足りません」で取れないあいだ（8 の片付けの前）は、元の写真と BGM は消さずに置いておきます。

- これからは、写真を HDD のこのフォルダに入れます。写真は動画の書き出し（M6）と `uv run koten episode visuals` だけが読みます。検索と API は読みません。音楽の曲は、手で入れずに `uv run koten music add` で入れます（docs/music.md）。

## 1. オーナーが Mac ですること（0 のあと、上から順に）

| # | すること | なぜ | 手順 |
|---|---|---|---|
| 1 | 資料の台帳を書く | 権利の判定の元。台帳で「使える」と判定された資料しか取れない | ref_works.csv・ref_people.csv に書き、`uv run koten ref check`。「要確認」を確かめたら、確認の印を reviewed_hash に写す。団体名義の辞書は1冊ずつ奥付を見る（D-018）。Long 訳『自省録』の review_note には、元の本文のこと（D-030）を書く。手順は docs/ref_sources.md |
| 2 | 国会図書館の資料の公開範囲を画面で見て、一度だけまとめて取る | 「インターネット公開（保護期間満了）」のものだけを使う（D-003） | dl.ndl.go.jp/pid/（PID）を巻ごとに開き、ref_works.csv の ndl_access・ndl_checked_at に書く → `uv run koten ref check` で「使える」を見る → `uv run koten ref ndl-snapshot --ref` のあとに台帳の ref_id を書き、`--koma all` を付けて取る。原寸のまま取ってよい（D-031） |
| 3 | 古い英訳を取る | 『自省録』『論語』の訳の材料と、時代の解釈 | 版の巻末の記録（colophon）で元の本文を確かめる（D-020・D-030）→ `uv run koten ref check` → `uv run koten ref fetch` → `uv run koten ref build` |
| 4 | 昔の辞書の語釈と、論語の訓読を書き起こす | M8a の受け入れ（3冊から10見出し、論語5章に2種以上） | 画像と照らし、dict_entries.csv・renderings.csv に verified で書く → `uv run koten ref build`。論語の白文も、同じページから一緒に起こす（D-020） |
| 5 | 照合用の Ollama を設定する | 本の文がクラウドや記録に出ないようにする | docs/check_guide.md の「Ollama の設定」 |
| 6 | 照合に使う本を台帳に書き、1回試す | ②（判定だけを残す）が使えるかを確かめる | ref_books.csv に書く → `uv run koten ref build` → `uv run koten episode list` で台本のある回の ID を見る → `uv run koten check list --episode` のあとにその ID を書く → `check run`（docs/check_guide.md） |
| 7 | 背景の事実の下書きを確かめる | M5b の残り | `uv run koten facts review` → 別の資料で確かめて accept に 1 → `uv run koten facts accept` → `uv run koten facts build` |
| 8 | 検索の評価の点を付け、リランカーを試す（D-010） | M4 の残りとリランカーの比べ。update（0 の6）が終わってから | 下の「リランカーを試すコマンド」 |
| 9 | 写真が何枚足りないかを見る | 資料の画像をどれだけ足すかを決める（D-028） | `uv run koten episode visuals` |
| 10 | まだ判定不能の古典を見る（D-029） | 没年が空でも、1900年より前に名前が出ている人・1967年までに出た作者不詳の作品は自動で使える | `uv run koten ingest aozora --dry-run` の「没年が空で判定不能」に残った人だけ、config/aozora_review.csv に書く（docs/ref_sources.md）→ `uv run koten update --index` |
| 11 | HDD の使った量を測る（任意） | D-006（テキスト類の容量）を記録する | `du -sh /Volumes/HD-NRLD-A/koten/*` の結果を Claude に貼る |

### リランカーを試すコマンド（#8）

内蔵 SSD の空きが少ないので、試すモデル（3つで約4GB）は HDD に落とします（HF_HOME）。

1. 評価セットを書き出す。候補のリランカーが上に上げた一節も入れる

   ```sh
   HF_HOME=/Volumes/HD-NRLD-A/hf-cache uv run koten eval export --rerank-model hotchpotch/japanese-reranker-small-v2 --rerank-model cl-nagoya/ruri-v3-reranker-310m --rerank-model BAAI/bge-reranker-v2-m3
   ```

2. tests/eval/retrieval.csv の grade 列に、合う 1・合わない 0 を付ける。grader（Claude の Haiku）にも付けさせる

   ```sh
   uv run koten eval grade
   uv run koten eval agreement
   ```

3. 比べる（LLM の点で見るときは `--by llm` を付ける）

   ```sh
   HF_HOME=/Volumes/HD-NRLD-A/hf-cache uv run koten eval retrieval --rerank-model hotchpotch/japanese-reranker-small-v2 --rerank-model cl-nagoya/ruri-v3-reranker-310m --rerank-model BAAI/bge-reranker-v2-m3
   ```

- 「点の無い一節」（unjudged）がほぼ0の行どうしで比べます。0でなければ、手順1〜2をやり直します（前に付けた点は残ります）。
- いちばん良いモデルを settings.toml の [rerank] model に書くと、本番の検索で使います。本番用のモデルは内蔵 SSD に置きます（検索は HDD を読まない決まりのため）。書いたあと、HF_HOME を付けずに次を1回動かすと、内蔵 SSD に落とします。

   ```sh
   uv run koten retrieve --worry W0001 --explain
   ```

あると助かること（任意）：

- このクラウド環境のネットワーク設定で、次のホストを許可してください。Claude が規約やモデルカードの原文を、ここから読めるようになります。
  - 国会図書館：dl.ndl.go.jp・www.ndl.go.jp・lab.ndl.go.jp
  - 資料の画像（D-028）：colbase.nich.go.jp・kokusho.nijl.ac.jp・www.metmuseum.org・www.artic.edu
  - リランカー（D-010）：huggingface.co
  - アフィリエイト（D-027）：support.google.com・affiliate.amazon.co.jp・www.caa.go.jp
  - 青空文庫（D-025・D-029）：www.aozora.gr.jp
  - 手順：https://code.claude.com/docs/en/cloud-environments#network-access

## 2. 開発（Claude）がすること

### M8a の受け入れ（オーナーの資料がそろったら）

- オーナーの資料で企画と台本を作り、語釈・解釈の入った回が G1〜G6 を通るかを確かめます。
- `ref ndl-snapshot` を本物の NDL で試した結果を見ます（マニフェストの公開範囲の値が、調べた記録どおりか）。

### M8b 試訳

- 古い日本語訳がある一節は、その訳を使います（D-014）。晶子訳『源氏物語』・尾崎士郎訳『平家物語』なども使えるようになりました（D-029）。
- 古典の一節（論語の章など）を検索の候補にし、一節と古典の対応を作ります。対応ができたら、古い訳が無い一節の割合を数えます（D-023 の見積もりの確かめ）。
- 自前の訳の流れ：AI の下書き → 機械の確かめ → 判定役（下書きと別の LLM。D-023）→ ②の照合（言い回しの近さも見る）→ 承認。
- 書き方：英訳から日本語にした文は元の訳の出典だけ（D-024）。漢文の白文からの自前の訳は「試訳」（R5）。日本の古文の自前の訳は「試訳」と書かない（D-023）。
- 『自省録』の節の番号は、番号のある版で人が確かめてから付けます。

### M8c 今の意味

- 自分たちの言葉で書いた1文（`{{gloss}}`）を作り、人が今の辞書2冊で確かめます。
- 日本語WordNet を下書きの材料として入れます（画面には出さない。D-022）。
- ndlngramdata（20.7GB。言葉の歴史の数字）を、net.py で流しながら保存する仕組みを足して一度だけ取ります（D-031）。
- 文化庁「国語に関する世論調査」の数字と、法令・政府の用語集も使います。

### M6 1本を手で通す

- 音声：VOICEVOX。語釈・解釈は人が確かめた読みで読み上げます。
- 画面：引用カード・統計グラフ・自分の写真・資料カード・事実カード。
  - 資料の画像（D-028）：権利に問題が無ければどこから取ってもよい。手は加えない。画像の台帳を作り、年齢制限につながりうる絵は印を付けて、確認画面で人が確かめてから出す。どこに使うかは、ここで動画の構成と一緒に決めます。
- 説明欄：出典、背景の出典、「参考にした本」（アフィリエイトのリンクと「（広告）」・Amazon の文言。D-027）。
- 中間ファイル（音声・画像）も HDD に残します（D-031）。
- そのほか：チャプター・字幕・サムネイル・確認画面。
- 公開の前の関門：G6 の人の確認、照合の保留が無いこと（`koten check status`）、NDL の公開範囲をもう一度見ること、G7（尺）。

### その後

- M7：n8n でつなぎます。
- M8d：論文。任意です。
- M9：コメントの取り込みと振り返り。公開10本ごとに、尺と視聴の要件（D-011）を見直します。
- 新しい形式「ことばを読む」：M8c のあとで1本試します（D-026）。

## 3. オーナーの判断

### 決まったこと（2026-10-29）

| ID | 決めたこと |
|---|---|
| D-003 | 国会図書館の資料は、使うものを一度だけまとめて取る（fetch_enabled = true） |
| D-010 | リランカーは、評価の点を付けてから比べる。まず試す |
| D-017 | 照合は②（判定だけを残す）。弁護士への相談は任意 |
| D-018 | 団体名義の古い辞書は、1冊ずつ人が奥付を見て確かめる |
| D-020 | Standard Ebooks は元が確かな版だけ。ほかの電子テキストは探す手がかりだけ |
| D-022 | 日本語WordNet は、画面に出さず、下書きの材料にだけ使う |
| D-023 | 日本の古文の自前の訳には「試訳」と書かない。別の LLM で意味を確かめる |
| D-024 | 英訳から日本語にした文は、元の訳の出典だけを書く |
| D-025 | 有名な作家の詩歌・小説を青空文庫から足す（`koten update`） |
| D-026 | 「ことばを読む」は M8c のあとで1本試す |
| D-027 | 説明欄にアフィリエイトのリンク（Amazon か楽天）。「（広告）」と Amazon の文言を書く |
| D-028 | 資料の画像は、権利に問題が無ければどこからでも。手は加えない。年齢制限につながりうる絵は人が確かめてから |
| D-029 | 作者不詳は1967年までに出たもの、没年が空の人は1900年より前に名前が出ていれば使う |
| D-030 | Long 訳『自省録』の Standard Ebooks 版を使う |
| D-031 | 4TB の HDD に移す。SD カードは控えに使う |
| D-032 | 自分の写真と BGM を HDD（/Volumes/HD-NRLD-A/koten/media/）に移し、koten backup で控えも取る |
| D-033 | SD カードの中身を全部 HDD（HD-NRLD-A）へ写す。koten のデータは /Volumes/HD-NRLD-A/koten |
| D-034 | 研究は脇役（主張の補強なら1回に何度でも。「〇〇大学の研究では」も可）。有料の論文は、書誌と人が書いた1文だけ（要旨も本文もクラウドの AI に渡さない）。研究の台帳を作った（docs/findings.md） |
| D-035 | 会社の調査も、引用の決まりを守って使う。統計の出典は元の資料。作り話の調査・研究・数字を止める検査を足した。「増え続けています」は、増え方を確かめた統計（stats.csv の trend）の隣でだけ |

### まだ決めること

#### D-036 説明欄の書き方（M6 を始めるときに決める）

- 手本（静かな退職の回）に合わせた並びと文言の案は、SPEC §8.11 と docs/research/2026-11-05-description-and-evidence.md にあります。つかみの1行目は冒頭のナレーションから、注意書きは決まった文から、ハッシュタグは人が書いた対応表から入れ、AI に新しく書かせない案です。
- 変えたい所があれば、M6 の前に言ってください。

#### D-028 の残り：画像をどこに使うか（M6 で決める）

- 資料画像カード（一節・背景の章）だけか、写真の足りない所の背景にも使うか、サムネイルにも使うか。

#### 外した作家を足すか（augment が終わってから）

- 小川未明（約480作品）・岡本綺堂・江戸川乱歩・吉川英治・山本周五郎・宮本百合子は、件数か悩みとの相性で外しました（D-025）。容量は問題でなくなったので、制約は augment の時間（1チャンク約5秒）だけです。今の update が終わって、1回の augment にかかる日数が見えてから決めます。

## 4. 確かめること（規約・資料）

| ID | 確かめること | 誰が | いつまでに |
|---|---|---|---|
| D-034 | 研究の台帳（config/findings.csv）に、使いたい研究を1行ずつ書く。本文の結果の節で確かめ、取り下げと追試を見る。候補は docs/research/2026-11-05-stat-source-candidates.md の7章 | オーナー（ブラウザ・図書館） | 研究を使いたい回の前 |
| D-035 | 統計の候補（docs/research/2026-11-05-stat-source-candidates.md）から使うものを選び、規約のページと数値を元の資料で確かめて stats.csv に足す | オーナー（ブラウザ） | 使う前 |
| D-035 | stats.csv の数値・発表日を元の資料で確かめ、出典を元の資料に差し替える（労働新聞3件 → 厚生労働省「令和7年 労働安全衛生調査（実態調査）」のページ、転載ページ1件 → 日本財団の資料）。55,614件が「いじめ・嫌がらせ」の件数か総数か、日本財団の 16% が元の資料では 15.6% か、学情の「7割超」も見る | オーナー（ブラウザ） | M6 まで |
| D-035 | 民間の調査の引用の決まり：使う発行元の公式の決まりを読み、config/survey_publishers.yaml に足す（2026-12-22 に 16 の発行元を書いた）。パーソルキャリア（doda）はサイトが自動の読み取りを断るので、使いたければオーナーがブラウザで読む。学情はまだ読んでいない（stats.csv の行は保留のまま） | Claude（読めないサイトはオーナー） | その調査を使う前 |
| D-036 | YouTube ヘルプ（チャプター 9884579・ハッシュタグ 6390658・説明欄 12948449・改変や合成のコンテンツ 14328491）。この環境からは開けない | オーナー（ブラウザ） | M6 まで |
| D-003 | NDL の IIIF の「APIの利用について」（dl.ndl.go.jp/ja/help_iiif）を一度読む | オーナー（ブラウザ） | 大きく取る前（任意） |
| D-029 | 台帳（config/aozora_review.csv）に書く年の根拠（辞典・研究書の項目とページ） | オーナー | 台帳に書くとき |
| D-027 | Amazon アソシエイトの運営規約（表示の文言）・楽天で YouTube が使えるか（認定SNS・短縮 URL）・YouTube のブランドコンテンツのヘルプ（アフィリエイトだけなら申告が要らないか） | オーナー（ブラウザ） | 最初にリンクを載せる前 |
| D-028 | 使う取り先ごとの規約のページと出典の書き方 | オーナー（ブラウザ）か、ホストを許可して Claude | その取り先の画像を使う前 |
| D-010 | 候補のモデルカードの license 行と base_model 行 | オーナー（ブラウザ）か、huggingface.co を許可して Claude | リランカーを入れる前 |
| D-022 | 日本語WordNet のクレジットの年の書き方 | どちらでも | WordNet を入れる前 |
| R4 | 戦時加算の国ごとの日数（文化庁の表） | どちらでも | 1955年の境界を見直すとき |
| D-002 | 青空文庫の「収録ファイルの取り扱い規準」 | 済み（2026-12-29 に Claude が読んだ） | — |
| D-007 | YouTube のチャプターの条件（各10秒以上か） | 済み（2026-12-29 に Claude が公式ページを読んだ） | — |
| D-004 | Project Gutenberg の名前を出典に書けるか | どちらでも | M8b まで |
| — | YouTube で、AI を使った内容の申告がこのチャンネルに要るか | オーナー（ブラウザ） | M6 まで |
| — | Mac の側の写しの残り方（ターミナルの復元・クリップボードの履歴） | オーナー | 照合を始める前（docs/check_guide.md） |
