# yomiyasu（日本語の推敲の決まり）

- 元：https://github.com/nanaism/yomiyasu の 3.6.0（コミット d0cb703cbca12320bbd800bd7a3ec3fd35a03288、2026-12-20）。MIT（LICENSE）
- 写したもの（中身は変えていない）：skills/yomiyasu/SKILL.md → SKILL.md、references/doc-types/essay.md → doc-types-essay.md、references/domains/essay.md → domains-essay.md、references/slop-catalog.md → slop-catalog.md、LICENSE。版を上げるときは、全部を一緒に写し直し、この行と koten.script.s_polish の YOMIYASU_VERSION を直す
- 使い方：台本の推敲の段（koten.script.s_polish）が、SKILL.md の「1. 基本原則」・エッセイの決まり 2 つ・slop-catalog.md の 1 章（比喩の動詞）と 6 章（前置きと結び）と 8 章（比喩）を、推敲役の指示文（prompts/s_polish_v1.md）に差し込む。SKILL.md の手順・検査のスクリプト・出力の形は使わない（道具を使わせない `claude -p` で動かすため。検査はこちらの s_checks と判定役がする）
- 「台詞・脚本」（script.md）を使わない理由：ナレーションも台詞に数え、誤字のほかは直さず、文の終わりの「。」を外す決まりだから。語りは一人の語り手が話す読み物なので、エッセイの決まりを使う
