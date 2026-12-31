# cfdbot — 原油・銀 CFD 向け自動売買アルゴリズム

> **2026-11-10 の注**: この文書は 2026-10-04 より前の設計のままで、今の実際と合わない所があります。今の EA は 4 銘柄（金・銀・WTI・ブレント）とも「日足のタートル 55/20 ＋ 行き過ぎの回避」（`config/baselines/turtle55_d1_ext.json`）で、学習（毎月の再学習）は基準に届かなかったので使っていません。量は、デモが 1 回の損失 1.5%・高値から 25% で停止、本番は 1 回 2%（最初の 3 か月は半分の 1%）・40% で停止（2026-10-23 の決定）。今の手順は `docs/operations.md`、検証の全体のまとめは `docs/stocktake_20261110.md`。

ボラティリティの高い商品 CFD（WTI・ブレント原油、銀）向けに、
**Mac で研究・最適化（Python）→ MT5 の EA で発注** する構成のツール一式。
Windows は不要: EA のコンパイル・テスト・デモの試運転は Mac 版 MT5、本番の 24 時間運用は MQL5 VPS で行う。

- アルゴリズムの設計と選定理由: **[docs/algorithms.md](docs/algorithms.md)**（まずこれを読む）
- 全体の道すじ（今どこにいて、この先に何があるか。柱ごとの段・判定の暦・産業の見通しの使い方）: **[docs/roadmap.md](docs/roadmap.md)**
  （証券会社の決定・口座開設・データ取得から本番までの、始めの手順は、その付録）
- 利益を生む手段の総ざらい（オプションの情報・オプションの売買・統計の手法・当てなくてよい手段・ほかの柱。案の一覧で、何も計算していない）: [docs/all_means.md](docs/all_means.md)
- AI に投資の方針・売り買い・「自分で直す」をさせた論文 82 本の要約と、うちで使える案: [docs/ai_invest_papers.md](docs/ai_invest_papers.md)
- arXiv の論文から集めた、統計の手法の一覧（29 個と、勧めない 46 個）: [docs/arxiv_methods.md](docs/arxiv_methods.md)
  - そのうち、手元で計算できるものの決まりと結果: [docs/arxiv_calc.md](docs/arxiv_calc.md)／過去で 1 回だけの検証の登録と結果（流れの強さと、荒れ具合）: [docs/trend_vol.md](docs/trend_vol.md)
- 複数銘柄の組み合わせと資金配分をデータから学習（H1、iPad も計算に参加可）: **[docs/training.md](docs/training.md)**
- **これから何を・どの画面で・どうするか（作業手順書）: [docs/operations.md](docs/operations.md)**
- **これまでの検証のまとめと、これからの方針（2026-10-11）: [docs/review.md](docs/review.md)**（2026-10-15 の研究チームの見直しは 7 章、元の報告は [docs/team_20261015/](docs/team_20261015/)）
- 資金全体の設計（NISA・EA・暗号資産。2026-10-15 の答えを反映）: [docs/portfolio.md](docs/portfolio.md)、利用者のやること: [docs/todo.md](docs/todo.md)、利益が出るかもしれないルールの一覧: [docs/rules_menu.md](docs/rules_menu.md)
- 日本株の少額の本番（予行演習）の決まりと、今日の注文の一覧（`./cfd agents orders`。注文は出さない）: [docs/stocks_live.md](docs/stocks_live.md)、毎日の手順: [docs/stocks_live_daily.md](docs/stocks_live_daily.md)
- 文章とニュースの信号（似た会社のモメンタム・有報の文面の前年との差・ニュースと値動きの大きさ。2026-10-16 に事前登録）: [docs/text_signals.md](docs/text_signals.md)
- 記録だけの売買と追加の検証（2026-10-20 に事前登録）: 夜だけ持つ [docs/overnight.md](docs/overnight.md)、暗号資産の他の通貨 [docs/crypto.md](docs/crypto.md) 9 章、
  原油のキャリー [docs/carry.md](docs/carry.md) 8 章、M2 を手で注文する形 [docs/agents.md](docs/agents.md) 13 章、決算発表をまたぐ [docs/earnings_premium.md](docs/earnings_premium.md)
- 戦略は差し替え式。`cfdbot/strategies/` に追加するだけで、バックテスト・最適化・テストの対象になる

| 銘柄 | 主力 | 副 |
|---|---|---|
| 原油 | A. ドンチャン・ブレイクアウト（ATR トレンドフォロー） | C. 押し目買い / 戻り売り |
| 銀 | B. スクイーズ・ブレイクアウト | C. 押し目買い / 戻り売り（発展形: E. レジーム切り替え） |

