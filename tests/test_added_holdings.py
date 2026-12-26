"""JM-31（docs/jquants_added.md）: 大量保有の届出の「保有目的」「重要提案行為等」の欄を EDINET から取る道具と、言葉の決まり。作った文だけ。"""

import importlib.util
import io
import json
import os
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from cfdbot import edinet as ED
from cfdbot.added import holdings as H
from cfdbot.wide import w6 as W

TODAY = pd.Timestamp("2026-12-26")

# --------------------------------------------------------------------------- 言葉の決まり（2.4 の JM-31）
NOTHING = ["", "-", "－", "―", "ー", "該当なし", "該当事項なし", "該当事項はありません。", "該当事項はございません", "特になし", "特に無し", "なし",
           "─", "━━━", "‒", "無", "無し", "ありません", "該当しません。", "特に該当事項はありません。", "該当する事項はありません。",
           "重要提案行為等を行う予定はありません。", "現時点において重要提案行為等を行う予定はございません。",
           "現在のところ、重要提案行為等を行う予定はない。", "予定なし", "予定はありません", "該当ありません", "該当 なし",
           "該当事項は特にありません", "記載事項なし", "N/A"]
# 2026-12-25 に、EDINET から取った文の「言い方の表」を 1 回だけ見て足した分（docs/jquants_added.md 11 章）。はじめの 2 つが表にあった言い方で、ほかは、同じ意味の、ありそうな言い方
NOTHING_ADDED = ["当該事項はありません", "当該事項なし", "当該事項はございません。", "当該行為はありません", "該当せず", "該当しておりません。", "該当していない", "該当いたしません",
                 "該当するものはありません", "該当する行為はありません", "該当項目なし", "特記すべき事項はありません。", "記載すべき事項なし", "該当事項は有りません", "該当事項はありませんでした。",
                 "該当なしです", "該当なしである", "現時点では該当事項はありません", "現時点において、該当事項はございません。", "現在のところ、該当するものはありません。", "今のところありません",
                 "特段の事項はありません", "とくになし", "該当ナシ", "(1)該当事項なし (2)該当なし", "①該当なし", "「該当事項なし」", "『該当なし』", "該当なし…", "×", "n/a", "N.A.", "None",
                 "純投資", "純投資目的", "純投資のため、該当事項はありません。", "該当なし（純投資）", "純投資であり、該当事項なし", "純投資を目的としているため、該当事項はありません", "該当事項はなく、純投資である。",
                 "純投資ではないが、該当事項はない", "純投資ではありませんが、該当事項はありません。", "純投資目的ではないため、該当なし", "重要提案なし", "重要な提案行為等はありません。", "提案行為なし", "株主提案はありません", "行いません", "行わない。", "行っておりません。", "当該行為を行う意思はありません。",
                 "現時点で決定した事項はありません", "本報告書提出日現在、該当事項はありません。", "重要提案行為等を行うことを目的とするものではなく、純投資である。",
                 # わけを書いてから「該当事項はありません」で終わる文
                 "純投資目的で保有しているため、該当事項はありません", "保有目的が純投資のため、該当なし", "政策投資のため、該当事項はありません", "上記のとおり、該当事項はありません", "現段階では該当事項はありません",
                 "投資一任契約に基づき運用を行うため、該当事項はございません。", "取引関係の維持・強化を目的として保有しており、当該事項はありません", "議決権を有しないため、該当する行為は一切ありません",
                 "純投資目的で保有しているため、株主提案は行いません", "株主提案を行うことは考えておりません", "該当致しません", "純投資を目的とするものではないが、該当事項はない",
                 "重要提案行為等（金融商品取引法第27条の26第1項に規定する重要提案行為等をいいます。）を行う予定はございません。", "重要提案行為等を行う可能性無", "重要提案行為等：無",
                 "純投資であるが、株主提案は行わない", "取引関係の維持のため、該当なしです", "取引関係の維持のため、該当するものは特にありません", "取引関係の維持のため、当該項目もなし", "取引関係の維持のため、該当事項はありませんでした",
                 "取引関係の維持のため、該当する事項がありません", "取引関係の維持のため、該当なしである", "取引関係の維持のため、該当する内容はありません", "株主提案を行う考えがない", "該当事項は無く、純投資である",
                 "株主提案の予定及び見込みなし", "株主提案を行う予定無", "予定無", "株主提案を行うものでない", "重要提案行為等（無）", "上記(2)保有目的に記載のとおり、該当事項はありません",
                 "該当事項はありません。以上", "政策投資", "政策投資として保有しており、株主提案は行いません", "上記のとおり、株主提案は行いません", "株主提案を行うためのものではない", "純投資であり株主提案は行わない"]
WRITTEN = ["発行者の経営陣に対し、取締役の選任を提案する。", "株主提案を行う予定です。", "投資先の状況に応じて、重要提案行為等を行うことがある。",
           "状況に応じ重要提案行為等を行う可能性があります。", "経営への助言、重要提案行為を行うこと", "剰余金の配当に関する株主提案権の行使",
           "該当事項はありません。ただし、株主提案を行う。"]
WRITTEN_ADDED = ["上記(2)保有目的に記載のとおり", "詳細については、上記「(2)保有目的」に記載のとおりである", "同上", "重要提案行為等", "重要な提案", "株主提案", "提案", "当該提案を行う", "該当あり",
                 "重要提案行為等を行う可能性有", "臨時株主総会招集、株主提案を共同で行っています", "重要な提案行為等を行うことがある", "未定", "内容は決定しておりません", "当該行為を行う。",
                 "取締役の選任を提案したが、回答はありません。", "純投資ではなく、重要提案行為等を行うことを目的とする", "純投資ではなく、株主提案を行うことを目的とする", "純投資では無く、株主提案を行うことを目的とする",
                 "純投資及び経営への助言", "純投資ではないため、株主提案を行う", "株主提案を行うことを目的とするものであり、純投資ではない", "純投資目的ではないため、株主提案を行う", "純投資ではありませんので、株主提案を行う", "純投資ではございませんので、株主提案を行う", "重要提案行為等（軽微なものを除く）を行う",
                 "純投資を目的とするものではないため、株主提案を行う", "純投資が目的ではないため、株主提案を行う", "純投資を目的としていないため、株主提案を行う", "純投資に該当しないため、株主提案を行う",
                 "具体的な計画がないため、株主提案を行う", "具体的な内容は考えていないが、株主提案を行なう", "株主提案を行うことを目的とするものであり、純投資を目的とするものではない",
                 "取締役の選任を議案としており、該当事項はありません", "増配を要求しており、該当事項はありません", "経営体制の見直しを求めており、該当事項はありません", "役員の派遣のため、該当事項はありません", "資料の開示を要請しており、該当事項はありません",
                 "経営陣との面談のほかは、該当事項はありません", "経営陣との面談以外は、該当事項はありません", "経営陣との面談を除き、該当事項はありません", "経営陣との面談、その他該当事項はありません", "株主提案を行っており、該当事項はありません",
                 "株主提案を行う考えであるが、現時点で具体的な計画はない", "株主提案を行うが、具体的な内容は今のところない", "株主提案をしているが、該当事項なし", "株主提案をするが、具体的な内容はない", "株主提案を行なうが、具体的な内容はない",
                 "具体的な計画がないため、当該行為を行う", "具体的な計画がないため、当該行為を行なう", "具体的な計画がないため、株主提案", "現時点で該当事項はありませんが、対話の結果により議案を提出する",
                 "純投資に加えて経営陣に対する増配の提案も行うが回答がない", "臨時株主総会の招集を請求したが、該当事項はありません",
                 "上記(2)保有目的に記載のとおりであり、現時点で具体的な計画はありません", "上記「保有目的」に記載のとおりですが、現時点で決定した事項はありません", "上記(2)に記載した内容に加え、該当する事項はありません", "上記(2)保有目的の記載とは別途、該当する事項はありません",
                 "株主提案を行うこと（現時点で具体的な計画はない）", "（提出者）株主提案を行う（共同保有者）該当なし", "①株主提案を行う②該当なし", "（株主提案を行う）具体的な内容は今のところない", "株主提案を行う※現時点で具体的な計画はない", "株主提案を行う考えであり純投資ではない", "上記のとおり", "当社の計画",
                 "株主提案を行うことを目的としており純投資ではない", "株主提案を行うもので具体的な内容は今のところない",
                 "株主提案を行うものの、具体的な内容は今のところない", "株主提案を行うものの具体的な内容は今のところない", "株主提案を行うため、現時点で決定した事項はありません", "株主提案を行うため具体的な内容は今のところない",
                 "株主提案を行うことを目的とするものであり純投資ではない", "株主提案を行うので具体的な内容は今のところない", "株主提案を行うが具体的な内容は今のところない", "株主提案をするが具体的な内容は今のところない",
                 "株主提案を行うこと、具体的な内容は今のところない", "株主提案を行うこと，具体的な内容は今のところない", "株主提案ですが具体的な内容は今のところない", "株主提案でしたが具体的な内容は今のところない"]
