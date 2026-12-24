# 足す検証 39 個の道具づくりの計画（指令役が使う）

> 進め方: 指令役が、この会話の中で、上から順に自分で作る（試験を先に書く）。終わったら、別の目で 1 回点検する。
> 決まり（値動きを見る前に登録したもの）は `docs/jquants_added.md`。この計画は、それを「どのファイルに・どの名前で」作るかだけを決める。
> 決まりとこの計画が食い違ったら、決まりが正しい。

**目当て:** `docs/jquants_added.md` の 39 個を、点検（何度でも）→ 1 回だけの計算 → 報告まで、Mac の `./cfd jquants added` で動かせるようにする。

**作り:** 値段・会社の数字・配当・持ち方の数え方を、番号によらない土台として先に作る。番号ごとの違いは「選び方」の小さな関数だけにして、
どの番号も、同じ土台・同じ判定・同じ報告を通す。登録済みの 6 つの部品（`cfdbot/survivorship.py`・`recheck.py`・`fins_events.py`）は、読むだけで変えない。

**使うもの:** Python・numpy・pandas（39 番だけ scikit-learn。もう入っている）。新しい部品は足さない。

## どの部品にも当てはまる決まり

- 選ぶときに使えるのは、選ぶ日 s の夜までに分かることだけ。例外は、決まりに書いてある 3 か所（1.4 の「これからの分割」・JM-10 の ②・JM-39 の配当の予想の変化率）だけ
- 開示・届出は、20 時より後なら次の日のもの。時刻が無ければ、その日のもの
- 売り買いは、その日の始値。値動きは、昼と夜をそれぞれ ±30% にそろえて掛ける
- 画面と報告に出すのは、数・項目の名前・まとめた成績だけ。点検（`--check`）は、成績を 1 つも出さない
- 1 回だけの計算は、`RECHECK_DONE.json` があり、指令役が道具に書いた番号だけ。済んだ番号は `ADDED_DONE.json` に書いて、もう計算しない
- 登録した数字（日数・割合・期間・コスト・線）は、決まりの章の番号を添えて、`cfdbot/added/` の定数に 1 回だけ書く
- 試験は、作ったデータだけで。1 つの試験は数秒まで

## いちばん間違えやすい所（先に試験を書く）

1. **先を見てしまう**: s より後の行（開示・届出・値段・一覧）を消しても、選ぶ会社が変わらない（値段は、分割の倍率だけを残して消す）。番号の全部で、同じ試験を回す
2. **分割・併合**: 決算短信の期の終わりと開示の日の間・続けて 2 回・期の途中・これからの併合で、時価総額と予想の配当が 2 倍や 10 倍にずれない
3. **消えた会社・売れない日**: 持っている間に上場をやめた株・売る日に値段の無い株・同じコードが別の会社で戻る株で、値下がりが消えない・別の会社の値動きが混じらない
4. **同じ日に 2 つ出た開示**: 番号の付き方を入れ替えても、同じ答えになる。半年分だけを直した書類で、通期の予想が消えない
5. **数え方の足し算**: 1 つの組の d の合計が「持ち終わったときの差 − コスト」になる。前の組から続けて持つ会社の売り買いは、差の分だけ

## ファイルの分け方

| ファイル | 受け持ち |
|---|---|
| `cfdbot/added/holdings.py` | 31 番の、届出の 2 つの欄（EDINET）。**できた** |
| `cfdbot/added/prices.py` | 値段の表の足し分（高値・安値・上限と下限の印・時価総額）、朝から朝までの値動き、買えない・売れない日、上場をやめた後 |
| `cfdbot/added/company.py` | 開示を順に読んで「その日までの、いちばん新しい数字」を作る。分割の直し・時価総額・予想の配当 |
| `cfdbot/added/payouts.py` | 決算短信から作る配当の表 |
| `cfdbot/added/book.py` | 組・枠・1 件に同じ額・コスト・くらべる組・でたらめな選び直し |
| `cfdbot/added/picks.py` | 別データの要らない 25 個の選び方と、対象の会社 |
| `cfdbot/added/extra.py` | 別に取るデータの取得（使う項目だけを残す）と読み込み |
| `cfdbot/added/picks_extra.py` | 別データの要る 13 個の選び方 |
| `cfdbot/added/study.py` | 点検と止める線・判定・参考の列・束ねる 40 番・報告・1 回だけの止め |
| `scripts/jquants.py` | `added --check`・`added --fetch`・`added`（引数を読むだけ） |

## 部品どうしの約束（名前と形）

