# M6 の作り（1本を手で通す）

SPEC §8.8 G7・§8.9 音声・§8.10 映像・§8.11 公開用キット・§8.12 人の確認の作り方。
部品のあいだの受け渡しの形は src/koten/media/model.py（このファイルと一緒に読む）。

## 利用者の判断（2026-11-20）

- 語りの声：利用者が VOICEVOX で落ち着いた声を試聴して選ぶ。決まるまでは settings の `[voicevox] speaker_id`。
  クレジットはキャラクターごとの規約に従い、settings の `[voicevox] credit` に人が書く（決まるまで空。空なら確認画面で止める）。
- 旧字・旧仮名の一節：画面には原文。読み上げは、言葉は変えずに仮名づかいと字体だけをプログラムで今に直す
  （AI に書かせない）。読み違いは確認画面で人が聞いて、config/readings.csv で直す。
- 説明欄：D-036 の案どおり（SPEC §8.11 の①〜⑪）。AI に新しい文は書かせない。
- BGM：最初の1本には入れない（あとから足せる作り）→ 2026-12-29 に、オーナーが選んだ曲を小さく流せるようにした（docs/music.md）。

## 流れ

```
台本（script_done）
  → koten voice   ：読み上げの準備 → VOICEVOX → voice/*.wav・voice/manifest.json（state voiced）
  → koten visuals ：カード・写真 → cards/・photos/・visuals/shots.json
  → koten render  ：ffmpeg → render/*.mp4、G7（尺）→ verification_json（state rendered）
  → koten kit     ：説明欄・チャプター・字幕・サムネイル → kit/
  → koten review  ：確認画面 → exports/<回>/review.html
  → koten episode approve / reject（state reviewed / 差し戻し）
```

`koten produce --episode E…` で voice から review まで続けて動かす。

`koten listen --episode E…` は、台本のあとに声だけを SSD に作り、通しで聞くページを開く（HDD は要らない。回の状態は変えない。[why_flow](why_flow.md) の「声で通して聞く」）。

## 共通の決まり

- HDD のパス（hdd_root・photos_dir）は settings から。検索と API（koten serve）はこれらを読まない。
- 外部サイトへのアクセスはしない。カードとサムネイルの HTML は、外のフォント・画像・スクリプトを読まない
  （文字は Mac のヒラギノなど手元のフォントを font-family で並べる。Google Fonts は使わない）。
  画像は file:// か data: で渡す。VOICEVOX は 127.0.0.1 のローカルのエンジン。
- 本文（一節・出典・台本の文）を HTML に入れるときは必ずエスケープする（html.escape）。
- VOICEVOX の audio_query と synthesis には同じ speaker ID を渡す（CLAUDE.md）。
- 中間ファイル（音声・カード・章の動画）も HDD に残す（D-031）。
- テストは小さく速く。VOICEVOX は httpx.MockTransport で偽物にする。ffmpeg・Playwright の要るテストは、
  使えなければ skip する（`shutil.which("ffmpeg")`、Playwright の起動に失敗したら skip）。

## 部品

### koten.voice（音声）

`src/koten/voice/reading.py`：読みの直し（純粋な関数。外を読まない）

- `modernize(text: str) -> str`：旧仮名づかいを今の仮名づかいに、旧字体を新字体に、くの字点（〳〵・〴〵）と
  踊り字（ゝゞヽヾ）を開く。言葉は変えない。直せないものはそのまま残す（推測で書き換えない）。
  - 旧字体 → 新字体：常用漢字表の旧字体の対応表（氣→気・國→国・學→学・會→会・來→来・爲→為・體→体・聲→声・
    惡→悪・樂→楽・實→実・當→当・與→与・歸→帰・廣→広・對→対・讀→読・傳→伝・發→発・晝→昼 など。150字以上）。
  - 仮名：ゐ→い・ゑ→え（を は「を」のまま）。語中・語尾のハ行（思ふ→思う・言ひ→言い・添はず→添わず・
    考へ→考え・顔→かほ→かお は かな書きのときだけ）。長音（さう→そう・かう→こう・やう→よう・らう→ろう・
    たう→とう・なう→のう・まう→もう・はう→ほう・きう→きゅう・しう→しゅう・ちう→ちゅう・りう→りゅう・
    けふ→きょう・てふ→ちょう・せう→しょう・でせう→でしょう・ませう→ましょう・ぢ→じ・づ→ず（語頭や連濁は
    確かな規則だけ））。「ちやん」→「ちゃん」のような大きく書いた拗音・促音は、確かな語の並び（ちやん・
    しやう・きやう・ませう・つた→った のうち語の切れ目が確かなもの）だけ直す。迷うものは直さない。
  - 助詞の「は」「へ」は今の書き方でも「は」「へ」なので、そのまま（VOICEVOX が「わ」「え」と読む）。
