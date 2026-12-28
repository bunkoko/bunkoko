# 絵の描き方と動きの見本（2026-12-28）

アーティファクト「絵の描き方と動きの見本」を作ったプログラム。動画の仕組みではなく、オーナーに見せる見本だけのもの。

| ファイル | 中身 |
|---|---|
| lib.py.txt | 場面の絵の部品（床・机・人・明かりなど）。2026-12-27 の 45 枚もこの部品で描いた |
| styles.py.txt | 「渡される束」と「自転車の朝」を、今の形・髪と服・髪と服と顔の 3 通りで描く（scenes.js を書き出す） |
| cats.py.txt | 黒い猫のしっぽ（13 コマ）と歩き（1 周 24 コマ）。歩きは、足がつながって見えないように奥の足を分けて描き直した（2026-12-28）。`2026-12-22-black-cat` フォルダの catlib.py・expressions.py を使い、config/assets/cat/motion.json を書き出す |
| people.py.txt | 髪と服を付けた 12 場面（オーナーの返事のあとで描いた。templates/narration の counter・warehouse・factory・playroom・care・old_writer・desk_handed・ask・talk・meeting・phone_call・with_child） |
| index.html | 見本のページ。scenes.js・cats.js と、場面の絵「明かりのついた窓」の写し（windows.jpg）を読む |

動かすときは、`.txt` を外して同じフォルダに並べる：`python3 styles.py`、`uv run --no-project --with shapely --with scipy python cats.py`。