共通: ATR で数量を決定（1回の損失 = 資金の 1%）、建値ストップ + シャンデリア型トレーリング、
EIA/API 在庫統計・週末前の新規停止、合計・グループ別のリスク上限、日次損失・最大DDでの停止。

## 構成

```
cfdbot/                 Python パッケージ（Mac で研究・バックテスト・最適化）
  data.py               1. データ取得: MT5 の CSV 読み込み、合成データ
  strategies/           2. 戦略（ここだけ差し替える）
    donchian.py           A. ドンチャン・ブレイクアウト
    squeeze.py            B. スクイーズ・ブレイクアウト
    pullback.py           C. トレンド押し目/戻り
    reversion.py          D. レンジ逆張り（補助）
    regime.py             E. レジーム切り替え（複合）
  risk.py               3. リスク管理: 数量計算・上限・停止条件
  exits.py                 出口管理: 損切り・建値・トレーリング・時間ストップ
  backtest.py           4. 発注・約定の模擬（Bid/Ask・窓開け・金利込み）
  events.py                EIA/API・指標イベント・週末・サーバー時刻
  walkforward.py           ウォークフォワード最適化（並列）
  train/                   複数銘柄のポートフォリオ学習（配分・分散計算・レポート）
  export.py                EA 用パラメータ（.set / .txt）の書き出し
  context.py               外部データ（金利・ドル・株価・他の商品・投機筋の建玉）の取得と、公表時刻に合わせた参照
  features.py              外部データによる絞り込みの仮説と、全部の入力を使う予測（研究用）
  notify.py             5. 監視・通知（n8n などの Webhook）
mql5/Experts/CfdCommodityEA.mq5   本番用 EA（MQL5 VPS などで 24 時間稼働。プリセットだけで動く）
mql5/Scripts/CfdExportBars.mq5    学習用のバーを全銘柄まとめて CSV に書き出す
scripts/                train / check_data / mt5_files（Mac 版 MT5 とのファイルのやり取り）/ replay /
                        compare_signals / demo / backtest / walkforward
config/                 銘柄仕様（フィリップ・サクソ）、イベント CSV の雛形
docs/algorithms.md      アルゴリズム設計書
tests/                  pytest（先読み検査・約定計算・リスク計算など）
```

## Mac でのセットアップ

```bash
./cfd setup                 # uv で Python 3.12 と仮想環境 .venv を作り、パッケージ・テスト・動作確認まで（Homebrew が必要）
./cfd help                  # よく使う作業の一覧（data / train / ea / replay など。activate は不要）
```

Python 本体とパッケージは、このフォルダの中（`.python` と `.venv`）だけに入る。
この Mac だけの設定はツールが `config/local.toml` に書く（`config/train.toml` より優先。git では管理しない）。

## ポートフォリオ学習（おすすめ）

MT5 から書き出した CSV を `data/` に置いて実行するだけ。銘柄×戦略×時間足×パラメータの組み合わせと
資金配分をウォークフォワードで決め、レポートと EA 用ファイルを `output/train/<日時>/` に出す。
M5 などの細かい足も置くと約定を細かく再現し、H4・D1 などの上位足は売買の向きのフィルタとしても学習できる。

```bash
python scripts/train.py --demo          # まず合成データで動作確認
python scripts/mt5_files.py fetch-data  # MT5 のスクリプト CfdExportBars で書き出したバーを data/ に取り込む
python scripts/check_data.py            # data/ の CSV を点検（時刻・M5 の範囲・実際のスプレッド）
python scripts/train.py                 # data/ の CSV で学習（設定: config/train.toml）
python scripts/replay.py --final output/train/<日時>/final.json --start 2026-11-01   # 期間を指定して再現
python scripts/train.py --listen 0.0.0.0   # iPad など他の端末も計算に参加させる
python scripts/mt5_files.py install --run output/train/<日時>   # EA とプリセットを Mac 版 MT5 に置く
```

詳しくは [docs/training.md](docs/training.md)。以下は戦略を個別に検証する場合の使い方。

## 外部データで絞り込む研究

金利・ドル・株価・他の商品・為替・国債・投機筋の建玉を集め、売買の絞り込みに役立つかを 20 年の先物データと
フィリップのデータの両方で確かめる（方針は [docs/cross_asset.md](docs/cross_asset.md)）。

