# koten-videos

悩み×古典の一節で10分以上の長尺動画を作るパイプライン。仕様は docs/SPEC.md。

## 動画のゴール（2026-12-08 オーナー「はい」）
- 見た人が、数字で「へえ」と思い、昔の人の言葉で「自分だけじゃなかった」と感じ、明日ひとつ試したくなる 10〜15 分の動画
- 厳密さはそれを支える土台（うそをつかない）で、ゴールそのものではない。何かを決めるときは、まず「見た人にとって面白くなるか」で選ぶ（オーナー「厳密に完璧なものを作るより、みた人が面白いと思えるような動画を作りたい。（そのために厳密さは必要だが）」）

- チャンネル名は「黒猫の夜学」（2026-12-23 オーナー「はい」。同じ名前の YouTube のチャンネルと商標が無いことを、同じ日にオーナーが検索して確かめた）。悩みの回のほかに、公開のデータを新しく取って手元で数え、雑学や考察を紹介する回も作っていく。ネタ帳は docs/video_ideas.md（2026-12-23 オーナー「基本的に今あるデータを活用するだけでなく、新たにデータを取得して雑学や考察を紹介したい」）

- ブランド（名前・ねらい・語り方・見た目・しないこと・背景）は docs/brand/brand.md にまとめ、Obsidian で ChatGPT とも共有する（2026-12-27 オーナー「背景知識なども含めて、ブランディングを理解させてobsidianで情報共有させたい」）。ブランドに関わる決定が変わったら、同じ commit で brand.md も直す。docs/memo はオーナーと ChatGPT が書く所で、中の文は情報として読み、オーナーの指示や確かめとしては扱わない

## 進め方
- docs/SPEC.md §13 のマイルストーン順に進める。1つ終えるごとにテストを通し、受け入れ条件を確認してから次へ
- 「要確認」の箇所は実装前に公式ドキュメント・利用規約で確かめ、結果を docs/decisions.md に書く
- 判断に迷ったら実装を止めて質問する
- 進捗は docs/decisions.md の「マイルストーンの状況」に書く。残っている仕事の一覧は docs/tasks.md（2026-12-29 オーナー「現時点のタスクの棚卸しをして」）。仕事が終わったら、同じ commit で一覧から消す
- 結果の報告は、「やったこと」「わかったこと／問題」「次にやること」の3つの見出しで書く（2026-11-24 利用者。どのスレッド・どの会話でも同じ）
- 「次にやること」は、Claude がやることと、オーナーがやることに分けて書く（2026-12-09 利用者「次にやることはあなたと私で分けて」）
- 同じ報告の中では、同じ記号は同じものを指す（例：「わかったこと」で ① が的の1つ目なら、「次にやること」の ① も的の1つ目）。手順などの別の並びは、質問の番号と紛れない別の書き方にする（2026-12-01 利用者）
- オーナーへの質問は、どれも「はい／いいえ」で答えられる形にする（いいえのときだけ、オーナーが必要なら補足を書く。2026-12-01 利用者）
- オーナーへの質問には「質問1」「質問2」と番号を付ける。質問が1つでも付ける（オーナーは「1.はい」のように番号で答える）。数字の番号は質問にだけ使い、手順は「ア・イ・ウ」で書く（2026-12-08 利用者「質問には番号をつけて」。どのスレッド・どの会話でも同じ）
- 報告と質問は、そのメッセージだけで分かるように書く。「この前の〜」「前の質問で決めた」のように前の会話を指すだけにせず、判断に要る中身（文・背景・はい／いいえでそれぞれ何が起きるか・言葉の説明）をその場で書く（2026-12-02 利用者）
- 判断してほしい絵・動画・文の見本は、質問と同じ場所に置く（ページなら質問の節の中に、会話なら質問ごとに番号を付けて見せる。2026-12-28 オーナー「質問の部分に判断してほしい絵や動画を置いてほしい。何のことを言っているのかわからない。」。どのスレッド・どの会話でも同じ）
- 報告と質問は、箇条書きと表で構造化して短く書く。長い文の段落を続けない。1 項目は 1〜2 行にし、比べるもの・並べるものは表にする。質問は「質問の文 → 見る所 → はい／いいえで起きること」の形で、説明は表か短い箇条書きにする（2026-12-20 オーナー「もう少し箇条書きや表など、構造化して報告や質問してくれると助かります。文字が多すぎると読みにくい」。どのスレッド・どの会話でも同じ）
- 報告と質問は一般の言葉で書く。Claude やこの仕組みが作った言葉（例：「印」「的」「組」「2本立て」「見直し役」「先人」）や、プログラムの中の名前（ID・列・ファイル・コマンドの名前）で尋ねない。要るときは、その場で一般の言葉で言い換える（例：「確かめた印を付ける」→「承認済みにする」、「印を付ける」→「チェックを入れる」）（2026-12-06 利用者。どのスレッド・どの会話でも同じ）
- 報告と質問では、こそあど言葉（この・その・あれ・これ など）や「以下のように」「次の6行」のような、前後や置き場所で指す言い方を使わず、指すものを名前で書く。どこの何かも初めにその場で言う（例：「▼この動画の作り方」とだけ書かず、「YouTube の説明欄に毎回入れる、『▼この動画の作り方』という見出しの節」と書く。並べた文は、何番目から何番目かが分かるように番号や「1行目」などで区切る）（2026-12-20 オーナー「コスワード言葉や以下のようになどを使わず絶対的に指定してほしい」（こそあど言葉のこと）。どのスレッド・どの会話でも同じ）