- `speech_text(text: str) -> str`：読み上げ用の整え：【】や記号の除去、「 / 」→「、」、別名の括弧
  （「岡倉天心（岡倉覚三）」の括弧の中）を落とす、連続する空白を詰める。かぎかっこはそのまま。
- `load_overrides(path: Path) -> dict[str, str]`：config/readings.csv（列：key・reading・sha・note）。key は
  「回の ID:段落の ID」（その回だけ）か候補の ID（どの回でも）。sha（画面の文の sha1 の頭8字）がある行は、
  画面の文がその sha のときだけ使う（`override_for`）。無ければ空の dict。
- テスト：tests/test_voice_reading.py。上の例すべて、迷うものを直さないこと、言葉を変えないこと。

`src/koten/voice/voicevox.py`：エンジンとの話（httpx）

- `class VoicevoxClient(endpoint: str, speaker_id: int, *, client: httpx.Client | None = None, timeout: float = 60)`
  - `version() -> str`（GET /version）
  - `audio_query(text: str) -> dict`（POST /audio_query?text=…&speaker=…）
  - `synthesis(query: dict) -> bytes`（POST /synthesis?speaker=…。query は JSON 本文。audio_query と同じ speaker）
  - `register_words(words: list[tuple[str, str]]) -> int`：ユーザー辞書（GET /user_dict で既にある表層形を見て、
    無いものだけ POST /user_dict_word?surface=…&pronunciation=…（カタカナ）&accent_type=0&word_type=PROPER_NOUN）。
    足した数を返す。カタカナでない読みはひらがな→カタカナにしてから送る。読みが空なら送らない。
- `class VoiceError(RuntimeError)`：つながらない・失敗したときに、何をすればよいかの文で出す。

`src/koten/voice/synth.py`：1回分の合成

- `synthesize(lines: list[Line], out_dir: Path, client: VoicevoxClient, *, episode_id: str, speed_scale: float = 1.0,
  sample_rate: int = 24000, pause_sentence: float = 0.25, pause_segment: float = 0.6, pause_chapter: float = 1.2,
  log=print) -> VoiceManifest`
  - out_dir は media_dir。voice/<chapter_id>.wav と voice/manifest.json を書く。
  - 段落ごとに `pair_sentences(display, reading)` で文に分け、文ごとに audio_query → speedScale・
    outputSamplingRate・outputStereo=false を入れる → synthesis。wav（16bit PCM・モノラル）を読み、無音を挟んで
    章の wav につなぐ。文の時刻・段落の時刻を、実際の長さ（フレーム数 / サンプリング周波数）から記録する。
  - 声の大きさ（2026-12-30 オーナー「2.はい」）：全部の章を合成したあとで、いちばん大きい所を `PEAK`（−2 dB）に
    そろえてから章の wav を書く。倍率は 1 本で 1 つなので、語りと猫、章と章の大きさの違いは変わらない。
    2 dB の余裕は、下に流す音楽と、YouTube が音を作り直すときのはみ出しの分。上げた分は log に出る。
  - Line.audio_path がある段落（人の一言を自分の声で）は合成せず、その wav を（サンプリング周波数をそろえて）入れる。
    大きさは、その録音だけで `PEAK` にそろえる。
    周波数が違えば VoiceError（ffmpeg で変換してから、と案内）。
  - 章の終わりに pause_chapter の無音。offset は前の章の duration の合計。
  - 同じ段落の合成をやり直さずに済むよう、文ごとの wav を voice/cache/<sha1(speaker・speed・reading)>.wav に残し、
    あれば使う。作り置きの大きさは、合成したときのまま。
- テスト：tests/test_voice_synth.py（偽のエンジンが、文字数に比例した長さの無音の wav を返す）。時刻の足し算、
  同じ speaker が両方に渡ること、キャッシュ、人の声の wav、エラーの文。

### koten.visuals（画面）

`templates/`（リポジトリの直下）：`quote_card.html`（縦書き。writing-mode: vertical-rl。一節・出典・訳の表示・
ライセンスの表示）、`title_card.html`（章タイトル）、`chart_card.html`（統計：大きな数字と単位・ラベル・
「出典：調査名（年）」。系列の1点は「出典：調査名（期の言い方）」。数字は stat の値をそのまま）、
`line_chart_card.html`（段2：比べる2点の記号の折れ線。見出し・単位・その系列の同じ区切りの年の線と点・
比べる2点の印と数と期・横軸の両端の期・「出典：「調査名」（作成機関）を加工して作成」。SVG はテンプレートの
中に書き、`line_chart_values` が数から作った座標の文字と DB の文字だけを差し込む）、
`graph_card.html`（「なぜ」の回の「折れ線」「増減」。いくつかの統計を 1 枚にまとめるグラフ。SVG は
`koten.visuals.graphs` が統計の数から作り、題・出典・注と一緒に差し込む。2026-12-31）、
`thumb.html`（1280×720。ChatGPT の絵を全面に敷き、左に小さい行と大きい行の文字を重ねる。主役は数字・
悩みの言葉・回の問いの 3 通り。絵がまだ無い回は、`templates/thumb/` の SVG を明るい地と黒地で使う。
2026-12-29 オーナー）。差し込みは `string.Template`（$name）で、値はすべてエスケープ。
外のファイルを読まない（写真は file:// の絶対パスか data: URI）。

