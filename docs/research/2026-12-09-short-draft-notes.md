# 短い言い方の下書きのメモ（2026-12-09、W0007）

下書き：docs/research/2026-12-09-short-source-drafts.json の short（19 行）。元の行（config/）は触っていない。

## 研究（6 行）
元の行の claim_ja・population_ja・limits_ja だけを見て書いた（論文は開いていない）。
- 画面の限界の要点は 40 字までなので、limits_ja の大事な断りを選んで詰めた。落とした断り：
  - FN-detachment-experiment-2020：「うまくいったことを思い出した人も嫌な気分が下がった」「働く人ではよい気分は別の組のほうが大きく上がった」（説明欄の全文に残る）。
  - FN-task-accomplishment-2025：「関係が大きめに出たかも」。
  - FN-unfinished-tasks-2017：「学歴の高い人たち」「原因か・ほかの人に当てはまるか」。
  - FN-self-coldness-stress-2018：「仕事の量・仕事が終わらない日は調べていない」。
- FN-self-coldness の say_ja は claim の「孤立」「のみこまれる」を「など」でまとめた。
- 「5日間・14週の自己申告」は、本人が答えたもの、という意味で書いた（元は「自分で答えた」「毎晩尋ねた」）。

## 系列・統計（8 行）
config/stat_series.csv・stats.csv の label と unit だけ。「雇用者」「労働者」「割合」「人数」「強い」を label どおり残した。
- lfs_weekly_hours は平均の時間、shuro_paid_leave は「付与された日数のうち取った日数の割合」（label の取得率の定義どおり）。
- anzen_stress_workload・anzen_r7_amount は、強いストレスがある人を 100 としたときの割合（「のうち」で言った）。

## 昔の人（5 行）。ウィキペディアは使っていない
開いた資料（koten.net.Fetcher 経由。Standard Ebooks の原本）：
- マルクス：https://raw.githubusercontent.com/standardebooks/marcus-aurelius_meditations_george-long/master/src/epub/text/endnotes.xhtml （注：「his predecessor, the Emperor Antoninus Pius」「The emperor had no brother」）。本文の book-1.xhtml・titlepage・colophon も見たが、皇帝と明記しているのは注。
- フランクリン：https://raw.githubusercontent.com/standardebooks/benjamin-franklin_the-autobiography-of-benjamin-franklin/master/src/epub/text/chapter-2.xhtml （「my father to make me a printer」「our printing-house」）。
- ポッリオ：https://raw.githubusercontent.com/standardebooks/seneca_dialogues_aubrey-stewart/master/src/epub/text/on-peace-of-mind.xhtml （「that great orator Asinius Pollio」）。
迷った所：
- マルクスは、序文や本文に「皇帝」と書いた所が見つからず、巻末の注（訳者ロングの注）の「the Emperor」でしか確かめられなかった。
- フランクリンは「印刷の仕事を身につけた」（父が印刷屋にすると決めた・兄の印刷所で働いた）までが資料の言えること。のちに自分で印刷所を持ったことは、開いた章では確かめていないので書かなかった。「自分の人生を書き残した」は本の題と第1章の手紙（息子への手紙）による。
- source_url は、マルクス・フランクリンは行の source_url と違う章（注・第2章）にした。ポッリオは行と同じ。

## 見直し（2026-12-09、見直し役）
19 行すべてを元の行（config/findings.csv の claim_ja・population_ja・limits_ja、stat_series.csv・stats.csv の label・unit、senjin.csv）と照らした。直したのは 17 行（読む文・画面の要点を直したのは研究 5 行と数字 7 行、出典の欄だけ直したのは昔の人の 5 行。直していないのは FN-detachment-demands-2017 と anzen_strong_stress）。どの行にも check_note を書いた。限界の要点は 80 字までとして、40 字で落ちていた断りを戻した。直したあと `koten sources page --drafts …` でページを作り、エラー 0（短い言い方 19 件）。