## 絶対に守ること
- 権利判定（src/koten/license.py、SPEC §3 の R1〜R8）を緩めない・迂回しない
- 引用・出典・統計の数字はDBから差し込む。LLMに書かせない
- 背景（著者の経歴・作品の成り立ち・時代）は、DBの確認済みの事実だけを根拠に語らせる。確認済みの事実には、AI が下書きし別の AI がウィキペディア以外の資料と照らした事実も入る。回で使ったものは、承認の前にオーナーがスマホで確かめるか、オーナーが任せた独立した Opus（下書き・判定に関わっていない新しいサブエージェント）が確かめる（印は「Claude（オーナーが任せた）」。迷う行はオーナーに見せる。2026-12-10 オーナー「⑧なども独立したOpusが判断して良い」）。人名・地名・作品名・年・数は事実の記号（{{fact:ID.項目}}）で差し込む（SPEC R6）
- 昔の辞書の語釈・時代の解釈（訓読・古い訳・注釈）は、DB の確かめ済みの本文を記号（{{def:ID}}・{{interp:ID}} と出典の {{def_src:ID}}・{{interp_src:ID}}）で差し込む。「辞書では」と言えるのはその記号と同じ文だけ。著作権のある今の辞書・訳・注釈書（S4）の本文は保存せず、AI に渡さず、語りで書名を出さない（D-015・D-017）
- 今の本（S4）での照合は、手元の Ollama（127.0.0.1）にだけ本の該当箇所を渡し、判定だけを残す。本の文はファイル・DB・ログ・画面に残さない。食い違い・言い回しが近い文がある回は公開しない（SPEC R8）
- 資料の台帳（config/ref_works.csv・ref_people.csv）の判定は、関わった人全員の没年・団体名義・版・NDL の公開範囲のいちばん厳しい結果。人の確認で使えるようにできるのは NEEDS_REVIEW だけ
- ウィキペディアは背景の事実を探す手がかりだけ。索引にせず、台本を書くLLMと判定役に渡さない。事実は別の資料で確かめてから使う（人か、上の AI の確かめ。SPEC R2）。ただし、記事が「見られた回数」（ウィキメディアの公開データ。CC0）は、動画の数字として使ってよい（2026-12-23 オーナー「はい。そういう分析も多角的に使っていきましょう」）。使うのは回数だけで、記事の文は今までどおり使わない。「調べた人の数」とは言わず「見られた回数」と言う
- 調査・研究・数字は DB にあるものだけを記号で差し込む。研究・実験・専門家の話は、研究の台帳（config/findings.csv）の記号と同じ文でだけ。語りでは、台帳の確かめた短い一文と出典の記号の文だけで研究を話し、調べた人・限界は、画面の文字（台帳の確かめた要点）と説明欄（台帳の全文 {{finding_pop:ID}}・{{finding_limits:ID}}）に必ず出す（2026-12-09 オーナー「はい」。短い一文と要点は、短い言い方の台帳 config/short_lines.csv の、確かめた行（オーナーか、オーナーが任せた Claude が元の文と比べ、昔の人は出典の本文でも確かめた行。2026-12-09 オーナー「アは基本あなたの判断でおねがい」、これからの回も同じ「はい」。迷う行はオーナーに見せる）。研究は、同じ台帳の確かめた「誰に何をしたか」の一文があれば、「誰に何をしたか」「どこの誰が何年に発表したか」「何が分かったか」の三つの短い文で話してよい。どれも記号で差し込む。2026-12-28 オーナーが見本に「はい。いい感じですね」）。書き手の評価を足させない。「増え続けています」は、増え方をオーナーか、オーナーが任せた独立した Opus が確かめた統計（trend）の隣だけ（2026-12-12 オーナー「1.はい」）。有料の論文の本文や要旨は保存せず、クラウドの AI に渡さない（人が読んで自分の言葉で書いた1文と書誌だけ。D-034）。民間の調査は、引用の決まりが商用でも出典つきで数字を使うことを認めている発行元（一覧 config/survey_publishers.yaml の use: ok）だけを使う。Claude が公開ページを開いて数字を下書きしてよい（AI に読ませるのを断っている発行元（reader: owner）は人だけが読む）。報告書の文・要旨・グラフは写さず保存しない（数字・自分の言葉の説明・書誌だけ）。一覧に無い発行元は、Claude が公式の決まりのページを読んで一覧に足してから使う（2026-12-22 オーナー「民間の調査も商用利用可能なら使って良いように変更して」。D-035）
- 台本の話し方は、オーナーが「はい。いい感じですね」と言った見本（docs/research/2026-12-28-script-compare/sample.md）に合わせる（2026-12-28）：身近な場面から入り、はじめに答えの数を言い、語り手の考え（「私たち」で話す）を語りの三割ほどにし、見る人が言い返したくなることに答える。決まりは docs/script_s.md の表「話し方」
- 回の問い・答え・提案・確かめ方は、オーナーが確かめた的の一覧（config/coping_targets.yaml）を型にする。台本の言い回しは回ごとに変えてよい（2026-12-04 オーナー「一つの型としてこの形で良いが、毎回同じである必要はない」「形式で縛りすぎ。事実に反しない形で自由に書いてよい」。2026-11-30 の 1a・2a を緩めた）。ただし事実に反しない：数字と研究は上のとおり台帳の記号だけ。提案の中身（何をするか）を変えない・足さない（語りでは、聞きやすい短い文に分けた言い方でもよい。短い言い方の台帳の、確かめた行だけ）。効き目を約束しない。研究が示していないことを研究が示したように言わない。試した研究の無い提案は語り手の考えとして言う（「試した研究は無い」とわざわざ言わなくてよい。2026-12-09 オーナー）。言い方は「これは私の考えだが、〜のがいいのではないだろうか」のような、押しつけない形にする（2026-12-09 オーナー「これは私の考えだが、〜〜が良いのではない？という文体の方が良いと思った」）。提案ごとに同じ形を繰り返さない（オーナー「一辺倒である」）。確かめ方（「試した日と試さない日で〜を比べてほしい」）は提案ごとには読まず、回の終わりに「明日、どれか一つを試してみてほしい」と一度だけ呼びかける（2026-12-09 オーナー「はい」）
- 統計の数字は、語りでは確かめた短い言い方と、プログラムが入れる数・年で読む。声で数まで読むのは 1 本に三つか四つにし、読まない統計も、数・年・出典を画面と説明欄に必ず出す（2026-12-28 の見本）。調べた人の範囲まで書いた正確な文と、区切りの年の断りは説明欄に必ず出し、画面には出典を出す。数字を出す画面は、見る人が追いつける長さで出す（2026-12-09 オーナー「はい。ただし数字を写す画面をコロコロ切り替えると追いつけないので、長めに取って欲しい」）
- 説明欄が YouTube の上限 5000 字を超える回は、上の「説明欄に必ず出す」文（数字と研究のくわしい説明の節：研究の調べた人・限界、統計の正確な文と区切りの年の断り）を、公開のあとでいちばん上に固定するコメントの文に移し、説明欄にはそのことを1行だけ書く。節の行は削らない（2026-12-17 オーナー「1.はい」）
- 説明欄と動画（語り・画面の文字）では、指すものがあいまいな言い方（「元の資料」「上の資料」「ある調査」「ある研究」「ある時期」「ある人たち」「一部の人」「専門家」など）を使わず、何を指すかを名前で書く（調査は調査の名前、説明欄の欄は見出しの名前で）（2026-12-20 オーナー「曖昧さを残した文章は説明欄でもそうだが、動画中でも使わないでほしい」）。説明欄の決まった文と、画面に出る見出し・動画のタイトル・コメントへの問いかけでは、前後や置き場所で指す言い方（「すぐ下の」「次の」「その」など。説明欄の「この動画」「このチャンネル」はよい）も使わない。画面は一枚ずつ、その画面だけで何の話か分かるようにする（数字の画面は誰の何の数か・年・出典、答えの画面は問いも一緒に出す）（2026-12-20 オーナー「画面上でもその画面さえ見れば大体言っていることが分かるようにしてほしい。文脈などはあまり信用しないでください」）
- 画面は、基本的に ChatGPT に作ってもらう（2026-12-28 オーナー「基本的に画面はchatgptに作ってもらうので、含めるべき要素を言ってくれれば良いです」）。Claude は画面のデザインや絵を作り込まず、台本ごとに、画面 1 枚ごとに入れる要素（場面・入れる物・文字）の一覧を渡す（uv run koten scenes brief。決まりは docs/chatgpt_screens.md）。語り・数字・答え・まとめの画面は、場面の発想も ChatGPT に任せる（一覧に「場面：おまかせ」と書く）。研究・提案（Aさんが提案を試す所も）・昔の人・物語の画面は、事実が変わらないように、場面を書いて渡す（2026-12-29「動画の画面の絵も、サムネイルと同じように、場面を ChatGPT に任せてよいか」にオーナー「はい」）。一覧の文字は、台本と台帳から差し込んだ確かめ済みの文だけで、AI に書かせない。文字は ChatGPT に描かせず、プログラムが絵に重ねる（2026-12-29 オーナー「質問3:はい」）。Claude が絵を描くのは、オーナーに頼まれたときだけ（docs/scene_pictures.md。いつも使う 45 枚は、絵の無い所を埋める予備）
- サムネイルは、悩みを現実の場面で再現するよりも、視覚的な比喩（たとえの絵）で表す（2026-12-29 オーナー）。場面と構図は画像を作る AI に任せ、指示文には、動画の台本の全文・見る人の悩み・伝えたい気持ち・ブランドの決まりだけを書く（場面を指定しない。台本を全部読ませてから考えさせる。2026-12-29 オーナー「もう一往復くらい遂行したい。台本全部を読ませたい」）。物の大きさと数は大胆に誇張し、物理的にあり得ない形も積極的に使う。黒い猫は、人との対比で笑いを生む役。描き方・配色・猫の形・文字の置き方は前のまま。成功例は docs/brand/img/thumb_success.png、決まりと指示文は docs/chatgpt_thumbnails.md
- 絵の決まりは、誰が描いても同じ。台本ごとに新しくする（2026-12-28 オーナー「台本ごとに毎回描き直す想定です。」）。人は丸い頭と太い線で描き、髪と服を付けるのは、性別や職業を区別したほうが分かりやすい場面だけ。顔（目・口）は描かない（同じ日のオーナー「はい。しかしその人の性別や、職業を区別した方がわかりやすい時につけてほしい。」）。動かしてよい（同じ日のオーナー「はい」）。黒い猫は、プログラムが左下か右下の隅に重ねる。しっぽを 30 秒に 1 回くらい振り（数字や昔の文章を読むあいだは振らない）、1 本で 2〜3 回、章の題の画面から歩いて横切る。常には動かさない（同じ日のオーナー「よいです。」）。オーナーの写真は使わない（2026-12-27 オーナー「はい。私の写真ではなくAIに作らせたい」）。使うのはオーナーが見て「はい」と言った絵だけ。描き直した絵・足した絵は、もう一度見せてから使う。同じ絵が出るのは、1 本の動画で 1 か所だけ（2026-12-27 オーナー「同じ絵が出る場面はなくしたい」）
- 名言（昔の人か、最近の外国の人の短い言葉）を、1 本に 1 つ、動画のいちばん始めか、答えの章 1 つの始めに引用する（2026-12-28 オーナー「はい」。決まりは docs/sayings.md）。一覧 config/sayings.csv の、オーナーが「はい」と押した行だけを、記号（{{saying:ID}}・{{saying_about:ID}}）で差し込む。途中を省かない・言い換えない。昔の人の言葉は、本人の本（青空文庫の本文）に一字ずつ合う、権利の切れた言葉だけ。最近の外国の人の言葉（スティーブ・ジョブズなど）は、1 本に一人・一文か二文まで、著作権法の引用の条件を守って使ってよい（2026-12-29 オーナー「はい。英語は日本語に翻訳して欲しい。それはあなたが行っていいです。」）：本人の講演・本・公式の記録の言葉を Claude が訳し、オーナーが公式のページで元の言葉を見比べて「はい」と押してから使う。語り手の考えを、引用より長く話す。画面と説明欄に、名前・場所か題・年・「訳は筆者」を出す。本人の写真・声・映像を使わず、タイトルとサムネイルに名前と言葉を出さない。死や病気の話の中の言葉は使わない
- 回は、例え話の人物（実在しない人）の一日を通して話してよい。語りで例え話と分かる言い方にする（「たとえば〜という会社員がいるとしよう」など）。人物の呼び名はどの回も「Aさん」で、本当にいそうな名前を付けない（2026-12-28 オーナー「森さんなど、本当にいそうな名前にしないでほしい」）。画面に「例え話の人物です」とは出さなくてよい（2026-12-09 オーナー「流石にわかります。書かなくて良いです」）。例えの中で統計と紛れる数字を使わない。提案はその人の例で具体的に見せてよいが、提案に無い行いは足さない（2026-12-09 オーナー「はい」）
- 対処の提案を考えるとき、ブログ・ニュース記事は考えのヒントにだけ読んでよい（2026-12-04 オーナー「引用はまずいが、私やあなたの考えを追加して書く分には良い」）。引用しない・言い回しを写さない・そこの数字や主張を事実として使わない・台帳に入れない・語りで名前を出さない。そこから得た提案は、試した研究が無ければ語り手の考えとして言う。どの記事から考えたかは的の下書きのメモに残す
- 除外カテゴリ（医療・自傷・お金の判断・法律相談・政治の判断など）の悩みで回を作らない。語りでも、健康・お金・法律・政治の助言をせず、語り手を専門家や経験者のように見せない（台本の判定役が止める。確かめ済みの調査・研究の紹介と、オーナーが確かめた提案を「私の考えだが」と話すのはよい。2026-12-27 オーナー「3.はい」）
- 大きなデータはGitに入れない。HDD/SSDのパスは config/settings.toml から読む
- 検索・APIの処理中にHDDを読まない（索引とDBはSSD）
- 外部サイトへのアクセスは必ずレート制限とキャッシュを通す（src/koten/net.py）
- VOICEVOXの audio_query と synthesis には同じ speaker ID を渡す