```bash
./cfd context    # 外部データを data/context/ に取得（FRED・Yahoo・CFTC。無料・登録不要）
./cfd study      # 13 の仮説と、全部の入力を使う予測を、偶然との比較つきで検証（5 分前後）
./cfd meta       # 2 次モデル（メタラベリング）で今の戦略の取引を選ぶと良くなるかを検証（数分）
./cfd universe --fetch   # 対象を FX・株価指数・国債・個別株・暗号資産（59 市場）に広げたら良くなるかを検証
./cfd crypto            # 暗号資産を国内の業者の実際の手数料で確かめ直す（docs/crypto.md）
./cfd trend             # トレンドフォローの改良（複数の期間・量の管理・出口）を 3 期間で確かめる（docs/trend.md）
./cfd spread            # 2 つの差の戻り（WTI−ブレント・金÷銀）を確かめる（docs/spread.md）
./cfd diversify         # 市場を分散した論文どおりのトレンドフォローを確かめる（docs/diversified.md）
./cfd carry --fetch     # キャリー（原油の期間構造）を確かめる（docs/carry.md。EIA から取るので Mac で）
./cfd stockpick --fetch # 個別株をルールで選ぶ検証（--market us で米国株。docs/stockpick.md・docs/us_equity.md）
./cfd timing --fetch    # S&P500 を持ち方で上回れるか（docs/us_equity.md）
./cfd stocks --fetch    # 上がりやすい株を探す（時期・時間帯・業種・会社の 17 の仮説。docs/stocks.md。初回 20〜40 分）
./cfd shortterm         # 株の短期の売買（一晩〜5 日）をルール・機械学習・ニュース・強化学習で確かめる（docs/stocks_short.md）
./cfd agents run        # 株を 5 つの AI（情報収集・IR 評価・銘柄選定・判断・判断の評価）で扱う（docs/agents.md。初回は collect --backfill）
./cfd agents collect --docs   # 適時開示の本文（PDF を文字にしたもの）と決算の数字（XBRL）もためる（毎日 8:00 の自動収集は schedule --job collect）
./cfd agents earnings   # 決算の数字（会社予想の変化など）で評価する（docs/agents.md 10 章。collect --xbrl-history の後）
./cfd agents extra --fetch    # 出来高・割安さ・大きさ・業種・進捗率を足して確かめる（docs/agents.md 11 章。earnings の後。20〜30 分）
./cfd agents check      # 台帳の点検（自動実行・抜けた日）と、先のデータの途中経過・止める決まり（docs/agents.md 12 章。数秒）
./cfd agents orders     # 日本株の予行演習: 今日の注文の一覧（注文は出さない）。--fill で約定、--report で様子（docs/stocks_live.md）
./cfd jquants check     # J-Quants の無料プランで、生存者バイアスを取り除けるかを確かめる（docs/survivorship.md。初回は ./cfd jquants key）
./cfd edinet check      # EDINET の有報の本文が何年分取れるかを確かめる（docs/text_signals.md。初回は ./cfd edinet key）→ fetch → momentum・lazy
./cfd news volcheck     # 地政学のニュースの急増の翌日の値動きの大きさを、S&P500・TOPIX・BTC で確かめる（docs/text_signals.md 5 章）
./cfd partner           # 相方の行き過ぎフィルタを、使っていない商品の 5 組で確かめる（docs/cross_asset.md 7 章。Mac で数十分）
./cfd overnight --report      # 夜だけ持つ（1306 を引けで買い翌朝の寄りで売る）の記録だけの売買の途中経過（docs/overnight.md）
./cfd crypto extra --fetch    # 暗号資産の他の 9 通貨の過去の検証（docs/crypto.md 9 章。毎朝の記録は crypto paper が BTC・ETH の後に書く）
./cfd carry --paper           # 原油のキャリーの記録だけの売買（Yahoo の限月ごとの WTI。月に 1 回。docs/carry.md 8 章）
./cfd agents manual           # 今週の手で買う候補（M2 を週 1 回・10 銘柄・1 日遅れにした形。--test で過去の検証。docs/agents.md 13 章）
./cfd agents premium --test   # 決算発表をまたいで持つ（J7）の過去の検証（見ていない決算だけ）。--test 無しで先の記録（docs/earnings_premium.md）
```

`./cfd meta` は『ファイナンス機械学習』（AFML）の方法で確かめる: パージング・エンバーゴ付きの組み合わせ交差検証（CPCV）、
学習に使っていない期間・市場での確認、試した数で割り引いた基準、PSR（方針と採用の条件は [docs/meta_labeling.md](docs/meta_labeling.md)）。
`./cfd universe` の方針と判定の条件は [docs/universe.md](docs/universe.md)。
`./cfd ml`（59 市場をまとめて学ぶ機械学習。強化学習の扱いも）の方針と判定の条件は [docs/ml.md](docs/ml.md)。

## 実データでの使い方

### 1. MT5 からバーを書き出す

フィリップ MT5（デモ口座）でスクリプト `CfdExportBars` を実行すると、全銘柄・全時間足を共通フォルダに書き出す
（`python scripts/mt5_files.py fetch-data` で `data/` に取り込む）。「表示 → 銘柄」のバーのタブから 1 本ずつ書き出してもよい。
タブ区切りの `<DATE> <TIME> <OPEN> ... <SPREAD>` 形式をそのまま読める。

