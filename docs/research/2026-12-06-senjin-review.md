# 先人の行の見直し（2026-12-06、Claude の見直し役）

下書き：docs/research/2026-12-06-senjin-source-drafts.json（14 行）。下書き役のメモ（2026-12-06-senjin-draft-notes.md）は信じずに、出典の本文を開き直して1行ずつ確かめた。

## まとめ

- **OK 7 行・直した 7 行・外した 0 行。**
  - OK：SJ-marcus-meditations-4-p26・SJ-confucius-lunyu-3-15・SJ-confucius-lunyu-2-17・SJ-marcus-meditations-12-p19・SJ-franklin-thirteen-virtues・SJ-epictetus-enchiridion-1・SJ-seneca-ira-3-36
  - 直した：SJ-franklin-daily-scheme・SJ-seneca-pollio-tenth-hour・SJ-marcus-meditations-5-p9・SJ-fukuzawa-eigaku-tomo・SJ-fukuzawa-eigaku-hosshin・SJ-franklin-errata・SJ-soseki-kojinshugi
- 見つけた主な問題（直した）
  1. ポッリオの行の「日の終わりの二時間を一日の疲れを取るのにあてた」は、出典にはあるが、行いが効いたように聞こえる（設計 §8）。文から外した。
  2. フランクリンの時間割の行は、帳面に書いた計画を、毎日そうしていたように聞こえる書き方だった（同じ章で、親方の身では守り切れなかったと書いている）。朝の欄にはほかのことも書いてあるのに「朝は段取りを考える時間」と言い切っていた。「割り当てた」の形にし、仕事の時間のあとの夕方と分かるようにした。
  3. 自省録 5.p9 の「正しい考えどおりにすべてをやり遂げられなくても」は、仕事の量の回で、仕事を終えられないことの話に聞こえる。原文の succeed in doing everything according to right principles に合わせ、「すべてを正しい考えどおりに行えなくても」にした。
  4. 福沢の2行は、出来事の順と主語がずれていた。仲間を誘ったのは、森山に通い、辞書を手に入れたあと。「教わる暇が無い」は、暇が無かったのが森山の方だと分かるようにした。辞書を買う段には窓見出しが無いので、source_where に足した。
  5. フランクリンのエラータの行は、5つの章にまたがるのに URL が第7章だけだった。全文が一つの頁に出る single-page の URL にした（検索の索引にある URL）。
  6. 漱石の行の「そのための本」は、文芸の本と取られうる。本文どおり「文芸とは縁のない本」にした。
- 検証：作業用の設定の写し（scratchpad の review_cfg）に senjin.csv（status draft・印は空）として書き、`read_senjin` が通った（14 行。最初はポッリオの evidence が 203 字で止まったので縮めた）。`uv run koten sources page --drafts docs/research/2026-12-06-senjin-source-drafts.json --out <scratchpad>/review-page/sources-page.html` でページが作れた（先人の行 14）。config/ と config/senjin.csv は触っていない。
- どの行の check_note にも、「見直し：」で始まる一文を足した（出典を開いたらどこを見るか）。check_note は押した結果の鍵に入らない。

### 本文の読み方（この環境で開けたもの・開けなかったもの）