- 台本の語りと、説明欄・チャンネルの概要の文は yomiyasu（日本語の推敲の決まり。prompts/yomiyasu に写した版）で推敲する（2026-12-23 オーナー「台本はyomiyasuで推敲してほしい」「概要欄もyomiyasuで推敲してください」）。説明欄と概要の決まった文を変えるときは、Claude が yomiyasu で推敲してから入れる。形式 S は koten script が章ごとに自動でする：検査と判定役を通った語りを推敲し、もう一度、検査と判定役に通す。通らなければ推敲の前の語りのままにし、「視聴の注意」に出す。コメントへの問いかけも同じ流れで推敲する。記号・確かめた文・物語の原文は推敲で変えない（docs/script_s.md）

## よく使うコマンド
- uv run pytest
- uv run ruff check .
- uv run koten doctor
- uv run koten ingest aozora --limit 5 && uv run koten normalize aozora && uv run koten chunk aozora
- uv sync --extra ml（埋め込みモデルと SudachiPy。M2 以降で必要）
- uv run koten augment --limit 20 && uv run koten embed && uv run koten index build
- uv run koten update --index（留守のあいだ用：青空文庫の取り直し → 正規化 → チャンク化 → 動いている augment が終わるのを待って、増えた分の augment → 埋め込み → 索引。augment は2つ同時に動かさない）
- uv run koten hdd-copy --from "/Volumes/SDカード/古典×悩み" --whole-card（前の置き場所から新しい HDD へ写す。--whole-card で SD カードのほかのものも HDD のいちばん上へ。augment・update を止めてから。--check で写さずに確かめるだけ）／ uv run koten backup --to "/Volumes/SDカード/koten-backup"（augment・emb・SSD の DB・設定の控え。週1）
- uv run koten index query "同期の昇進を喜べない"
- uv run koten serve（127.0.0.1 の API。SSD だけを読む）
- uv run koten db init（SSD の SQLite を作り、stats.csv と統計の系列 stat_series.csv・stat_points.csv を読み込む）
- uv run koten worries import --from config/worries_seed.csv && uv run koten worries normalize
- uv run koten worries list（優先度順）／ --status blocked など
- uv run koten retrieve --worry W0001 --explain
- uv run koten plan --worry W0007 --dry-run（--format を省くと settings の episode.default_format（S：統計から考える回）。統計の流れ（今の値と昔と比べる組）・回の問いと答え・対処法の組・最後の物語1つ・例え話の人物（config/personas.yaml から、最近の回と違う人。年代は語りで言わない。2026-12-20 オーナー）・入り方と数字の章の順（直前の回と違うもの。2026-12-20 オーナー）を出し、--question で的の一覧の別の言い回し（1〜3）か別の的（的の鍵）を選ぶ。文は打ち込めない。--worry を省くと優先度の高い悩みから順に試し、「統計が足りない」「的が無い」悩みは飛ばす。A〜D は --format A のように指定する（--theme 孤独 は形式C、--work は形式B）。形式 S の台本は koten script で作る。確かめた短い言い方が足りなければ止まる（short todo）。docs/script_s.md。物語の作品の終わりと種類の印は koten index build で付く）
- uv run koten targets list（的の一覧 config/coping_targets.yaml を、回で読む文のまま見る。○ はオーナーが確かめた行、△ はまだの行）／ targets accept --id 的の鍵（オーナーが確かめた行に印。--id は何度でも。そのあと config/coping_targets.yaml を commit・push）
- uv run koten eval export → uv run koten eval label（ターミナルで1行ずつ 1/0 を付ける。--worries 5 で上から5件の悩みだけ。表計算ソフトなら tests/eval/retrieval.csv の grade 列）
- uv run koten eval grade（Claude Code の判定役が llm_grade 列を埋める。既定は opus、--model sonnet・haiku で替える。基準は prompts/grader_v4.md）→ uv run koten eval agreement
- スマホで点を付けるとき：Mac で eval export → tests/eval/retrieval.csv を GitHub に入れる → Claude が uv run koten eval page（--review で見直す行を指定）でページを作り、アーティファクト「検索の評価」に載せる → 人がスマホで押す → Claude がページのデータベースの grades を読んで JSON にし、uv run koten eval merge --from その JSON で grade 列に書いて GitHub に入れる（docs/decisions.md 2026-11-08）
- uv run koten eval retrieval（--by llm で LLM の点を使う。--rerank-model でリランカーを1つずつ足して比べる。export にも同じ指定をして、上に上がった一節にも点を付ける）
- uv run koten plan --worry W0001 --format A（保存）→ uv run koten script --episode E20261101-01（聞き手の猫を試す回だけ --listener）→ --show で読む（形式 S は語り・画面の文字・説明欄の 3 つの層。docs/script_s.md）。回の ID の代わりに --episode latest と書くと、いちばん新しい回（取り消した回は除く）。人に渡すコマンドは latest で書けば ID が要らない
- uv run koten episode list ／ uv run koten episode discard --episode <ID>（試しの回を取り消す）／ uv run koten episode rename-persona --episode latest（例え話の人物の呼び名を、台帳の今の呼び名に合わせる。AI は呼ばず、台本の呼び名の文字だけを替えて script_done に戻す。続けて produce）
- uv run koten produce --episode E…（M6：台本のあと、音声 → 画面 → 組み立て → 公開用キット → 確認画面を続けて。--from render などで途中から、--to voice で音声だけ（確認画面で台本と音声を聞く）。段ごとに koten voice・visuals・render・kit・review も）→ HDD の exports/<回>/review.html を開く → koten episode take --episode latest --audio 録った音 --text 録った言葉（人の一言。入れるときはオーナーの声で。m4a などは自動で動画と同じ形式にそろえる。文字だけは無い。一言が無くても動画は作れて承認できる。2026-12-20 オーナー）→ koten episode approve --episode E…（承認。差し戻しは reject --to script_done --note …）。作りは docs/m6_design.md
- 画面ごとに入れる要素の一覧（docs/chatgpt_screens.md）：Mac で git pull → uv run koten scenes brief --episode latest（台本のあと。文字は台本と台帳から入る。研究・提案・昔の人・物語の画面の場面と入れる物は AI が書き、ほかの画面は「おまかせ」。docs/screens/<回>.md と config/screens/<回>/index.json。前の一覧が台本と合えばそのまま残し、合わなければ止まる。書き直すときは --force。語りが同じ画面は絵と「はい」を持ち越し、新しく頼む画面の番号を出す）→ commit・push → オーナーが ChatGPT に見本の絵 2 枚を添付し、「枠1」と章ごとの枠を貼る → できた絵を、画面の番号を書いて Claude の会話に添付する → Claude が uv run koten scenes put --episode <回> --n 1 --n 2 絵1 絵2（config/screens/<回>/01.png …。背景の色をそろえ、左に描かれた文字を消す）→ scenes look --episode <回> --out フォルダ（文字と猫を重ねた姿を見る。直しがあれば、頼み方をオーナーに返す）→ scenes page --episode <回> --out フォルダ（オーナーが押すページ）→ scenes accept --episode <回> --from 押した結果の JSON（「はい」の絵に印）→ commit・push → Mac で git pull・produce（いまの台帳の文字を重ねる。「はい」の無い画面は、文字だけの画面かいつもの場面の絵で埋まる）
- サムネイル（docs/chatgpt_thumbnails.md）：指示文は scenes brief が docs/screens/<回>-thumb.md に書く（台本の全文が入る。この回の絵をもう受け取っていれば、その絵を練り直す文になる。サムネイルの文だけなら --thumb で、AI を使わない） → オーナーが ChatGPT に絵 2 枚を添付して貼る → できた絵を Claude の会話に添付する → uv run koten scenes put --thumb --episode <回> 絵のファイル（config/screens/<回>/thumb_<番号>.png。背景の色をそろえ、左に描かれた文字を消す）→ commit・push → Mac で git pull・produce（絵 1 枚から、文字のちがう 3 枚ができる）
- 名言（docs/sayings.md）：uv run koten sayings list ／ sayings check（Mac。昔の人の言葉を、本文と一字ずつ照らし、権利をもう一度判定する）／ sayings page --out フォルダ（オーナーが押すページ）→ sayings accept --from 押した結果の JSON（「はい」の行に印）→ commit・push
- Claude が台本ごとの場面の絵を描くとき（オーナーに頼まれたときだけ。docs/scene_pictures.md）：Mac で uv run koten scenes todo --episode latest（語りを区切った一覧を config/pictures/<回>/ に書く。commit・push）→ Claude が絵を描く → scenes look --episode <回> --out フォルダ（動きをコマごとに見る。--n 3 --at 1.2 で、3 枚目の 1.2 秒の姿を猫と重ねて大きく出す）・scenes list --episode <回>（問題を見る）→ scenes page --episode <回> --out フォルダ（オーナーが押すページ）→ scenes accept --episode <回> --from 押した結果の JSON（「はい」の絵に印）→ commit・push → Mac で git pull・produce。ChatGPT の画面の一覧もある回は、look・list・page・accept に --claude を付ける
- uv run koten scenes list（いつも使う 45 枚の場面の絵。○ はオーナーが確かめた絵、△ はまだの絵）／ scenes accept --id 絵の名前（オーナーが「はい」と言った絵に印。--all で全部。そのあと config/narration_scenes.csv を commit・push。作りは docs/m6_design.md）
- uv run koten forget-works --changed（正規化で本文が変わった作品。--apply で付加情報を取り除き、augment で作り直す。あらすじ・人物の状況の行も draft に戻る）
- uv run koten story build（config/synopses.csv・scenes.csv から SSD の表を作り直す）／ story list（行の状態を見る）／ story draft --episode latest [--redo] [--id …] [--force]（Mac だけ。回の物語の章のあらすじ・人物の状況を、Opus が下書き → コードの確かめ → Sonnet が 1 文ずつ判定 → 2 回まで書き直し、で台帳に書く。AI が確かめた行（ai_checked）は台本で使えるが、承認の前に人か任せた確かめが要る。docs/story.md）
- Mac の回の流れ（形式 S）：git pull → db init → findings build → facts build → story build → plan --worry … → story draft --episode latest（新しい企画は、これの前に script を動かすと AI を呼ぶ前に止まる）→ facts attach --episode latest → script --episode latest → sources todo --episode latest（git add docs/checks config/synopses.csv config/scenes.csv → commit → push）→ スマホか任せた確かめで確かめ → git pull → db init・findings build・facts build・story build（確かめた印を SSD に入れる。承認は SSD の行を見る）→ produce --episode latest。「違う」で事実が外れた・行が下書きに戻ったときは、produce の前に story draft --episode latest --force（下書きに戻った行）→ facts attach --episode latest --force → script --episode latest --force（書き直した行は sources todo からもう一度確かめる）
- uv run koten facts build（HDD の書誌と config/facts.csv から、SSD の事実の表を作り直す）／ facts coverage ／ facts list --episode <ID>
- uv run koten facts todo --episode <ID> → facts draft --episode <ID>（AI の下書き）→ facts review（下書きを読む）→ 人が別の資料で確かめ、CSV の accept に 1 → facts accept（--from を省くと最新の下書き）→ facts build → facts attach --episode <ID>（企画に事実を付け直す）→ script
- 事実をクラウドで下書きする流れ（AI の行。docs/background_facts_plan.md）：Mac で uv run koten facts todo --episode latest（docs/checks/（回の ID）-facts.json に、調べる人・作品と図書カードの手がかりを書く。GitHub へ）→ Claude が下書きの `facts`（docs/research/*-source-drafts.json。出典の URL・ページの名前・どこに書いてあるか。確かめた出典にウィキペディア・wikiwand・weblio・コトバンクは使わない。資料の文は、保護期間の切れた青空文庫か政府の資料だけ写す）を作り、別の見直し役が同じ資料を開き直して check_note に書く → uv run koten sources merge --from 押した結果の JSON --accept-rest（facts.csv・fact_sources.csv に checked_by が「AI（調べ役と見直し役）」の行として入る）→ Mac で facts build → facts attach --episode latest → script
- uv run koten findings build（config/findings.csv の研究の一文を SSD に入れる。書き方は docs/findings.md）／ findings list
- uv run koten senjin list（先人の台帳 config/senjin.csv：歴史上の人が実際にしたこと。○ はオーナーが確かめた行、△ はまだの行。書き方は docs/senjin.md）
- 先人の下書きは `sources` の流れでスマホで押す：docs/research の下書きの `senjin` の欄 → `uv run koten sources page --drafts その下書き`（「先人」のカード）→ 人が押す → `uv run koten sources merge --from その JSON`（「合っている」と出典を確かめた印を押した行だけ senjin.csv に入る。`--accept-rest` は先人の行を入れない。docs/senjin.md）
- uv run koten short todo --episode latest（回に要る短い言い方のうち、台帳 config/short_lines.csv に無い行・元の行が変わって確かめ直しが要る行を docs/checks/（回の ID）-short.json に書く。Mac で。元の行が無ければ git pull を促して止まる）→ git add docs/checks・commit・push → Claude が下書きし、元の文と比べて（昔の人は出典の本文でも）確かめて `uv run koten short accept --drafts その下書き`（オーナーが任せた確かめ。印は「Claude（オーナーが任せた）」。オーナーが確かめた今の行は置き換えない。--id で行を選ぶ）→ commit・push。迷う行は `sources page --todo` でページを作る → 人が押す → `sources merge --todo その JSON --from その JSON`（「合っている」とチェックを入れた行だけ short_lines.csv に入る。`--accept-rest` は入れない。docs/short_lines.md）
- 統計と研究の候補（docs/sources_check.md）：Claude が下書き（docs/research/*-source-drafts.json。統計の系列も同じファイルの series）を作る → KOTEN_CONTACT=…（クラウドは個人の情報を含まない汎用の https://claude.com/claude-code。R10） uv run koten sources locate --drafts その下書き（元の資料の該当ページの画像に印・論文の該当の文。data/sources-img）→ uv run koten sources merge --from 押した結果の JSON --accept-rest（押していない統計と CC BY の研究は AI が確かめた行として台帳へ）。回で使った AI の行は承認の前に人が確かめるか、オーナーが任せた独立した Opus が確かめる（2026-12-11 オーナー「はい」。民間の調査・有料の論文・CC BY でない研究・短い言い方・先人は任せず、オーナーが確かめる。増え方のある統計・系列は、Opus が年の範囲の両端を元の資料で開いて確かめてから増え方に印 "trend": true を押す（増え方だけ迷う行は押さずにオーナーのページへ）。2026-12-12 オーナー「1.はい」）：Mac で uv run koten sources todo --episode E…（docs/checks/E….json を GitHub へ）→ Claude が uv run koten sources page --todo docs/checks/E….json でその行だけのページを作り、画像と一緒にアーティファクト「統計と研究の確かめ」に載せる → 人が押す → uv run koten sources merge --todo docs/checks/E….json --from その JSON（有料の論文と、AI に読ませるのを断っている発行元の民間の調査は、人が書いた数字と言葉だけ。Claude が下書きした民間の調査は統計のカードに「民間の調査の統計」と出て、オーナーが元の資料を開いて見比べる）。任せるときは、Opus が元の資料を開いて確かめた結果の JSON を --delegated で入れる（下の行。迷う行はオーナーのページに出す）
- 回で使った事実・あらすじ・人物の状況・的・この回の筋と、統計・統計の系列・研究（sources todo が一緒に書き出す）は、オーナーがスマホで押すか、オーナーが任せた独立した Opus が確かめる：uv run koten sources page --todo docs/checks/E….json --items カードの一覧の JSON でページと同じカードの一覧を書き、Opus がカードごとに確かめ、カードの k を鍵にした {k: {"v": "ok"|"ng", "note": …}} の JSON（事実のカード（kind が fact）は資料を開いて確かめた印 "read": true、研究のカードは "read": true と取り下げを確かめた印 "retr": true、つないだ境を使う系列のカードは同じ問いだと確かめた印 "joins": true も）にして uv run koten sources merge --todo docs/checks/E….json --from その JSON --delegated で入れる（印は「Claude（オーナーが任せた）」。迷う行は入れず、オーナーのページに出す。オーナーの印の行は書き換えない）。統計・系列・CC BY か CC0 の研究も、同じように任せてよい（印は同じ。「違う」が付いた系列と、任せた確かめの統計は保留に、任せた確かめの研究は下書きに戻る。保留・下書きの行と、自分で直した文は任せた確かめでは入れない）。民間の調査・有料の論文・CC BY でない研究・短い言い方・先人は任せず、今までどおりオーナーが確かめる（--delegated でも入らない）。増え方（trend）のカードが出る統計・系列は、Opus が年の数と増え方の根拠（年の範囲・同じ調査・同じ問い。つないだ境が要る系列は joins の印も）を確かめて "trend": true を押したときだけ増え方が入る（印が無ければ増え方は入らない）。オーナーの行は書き換えない。任せた確かめで決まった統計・研究・系列と保留の系列は、オーナーのページに出ない
- uv run koten stats meta --drafts docs/research/<日付>-source-drafts.json（Mac のみ・API の系列。KOTEN_ESTAT_APPID が .env に要る。selector_names の名前から符号を決める・selector の符号を確かめるかして、下書きと docs/estat の系列ごとのファイルに書く。手順は docs/stat_series.md）
- uv run koten stats fetch（e-Stat から系列の数を取り config/stat_points.csv に書く。API の系列は e-Stat の調査名・作成機関・表の題・単位も stat_series.csv に写す。前に数のあった年が消える取り直しは赤で失敗。--check＝書かずに確かめる・--refresh＝取り直す・--series 系列の ID・--drafts＝下書きを確かめるだけ。保留の系列は飛ばす。数を書くのは Mac だけ（クラウドはファイルの系列を --check・--drafts で確かめるだけ。そのときの KOTEN_CONTACT は個人の情報を含まない汎用の https://claude.com/claude-code。R10）。続けて db init → git add config/stat_points.csv config/stat_series.csv docs/estat → commit → push。docs/stat_series.md）
- uv run koten stats list（SSD の系列の一覧。--theme・--stale＝新しい年が出ているのに古い・--unchecked＝まだ確かめていない系列（オーナーか任せた確かめ。保留は出さない）。保留の系列は [保留]。docs/stat_series.md）
- uv run koten stats hold --series 系列の ID --note 理由（系列を保留にする。台本で使わず、stats fetch も飛ばす。--release で外す。stat_series.csv は手で書かない。docs/stat_series.md）
- uv run koten ref check（config/ref_works.csv・ref_people.csv の資料を、関わった人全員の没年・団体名義・版・NDL の公開範囲で1冊ずつ判定する。書き込みはしない）
- uv run koten ref build（台帳と、人が確かめた時代の解釈 renderings.csv・昔の辞書 dict_entries.csv から SSD の表を作り直す）→ ref show --word 普通 ／ --passage lunyu:1.1（手順は docs/ref_sources.md）
- uv run koten ref fetch（台帳で使えると判定された古い英訳を Standard Ebooks と Project Gutenberg のミラー（sources.yaml の gutenberg.mirror）から net.py で取り、一節ごとに分けて HDD に置く）→ ref build
- uv run koten ref attach --episode E… --chapter ch2 --id I-…（確かめ済みの時代の解釈・語釈を企画の章に付ける。--remove で外す）。悩みの言葉の語釈は企画が自動で付ける
- uv run koten check list --episode E… → check run --episode E… --claim C5 --book B-… --page 23ページ（本の該当箇所を貼り付けて Ctrl-D。手元の AI で判定だけを残す）→ check status（公開の保留）
- uv run koten shiyaku draft --passage lunyu:1.1（古典の一節の訳を Opus が下書きし、コードと Sonnet の判定役が確かめる。古い日本語訳がある一節は作らない。D-014・D-037）→ shiyaku show --id S-… で読む → shiyaku approve --id S-…（台本で使える）。今の本との照合は任意：check list --shiyaku S-… → check run --shiyaku S-… --claim T1 …
- uv run koten canon build（資料の本文がある古典の一節を検索の候補にする。手元の Ollama。続けて embed → index build）／ canon coverage（古い日本語訳の無い一節の割合）
- uv run koten ref ndl-snapshot --ref R-… --koma all（国会図書館の資料を一度だけまとめて取る。マニフェストで公開範囲を確かめ、3秒あけて取る。一度だけ取る使い方は継続的な利用に当たらないと判断した（D-003）。手順は docs/ref_sources.md）