- CardSpec の type は quote_card・title_card・chart・line_chart・graph_card・screen_card。line_chart は
  台本の visual が chart の段落のうち、比べる2点の記号のもの（prepare.card_specs が選ぶ。ショットリストは
  visual の chart のまま）。
- `line_chart_values(stat) -> dict[str, str]`：横軸は x(年)＝100＋(年−最初の年)÷(最後の年−最初の年)×1360、
  縦軸は y(数)＝640−(数−下の端)÷(上の端−下の端)×560（下の端は 0。負の数があればその最小。上の端は
  数の最大×1.1）。座標は小数1桁。印の年と、前の点との間が刻み（cycle。0 なら 1）より長いところで
  線を切る（path の新しい M）。数か出典（調査名）が無ければ、今の統計のカードと同じ CardError。

`src/koten/visuals/cards.py`

- `render_cards(specs: list[CardSpec], media: Path, *, width=1920, height=1080, templates_dir: Path) -> dict[str, str]`：
  CardSpec ごとに cards/<seg_id>.png を書き、seg_id → 相対パスを返す。Playwright（sync API・chromium）を1回だけ
  起こして全部を撮る。長い一節は文字の大きさを段階的に下げて収める（はみ出したら小さくする。最後は切らずに
  警告を返す）。
- `render_thumbnails(specs: list[ThumbSpec], media: Path, *, templates_dir: Path) -> list[str]`：kit/thumb_<n>.png
  （1280×720）。前に作った残りの thumb_<n>.png は消す。中身は `koten.media.thumbs.thumb_specs` が選ぶ：文は
  企画の的、数字は画面に最初に出る数（指数と、年の注の要る数は飛ばす）と短い言い方・年・出典。行の
  区切りは config/thumbs.yaml（的の文と 1 字でも違えば使わない）。行の大きさは、絵の左に空いた幅に
  合わせて決める。絵は config/screens/<回>/thumb_<番号>.png（`koten scenes put --thumb` が、
  `koten.visuals.drawn` で背景の色をそろえ、左に描かれた文字を消して置く）。
- `class CardError(RuntimeError)`：Playwright が無い・ブラウザが無いとき、`uv sync --extra ml --extra video` と
  `uv run playwright install chromium` を案内する。

`src/koten/visuals/photos.py`

- `list_photos(photos_dir: Path) -> list[Path]`（jpg・jpeg・png・webp・heic。隠しファイルを除く。並びは安定）
- `pick_photos(photos: list[Path], exclude: set[str], n: int, seed: str, photos_dir: Path) -> list[Path]`：
  exclude（直近の回で使った写真の photos_dir からの相対パス）を除いて、seed（回の ID）で決まる順に n 枚。
  足りなければ、この回の中で使い回す（直近の回の写真は使わない。それでも0枚なら空）。
- `prepare_photo(src: Path, dst: Path, width: int, height: int) -> None`：1920×1080 に切り抜いた jpg を書く
  （ffmpeg の scale と crop。HEIC は Mac の sips で jpg にしてから。どちらも無ければ PhotoError）。

`src/koten/visuals/shots.py`

- `build_shots(manifest: VoiceManifest, cards: dict[str, str], photos: list[str], *, width, height, fps,
  min_shot=5.0, max_shot=10.0) -> ShotList`
  - 章ごとに [0, duration] を、すき間なく重ならずに覆う。段落の区切りは段落の start（最初の段落は 0）。
    章の終わりの間は最後のショットに含める。
  - カードのある段落（cards に seg_id がある）は、その段落の区間をそのカード1枚（still）。
  - 写真の段落（visual.type が photo、author_card・page_image も今は写真）は、続く写真の段落をまとめた区間を
    min_shot〜max_shot 秒（目安7秒）ごとに区切り、写真を順に当てる（zoom）。短すぎる端は前のショットに足す。
  - photos は media からの相対パス（prepare 済み）。写真が0枚なら title_card の色だけの画像を使えるよう、
    統合の側が予備の画像を1枚渡す（photos が空なら ValueError）。
- テスト：区間の覆い方（合計が章の長さに一致・重ならない）、写真の切り替えの間隔、カードの区間。
- 形式 S は写真を使わない（2026-12-27 オーナー「私の写真ではなくAIに作らせたい」）。下の「台本ごとに描く場面の絵」。

### 画面ごとに入れる要素の一覧（形式 S。`src/koten/media/screen_brief.py`。2026-12-28 オーナー「基本的に画面はchatgptに作ってもらうので、含めるべき要素を言ってくれれば良いです」）
使い方と、画面の種類ごとの要素は [chatgpt_screens](chatgpt_screens.md)。