### 研究（6 行。直したのは 5 行）
- FN-task-accomplishment-2025：限界に「毎晩まとめて尋ねたので関係が大きめに出たかも」を戻した。調べた人に集め方の断り「研究者の知人のつてで集めた」を戻した。一文は直していない。
- FN-self-coldness-stress-2018：限界に「仕事の量や仕事が終わらない日のことは調べていない」（仕事の量の回なので大事）と「一度尋ねた」を戻した。一文は claim の「多いと答えた」に合わせて「答えた人ほど」に。
- FN-detachment-experiment-2020：一文の「趣味や仕事から離れた別のこと」は「趣味や仕事」から離れる、と聞き違えるので「趣味か、その日のことから離れた別のこと」に分けた（大学生もいるので「仕事から」を「その日のことから」に）。比べた相手に claim の「一日の流れ」を戻した。限界に「働く人ではよい気分も下がった」「うまくいったことを思い出しても嫌な気分は下がった」「研究室で」「その晩」を戻し、「何もしない組」を元の「何も言われない組」に。調べた人に「地域で募った」を戻した。
- FN-detachment-offhours-2017：調べた人に、一文の後半（時間外の仕事）を支える 4,736 人が抜けていたので足した。限界に、メモに書かれずに落ちていた「研究ごとに関係の強さのばらつきが大きい」を戻した。
- FN-unfinished-tasks-2017：限界に「学歴の高い人たち」「原因かどうかも、ほかの人に当てはまるかも不明」を戻し、「はっきりせず」を「関係ははっきりしない」に。
- FN-detachment-demands-2017：直していない（claim・population・limits と合っている）。

### 数字（8 行。直したのは 7 行）
- lfs の 3 行：「雇用者」は耳では雇う側と聞き違えやすいので、label の言い換え「雇われて働く人」にした（範囲は同じ）。割合の行は「雇われて働く人のうち」の形に、平均の行は「時間の平均」に。
- shuro_paid_leave：「付与された」を「与えられた」に、label の「実際に」を足した。
- anzen_stress_workload・anzen_r7_amount・anzen_r7_amount_20s：「ある人のうち」だと仕事に限らない人全体のストレスと聞こえるので、label どおり「仕事で」「労働者」を足した。20 代の行は 40 字に収めるため「挙げた割合」。
- anzen_strong_stress：直していない。

### 昔の人（5 行。文は直していない。出典の欄を直した）
資料は koten.net.Fetcher で raw.githubusercontent.com の Standard Ebooks の原本を取り直した（scratchpad の rev6/src。ウィキペディアは使っていない）。
- マルクス・アウレリウス（2 行）：本文で確かめられた。第10巻の第34段落に 'when thou hast looked on thyself, think of any other Caesar'（自分を見たら、ほかのカエサル＝皇帝を思え）があり、同じ段落への訳者の注98 は書き手を 'the emperor' と呼ぶ。ローマは第6巻の第44段落 'so far as I am Antoninus, is Rome'。source_url・source_where・evidence を巻末の注から第10巻に替えた。第6巻の第30段落の 'made into a Caesar' は「皇帝風に染まるな」という戒めで、皇帝だったとはそれだけでは読めないので使わなかった。段落の数え方は元の行（第4巻の第26段落）と同じ（第6巻の第30段落が注の「Book VI, ¶30」と合う）。
- フランクリン（2 行）：「身につけ」の根拠として第2章の 'I made great proficiency in the business' を、「自分の人生を書き残した」の根拠として第1章の息子への手紙 'the circumstances of my life… I sit down to write them' を evidence に足した。行いの文（errata の行）も自伝の話なので、語りで「自伝」が重ならないようつなぎで気をつける。参考：第1章の同じ段落に 'emerged from the poverty and obscurity in which I was born' もあり、「貧しい家に生まれ」も本文で言える（今回は足していない）。
- ポッリオ：本文の第17章に 'I remember that great orator Asinius Pollio' があるのを確かめた。確かめた場所の「第17節」を元の行どおり「第17章」に。行いの文にも「弁論家の」が入るので、語りで重ねないようつなぎで気をつける。

### 確かめられなかったこと
- standardebooks.org の章のページ（book-10・chapter-2 など）は、この環境からは開けない（通信先が許されていない）。URL の形はオーナーが確かめた元の行（text/book-4・text/chapter-9）と同じ。
