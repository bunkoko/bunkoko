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