- `koten scenes brief` が、台本から docs/screens/<回>.md を書く。段ごとの順番（voice → visuals → …）には入れない。何度動かしても、動画は変わらない。
- 区切り：`build_screens` が、語りの全部の文を、順に 1 つの画面へ入れる（落とさない）。文字の無い語りは 14 秒以上（`MIN_TALK`）。文字のある画面は 8 秒以上（`MIN_TEXT`。足りなければ、すぐあとの語りの文まで出し続ける）。章の題は、すぐ次の画面の文字に入れる。時刻は、画面の文の字数からの見積もり（`plan_screens`）。あとから変わる読みと、一覧のあとで録る人の一言は数えないので、どちらを変えても、区切りは変わらない。
- 文字：`card_texts` が、画面のカード（`s_card_specs`）の値をそのまま並べる。AI は書かない。
- 場面を任せる画面（`leave_open`。2026-12-29 オーナー「はい」）：語りだけ・数字・昔と今の数字・問い・答え・まとめの画面は、「場面：おまかせ」と書き、入れる物は書かない。語りだけの画面でも、台本の段落に研究・提案・昔の人・背景の事実・作品の記号（`TOLD_KINDS`）があるか、例え話の人物が提案を試す所（対処法の章の提案のあとの段落と、おわりの章の、その人の段落。名前の出ない段落も、「私」「あなた」の話に移るまでは、その人の場面の続きとして扱う。2026-12-30）か、物語の章なら、場面を書く。
- 場面と入れる物：残りの画面のぶんを、[llm.scenes] の AI（prompts/s_screens_v4.md）が 1 回でぜんぶ書く。物語の画面の、人の動き・乗り物・場所を本文に合わせるために、物語の一節の前後の文と、あらすじ・人物の状況の元の文も渡す（`story_source`。2026-12-30。自転車で乗り着けた人を「歩いてきた」と書いた一覧があった）。長さ・数・「絵の中に字や数字を描かせる書き方」をコードが確かめ、1 回まで書き直させる。書けない画面は空のまま、注意を出す（もう一度動かすと、書き直す）。1 枚も書けなければ、一覧を書かずに止まる。
- くり返し出る人（例え話の人物・物語の人物）の姿：同じ AI が、髪と服を 1 人 1 行で書き、「枠1」（templates/screens_head.txt）に入れる。画面は 1 枚ずつ作るので、姿を決めておかないと、毎回ちがう人になる。決めた姿は index.json の `looks` に残し、一覧を書き直しても同じ姿を使う。
- プログラムが読む形（番号・章・語りの文の鍵・その文字・サムネイルの文字）は、同じときに config/screens/<回>/index.json に書く。一覧を書き直すと絵の番号がずれるので、台本が変わっていないとき（`same_screens`）は、AI を呼ばずに前の一覧を残す（「おまかせ」の画面が、いまの決まりと違う一覧（`same_open`）と、場面の空いた画面がある一覧は、書き直す）。書き直すとき（`--force`）は、種類と語りが同じ画面の場面と入れる物を、前の一覧から残し（`keep_scenes`）、AI には残りの画面だけを書かせて、その番号を出す（2026-12-30。2 つの文を替えただけで、読み直した 23 枚の場面が全部変わり、小説と違う場面が入った）。全部を書き直すときは、一覧のファイルを消してから動かす。書き直したときは、一覧の頭と画面に、新しく頼む画面の番号を出す。

### ChatGPT の画面の絵に、確かめた文字を重ねる（形式 S。`src/koten/visuals/screens.py`・`drawn.py`・`templates/on_picture.css`。2026-12-29 オーナー「質問3:はい」）
使い方は [chatgpt_screens](chatgpt_screens.md)。