PURPOSE = ["純投資及び状況に応じて重要提案行為等を行うこと",
           "投資一任契約に基づく純投資。状況に応じて重要提案行為等を行うことがある。経営権の取得を目的とするものではありません。",
           "助言ないし重要提案行為等を行うことがある", "重要提案行為等を行ないます", "中長期的な投資。必要に応じて、重要提案行為等を行う可能性がある。",
           "純投資及び重要提案行為等", "純投資 および 状 況 に応じ\n重要提案行為等 を 行うこと"]
PURPOSE_ADDED = ["純投資ではなく、重要提案行為等を行うことを目的とする", "支配権の取得を目的とせずに行う純投資。状況に応じて重要提案行為等を行う。", "重要提案行為等を行うだけでなく、役員の派遣も行う",
                 "重要提案行為等を行うだけではなく役員の派遣も行う", "重要提案行為等を行うことがあるが、経営の支配を目的とするものではなく、純投資である", "重要提案行為等に限定せず助言を行う",
                 "価値を保全する為に、保有目的を「重要提案行為を行う」に変更する場合がある", "重要提案行為等を行うこととなったときは遅滞なく変更報告書を提出する",
                 # 「提案するかもしれない」のほうの意味の「なく」「せず」
                 "重要提案行為等を行う可能性を排除せず、対話を行う", "重要提案行為等を行う可能性を否定せず、企業価値の向上を求めていく", "重要提案行為等を行うことを除外せず、幅広く検討する",
                 "重要提案行為等を行う可能性を否定するものではなく、必要に応じて行う", "重要提案行為等を行う可能性を排除するものではなく、状況に応じて行う", "重要提案行為等を行う可能性を排除することなく、対話を行う",
                 "重要提案行為等に限定することなく幅広い提案を行う", "重要提案行為等に限定するものではなく、幅広い提案を行う", "重要提案行為等に限ることなく幅広い提案を行う", "重要提案行為等にとどまることなく役員の派遣も行う",
                 "重要提案行為等をためらうことなく行う", "重要提案行為等を躊躇することなく行う", "重要提案行為等を躊躇せず行う", "重要提案行為等をまもなく行う",
                 "重要提案行為等を行うことを妨げるものではなく、必要に応じて行う", "重要提案行為等に限られるものではなく、幅広い提案を行う", "重要提案行為等に限定されることなく幅広い提案を行う",
                 "重要提案行為等に留まるものでなく、役員の派遣も行う", "重要提案行為等を行う可能性を否定するものでもなく、必要に応じて行う", "重要提案行為等を行う可能性を除外することは無く、除外するもので無く、対話を行う",
                 "重要提案行為等を行うばかりでなく、役員の派遣も行う", "重要提案行為等を行うばかりではなく、役員の派遣も行う",
                 # かっこの中の「を除く」などは、提案の打ち消しではない（かっこの中の「。」で文が切れても・かっこの中に、またかっこがあっても）
                 "純投資及び重要提案行為等（軽微なものを除く）を行うことがある", "重要提案行為等（法令に定める軽微なものを除く。）を行うことがある",
                 "重要提案行為等（発行者の自己株式を除く全ての株式の取得（公開買付けを含む）で、他の株主を除く）を行うことを予定しております",
                 "純投資（重要提案行為等を行うことがある）であり支配権の取得を目的とするものではなく、対話を行う", "純投資（重要提案行為等を行うことがある）であり対話（支配権の取得を目的とするものではなく）を行う",
                 "重要提案行為等を行うことがある，支配権の取得を目的とするものではなく対話を行う", "純投資（重要提案行為等）であり支配権の取得を目的とするものではなく、対話を行う",
                 "重要提案行為等を行う可能性を排除する趣旨ではなく、必要に応じて行う", "重要提案行為等を行う可能性を否定するわけではなく、必要に応じて行う", "重要提案行為等を行う可能性を排除しているものではなく、必要に応じて行う",
                 "重要提案行為等のみを目的とするものではなく、純投資も目的とする", "重要提案行為等だけを目的とするものではなく、純投資も目的とする", "重要提案行為等を主たる目的とするものではなく、純投資である", "重要提案行為等を行うことを制限するものではなく、必要に応じて行う",
                 "重要提案行為等を直ちに行うものではなく、状況に応じて行う", "重要提案行為等を行うことを決定したものではなく、状況に応じて判断する", "重要提案行為等を事前に通知することなく行うことがある",
                 # 読点が無くても、「なく」「せず」が、提案ではなく、ほかの言葉に付いている
                 "重要提案行為等として資本コストを意識せず積み上げられた現預金の株主への還元を求める", "重要提案行為等として株主の意見を聞くことなく導入された買収防衛策の廃止を求める", "重要提案行為等として自己株式を除く発行済株式総数の5%を上限とする自己株式の取得を求める",
                 "重要提案行為等を行うことがあるが支配権の取得を目的とするものではなく、純投資である", "重要提案行為等を行うが支配権の取得を目的とするものではなく、純投資である", "重要提案行為等を行うことを予定しておりますが支配権の取得を目的とするものではなく、対話を行う",
                 "重要提案行為等を行うこととし支配権の取得を目的とするものではなく、対話を行う", "重要提案行為等は支配権の取得を目的とするものではなく、株主価値の向上を目的とする", "重要提案行為等の目的は支配権の取得ではなく、株主価値の向上である",
                 "重要提案行為等を行う意思がなくなった場合は、速やかに変更報告書を提出する", "重要提案行為等を行う予定が無くなったときは、速やかに変更報告書を提出する", "重要提案行為等を除くものではなく、必要に応じて行う",
                 "重要提案行為等（無議決権株式の取得を含む）を行うことがある", "重要提案行為等の予定：有　担保契約等：無", "重要提案行為等を行う可能性有、支配権取得の意図無", "重要提案行為等を行うことがあるが支配権取得の意図無",
                 # 「重要提案行為等」が 2 回あって、片方だけが打ち消し
                 "純投資及び経営陣への助言（重要提案行為等を除く）並びに状況に応じて重要提案行為等を行うこと", "重要提案行為等（軽微な重要提案行為等を除く。）を行うことがある", "提出者Ａは重要提案行為等を行うことがあり、提出者Ｂは重要提案行為等を行うことなく純投資として保有する",
                 # すぐ前に「直ちに」「必ずしも」など（後で行うかもしれない・それだけではない）
                 "直ちに重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "ただちに重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "必ずしも重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "単に重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "専ら重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "もっぱら重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "主として重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "主に重要提案行為等を行うことを目的とするものではなく、状況に応じて行う", "積極的に重要提案行為等を行うことを目的とするものではなく、状況に応じて行う",
                 "共同保有者とみなされる者とともに、重要提案行為等を行うことがある", "共同保有者とみなし、重要提案行為等を行うことがある", "共同保有者と見なし、重要提案行為等を行うことがある", "みなし共同保有者とともに、重要提案行為等を行うことがある", "見なし共同保有者とともに、重要提案行為等を行うことがある", "重要提案行為等をおこないます", "重要提案行為等の有無", "純投資（状況に応じて重要提案行為等を行うことがある。）であり、支配権の取得は目的としていない",
                 "重要提案行為等（軽微なものを除く。）を行うことがあり、支配権の取得を目的とせず保有する", "重要提案行為等（役員の派遣等。）を行うことを目的とし、支配権の取得は目的としていない",
                 "重要提案行為等（法に定めるものをいう。）を行う可能性を排除しておりません", "重要提案行為等（法に定めるものをいう。）を行う可能性がないとはいえない", "重要提案行為等（法に定めるものをいう。）を行う可能性がないわけではない"]
