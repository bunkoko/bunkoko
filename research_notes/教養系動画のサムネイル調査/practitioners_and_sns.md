# サムネイルの実務家・SNS・分析ツールの知見（クリックされるサムネ／パッケージング）

調べ方の注意（全節共通）：2026-12-20 に WebSearch で集めた。WebFetch はこのセッションのネットワーク設定で外部サイト（kamuitracker.com、www.markstudios.com）が名前解決できず開けなかったため、指示どおり迂回せず、以下の所見はすべて**検索結果の要約・抜粋のみ（snippet only）**に基づく。数字は検索エンジンの要約が本文から拾ったもので、表や条件の細部は確かめられていない。各行に [計測] ＝多数のサムネや実験から数えたデータ、[意見] ＝実務家の経験則・主張、を付けた。日付は記事・発表に書かれたもの。X の投稿日は検索結果に出ないため、投稿 ID から推定した年月を「（ID から推定）」と書いた。

追記（同日）：コーディネーターから「support.google.com と blog.youtube を許可した」と連絡があり、WebFetch で YouTube ヘルプ（answer/7628154 の英語版・日本語版）と YouTube 公式ブログを開き直した。30 秒待って 1 回やり直したが、どちらもまだ名前解決できず開けなかった（迂回はしていない）。そのため、公式の中身は WebSearch をこの 2 つのドメインに絞って得た検索要約（snippet only）で確かめ、【公式】と付けて問1・問3・問4・問5・問6 に足した。公式ページの本文そのものはまだ読めていない。

## 問1 有名なパッケージングの専門家・ツール会社は何を勧め、どんな根拠を挙げているか

### Takeaway
英語圏の第一線（Paddy Galloway、MrBeast 社内文書、Colin and Samir）は「動画を作る前にタイトルとサムネを一組で決める」「一瞬で分かる」「タイトルとサムネは補い合い、繰り返さない」「約束したものを中身で必ず果たす」で一致しているが、根拠は本人の現場経験で、公開データではない。ツール会社（vidIQ・1of10・Thumbnail Bench・TubeAI・日本の kamui tracker）は大量サンプルを出しているが、どれも自社製品の宣伝を兼ねる。