- 受け取り（`koten scenes put`）：`take_in` が、横長 1536×864 にそろえ、背景の色むらを消して決まりの色（`#1c2024`）にし（灯りのぼかしは、境を切らずに少しずつ薄める）、左に描かれた字を消して、config/screens/<回>/01.png・02.png … に置く。猫の隅や題の場所に絵がある・絵が左まで広がっている・同じ絵が 2 か所にある・前の絵を置き換えた、を知らせる（止めない）。「はい」の絵を置き換えたときは、前の絵を old に残す。
- 見る（`koten scenes look`・`page`）：index.json に書いた文字と、座った猫を重ねた姿を作る。DB の無いクラウドで見られるように、文字も index.json に入れてある。
- 印（`koten scenes accept`）：絵・語り・文字の置き方から作る指紋（`PictureSet.mark`）で付ける。どれかが変わると、印は外れる。次の節の、Claude が描いた絵も同じ。
- 動画（`koten visuals`）：いまの台本から画面の一覧を作り直し（`plan_screens`。AI は使わない）、語りと文字の置き方が同じ「はい」の絵を当てる（`ready_screens`）。文字は、いつもいまの台帳から描く。印の無い絵・語りが変わった絵は使わない。
- 時刻（`screen_parts`）：画面は語りの文につないであるので、本物の声の長さが見積もりとちがってもずれない。1 枚の画面の中は、章の題 → 文字の順に、語りに合わせて出る。読みの句点の数が画面の文とちがい、声が 1 つながりになった段落は、字数の割合で文の始まりを決める。12 秒より長い人の一言には、いつも使う場面の絵を当てる（`take_screens`）。
- 文字の見た目：いつものカードの HTML に on_picture.css を足し、文字を絵の左の空いた幅（`text_room`）に入るいちばん大きい字にする。収まらなければ注意を出す。
- 「はい」の絵が無い画面：文字のある画面は、いつもの文字だけのカード。語りだけの所は、いつも使う場面の絵から AI が選ぶ。1 枚も無い回は、下の 2 つの節の作り方のまま。config/pictures の絵（Claude が描いた絵）と両方ある回は、ChatGPT の絵を使い、使わない「はい」の絵の枚数を注意に出す。両方の一覧がある回の `koten scenes look`・`list`・`page`・`accept` は、`--chatgpt` か `--claude` を書くまで動かない（別の絵に印を付けないため）。
- 黒い猫：ChatGPT の絵の画面では、章の題のあいだも左下か右下の隅に座る（題の下に線が無いため）。

### 台本ごとに描く場面の絵（形式 S。`src/koten/visuals/pictures.py`・`moving.py`・`shots.py` の `picture_beats`）
Claude が絵を描くのは、オーナーに頼まれたときだけ（予備）。
2026-12-28 オーナー「台本ごとに毎回描き直す想定です。」。描く手順・描き方・動かし方は docs/scene_pictures.md。

- 置き場所：config/pictures/<回>/（index.json と 01.svg・02.svg …）。絵は「段落の ID#何番目の文」で語りにつなぐ。声の本当の時刻が見積もりと違っても、絵と語りはずれない。
- 使う絵：オーナーの「はい」の印があり、そのあと絵も語りも変わっていないもの。描いていない・確かめていない絵の所は、前後の絵を続けるか、次の節「いつも使う 45 枚」から選んで埋め、確認画面の「注意」に出す（承認は止めない）。
- 使ってよい SVG：線と形と動きだけ（`pictures.py` の `_TAGS`・`_ATTRS`）。文字・画像・外の読み込み・スクリプトは断る。
- 動き：SVG の中に書く（`<animate>`・`<animateTransform>`）。根の要素の `data-play`＝頭から 1 回だけ動く秒（8 秒まで）、`data-loop`＝そのあとくり返す 1 周の秒（5 秒まで）。`data-loop` が無ければ最後の姿で止まる。オーナーがページで見る絵と、動画に入る絵が同じファイルになる。
- 動画にする所：`moving.py` が Chromium で時刻を決めて 1 コマずつ撮り、ffmpeg で短い動画にする。くり返す所は `split`・`trim`・`concat` でつなぐ（**ffmpeg の `loop` の `start` は 1 コマずれるので使わない**）。

### いつも使う 45 枚（形式 S の予備。`src/koten/visuals/scenes.py`・`shots.py` の `narration_beats`・`build_scene_shots`）
- 絵：Claude が描いた SVG（templates/narration/<名前>.svg。1920×1080。文字・写真・外の読み込みは無し）。丸い頭と太い線の人、暗い地、クリーム色と灰色に、黄と空色。左下と右下は猫のために空ける。髪と服を付けるのは、性別や職業を区別したほうが分かりやすい 12 場面だけ（counter・warehouse・factory・playroom・care・old_writer・desk_handed・ask・talk・meeting・phone_call・with_child。2026-12-28 オーナー）。顔は描かない。
- 台帳：config/narration_scenes.csv（scene_id・title 何の絵か・use 合う語り・only 使える例え話の人物の ID・neutral どの語りにも合うなら 1・checked_by・checked_at・checked_sha）。使うのは、オーナーが確かめた印があり、確かめたあとに描き直していない絵だけ。`koten scenes list`・`koten scenes accept --id 名前`（`--all` で全部）。
- 区切り：画面の文字の無い語りを、文の始まりで 5 秒以上に分ける。カードのすぐあとの 5 秒に足りない語りは、カードを出したままにする。猫の言葉は AI に見せない。
- 選び方：settings の [llm.scenes]（prompts/s_scenes_v2.md）が、区切りごとに台帳の名前を 1 つ答える。コードが、名前・同じ絵の続き（25 秒まで）・同じ絵の出し直し（1 本の動画で 1 か所だけ。2026-12-27 オーナー「同じ絵が出る場面はなくしたい」）を確かめ、2 回まで選び直させる。それでも残った出し直しは、コードが前後の絵を続けるか、まだ出ていない、どの語りにも合う絵に替え、絵が足りなければ色だけの画面にする。どれも確認画面の「注意」に出す（承認は止めない）。
- AI が選べなかった区切りには、neutral の絵を順に当てて「注意」に出す。確かめた絵が 1 枚も無ければ、色だけの画面にして「注意」に出す。
- 結果は media/<回>/scenes.json。語り・時刻・台帳・人物・モデルが同じなら AI を呼び直さない。
- 絵を足すとき：SVG と台帳の行を足す → 一覧の画像をオーナーに見せる → 「はい」の絵だけ `koten scenes accept` → commit・push。毎回同じ絵ばかりにならないよう、回の中身に合わせて足していく（YouTube の「単調な AI 生成画像を使い回す」に近づけない）。