- standardebooks.org・www.aozora.gr.jp・www.gutenberg.org・founders.archives.gov は、この環境のプロキシで止められて開けなかった（curl は CONNECT 403、WebFetch は名前が引けない）。
- Standard Ebooks の本は、GitHub の原本（raw.githubusercontent.com/standardebooks/<repo>/master/src/epub/text/*.xhtml。master が HEAD）を取り、節の id・段落の数・注を自分で読んだ。自省録の段落の番号は、プロジェクトの split_meditations で出し、生の `<p>` の数とも合わせた（第4巻 26・第5巻 9・第12巻 19。どれも一致）。
- 青空文庫の本は、aozorahack/aozorabunko_text の写し（1864_ruby_61551・772_ruby_33099）を取り、Shift_JIS を読み直した。aozorabunko/aozorabunko の GitHub は raw で 404 だった。
- URL：Standard Ebooks の章の頁が src/epub/text の名前と同じ形であることは、検索の索引で確かめた（…/meditations/george-long/text/book-4、…/seneca/dialogues/aubrey-stewart/text/on-anger、…/the-autobiography-of-benjamin-franklin/text/single-page・…/text/introduction、…/analects/james-legge/text/single-page）。節の印（#chapter-3-15・#on-anger-book-3-chapter-36・#on-peace-of-mind-chapter-17・#the-enchiridion-1・#chapter-2-17）は、それぞれの toc.xhtml と本文の id にあることを確かめた。頁そのものはこの環境で開けていない。
- 青空文庫の図書カードの URL（card1864・card772）は検索の索引に出なかった。本文のファイル名の番号（1864_…・772_…）と図書カードの番号が同じなので形は合っているが、開けて確かめてはいない。

### 段3（台本）に回すこと（行は直していない）

- 設計 §8 の `{{senjin_src:ID}}` は「{人}の{出典}によれば」の形。source_ja に人の名前が入っている行（「フランクリンの自伝の第9章」「エピクテトスの提要の第1章」「セネカ『怒りについて』第3巻第36章」「漱石の講演「私の個人主義」」）は、「ベンジャミン・フランクリンのフランクリンの自伝の…」のように名前が二度出る。設計 §7.1 の例の source_ja も「フランクリンの自伝」なので、行ではなく段3 の差し込みの形で決めるのがよい。
- ポッリオの行は、人（アシニウス・ポッリオ）と書いた人（セネカ）が違う。「アシニウス・ポッリオのセネカ『心の平静について』第17章によれば」になってしまうので、段3 で、人と書き手が違う行の言い方を決める（person_ja をセネカにすると、行いの人が変わる）。

## 行ごと

### 1. SJ-marcus-meditations-4-p26（work_overload）— OK

- 読んだ所：自省録（Long 訳）第4巻の第26段落（Occupy thyself with few things で始まる段落。生の `<p>` でも26番目）。通例の節番号 4.24 は、この版には無い。
- 文：少ないことに携われという哲学者の言葉を引き（if thou wouldst be tranquil の条件は効き目の言い方なので外してあり、それでよい）、Do what is necessary と言うほうがよくないかと書き、on every occasion a man should ask himself, Is this one of the unnecessary things? と書いている。足したことは無い。ゆとり（more leisure and less uneasiness）の所は入っていない。
- 言い伝えではない：マルクス本人の手記の本文。
- 合うか：提案の「そもそも要るか」を問う手と同じ向き。提案の「決めかねるものは頼んだ人に確かめ」とはぶつからない（文は自分に問うことだけ）。効いた話は無い。
- 権利：Long（1879 年没）。public_domain で正しい。passage_id meditations:4.p26 は canon.yaml の形に合う。

### 2. SJ-franklin-daily-scheme（work_overload・after_work_mind）— 直した

- 読んだ所：自伝（Standard Ebooks 版）第9章 Plan for Attaining Moral Perfection。The precept of Order requiring … one page in my little book contained the following scheme of employment の文と、続く表。朝（5〜7時）は Rise, wash, and address Powerful Goodness! Contrive day's business, and take the resolution of the day: prosecute the present study, and breakfast. 仕事は 8〜11時と 2〜5時、夕方（6〜9時）は Put things in their places. Supper. Music or diversion, or conversation. Examination of the day.
- 問題：①「朝は段取りを考える時間とし」は、朝の欄のほかのこと（起きる・祈る・学ぶ・朝食）を落として言い切っていた。②表の後で My scheme of Order gave me the most trouble、親方の身では exactly observed できなかったと書いている。「〜時間とした」は、毎日そうしていたように聞こえる。③ after_work_mind では、夕方が仕事の時間のあとだと分かるほうが的に合う。
- 直した欄：
  - text_ja：`フランクリンは、小さな帳面に一日の時間割を書いた。朝にはその日の仕事の段取りを考えることを入れ、仕事の時間のあとの夕方には、物の片付け、夕食、音楽や気晴らしや会話、その日の振り返りを割り当てた。`（97字）
- 合うか：work_overload は「仕事の始めに」の段取り、after_work_mind は仕事の時間のあとを仕事でないことにあてた割り振りで、どちらにも合う。夕方の「その日の振り返り」は表の Examination of the day（夕方の問いは What good have I done today?）で、仕事を思い返す話ではない。気になるならオーナーが外す（check_note に場所を書いた）。
- 権利：本人の自伝（1790 年没）。public_domain で正しい。

### 3. SJ-seneca-pollio-tenth-hour（after_work_mind）— 直した

- 読んだ所：セネカ『心の平静について』（Stewart 訳、Standard Ebooks 版 Dialogues）第17章（#on-peace-of-mind-chapter-17）の Thus, I remember that great orator Asinius Pollio … の文と、注94（ローマの人は日の出から日の入りまでを12の時に分けた。この二時間は日の最後の二時）。
- 問題：文の終わりの「日の終わりの二時間を一日の疲れを取るのにあてた」は、出典の used to get rid of the weariness which he had contracted during the whole day にあたる。出典にはあるが、行いの結果（疲れが取れた）を言う形で、提案の前に聞くと、行いが効く根拠のように聞こえる（設計 §8）。下書き役は同じ章の「休むと心がよくなる」所は外していたので、そろえて外した。
- 直した欄：
  - text_ja：`セネカは、弁論家のアシニウス・ポッリオが、日の出から数えて第十時を過ぎると仕事に手を付けず、新しい心配ごとが起きないように手紙さえ読まなかったと書いた。`（76字）
  - evidence：`Standard Ebooks 版の本文（GitHub の原本）第17章で、would not attend to any business after the tenth hour と he would not even read letters after that time for fear some new trouble should arise を確かめた。時の数え方は注94。`（196字。200字に収めた）
- 言い伝えではない：セネカが「覚えている」と書く話。ほかに作り話とする資料は知らない。セネカの書いたものとして「セネカは…と書いた」の形にしてあり、それでよい。
- 出典：Standard Ebooks 版は Wikisource の書き起こしと Internet Archive の画像（archive.org の minordialoguesto00seneuoft など）をもとに作った版（奥付）。出典は Stewart 訳の本で、Wikisource を出典にしてはいない。決まり（ウィキペディアは使わない・Wikisource は権利の切れた本の読む写しとしてだけ）に合う。
- 権利：Stewart（1918 年没）。public_domain で正しい。
- 段3 に回すこと：上の「まとめ」の、人と書き手が違う行の言い方。

### 4. SJ-marcus-meditations-5-p9（overload_mind）— 直した

- 読んだ所：自省録 第5巻の第9段落（Be not disgusted, nor discouraged, nor dissatisfied で始まる。生の `<p>` でも9番目）。通例の節番号 5.9。
- 問題：「正しい考えどおりにすべてをやり遂げられなくても」の「やり遂げる」は、仕事の量の回で聞くと、マルクスが仕事を終えられないことを言ったように聞こえる。原文は if thou dost not succeed in doing everything according to right principles で、正しい考えどおりに行うことの話。
- 直した欄：
  - text_ja：`マルクス・アウレリウスは自省録に、すべてを正しい考えどおりに行えなくても、うんざりしたり落胆したりせず、しくじったらまた立ち戻り、していることの多くが人の本性にかなっていればよしとせよと書いた。`（97字）
- 合うか：自分を責めない向きで、的の答え（判決ではなく記録）の逆には聞こえない。「よしとせよ」は甘い判定で、記録の手そのものではない。効いた話は無い（同じ段落の thou wilt repose in it などは入っていない）。
- 権利：Long。public_domain で正しい。passage_id meditations:5.p9 は形に合う。

### 5. SJ-confucius-lunyu-3-15（no_coworker_to_talk・job_change_weekday）— OK

- 読んだ所：論語（Legge 訳）第3篇 Pa Yih の XV（#chapter-3-15）。The Master, when he entered the grand temple, asked about everything. ある人が、鄹の人の子が礼を知るなどと誰が言うのか、大廟に入って何でも尋ねている、と言い、孔子は This is a rule of propriety. と答えた。
- 文：一つ一つ尋ねた・言う人がいた・これが礼だと答えた、の3つだけで、足したことは無い。「大廟」は原文の太廟の日本でのふつうの書き方。
- 合うか：その仕事に詳しい人に聞く手（no_coworker_to_talk）、聞ける所から聞く手（job_change_weekday）の両方に合う。尋ねたことを笑われた話が入るが、孔子の答えで終わるので、聞くことを止める向きには聞こえない。
- 権利：Legge（1897 年没）。public_domain で正しい。passage_id lunyu:3.15 は Legge の chapter-3-15 と同じ分け方（canon.yaml）。

### 6. SJ-fukuzawa-eigaku-tomo（no_coworker_to_talk）— 直した

- 読んだ所：福翁自伝「大阪を去て江戸に行く」の窓見出し「英学の友を求む」の段。自分の一身はそう定めたところで、朋友が無くてはならないと考え、神田孝平に相談した（今は自分ではやろうと思わないと答えた）、村田蔵六に勧めた（読まないと断った）、小石川の原田敬策に話すと熱心に応じ、二人でやろうと決め、子供や漂流人に発音を習った。
- 問題：「オランダ語が横浜で役に立たないと知ると、蘭学の仲間を訪ねて」は、横浜から帰ってすぐ仲間を誘ったように聞こえる。本文の順では、この段は、森山に通い、蕃書調所に入り、辞書を手に入れて独りで学び始めた次の段。
- 直した欄：
  - text_ja：`福沢諭吉は、学んできたオランダ語が横浜で役に立たないと知って英語を学ぶと決めたあと、蘭学の仲間を訪ねて、英語を一緒に学ぼうと相談して回った。断る人もいたが、応じた原田敬策と二人で学び始めた。`（95字）
- 合うか：仕事（学問）の同じ悩みを、仲間に話して持ちかけた行いで、的に合う。話した相手は学友で、的の答え「親しい同僚でなくても」とは向きが少し違うが、逆ではない。「応じた原田と学び始めた」は出来事の結果で、提案が効く約束ではない（台本で「だから」とつなげないことは段3 の1文ずつの判定で止める）。
- 権利：福沢（1901 年没）。public_domain で正しい。person_id aozora:person:000296 は形に合う。窓見出しは自筆草稿の書き入れによる（青空文庫の注記）。

### 7. SJ-fukuzawa-eigaku-hosshin（future_worry_stuck）— 直した

- 読んだ所：同じ章の窓見出し「英学発心」（横浜で言葉が通じず、店の看板も読めない）、「小石川に通う」（帰って落胆したが、帰った翌日に英語と覚悟を極めた。森山多吉郎が英語を知ると聞き出し、二、三か月通ったが、森山が忙しく教える暇が無く断念）、「蕃書調所に入門」（辞書を持ち帰れず一日で断念）、その次の窓見出しの無い段（横浜に行く商人に頼み、ホルトロツプの英蘭対訳の辞書を藩に買ってもらい、毎日毎夜独り勉強）。
- 問題：①「教わる暇が無いと分かると」は、福沢に暇が無かったようにも取れる（暇が無かったのは森山）。②教えに通うのをやめてすぐ辞書を手に入れたように聞こえる（間に蕃書調所の段がある）。③「一人で読んだ」は、本文では辞書と首っ引きで独り勉強し、英文を蘭語に訳してみた、で、読むだけではない。④落胆したのは横浜から帰ってから。⑤辞書を買う段に窓見出しが無いのに、source_where にその段が無かった。
- 直した欄：
  - text_ja：`福沢諭吉は、横浜で店の看板も読めず、帰って落胆したが、翌日には英語を学ぶと決めた。英語を知る人を聞き出して通ったが、相手が忙しく教われず、のちに英蘭の辞書を手に入れて独りで学んだ。`（90字）
  - source_where：`「大阪を去て江戸に行く」の窓見出し「英学発心」「小石川に通う」「蕃書調所に入門」の段と、その次の見出しの無い段（辞書を買う所）`
- 合うか：先の見えない落胆のあと、翌日にすることを決めて動いた行いで、的の答え（先が見えなくても、今日することは決められる）に合う。うまくいった話は文に無い。
- 権利：上と同じ。

### 8. SJ-confucius-lunyu-2-17（job_change_weekday）— OK

- 読んだ所：論語（Legge 訳）第2篇 Wei Chang の XVII（#chapter-2-17）。Yû, shall I teach you what knowledge is? When you know a thing, to hold that you know it; and when you do not know a thing, to allow that you do not know it;—this is knowledge.
- 文：本文どおり。「（子路）」は Legge の本文に無い書き添えで、原文の「由」が子路の名であることはよく知られた事実（check_note に書いてある）。
- 合うか：提案の「書けない所は空けたままにし」と同じ向き。
- 権利：Legge。public_domain で正しい。passage_id lunyu:2.17 は形に合う。

### 9. SJ-marcus-meditations-12-p19（job_change_regret）— OK

- 読んだ所：自省録 第12巻の第19段落の1文目（If it is not right, do not do it: if it is not true, do not say it.）。この版では次の段落（In everything always observe …）と一つにまとめて 12.p19 になる（For let thy efforts be— で次に続くため）。生の `<p>` でも19番目。通例の節番号では 12.17。
- 文：本文どおり。
- 合うか：自分の行いの決まりを書いた行いで、提案の「守りたい生き方の決まりを書き出し」に合う。辞める・残るのどちらにも寄らない。
- 権利：Long。public_domain で正しい。

### 10. SJ-franklin-thirteen-virtues（job_change_regret）— OK

- 読んだ所：自伝 第9章のはじめ。I included under thirteen names of virtues all that at that time occurred to me as necessary or desirable, and annexed to each a short precept, which fully expressed the extent I gave to its meaning. と、続く These names of virtues, with their precepts, were: の一覧。
- 文：本文どおり（「身に付けたい」は necessary or desirable の言い換えで、足したことは無い）。
- 気づいたこと：この Standard Ebooks 版の一覧では Chastity の心得が載っていない（Chastity. だけ）。文の「それぞれに…心得を書き添えて」の根拠は、本人の annexed to each a short precept の文。オーナーが頁で一覧を数えて戸惑わないよう、check_note に書いた。
- 合うか：大切にしている決まりを書き出す提案に合う。
- 権利：public_domain で正しい。

### 11. SJ-epictetus-enchiridion-1（future_worry_stuck）— OK

- 読んだ所：提要（Long 訳、Standard Ebooks 版 Short Works）I（#the-enchiridion-1）。1段落目の Of things some are in our power, and others are not. と、2段落目の Straightway then practise saying to every harsh appearance … examine it … first and chiefly, whether it relates to the things which are in our power or to things which are not in our power: and if it relates to anything which is not in our power, be ready to say, that it does not concern you.
- 文：本文どおり。提要はアッリアノスがまとめたエピクテトスの教え（奥付も teachings … attributed to Epictetus）なので「教えた」でよい。効き目の言い方（no man will harm you など）は入っていない。
- 合うか：提案（決められることと決められないことに分ける）と同じ向き。
- 権利：Long。public_domain で正しい。passage_id enchiridion:1 は形に合う。

### 12. SJ-seneca-ira-3-36（dwelling_on_mistake）— OK

- 読んだ所：『怒りについて』第3巻 XXXVI（#on-anger-book-3-chapter-36）。I make use of this privilege, and daily plead my cause before myself: when the lamp is taken out of my sight, and my wife, who knows my habit, has ceased to talk, I pass the whole day in review … I conceal nothing from myself … I pardon you this time: see that you never do that anymore … do not for the future argue with ignorant people … in dealing with other cases of the kind, you should look carefully …
- 文：毎晩（daily と灯りの時）、妻が話をやめると（has ceased to talk）、言ったことしたことを隠さず振り返り、今回は許す・もうするな、次に似た場面でどうするか、で本文どおり。眠りの心地よさの所は入っていない。
- 合うか：的の答え（次にどうするかは決められる）・提案（起きたことと、次に同じ場面でどうするかを書く）に合う。「もうするな」は、まず「今回は許す」と並ぶので、責める向きだけには聞こえない。
- 権利：Stewart。public_domain で正しい。出典の版は 3 と同じ。

### 13. SJ-franklin-errata（dwelling_on_mistake）— 直した

- 読んだ所：自伝の第2章（兄との年季の約束を破ったことを one of the first errata of my life）、第4章（ヴァーノンの金に手を付けたことを one of the first great errata）、第6章（ミス・リードに手紙を書かなかったこと・小冊子の印刷・ある女性への振る舞いを errata・erratum）、第7章（ヴァーノンに元金と利子を返し so that erratum was in some degree corrected）、第8章（結婚して Thus I corrected that great erratum as well as I could）。errat の語は全部で7か所（第2・4・6・7・8章。序文・注には無い）。
- 文：本文どおり。「本の正誤表を指す言葉」は語の意味の説明で、フランクリンについての事実を足してはいない。
- 問題：URL が第7章だけで、エラータと呼ぶ所（第2・4・6章）と第8章が出ない。
- 直した欄：
  - source_url：`https://standardebooks.org/ebooks/benjamin-franklin/the-autobiography-of-benjamin-franklin/text/single-page`（全文が一つの頁。検索の索引に出る URL）
  - check_note：URL が第7章だと書いた所を、single-page と頁内検索の言い方に書き直した（check_note は鍵に入らない）。
- 合うか：過ちを書き留め、いくつかはのちに正したと書いた行いで、的の答えに合う。中身（お金・結婚・振る舞い）は文に入っていない。
- 権利：public_domain で正しい。

### 14. SJ-soseki-kojinshugi（future_worry_stuck）— 直した

- 読んだ所：「私の個人主義」（大正三年十一月二十五日、学習院輔仁会での講演）の前半。何をしてよいか少しも見当がつかず霧の中に閉じ込められたように立ちすくんだ、その不安を抱いて大学を出て、同じ不安を連れて松山から熊本へ、外国まで渡った、ロンドン中を探しても見つからず下宿の一間で考えた、そのとき文学とはどんなものかという概念を根本的に自力で作り上げるほかないと悟った、文芸に対する自分の立脚地を新しく建てるために、文芸とは全く縁のない書物を読み始めた。
- 問題：①「文学とは何かを自分の力で作り上げる」は本文の「その概念を…自力で作り上げる」を縮めすぎて、文として意味が取りにくい。②「そのための本」は、文学の本と取られうる（本文は文芸と縁のない本）。
- 直した欄：
  - text_ja：`夏目漱石は学習院での講演で、何をすればよいか見当がつかない不安を抱えたまま松山・熊本と移り、ロンドンの下宿で、文学とは何かという考えを自分の力で作り上げるほかないと悟り、そのために文芸とは縁のない本を読み始めたと語った。`（110字）
- 合うか：先が見えずに立ちすくんだ人が、することを決めて始めた話で、的に合う。「不安が全く消えた」の所・神経衰弱の所は入っていない。研究の言葉（本文の「科学的な研究」）も入れていない。
- 権利：漱石（1916 年没）。public_domain で正しい。底本（ちくま日本文学全集 1992）は表記を改めた版で、本文の権利は切れている。person_id aozora:person:000148 は形に合う。
