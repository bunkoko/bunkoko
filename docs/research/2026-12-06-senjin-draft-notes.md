# 先人の台帳の下書きのメモ（2026-12-06、Claude の下書き役）

下書き：docs/research/2026-12-06-senjin-source-drafts.json（14 行。どれも status は付けていない＝オーナーが押すまで台帳に入らない）。
決まりは docs/senjin.md・設計 §7。config/senjin.csv とほかの設定ファイルは触っていない。

## 確かめ方（この環境で開けたもの・開けなかったもの）

- この環境からは、Standard Ebooks・青空文庫・Project Gutenberg・Founders Online のサイトそのものは開けなかった（ネットワークの許可が無い）。
- 代わりに、同じ本文の元のファイルで確かめた。
  - Standard Ebooks の本：GitHub にある Standard Ebooks の原本（raw.githubusercontent.com/standardebooks/…/src/epub/text/*.xhtml）。自省録と論語は、プロジェクトの分け方（src/koten/ref/standardebooks.py の split_meditations・split_analects）で段落と章の番号を出した。
  - 青空文庫の本：青空文庫の zip の中のテキストを集めた GitHub の写し（aozorahack/aozorabunko_text、2023-03-22 の版）を git で必要なファイルだけ取った。オーナーは source_url の青空文庫の図書カードから本文を開いて確かめる。
- source_url は、オーナーがスマホで開く公式のページ（Standard Ebooks の章のページ、青空文庫の図書カード）にした。Standard Ebooks の章ごとの URL（…/text/book-4 など）は、検索で出た同じ本の …/text/endnotes・…/text/single-page と同じ形から作った。開けないときは本のページ（…/text）から章を選ぶ。
- 自省録は、この版に節の番号が無い。passage_id は canon.yaml の決まりどおり「巻.p段落」（例 meditations:4.p26）にし、通例の節番号（4.24 など）は確かめていない番号として source_where と check_note にだけ書いた。
- セネカの Standard Ebooks 版は、Wikisource の書き起こしと Internet Archive の画像をもとに作られている（同版の奥付）。ウィキペディアではないが、気になる場合は外す。
- interp_id はどの行も空（renderings.csv に行が無い）。原文・訳はどの欄にも書いていない。英語の短い語句は evidence に、本文の場所を示すためだけに書いた（どれも権利の切れた本）。
- 検証：作業用の設定の写しに senjin.csv（status draft）として書き、`read_senjin` が通った（14 行）。`koten sources page --drafts …` でページが作れた（先人の行 14）。作業用の写しで全部の行に「合っている」を押した形の `merge_checks` も通った（台帳の本物は触っていない）。

## 行ごと

| 行 | 人 | 型 | 行い（一行） | 出典と URL | 確かめ方 | 権利 |
|---|---|---|---|---|---|---|
| SJ-marcus-meditations-4-p26 | マルクス・アウレリウス | work_overload | 少ないことだけをせよという言葉を、要ることをせよと言い直し、そのつど要らないことではないかと問えと書いた | 自省録 第4巻（Long 訳）https://standardebooks.org/ebooks/marcus-aurelius/meditations/george-long/text/book-4 | 第4巻の Occupy thyself with few things で始まる段落を読んだ | public_domain |
| SJ-franklin-daily-scheme | ベンジャミン・フランクリン | work_overload; after_work_mind | 帳面に一日の時間割を書き、朝は仕事の段取り、夕方は片付け・夕食・音楽や会話・一日の振り返りにあてた | 自伝 第9章 https://standardebooks.org/ebooks/benjamin-franklin/the-autobiography-of-benjamin-franklin/text/chapter-9 | 第9章の時間割の表（The Morning・Evening）を読んだ | public_domain |
| SJ-seneca-pollio-tenth-hour | アシニウス・ポッリオ（セネカの記録） | after_work_mind | 第十時を過ぎると仕事に手を付けず、新しい心配ごとが起きないように手紙も読まなかった | セネカ『心の平静について』第17章（Stewart 訳）https://standardebooks.org/ebooks/seneca/dialogues/aubrey-stewart/text/on-peace-of-mind#on-peace-of-mind-chapter-17 | 第17章の Asinius Pollio の所と、同版の注94（日の最後の二時間）を読んだ | public_domain |
| SJ-marcus-meditations-5-p9 | マルクス・アウレリウス | overload_mind | すべてをやり遂げられなくても落胆せず、しくじったら立ち戻り、多くが本性にかなっていればよしとせよと書いた | 自省録 第5巻 https://standardebooks.org/ebooks/marcus-aurelius/meditations/george-long/text/book-5 | 第5巻の Be not disgusted で始まる段落を読んだ | public_domain |
| SJ-confucius-lunyu-3-15 | 孔子 | no_coworker_to_talk; job_change_weekday | 大廟で一つ一つのことを尋ね、礼を知らないのかと言われて、これが礼だと答えた | 論語 第3篇第15章（Legge 訳）https://standardebooks.org/ebooks/confucius/analects/james-legge/text/chapter-3#chapter-3-15 | chapter-3-15 の節を読んだ | public_domain |
| SJ-fukuzawa-eigaku-tomo | 福沢諭吉 | no_coworker_to_talk | オランダ語が役に立たないと知り、蘭学の仲間に英語を一緒に学ぼうと相談して回り、応じた原田敬策と学び始めた | 福翁自伝「大阪を去て江戸に行く」https://www.aozora.gr.jp/cards/000296/card1864.html | 窓見出し「英学の友を求む」の段を読んだ | public_domain |
| SJ-fukuzawa-eigaku-hosshin | 福沢諭吉 | future_worry_stuck | 横浜で落胆したが翌日に英語を学ぶと決め、教える人に通い、だめなら辞書で一人で読んだ | 同上 | 「英学発心」「小石川に通う」「蕃書調所に入門」の段を読んだ | public_domain |
| SJ-confucius-lunyu-2-17 | 孔子 | job_change_weekday | 由（子路）に、知っていることは知っている、知らないことは知らないと認めるのが知ることだと教えた | 論語 第2篇第17章 https://standardebooks.org/ebooks/confucius/analects/james-legge/text/chapter-2#chapter-2-17 | chapter-2-17 の節を読んだ（Legge の Yû＝由＝子路） | public_domain |
| SJ-marcus-meditations-12-p19 | マルクス・アウレリウス | job_change_regret | 正しくないならするな、本当でないなら言うな、と書いた | 自省録 第12巻 https://standardebooks.org/ebooks/marcus-aurelius/meditations/george-long/text/book-12 | 第12巻の If it is not right で始まる段落を読んだ | public_domain |
| SJ-franklin-thirteen-virtues | ベンジャミン・フランクリン | job_change_regret | 身に付けたい徳を13の名前にまとめ、それぞれに短い心得を書き添えて一覧にした | 自伝 第9章（URL は上と同じ） | 第9章のはじめの徳と心得の一覧を読んだ | public_domain |
| SJ-epictetus-enchiridion-1 | エピクテトス | future_worry_stuck | 物事を力の及ぶものと及ばないものに分け、つらく見えることはまずどちらかを確かめよと教えた | 提要 第1章（Long 訳）https://standardebooks.org/ebooks/epictetus/short-works/george-long/text/the-enchiridion#the-enchiridion-1 | 第1章の2段落とも読んだ | public_domain |
| SJ-seneca-ira-3-36 | セネカ | dwelling_on_mistake | 毎晩その日の言動を隠さず振り返り、今回は許す・もうするな、次に似た場面でどうするかを自分に言い聞かせた | セネカ『怒りについて』第3巻第36章 https://standardebooks.org/ebooks/seneca/dialogues/aubrey-stewart/text/on-anger#on-anger-book-3-chapter-36 | 第3巻36章を読んだ | public_domain |
| SJ-franklin-errata | ベンジャミン・フランクリン | dwelling_on_mistake | 若いころの過ちを正誤表の言葉（エラータ）で呼んで書き留め、いくつかにはどう正したかも書いた | 自伝 第2・4・6・7・8章 https://standardebooks.org/ebooks/benjamin-franklin/the-autobiography-of-benjamin-franklin/text/chapter-7 | errata・erratum の箇所と、第7章・第8章の正したと書く箇所を読んだ | public_domain |
| SJ-soseki-kojinshugi | 夏目漱石 | future_worry_stuck | 何をすればよいか分からない不安を抱えて松山・熊本と移り、ロンドンの下宿で文学を自力で考え直すほかないと悟り、本を読み始めたと語った | 講演「私の個人主義」https://www.aozora.gr.jp/cards/000148/card772.html | 講演の前半（霧の中〜自己本位）を読んだ | public_domain |

どの行も、出典にある効き目の言い方（「ゆとりが増える」「不安が消えた」「よく眠れる」など）は文に入れていない。行の中身の注意は、行ごとの check_note に書いた。

## 型ごとの数と、少ない型

- work_overload 2・overload_mind 1・after_work_mind 2・no_coworker_to_talk 2・job_change_weekday 2・job_change_regret 2・future_worry_stuck 3・dwelling_on_mistake 2。
- overload_mind が 1 行だけなのは、ほかの候補（下の「外した候補」のフランクリンの徳の帳面・論語の曾子の三省）が、毎日自分の過ちを数える手で、答え（判決ではなく記録）と向きが逆に聞こえるため。
- 行が 0 の型は無い。
- 転職の2つの型には、辞めた人・残った人の話を入れず、どちらにも寄らない行だけにした（2026-12-04 の見直しで徒然草188段・方丈記・ジョブズを外したのと同じ考え）。

## 外した候補

| 候補 | 外した理由 |
|---|---|
| 徒然草（第52段・第75段・第92段・第108段・第188段） | 青空文庫に原文が無く、あるのは佐藤春夫訳の現代語訳（card61411）だけ。その本文はこの環境で開けず、写し（2023年版）にもまだ無いので、本文で確かめられなかった。Mac で現代語訳か原文の版を開いて確かめれば候補になる（第52段は no_coworker_to_talk・job_change_weekday、第92段・第108段は future_worry_stuck、第75段は after_work_mind に合いそう）。入れる前に canon.yaml の tsurezure の author_id を書く（decisions 2026-12-06） |
| フランクリンの Moral Algebra（1772年9月19日のプリーストリー宛の手紙） | Founders Online がこの環境で開けず、本文を確かめられなかった |
| ダーウィンの結婚するかしないかのメモ | Darwin Correspondence Project が開けない。中身も結婚の話で、型に合わない |
| 漱石「入社の辞」 | 本文は確かめた（入社の相談を受けて担う仕事を尋ねた、成功するかは分からないと書いた）。ただ大学を辞めた話で辞める側に寄り、給料と病気の話が混じるので外した |
| フランクリンのジャントー（金曜の晩に仲間と問いを出し合う会。自伝 第7章） | 本文は確かめた。話す中身が道徳・政治・自然の問いで、仕事の悩みを聞いてもらう形と違うので、孔子・福沢を先にした（予備） |
| フランクリンの徳の帳面（徳ごとの表に、毎日の過ちを黒い点で記した。第9章） | 本文は確かめた。過ちを毎日数える手なので、overload_mind の答えと逆に聞こえるおそれ |
| フランクリンの「まだらの斧」の話（第9章） | 本文は確かめた。あきらめることを戒める込み入った話で、短い一文にすると逆の意味に取られる |
| 自省録 7.p8（先のことに心を乱すな）・8.p38（一生のことを一度に思うな） | 本文は確かめた。future_worry_stuck の予備。8.p38 は続けて自分の心を叱れと書くので、責める向きが混じる |
| 論語 6.2（顔回は同じ過ちを二度しなかった） | 本文は確かめた。ミスを引きずる人に「二度と間違えるな」と聞こえるおそれ |
| 論語 1.4（曾子の日に三度の振り返り） | 本文は確かめた。毎日自分を省みる手で、ミスを引きずる人・自分を責める人には向きが合わない |
| 渋沢栄一『論語と算盤』 | 青空文庫の写しの中で場所を確かめられなかった（本文を読んでいない） |
| マキャヴェッリのヴェットーリ宛の手紙（夕方に着替えて古典を読む） | 権利の切れた訳の本文を、この環境で開ける所に見つけられなかった |
| オスラーの講演 A Way of Life（日ごとに区切る） | 本文が開けない。職業の言い方（医師）が研究の言葉の決まりに当たる |
| ジョブズ・エジソン | 今回は調べていない（ジョブズの講演は 2026-12-04 の見直しで辞める側に寄るとして外されている。今の人の講演は権利がある） |
