# 短い言い方の台帳の書き方（config/short_lines.csv）

語りは、研究・数字・昔の人の「どんな人か」を、長い正確な文のまま読むと聞きにくくなります。そこで、元の台帳の行を「語りでそのまま読める短さ」に言い直した文を、この台帳に持ちます。読めるのは、**あなたが確かめた行だけ**です。AI が書いた文が、確かめなしで台本に入ることはありません。

台本がこの台帳を読む作りは、次の段（段3-2）です。それまでは、台本は今までどおり、研究の台帳の記号（`{{finding:ID}}`・`{{finding_src:ID}}`）の文と、調べた人・限界の記号の文で話します。

## 何を言い直すか（kind）

| kind | 元の台帳 | 書く欄 | 決まり |
|---|---|---|---|
| finding（研究） | config/findings.csv | say_ja・pop_point_ja・limits_point_ja | say_ja は 20〜90字で「。」で終える（である調）。pop_point_ja（画面に出す「調べた人」の要点）は 40字まで、limits_point_ja（画面に出す「限界」の要点）は 80字まで。どちらも名詞の形で、「。」で終えない。limits_point_ja は「・」でつないでよい |
| series（数字の系列） | config/stat_series.csv | say_ja | 40字まで。名詞の形（例：「週60時間以上働く人の割合」）。増え方の言葉（増えた・減った など）は書かない |
| stat（数字） | config/stats.csv | say_ja | series と同じ |
| senjin（昔の人） | config/senjin.csv | who_ja・source_url・source_where・evidence | who_ja は「どんな人か」を1文で、60字まで、「。」で終える。出典とその確かめた場所を必ず書く（ウィキペディアは出典にできない。書き方は docs/senjin.md の「出典にしてよい資料」と同じ） |

どの種類にも共通の決まり：文に出る数字は元の行にある数字だけ。効き目の約束（「効く」など）・「」の引用・除外カテゴリ（医療・自傷・お金の判断・法律相談など）の言葉は書きません。です・ます では終えません。その種類で書かない欄は空にします。

## 台帳の列

short_id（`kind:ref_id` の形。例：`finding:FN-xxxx`）・kind・ref_id（元の行の ID）・say_ja・pop_point_ja・limits_point_ja・who_ja・source_url・source_where・evidence・ref_sha・status・checked_by・checked_at・checked_sha・note。

- ref_sha は、言い直した元の行の指紋です（研究は claim_ja・population_ja・limits_ja、数字は label・unit、昔の人は person_ja・text_ja・source_url）。
- status は verified か draft。台本で使えるのは、verified で、checked_by が「オーナー」で、checked_sha が今の行の指紋と合う行だけです。
- **元の行の文が変わると、短い言い方は使えなくなります**（ref_sha が今の元の行と合わなくなる）。チェックの跡が付いたままでも使えず、`koten short todo` にもう一度出てきます。短い言い方の文を直したときも、checked_sha が合わなくなって外れます。
- 1行でも決まりに合わないと、読み込みは全部を赤で出して止まります。

## 流れ

ア．Mac で、回に要る短い言い方のうち、台帳に無い行・確かめ直しが要る行を書き出して GitHub に入れます。

```sh
cd /Users/bunkoko/koten
git pull
uv run koten short todo --episode latest
git add docs/checks
git commit -m "確かめが要る短い言い方"
git push
```

`docs/checks/（回の ID）-short.json` ができます。元の行が Mac に無いときは、止まって「git pull で最新の台帳を取ってから」と出ます。

イ．Claude が下書きを作ります（調べ役が下書き、別の担当が元の文と見比べて見直す）。下書きは docs/research/ のファイルの `short` の欄に入ります。

ウ．Claude が `uv run koten sources page --todo docs/checks/（回の ID）-short.json` で確かめのページを作り、アーティファクト「統計と研究の確かめ」に載せます。

エ．スマホで押します。「短い言い方」のカードに、元の行と「台本に入る形」が並びます。
- 「元の文と比べ、言っていないことを足していない・大事な断りを落としていないと確かめた」にチェックを入れると「合っている」を押せます。
- 昔の人のカードは、もう1つ「出典の本文で、『どんな人か』が書いてあることだけだと確かめた」にもチェックを入れます。出典を開いて、本文で見ます。
- 言い回しを直したいときは「言い方を直す」から直せます。直した文が台帳に入ります。

オ．Claude が結果を JSON にして `uv run koten sources merge --todo docs/checks/（回の ID）-short.json --from その JSON` で取り込み、config/short_lines.csv を commit・push します。

## 台帳に入る条件

- **「合っている」を押した行（必要なチェックを入れたもの）だけ**が入ります。`--accept-rest` を付けても、短い言い方の行は入りません。押していない行は何も書きません。
- 台帳が決まりに合わなくなる取り込みは、何も書かずに止まります。
- 短い言い方だけ（または研究だけ）を取り込むとき、stats.csv や stat_series.csv を書かないなら、その2つの全体の確かめはしません（その2つの今の問題で、関係ない取り込みが止まらないようにするため）。