```python
# prices.py
Prices(index, codes, grow, stop, sell_at, priced, can_buy, lives, over, unplaced)   # grow は、行が 1 つ多い。b に買った会社の t の朝の値打ち = grow[t] / grow[b]
load_extra(root, panel) -> Extra;  narrow(panel, extra, codes);  of(panel, extra, dividends, adjusted, clip=0.30, at="open", drop_last=0) -> Prices

# company.py
load(root, plan) -> DataFrame;  build(t, raw, factor, way) -> Company   # Company.as_of(s).v["cap" など]・.events（発表の表）・.counts（点検の数）

# payouts.py
table(company, until=None) -> (DataFrame[code, ex_date, amount, how], 数)

# world.py
read_lists(root, plan) -> (一覧, 使わなかった日);  build(panel, extra, lists, company, prices, adjusted) -> World
World.target(b, size, finance, median, traded);  .ends(since, until, months);  .change(a, t);  .spread(s)

# picks.py・news.py・learn.py
plan(w, 番号) -> Plan(form, groups, rows, notes);  refs(w, 番号, plan) -> {参考の列の名前: Plan};  learn.jm39(w) -> Plan

# book.py
Form(slots, ramp, keep, side, cash, last);  Group(b, e, pool, pick, draw, slot, exits, kind, base)
run(p, groups, form, seed, bench) -> Result(months, gross, turn, rand, sides, unit, items, counts);  Result.net(side)
```

`Context` は、`Prices`・`Company`・対象の会社・一覧・別データをまとめたもの。番号の関数は、これだけを見る。

## 作る順番（1 つ済むごとに、試験を通して、枝に送る）

- [x] **1. 31 番の届出の文**（`holdings.py`・`./cfd edinet holdings`・試験 85 個）
- [x] **2. 値段**（`prices.py`。試験 18 個）。試験: 1 日の分 ＝ 昼 × 夜（それぞれ ±30%）／権利落ちの日の朝に買った組は配当を受けず、前の日からの組は受ける／上場をやめた株は最後の終値で止まる／60 営業日の空きの後に戻ったコードは、前の組では数えない／上限に張り付いた日は買えない・下限に張り付いた日は次にふつうに付いた日の朝で売れる
- [x] **3. 会社の数字**（`company.py`。試験 31 個）。試験: 決まり 1.3 と 1.4 の文を 1 つずつ（同じ日の順番・予想を決算期ごとに覚える・半年分と通期を別に・空の予想は空・400 日と 200 日・分割の 4 つの場合・これからの併合と分割・無配は 0 円のまま）
- [x] **4. 配当の表**（`payouts.py`。試験 29 個）。試験: 四半期と期末・空なら足さない・出る前に消えた会社は予想で・権利落ちの日の 3 つの時代・分割をまたぐ金額・株価の 20% 以上は足さない
- [x] **5. 持ち方**（`book.py`。試験 41 個。決まりの文を 1 日ずつなぞった別の数え方とも、くらべた）。試験: 組の d の合計 ＝ 終わりの差 − コスト／続けて持つ会社の売り買いは差の分だけ／はじめの枠のそろわない間／1 件に同じ額／でたらめな側が、残す数をそろえる／最初と最後の、10 日に満たない月
- [x] **6. 25 個の選び方**（`world.py`・`picks.py`・`news.py`・`learn.py`。試験 14・27・19・10 個と、25 個ぜんぶを通す `test_added_ahead.py` 2 個）。試験: 効き目を入れた会社だけが選ばれる・先を見ていない（番号の全部）・仲間が足りない日は組を作らない・番号ごとの細かい決まり（決まりの 10 章の一覧）
- [x] **7. 点検・判定・報告・1 回だけの止め**（`judge.py`・`checks.py`・`ready.py`・`measure.py`・`report.py`・`study.py`）と、`./cfd jquants added --check`・`added`。試験: 止める線で、その番号だけが止まる／番号の印／`RECHECK_DONE.json` が無ければ動かない／指令役が書いた番号のほかは動かない／点検に成績が出ない
- [x] **8. 別データの取得**（`extra.py`・`added --fetch`。試験 27 個と、コマンドの試験）。試験: 番号ごとの入口と引数・使う項目だけが残る・続きから・同時に 1 本
- [x] **9. 13 個の選び方**（`picks_extra.py`・`news_extra.py`・`funds.py`。試験 26・11・14 個と、「選ぶ日より後のデータを消しても変わらない」の `test_added_ahead.py`）と、その点検と止める線（`checks_extra.py`。試験 25 個）。1 行ずつわざと壊して、試験が気づくかも見た
- [x] **10. 束ねる 40 番**（`bundle.py`。試験 10 個）・全部の試験・別の目での点検（読み手 8 人と、直した後に 2 人・指摘 73 件。直した所は `docs/jquants_added.md` 11 章の道具 ⑪）・Mac の手順（`CLAUDE.md` の「足す検証の点検をして」「届出の文を取って」「足す検証のデータを取って」の行）

7 まで済んだら、無料で取れたデータで、Mac の点検を 1 回する（その間に 8〜10 を作る）。10 まで済んで、点検を読んだ後に、「契約してください」。