NOT_PURPOSE = ["純投資", "政策投資", "重要提案行為等を行う予定はなく、純投資を目的とする。", "純投資（重要提案行為等を行うことは予定していません）",
               "重要提案行為等を行わず、純投資とする", "重要提案行為等を行うことを目的としておらず、純投資です。",
               "純投資であり、重要提案行為等を行わない。", "重要提案行為等を行うことは目的としない。",
               "純投資。なお、重要提案行為等を行う予定はございません。", "重要提案行為等に該当しない純投資", "重要提案行為等は行いません",
               "今は重要提案行為等の予定が無いが、行う可能性はある"]
NOT_PURPOSE_ADDED = ["重要提案行為等を行うことを目的とするものではなく、純投資である", "重要提案行為等を行うことなく、純投資として保有する", "純投資（重要提案行為等を除く。）", "重要提案行為等を除き、助言を行う",
                     "重要提案行為等を行う意図はなく、純投資", "重要提案行為等を行う意図もなく、純投資", "重要提案行為等を行うものでなく、純投資", "重要提案行為等を行うもので無く、純投資", "重要提案行為等を行うこと無く、純投資として保有する", "重要提案行為等を目的とするものでは無く、純投資", "重要提案行為等を伴わず、対話を行う", "経営への助言（重要提案行為等は含まず）", "重要提案行為等を予定せず、純投資",
                     "重要提案行為等（役員の選任、配当の増額など）を行うことなく、純投資として保有する", "重要提案行為等（法第27条の26第1項に定めるもの（政令の定めを含む））を行うことを目的とするものではなく、純投資である",
                     "純投資（重要提案行為等を行うことなく保有する）", "経営への関与（重要提案行為等）を目的とするものではなく、純投資である", "「重要提案行為等」を行うものではなく、純投資である", "『重要提案行為等』を行うものではなく、純投資である", "重要提案行為（法に定めるものをいう。）を行う予定はない",
                     "重要提案行為等（法に定めるものをいう。）を行うことを目的とするものではありません", "重要提案行為等（法に定めるものをいう。）を行う予定がありません", "重要提案行為等（法に定めるものをいう。）を行う意図もありません", "重要提案行為等（法に定めるものをいう。）を行うものでもない",
                     "「重要提案行為等」（法に定めるものをいう。）を行うことを目的とするものではなく、純投資である", "「重要提案行為等」（法に定めるものをいう）を行うことを目的とするものではなく、純投資である", "「重要提案行為等（法に定めるものをいう。）」を行う予定はない", "「重要提案行為等（法に定めるものをいう）」を行うものではなく、純投資である", "現時点において重要提案行為等を行う見込みなし",
                     "専ら純投資を目的としており、重要提案行為等を行うことを目的とするものではなく、長く保有する", "重要提案行為等（無）", "重要提案行為等の予定：無", "重要提案行為等を行うことなく、重要提案行為等を目的とするものでもなく、純投資として保有する",
                     "重要提案行為等（法に定めるものをいう。）を行うことは考えておりません", "重要提案行為等（法に定めるものをいう。）は行いません", "重要提案行為等（法に定めるものをいう。）を行うことなく、純投資として保有する",
                     "重要提案行為等（法に定めるものをいう。）に該当する事項はありません", "重要提案行為等に該当する事項はなく、純投資である", "重要提案行為等を行うこと等を目的とするものではなく、純投資である", "重要提案行為等を行うことについて特段の意図はなく、純投資である",
                     "重要提案行為等（法第27条の26第1項に定める重要提案行為等をいう）を行うことを目的とするものではなく、純投資である", "重要提案行為等（金融商品取引法第27条の26第1項に規定する重要提案行為等をいいます。）を行う予定はございません。",
                     "重要提案行為等を行う予定がなく、純投資として保有する", "重要提案行為等を行う意思がなく、純投資として保有する", "重要提案行為等を行う意図も無く、純投資として保有する", "重要提案行為等を行う具体的な計画はなく、純投資である", "重要提案行為等を行う考えがなく、純投資である",
                     "重要提案行為等を行うつもりはなく、純投資である", "重要提案行為等を行う可能性はなく、純投資である", "重要提案行為等を行うことがなく、純投資として保有する", "重要提案行為等を行ったことはなく、純投資である", "重要提案行為等を行うことが目的ではなく、純投資である",
                     "重要提案行為等を行うためのものではなく、純投資である", "重要提案行為等を行うことを意図したものではなく、純投資である", "重要提案行為等の実施を予定するものではなく、純投資である", "重要提案行為等として行うものではなく、純投資である", "重要提案行為等を現時点で行うものではなく、純投資である",
                     "重要提案行為等に該当する行為を行うことなく、純投資として保有する", "重要提案行為等のような行為を一切行うことなく、純投資として保有する", "重要提案行為などを行うことなく、純投資として保有する", "重要提案行為等をおこなうことなく、純投資として保有する", "重要提案行為等には該当せず、純投資である",
                     "純投資（重要提案行為等は除く）", "重要提案行為等を行う可能性無", "純投資（重要提案行為等：無）", "重要提案行為等をおこないません", "重要提案行為等はおこなわない"]


@pytest.mark.parametrize("text", NOTHING + NOTHING_ADDED)
def test_column_without_real_content_is_not_a_sign(text):
    assert H.proposal_kind([text]) != H.SIGN


@pytest.mark.parametrize("text", WRITTEN + WRITTEN_ADDED)
def test_column_with_real_content_is_a_sign(text):
    assert H.proposal_kind([text]) == H.SIGN


@pytest.mark.parametrize("text", PURPOSE + PURPOSE_ADDED)
def test_purpose_that_mentions_proposals_is_a_sign(text):
    assert H.purpose_kind([text]) == H.SIGN


@pytest.mark.parametrize("text", NOT_PURPOSE + NOT_PURPOSE_ADDED)
def test_purpose_with_denial_is_not_a_sign(text):
    assert H.purpose_kind([text]) == (H.DENIED if H.KEY_WORD in text else H.NONE)