### 黒い猫の動き（`src/koten/visuals/cat_motion.py`。2026-12-28 オーナー「よいです」）
- 猫を入れた回だけ。`place_cat` が座る猫の重ね絵を置いたあと、`add_motion` がその一部を動く重ね絵に差しかえ、`render_motion` がコマ（media/overlays/tail-left/00.png など）を Chromium で書く。絵の線は config/assets/cat/motion.json（しっぽ 13 コマ・歩き 24 コマ）。ファイルが無ければ、前と同じようにじっと座るだけ。
- しっぽ：語りの絵の画面で黙って座るあいだ、前に動いてから 30 秒以上あけて 2.4 秒。カード（数字・昔の文章・題）の画面では振らない。
- 歩き：1 本に 3 回まで、2 分以上あける。章の題の画面で画面の外から入り、約 9 秒で画面の下を横切って、その章の隅に座る。途中にカードがある章・猫が話す章では歩かない。
- 足：歩きの 1 コマは、奥の足 2 本・体と手前の足・ひげの 3 つの線。奥の足を後ろに、暗めのふち（`FAR_RIM`）で描き、足が重なるコマでも 1 本ずつ分かれて見えるようにする（2026-12-28 オーナー「歩いてる時の猫の足が繋がって見える」）。
- 重ね方：render の `_moving_input`。重ね絵に `rate` があれば動く絵として読む。**ffmpeg の overlay の `enable='between(n,…)'` は使わない**（重ねる絵のコマの番号でも判定され、猫が 1 コマおきに消えた）。出す間は、コマの数（`trim=end_frame`）と時刻（`setpts`）で決め、`eof_action=pass` で終わらせる。
- 確かめ方：コマを動画から取り出して見比べる。`tests/test_cat_motion.py` は、続いたコマに猫がいることを画素で見る。

### koten.render（組み立て）

`src/koten/render/ffmpeg.py`

- `render_episode(media: Path, manifest: VoiceManifest, shots: ShotList, *, bitrate="8M", ffmpeg="ffmpeg",
  log=print) -> Path`
  - ショットごとに、画像から長さちょうどの動画を作る（1920×1080・fps・yuv420p・libx264）。フレームは、章の頭からの
    時刻を round(t*fps) で区切り、ずれがたまらないようにする。写真（zoom）は zoompan でゆっくり寄る
    （1.00→1.06 程度）。カード（still）は動かさない。
  - 色は、YouTube の勧める BT.709 にそろえ、動画にもそう書く（`TO_BT709`・`SAY_BT709`。動く絵の動画も同じ）。
    書かないと色が少しずれて見え、ショットごとにちがうと、つなぎ目で明るさが変わる（decisions.md 2026-12-29）。
  - 章ごとにショットをつなぎ（concat demuxer）、章の wav をのせて render/<chapter_id>.mp4（音は AAC 384 kbps。YouTube の勧めるステレオの値。
    モノラルの声は、両方の耳に同じ大きさで入れる（`koten.render.music.VOICE`）。ffmpeg に任せると 3 dB 小さくなる）。
  - 章をつないで render/<episode_id>.mp4（-c copy）。できた長さを ffprobe で確かめる。
  - 途中のファイルは render/tmp/ に置き、終わったら消す。
- `probe_duration(path: Path, ffprobe="ffprobe") -> float`
- `g7_issues(manifest: VoiceManifest, chapter_ranges: dict[str, tuple[float, float]], total=(600.0, 900.0)) -> list[str]`：
  合計が範囲の外、章の長さが範囲の外（範囲は統合の側が formats.yaml から作る）を、日本語の文で返す。
- `class RenderError(RuntimeError)`
- テスト：小さな画像と短い wav で1章2ショットの動画を作り、長さを確かめる（ffmpeg が無ければ skip）。g7_issues。

### koten.publish_kit（公開用キット）

`src/koten/publish_kit/kit.py`

- `chapter_lines(manifest: VoiceManifest) -> list[str]`：「00:00 タイトル」。00:00 から、昇順、10秒未満の章は
  前の章にまとめる、3つ未満なら空（YouTube のチャプターの条件。D-007）。1時間を超えたら h:mm:ss。