**サーバー時刻の方式を確認すること**（`--server-tz`）。既定の `ny_close` は
「サーバー時刻 = 米東部時間 + 7 時間（冬 GMT+2 / 夏 GMT+3）」。違う場合は `--server-tz 2` のように UTC からの時差か、
`--server-tz Europe/Athens` のようにタイムゾーン名を指定する。

### 2. バックテスト

```bash
# 推奨構成（原油: ドンチャン+押し目、銀: スクイーズ+押し目）
python scripts/backtest.py --csv WTI=data/WTI_H4.csv --csv SILVER=data/XAGUSD_H4.csv \
    --equity 1000000 --fx-csv data/USDJPY_H4.csv --events config/events_example.csv

# 1回の損失 1.5%、レバレッジ上限 1銘柄 1.5 倍・合計 3 倍で試す（0 で上限なし）
python scripts/backtest.py --csv WTI=data/WTI_H4.csv --csv SILVER=data/XAGUSD_H4.csv \
    --risk 0.015 --max-leverage-symbol 1.5 --max-leverage-total 3

# 戦略を指定、コスト 2 倍のストレステスト
python scripts/backtest.py --csv SILVER=data/XAGUSD_H4.csv --strategy squeeze \
    --params '{"box_period": 24}' --exit '{"trail_atr": 3.5}' --spread-mult 2 --slippage-mult 2
```

結果は `output/` に取引一覧・資産曲線・見送り理由・指標（JSON）として保存される。
スプレッドなどの実測値は `config/instruments_phillip.json` を編集して `--instruments` で渡す。

### 3. ウォークフォワード最適化 → EA 用に書き出し

```bash
python scripts/walkforward.py --csv WTI=data/WTI_H4.csv --symbol WTI --strategy donchian \
    --grid '{"entry_period": [30, 40, 55], "exit_period": [10, 20], "exit.trail_atr": [2.5, 3, 3.5]}' \
    --train 24 --test 6 --export
```

`output/ea/` に次の 2 つができる。

- `cfdbot_WTI_donchian.set` … MT5 の EA 設定画面の「読み込み」で使う
- `cfdbot_WTI_donchian.txt` … EA が定期的に読み直すファイル（Windows で動かす場合）。MT5 の
  共通フォルダ `Common/Files/` に置き、EA の `ea_param_file` にファイル名を指定。
  MQL5 VPS ではファイルが引き継がれないので使わない（`.set` だけで動く）

### 4. MT5 で EA を動かす

手順の詳細（画面ごとの操作・MQL5 VPS への移行）は [docs/operations.md](docs/operations.md)。

1. `python scripts/mt5_files.py install` で EA を MT5 の `MQL5/Experts/` に置き（Mac 版 MT5 は Wine の中のフォルダを
   自動で探す）、MetaEditor でコンパイル（**この環境ではコンパイルしていない**。エラーが出たら修正が必要）
2. チャート（H4）に貼り付け。**1 チャート = 1 銘柄 × 1 戦略**。同じ銘柄で別の戦略を動かす場合は
   `ea_magic` を変えて別チャートに貼る（`ea_magic ÷ 1000` が同じ EA 同士でリスクを合算）
3. `rk_cluster_id` を設定（原油 = 1、貴金属 = 2）。`ft_event_tags` は原油 `oil`、銀 `usd_macro`
4. ストラテジーテスターで `ea_log_signals=true` にして実行し、`scripts/compare_signals.py` で
   Python とシグナルが一致するか確認
5. 通知: MT5 のオプション → 通知 で MetaQuotes ID（iPhone の MT5 アプリ）を設定。
   n8n に送る場合は ツール → オプション → エキスパートアドバイザ で Webhook の URL を許可し、`ea_webhook_url` に指定
6. 本番は MQL5 VPS に移す（MT5 のナビゲータ → 口座を右クリック →「仮想サーバーを登録」→ 移行）。
   グローバル変数・ファイルは移らないため、EA は指標の日時を input（`ea_events_utc_1〜3`）から読み、
   DD 停止の基準と建玉の初期損切り幅を口座履歴から復元する

## 注意

- 銘柄仕様のスプレッド・スリッページ・金利は **仮置き**。デモ口座で実測して置き換えること
- フィリップの商品 CFD 銘柄数（8 か 5 か）、MT5 上のシンボル名、サーバー時刻の方式は未確認
- `scripts/demo.py` の成績は合成データによるもので、戦略の有効性とは無関係
- 自分の口座で使う分には問題ないが、ツールを他人に販売・レンタルする場合や有料でシグナルを配信する場合は、
  一般に金融商品取引業の登録が必要と考えられる。その方向を検討するときは専門家に確認すること