### Cited Findings
- [意見] Paddy Galloway（MrBeast などのコンサルタント）の X スレッド（2024-07 ごろ、ID から推定）：「19. サムネが『一瞥テスト（glance test）』に通るか確かめる――スクロール中の視聴者が見るのはミリ秒単位」「20. タイトルとサムネを一つとして見る。補い合っているか、矛盾・繰り返しになっていないか」。snippet only — [Paddy Galloway on X](https://x.com/PaddyG96/status/1811083499044044951)
- [意見] Galloway の助言の二次まとめ：サムネの言葉は 5 語未満、タイトルは 60 文字未満。単純さとわずかな誇張を好む。※二次まとめで、Galloway 本人の数字かは原文で未確認。snippet only — [Creatorpoint](https://creatorpoint.co/how-to-go-viral-on-youtube-paddy-galloway/)、[onlyhappynews](https://onlyhappynews.com/happy-studio/mr-beasts-secret-youtube-consultant-has-worked-on-50-billion-views-here-are-his-actual-rules/)
- [意見] Galloway はポッドキャストで、撮影前の企画段階でタイトルとサムネを作り込むことが成績を大きく左右し、魅力的なタイトルとサムネにできない企画は、良さそうでも捨てると語っている（要約）。snippet only — [Creator Science #152: Paddy Galloway](https://podcast.creatorscience.com/paddy-galloway/)
- [意見] Galloway の LinkedIn 投稿：バズった 4 本に共通するのは「一時停止した場面の続きを見たくてクリックする（click to unpause）」好奇心の仕掛け。アルゴリズムではなく人の心理に向けて作る、という立場。snippet only — [Paddy Galloway on LinkedIn](https://www.linkedin.com/posts/paddy-galloway-459b8913a_what-do-these-four-viral-youtube-videos-have-activity-7444402853705854978-IsL1)
- [意見] 第三者が Galloway の方法から作った手順書（GitHub）：先頭の企画に中身の違うタイトルを最低 10 本書き、それぞれに絵の案を組み合わせる。※Galloway 本人の文書ではない。snippet only — [getedgehq/skills](https://github.com/getedgehq/skills/blob/main/galloway-youtube-outlier-packaging/SKILL.md)
- [意見] MrBeast 社内向け文書「How to Succeed in MrBeast Production」（2024-09 に流出。報道は本物と広く扱うが、公式な真正確認はないと注記）：タイトルとサムネが視聴者の期待を決める／制作はそこから始める／クリックを取る強いタイトル・サムネは中身で約束を果たさなければならない／見る指標は CTR・平均視聴時間（AVD）・平均視聴率（AVP）の 3 つ／タイトル例として「I Spent」より「I Survived」の方が興味を引く。snippet only — [GIGAZINE (2024-09-17)](https://gigazine.net/gsc_news/en/20240917-mrbeast-youtube-production)、[Cybernews](https://cybernews.com/news/mrbeast-leaked-pdf-spills-secrets-how-to-be-successful-on-youtube/)、[Creator Handbook](https://www.creatorhandbook.net/leaked-document-allegedly-reveals-mrbeasts-secrets-to-youtube-success-the-key-takeaways/)、PDF の写し [website-files.com](https://cdn.prod.website-files.com/6623b7720b009050313e701c/66ede69453b7bbadcd2f05a8_How-To-Succeed-At-MrBeast-Production%20(2).pdf)
- [意見] Colin and Samir：第三者の解説スレッドによれば、先にタイトル（"Inside the mind of MKBHD"）を決め、そこからサムネの案が生まれた。※2022-01 ごろの投稿（ID から推定）で古い。snippet only — [Jay Alto on X](https://x.com/theJayAlto/status/1480971402932994048)
- [意見] Colin and Samir は YouTube 公式ブログで、タイトル・サムネの比較機能を「一つの案に全部を賭けずに済む」ものとして紹介。機能は最大 3 つのサムネ・3 つのタイトルを試し、視聴時間の割合で勝者を自動で選ぶ。snippet only — [YouTube Official Blog](https://blog.youtube/news-and-events/colin-samir-favorites-made-on-youtube/)
- [意見・【公式】] YouTube 公式ブログの Paddy Galloway インタビュー（Creator Insider。日付は snippet に無し）：サムネは公開の後でも変えられる数少ない要素なので、サムネのテストと改善に力を入れてきた。動画の中身の A/B（Video A/B）では両案の維持率のグラフが出るので、クリック率だけより多くが分かる。「指標の海の中では、作り手の得にならない数字に気を取られやすい。だから維持率のグラフに集中した。それが A/B テストの本当の学び」という趣旨の発言。※この発言を別の検索要約は YouTube の副社長 Amjad Hanif の注意としてまとめており、誰の発言かが食い違う（本文未読）。snippet only — [YouTube Blog: Paddy Galloway dives deep with us on Video A/B, Ask Studio…](https://blog.youtube/creator-and-artist-stories/creator-insider-paddy-galloway-youtube-ab-testing-ask-studio/)
- [意見・【公式】] YouTube 公式ブログの Chucky（MrBeast のチームでバズとパッケージングの責任者）インタビュー（2026-12 上旬ごろ。検索要約の「約 12 日前」から推定）：テストは「1,000 人の前に座って、その人たちが自分の動画を見るのを眺めるようなもの」。また「一度もクリックしていない人には作り手の顔を出さない方がよいのか、いつもクリックしている人には顔を出した方がよいのか」という問いを、まだ答えの出ていない問いとして挙げる。snippet only — [YouTube Blog: Chucky (MrBeast) on Dynamic Thumbnails, Video A/B…](https://blog.youtube/creator-and-artist-stories/chucky-mrbeast-dynamic-thumbnails-video-ab-youtube-algorithm/)
- [意見] vidIQ：最初はサムネだけのテストから始めることを勧める。タイトルとサムネを組で試すと最強の組は分かるが、どちらが効いたかは切り分けられない。snippet only — [vidIQ blog](https://vidiq.com/blog/post/youtube-launches-new-thumbnail-testing-tool/)
- [意見] 1of10（Head of Content の Nate Curtiss、2025-12 ごろ X、ID から推定）：「顔はサムネに効くか」への答えは「ジャンル・形式・顔の数による」。snippet only — [Nate Curtiss on X](https://x.com/natecurtiss_yt/status/2002796928048771483)
- [意見] kamui tracker（運営：株式会社エビリー。日本の YouTube 分析ツール会社）の共催セミナー告知：「クリック率は、中身と合わない“釣りサムネ”でも上がります」――クリックの後にファンが付くかを重視すべき、という立場。snippet only — [kamuitracker セミナー告知](https://kamuitracker.com/seminar/sem-stageon-thumbnail)
- [意見] 日本の YouTube マーケター（X）：「『釣りサムネ』は逆効果です。釣りサムネは視聴回数だけ稼げて視聴維持率が稼げないので伸びません」（2026-02 ごろ、ID から推定）。snippet only — [よしおか on X](https://x.com/r3vz8EgnRv92577/status/2023020199755362735)
- [意見] 日本のデザイナー（X、経歴 10 年と自称、2024-11 ごろ、ID から推定）：サムネで使うフォントはほぼ①ヒラギノ角ゴ（メインコピー。斜体・横幅 90% が好みの設定）②秀英明朝（上品な表現）③Best Deals Signature Typeface ④游ゴシック体。snippet only — [kats on X](https://x.com/katsedi10/status/1862418090459635986)
- [意見] TubeBuddy：比べられる規模の公開調査は見つからなかった。「TubeBuddy の分析で赤いサムネは青より CTR が 23% 高い」と書くブログはあるが、元の報告へのリンクが無く確かめられない。snippet only — [yt-thumbnail-downloader.org](https://yt-thumbnail-downloader.org/blog/analyzed-10000-youtube-thumbnails)、[Velio](https://velio.co/how-to-get-more-views-with-better-thumbnails-2)

### Inferences
- 英語圏の大物実務家の主張は、計測データではなく「大きなチャンネルを多数見た経験」に基づく。ただし「約束を果たす」「タイトルとサムネを一組で作る」「一瞬で分かる」は、問2・問3 の計測結果（見た目の小技では勝ち負けが分かれない、YouTube の比較機能は視聴時間で勝者を決める）と矛盾しない。
- 「動画を作る前にサムネを決める」は Galloway・MrBeast 文書・Colin and Samir の三者で共通。このチャンネルの流れ（悩み→統計→古典→明日の一つ）でも、企画の段階でサムネの言葉と数字を決めておく、という作り方は実務家の型に合う。
- 日本の分析ツール会社（kamui tracker）も英語圏と同じく「釣りはクリック率を上げるがファンにならない」と述べており、正直さの方針は「再生数を捨てる」選択ではなく、実務家が勧める方向と一致する。

### Gaps
- Paddy Galloway のニュースレター本文、Think Media、Spotter の公開調査・発言は今回見つけられなかった（検索で出てこなかった。Spotter・Think Media は追加検索をしていない）。
- MrBeast 文書のパッケージングの章の原文（PDF）は WebFetch が使えず読めていない。上の内容は報道の要約。
- 日本の有名な YouTube コンサルタント・サムネイルデザイナーの「名前の分かる」発言は、上の 3 件（よしおか、kats、kamui tracker）以外に確かめられなかった。

## 問2 多数のサムネを数えたツール会社の調査は、顔・表情・言葉の数・色・コントラスト・文字の有無・矢印・明るさについて何を見つけたか（標本数と時期）

### Takeaway
2025〜2026 年の大規模調査（50 万本超の動画、1 万〜200 万枚のサムネ）は、ほぼそろって「顔・明るさ・コントラスト・彩度・驚き顔は、伸びた動画とそうでない動画をほとんど分けない」と報告している。言葉は多くのサムネに入っており（中央値 4〜7 語）、教育ジャンルは他より言葉が多い。ただしどれも相関で、伸びた動画だけを見た標本が多く、調べた会社は自社ツールを売る立場にある。日本の視聴者を対象にした大規模調査は kamui tracker の 1 件だけだった。

### Cited Findings
- [計測] vidIQ「YouTube Thumbnail Study: 500 Breakout Thumbnails」：30 ジャンルの急伸した長尺動画 500 本（2026-06-30 までの 1 か月に公開）。顔 69%（急伸度の上位 50 本では 80%）、強い色のコントラスト 56%、顔かコントラストのどちらかか両方が 89%。文字が入るサムネ 72%、その中の言葉の数の中央値は 5 語。大げさな表情は約 5% だけ。vidIQ 自身が「伸びたサムネが何を使っていたかで、何が伸ばしたかではない」と注記。視聴者の言語・国は snippet に無し。※vidIQ は分析ツール会社。snippet only — [vidIQ study](https://vidiq.com/research/youtube-thumbnail-study/)
- [計測] Thumbnail Bench（AI でサムネを作る会社）の調査（2026-09-17 発表）：登録 10 万人以上の 1,043 チャンネルの最新動画のサムネ 11,223 枚、11 ジャンル、21 の特徴（顔の数・表情・言葉の数・色・矢印・画面写しなど）。少なくとも 1 つ顔があるのは 71%。いちばん大きい顔の表情は 無表情 35%・笑顔 32%・驚き 11%（「驚き顔は神話」が見出し）。言葉の数の中央値は 4 語、4 分の 1 は言葉なし。文字色は白 68%・黒 11%・黄 9%・赤 3%。36% のサムネは言葉の半分以上がタイトルと同じ。登録 200 万人超のチャンネルは 32% が文字なし（50 万人未満は 19%）、矢印や画面写しは半分の頻度。チャンネルごとにいちばん伸びたサムネと他を比べても「分ける小技は無い」：顔 72% 対 70%、明るさ・コントラスト・彩度の差は 1 ポイント以内。CTR は公開されないため 1 日あたり再生数で代用。教育ジャンルは言葉の数の中央値 6 語、言葉なし 16%。顔の大きさの効果は教育ジャンルで小さい。会社自身が「スコアと実際の CTR を結びつけた公開研究はどこにも無い」と書いている。snippet only — [GlobeNewswire 発表](https://www.globenewswire.com/news-release/2026/09/17/3364341/0/en/thumbnail-bench-publishes-study-of-11-223-youtube-thumbnails-the-shocked-face-is-a-myth.html)、[Thumbnail Bench study](https://thumbnailbench.com/resources/youtube-thumbnail-study-2026)、[Search Engine Land](https://searchengineland.com/youtube-creative-which-best-practices-hold-up-503722)、[Net Influencer](https://www.netinfluencer.com/youtube-thumbnail-study-of-100k-channels-finds-shocked-faces-on-just-1-in-10-covers/)
- [計測] Eden の調査（日付は snippet に無し、2026 年の記事と思われる）：8,691 チャンネルの長尺動画 507,478 本、そのうち 2,960 枚のサムネを画像分析。「急伸」＝チャンネルの普段の 2 倍以上。サムネの文字は平均約 7 語（よく言われる約 3 語より多い）。急伸サムネの文字の 62% は英字の全部大文字。顔は急伸 84.2% 対 その他 82.2%。明るさ・コントラスト・彩度に測れる差なし。助言として「サムネの文字は題名をもう一度言うのでなく、緊張を足す 2 行目のコピーとして扱う」。snippet only — [Eden Blog](https://eden.so/blog/what-makes-a-good-youtube-thumbnail/)、[Search Engine Land](https://searchengineland.com/youtube-creative-which-best-practices-hold-up-503722)
- [計測] 1of10（伸びた動画を探すツール会社。担当 Nate Curtiss）：2025 年の伸びた動画 約 30 万本（別のまとめでは 50,000 超のチャンネルの 323,000 本・合計 626 億回再生）。伸びた動画のサムネの 84% に文字があるが、文字のあるサムネは再生数の中央値が 19% 少ない。いちばん成績の良い組は「文字なし」か「10 文字未満で画像の 7% 未満」とのまとめもある。顔あり・顔なしは全体ではほぼ同じ。ジャンルで違い、金融は顔で +36%、ビジネスは −21%。ライフスタイル・美容は顔が効き、健康・フィットネス、映画・テレビは顔が逆効果。複数の顔は 1 つの顔より良い。娯楽の動画は教育の動画より再生数の中央値が約 44% 多い。※伸びた動画だけの標本で、相関。snippet only — [1of10 blog](https://1of10.com/blog/what-actually-makes-a-youtube-video-go-viral-in-2025/)、[1of10 best thumbnails](https://1of10.com/blog/best-youtube-thumbnails/)、[Search Engine Journal](https://www.searchenginejournal.com/do-faces-help-youtube-thumbnails-heres-what-the-data-says/563944/)、[Quasa まとめ](https://quasa.io/media/youtube-s-biggest-thumbnail-title-study-ever-323-000-videos-62-6-billion-views-and-the-brutal-truth-about-what-actually-gets-clicks)
- [計測] 1of10 の 2026 年の続報（X、2026-02 ごろ、ID から推定）：娯楽と教育の両方で「文字なし」がまた勝った、という要約。1of10 の別記事は、娯楽・ライフスタイル・ゲーム・リアクションでは文字なしのサムネが上位に出ていると書く。snippet only — [Richard the Youtube strategist on X](https://x.com/Richard_YTS/status/2024937612813701486)、[1of10 thumbnail trends 2026](https://1of10.com/blog/youtube-thumbnail-trends-2026/)
- [計測] TubeAI（AI ツール会社）の色の調査：3 分以上の長尺動画のサムネ 208 万枚（2025-06〜2026-02 公開）の色・明るさ・コントラストを測り、見出しは「いちばん良い単色は無い」。表は snippet に無し。自社データベースのチャンネルに限ると注記。snippet only — [TubeAI colors](https://tubeai.app/blog/youtube-thumbnails/best-colors-for-youtube-thumbnails)
- [計測・日本] kamui tracker（株式会社エビリー）：2026-06〜08 に公開された日本の動画 16,820 本のタイトル・サムネ画像・コメントを社内の AI で分析。「よく再生された動画」の半分近くは視聴者の反応が少なかった。差を分けていたのは「サムネの見た目ではなく、サムネとタイトルが『何を約束しているか』」。抽出条件（再生数の下限・ジャンル・CTR の出し方）は snippet で見えない。※分析ツール会社。本文ページは開けなかった。snippet only — [kamuitracker 1.7 万本調査（サイズの記事）](https://kamuitracker.com/blog/archives/23130)、[kamuitracker クリック率の目安](https://kamuitracker.com/blog/archives/21958)
- [計測・注意] 「顔のあるサムネは 38% 多く…」という有名な数字は、2014 年の Instagram 写真の「いいね」の研究で、YouTube のクリックの研究ではない。この記事は YouTube で顔によるクリックの上乗せを測った研究は見つからなかったと書く。snippet only（ページは開けなかった）— [Mark Studios](https://www.markstudios.com/research/video-thumbnail-and-ctr-statistics)
- [根拠の弱い数字] 次はどれも元データ・方法が示されておらず、使わない方がよい：顔ありの CTR 6.8% 対 顔なし 4.1%（1,000 枚、出典なし）、TubeAnalytics「感情のはっきりした顔 1 つで CTR +18〜32%」（方法未確認）、TubeBuddy「赤は青より +23%」（リンクなし）。snippet only — [CTRPilot](https://ctrpilot.com/blog/face-in-thumbnail-ctr)、[TubeAnalytics](https://www.tubeanalytics.net/resources/research/thumbnail-ctr-patterns-study-2026)、[yt-thumbnail-downloader.org](https://yt-thumbnail-downloader.org/blog/analyzed-10000-youtube-thumbnails)（「文字と背景のコントラスト 7:1 以上で CTR 6.5%、4:1 未満で 4.7%」という数字も検索要約に出たが、どのページの数字か特定できなかったので「Gaps」に回す）

### Inferences
- 顔なしは大きな不利ではなさそう：3 つの独立した大規模調査（Thumbnail Bench 72% 対 70%、Eden 84.2% 対 82.2%、1of10「全体でほぼ同じ」）がそろって、顔の有無が伸びた動画を分けないと示し、Thumbnail Bench は教育ジャンルでは顔の大きさの効果が小さいと書く。ただし対象は登録 10 万人以上や伸びた動画で、新しいチャンネルでの因果は分からない。
- 色・明るさ・コントラストは「勝ち負け」より「見分け（ブランド）」の材料にしてよい：明るさ・コントラスト・彩度が勝ち負けを分けないという結果（Thumbnail Bench、Eden）と、単色の正解は無いという結果（TubeAI）から、色はクリック率の最適化ではなく、チャンネルの見分けやすさで選ぶ余地が大きい。
- 言葉の数は「少ないほど良い」とは言い切れない：教育ジャンルは中央値 6 語で他より多い（Thumbnail Bench）。1of10 の「文字ありは −19%」は伸びた動画の中の相関で、娯楽中心の標本。数字一つと短い言葉、という作りは、どの調査とも矛盾しない。
- 驚き顔・大げさな表情は大きなチャンネルでも少数（驚き 11%、大げさな表情 約 5%）。正直さの方針と合う。
- 英語の言葉数（4〜7 語）を日本語の文字数にそのまま直すことはできない（下の問5 の日本語の目安を使う）。

### Gaps
- どの英語圏の調査も、対象の国・言語を snippet で示していない（多くは英語圏中心と思われるが未確認）。
- 日本語サムネを大量に数えた調査（文字数・縦書き・色と再生数の関係）は、kamui tracker のジャンル別レポート（料理・ファッション・ゲーム・美容）以外に見つからず、その中身も開けなかった。教養・解説ジャンルの日本の大規模調査は見つからなかった。
- 矢印・丸囲みの効果を測った数字は、Thumbnail Bench の「大きなチャンネルほど矢印・画面写しが半分」以外に見つからなかった。
- 実際の CTR（インプレッションのクリック率）と結びつけた大規模調査は無い（どれも再生数や 1 日あたり再生数で代用）。
- 「文字と背景のコントラスト 7:1 以上で CTR 6.5%、4:1 未満で 4.7%」という数字は検索要約に出たが、出典ページを特定できず、方法も分からない。

## 問3 公開された A/B テストの結果（YouTube「テストと比較」2024〜2026、外部ツール）：何が勝ち、どれだけ差が出たか。教育・自己啓発・顔出しなしの例はあるか

### Takeaway
YouTube の「テストと比較」はクリック率ではなく「視聴時間の割合」で勝者を決める（YouTube ヘルプが「クリック率などより総再生時間を優先する」と明記）ため、中身と合わない釣りサムネは勝ちにくい仕組みになっている。2026 年 12 月には、視聴者の層（初めての人か常連か等）ごとに違うサムネを出し続ける「ダイナミック サムネイル」も加わった。外から検出した 460 件のテストでは、元のサムネが残ったのが約半分で、「変えれば勝つ」わけではない。日本の公開事例は CTR が 2〜3 倍になった話が多いが、個人や販売会社の 1 本単位の報告で、教育・顔出しなしの比較テストの公開結果は見つからなかった。

### Cited Findings
- [事実（仕様）] 「テストと比較」：1 本の動画でサムネ最大 3 枚・タイトル最大 3 本（または組）を試せる。タイトルのテストは 2025 年に広がり、2025 年後半に世界の作り手へ。勝者は「インプレッションあたりの視聴時間の割合（watch time share）」で決め、結果は「勝者／同等／決定的でない」などで示す。テストは最長約 2 週間。2025-07 時点では一部の作り手のみだった。snippet only — [vidIQ](https://vidiq.com/blog/post/youtube-launches-new-thumbnail-testing-tool/)、[Tubefilter (2025-07-16)](https://www.tubefilter.com/2025/07/16/youtube-feature-test-and-compare-titles-thumbnails/)、[Search Engine Journal](https://www.searchenginejournal.com/youtube-title-a-b-testing-rolls-out-globally-to-creators/562571/)、[YouTube Official Blog](https://blog.youtube/news-and-events/colin-samir-favorites-made-on-youtube/)、[YouTube コミュニティ（全作り手への展開告知）](https://support.google.com/youtube/thread/279488115/thumbnail-test-compare-rolling-out-for-all-creators-in-the-coming-weeks-%F0%9F%A5%B3?hl=en)
- [事実（仕様）・【公式】] YouTube ヘルプ「A/B test titles & thumbnails」：タイトル・サムネを最大 3 つまで試せる（タイトルだけ・サムネだけ・組み合わせ）。パソコンの YouTube Studio からのみ。ショートは対象外。最後に「総再生時間（watch time）がいちばん長い」案を全員に出す。YouTube はクリック率などより総再生時間を優先して最適化すると明記。結果の表示は「勝者（Winner：視聴時間の割合で明らかに上回り、統計的に有意と確信できる）」「推奨（Preferred：上回った可能性が高い）」「同等（Performed Same）」「決定的でない（Inconclusive）」で、後ろの 2 つでは最初に上げた案が全員に出る。数日〜最長 2 週間かかる（インプレッションの量、公開からの日数などで違う）。ほぼ同じ案どうしでは勝者が出にくいので、構図・背景・文字・物の配置など、違う作りの案を試すよう勧める。再生が多い動画ほど「勝者」が出やすい。YouTube のテストは全案を同時に出す本当の A/B/C テストで、外部ツールの多くは順番に出し、クリック率だけで最適化するため、別の「勝者」を選ぶことがある、と説明。snippet only — [YouTube Help: A/B test titles & thumbnails](https://support.google.com/youtube/answer/16391400?hl=en)、[YouTube Help: Test & compare thumbnails](https://support.google.com/youtube/answer/13861714?hl=en_ID)、[YouTube コミュニティ：タイトルとサムネの A/B テスト開始](https://support.google.com/youtube/thread/393332200/you-can-now-a-b-test-titles-and-thumbnails-on-your-videos-%F0%9F%A5%B3?hl=en)
- [事実（仕様）・【公式】] 新しい「ダイナミック サムネイル（Dynamic thumbnails）」（2026-12 中旬ごろに YouTube コミュニティで告知。検索要約の「約 2 日前」から推定）：サムネを 2〜3 枚（タイトルと組にしてもよい）上げると、視聴者の層ごとに違うサムネを同時に出し、層ごとに成績の良い方へ流れを寄せ続ける。成功の主な指標は総再生時間。チャンネルが初めての人か長く登録している人か、などの違いで比べる。一つの勝者は決めない（どの案も残る）。止めたときは直近のインプレッションの割合がいちばん高い案が既定になる。割合が低い案も、小さい層に合っているだけで弱いとは限らない。誰にどれを出すかは作り手が選べない。色の小さな違いではなく、はっきり違う案（違う掴み・違う絵の切り口）を勧める。少なくとも 7 日動かすよう勧める。1 本の動画で動かせる実験は 1 つだけ（A/B テストとどちらか）。対象は高度な機能を使えるチャンネルの長尺動画と過去のライブ（ショート・子ども向け・年齢制限の動画は対象外）。snippet only — [YouTube Help: Use dynamic thumbnails](https://support.google.com/youtube/answer/18997321?hl=en)、[YouTube コミュニティ：Introducing dynamic thumbnails](https://support.google.com/youtube/blog/481774234/introducing-dynamic-thumbnails-in-youtube-studio-%F0%9F%8E%A8?hl=en)
- [計測・【公式】] サムネの A/B テストは 2023 年に始まり、1,500 万回以上使われた（Galloway のインタビュー記事）。後の YouTube の発表では、タイトルとサムネの実験は 4,000 万回以上。snippet only — [YouTube Blog: Paddy Galloway](https://blog.youtube/creator-and-artist-stories/creator-insider-paddy-galloway-youtube-ab-testing-ask-studio/)、[YouTube Blog: Made On YouTube 2026](https://blog.youtube/news-and-events/innovation-youtube-era-made-on-viewers-creators/)
- [事実（日本語の解説）] 日本の解説記事も、結果に出るのはクリック率ではなく「再生時間の割合」と説明。差がはっきりしないときは最初のサムネが表示されるとする記事もある。snippet only — [kamuitracker「なぜクリック率より視聴時間が重要なのか」](https://kamuitracker.com/blog/archives/21879)、[untic.blog](https://untic.blog/blogs/430)、[royspeak (2024-06)](https://royspeak.jp/2024/06/24/youtube-thumbnail-abtest2/)
- [計測] TubeAI（AI ツール会社）が外から検出した A/B テスト 460 件（382 チャンネル、2026-04-10〜09-28 公開の 828,766 本から）：決着した 442 件のうち 201 件（45.5%）で元のサムネが残った。2 案のテストではほぼ五分。登録 100 万人以上のチャンネルはテストを検出できる率 約 0.767%、1 万人未満は 約 0.075%（約 10 倍差）。※作り手が報告した結果ではなく外から推定したもの。snippet only — [TubeAI](https://tubeai.app/blog/youtube-thumbnails/youtube-thumbnail-ab-test)
- [計測・1 件] ある 1 件のテストを 3 つの方法で検定した記事：案 B のクリックは A の約半分で、フィッシャーの正確検定で有意。ただし「どの作りが他でも勝つかは言えない」。snippet only — [mcpanalytics.ai](https://mcpanalytics.ai/articles/ab-test-significance-one-thumbnail-test-checked-three-ways)
- [意見] ツール会社の経験則：CTR が上がり維持率が変わらないときだけ「本当の勝ち」。差が 0.3〜0.5 ポイント以内なら判断できない（Thumbnailcreator）。15〜20% 未満の上乗せは信用しにくい（別の会社）。snippet only — [Thumbnailcreator](https://www.thumbnailcreator.com/blog/measure-thumbnail-ab-test-results)、[Thumbnail Peak](https://thumbnailpeak.com/blog/youtube-ab-test-watch-time)
- [計測・日本・出典の重複] 日本の解説記事の事例：驚いた表情の人物写真と「たった3分で完成！」という具体的な数字を入れたら CTR 2.3% → 4.8%。完成品だけの絵から Before/After の比べる構図に変えたら CTR 3.1% → 6.2%。同じ数字が複数のブログに載っており、元の出典・ジャンル・期間は不明。snippet only — [1st-follower](https://1st-follower.com/thumbnail-abtest-youtube/)、[Re-HERO](https://re-hero.jp/a-b%E3%83%86%E3%82%B9%E3%83%88%E3%81%A7%E3%82%B5%E3%83%A0%E3%83%8D%E3%82%A4%E3%83%AB%E6%9C%80%E9%81%A9%E5%8C%96%E5%AE%8C%E5%85%A8%E3%82%AC%E3%82%A4%E3%83%89%EF%BD%9C%E5%86%8D%E7%94%9F%E5%9B%9E)
- [計測・日本・販売会社] サムネ A/B テストツール「YTサムネテスター」の発表：テニス指導チャンネルで 1 本の再生回数 37% 向上、複数本でクリック率の向上。※ツール販売会社のプレスリリース。snippet only — [PR TIMES](https://prtimes.jp/main/html/rd/p/000000005.000063806.html)
- [計測・日本・個人] 顔出しをやめ文字だけのサムネにしたら、チャンネル平均 3% 台だった CTR が直近 28 日で 4.8% に（ただし同時期に再生数自体は前年より減ったとも書く）。snippet only — [まさとパパ（note）](https://note.com/masatopapa/n/nbf80c208e2df)
- [計測・日本・個人] 文字を減らして作り直したら CTR 0.9% → 2.6%。顔の有無ではなく情報を絞った例。snippet only — [ちせ（note）](https://note.com/toshirochise/n/n854dcbfc9e3e)
- [意見・日本] 「テストと比較」の使い方を詳しく解説した日本語の記事（ゆっくり解説の制作者の note など）がある。中身の数字は snippet に無い。snippet only — [note SS@ゆっくり編集効率化](https://note.com/yukkuri_auto/n/n1f17c868d010)、[名波（note）「サムネイル比較テストの本当の目的」](https://note.com/gankamg/n/n9e579ea00ce0)、[AYUMI_Creator（note）](https://note.com/ayumi_creator/n/n46751078d3fa)

### Inferences
- YouTube 自身の比較機能が「クリック数」ではなく「視聴時間の割合」で勝者を選ぶので、正直なサムネ（約束した中身を果たす）は、YouTube の仕組みの上でも不利ではない。中身と合わない釣りは、クリックで勝っても視聴時間で負けうる。
- 新しいチャンネルではテストの結論が出にくい見込み：インプレッションが少ないうえ、小さいチャンネルがテストを使う率は低く（0.075%）、元のサムネが約半分で残る。最初の数本は、比較テストよりも「同じ型で作り、自分の過去の動画と比べる」方が現実的。
- YouTube ヘルプ自身が「再生が多い動画ほど勝者が出やすい」「ほぼ同じ案では勝者が出にくい」と書くので、新しいチャンネルで試すなら、色の小さな違いではなく作りの違う案（例：数字を大きく出す案と、悩みの言葉を大きく出す案）を比べるのが公式の勧めに合う。
- ダイナミック サムネイルは「初めての人と常連で効くサムネが違う」ことを前提にした機能で、Chucky（MrBeast のチーム）も同じ問いを挙げている。ブランドの型（常連が見分ける）と、初めての人を引く案を両立させる考え方の材料になる。ただし高度な機能を使えるチャンネル向けで、効き目の公開データはまだ無い。
- 日本の「CTR が 2 倍」の事例は、どれも 1 本・1 チャンネルの話で、季節・インプレッションの量・表示場所の違いを除いていない。「数字を入れた」「比べる構図にした」「文字を減らした」で上がった報告がある、という程度に扱う。

### Gaps
- 教育・解説・自己啓発・顔出しなしのチャンネルが「テストと比較」の結果（勝ち負けと差の大きさ）を公開した例は、日本語・英語とも見つけられなかった。
- Colin and Samir、Paddy Galloway がテストの具体的な結果（数字）を公開したものは見つからなかった。Galloway の 2023-07 ごろの X 投稿（「8/10 から 1/10 に変わり最速で 100 万回へ。何を変えたと思う？」）は答えの部分が snippet に無い — [Paddy Galloway on X](https://x.com/PaddyG96/status/1679470163308019717)。
- 「テストと比較」とダイナミック サムネイルの公式ヘルプは、公式ドメインに絞った検索要約で確かめたが、本文は開けていない（許可の連絡のあとも WebFetch で名前解決に失敗）。
- Galloway のインタビューの「指標の海…維持率のグラフに集中した」という発言が、Galloway のものか YouTube の Amjad Hanif のものか、検索要約どうしで食い違う。本文を開いて確かめる必要がある。
- 検索要約に「株式会社キヅケルの記事：自社チャンネル（登録 998 人）の実測 CTR 4.0% と 1.4%。新しい動画は振れ幅が大きく 1.4% ではサムネの良し悪しを判定できない。顔出しが不利かは比べるデータが無いので断定しない」という慎重な報告が出たが、記事の URL を特定できなかった。
- 検索要約には「テストを長く続けすぎると逆効果になりうるという検証記事」「過去動画のサムネを試して月の再生数が 20〜45% 増えたというガイド（例の表は説明用に見える）」も出たが、どのページの主張か特定できず、確かめられなかった。

## 問4 「パッケージング」の考え方：タイトルとサムネの組み合わせ、嘘をつかない好奇心、動画より先にサムネを決めること、スマホで読める大きさ

### Takeaway
実務家の共通の型は「タイトルとサムネは一組。同じことを繰り返さず、片方が足りないものをもう片方が足す」「答えを知りたくなる隙間は作るが、中身で必ず答える」「企画の段階でサムネを決める」。スマホでは関連動画の欄で幅 100〜250 ピクセル程度にまで縮むため、「縮めて読めるか」を確かめるのがどの資料でも一致する手順で、文字の大きさの具体的な数値は資料ごとにばらばら。

### Cited Findings
- [意見] タイトルとサムネは一つとして見る。補い合うか、矛盾・繰り返しになっていないか（Galloway）。snippet only — [Paddy Galloway on X](https://x.com/PaddyG96/status/1811083499044044951)
- [意見＋計測] サムネの文字は題名をもう一度言うのではなく、緊張を足す 2 行目のコピーにする（Eden）。一方、登録 10 万人以上のチャンネルでは 36% のサムネが言葉の半分以上をタイトルと重ねている（Thumbnail Bench）――大きなチャンネルでも繰り返しは珍しくない。snippet only — [Eden Blog](https://eden.so/blog/what-makes-a-good-youtube-thumbnail/)、[Thumbnail Bench（GlobeNewswire）](https://www.globenewswire.com/news-release/2026/09/17/3364341/0/en/thumbnail-bench-publishes-study-of-11-223-youtube-thumbnails-the-shocked-face-is-a-myth.html)
- [計測・日本] 日本の動画 16,820 本の分析で、差を分けたのは「サムネの見た目ではなく、サムネとタイトルが『何を約束しているか』」（kamui tracker）。snippet only — [kamuitracker](https://kamuitracker.com/blog/archives/23130)
- [意見] 強いタイトル・サムネは中身で約束を果たす。合わないと平均視聴時間が落ちる（MrBeast 文書の報道）。snippet only — [Creator Handbook](https://www.creatorhandbook.net/leaked-document-allegedly-reveals-mrbeasts-secrets-to-youtube-success-the-key-takeaways/)
- [意見] 好奇心は「止まった場面の続きを知りたい」形で作る（Galloway の click to unpause）。snippet only — [LinkedIn](https://www.linkedin.com/posts/paddy-galloway-459b8913a_what-do-these-four-viral-youtube-videos-have-activity-7444402853705854978-IsL1)
- [意見] 動画より先にパッケージ：企画をタイトルとサムネにできなければ捨てる（Galloway）。制作はタイトルとサムネから始まる（MrBeast 文書）。先にタイトル、そこからサムネ（Colin and Samir の例、2022）。snippet only — [Creator Science](https://podcast.creatorscience.com/paddy-galloway/)、[GIGAZINE](https://gigazine.net/gsc_news/en/20240917-mrbeast-youtube-production)、[Jay Alto on X](https://x.com/theJayAlto/status/1480971402932994048)
- [意見] スマホでの表示の大きさの見積もりは資料でばらばら：120〜150 ピクセル、関連動画・検索で約 168×94、ホームで約 246×138、いちばん小さい表示は 89 ピクセル。snippet only — [CTRPilot mobile](https://ctrpilot.com/blog/youtube-thumbnail-mobile-optimization)、[CTRPilot legibility](https://ctrpilot.com/blog/youtube-thumbnail-legibility-guide)、[touhfa.art](https://touhfa.art/blog/designtips/youtube-thumbnail-size-guide/)、[thumbnailmaker.ai](https://thumbnailmaker.ai/youtube-thumbnail-size)
- [意見] 文字の大きさ（1280×720 の画面で）：60〜80pt、最低 110pt、最低 80pt と資料で違う。1280 幅で 40pt の文字はスマホでは約 5pt 相当になる。言葉は 5 語以下、スマホでは 5 語を超えると読めない、という資料。幅約 120 ピクセルまで縮めて読めなければ文字を大きくするか減らす。文字と背景のコントラストは WCAG AA の 4.5:1 以上。snippet only — [CTRPilot legibility](https://ctrpilot.com/blog/youtube-thumbnail-legibility-guide)、[TechSmith](https://www.techsmith.com/blog/youtube-thumbnail-sizes/)、[1of10 how to make](https://1of10.com/blog/how-to-make-a-youtube-thumbnail/)
- [意見・日本] 1280×720 でメインの文字は 80px 以上、80px 未満はスマホで潰れて読めない、という記事と、24〜36px 程度とする記事があり、そろっていない。スマホで一目で読める文字数は 5〜15 文字。縁取り 2〜4px で読みやすくなる。snippet only — [rush-up.co.jp](https://rush-up.co.jp/nexlife/youtube-thumbnail-ctr-improvement-device-guide/)、[samune-ai フォント](https://www.samune-ai.jp/blog/youtube-samune-font-moji-mezatsu)、[0120.co.jp](https://0120.co.jp/blog/video-50/)

### Inferences
- このチャンネルでは「タイトル＝悩みの言葉」「サムネ＝統計の数字（＋短い言葉）」と役割を分ければ、Galloway・Eden の「繰り返さず補い合う」型に合い、「数字で『へえ』」という動画のゴールとも直結する。数字は本編で必ず説明されるので「約束を果たす」も満たせる。
- 「縮めて読めるか」の確かめは、資料のばらつく pt 数より信頼できる共通手順。幅 120〜170 ピクセル程度に縮めた見本で、数字と言葉が読めるかを確かめる手順を作るとよい。

### Gaps
- 文字の大きさ・文字数とクリック率の関係を実際に測った調査は無い（すべて経験則）。
- YouTube 公式のサムネの作り方の指針（文字の大きさ・誤解を招くサムネの規定）の原文は今回開けていない。

## 問5 日本語ならではの点：文字数の上限、縦書きと横書き、フォント、配色、教養・解説・顔出しなしで効いたこと、釣りサムネへの戒め、後からのブランディング

### Takeaway
日本語の実務記事は「10〜15 文字・2 行以内」が多数派（少ないものは 3〜7 文字、顔出しなしで 15〜20 字）で、公式の基準は無いと明記する記事もある。フォントは極太ゴシック（源ノ角ゴシック Heavy など）が基本、教養・知的な印象には明朝体。配色は黒×黄・白×赤の高コントラストと、色数を絞った統一。縦書きは「動きを出す」という意見だけで、データは無い。釣りサムネは維持率を下げ、慣れられて逆効果、という戒めでほぼ一致。伸びるチャンネルはフォント・文字の配置・色を統一している、という分析がある。

### Cited Findings
- [意見・日本] 文字数：「小さい画面でもわかるよう 15 文字程度」「最大 2 行・合計 15 文字以内」「3〜7 文字が最適」「3〜13 文字」「縦 3 行×横 4 列＝12 文字程度」。snippet only — [profuture](https://www.profuture.co.jp/mk/column/about-create-thumbnail)、[ytbs.jp](https://ytbs.jp/movie/youtube%E3%82%B5%E3%83%A0%E3%83%8D%E3%82%A4%E3%83%AB%E7%94%BB%E5%83%8F%E3%80%81%E4%BD%9C%E6%88%90%E3%81%A7%EF%BC%95%E3%81%A4%E3%81%AE%E3%83%9D%E3%82%A4%E3%83%B3%E3%83%88%E3%81%A8%E3%81%AF%EF%BC%9F/)、[airpri](https://airpri.jp/article/goods/youtube_thumbnail_letter)、[pakolog](https://pakolog.org/%E3%80%90%E3%82%B5%E3%83%A0%E3%83%8D%E3%82%A4%E3%83%AB%E3%81%AB%E9%81%A9%E5%88%87%E3%81%AA%E6%96%87%E5%AD%97%E6%95%B0%E3%81%A8%E3%81%AF%EF%BC%9F%E3%82%AF%E3%83%AA%E3%83%83%E3%82%AF%E7%8E%87%E3%82%92/)、[bloomeria](https://bloomeria.jp/blog/youtube-thumbnail-creation-guide-2025)（どの数字がどの記事かは検索要約で混ざっており、記事ごとの対応は未確認）
- [意見・日本] 顔出しなしのチャンネルでも「15〜20 字以内・配色は 3 色以内」といった基準が見られる、と紹介しつつ、同じ記事が「YouTube の公式に『10〜20 字以内』『要素は 2〜3 個まで』のような数値基準はありません」と書く。snippet only — [chienowa（顔出しなしのサムネ）](https://media.chienowa-ai.com/kit/chienowa/article-faceless-channel-thumbnail-design.html)
- [意見・日本] 顔を使えないぶん文字が主役になる。文字だけのサムネでもクリック率は十分に出せる。snippet only — [samune-ai 文字だけ](https://www.samune-ai.jp/blog/youtube-samune-mojidake-text-only)
- [意見・日本] 解説系・教育系は、映像・音声・字幕だけで情報の価値が伝わるので顔出しなしと相性が良い。snippet only — [i-sheep](https://i-sheep.jp/blog/face-appearance/)
- [意見・日本] フォント：細い明朝や筆記体より太いゴシック。解説系は源ノ角ゴシックの Heavy か Bold。サムネには Heavy（最太）。Noto Sans JP・源ノ角ゴシックは無料で商用可。snippet only — [リベシティ ノウハウ図書館](https://library.libecity.com/articles/01KRT5Z4EH90FH6GDTXV92SWZ2)、[samune-ai フォント](https://www.samune-ai.jp/blog/youtube-samune-font-moji-mezatsu)
- [意見・日本] 教育・解説系は信頼感が大事で、ゴシック（小塚・源ノ角）や明朝（源ノ明朝）がベース。明朝は上品さ・知的な印象で、ビジネスや教養向き。装甲明朝（縦線が太く横線が細い、インパクトのある明朝）、FOT-筑紫Aオールド明朝などの例。snippet only — [samune-ai 教育・勉強系](https://www.samune-ai.jp/blog/kyouiku-benkyou-youtube-samune-tsukurikata)、[marke-insight](https://marke-insight.com/youtube-thumbnail-font/)
- [意見・日本] 縦書き：縦書きを混ぜると画像全体に動きが出る。縦書きは視線が N 字に動くので、その流れに沿って置くと読みやすい。効果を測ったデータは見当たらない。snippet only — [seguimiii（レイアウト編）](https://seguimiii.com/design/medibangthumblayout)、[ma-shi.info](https://ma-shi.info/post-3346/)（どちらの記事の主張かは検索要約で特定しきれていない）
- [意見・日本] 配色：「黒×黄」「白×赤」などの高コントラスト。白・黒・黄・赤を主にして色を増やしすぎず統一感を保つ、という解説者の話。snippet only — [0120.co.jp](https://0120.co.jp/blog/video-50/)、[hiroboonext](https://hiroboonext.net/youtube-thumbnail-design-tips/)（どちらがどの主張かは未特定）
- [計測・参考] 登録 10 万人以上の英語圏中心と思われるチャンネルでは、文字色は白 68%・黒 11%・黄 9%・赤 3%。snippet only — [Net Influencer](https://www.netinfluencer.com/youtube-thumbnail-study-of-100k-channels-finds-shocked-faces-on-just-1-in-10-covers/)
- [意見・日本] 解説・教育系では、キーワードを大きく見せ、補足の文を添える構成が効く。snippet only — [rush-up.co.jp](https://rush-up.co.jp/nexlife/youtube-thumbnail-ctr-improvement-device-guide/)（検索要約。記事の特定は不確か）
- [意見・日本] 統一とシリーズ化：伸びているチャンネルは「使用フォント」「文字レイアウト」「使用する色や色味」の 3 つを統一している、という分析。シリーズ動画は同じフォント・同じ色使い・ロゴや枠の統一・番号付けが認知につながる。チャンネル全体の雰囲気に合わせたサムネは個性を覚えてもらいやすい。snippet only — [kamuitracker ゲームカテゴリ編](https://kamuitracker.com/blog/archives/14007)、[samune-ai チャンネルアート](https://www.samune-ai.jp/blog/youtube-channel-art-banner-tsukurikata)、[seamanizm](https://www.seamanizm.com/youtube-thumbnail/)、[find-model](https://find-model.jp/insta-lab/youtube-subscribe/)（どの主張がどの記事かは検索要約で特定しきれていない）
- [意見・日本] 釣りサムネへの戒め：中身との食い違いで早く離脱され、クリック率は高くても視聴維持率が低いと満足度の低い動画と判断されておすすめが減りうる。続けると見抜かれ「どうせ釣り」とクリックされなくなる。YouTube は誤解を招くサムネをガイドラインで禁止している。snippet only — [selva-i](https://www.selva-i.co.jp/article/archives/7447)、[miyoshiroom (2024-06)](https://miyoshiroom.com/2024/06/27/youtube-thumbnail1/)、[よしおか on X](https://x.com/r3vz8EgnRv92577/status/2023020199755362735)
- [事実（規定）・【公式】] YouTube の「サムネイルに関するポリシー」は、動画に無いものを見られると視聴者に思わせる、誤解を招くサムネを禁止の例に挙げる。違反したサムネは削除され、違反警告が出ることがある（初回はふつう警告のみ）。スパムのポリシーは、約束した中身を出さない動画をクリックさせるための誤解を招くタイトル・サムネ・説明・画像（悪質なクリックベイト）を対象にする。広告掲載に適したコンテンツのガイドラインもサムネとタイトルに及ぶ。snippet only — [YouTube Help: Thumbnails policy](https://support.google.com/youtube/answer/9229980?hl=en)、[YouTube Help: Spam Policy](https://support.google.com/youtube/answer/2801973?hl=en)、[YouTube Help: Advertiser-friendly content guidelines](https://support.google.com/youtube/answer/6162278?hl=en)
- [意見（公式の助言）・【公式】] YouTube ヘルプ「Thumbnail & title tips」：タイトルは動画を正確に表すべきで、そうでないと視聴者が途中でやめ、見つけてもらいにくくなる。パフォーマンスの FAQ も、中身を偽る・誤解を招く・クリックベイト・扇情的なタイトルとサムネを避けるよう書く。snippet only — [YouTube Help: Thumbnail & title tips](https://support.google.com/youtube/answer/12340300?hl=en)、[YouTube Help: performance FAQ](https://support.google.com/youtube/answer/141805?hl=en-GB)
- [意見・日本] 維持率の目安として「10 分前後の動画なら 40〜50% が平均、50% 以上が優秀」という表（根拠の数字は示されていない）。snippet only — [samune-ai 視聴維持率](https://www.samune-ai.jp/blog/youtube-shichou-ijiritsu-agekata)

### Inferences
- 釣りサムネを避けることは、日本の実務家の戒めだけでなく YouTube 自身の規定（誤解を招くサムネの禁止、悪質なクリックベイトはスパム扱い）と助言（タイトルは動画を正確に表す）にも書かれている。「サムネの数字は統計そのもの」という方針は、規定の面でも安全側。
- 日本語の文字数の目安は「15 文字前後・2 行以内」が最大公約数。このチャンネルなら「統計の数字（例：○○%）＋短い言葉」で 10 文字前後に収めると、どの目安にも入る。
- 書体は「太いゴシックで数字と言葉」「明朝で古典の雰囲気」の 2 つを決まった役割で使い分ける作りが、実務記事の「解説系＝太ゴシック」「教養＝明朝」の両方に沿う（データではなく経験則の組み合わせ）。
- 縦書きは和の古典らしさを出す道具として使えるが、クリックへの効き目の裏付けは無い。使うなら毎回同じ位置・同じ役割に固定し、ブランドの印として使うのが無難。
- 色・フォント・文字の配置を最初から固定し（番号付けも）、回ごとに変えるのは数字と言葉と背景写真だけ、という作りが、「後からブランディングしやすい」という要望と、日本の実務記事の「統一感」の助言の両方に合う。色は勝ち負けを分けないという問2 の結果とも矛盾しない。

### Gaps
- 縦書きサムネと横書きサムネのクリック率を比べたデータ（日本語・英語とも）は見つからなかった。
- 日本の教養・解説・顔出しなしチャンネル（例：ゆっくり解説、教養系の解説チャンネル）のサムネを数えた調査や、サムネイルデザイナーが名前を出して公開した A/B の結果は見つからなかった。
- 日本の実務記事の多くは SEO 向けのまとめ記事で、同じ数字が出典なしで使い回されている。どれが一次の経験か判別できない。

## 問6 インプレッションのクリック率（CTR）は、新しいチャンネル・長尺の教育動画でどれくらいが普通とされているか

### Takeaway
YouTube ヘルプ（英語版）は「全チャンネル・全動画の半数はインプレッションのクリック率が 2〜10%」と書き、新しい動画・チャンネル（1 週間未満など）や再生 100 回未満の動画はもっと広くばらつくとする（公式ドメインの検索要約で確認）。実務家の「平均」は 4〜5%（日本）、4〜8%（kamui tracker）、4〜6%（英語圏）。YouTube ヘルプ自身が、ホームなどに広く表示されてインプレッションが増えると CTR が下がるのは自然と説明しており、他人の目安より自分の過去の動画と比べることが勧められている。新しいチャンネルや長尺の教育動画に限った、データに基づく目安は見つからなかった。

### Cited Findings
- [事実・【公式】] YouTube ヘルプ「Impressions & click-through-rate FAQs」（英語版）：「Half of all channels and videos on YouTube have an impressions CTR that can range between 2% and 10%.」（YouTube の全チャンネル・全動画の半数は、インプレッションのクリック率が 2〜10% の範囲）。新しい動画やチャンネル（公開から 1 週間未満など）や再生 100 回未満の動画は、もっと広い範囲になりうる。ホームに出るなどでインプレッションが多いと CTR が低いのは自然。値は内容の種類・視聴者・YouTube のどこで表示されたかで変わる。※公式ページの検索要約で、本文は開けていない。範囲の出し方・更新日は要約に無い（検索要約は FAQ ページを「約 4 年前」のものとしている）。snippet only — [YouTube Help: Impressions & click-through-rate FAQs](https://support.google.com/youtube/answer/7628154?hl=en)
- [事実・二次引用] 多くのサイトが同じ 2〜10% を YouTube ヘルプの数字として引く。インプレッションはサムネが 1 秒以上・50% 以上見えたときに数える、という説明も二次情報にある（公式の要約では未確認）。ある日本語記事は「日本語版ヘルプの該当箇所では具体的な数値を確認できなかった」と書くが、英語版には上の文がある（日本語版の本文は開けず、食い違いは未解決）。snippet only — [teleprompter.com](https://www.teleprompter.com/blog/whats-a-good-click-through-rate-on-youtube)、[Mark Studios](https://www.markstudios.com/research/video-thumbnail-and-ctr-statistics)、[sanzui（YouTube ビジネスラボ）](https://sanzui.co.jp/youtube/impression-click-rate.html)
- [事実（公式）] YouTube ヘルプ（日本語）：「動画のインプレッション数が多くなると（トップページに表示された場合など）、クリック率が低くなるのは自然なことです」。snippet only — [YouTube ヘルプ「インプレッションとクリック率に関するよくある質問」](https://support.google.com/youtube/answer/7628154?hl=ja)
- [意見・日本] クリック率の目安は 4〜8%（kamui tracker）。一般に言われる平均は 4〜5% 程度。登録 100 人未満では 3〜8%、新しいチャンネルはやや高く出やすい、という解説もある（どの記事の数字かは検索要約で混ざっている）。他人の目安より自分の過去の動画と比べるのがよい。十分なインプレッションが集まってから見る。snippet only — [kamuitracker](https://kamuitracker.com/blog/archives/21958)、[NOGIC](https://nogic.co.jp/column/click-through-rate/)、[rakkokeyword](https://rakkokeyword.com/techo/youtube-impressions-average/)、[roronto](https://roronto.jp/mkt/impctr/)、[tmseek](https://www.tmseek.jp/relationship-between-impressions-and-ctr)
- [意見・英語圏] 「4〜6% が平均、10% 超は優秀」といった第三者のラベル（YouTube の数字ではない）。snippet only — [creatorsjet](https://www.creatorsjet.com/blog/youtube-ctr)、[teleprompter.com](https://www.teleprompter.com/blog/whats-a-good-click-through-rate-on-youtube)

### Inferences
- 最初の数本は CTR の数字が大きく揺れる（再生 100 回未満は範囲外もありうる、と公式）。おすすめに広く出始めると CTR は下がるのが普通なので、「CTR が下がった＝サムネが悪い」と早く決めない判断基準を、最初から決めておくとよい。
- 目安を置くなら「2〜10% の範囲（公式の半数の範囲）・4〜5% 前後が普通」とし、良し悪しは同じ期間・同じ条件の自分の過去の動画と比べる、が実務家の共通の勧め。

### Gaps
- 教育・解説・長尺に限った CTR の分布（ジャンル別のベンチマーク）は、データに基づくものを見つけられなかった。
- 登録 998 人の会社チャンネルで CTR 4.0% と 1.4%（新しい動画は振れ幅が大きく判断できない）という報告が検索要約に出たが、記事の URL を特定できなかった（問3 の Gaps と同じ）。
- 新しいチャンネル（登録 0 人から）の最初の数十本の CTR の推移を、多数のチャンネルで調べた公開データは見つからなかった。
- YouTube ヘルプの 2〜10% は、許可の連絡のあとも WebFetch で開けず（名前解決の失敗）、公式ドメインに絞った検索要約で英語版の文を確かめただけ。日本語版の文言・ページの更新日は確かめていない。
- YouTube の「Decoding CTR & impressions in your Insights」という新しいヘルプページが検索に出たが、中身は見ていない — [YouTube Help](https://support.google.com/youtube/answer/16767369?hl=en)