- `build_description(kit: KitInput, manifest: VoiceManifest) -> str`：SPEC §8.11 の①〜⑪の順。
  ①つかみ ②約束 ③▼目次（chapter_lines） ④▼この動画で読んだ古典（作品ごとに1行：著者『作品』（訳者訳）
  「章」／底本／URL／ライセンス、訳の表示） ⑤▼この動画で使った調査・データ ⑥▼背景と昔の資料の出典
  ⑦▼参考にした本（books があるときだけ。見出しのすぐ上に「（広告）」と amazon_notice）⑧クレジット
  ⑨注意書き ⑩問いかけ ⑪ハッシュタグ（最大3つ。# を付ける）。空の節は見出しごと出さない。
  5000字を超えたら DescriptionError（YouTube の上限は D-036 で確かめる）。
- `build_srt(manifest: VoiceManifest, *, max_chars=28) -> str`：文ごとの字幕。長い文は max_chars で区切って
  2行まで、それ以上は時間を文字数で割って次の字幕に。時刻は章の offset を足す。
- `ad_break_seconds(manifest) -> list[float]`：章の切れ目（最初を除く）。
- `write_kit(kit: KitInput, manifest: VoiceManifest, media: Path) -> dict[str, str]`：kit/description.txt・
  kit/subtitles.srt・kit/chapters.txt を書き、パスを返す。
- テスト：チャプターの条件、説明欄の並びと空の節、字幕の時刻と分け方、上限。

### koten.review（確認画面）

`src/koten/review/page.py`

- `build_review_html(bundle: ReviewBundle, out_path: Path) -> Path`：1枚の HTML（外を読まない。動画と画像は
  out_path からの相対パス）。中身：タイトル・状態、承認できない理由（blockers、目立つように）、注意、
  動画（<video controls>）、サムネイル、台本の全文、一節の原文と読み上げの対応（旧仮名の直しを人が聞いて確かめる）、
  出典とライセンス、ゲートの結果（G1〜G7）、説明欄・チャプター、広告位置の候補、人の一言の状態、
  承認・差し戻しのコマンド（コピーして打つ。このページから DB は変えない）。すべてエスケープ。
- `src/koten/review/actions.py`：
  - `approve(conn, episode_id: str, *, note: str = "", blockers: list[str]) -> None`：state が rendered のときだけ。
    blockers があれば ReviewError（理由を並べる）。state を reviewed、reviewer_note に note。
  - `reject(conn, episode_id: str, *, note: str, to_state: str = "script_done") -> None`：to_state は planned か
    script_done。note は必須。
  - `set_human_take(conn, episode_id: str, *, audio_path: str, text: str) -> dict`：episodes.human_take（JSON）と
    script_json の human_take を更新。声（audio_path・.wav）と字幕の文（text）の両方が要る。省く・文字だけは
    使えない（2026-12-20 オーナー：毎回、自分の声で入れる）。入れたら state を script_done に戻す。
    録音は `koten.voice.take.convert_take` が ffmpeg でモノラル・24000Hz・16bit にそろえて
    `voice/human_take.wav` に置く。承認の前提は `voice_decided`（声があり、省くでない）。
  - `class ReviewError(RuntimeError)`
- テスト：HTML のエスケープ・相対パス・blockers の表示、approve・reject・set_human_take の状態の移り方。

## 「なぜ」の回（2026-12-30。台本の作りは [why_flow](why_flow.md)）

台本は形式 S と同じ形（語り・画面の文字・説明欄の 3 つの層）で保存されるので、声から確認画面までの段の並びも、下の「形式 S」の決まりも、そのまま使う。違う所だけを書く。

- 画面の文字の種類が三つ増えた：`figure`（誰の何の数か・数・年）、`guess`（計算と推定）、`note`（小さい断り）。数字のカードは、記号のある統計の行だけが大きい数字になる。折れ線は、段落の画面の文字がグラフ 1 つだけのときに出る。
- 画面の一覧（`scenes brief`）：昔の人の言葉の章と、例え話の人が提案を試す所は、場面を書いて渡す。ほかは「おまかせ」。
- サムネイルの文字と気持ちは、台本のファイル（`config/whys/（名前）.md`）の `thumbs`・`feel` を使う。
- 説明欄の約束の行は、悩みの代わりに、回の問いを「…という疑問を」の形で入れる。
- 説明欄の「▼数字と研究のくわしい説明」は、同じ人たちに聞いた統計を 1 行にまとめる（`src/koten/media/details.py`。形式 S の回にも効く）。数・年・調査の名前は 1 つも落とさない。1 本目は 6,061 字から 4,793 字になり、上限の 5,000 字に収まった。
- 別の AI の判定が挙げた「直したほうがよい」所は、確認画面の「視聴の確かめ」に「判定役：…」の行で出る。

## 形式 S（段3-3）

形式 S（統計から考える回）の台本は、語り・画面の文字（`screen`）・説明欄（`description`）の 3 つの層。M6 の段の並び（voice → visuals → render → kit → review）はそのままで、形式 S のときだけ次が違う（形式 A〜D の出力は変えない。分けるのは `script.get("format") == "S"`）。AI はどこでも呼ばない。