def test_the_lists_of_words_are_the_ones_fixed_in_the_document():
    """言葉の一覧は、2026-12-25 に 1 回だけ直して固定した（docs/jquants_added.md 11 章）。道具だけを直すと、ここで止まる。"""
    text = (Path(__file__).resolve().parents[1] / "docs" / "jquants_added.md").read_text(encoding="utf-8")
    for head, words in (("中身の無い言葉", H.FILLER), ("「無い」の言葉", H.NOTHING), ("「無い」の言葉と一緒のときだけ、中身の無い言葉とみる", H.WITH_DENIAL),
                        ("わけを書いてから「該当事項はありません」で終わる文でも、これがあれば、書き込みあり", H.MORE), ("打ち消しの言葉（文のどこかにある。登録のときのまま）", H.DENIAL),
                        ("打ち消しに数えない言い方", H.NOT_DENIAL), ("「重要提案行為等」のすぐ前にこれがあれば、すぐ後ろの打ち消しを数えない", H.PARTLY),
                        ("「重要提案行為等」と、その後ろの打ち消しの、あいだに入ってよい言葉", H.BETWEEN), ("その後ろの打ち消し", H.ENDING)):
        assert f"    - {head}: {'・'.join(words)}\n" in text


# --------------------------------------------------------------------------- 書類の読み方
HEAD = ["要素ID", "項目名", "コンテキストID", "相対年度", "連結・個別", "期間・時点", "ユニットID", "単位", "値"]


def _row(element, label, value, ctx="FilingDateInstant"):
    return [element, label, ctx, "提出日時点", "その他", "時点", "-", "-", value]


