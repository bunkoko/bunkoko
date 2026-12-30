"""形式 S（統計から考える回）の台本の書き手（段3-2。prompts/script_v18.md）。

AI が書くのは、章の見出し・語り手の考え（身近な例と、反対の声への答えを含む）・語りのつなぎの文・
例え話の人物の場面。話し方は、オーナーが「いい感じ」と言った見本（docs/research/
2026-12-28-script-compare/sample.md）に合わせる：考えは「私たち」で語りの三割ほど、はじめに答えの数、
対処法の章で何番目の答えか、数まで読む統計は回で三つか四つ、研究は三つの短い文。
例え話の人物は企画の persona（台帳から回ごとに選んだ人。koten.plan.persona）で、プロンプトの決まりと
章の書き方の手本の {persona_name}・{persona_job} に、その人の呼び名と仕事を章ごとに差し込む
（2026-12-20 オーナー）。{answers_line}・{answer_no} には、答えの数と番号の言い方を差し込む。
はじめの章とその前後の数字の章の書き方は、企画の入り方と数字の章の順（layout。koten.plan.layout）
で選ぶ（_guide。2026-12-20 オーナー 質問2）。
数・研究・昔の人・問い・答え・提案・物語の原文・背景の事実は記号（{{種類:鍵}}）で書かせ、プログラムが
確かめた文を差し込む。
章ごとに、使える記号と差し込まれる文の一覧（s_marks.allowed_marks）・要る記号（s_marks.needs）・
目安の字数・回の章の並び・前の章までの語り（記号を差し込んだ文）・章の材料（_notes）を渡す。

- write_chapter：1 章を書かせ、build で台本の章にする
- build：段落の並びに ID・画面の種類・研究と事実の ID を付ける（はじめの章のほかは、頭に見出しの
  段落）
- assemble：章を台本 JSON（版 1.5・形式 S）にまとめる。章の screen と台本の description は
  画面の文字と説明欄の部品（Task 7）が足す

書いたものの検査は koten.script.s_checks、判定は判定役（Task 6）、書き直しの流れは Task 8。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from koten.llm import ChatLLM, fill, load_prompt, parse_json_object
from koten.plan.layout import layout_line
from koten.plan.persona import persona_line
from koten.plan.planner import COPING_ROLES, STATS_ROLES
from koten.script.data import EpisodeData
from koten.script.gates import resolver_for
from koten.script.placeholders import FINDING_KINDS, PLACEHOLDER, STAT_KINDS, Resolver, marks
from koten.script.s_listener import (
    CAT_PREFIX,
    chapter_schema,
    is_listener,
    listener_guide,
    place,
    plan_slots,
)
from koten.script.s_marks import (
    COUNT_WORDS,
    _senjin_id,
    allowed_marks,
    answer_chapter_ids,
    episode_answers,
    episode_proposals,
    how_ready,
    layout_of,
    lead_stat,
    mark,
    needs,
    own_question,
    proposal_kind,
    saying_of,
    story_marks,
)
from koten.script.writer import ScriptConfig, _cut, featured_books, read_as

S_SCHEMA_VERSION = "1.6"  # 1.6：聞き手の猫の段（kind listener）。形式 S はいつも 1.6
S_FALLBACK_QUESTION = "動画で話した提案のうち、明日試してみたいものはあっただろうか"
PREVIOUS_MAX = 6000  # 前の章までの語りを渡す字数（古い章から切る。判定役も同じ）
GAP = "\n\n"  # 前の章の語りの、章のあいだ
NO_PREVIOUS = "（まだ無い。この章が最初の章）"
TITLE_CUT = 40
UNREADABLE = "書き手の答えを読めなかった"  # 出力が読めなかった章の問題（流れが書き直させる）

# 見出しが使えないときの仮の見出し
S_ROLE_TITLES = {
    "opening": "はじめに",
    "stats_past": "昔と比べると",
    "stats_now": "いま",
    "study": "今の働く人では",
    "coping_work": "どうすればいいか",
    "coping": "どうすればいいか",
    "coping_extra": "どうすればいいか",
    "recap": "答えをまとめる",
    "story": "物語で振り返る",
    "ending": "おわりに",
}
# 章の役の名前（プロンプトで書き手に見せる）
S_ROLE_NAMES = {
    "opening": "つかみ",
    "stats_past": "昔と比べる数字",
    "stats_now": "いまの数字と、例え話の人物",
    "study": "今の人を調べた研究",
    "coping_work": "対処法（仕事のやり方の面）",
    "coping": "対処法",
    "coping_extra": "もう一つの対処法",
    "recap": "答えをまとめる",
    "story": "物語で振り返る",
    "ending": "おわり",
}

# 手本の場面を写させない（2026-12-10 オーナーの見直し④：おわりの章の手本の「帰りの電車で」を写し、
# 前の章の「台所で」と食い違った）。前の章の場面に戻る書き方の手本に付ける
OWN_SCENES = (
    "手本の場所・時・出来事は別の回のもの。そのまま写さず、この回の前の章までの語りの場面に合わせる"
    "。前の章の場面に戻るときは、同じ場所・同じ時のまま描き、新しい場所や時を作らない。ただし、"
    "前の章の文と同じ言い方で文を終えない（同じ文末は検査が止める）。"
)
# 例え話の人物の場面を初めて描く章（いまの数字の章）に付ける
FIRST_SCENES = (
    "手本の場面は別の回のもの。そのまま写さず、この回の悩みに合う場面を描く。ここで描いた場所と時"
    "が、あとの章の場面のもとになる（あとの章は、同じ場所・同じ時に戻る）。"
)

# 身近な場面の手本（「私たち」の場面）に付ける
OTHER_SCENES = "手本の場面は別の回のもの。そのまま写さず、この回の悩みに合う場面にする。"

# 手本の {answers_line}・{answer_no} は、この回の答えの数と、章が何番目の答えかで、書き手が差し込む
# （answers_line・answer_no。はじめに答えの数を言い、対処法の章で番号を言う。2026-12-28 オーナーが
# 「はい」と言った見本の話し方）

_COPING = (
    "この回の{answer_no}を話す章。答え → 提案 の順は守り、"
    "ほかの部品は、話が自然に流れる所に置く。前の対処法の章と同じ並びにしない。部品ごとに段落を変え"
    "る。\n"
    "- 答え：答えが二つ以上の回は、記号の前で、何番目の答えかを言う（手本：「{answer_no}はこうだ。"
    "{{answer:鍵}}。」）。"
    "問いの記号は読まなくてよい。読むなら、続きまで読んで答えの前に置く（手本：「{{question:鍵}}。"
    "{{question2:鍵}}。」）。\n"
    "- 考え：答えのあとで段落を変え、なぜそう思うのかを、「私たち」の毎日で起きることから、"
    "二つか三つの文で話す（手本：「私たちは忙しい日ほど、順番を考える。急ぎのものが先か、"
    "重いものが先か。だが、どう並べかえても、紙に書いた仕事は一つも減らない。きれいに並んだ紙が一枚"
    "できるだけである。」）。記号の文に無いことを、世の中の事実として言い切らない。\n"
    "- 反対の声：一度だけ、二つか三つの短い文で受けて答える。出し方は、「語り手の考え」の決まりに"
    "ある三つの形のうち、前の対処法の章で使っていないものにする。提案に無い行いを勧めない。答えは、"
    "まだ話していない提案を知らない人にも、それだけで分かる文にする。\n"
    "- 昔の人（材料にあるときだけ）：前置きしてから名前と「どんな人か」を出し、したことを記号で言う"
    "（手本：「では、どうするのか。ここで、{{senjin_name:ID}}の話をしよう。{{senjin_who:ID}}"
    "{{senjin:ID}}」）。したことの記号は「名前は、〜」で始まる文（短い文が続くこともある）なので、文の"
    "頭に置く。そのあと、今の私たちに引き寄せる文を、一つか二つ足す。したことの、どこがこの章の答えに"
    "当たるのかが、聞いた人に自然に分かるように書き、「答えとつながる所は」のように説明しない（手本：「皇"
    "帝の仕事と私たちの仕事は、まるで違う。それでも、手を付ける前に聞くことは同じでいい。」"
    "「{persona_name}の一日に置きかえてみる。」）。この文で、昔の人が考えたこと・"
    "大事にしたこと・どう決めていたかを言い直さない（「〜た、と言える」と書かない）。"
    "前置きとこの文では、昔の人の時代（遠い昔・ずいぶん昔・大昔・昔に生きた・当時・何百年・世紀）を"
    "言わず、国や場所・持ち物・したことも、記号の文に無いことを足さない（どんな人かは "
    "{{senjin_who:ID}}、したことは {{senjin:ID}} が言う。「ずいぶん昔に生きた一人」「似た紙が、昔の"
    "机の上にもあった」とは書かない。記号の文が言ったしたことを、短く指すのはよい）。"
    "記号の文に無い経歴・気持ち・言葉を足さない。\n"
    "- 研究（材料にあるときだけ）：身近な場面（「私たち」の場面）の短い一文でつなぎ（手本：「家に帰"
    "っても、仕事の続きが頭に浮かぶ夜がある。」。前の章の終わりと同じ場面で始めない）、研究の段落に"
    "は研究の文だけを置き、あとの段落で身近な例を二つか三つの文で見せる。提案に近いことを試した研究"
    "は、提案より前に置く。\n"
    "{proposal_guide}"
    "- 終わり：段落を変え、例え話の人物が提案どおりにする場面を、二つまでの短い文で描く（手本：「"
    "{persona_name}なら、夕食のあとは、会社のメールも資料も開かないと決める。」）。"
    "提案に無い行いを足さない。提案の条件を落とさない・似た別の言葉に替えない。提案の文と同じ言葉を"
    "十二字以上続けず、その人の具体的な行いで描く。"
    "その人が書く文や言う言葉を「」で見せるなら、提案の形のとおりにする（自分の名前を主語にする提案"
    "なら、「」の中も「{persona_name}は、」から書く）。"
    "この場面は「{persona_name}なら」と書く仮の話である。あとの章では、その日にしたことのように言い"
    "直さない。場面の代わりに、章の話を一行でまとめて終えてもよい（手本：「順番を決めるのは、"
    "そのあとでいい。」）。\n"
    "前置き・つなぎ・反対の声・引き寄せる文は、前の章で使った言い方（文末も）を繰り返さず、"
    "章ごとに変える（同じ文末の繰り返しは検査が止める）。"
    + OWN_SCENES
    + "確かめ方の文（「試した日と試さない日で比べてほしい」）と、「試してみてほしい」の呼びかけは"
    "書かない。\n"
)

# 短い言葉（名言。企画の saying_id）から始める章の、始めの二つの段落
_SAYING_BODY = (
    "- 言葉：章のはじめの段落に、名言の記号 {{saying:ID}} だけを置く（前後に言葉を足さない。言葉と"
    "出典は画面に出る）。\n"
    "- 誰の言葉か：次の段落を、記号 {{saying_about:ID}} で始める。続けて、その言葉が今の私たちの"
    "何に当てはまるかを、一つか二つの短い文で言う（手本：「そう言いたくなる日は、今の私たちにもある。」"
    "）。材料の「言葉の意味」から外れない。言った人の経歴・気持ち・ほかの言葉を足さない。この言葉を、"
    "あとの段落で言い直さない。\n"
)
_SAYING_COPING = (
    "この章は、名言から始める。\n" + _SAYING_BODY + "そのあとの段落で、この章の答えにつなげる。\n"
)

# 対処法の章の、提案の話し方（s_marks.proposal_kind で選ぶ）：短い文に分けた言い方があるか、無いか
_PROPOSAL_HEAD = "- 提案：研究の無い段落で、それまでの考えを受けて、押しつけない形で言う"
PROPOSAL_GUIDES = {
    "proposal": (
        _PROPOSAL_HEAD + "（手本：「だから私なら、{{proposal:鍵}}ようにしてみたい。」"
        "「これは私の考えだが、{{proposal:鍵}}のがいいのではないだろうか。」"
        "「{{proposal:鍵}}のは、どうだろうか。」）。前の対処法の章と違う言い方にする。\n"
    ),
    "proposal_say": (
        _PROPOSAL_HEAD + "。提案の記号 {{proposal_say:鍵}} は、いくつかの短い文として入り、「。」で"
        "終わる。記号の前に、私の考えだと分かる短い一文を置く（手本：「だから、私ならこうしてみたい。"
        "{{proposal_say:鍵}}」「これは私の考えだが、こういうやり方はどうだろうか。"
        "{{proposal_say:鍵}}」）。記号のすぐあとに「ようにしてみたい」「のがいい」のような続きを付け"
        "ない。あとに、短い一文で受けてもよい（手本：「そのくらいの始め方で、いいのではないだろうか"
        "。」）。前の対処法の章と違う言い方にする。\n"
    ),
}

# 物語の章の書き方の部品。流れは、どんな場面のある物語か → 作品の紹介 → あらすじ → 人物の状況 →
# 原文 → 原文の終わりの知らせ → 言い直し → 似ている所 → ことわり → 私の考え（段3-4）。あらすじ・
# 人物の状況の記号が無い章（段3-4 より前の企画・古典の空の状況）は、その所を「原文の前の場面を短く
# 言う」にする（_story_guide）
_STORY_HEAD = (
    "物語の章。二分ほどで読み終える。この回で話したことを、物語の一場面で振り返る。"
    "すぐ前の章は、答えのまとめである。話が終わったと思った人にも、なぜ物語を聞くのかが分かるように"
    "する。流れは次のとおり。はじめの一文で、この回の悩みと重なる場面が出てくる物語だと言う（手本："
    "「疲れて何も目に入らなくなった人が、窓の外の小さな出来事に心を動かされる小説がある。」）→ "
    "そのまま作品を、二つまでの短い文で紹介する（作品名 {{title:候補}}・書いた人 {{author:候補}}・"
    "背景の事実 {{fact:…}} の記号で。記号の無い年や経歴を書かない）→ "
)
_STORY_SYNOPSIS = (
    "作品のあらすじを、あらすじの記号 {{synopsis:ID}} だけの 1 文で言う（前後に言葉を足さず、"
    "中身を自分の言葉で言い直さない）→ "
)
_STORY_SCENE = (
    "原文の前の人物の状況を、人物の状況の記号 {{scene:ID}} だけの 1 文で言う（同じく、言葉を"
    "足さず、言い直さない）→ "
)
_STORY_CONTEXT = "原文の前の場面を、前後の文脈に書いてあることだけで短く言う → "
_STORY_TAIL = (
    "短い一文で、原文を読むと知らせる（手本：「そのときの場面を、原文のまま読む。」）→ "
    "原文（{{quote:候補}} だけの段落）→ 次の段落のはじめに、原文がここで終わったと知らせる短い一文"
    "（手本：「ここまでが、小説の文である。」）→ 何が起きたかを、一つか二つの文で言い直す（原"
    "文と前後の文脈にあることだけ）→ 例え話の人物の場面（それまでの章のどこか）を思い出せる文で、"
    "似ている所を一文で言う（手本：「帰りの電車でも、残った仕事のことを考えていた{persona_name}と、"
    "同じところがあると私は思う。」）→ 「もちろん、{{title:候補}}は小説で、何かを確かめたものでは"
    "ない。」のように、物語が証拠ではないことを、作品の名前で一度だけことわる（すぐ前で例え話の人物の"
    "話をしているので、「これは」と指さない。似ている所を言う段落の中に置き、一文だけの段落にしない"
    "）→ 私の考えを、二つまでの文で言う。"
    "この考えは、材料の「この回の答え」のどれか一つに、物語の場面をつなげる（手本：「あの人の疲れを忘れさせたのは窓の外の出来事だった"
    "が、{persona_name}の一日の終わりは、{persona_name}自身が決めていい。」「それでも私は、"
    "仕事の終わりを決めて、その先の時間を、仕事でないことのために空けておきたい。」）。"
    "答えの文を写さず、答えのどれにもつながらない感想（「急ぐ姿を、段取りの悪さのしるしとは思いたく"
    "ない」のような、人物の見方だけの一言）で終えない。前の章を名前で指さない（「家に帰ってからの部"
    "分で話した」とは書かない）。本文に無いこと（「仕事帰りだ」など）を言わず、読む理由を崩す断り（"
    "「仕事帰りかどうかは書かれていない」など）も足さない。対処法の章の「{persona_name}なら〜」"
    "は仮の話である。{persona_name}がその提案をしたとは書かない（「あの朝、{persona_name}は〜した」"
    "と書かない）。困っていた場面を思い出させるか、「{persona_name}なら」の形のままにする。"
    "提案で物事がうまく運んだ（手が動いた・仕事が片づいた）とも書かない。研究・統計・問い・"
    "答え・提案の記号は置かない。物語のあとに問いと答えのまとめを書かない。" + OWN_SCENES
)
# あらすじ・人物の状況の記号の無い物語の章の書き方（段3-4 より前の企画）
STORY_GUIDE_WITHOUT_ROWS = _STORY_HEAD + _STORY_CONTEXT + _STORY_TAIL

# 数字の 2 つの章の書き方の部品（入り方と順で組み替える。layout_guide）
_PAST_BODY = (
    "昔と比べる数字の章。数字の段落と、考えの段落に分ける。\n"
    "- 数字：材料に「数まで読む」と書いた統計を、名前・二つの年・二つの数の記号で読む（手本：「まず"
    "、時間の数字から見る。{{stat_name:比べる鍵}}は、{{stat_year:年1の鍵}}の{{stat_value:年1の鍵}}"
    "から、{{stat_year:年2の鍵}}には{{stat_value:年2の鍵}}に{{stat_move:比べる鍵}}。」）。"
    "ほかの統計は数を読まない。話の流れに要るものだけ、名前と動きを一文で言う（手本：「休みのほうも"
    "見てみる。{{stat_name:次の比べる鍵}}は{{stat_move:次の比べる鍵}}。」）。読まない統計の数は、"
    "プログラムが画面と説明欄に出す。\n"
    "- 考え：段落を変え、数字を見て私たちが気づくことを、二つから四つの文で話す（手本：「数字の上で"
    "は、働き方は昔と同じではない。それなのに、夕方の紙の下半分は、手つかずのまま残っている。"
    "変わったのは、会社にいる時間の長さだけなのだろうか。」）。動きを言い直すなら、"
    "記号の文と同じ向きで、一度だけ短く"
    "言う。数字に出ていない理由（「〜だから減った」）を言い切らない。" + OTHER_SCENES + "\n"
)
_PAST_NO_PERSONA = "例え話の人物はまだ出さない。"
# 人の一場面から入る回（scene）の昔と比べる章：人物ははじめの章で出ている
_PAST_PERSONA_SHOWN = "例え話の人物の場面はこの章では描かない（呼び名を一度出すのはよい）。"
# 今を見てから昔と比べる回（now_first）の昔と比べる章：いまの数字の章のあとに来る
_PAST_AFTER_NOW = (
    "章の初めの一文は、今の数字から昔の数字へ移る言い方にする（手本：「昔の数字と並べてみる。」。"
    "前の章の終わりの問いかけを、同じ形で繰り返さない）。例え話の人物の場面はこの章では描かない（呼"
    "び名を一度出すのはよい）。"
)
_NOW_HEAD = (
    "いまの数字と、例え話の人物の章。数字・考え・場面の順に、段落を分ける。\n"
    "- 数字：今の値を記号で読む（手本：「では、仕事の重さはどうか。{{stat_name:鍵}}は、"
    "{{stat_year:鍵}}で{{stat_value:鍵}}だ。」）。数まで読むのは、材料に「数まで読む」"
    "と書いた統計と、話の流れに要るときのもう一つまでにする。読まない統計の数は、プログラムが画面と"
    "説明欄に出す。"
)
_NOW_PAST_NAMES = (
    "昔と比べた統計は、名前の記号 {{stat_name:…}} でだけ触れてよい（数・年は読まない）。"
)
_NOW_THOUGHT = (
    "\n"
    "- 考え：段落を変え、数字を受けて私たちが思うことを、一つか二つの文で話す（手本：「量の重さは、"
    "会社にいた時間の長さだけでは測れない。」）。\n"
)
_NOW_INTRO = (
    "- 場面：段落を変え、例え話の人物を出す（手本：「ここで、ある一日を思い浮かべてみてほしい。"
    "たとえば、{persona_name}という{persona_job}がいるとしよう。」）。そのあと、その人の一日の困り"
    "ごとを、三つから五つの短い文で、目に浮かぶ場面にする（手本：「週の初めの朝、{persona_name}は、"
    "今週やることを紙に書き出す。上から順に片づけていく。昼過ぎ、上司から急ぎの頼まれごとが入る。"
    "夕方、紙の下のほうは、まだ手つかずのまま残っている。帰りの電車でも、残った仕事のことを考えてい"
    "る。」）。"
)
# 人の一場面から入る回（scene）のいまの数字の章：はじめの章で出した人物に戻る
_NOW_BACK = (
    "- 場面：段落を変え、はじめの章の{persona_name}の場面に戻る（手本：「{persona_name}の一日に戻っ"
    "てみる。」）。紹介し直さない（「たとえば〜がいるとしよう」と書かない）。はじめの章の場面と食い"
    "違わせず、その日の続きの場面を、二つか三つの短い文で足す。"
)
_NOW_TAIL_BODY = (
    "場面は、この回の悩みに沿い、"
    "あとの対処法の章で、その人が提案どおりにする場面につなげられるものにする。例えの中に、"
    "年数・件数・時刻・人数のような数を書かない。"
)
_NOW_TAIL = FIRST_SCENES + _NOW_TAIL_BODY
# 今を見てから昔と比べる回（now_first）のいまの数字の章の終わり
_NOW_TO_PAST = (
    "章の終わりに、昔はどうだったかを次に見ると一言で言う（手本：「では、昔はどうだったか。」）。"
)

# はじめの章の部品（入り方のどれでも使う）
_OPENING_SIGNPOST = (
    "終わりの段落で、この回で考えることを、一つの問いかけにして自分の言葉で短く言い、先に数字を見る"
    "ことと、答えの数を言って終える（手本：「量が多すぎて終わらない日に、私たちには何ができるのか。"
    "{answers_line}」）。"
    "答えの中身は、まだ言わない。"
)
_OPENING_RULES = (
    "この章では数と年を読まない（数と年は、このあとの数字の章で読む。同じ数を続けて二度読まないため"
    "）。台本の作りの言葉（記号・章・数と年を読む）を使わない（「二つの数字を、年と数まで読んでいく"
    "」とは書かない）。物語や小説の予告はしない。挨拶・チャンネルの紹介・登録のお願いは入れない。"
)
_OPENING_NO_PERSONA = (
    "例え話の人物はまだ出さない（紹介は、いまの数字の章でする。この章では「例え話」「実在しない」と"
    "書かない）。"
)

# 答えをまとめる章の部品。問いの言い方は s_marks.own_question で選ぶ（recap_guide）：答えが二つ以上
# の回は、はじめの章の道しるべの問いかけを、自分の言葉で（的の問いは、答えの一つにしかかからない）。
# 答えが一つの回と、入り方が「回の問いから」の回は、問いの記号で、続きまで（答えは、続きの問い
# 「〜なら、何ができるのか」への答え）
_RECAP_HEAD = (
    "答えをまとめる章。短くする。前置きは無くてよい（「ここまでを、まとめておく。」で始めてもよい"
    "）。"
)
_RECAP_OWN_QUESTION = (
    "はじめに、この回の問いを一文で言う。この回の問いは、はじめの章の終わりで、答えの数を言う前に"
    "立てた問いかけである。前の章までの語りから探し、同じ言葉を「」に入れて言う（手本：「この回の"
    "問いは、「量が多すぎて終わらない日に、私たちには何ができるのか」だった。」）。答えのどれか一つ"
    "だけに当てはまる問いに狭めない。問いの記号は使えない。"
)
_RECAP_QUESTION_MARKS = (
    "はじめに、この回の問いを、続きまで記号で言う（手本：「この回の問いは、「{{question:回の鍵}}。"
    "{{question2:回の鍵}}」だった。」。続きの記号が一覧に無ければ、はじめの記号だけ。回の鍵は、この章"
    "の材料に書いた鍵。対処法の章のほかの問いは読まない）。"
)
_RECAP_ANSWERS = (
    "続けて、対処法の章の答えをすべて、記号で順に言う（答えが三つなら、手本：「私の答えは、三つある。"
    "まず、{{answer:鍵}}。次に、{{answer:次の鍵}}。そして、{{answer:最後の鍵}}。」。二つなら「私の答"
    "えは、二つある。まず、{{answer:鍵}}。そして、{{answer:次の鍵}}。」と「次に」の文を除く。一つなら"
    "「私の答えはこうだ。{{answer:鍵}}。」）。個数は答えの数に合わせる。「私の答えは、」のすぐあとに"
    "答えの記号を置いて文を終えない（答えは動きの言葉か「〜だ」で終わるので、主語と文末がかみ合わない"
    "）。提案の記号・研究・昔の人・例え話の新しい場面・新しい考えは入れない。"
)

# 章の役ごとの書き方（オーナーが「いい感じ」と言った見本 docs/research/2026-12-28-script-compare/
# sample.md の語りを手本に。手本は別の回の語りで、言い回しの参考）。{persona_name}・{persona_job}・
# {answers_line}・{answer_no} は _guide が差し込む。はじめの章と数字の 2 つの章は、入り方と順で
# _guide が選び直す（ここの文は「数字から」・「昔と比べてから今」）
S_ROLE_GUIDE = {
    "opening": (
        "つかみ（最初の四十秒から一分ほど）。身近な場面で「自分のことだ」と思ってもらい、"
        "数字で「へえ」と思ってもらう。段落を四つに分ける。\n"
        "- 身近な場面：この回の悩みが表れる場面を、二つか三つの短い文で描く。主語は「私たち」"
        "にする（手本：「夕方になっても、やることを書いた紙の下半分は、手つかずのまま残っている。"
        "そういう日、私たちはつい、自分の仕事が遅いせいだと思う。」）。" + OTHER_SCENES + "\n"
        "- 数字：段落を変え、昔と比べる統計の名前と動きを、記号で一つだけ言う。前の段落の思い込みと"
        "違う向きなら、違うと言ってから出す（手本：「けれど数字を見ると、少し様子が違う。"
        "{{stat_name:比べる鍵}}は{{stat_move:比べる鍵}}。」）。同じ向きなら、つなぎを変える（手本："
        "「数字にも、同じ様子が表れている。」）。動きの記号が一覧に無ければ、"
        "名前の記号 {{stat_name:鍵}} で、何の数字を見るかだけを言う。\n"
        "- 考え：段落を変え、数字を受けた考えか問いかけを、一つか二つの文で言う（手本：「だとしたら"
        "、足りないのは、本当に私たちの速さなのだろうか。」）。\n"
        "- 道しるべ："
        + _OPENING_SIGNPOST
        + "\n"
        + _OPENING_RULES
        + "問い・答えの記号は使わない。"
        + _OPENING_NO_PERSONA
    ),
    "stats_past": _PAST_BODY + _PAST_NO_PERSONA,
    "stats_now": _NOW_HEAD + _NOW_PAST_NAMES + _NOW_THOUGHT + _NOW_INTRO + _NOW_TAIL,
    "study": (
        "今の人を調べた研究の章。研究一つにつき、つなぎ → 研究 → 身近な例 → 考え の順に、"
        "段落を分けて話す。研究が二つあるときは、二つ目のつなぎと身近な例を短くするか、"
        "二つの研究を受けた考えを、終わりにまとめて言う。\n"
        "- つなぎ：身近な場面（「私たち」の場面）の、短い一文（手本：「仕事が終わらなかった日は、"
        "夜まで長い。」）。前の章の終わりと同じ場面で始めない。研究・実験・調査の言葉を使わない。\n"
        "- 研究：研究の文だけの段落にする。話し方は材料に書いてある（三つの短い文か、一つの文）。\n"
        "- 身近な例：研究の文が言う様子を、見る人の毎日にありそうな場面にして、二つか三つの短い文で"
        "見せる（手本：「思い当たる人もいるだろう。湯船の中で、まだ送っていない見積もりの文面を考え"
        "ている。布団に入ってから、明日の朝いちばんに出す連絡を思い出す。」）。研究が調べたことのよ"
        "うに言わない。\n"
        "- 考え：一つか二つの文で言う（手本：「それは気持ちの切り替えが下手だからではなく、"
        "どこで終わりにするかを、まだ決めていないだけなのかもしれない。」）。研究そのものへの感想や"
        "評価は足さない。\n" + OWN_SCENES
    ),
    "coping_work": "対処法の章（仕事のやり方の面）。"
    + _COPING
    + "並びの例（この章に無いものは飛ばす）：答え → 考え → 反対の声 → 昔の人 → 提案 → 終わり。",
    "coping": "対処法の章。"
    + _COPING
    + "並びの例（この章に無いものは飛ばす）：身近な場面 → 研究と身近な例 → 答え → 考え → 昔の人 → "
    "反対の声 → 提案 → 終わり。",
    "coping_extra": "もう一つの対処法の章。"
    + _COPING
    + "並びの例（この章に無いものは飛ばす）：昔の人 → 答え → 考え → 研究と身近な例 → 反対の声 → "
    "提案 → 終わり。",
    "recap": _RECAP_HEAD + _RECAP_OWN_QUESTION + _RECAP_ANSWERS,
    "story": _STORY_HEAD + _STORY_SYNOPSIS + _STORY_SCENE + _STORY_TAIL,
    "ending": (
        "おわりの章。例え話の人物の次の日を描き、対処法の章のそれぞれの提案を、その人がする場面で、"
        "一つか二つの短い文ずつ見せる。それぞれの提案は、前の章までの語りで、その人ならこうする、"
        "と描いた場面を探し、同じ場所・同じ時で描く。描いた場面が無い提案は、その人が困っていた場面"
        "に戻って描く（前の章の文と同じ言い方で終えない）（手本：「次の日、あの同じ場面で、"
        "また自分を責める言葉が浮かぶ。今度の{persona_name}は、自分の名前から書き出し、抱えた束と"
        "終えた束だけを書く。」。手本の「あの同じ場面で」には、この回の前の章までの語りの場所と時を"
        "入れる。「{persona_name}は」と書き出し、のように、書く言葉を文の中に入れない。声では「」が"
        "聞こえず、文の主語に聞こえる）。"
        + OWN_SCENES
        + "提案の文と同じ言葉を十二字以上続けず、提案に無い行いを足さない。提案の条件を落とさない・"
        "似た別の言葉に替えない。段落を変え、この回で考えたことを、一つか二つの文で「私たち」"
        "の明日につなげる（手本：「全部が片づく日は、来ないのかもしれない。それでも、"
        "今日の終わりは決められる。」）。そのあと「あなたも、明日、この中のどれか一つを試してみてほ"
        "しい。」と一度だけ呼びかけ、コメントを募る（手本：「試したこと、試せなかったことを、"
        "コメントで教えてほしい。」）。答え・提案の記号は置かない（この章で使える記号は無い）。"
        "効き目を約束しない。長いあいさつで締めない。"
    ),
}

# はじめの章の書き方（入り方ごと。2026-12-20 オーナー 質問2）。どの入り方も、身近な場面を先に置き、
# 終わりに答えの数を言う（2026-12-28 オーナーが「はい」と言った見本の話し方）
S_OPENING_GUIDES = {
    "numbers": S_ROLE_GUIDE["opening"],
    "scene": (
        "つかみ（最初の四十秒から一分ほど）。例え話の人物の一場面から入り、見た人が「自分のことだ」"
        "と思うようにする。段落を三つに分ける。\n"
        "- 場面：例え話の人物を、例え話だと分かる言い方で出す（手本：「たとえば、{persona_name}とい"
        "う{persona_job}がいるとしよう。」）。続けて、この回の悩みが表れる一場面を、"
        "目に浮かぶように二つか三つの文で描く（場面は材料の暮らしの場面から選ぶ）。"
        "例え話の断り（「たとえば〜がいるとしよう」）は、この章で一度だけ言う（ほかの章では言わない"
        "）。\n"
        "- 考え：段落を変え、その場面を「私たち」の話に広げる（手本：「この人だけだろうか。"
        "やり残した日の私たちはつい、自分の仕事が遅いせいだと思う。」）。\n"
        "- 道しるべ："
        + _OPENING_SIGNPOST
        + "\n"
        + _OPENING_RULES
        + "統計の名前の記号は使ってよいが、"
        "無くてよい。問い・答えの記号は使わない。例えの中に、年数・件数・時刻・人数のような数を書か"
        "ない。" + FIRST_SCENES
        # 人物の最初の場面はこの章で描く（場所と時が、あとの章の場面のもとになる）
    ),
    "question": (
        "つかみ（最初の四十秒から一分ほど）。この回の問いから入る。段落を三つに分ける。\n"
        "- 身近な場面：この回の悩みが表れる場面を、一つか二つの短い文で描く。主語は「私たち」にする"
        "（手本：「やることを書いた紙の下半分が、手つかずのまま残る日がある。」）。"
        + OTHER_SCENES
        + "\n"
        "- 問い：段落を変え、この回の問いを、問いの記号で言う（手本：「{{question:鍵}}。"
        "{{question2:鍵}}。」。後半の問いが無い回は、はじめの記号だけ。記号をかぎかっこで囲まない）"
        "。問いの記号の文の言い回しは変えず、前後に自分の言葉で一文ずつ足してよい（手本：「今回は、"
        "この問いから始めたい。」）。\n"
        "- 道しるべ：段落を変え、この回で何を手がかりに考えるかを一言で言い（手本：「昔の人の言葉"
        "と、一つの物語も手がかりにする。」）、先に数字を見ることと、答えの数を言って終える（手本：「"
        "{answers_line}」）。答えはまだ言わない（答えの記号は使えない。自分の言葉でも答えを先に言わ"
        "ない）。\n" + _OPENING_RULES + _OPENING_NO_PERSONA
    ),
}
S_OPENING_GUIDES["saying"] = (
    "つかみ（最初の四十秒から一分ほど）。名言から入り、見る人の今日につなげる。"
    "段落を四つに分ける。\n"
    + _SAYING_BODY
    + "- 身近な場面：段落を変え、その言葉が当てはまる、この回の悩みの場面を、二つか三つの短い文で"
    "描く。主語は「私たち」にする（手本：「夕方になっても、やることを書いた紙の下半分は、手つかずの"
    "まま残っている。そういう日、私たちはつい、自分の仕事が遅いせいだと思う。」）。"
    + OTHER_SCENES
    + "\n- 道しるべ："
    + _OPENING_SIGNPOST
    + "\n"
    + _OPENING_RULES
    + "統計の名前の記号は使ってよいが、無くてよい。問い・答えの記号は使わない。"
    + _OPENING_NO_PERSONA
)
# 今を見てから昔と比べる回（now_first）の昔と比べる章の書き方（いまの数字の章は、入り方と順で
# stats_now_guide が組む）
S_NOW_FIRST_GUIDES = {
    "stats_past": _PAST_BODY + _PAST_AFTER_NOW,
}


def stats_now_guide(layout: dict[str, str]) -> str:
    """いまの数字の章の書き方（入り方と順で組む）：人の一場面からの回は、人物を紹介せずに、はじめの
    章の人物に戻る。今を見てから昔と比べる回は、昔と比べた統計の名前に触れず、章の終わりに昔へ
    移ると言う。"""
    scene = layout["opening"] == "scene"
    intro = _NOW_THOUGHT + (_NOW_BACK if scene else _NOW_INTRO)
    # 人の一場面からの回は、最初の場面ははじめの章で描いている（FIRST_SCENES ははじめの章の書き方）
    tail = _NOW_TAIL_BODY if scene else _NOW_TAIL
    if layout["order"] == "now_first":
        return _NOW_HEAD + intro + tail + _NOW_TO_PAST
    return _NOW_HEAD + _NOW_PAST_NAMES + intro + tail


def recap_guide(data: EpisodeData) -> str:
    """答えをまとめる章の書き方（問いを自分の言葉で言う回か、記号で言う回か）。"""
    asked = _RECAP_OWN_QUESTION if own_question(data) else _RECAP_QUESTION_MARKS
    return _RECAP_HEAD + asked + _RECAP_ANSWERS


def answers_line(data: EpisodeData) -> str:
    """はじめの章の終わりで言う、答えの数の文（手本の {answers_line}）。"""
    n = len(answer_chapter_ids(data))
    if 2 <= n < len(COUNT_WORDS):
        return f"まず数字を見て、それから私の答えを{COUNT_WORDS[n]}つ、順番に話していく。"
    return "まず数字を見て、それから私の答えを話していく。"


def answer_no(chapter: dict[str, Any], data: EpisodeData) -> str:
    """対処法の章が、回の何番目の答えか（手本の {answer_no}）。答えが 1 つの回と、ほかの章は
    「私の答え」。"""
    order, cid = answer_chapter_ids(data), chapter.get("chapter_id")
    if len(order) < 2 or cid not in order or order.index(cid) + 1 >= len(COUNT_WORDS):
        return "私の答え"
    return f"{COUNT_WORDS[order.index(cid) + 1]}つ目の答え"


def layout_guide(role: str, layout: dict[str, str]) -> str:
    """入り方と順で選ぶ、はじめの章と数字の 2 つの章の書き方（ほかの役は S_ROLE_GUIDE のまま）。
    差し込み（{persona_name} など）の前の文。"""
    if role == "opening":
        return S_OPENING_GUIDES[layout["opening"]]
    if role == "stats_now":
        return stats_now_guide(layout)
    if role == "stats_past" and layout["order"] == "now_first":
        return S_NOW_FIRST_GUIDES["stats_past"]
    if role == "stats_past" and layout["opening"] == "scene":
        return _PAST_BODY + _PAST_PERSONA_SHOWN  # 人物ははじめの章で出ている
    return S_ROLE_GUIDE.get(role, "")


# 記号の種類の名前（使える記号の一覧で見せる）
MARK_NAMES = {
    "stat_name": "統計の名前",
    "stat_value": "数と単位",
    "stat_year": "年",
    "stat_move": "動きの言葉",
    "stat_src": "調査の名前。画面に出るので、語りで言わなくてよい",
    "finding_say": "研究の短い一文",
    "finding_src": "研究の出典。短い一文と同じ文でだけ使う",
    "finding_how": "研究で誰に何をしたか。三つの短い文の一つ目",
    "finding_by": "研究を発表した所・人・年。あとに「ものだ。」を続ける。三つの短い文の二つ目",
    "senjin": "昔の人のしたこと",
    "senjin_name": "昔の人の名前",
    "senjin_who": "昔の人がどんな人か",
    "senjin_src": "昔の人の話の出典。画面に出るので、語りで言わなくてよい",
    "saying": "名言。この記号だけの段落を、章のはじめに一度だけ置く",
    "saying_about": "誰の、何の言葉か。言葉のすぐ次の段落を、この記号で始める",
    "question": "問い",
    "question2": "問いの続き",
    "answer": "答え",
    "proposal": "提案",
    "proposal_say": "提案。いくつかの短い文として入る",
    "quote": "物語の原文。この記号だけの段落に一度だけ置く",
    "title": "作品名",
    "author": "書いた人",
    "fact": "背景の事実",
    "synopsis": "あらすじ",
    "scene": "人物の状況",
}

S_CHAPTER_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "paragraphs": {"type": "array", "items": {"type": "string"}},
        "episode_title": {"type": "string"},
        "comment_prompt": {"type": "string"},
    },
    "required": ["title", "paragraphs", "episode_title", "comment_prompt"],
    "additionalProperties": False,
}


def human_chapter(plan: dict[str, Any]) -> dict[str, Any]:
    """人の一言の枠の章：企画で human_take の章、無ければ最後の章。"""
    return next((c for c in plan["chapters"] if c.get("human_take")), plan["chapters"][-1])


@dataclass
class SChapterDraft:
    chapter: dict[str, Any]
    episode_title: str = ""
    comment_prompt: str = ""
    # 形の問題（出力が読めなかった：UNREADABLE）。流れは検査の問題と同じに扱う
    issues: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Again:
    """同じ章をもう一度書かせるときに、書き手に見せるもの。"""

    now: SChapterDraft | None = None  # いまの語り（検査に止められた版か、保存した台本の章）
    orders: Sequence[str] = ()  # 直してほしい所（koten script --rewrite の注文）
    later: Sequence[dict[str, Any]] = ()  # この章のあとの、書き直さない章


FIRST_TIME = Again()  # はじめて書く章（見せるものは無い）


def _seconds(chapter: dict[str, Any], tolerance: float, over: float) -> tuple[int, int, int]:
    """章の目安の秒（真ん中・下の端・上の端）。企画の target_sec は数（版 1.6 の企画は秒を割り振った
    あとの数）か [下, 上]。数なら、長さの検査（run.chapter_length_issue）と同じ −tolerance〜+over を
    範囲にする。"""
    sec = chapter["target_sec"]
    if isinstance(sec, list | tuple):
        lo, hi = int(sec[0]), int(sec[1])
        return round((lo + hi) / 2), lo, hi
    return int(sec), round(sec * (1 - tolerance)), round(sec * (1 + over))


def _fixed_chars(chapter: dict[str, Any], data: EpisodeData) -> int:
    """この章の、要る記号から入る文の字数（研究の調べ方・昔の人がどんな人か・物語の一節も）。
    書き手が自分の文の量を決める目安。"""
    allowed = allowed_marks(chapter, data)
    wanted = [mark(n.kinds[0], n.key) for n in needs(chapter, data)]
    if sid := _senjin_id(chapter, data):
        wanted.append(mark("senjin_who", sid))
    wanted += [m for m in allowed if m.startswith(("{{finding_by:", "{{quote:"))]
    return sum(len(allowed.get(m, "")) for m in dict.fromkeys(wanted))


def _fact_id(key: str) -> str:
    return key.partition(".")[0].strip()


def _card(kind: str, key: str) -> dict[str, Any] | None:
    """記号の種類の画面（統計 → グラフ、研究 → 研究のカード、事実 → 事実のカード）。"""
    if kind in STAT_KINDS:
        return {"type": "chart", "ref": key}
    if kind in FINDING_KINDS:
        return {"type": "finding_card", "ref": key}
    if kind == "fact":
        return {"type": "fact_card", "ref": _fact_id(key)}
    return None


def persona_of(data: EpisodeData) -> dict[str, Any]:
    """企画の例え話の人物。無ければ ValueError（koten script が書く前に補うので、ここに来ない）。"""
    persona = data.plan.get("persona")
    if not isinstance(persona, dict) or not persona.get("name") or not persona.get("job"):
        raise ValueError(
            f"{data.episode_id} の企画に例え話の人物（persona）が無い（koten script が先に選ぶ）"
        )
    return persona


def with_persona(text: str, data: EpisodeData, chapter: dict[str, Any] | None = None) -> str:
    """手本の {persona_name}・{persona_job} に、この回の人物の呼び名と仕事を、{answers_line}・
    {answer_no} に、答えの数と、章（chapter）が何番目の答えかの言い方を、{proposal_guide} に、
    提案の話し方を差し込む（記号 {{種類:鍵}} は、fill の差し込む形 {名前} と違うので残る）。"""
    persona = persona_of(data)
    return fill(
        text,
        persona_name=persona["name"],
        persona_job=persona["job"],
        answers_line=answers_line(data),
        answer_no=answer_no(chapter or {}, data),
        proposal_guide=PROPOSAL_GUIDES[proposal_kind((chapter or {}).get("target_id") or "", data)],
    )


def _resolved(text: str, resolver: Resolver) -> str:
    """記号を差し込んだ文。差し込めない記号は記号のまま残す（止めるのは流れの側）。"""

    def one(m: re.Match[str]) -> str:
        try:
            return resolver.value(m.group(1), m.group(2))
        except KeyError:  # UnresolvedPlaceholder も KeyError
            return m.group(0)

    return PLACEHOLDER.sub(one, text)


class SWriter:
    def __init__(self, llm: ChatLLM, prompts_dir: Path, cfg: ScriptConfig):
        self.llm = llm
        self.cfg = cfg
        self.system, self.user_tpl = load_prompt(prompts_dir, cfg.s_prompt)

    def write_chapter(
        self,
        chapter: dict[str, Any],
        data: EpisodeData,
        *,
        previous: list[dict[str, Any]],
        feedback: list[str],
        again: Again = FIRST_TIME,
    ) -> SChapterDraft:
        """1 章を書かせる。previous は書き終えた章（build の形）、feedback は前の問題、again は
        書き直しで見せるもの。出力が 3 回読めなければ、見出しの段落だけの章に問題 UNREADABLE を
        付けて返す（流れが書き直させる）。"""
        system = with_persona(self.system, data)  # 人物が無ければ ValueError（AI を呼ぶ前）
        user = self.user_prompt(chapter, data, previous=previous, feedback=feedback, again=again)
        slots = plan_slots(data.plan).get(chapter["chapter_id"], ())
        take = human_chapter(data.plan)["chapter_id"] == chapter["chapter_id"]
        schema = chapter_schema(S_CHAPTER_SCHEMA, slots)
        for _ in range(3):
            try:
                raw = parse_json_object(self.llm.complete(system, user, schema))
            except ValueError:
                continue
            if isinstance(raw.get("paragraphs"), list):
                return SChapterDraft(
                    self.build(chapter, raw, data.candidates, slots=slots, take_chapter=take),
                    episode_title=str(raw.get("episode_title") or "").strip(),
                    comment_prompt=str(raw.get("comment_prompt") or "").strip(),
                )
        return SChapterDraft(
            self.build(chapter, {}, data.candidates, slots=slots, take_chapter=take),
            issues=[UNREADABLE],
        )

    def user_prompt(
        self,
        chapter: dict[str, Any],
        data: EpisodeData,
        *,
        previous: list[dict[str, Any]],
        feedback: list[str],
        again: Again = FIRST_TIME,
    ) -> str:
        role = chapter["role"]
        aim, lo, hi = _seconds(chapter, self.cfg.length_tolerance, self.cfg.s_length_over)
        per_min = self.cfg.chars_per_min
        guide = _guide(chapter, data)
        slots = plan_slots(data.plan).get(chapter["chapter_id"], ())
        if slots:  # 猫を入れる回の、置ける所のある章だけ（ほかは今と同じ文）
            guide = f"{guide}\n\n{listener_guide(slots, role)}"
        resolver = resolver_for(data)
        return fill(
            self.user_tpl,
            worries="\n".join(f"- {w['worry_id']}：{w['text']}" for w in data.plan["worries"]),
            persona=persona_line(persona_of(data)),
            # 「この回の入り方：」の行に続けるので、layout_line の頭の「入り方：」は重ねない
            layout=layout_line(layout_of(data)).removeprefix("入り方："),
            outline=_outline(data.plan, chapter, previous),
            chapter_id=chapter["chapter_id"],
            role=role,
            role_name=S_ROLE_NAMES.get(role, role),
            guide=guide,
            notes=_notes(chapter, data),
            target_chars=int(aim * per_min / 60),
            min_chars=int(lo * per_min / 60),
            max_chars=int(hi * per_min / 60),
            target_sec=aim,
            fixed_chars=(fixed := _fixed_chars(chapter, data)),
            own_chars=max(int(aim * per_min / 60) - fixed, 100),
            allowed=_allowed(chapter, data),
            needs="\n".join(f"- {n.why}" for n in needs(chapter, data)) or "（なし）",
            previous=_previous(previous, resolver),
            feedback=_again_text(again, feedback, resolver),
        )

    def build(
        self,
        chapter: dict[str, Any],
        raw: dict[str, Any],
        candidates: dict[str, dict[str, Any]] | None = None,
        *,
        slots: tuple[str, ...] = (),
        take_chapter: bool = False,
    ) -> dict[str, Any]:
        """段落の並びを台本の章にする。段落がちょうど {{quote:候補}} なら物語の原文、{{saying:ID}}
        なら昔の人の言葉（どちらも quote の段で、引用の画面。一節の read_as は候補の仮名づかい、
        言葉は台帳の読みがある）、ほかは語り。画面は段落の記号のうち、最初の統計・研究・事実の
        記号の種類で決める（無ければ photo）。"""
        cid, role = chapter["chapter_id"], chapter["role"]
        title = _cut(str(raw.get("title") or "").strip(), TITLE_CUT)
        title = title or S_ROLE_TITLES.get(role, "章")
        segs: list[dict[str, Any]] = []
        if role != "opening":  # はじめの章には見出しの段落を置かない（今の A〜D と同じ）
            segs.append(
                {"kind": "transition", "text": title, "visual": {"type": "title_card", "ref": None}}
            )
        for p in raw.get("paragraphs") or []:
            text = p.strip() if isinstance(p, str) else ""
            if not text:
                continue
            m = PLACEHOLDER.fullmatch(text)
            if m and m.group(1) in ("quote", "saying"):
                ref = m.group(2).strip()
                said = m.group(1) == "saying"
                segs.append(
                    {
                        "kind": "quote",
                        "text": text,
                        "read_as": "original" if said else read_as((candidates or {}).get(ref, {})),
                        "visual": {"type": "quote_card", "ref": ref},
                    }
                )
                continue
            found = marks(text)
            card = next((c for kind, key in found if (c := _card(kind, key))), None)
            seg: dict[str, Any] = {
                "kind": "narration",
                "text": text,
                "visual": card or {"type": "photo", "ref": None},
            }
            facts = list(dict.fromkeys(_fact_id(key) for kind, key in found if kind == "fact"))
            findings = list(dict.fromkeys(key for kind, key in found if kind in FINDING_KINDS))
            if facts:
                seg["facts"] = facts
            if findings:
                seg["findings"] = findings
            segs.append(seg)
        if slots:  # 猫の段を差し込む。置く所が無い鍵・空の文は置かない
            lines = raw.get("listener")
            segs = place(
                segs,
                role,
                slots,
                lines if isinstance(lines, dict) else {},
                take_chapter=take_chapter,
            )
        # 猫でない段は chN-s…、猫の段は chN-l… と別々に数える
        counts = {"s": 0, "l": 0}
        segments = []
        for s in segs:
            tag = "l" if is_listener(s) else "s"
            counts[tag] += 1
            segments.append({"seg_id": f"{cid}-{tag}{counts[tag]}", **s})
        out: dict[str, Any] = {
            "chapter_id": cid,
            "role": role,
            "title": title,
            "target_sec": _seconds(chapter, 0, 0)[0],
            "segments": segments,
        }
        if chapter.get("candidate_ids"):
            out["sources"] = list(chapter["candidate_ids"])
        for name in ("facts", "findings"):
            used = list(dict.fromkeys(x for s in segments for x in s.get(name, [])))
            if used:
                out[name] = used
        return out

    def assemble(self, data: EpisodeData, drafts: list[SChapterDraft]) -> dict[str, Any]:
        """章を台本 JSON にする。題は opening の episode_title（無ければ悩みの文）、問いかけは
        ending の comment_prompt（無ければ S_FALLBACK_QUESTION）。人の一言の枠は企画の物語の章。"""
        plan = data.plan
        human = human_chapter(plan)
        title, comment = drafted_title(drafts), drafted_comment(drafts)
        return {
            "schema_version": S_SCHEMA_VERSION,
            "episode_id": data.episode_id,
            "format": "S",
            "title": title or plan["worries"][0]["text"],
            "theme": plan["theme"],
            "worries": [{"worry_id": w["worry_id"], "text": w["text"]} for w in plan["worries"]],
            "chapters": [d.chapter for d in drafts],
            "human_take": {"chapter_id": human["chapter_id"], "text": None, "audio_path": None},
            "comment_prompt": comment or S_FALLBACK_QUESTION,
            "featured_books": featured_books(data),
            "ad_break_candidates_sec": None,
            "review_required": bool(plan.get("review_required")),
            "verification": None,
            "timings": None,
        }


def drafted_title(drafts: list[SChapterDraft]) -> str:
    """書き手が書いた動画のタイトル案（はじめの章の episode_title。無ければ空）。"""
    return next((d.episode_title for d in drafts if d.chapter["role"] == "opening"), "")


def drafted_comment(drafts: list[SChapterDraft]) -> str:
    """書き手が書いたコメントへの問いかけ（おわりの章の comment_prompt。無ければ空）。"""
    return next((d.comment_prompt for d in drafts if d.chapter["role"] == "ending"), "")


def _guide(chapter: dict[str, Any], data: EpisodeData) -> str:
    """章の書き方（手本の呼び名と仕事は、この回の人物のものを差し込む）。はじめの章と数字の 2 つの
    章は、企画の入り方と順（layout）で選ぶ（layout_guide）。物語の章は、使える
    あらすじ・人物の状況の記号があるかで組む（無い所は、原文の前の場面を前後の文脈で短く言う。
    どちらも無ければ段3-4 より前と同じ文）。"""
    role = chapter["role"]
    if role != "story":
        guide = recap_guide(data) if role == "recap" else layout_guide(role, layout_of(data))
        if role in COPING_ROLES and saying_of(chapter, data):
            guide = _SAYING_COPING + guide
        return with_persona(guide, data, chapter)
    kinds = {kind for kind, _ in story_marks(chapter, data)}
    if not kinds:
        return with_persona(STORY_GUIDE_WITHOUT_ROWS, data)
    middle = (_STORY_SYNOPSIS if "synopsis" in kinds else "") + (
        _STORY_SCENE if "scene" in kinds else _STORY_CONTEXT
    )
    return with_persona(_STORY_HEAD + middle + _STORY_TAIL, data)


def _outline(plan: dict[str, Any], chapter: dict[str, Any], previous: list[dict[str, Any]]) -> str:
    """回の章の並び（役と、書き終えた章の見出し）。"""
    titles = {c.get("chapter_id"): c.get("title") for c in previous}
    lines = []
    for c in plan["chapters"]:
        cid, role = c["chapter_id"], c["role"]
        line = f"- {cid} {S_ROLE_NAMES.get(role, role)}（{role}）"
        if cid == chapter["chapter_id"]:
            line += " ← この章"
        elif titles.get(cid):
            line += f"：見出し「{titles[cid]}」"
        lines.append(line)
    return "\n".join(lines)


def _allowed(chapter: dict[str, Any], data: EpisodeData) -> str:
    """使える記号と、差し込まれる文の一覧。"""
    lines = []
    for name, text in allowed_marks(chapter, data).items():
        m = PLACEHOLDER.fullmatch(name)
        kind = m.group(1) if m else ""
        if not text:
            value = "（今は差し込めない。使わない）"
        elif text.endswith("。"):
            value = f"{text}　※「。」で終わる。あとに「。」を付けない"
        else:
            value = text
        lines.append(f"- {name}（{MARK_NAMES.get(kind, kind)}）＝{value}")
    return "\n".join(lines) or "（なし。記号を使わずに書く）"


def _notes(chapter: dict[str, Any], data: EpisodeData) -> str:
    """章ごとの材料（はじめの章の答えの数と問い・数字の章で数まで読む統計・研究の話し方・対処法の
    章の番号と昔の人・物語の作品と文脈・おわりの章の提案）。"""
    role = chapter["role"]
    if role == "opening":
        lines = _saying_notes(chapter, data) + _opening_notes(data)
    elif role in STATS_ROLES:
        lines = _stats_notes(chapter, data)
    elif role == "study":
        lines = _finding_notes(chapter, data)
    elif role in COPING_ROLES:
        lines = _coping_notes(chapter, data)
    elif role == "recap":
        lines = _recap_notes(data)
    elif role == "story":
        lines = _story_notes(chapter, data)
    elif role == "ending":
        lines = _ending_notes(data)
    else:
        lines = []
    return "\n".join(lines) or "（なし）"


def _saying_notes(chapter: dict[str, Any], data: EpisodeData) -> list[str]:
    """名言から始める章の材料：言葉の意味と、続きの例（台帳の note の「例：」）。"""
    sid = saying_of(chapter, data)
    if sid is None:
        return []
    row = data.sayings[sid]
    lines = [f"- 章のはじめの言葉：「{row.inline}」。言葉の意味：{row.meaning_ja}。"]
    if row.example:
        lines.append(
            f"- 言葉のあとの続きの例：「{row.example}」。考え方の参考にし、文はそのまま写さない。"
        )
    if row.quoted:
        lines.append(
            "- この言葉は、権利の残る最近の人の言葉を、短く引用するもの。誰の言葉かの記号と同じ"
            "段落で、この言葉から自分が考えたことと、どこまでは言えないかを、言葉より長く話す。言った"
            "人を「昔の人」と言わない。名前を、記号のほかで書かない。"
        )
    return lines


def _opening_notes(data: EpisodeData) -> list[str]:
    """はじめの章の材料：答えの数と、回の問い。答えが二つ以上の回は、悩み全体にかかる問いかけを自分の
    言葉で立てる。答えが一つの回は、その的の問いを自分の言葉で言う（問いの記号が使えない入り方）。"""
    n = len(answer_chapter_ids(data))
    asks = layout_of(data)["opening"] == "question"  # はじめの章で、問いの記号を読む回
    lines = []
    if 2 <= n < len(COUNT_WORDS):
        lines.append(
            f"- この回の答えは{COUNT_WORDS[n]}つある。章の終わりで「{answers_line(data)}」の"
            "ように、この数を言う。"
        )
        if asks:
            lines.append(
                "- はじめの問いは、答えの一つにかかる問いである。答えの数を言う前に、この問いから"
                "始めてほかのことも考えると、短く言う（手本：「この問いから始めて、もう少し先まで考え"
                "てみたい。」）。"
            )
        else:
            lines.append(
                "- 答えの数の前に言う問いかけは、この回の悩み全体にかかる、一つの問いにする（答えの"
                "一つだけに当てはまる問いにしない。答えは言わない）。あとの、答えをまとめる章でも、同じ"
                "言葉で言う。"
            )
    else:
        lines.append(f"- 答えの数は言わず、章の終わりは「{answers_line(data)}」のように言う。")
    main = (data.plan.get("thesis") or {}).get("target_id")
    if main and n < 2 and not asks:
        resolver = resolver_for(data)
        parts = [_resolved(mark(k, main), resolver) for k in ("question", "question2")]
        text = "。".join(p for p in parts if p and "{{" not in p)
        if text:
            lines.append(
                f"- この回の問い：{text}。この章では記号を置けないので、自分の言葉で短く言う（問い"
                "の文と同じ言葉を十二字以上続けない。答えは言わない）。"
            )
    return lines


def _stats_notes(chapter: dict[str, Any], data: EpisodeData) -> list[str]:
    """数字の 2 つの章の材料：数まで読む統計（lead_stat）と、語りで数を読まない統計。"""
    lead = lead_stat(chapter, data)
    if lead is None:
        return []
    resolver = resolver_for(data)

    def name(key: str) -> str:
        return f"{_resolved(mark('stat_name', key), resolver)}（{mark('stat_name', key)}）"

    past = chapter["role"] == "stats_past"
    what = "名前・二つの年・二つの数" if past else "名前・年・数"
    lines = [f"- 数まで読む統計：{name(lead)}。{what}を記号で読む。"]
    rest = [k for k in chapter.get("stat_ids") or [] if k != lead]
    if rest:
        use = (
            "話の流れに要るものだけ、名前と動きを言う（数は読まない）"
            if past
            else "話の流れに要るときだけ、一つまで数を読む"
        )
        lines.append(
            f"- ほかの統計：{'、'.join(name(k) for k in rest)}。{use}。語りで読まない統計の数・年・"
            "出典は、プログラムが画面と説明欄に出す。読まない統計の画面は、数を読んだ段落のすぐあとの"
            "考えの段落に出る。その段落で、前に読んだ数を「これだけの人が」のように指さない（画面の、"
            "別の数のことに聞こえる）。"
        )
    return lines


def _finding_notes(chapter: dict[str, Any], data: EpisodeData) -> list[str]:
    """章の研究ごとの話し方（三つの短い文か、一つの文か。s_marks.how_ready）。"""
    lines = []
    for fid in chapter.get("finding_ids") or []:
        say = mark("finding_say", fid)
        if how_ready(fid, data):
            form = f"{mark('finding_how', fid)}{mark('finding_by', fid)}ものだ。{say}"
            lines.append(f"- {say} の研究は、三つの短い文で話す：「{form}」")
        else:
            form = f"{mark('finding_src', fid)}の研究によると、{say}"
            lines.append(f"- {say} の研究は、一つの文で話す：「{form}」")
    return lines


def _coping_notes(chapter: dict[str, Any], data: EpisodeData) -> list[str]:
    basis = chapter.get("basis") or {}
    why, tested = basis.get("why"), basis.get("tested")
    lines = _saying_notes(chapter, data)
    order, no = answer_chapter_ids(data), answer_no(chapter, data)
    if no != "私の答え":
        last = "「最後の答え」と言ってもよい。" if chapter["chapter_id"] == order[-1] else ""
        lines.append(
            f"- この章は、この回の{COUNT_WORDS[len(order)]}つの答えの{no.removesuffix('の答え')}で"
            f"ある。答えの記号の前に「{no}」という言葉を入れる。{last}"
        )
    elif len(order) == 1:
        lines.append(
            "- この回の答えは一つ。何番目かも、答えの数も言わない（「私の答えはこうだ。」のように"
            "言う）。"
        )
    lines += _finding_notes(chapter, data)
    if why:
        lines.append(
            f"- {{{{finding_say:{why}}}}} は、なぜそうなるのかを示す研究である。答えの前か、答えの"
            "あとの考えの近くで読む。"
        )
    if tested:
        lines.append(
            f"- {{{{finding_say:{tested}}}}} は、提案に近いことを試した研究である。提案より前に"
            "読む。研究が試したことと提案は同じではないので、提案そのものを研究が確かめたようには"
            "言わない。"
        )
    else:
        lines.append(
            "- この章で読む、提案を試した研究は無い。提案は語り手の考えとして言う（「試した研究は"
            "無い」とわざわざ言わなくてよい）。"
        )
    if not (why or tested):
        lines.append("- この章に研究は無い。研究の話をしない。")
    sid = chapter.get("senjin_id")
    if sid and sid in data.senjin:
        lines.append(
            f"- 昔の人の話（{{{{senjin_name:{sid}}}}}）を入れる。前置きしてから、名前と"
            "「どんな人か」を出す。したことの記号は文の頭に置く。"
        )
    elif saying_of(chapter, data):
        lines.append(
            "- この章で話に出す人は、章のはじめの言葉を言った人だけ。昔の人の話を足さない。"
        )
    else:
        lines.append("- この章に昔の人の話は無い。昔の人を自分で出さない。")
    if len(order) > 1:
        lines.append(
            "- この回の答えの一覧（この章の答えのほかは、ほかの章で話す。この章の見出し・考え・"
            "たとえ・場面に、ほかの答えの中心の言葉を使わない。答えどうしが似て聞こえるため）："
        )
        lines.extend(f"  ・{a}" for a in episode_answers(data))
    return lines


def _recap_notes(data: EpisodeData) -> list[str]:
    """答えをまとめる章で読む、回の問いの鍵（企画の thesis.target_id。s_marks.needs と同じ）。問いを
    自分の言葉で言う回（own_question）は、鍵の代わりに、どの問いかけかを言う。"""
    if own_question(data):
        return [
            "- この回の問いは、はじめの章の終わりで、答えの数を言う前に立てた問いかけ（前の章までの"
            "語りの、はじめの章にある）。問いの記号は無い。"
        ]
    main = (data.plan.get("thesis") or {}).get("target_id")
    if not main:
        return []
    first = []
    if len(answer_chapter_ids(data)) > 1:  # 入り方が「回の問いから」で、答えが二つ以上の回
        first.append(
            "- はじめの章で読んだ問いは、答えの一つにかかる問いである。「この回の問い」と言わず、"
            "「はじめの問いは、「…」だった。そこから考えて、」のように言ってから、答えの数を言う。"
        )
    return [
        f"- 回の鍵は {main}。この回の問いは {{{{question:{main}}}}}（続きは "
        f"{{{{question2:{main}}}}}）。まとめでは、この問いを続きまで読む。対処法の章で読んだほかの"
        "問いは読まない（使える問いの記号はこれだけ）。",
        *first,
    ]


def _story_notes(chapter: dict[str, Any], data: EpisodeData) -> list[str]:
    kind = chapter.get("kind") or "物語"
    lines = []
    for cid in chapter.get("candidate_ids") or []:
        c = data.candidates.get(cid)
        if c is None:
            continue
        lines.append(f"- 物語の候補：{cid}（原文は {{{{quote:{cid}}}}} だけの段落に置く）")
        lines.append(
            f"  作品の種類：{kind}（ことわりは「もちろん、{{{{title:{cid}}}}}は{kind}で、"
            "何かを確かめたものではない。」のように言う）"
        )
        if chapter.get("shows"):
            lines.append(f"  この一節を選んだわけ（一節が見せること）：{chapter['shows']}")
        lines.append(
            "  原文の前後の文脈（言い直しに使ってよいのは、原文とここに書いてあることだけ）："
            f"{c.get('context_text') or ''}"
        )
    rows = story_marks(chapter, data)
    for kind, rid in rows:
        text = data.story[rid].text_ja
        lines.append(
            f"- {MARK_NAMES[kind]}（{{{{{kind}:{rid}}}}}。{len(text)}字。語りの字数に入る）：{text}"
        )
    if rows:
        which = "この 2 つは" if len(rows) > 1 else "この記号は"
        lines.append(f"- {which}記号だけで 1 文にし、中身を自分の言葉で言い直さない")
    if not chapter.get("fact_ids"):
        lines.append(
            "- 背景の事実の記号は無い。作品の年や書いた人の経歴を書かない（名前は {{title:…}}・"
            "{{author:…}} の記号で言う）。"
        )
    answers = episode_answers(data)
    if answers:
        lines.append(
            "- この回の答え（記号は置けない。最後の私の考えの一言は、このどれか一つにつなげる。"
            "答えの文と同じ言葉を十二字以上続けない）："
        )
        lines.extend(f"  ・{a}" for a in answers)
    return lines


def _ending_notes(data: EpisodeData) -> list[str]:
    proposals = episode_proposals(data)
    if not proposals:
        return []
    return [
        "- この回の提案（記号は置けない。例え話の人物の次の日の行いとして描く。提案の文と同じ言葉を"
        "十二字以上続けず、提案に無い行いを足さない）：",
        *(f"  ・{p}" for p in proposals),
    ]


def _as_written(draft: SChapterDraft) -> str:
    """章を、書き手が書いた形（見出し・段落・題・問いかけ。記号のまま）の行に戻す。猫の言葉は、置か
    れた所に出す（返事が猫のあとに来ているかが分かるように）。語りの無い章（答えを読めなかった）は
    空。"""
    segs = [s for s in draft.chapter["segments"] if s["kind"] != "transition"]
    if all(is_listener(s) for s in segs):
        return ""
    lines = [f"見出し：{draft.chapter['title']}"]
    lines += [
        f"猫の言葉（{s['slot']}）：{s['text']}" if is_listener(s) else s["text"] for s in segs
    ]
    if draft.episode_title:
        lines.append(f"動画のタイトル案：{draft.episode_title}")
    if draft.comment_prompt:
        lines.append(f"コメントへの問いかけ：{draft.comment_prompt}")
    return "\n".join(lines)


def _again_text(again: Again, feedback: Sequence[str], resolver: Resolver) -> str:
    """書き直しで渡す文：いまの語り・直してほしい所・あとの章の語り・前回の語りの問題（あるもの
    だけを、この順で）。はじめて書く章は空。"""
    parts = []
    if again.now is not None and (now := _as_written(again.now)):
        parts.append(
            "この章の、いまの語り（記号のまま。1 行が 1 段落。直す所のほかは、いまの文をそのまま"
            f"残してよい）：\n{now}"
        )
    if again.orders:
        parts.append("直してほしい所（必ず直す）：\n" + "\n".join(f"- {x}" for x in again.orders))
    if again.later:
        parts.append(
            "この章のあとの章の語り（もう決まっていて、変えない。この章で先に言ってしまわない。"
            "食い違うことを書かない。あとの章が「」で引いている、この章の言葉は、同じ言葉のまま残す。"
            f"同じ言い方で文を終えない）：\n{_previous(list(again.later), resolver)}"
        )
    if feedback:
        parts.append("前回の語りの問題（必ず直す）：\n" + "\n".join(f"- {x}" for x in feedback))
    return "\n" + "\n\n".join(parts) if parts else ""


def tail_cut(text: str, limit: int = PREVIOUS_MAX) -> str:
    """limit 字を超える文は、終わりの limit 字（頭に「…」）を残す。書き手と判定役が同じ前の章を
    読むように、どちらもこれで切る。"""
    return text if len(text) <= limit else "…" + text[-(limit - 1) :]


def _previous(previous: list[dict[str, Any]], resolver: Resolver) -> str:
    """前の章までの語り（記号を差し込んだ文）。章のあいだの空行も数えて PREVIOUS_MAX 字まで、古い
    章から切る。1 つの章だけで長すぎるときは、その章の終わりを残す。判定役にも同じ文を渡す。"""
    blocks = []
    for ch in previous:
        body = "\n".join(
            (CAT_PREFIX if is_listener(s) else "") + _resolved(s.get("text") or "", resolver)
            for s in ch.get("segments") or []
            if s.get("kind") != "transition"
        )
        head = f"■ {ch.get('chapter_id')}（{ch.get('role')}）「{ch.get('title') or ''}」"
        blocks.append(f"{head}\n{body}")
    kept: list[str] = []
    used = 0
    for block in reversed(blocks):
        need = len(block) + (len(GAP) if kept else 0)
        if used + need > PREVIOUS_MAX:
            if not kept:
                kept.append(tail_cut(block))
            break
        kept.append(block)
        used += need
    return GAP.join(reversed(kept)) or NO_PREVIOUS