- 読み込み：`load_episode` に config_dir を渡し、短い言い方・先人・的の記号を解く。台本のあとで台帳の行が消えた・変わった回は、traceback でなく直し方の文で止まる。
- R1 数字の画面の長さ：settings の `[video] number_screen_sec = 8`。読み上げが 8 秒に足りない数字の段落は、段落のあとに無音を足して 8 秒にする（`Line.hold_sec`・`prepare_lines(..., number_hold=...)`）。読み上げが長ければ読み終わるまで出す。次の段落に画面を延ばす形は、次も数字の段落のときに守れないので採らない。
- R2 画面：形式 S のカードは台本の `screen` の層から作る（`src/koten/media/s_screens.py` の `s_card_specs(script, resolver, warnings=None)`。段落の `visual` は使わない）。数字の項目が 1 つだけの段落は、今のグラフのカード（比べる鍵は折れ線 `line_chart`、1 点は `chart`）で、見出しは確かめた短い言い方（`{{stat_name:鍵}}`）。数字が 2 つ以上・数字とほかの項目が混ざる段落・数字の無い項目（研究・昔の人・問いと答え・物語の作品名・事実）の段落は、新しい文字のカード（templates/screen_card.html）に、項目を層の順に並べる。項目の無い段落は今までどおり写真。カードの題・グラフの見出し・画面の文は、1 行に入らないとき、読点（、）・文の終わり・全角の空白のあとで折り返す（調べた人・注意・出典の行は「・」のあとでも。`koten.visuals.cards.phrases`。26 字までのまとまりは途中で切らず、入らなければ文字を小さくする）。
- 名言の画面：名言の段落（`{{saying:ID}}`）は、一節と同じカード（quote_card。縦書き）に、言葉・出典・今の言葉での意味（あれば）を出す（`saying_card_spec`。[sayings](sayings.md)）。詩歌は本文の行のまま改行する。最近の人の言葉（引用の行）では、訳した言葉・出典・「訳は筆者」・元の言葉（小さく）。説明欄は「▼この動画で引用した言葉」の節（`KitInput.quoted`）に、出典・「訳は筆者」・URL を出す。
- R3 物語の一節：同じ段落に付いた事実の項目（時代の言葉の補足）は、一節のカード（quote_card）の下に小さく出す（`note`）。
- R4 文字の項目は、場面の絵に重ねず 1 枚のカードにする（v1）。
- R5 G7（長さ）：全体の長さだけを承認の止めにする。章の長さが目安（章の `target_sec` × (1 ± `[script] length_tolerance`)）から外れたら注（`s_chapter_ranges`）。
- R6 説明欄：台本の `description` の層を、⑤の下の新しい節「▼数字と研究のくわしい説明」に入れる（`KitInput.details`）。この節だけは数字を書いてよい（D-036 の置き換え）。物語の出典の行（`{{source:…}}`）は ④ に同じ出典があるので入れない。同じ行は 1 度だけ。5000 字の上限は今までどおり。上限を超える回は、この節（見出しと行）を固定コメント用の文 `kit/pinned_comment.txt`（`build_pinned_comment`）に分け、説明欄の同じ場所には「数字と研究のくわしい説明は、固定したコメントに書きました」（`PINNED_LINE`）の 1 行だけを書く（2026-12-17 オーナー「1.はい」）。kit の段の注で、公開のあとで貼って固定するよう知らせ、確認画面の説明欄の下に「固定コメント」の節を出す。分けても説明欄が上限を超える・固定コメント用の文がコメントの上限（`COMMENT_MAX` = 10000 字。要確認）を超える・説明欄にその 1 行があるのに文のファイルが無い、のどれかなら承認の止め（はじめの 2 つは `kit/over_limit.json` に残し、3 つ目は確認画面を作るときに確かめる）。収まる回を作り直せば、どちらのファイルも消える。
- R7 つかみ（①）：最初の章の、統計・研究の記号（`S_NUMBER_PLACEHOLDERS`）の無い最初の語りの段落。無ければ節を出さない。
- R8 台帳の問題：確かめた短い言い方が足りないのは承認の止め。先人の注（`senjin_issues`）と、企画のあとで変わった的（`target_issues`）は注。
- R9 物語の一節の読み方：A〜D と同じ `writer.read_as(候補)`。
- R10 やらないこと：VOICEVOX の辞書への人名の追加（読み違いは確認画面で聞いて config/readings.csv で直す）、棒グラフ。BGM を流す仕組みは 2026-12-29 に足した（docs/music.md）。形式 S のサムネイルは 2026-12-29 に作り直した（ChatGPT の絵に、文字を重ねる）。
- 確認画面：「承認できない理由」と注意のすぐ下に「この回の筋」の節（`ReviewBundle.thesis`。`thesis_card` の行。エスケープ）。「台本の全文」は `render_s` の行（語り・「画面：」・「説明欄：」）。画面に出ない項目は注（visuals warnings）として出る。