def csv_zip(rows, name="XBRL_TO_CSV/jplvh010000-lvh-001_E00001-000_2024-01-05_01_2024-01-05.csv", encoding="utf-16"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        text = "\r\n".join("\t".join('"' + str(c).replace('"', '""') + '"' for c in r) for r in [HEAD, *rows])
        z.writestr(name, text.encode(encoding))
    return buf.getvalue()


def xbrl_zip(body, name="XBRL/PublicDoc/jplvh010000-lvh-001_E00001-000_2024-01-05_01_2024-01-05.xbrl"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, f'<?xml version="1.0"?><xbrli:xbrl>{body}</xbrli:xbrl>'.encode())
        z.writestr("XBRL/AuditDoc/x.xbrl", b"<jplvh_cor:PurposeOfHolding>no</jplvh_cor:PurposeOfHolding>")
    return buf.getvalue()


LVH = [_row("jpdei_cor:SecurityCodeDEI", "証券コード、DEI", "99990"),
       _row("jplvh_cor:SecurityCodeOfIssuer", "証券コード", "７２０３"),
       _row("jplvh_cor:NameOfIssuer", "発行者の名称", "作った会社"),
       _row("jplvh_cor:PurposeOfHolding", "保有目的", "純投資<br/>および重要提案行為等", ctx="holder1"),
       _row("jplvh_cor:ActOfMakingImportantProposalEtc", "重要提案行為等", "該当事項なし", ctx="holder1"),
       _row("jplvh_cor:PurposeOfHolding", "保有目的", "政策投資", ctx="holder2")]


def test_rows_from_the_csv_form():
    got = H.rows_from_csv_zip(csv_zip(LVH))
    assert [(r["kind"], r["context"], r["value"]) for r in got] == [
        ("code", "FilingDateInstant", "７２０３"), ("purpose", "holder1", "純投資\nおよび重要提案行為等"),
        ("proposal", "holder1", "該当事項なし"), ("purpose", "holder2", "政策投資")]
    assert got[1]["element"] == "jplvh_cor:PurposeOfHolding" and got[1]["label"] == "保有目的"
    assert H.names_from_csv_zip(csv_zip(LVH))[0] == ("jpdei_cor:SecurityCodeDEI", "証券コード、DEI")


def test_rows_are_found_by_the_japanese_name_when_the_element_name_differs():
    got = H.rows_from_csv_zip(csv_zip([_row("x:Foo", "保有目的（新しい様式）", "純投資"), _row("x:Bar", "重要提案行為等の内容", "なし")]))
    assert [r["kind"] for r in got] == ["purpose", "proposal"]


def test_rows_from_the_xbrl_form():
    blob = xbrl_zip('<jpdei_cor:SecurityCodeDEI contextRef="c">99990</jpdei_cor:SecurityCodeDEI>'
                    '<jplvh_cor:SecurityCodeOfIssuer contextRef="c">7203</jplvh_cor:SecurityCodeOfIssuer>'
                    '<jplvh_cor:PurposeOfHolding contextRef="holder1">純投資&lt;br/&gt;です</jplvh_cor:PurposeOfHolding>'
                    '<jplvh_cor:ActOfMakingImportantProposalEtc contextRef="holder1" xsi:nil="true"/>')
    got = H.rows_from_xbrl_zip(blob)
    assert [(r["kind"], r["context"], r["value"]) for r in got] == [("code", "c", "7203"), ("purpose", "holder1", "純投資\nです")]


@pytest.mark.parametrize("raw, want", [("7203", "72030"), ("７２０３", "72030"), ("72030", "72030"), (" 130A ", "130A0"), ("130a0", "130A0"),
                                       ("", ""), ("－", ""), ("非上場", ""), ("12", "")])
def test_security_code(raw, want):
    assert H.code5(raw) == want


# --------------------------------------------------------------------------- 取得（作り物の EDINET）
def _list_files(data, docs):
    (data / "wide").mkdir(parents=True, exist_ok=True)
    pd.DataFrame(docs, columns=W.COLS_350).fillna("").to_csv(data / W.F350, index=False)
    pd.DataFrame([["E1", "72030", "作った会社", "2024-01-05"], ["E2", "99840", "二の会社", "2024-01-05"]], columns=W.COLS_CODES).to_csv(
        data / W.FCODES, index=False)
    days = [d for d in pd.bdate_range("2021-11-18", "2026-12-25")]
    pd.DataFrame({"date": [f"{d:%Y-%m-%d}" for d in days], "n": 10, "n350": 3, "checked_at": ""}).to_csv(data / W.FLISTED, index=False)


def _doc(i, when, desc="大量保有報告書", gone="0", issuer="E1"):
    return {"docID": i, "submitDateTime": when, "filerName": "出した人", "edinetCode": "E9", "issuerEdinetCode": issuer,
            "docDescription": desc, "withdrawalStatus": gone, "listed_on": when[:10]}


DOCS = [_doc("D3", "2024-03-05 15:00"), _doc("D1", "2021-12-27 09:00"), _doc("D2", "2022-01-05 10:00"), _doc("OLD", "2021-12-20 10:00"),
        _doc("CHG", "2024-03-05 15:00", desc="変更報告書"), _doc("FIX", "2024-03-05 15:00", desc="訂正報告書（大量保有報告書）"),
        _doc("WD", "2024-03-06 15:00", gone="1"), _doc("D3", "2024-03-05 15:00"), _doc("D4", "2026-06-01 15:00", issuer="E2")]


class Fake:
    def __init__(self, answers, lists=None):
        self.answers, self.calls, self.lists = answers, [], lists or {}

    def __call__(self, path, params):
        self.calls.append((path.split("/")[-1], params.get("type") if path != "documents.json" else params["date"]))
        if path == "documents.json":
            return 200, json.dumps({"metadata": {"status": "200"}, "results": self.lists.get(params["date"], [])}).encode()
        got = self.answers.get((path.split("/")[-1], params["type"]), (200, _json_error("404")))
        if isinstance(got, Exception):
            raise got
        return got


def _json_error(status):
    return json.dumps({"metadata": {"title": "x", "status": status, "message": "Not Found"}}).encode()


def _client(fake):
    return ED.Client(fake, sleep=lambda s: None, log=lambda s: None)


def test_todo_is_new_reports_of_the_last_five_years_oldest_first(tmp_path):
    _list_files(tmp_path, DOCS)
    got = H.todo(tmp_path, TODAY)
    assert got["docID"].tolist() == ["D1", "D2", "D3", "D4"]      # 5 年より前（OLD）・変更・訂正・取り下げは入れない


def test_fetch_saves_one_by_one_and_continues_later(tmp_path):
    _list_files(tmp_path, DOCS)
    fake = Fake({("D1", 5): (200, csv_zip(LVH)), ("D2", 1): (200, xbrl_zip('<jplvh_cor:PurposeOfHolding contextRef="c">純投資</jplvh_cor:PurposeOfHolding>')),
                 ("D3", 1): (200, xbrl_zip("<a/>"))})
    got = H.fetch(tmp_path, client=_client(fake), today=TODAY, limit=3, log=lambda s: None)
    # D1 は CSV。D2 は CSV が無いので XBRL。次の D3 は、先に XBRL を聞き、欄が無いので CSV も聞く
    assert fake.calls == [("D1", 5), ("D2", 5), ("D2", 1), ("D3", 1), ("D3", 5)]
    assert got == {"ok": 2, "empty": 1, "gone": 0, "bad": 0, "left": 1}
    recs = H.load(tmp_path)
    assert [(r["docID"], r["status"], r["source"], r["code"]) for r in recs] == [
        ("D1", "ok", "csv", "72030"), ("D2", "ok", "xbrl", "72030"), ("D3", "empty", "", "72030")]     # 欄に無ければ、会社の番号の対応から
    with open(H.path(tmp_path), "a", encoding="utf-8") as f:
        f.write('{"docID": "D4", "stat')                          # 途中で止まって、半分だけ書かれた行
    fake2 = Fake({("D4", 5): (200, csv_zip(LVH))})
    got = H.fetch(tmp_path, client=_client(fake2), today=TODAY, log=lambda s: None)
    assert fake2.calls == [("D4", 5)] and got["left"] == 0
    assert [r["docID"] for r in H.load(tmp_path)] == ["D1", "D2", "D3", "D4"]
    assert not (tmp_path / W.FLOCK).exists() and not (tmp_path / "edinet" / ".lock").exists()


def test_documents_that_are_gone_are_not_asked_again_but_failures_are(tmp_path):
    _list_files(tmp_path, DOCS)
    fake = Fake({("D1", 5): (404, b""), ("D1", 1): (404, b""), ("D2", 5): (200, _json_error("500")), ("D2", 1): (200, _json_error("500")),
                 ("D3", 5): (200, csv_zip(LVH)), ("D4", 5): (200, csv_zip(LVH))})
    got = H.fetch(tmp_path, client=_client(fake), today=TODAY, log=lambda s: None)
    assert got == {"ok": 2, "empty": 0, "gone": 1, "bad": 1, "left": 1}
    fake2 = Fake({("D2", 5): (200, csv_zip(LVH))})
    assert H.fetch(tmp_path, client=_client(fake2), today=TODAY, log=lambda s: None) == {"ok": 1, "empty": 0, "gone": 0, "bad": 0, "left": 0}
    assert {c[0] for c in fake2.calls} == {"D2"}


def test_a_broken_download_is_asked_again_later(tmp_path):
    _list_files(tmp_path, DOCS[:1])
    cut = csv_zip(LVH)[:200]                                       # 途中で切れた zip
    assert H.fetch(tmp_path, client=_client(Fake({("D3", 5): (200, cut), ("D3", 1): (200, cut)})), today=TODAY, log=lambda s: None)["bad"] == 1
    got = H.fetch(tmp_path, client=_client(Fake({("D3", 5): (200, csv_zip(LVH))})), today=TODAY, log=lambda s: None)
    assert got["ok"] == 1 and [r["status"] for r in H.load(tmp_path)] == ["ok"]


def test_fetch_stops_on_a_bad_key_and_after_many_failures(tmp_path):
    many = [_doc(f"M{i:02d}", f"2024-01-{i + 1:02d} 10:00") for i in range(9)]
    _list_files(tmp_path, many)
    denied = json.dumps({"StatusCode": 401, "message": "Access denied due to invalid subscription key."}).encode()
    with pytest.raises(ED.Stop, match="キー"):
        H.fetch(tmp_path, client=_client(Fake({("M00", 5): (200, denied)})), today=TODAY, log=lambda s: None)
    assert H.load(tmp_path) == []
    broken = Fake({(f"M{i:02d}", k): (200, _json_error("500")) for i in range(9) for k in (1, 5)})
    with pytest.raises(ED.Stop, match="続けて"):
        H.fetch(tmp_path, client=_client(broken), today=TODAY, log=lambda s: None)
    assert len({c[0] for c in broken.calls}) == H.MAX_BAD
    assert not (tmp_path / W.FLOCK).exists() and not (tmp_path / "edinet" / ".lock").exists()


def test_fetch_first_brings_the_daily_lists_up_to_date(tmp_path):
    _list_files(tmp_path, DOCS)
    listed = pd.read_csv(tmp_path / W.FLISTED, dtype=str)
    listed[listed["date"] <= "2026-12-23"].to_csv(tmp_path / W.FLISTED, index=False)
    new = {"docID": "D5", "docTypeCode": "350", "submitDateTime": "2026-12-24 15:00", "filerName": "a", "edinetCode": "E9",
           "issuerEdinetCode": "E1", "docDescription": "大量保有報告書", "withdrawalStatus": "0"}
    fake = Fake({(d, 5): (200, csv_zip(LVH)) for d in ("D1", "D2", "D3", "D4", "D5")}, lists={"2026-12-24": [new]})
    H.fetch(tmp_path, client=_client(fake), today=TODAY, log=lambda s: None)
    assert [c for c in fake.calls if c[0] == "documents.json"] == [("documents.json", "2026-12-24"), ("documents.json", "2026-12-25")]
    assert [r["docID"] for r in H.load(tmp_path)] == ["D1", "D2", "D3", "D4", "D5"]


def test_only_one_edinet_job_at_a_time(tmp_path):
    _list_files(tmp_path, DOCS)
    fake = Fake({})
    for lock in (tmp_path / "edinet" / ".lock", tmp_path / W.FLOCK):
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(str(os.getpid()))
        with pytest.raises(RuntimeError, match="別の取得"):
            H.fetch(tmp_path, client=_client(fake), today=TODAY, log=lambda s: None)
        assert fake.calls == [] and lock.exists()                  # 人の印は消さない
        lock.unlink()


def test_a_half_written_line_does_not_swallow_the_next_one(tmp_path):
    H.path(tmp_path).parent.mkdir(parents=True)
    H.path(tmp_path).write_bytes(b'{"docID": "A", "status": "ok"}\n{"docID": "B", "st')
    H._append(tmp_path, {"docID": "C", "status": "ok"})
    H._append(tmp_path, {"docID": "D", "status": "ok"})
    assert [r["docID"] for r in H.load(tmp_path)] == ["A", "C", "D"]


# --------------------------------------------------------------------------- 様子・はじめの確かめ・言い方の表
def _save(data, recs):
    H.path(data).parent.mkdir(parents=True, exist_ok=True)
    H.path(data).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")


def _rec(i, when, status="ok", purpose="純投資", proposal="該当事項なし", code="72030"):
    rows = [] if status != "ok" else [{"kind": "purpose", "element": "e", "label": "保有目的", "context": "c", "value": purpose},
                                      {"kind": "proposal", "element": "p", "label": "重要提案行為等", "context": "c", "value": proposal}]
    return {"docID": i, "submitDateTime": when, "issuerEdinetCode": "E1", "status": status, "source": "csv", "code": code, "rows": rows, "at": ""}


def test_first_month_is_the_first_almost_complete_one_and_later_gaps_are_named(tmp_path):
    docs, recs = [], []
    for m, (n, read) in {"2021-12": (40, 10), "2022-01": (40, 38), "2022-02": (40, 37), "2022-03": (40, 40), "2022-04": (40, 40)}.items():
        for i in range(n):
            docs.append(_doc(f"{m}-{i}", f"{m}-{i % 28 + 1:02d} 10:00"))
            recs.append(_rec(f"{m}-{i}", f"{m}-{i % 28 + 1:02d} 10:00", status="ok" if i < read else "gone"))
    _list_files(tmp_path, docs)
    _save(tmp_path, recs)
    t = H.months(tmp_path)
    assert t.loc["2022-02", ["new", "read"]].tolist() == [40, 37]
    assert H.first_month(t) == pd.Period("2022-01", "M")           # 95% ちょうど。後の月の穴（2022-02 の 92.5%）では、始まりをずらさない
    assert H.first_month(t.loc[["2021-12"]]) is None
    text = "\n".join(H.status_lines(tmp_path, TODAY))
    assert "本文がそろっている最初の月: 2022-01（そこから今月まで 60 か月）" in text
    assert "31 番の検証には 60 か月が要る: 日足が 2026-12 の終わりまであれば届く（2022-01 の後ろのほうまで、印のある届出が 1 件も無ければ、2027-01 の終わりまで）" in text
    assert "⚠ その後で、読めた割合が 95% に届かない月: 2022-02（37/40）" in text
    assert "読めた 165" in text and "見られなくなっていた 35" in text


def test_the_status_shows_the_first_days_with_a_mark_so_that_the_month_of_the_contract_can_be_chosen(tmp_path):
    sign = {"proposal": "株主提案をします"}
    days = [("2021-12-27", sign), ("2021-12-28", {"status": "gone"}), ("2022-01-05", {}), ("2022-01-07", sign | {"code": ""}),       # そろっていない 12 月・印なし・知らない会社は、入れない
            *((f"2022-01-{d:02d}", sign) for d in (20, 12, 27)), ("2022-01-31", {"purpose": "重要提案行為等を行うことがある"}), ("2022-02-01", sign), ("2022-02-02", sign),
            ("2022-01-17", sign | {"code": "67580"}), ("2022-01-18", sign)]
    recs = [_rec(f"d{i}", f"{day} 10:00", **more) for i, (day, more) in enumerate(days)]
    _list_files(tmp_path, [_doc(r["docID"], r["submitDateTime"], issuer="" if r["code"] == "" else "E1") for r in recs])
    _save(tmp_path, recs)
    line, = [x for x in H.status_lines(tmp_path, TODAY) if x.startswith("印のある届出")]
    assert line == ("印のある届出の、早いほうから 5 件の日（会社の証券コードが分かるものだけ）: 2022-01-12・2022-01-17・2022-01-18・2022-01-20・2022-01-27（ちがう会社で 2 社。"
                    "2022-01-17 までの印は 2 件・2 社）")
    _save(tmp_path, [r | {"rows": []} for r in recs])
    assert [x for x in H.status_lines(tmp_path, TODAY) if x.startswith("印のある届出")][0].endswith("）: まだ無い")


def test_the_status_counts_the_marks_and_how_many_of_them_may_be_misread(tmp_path):
    odd, odd2, sign, sign2 = "書くことは特段ございません", "重要提案行為等を行うだけでなく、役員も派遣する", "株主提案をします", "重要提案行為等を行うことがある"
    said = [("", ""), ("該当事項なし", "純投資"), (odd, "純投資"), ("", odd2), (odd, odd2), (odd, sign2), (sign, ""), (f"{odd}。{sign}", ""), (sign, odd2), ("", "重要提案行為等は行わない")]
    recs = [_rec(f"d{i}", f"2022-01-{i + 1:02d} 10:00", proposal=a, purpose=b) for i, (a, b) in enumerate(said)] + [_rec("x", "2022-01-20 10:00", status="gone", proposal=sign)]
    _list_files(tmp_path, [_doc(r["docID"], r["submitDateTime"]) for r in recs])
    _save(tmp_path, recs)
    want = ("印の数（2026-12-25 に固定した言葉の一覧で）: 届出 10 件のうち、① 6 件・② 4 件・どちらか 7 件。そのうち、「無い」に見える言葉（ない・なし・なく・せず・除く など）のある文だけで印になった届出 3 件"
            "（読み違いかもしれない数。見るだけ）")
    assert [x for x in H.status_lines(tmp_path, TODAY) if x.startswith("印の数")] == [want]


def test_the_status_splits_the_filings_without_a_column_into_the_special_form_and_the_ordinary_one(tmp_path):
    special = "大量保有報告書（特例対象株券等）"
    docs = [("A1", "2022-01-05", special, None), ("A2", "2022-01-06", special, "  "), ("A3", "2023-01-05", special, "該当事項なし"), ("B1", "2022-02-01", "大量保有報告書", "該当事項なし"),
            ("B2", "2023-02-01", "大量保有報告書", None), ("B3", "2023-02-02", "大量保有報告書", "株主提案を行う"), ("B4", "2023-02-03", "大量保有報告書", None), ("GONE", "2023-02-04", special, None)]
    _list_files(tmp_path, [_doc(i, f"{day} 10:00", desc=desc) for i, day, desc, _ in docs])
    recs = [_rec(i, f"{day} 10:00", status="gone" if i == "GONE" else "ok", proposal=text or "") for i, day, _, text in docs]
    for r in recs[4:5]:
        r["rows"] = [x for x in r["rows"] if x["kind"] == "purpose"]                                     # 欄そのものが無い書類も、空と同じ
    _save(tmp_path, recs)
    line, = [x for x in H.status_lines(tmp_path, TODAY) if x.startswith("「重要提案行為等」の欄が空の届出")]
    assert line == ("「重要提案行為等」の欄が空の届出: 特例の様式（名前に「特例」がある届出）2/3 件（2022 2/2・2023 0/1）／ふつうの様式 2/4 件（2022 0/1・2023 2/3）")
    _save(tmp_path, [r | {"status": "gone", "rows": []} for r in recs])
    assert not [x for x in H.status_lines(tmp_path, TODAY) if x.startswith(("「重要提案行為等」の欄が空の届出", "印の数"))]          # 読めた届出が無ければ、出さない


def test_without_a_complete_month_the_status_does_not_promise_any_date(tmp_path):
    _list_files(tmp_path, [_doc(f"d{i}", f"2022-01-{i % 28 + 1:02d} 10:00") for i in range(40)])
    _save(tmp_path, [_rec(f"d{i}", f"2022-01-{i % 28 + 1:02d} 10:00", status="ok" if i < 20 else "gone") for i in range(40)])
    text = "\n".join(H.status_lines(tmp_path, TODAY))
    assert "本文がそろっている最初の月: まだ無い" in text and "31 番の検証には" not in text and "印のある届出" not in text


def test_check_reads_a_few_documents_and_shows_names_only(tmp_path):
    _list_files(tmp_path, DOCS)
    fake = Fake({(d, 5): (200, csv_zip(LVH)) for d in ("D1", "D2", "D3", "D4")})
    lines = H.check(tmp_path, client=_client(fake), today=TODAY, log=lambda s: None)
    text = "\n".join(lines)
    assert "jplvh_cor:PurposeOfHolding" in text and "保有目的" in text and "発行者の名称" in text
    assert "純投資" not in text and "政策投資" not in text and "作った会社" not in text               # 値は出さない
    assert [r["docID"] for r in H.load(tmp_path)] == ["D1", "D2", "D3", "D4"]                        # 取った分は、本番でもう一度取らない
    assert lines[-1] == "確かめ: 2 つの欄とも見つかった。続きを取ってよい（./cfd edinet holdings）"


@pytest.mark.parametrize("answers, why", [
    ({("D1", 5): (200, csv_zip(LVH)), ("D2", 5): (200, csv_zip(LVH[:3])), ("D3", 5): (200, csv_zip(LVH)), ("D4", 5): (200, csv_zip(LVH))}, "欄が無い届出 1 件"),
    ({(d, 5): (200, csv_zip(LVH[:4])) for d in ("D1", "D2", "D3", "D4")}, "「重要提案行為等」の欄が見つからない"),
    ({("D1", 5): (200, _json_error("500")), **{(d, 5): (200, csv_zip(LVH)) for d in ("D2", "D3", "D4")}}, "取れなかった届出 1 件"),
    ({}, "読めた届出が 0 件")])
def test_check_says_to_stop_when_the_form_is_not_as_expected(tmp_path, answers, why):
    _list_files(tmp_path, DOCS)
    lines = H.check(tmp_path, client=_client(Fake(answers)), today=TODAY, log=lambda s: None)
    assert lines[-1].startswith("⚠ 確かめ: ") and why in lines[-1] and "指令役に見せる" in lines[-1]


def test_check_goes_on_when_only_the_oldest_ones_are_gone(tmp_path):
    _list_files(tmp_path, DOCS)
    fake = Fake({(d, 5): (200, csv_zip(LVH)) for d in ("D2", "D3", "D4")})           # D1 は、もう見られない（404）
    lines = H.check(tmp_path, client=_client(fake), today=TODAY, log=lambda s: None)
    assert "見られない 1" in lines[0] and lines[-1].startswith("確かめ: ")


def test_check_after_everything_was_fetched_says_there_is_nothing_left(tmp_path):
    _list_files(tmp_path, DOCS)
    fake = Fake({(d, 5): (200, csv_zip(LVH)) for d in ("D1", "D2", "D3", "D4")})
    H.fetch(tmp_path, client=_client(fake), today=TODAY, log=lambda s: None)
    lines = H.check(tmp_path, client=_client(Fake({})), today=TODAY, log=lambda s: None)
    assert lines == ["確かめ: もう全部取れている（取った届出 4 件・残り 0 件）。続きは要らない"]


# --------------------------------------------------------------------------- コマンド（./cfd edinet holdings）
def _command():
    spec = importlib.util.spec_from_file_location("edinet_cli_holdings", Path(__file__).resolve().parents[1] / "scripts" / "edinet.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_command_checks_fetches_and_shows_the_status(tmp_path, capsys):
    _list_files(tmp_path, DOCS)
    mod = _command()
    base = ["holdings", "--root", str(tmp_path / "edinet"), "--out", str(tmp_path / "out"), "--today", "2026-12-26"]
    fake = Fake({(d, 5): (200, csv_zip(LVH)) for d in ("D1", "D2", "D3", "D4")})
    path = mod.main([*base, "--check"], getter=fake, sleep=lambda s: None)
    said = capsys.readouterr().out
    assert path.name == "holdings_check.md" and "jplvh_cor:PurposeOfHolding" in path.read_text(encoding="utf-8")
    assert "純投資" not in said and "政策投資" not in said
    mod.main(base, getter=fake, sleep=lambda s: None)
    said = capsys.readouterr().out
    assert "もう取るものが無い" in said
    assert mod.main([*base, "--status"]) is None
    said = capsys.readouterr().out
    assert "読めた 4" in said and "印の数（2026-12-25 に固定した言葉の一覧で）: 届出 4 件のうち" in said and "純投資" not in said and "政策投資" not in said


def test_command_stops_with_a_reason_instead_of_a_trace(tmp_path):
    _list_files(tmp_path, DOCS)
    mod = _command()
    base = ["holdings", "--root", str(tmp_path / "edinet"), "--out", str(tmp_path / "out"), "--today", "2026-12-26"]
    broken = Fake({(f"D{i}", k): (200, _json_error("403")) for i in range(5) for k in (1, 5)})
    with pytest.raises(SystemExit, match="止めた: .*キー"):
        mod.main(base, getter=broken, sleep=lambda s: None)
    (tmp_path / W.F350).write_text("docID\nX\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="止めた: .*列が無い"):
        mod.main([*base, "--status"])
    with pytest.raises(SystemExit, match="1 つだけ"):
        mod.main([*base, "--status", "--check"])


# --------------------------------------------------------------------------- 検証が使う表（文は入れない）
def test_the_table_for_the_test_has_signs_but_no_sentences(tmp_path):
    _list_files(tmp_path, [*DOCS, _doc("D5", "2026-06-02 20:30", issuer="E2"), _doc("D6", "2026-06-03 09:00", issuer="E7")])
    write, bid = "状況に応じて重要提案行為等を行うことがある。", "対象者の非公開化を目的とした重要提案行為等を行うことを予定しております。"
    _save(tmp_path, [_rec("D1", "2021-12-27 09:00", status="gone", code=""), _rec("D2", "2022-01-05 10:00", proposal="株主提案を行う"),
                     _rec("D3", "2024-03-05 15:00", purpose=write, code=""), _rec("D4", "2026-06-01 15:00", purpose=bid, code="99840"), _rec("CHG", "2024-03-05 15:00", purpose=write)])
    t = H.filings(tmp_path)
    assert list(t.columns) == ["SubDate", "SubTime", "Code", "Status", "Proposal", "Purpose", "Bid"] and (t.map(type) == str).all(axis=None)
    assert t.to_numpy().tolist() == [["2021-12-20", "10:00", "72030", "", "", "", ""], ["2021-12-27", "09:00", "72030", "gone", "", "", ""],
                                     ["2022-01-05", "10:00", "72030", "ok", H.SIGN, H.NONE, ""], ["2024-03-05", "15:00", "72030", "ok", H.NONE, H.SIGN, ""],
                                     ["2026-06-01", "15:00", "99840", "ok", H.NONE, H.SIGN, H.BID], ["2026-06-02", "20:30", "99840", "", "", "", ""], ["2026-06-03", "09:00", "", "", "", "", ""]]
    assert "提案" not in t.to_csv() and "投資" not in t.to_csv()


@pytest.mark.parametrize("text, want", [
    ("公開買付者による対象者の非公開化を目的とした重要提案行為等を行うことを予定しております。", True), ("発行者の完全子会社化を目的とした重要提案行為等を行う予定です。", True),
    ("発行者を完全子会社とすることを目的とした重要提案行為等", True), ("発行者の株式を非公開化することを目的とした\n重要提案行為", True),
    ("発行者を完全子会社にすることを目的とした重要提案行為等を行う", True), ("発行者が当社の完全子会社となることを目的とした取引", True), ("本取引は発行者の非公開化を目的とするものであり、重要提案行為等を行う", True),
    ("純投資及び状況に応じて重要提案行為等を行うこと", False), ("資本構成の変更、非公開化その他の重要提案行為等を行う可能性がある", False), ("非公開化、株主還元の拡大を目的とした提案", False), ("", False),
    ("発行者の完全子会社の売却を目的とした重要提案行為等を行うことがある", False), ("提出者の完全子会社が純投資を目的として保有", False), ("完全子会社である当社が純投資を目的として保有", False),
    ("本公開買付けは発行者の完全子会社化を目的とするものではなく、上場を維持する方針である", False), ("発行者の非公開化を目的としておらず、重要提案行為等を行うことがある", False),
    ("発行者の非公開化は目的としない。重要提案行為等を行うことがある", False), ("発行者の非公開化を目的としていない", False),
    ("発行者の完全子会社との業務提携を目的として保有", False), ("発行者の非公開化を目的とせず、重要提案行為等を行うことがある", False),
    ("発行者を非公開会社とすることを目的とした重要提案行為等を行うことを予定しております", True), ("発行者の非上場化を目的とした重要提案行為等を行う", True), ("発行者を完全子会社化することを目的に公開買付けを行う", True),
    ("発行者の非公開化（以下「本非公開化」といいます。）を目的とした重要提案行為等を行う", True), ("純投資（発行者の非公開化を目的とした重要提案行為等を行うことを含む）", True),
    ("発行者の非公開化を目的としておりません", False), ("発行者の非公開化を目的としていません", False), ("発行者の非公開化を目的としません", False), ("発行者の非公開化を目的とはしておりません", False),
    ("発行者の非公開化を目的としたものではなく、重要提案行為等を行うことがある", False), ("発行者の非公開化。純投資を目的とする", False)])
def test_a_filing_of_a_buyer_who_takes_the_whole_company_is_told_by_its_purpose(text, want):
    assert H.is_bid([text]) == want and H.is_bid(["純投資", text]) == want


def test_each_column_is_read_as_a_sign_a_denial_or_nothing_written():
    plan, no_plan, nothing = "株主提案を行う。", "重要提案行為等を行う予定はありません。", "該当事項なし"
    assert [H.proposal_kind(x) for x in ([plan], [nothing, no_plan + plan], [no_plan], [nothing, no_plan], [nothing], [""], [])] == [
        H.SIGN, H.SIGN, H.DENIED, H.DENIED, H.NONE, H.NONE, H.NONE]
    assert [H.proposal_kind([x]) for x in ("重要提案行為等は行いません", "重要提案行為等に該当する事項はありません", "該当する予定はない")] == [H.DENIED] * 3   # 数えの分け方は、登録のときのまま
    may = "状況に応じて重要提案行為等を行う。"
    assert [H.purpose_kind(x) for x in ([may], ["純投資", no_plan + may], [no_plan], ["純投資", no_plan], ["純投資"], [])] == [H.SIGN, H.SIGN, H.DENIED, H.DENIED, H.NONE, H.NONE]


def test_what_is_missing_is_told_in_words(tmp_path):
    end = pd.Timestamp("2026-06-03")
    assert H.gap(tmp_path, end, TODAY) is None                                       # まだ何も取っていない
    _list_files(tmp_path, DOCS)
    assert H.gap(tmp_path, end, TODAY) is None
    recs = [_rec(i, "2024-01-05 10:00") for i in H.new_reports(tmp_path)["docID"]]
    _save(tmp_path, recs[:-2])
    assert H.gap(tmp_path, end, TODAY) == "まだ取っていない届出が 2 件ある（./cfd edinet holdings）"
    _save(tmp_path, recs)
    seen = pd.read_csv(tmp_path / W.FLISTED, dtype=str)["date"].max()
    assert H.gap(tmp_path, pd.Timestamp(seen), TODAY) == ""
    assert H.gap(tmp_path, pd.Timestamp(seen) + pd.Timedelta(days=1), TODAY) == f"届出の一覧が {seen} までしか無くて、日足の終わりに足りない（./cfd edinet holdings）"


def _forget_lists(data, *days):
    """取れなかった日（道具は、その日を一覧の記録に書かない）。"""
    t = pd.read_csv(data / W.FLISTED, dtype=str)
    t[~t["date"].isin(days)].to_csv(data / W.FLISTED, index=False)


def test_a_day_whose_list_was_never_seen_is_missing_even_when_later_days_were_seen(tmp_path):
    _list_files(tmp_path, DOCS)
    _save(tmp_path, [_rec(i, "2024-01-05 10:00") for i in H.new_reports(tmp_path)["docID"]])
    _forget_lists(tmp_path, "2026-12-22")
    assert H.gap(tmp_path, pd.Timestamp("2026-12-24"), TODAY) == "まだ見ていない届出の一覧が、日足の終わりまでに 1 日ある（2026-12-22。./cfd edinet holdings）"
    assert H.gap(tmp_path, pd.Timestamp("2026-12-21"), TODAY) == ""                    # 日足の終わりより後の抜けは、止める理由にしない
    _forget_lists(tmp_path, "2021-11-30")
    assert H.gap(tmp_path, pd.Timestamp("2026-12-21"), TODAY) == ""                    # 検証の始まり（本文がそろう最初の月 ＝ 2021-12）より前の抜けも（5 年より古い一覧は、取り直せない）
    _forget_lists(tmp_path, "2021-12-01")
    assert "1 日ある（2021-12-01。" in H.gap(tmp_path, pd.Timestamp("2026-12-21"), TODAY)
    _forget_lists(tmp_path, *(f"{d:%Y-%m-%d}" for d in pd.bdate_range("2026-11-02", "2026-11-13")))
    assert H.gap(tmp_path, pd.Timestamp("2026-12-24"), TODAY) == "まだ見ていない届出の一覧が、日足の終わりまでに 12 日ある（2021-12-01・2026-11-02・2026-11-03・2026-11-04・2026-11-05 ほか。./cfd edinet holdings）"


def test_the_status_says_up_to_which_day_the_lists_were_seen(tmp_path):
    """つながったかどうかを、この行だけで見分ける（新しい日の一覧を 1 日も見ていなければ、終わりの日が進まない）。"""
    _list_files(tmp_path, DOCS)
    line = lambda day: [x for x in H.status_lines(tmp_path, pd.Timestamp(day)) if x.startswith("届出の一覧")]
    assert line("2026-12-26") == ["届出の一覧: 2021-11-18〜2026-12-25 の平日を見た（きのうまでの平日で、まだ見ていない日は無い）"]
    assert line("2026-12-28") == ["届出の一覧: 2021-11-18〜2026-12-25 の平日を見た（きのうまでの平日で、まだ見ていない日は無い）"]      # 月曜: 土・日は、もともと見ない
    assert line("2026-12-30") == ["届出の一覧: 2021-11-18〜2026-12-25 の平日を見た（きのうまでの平日で、まだ見ていない日が 2 日: 2026-12-28・2026-12-29。同じコマンドで続きから）"]
    (tmp_path / W.FLISTED).unlink()
    assert line("2026-12-26") == ["届出の一覧: まだ 1 日も見ていない（同じコマンドで）"]


def test_the_table_is_empty_before_anything_was_fetched(tmp_path):
    assert len(H.filings(tmp_path)) == 0
    _list_files(tmp_path, DOCS)
    assert len(H.filings(tmp_path)) == 0                                             # 届出の一覧だけあって、文を 1 つも取っていない
