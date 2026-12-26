"""JM-31（docs/jquants_added.md 2.4）: 新しい大量保有報告書の「保有目的」「重要提案行為等」の欄を、EDINET から取って、言葉で見分ける。

いちばん先に作る道具（同 6 章の 2）。EDINET で大量保有報告書を見られるのは、提出から 5 年なので、待つほど古い分が消える。
- 一覧は W6 のもの（data/wide/edinet_350.csv。`./cfd wide --fetch-edinet` と同じ部品で、まだ見ていない日だけ足す。前の行は消さない）
- 書類は 3 秒に 1 件・同時に 1 本（cfdbot.edinet.Client）。1 件ずつ書き足すので、止めても続きから。値段は 1 つも使わない
- 残すのは、2 つの欄の文と、相手の会社の証券コードだけ。data/edinet_holdings/texts.jsonl（コミットしない）
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import unicodedata
import zipfile
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

from .. import edinet as ED
from ..wide import w6 as W
from .judge import LEAST

FILE = Path("edinet_holdings") / "texts.jsonl"     # data の下
CSV_FORM, XBRL_FORM = 5, 1                          # 書類の取り方: 表にしたもの（項目の日本語の名前つき）と、もとの XBRL
MAX_BAD = 5                                         # 続けてこの数だけ取れなければ止める（相手に迷惑をかけない）
NAMES = {"purpose": "保有目的", "proposal": "重要提案行為等"}
WHOLE = 0.95                                        # 「本文がそろっている月」: 新しい大量保有報告書のうち、欄を読めた割合（docs/jquants_added.md 11 章）
FIRST = 5                                           # 取得の様子に出す、印のある届出の日の数（契約する月を決めるのに使う。docs/survivorship.md 9.3）
SOON = "17"                                         # 初めの月の、この日までの印から買いが 1 つでも出れば、60 か月に届く（同じ 9.3 の決め方の日）
DONE = ("ok", "empty", "gone")
KEY_WORD = "重要提案行為"
SIGN, DENIED, NONE = "印", "打ち消し", "書き込みなし"      # 検証（JM-31）が使う表での、2 つの欄の読み
BID = "買い取り"                                     # 会社を丸ごと買い取る人の届出（非公開化・完全子会社化が目的）。判定では分けない。参考の列と、点検の数だけに使う

# --------------------------------------------------------------------------- 言葉の決まり（2.4 の JM-31）
# 2026-12-25 に、EDINET から取った文の「言い方の表」（docs/team_20261224/jm31_words.md）を 1 回だけ見て直し、固定した。前と後は、docs/jquants_added.md 11 章。もう変えない
# （表を作る部品は、役目が済んだので消した: もう 1 回見て、直すことのないように）。足したのは、はっきりした言い方だけ。どれにも当たらない文は、登録のときの読み方のまま
DENIAL = ("ない", "無い", "ません", "なし", "無し", "行わず", "行なわず", "予定はなく", "予定なく", "目的とせず", "おらず")   # 登録のときのまま
NOT_DENIAL = ("ないし", "行ない", "おこない", "みなし共同", "見なし共同", "とみなし", "と見なし")                 # 「または」の意味・「行い」の別の書き方・「みなし共同保有者」「共同保有者とみなし」
# 「重要提案行為等」のすぐ後ろが、BETWEEN の言葉だけをはさんで ENDING になる文も、打ち消し（「を行うことを目的とするものではなく」）。
# ほかの言葉がはさまれば、打ち消しとは読まない（「を行う可能性を排除するものではなく」「は支配権の取得を目的とするものではなく」）
BETWEEN = ("など", "等", "を", "の", "に", "は", "と", "が目的", "行う", "行なう", "おこなう", "行った", "として行う", "実施", "する", "した", "こと", "もの", "わけ", "趣旨", "目的", "意図", "意思", "意向",
           "予定", "考え", "計画", "方針", "つもり", "可能性", "ため", "企図", "想定", "検討", "該当", "当たる", "関する", "について", "行為", "事項", "ような", "一切", "現時点で", "現時点において", "現在", "特に", "特段", "具体的な")
PARTLY = ("直ちに", "ただちに", "必ずしも", "単に", "専ら", "もっぱら", "主として", "主に", "積極的に")             # すぐ前にあれば、一部だけの打ち消し（「直ちに…を行うものではなく、状況に応じて行う」）
ENDING = ("なく", "がなく", "もなく", "でなく", "ではなく", "でもなく", "無く", "が無く", "も無く", "で無く", "では無く", "でも無く", "せず", "含まず", "伴わず", "おこなわず", "除く", "除き", "除い")
FILLER = ("該当する", "該当", "当該", "特記", "記載", "すべき", "事項", "項目", "行為", "内容", "事実", "もの", "特に", "とくに", "特段", "純投資", "政策投資", "目的", "ため", "現時点", "現在", "現状", "ところ",
          "において", "である", "であり", "でした", "です", "は", "が", "の", "で", "に", "以上")                # 中身の無い言葉（これだけの文も、書き込みなし）
WITH_DENIAL = ("重要", "株主", "提案", "な", "等", "を", "と", "として", "こと", "する", "行う", "行なう", "いる", "おり", "意思", "意図", "考え", "計画", "今", "決定した", "決定している", "具体的な",
               "保有", "して", "上記", "とおり", "本報告書", "提出日", "提出者", "共同保有者", "当社", "予定")     # 「無い」の言葉と一緒のときだけ、中身の無い言葉とみる
NOTHING = ("なし", "無し", "ナシ", "無", "ない", "無い", "ありません", "有りません", "ございません", "御座いません", "しない", "しません", "せず", "していない", "していません", "しておりません",
           "いたしません", "致しません", "行わない", "行いません", "行わず", "行っていない", "行っていません", "行っておりません", "考えていない", "考えていません", "考えておりません",
           "NA", "NONE", "NIL", "NOTAPPLICABLE")
MORE = ("提案", "派遣", "選任", "求め", "要求", "要請", "請求", "ほか", "他", "以外", "除", "加え", "別途")       # わけを書いてから「該当事項はありません」で終わる文でも、これがあれば、書き込みあり
_any = lambda words: "(?:" + "|".join(sorted(words, key=len, reverse=True)) + ")"
_BRACKET = r"\((?:[^()]|\([^()]*\))*\)"
_KEY, _TO = f"{KEY_WORD}等?[)」』]*", f"{_any(BETWEEN)}*"
# 「重要提案行為等（…をいう。）を行う予定はない」。「…可能性がないとはいえない」は別
_DEFINED = re.compile(f"{_KEY}{_BRACKET}(?=[)」』]*{_TO}(?:{_any(ENDING)}|(?:が|も|では|でも)?{_any(NOTHING)}(?!とは|わけ)))")
# 「重要提案行為等を行うことなく」と、文の終わりの「…行う可能性無」。「…意思がなくなった場合は」「…を除くものではなく」は別
_NOT_DONE = re.compile("".join(f"(?<!{w})" for w in PARTLY) + f"{_KEY}(?:{_BRACKET}[)」』]*)?{_TO}(?:{_any(ENDING)}(?!な|ものでは)|[:(]*無[)」』]*$)")
_MARKS = re.compile(r"[\W\d_ー]")                                                                              # 句読点・かっこ・横棒・記号・番号
_EMPTY, _NO_PLAN = re.compile(_any((*FILLER, *NOTHING, "なく", "無く"))), re.compile(_any((*FILLER, *WITH_DENIAL, *NOTHING)))
_NO, _ACT = re.compile(_any(NOTHING)), re.compile(f"(?:提案|行う|行なう|記載のとおり)(?!.*{_any(NOTHING)})")      # _ACT:「提案」「行う」「記載のとおり」が、その区切りの中で打ち消されていない
# 文の区切り（「株主提案を行う考えであるが、具体的な計画はない」は、書き込みあり）
_CUT = re.compile(r"[、,()※\d]|(?<=[うるたす])が|ものの|であり|(?<=て)おり(?!ま)|ため(?!の)|もので(?![はな])|(?<!も)ので")
_SAYS_NONE = re.compile(f"(?:該当|当該)(?:する)?(?:事項|もの|行為|項目|内容)?[はがも]?(?:特に|一切)?{_any(NOTHING)}(?:です|である|でした)?$")
DOUBT = (*DENIAL, "なく", "無く", "せず", "除")                                                                    # 「読み違いかもしれない印」の数を、見るだけの行に出すための言葉


def _flat(text) -> str:
    """文字の幅をそろえ（NFKC）、空白と改行を取る。"""
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", str(text)))


def sentences(text) -> list[str]:
    """「。」で分ける。かっこの中の「。」でも分けるが、「重要提案行為等（…をいう。）を行う予定はない」のように、すぐ後ろが、はっきりした打ち消しのときだけは、分けない。"""
    return [x for x in _DEFINED.sub(lambda m: m[0].replace("。", ""), _flat(text)).split("。") if x]


def denied(sentence: str) -> bool:
    """打ち消しの文か: 「重要提案行為等」の、すぐ後ろの打ち消し（2 回以上出る文では、その全部）か、文のどこかにある、登録のときの打ち消しの言葉。"""
    rest = _NOT_DONE.sub("", sentence)
    if rest != sentence and KEY_WORD not in rest:
        return True
    for w in NOT_DENIAL:
        sentence = sentence.replace(w, "")
    return any(w in sentence for w in DENIAL)


def _nothing(sentence: str) -> bool:
    """（ア）「該当事項なし」の類: 中身の無い言葉と「無い」の言葉だけでできている文か、わけの後に「該当事項はありません」で終わる文。"""
    rest = _MARKS.sub("", sentence).upper()
    return (not _EMPTY.sub("", rest) or (not _NO_PLAN.sub("", rest) and bool(_NO.search(rest)) and not any(map(_ACT.search, _CUT.split(sentence))))
            or (bool(_SAYS_NONE.search(rest)) and not any(w in rest for w in MORE)))


def _no_plan(sentence: str) -> bool:
    """（イ）「重要提案行為等は行わない」「予定は無い」の類。"""
    return (KEY_WORD in sentence or "予定" in sentence) and denied(sentence)


def is_blank(sentence: str) -> bool:
    """「重要提案行為等」の欄の文が、書き込みなしと同じか（（ア）か（イ））。"""
    return _nothing(sentence) or _no_plan(sentence)


_BID = re.compile(r"(?:非公開化|非上場化|(?:完全子|非公開)会社(?:化|[とに][すな]))[^、,。]{0,12}目的[とに]"
                  r"(?!は|(?:する|した)(?:もの|こと|わけ)で[はもな]|しな|しませ|せず|しておら|しておりませ|していな|していませ)")


def is_bid(texts: list[str]) -> bool:
    """1 つの届出の文（2 つの欄の全部）に、「非公開化（完全子会社化）を目的とした」という言い方があるか。あいだの「（以下「…」という。）」は、とばして見る。"""
    return any(_BID.search(y) for t in texts for x in [_flat(t)] for y in (x, re.sub(_BRACKET, "", x)))


def proposal_kind(texts: list[str]) -> str:
    """1 つの届出の「重要提案行為等」の欄（持っている人ごとに 1 つ）の読み: 印 ①（実のある書き込みがある）・打ち消しの文があるだけ・書き込みなし。"""
    said = [x for t in texts for x in sentences(t)]
    return SIGN if not all(map(is_blank, said)) else DENIED if any(map(_no_plan, said)) else NONE


def purpose_kind(texts: list[str]) -> str:
    """1 つの届出の「保有目的」の欄の読み: 印 ②（「重要提案行為」の言葉があって、打ち消しではない文がある）・言葉は打ち消しの文にだけある・言葉が無い。"""
    said = [x for t in texts for x in sentences(t) if KEY_WORD in x]
    return NONE if not said else DENIED if all(map(denied, said)) else SIGN


# --------------------------------------------------------------------------- 書類の読み方
def kind_of(element, label="") -> str | None:
    """要素の名前（英語）か、項目の名前（日本語）から、欄の種類。どちらかが違っていても拾えるように、両方で見る。"""
    local, label = str(element).split(":")[-1], unicodedata.normalize("NFKC", str(label))
    if "ImportantProposal" in local or KEY_WORD in label:
        return "proposal"
    if "PurposeOfHolding" in local or "保有目的" in label:
        return "purpose"
    if "SecurityCodeOfIssuer" in local or ("証券コード" in label and "DEI" not in local and "DEI" not in label):
        return "code"
    return None


def _csv_lines(blob: bytes):
    """表にした書類（UTF-16・タブ区切り）の、1 行ずつの（要素、項目名、コンテキスト、値）。"""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in z.namelist():
            if not name.lower().endswith(".csv"):
                continue
            raw = z.read(name)
            try:
                text = raw.decode("utf-16")
            except UnicodeDecodeError:
                text = raw.decode("utf-8", "replace")
            lines = list(csv.reader(io.StringIO(text), delimiter="\t"))
            if not lines:
                continue
            head = [h.strip().strip('"').lstrip("\ufeff") for h in lines[0]]
            at = {k: next((i for i, h in enumerate(head) if h == n), None)
                  for k, n in (("e", "要素ID"), ("l", "項目名"), ("c", "コンテキストID"), ("v", "値"))}
            if at["e"] is None or at["v"] is None:
                continue
            for r in lines[1:]:
                if len(r) > max(i for i in at.values() if i is not None):
                    yield tuple(r[at[k]].strip() if at[k] is not None else "" for k in "elcv")


def rows_from_csv_zip(blob: bytes) -> list[dict]:
    return [{"kind": k, "element": e, "label": lab, "context": c, "value": ED.html_to_text(v)}
            for e, lab, c, v in _csv_lines(blob) if (k := kind_of(e, lab))]


def names_from_csv_zip(blob: bytes) -> list[tuple[str, str]]:
    return list(dict.fromkeys((e, lab) for e, lab, _, _ in _csv_lines(blob)))


_TAG = re.compile(r"<((?:[\w-]+:)?(\w*(?:PurposeOfHolding|ImportantProposal|SecurityCodeOfIssuer)\w*))\b([^>]*)(?<!/)>(.*?)</\1\s*>", re.S)
_ANY_TAG = re.compile(r"<([\w-]+:\w+)\b[^>]*contextRef=", re.S)


def _xbrl_texts(blob: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.lower().endswith(".xbrl") and "auditdoc" not in n.lower()]


def rows_from_xbrl_zip(blob: bytes) -> list[dict]:
    out = []
    for text in _xbrl_texts(blob):
        for m in _TAG.finditer(text):
            ctx = re.search(r'contextRef="([^"]*)"', m.group(3))
            out.append({"kind": kind_of(m.group(1)), "element": m.group(1), "label": "", "context": ctx.group(1) if ctx else "",
                        "value": ED.html_to_text(m.group(4))})
    return out


def names_from_xbrl_zip(blob: bytes) -> list[tuple[str, str]]:
    return list(dict.fromkeys((m.group(1), "") for text in _xbrl_texts(blob) for m in _ANY_TAG.finditer(text)))


READ = {CSV_FORM: ("csv", rows_from_csv_zip, names_from_csv_zip), XBRL_FORM: ("xbrl", rows_from_xbrl_zip, names_from_xbrl_zip)}


def code5(raw) -> str:
    """証券コードの書き方（7203・７２０３・72030・130A）→ J-Quants の 5 桁。証券コードの形でなければ空。"""
    x = re.sub(r"\s", "", unicodedata.normalize("NFKC", str(raw))).upper()
    return x[:4] + "0" if re.fullmatch(r"[0-9][0-9A-Z][0-9][0-9A-Z]0?", x) else ""


# --------------------------------------------------------------------------- 置き場
def path(data) -> Path:
    return Path(data) / FILE


def load(data) -> list[dict]:
    """取った分（同じ書類は、最後に書いた行だけ）。途中で止まって半分だけ書かれた行は、読み飛ばす（次の取得で取り直す）。"""
    f, got = path(data), {}
    if f.exists():
        for line in f.read_text(encoding="utf-8").split("\n"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("docID"):
                got.pop(r["docID"], None)
                got[r["docID"]] = r
    return list(got.values())


def _append(data, rec: dict) -> None:
    f, line = path(data), (json.dumps(rec, ensure_ascii=False) + "\n").encode()
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "ab+") as h:
        if h.seek(0, os.SEEK_END) and (h.seek(-1, os.SEEK_END), h.read(1))[1] != b"\n":     # 前の行が途中で切れている
            line = b"\n" + line
        h.write(line)


def new_reports(data) -> pd.DataFrame:
    """W6 の一覧の中の、新しい大量保有報告書（変更・訂正・取り下げは除く。見分け方は W6 と同じ）。提出の順。"""
    t = W._table(Path(data) / W.F350, W.COLS_350)
    gone = set(t.loc[~t["withdrawalStatus"].str.strip().isin(["0", ""]), "docID"])
    t = t.drop_duplicates("docID")
    t = t[t["docDescription"].map(W.is_new_report).astype(bool) & ~t["docID"].isin(gone)]
    when = pd.to_datetime(t["submitDateTime"].str.slice(0, 16), errors="coerce")
    return t.assign(when=when)[when.notna()].sort_values(["when", "docID"], kind="stable").reset_index(drop=True)


def todo(data, today) -> pd.DataFrame:
    """これから取る届出（古い順）: 提出から 5 年の内で、まだ済んでいないもの。"""
    t = new_reports(data)
    done = {r["docID"] for r in load(data) if r["status"] in DONE}
    since = pd.Timestamp(today).normalize() - pd.DateOffset(years=W.KEEP_YEARS)
    return t[(t["when"] >= since) & ~t["docID"].isin(done)].reset_index(drop=True)


# --------------------------------------------------------------------------- 取得
def _answer(status: int, body: bytes) -> int:
    """応答の番号。EDINET は、断りも HTTP 200 で返すことがあるので、中の文も見る。"""
    if body[:2] == b"PK":
        return 200
    try:
        p = json.loads(body.decode("utf-8")) if body else {}
        inner = p.get("metadata", {}).get("status") if isinstance(p.get("metadata"), dict) else p.get("statusCode", p.get("StatusCode"))
        code = int(inner) if inner is not None else status
    except (ValueError, AttributeError, TypeError):
        code = status
    if code in (401, 403):
        raise ED.Stop(f"キーが通らない（状態 {code}）。./cfd edinet key で入れ直す")
    return code if code != 200 else 500                  # 200 なのに書類（zip）ではない


def _take(client: ED.Client, doc, codes: dict[str, str], first: int) -> tuple[dict, list[tuple[str, str]], int]:
    """1 件取る。先に first の形で聞き、欄が無ければ、もう一方の形でも聞く。返り値: 記録・項目の名前・次に先に聞く形。"""
    seen, names, rec = [], [], {"docID": doc.docID, "submitDateTime": doc.submitDateTime, "issuerEdinetCode": doc.issuerEdinetCode.strip(),
                                "status": "empty", "source": "", "code": "", "rows": []}
    for form in (first, CSV_FORM + XBRL_FORM - first):
        code, blob = client.document(doc.docID, form)
        code = _answer(code, blob)
        source, read, read_names = READ[form]
        try:
            rows, names = (read(blob), names or read_names(blob)) if code == 200 else ([], names)
        except zipfile.BadZipFile:                       # 途中で切れた書類
            rows, code = [], 500
        seen.append(code)
        if any(r["kind"] in ("purpose", "proposal") for r in rows):
            rec.update(status="ok", source=source, rows=[r for r in rows if r["kind"] != "code"],
                       code=next((c for r in rows if r["kind"] == "code" and (c := code5(r["value"]))), ""))
            first = form
            break
    if rec["status"] != "ok" and 200 not in seen:
        rec["status"] = "gone" if all(c == 404 for c in seen) else "bad"
    rec["code"] = rec["code"] or codes.get(rec["issuerEdinetCode"], "")
    rec["at"] = f"{pd.Timestamp.now(tz='Asia/Tokyo'):%Y-%m-%d %H:%M}"
    return rec, names, first


@contextmanager
def _alone_with_new_lists(data, client, today, log):
    """EDINET に行く仕事は、同時に 1 本だけ（./cfd edinet fetch と ./cfd wide --fetch-edinet の印の両方を見る。人の印は消さない）。
    はじめに、日ごとの一覧を、きのうの分まで足す（W6 の部品と置き場のまま。取れない日があっても、書類の取得は進める）。"""
    store, other = ED.Store(Path(data) / "edinet"), Path(data) / W.FLOCK
    if not store.lock():
        raise RuntimeError("EDINET の別の取得が動いている（./cfd edinet）。終わるのを待つ")
    try:
        try:
            W.fetch(Path(data), log=log, client=client, today=today, days=ED.fetch_days(today, W.KEEP_YEARS))
        except ED.Stop:
            raise
        except RuntimeError as e:
            log(f"  {e}")
        if not W._lock(other):
            raise RuntimeError("EDINET の別の取得が動いている（./cfd wide --fetch-edinet）。終わるのを待つ")
        try:
            yield
        finally:
            other.unlink(missing_ok=True)
    finally:
        store.unlock()


def _codes(data) -> dict[str, str]:
    """会社の EDINET の番号 → 証券コード（5 桁。後で見たほう）。"""
    t = W._table(Path(data) / W.FCODES, W.COLS_CODES).sort_values("seen_on", kind="stable")
    return {e.strip(): code5(s) for e, s in zip(t["edinetCode"], t["secCode"])}


def _run(data, client, docs: pd.DataFrame, log) -> tuple[dict, list[tuple[dict, list[tuple[str, str]]]]]:
    got, out, first, bad, codes = {"ok": 0, "empty": 0, "gone": 0, "bad": 0}, [], CSV_FORM, 0, _codes(data)
    for n, doc in enumerate(docs.itertuples(index=False), 1):
        rec, names, first = _take(client, doc, codes, first)
        _append(data, rec)
        got[rec["status"]] += 1
        out.append((rec, names))
        bad = bad + 1 if rec["status"] == "bad" else 0
        if bad >= MAX_BAD:
            raise ED.Stop(f"続けて {MAX_BAD} 件取れなかったので止めた（{rec['submitDateTime'][:10]} の分）。時間をおいて、同じコマンドで続きから")
        if n % 200 == 0:
            log(f"  届出 {n:,}/{len(docs):,} 件（{rec['submitDateTime'][:10]} の分まで。読めた {got['ok']:,}・欄が無い {got['empty']:,}・"
                f"見られない {got['gone']:,}・取れなかった {got['bad']:,}）")
    return got, out


def fetch(data, client: ED.Client, today, limit: int | None = None, log: Callable[[str], None] = print) -> dict:
    """まだ取っていない届出を、古い順に取る（続きから）。返り値: この回の数（読めた・欄が無い・見られない・取れなかった）と、残り。"""
    with _alone_with_new_lists(data, client, today, log):
        docs = todo(data, today)
        docs = docs if limit is None else docs.head(limit)
        log(f"これから取る届出 {len(docs):,} 件（1 件 {client.doc_interval:.0f} 秒。{len(docs) * client.doc_interval / 3600:.1f} 時間ほど）"
            if len(docs) else "もう取るものが無い")
        got, _ = _run(data, client, docs, log)
    return {**got, "left": len(todo(data, today))}


def check(data, client: ED.Client, today, log: Callable[[str], None] = print) -> list[str]:
    """はじめの確かめ: 古い・まん中・新しい届出を 2 件ずつ取って、項目の名前と、欄が見つかった数だけを出す（文は出さない）。取った分は残る。"""
    with _alone_with_new_lists(data, client, today, log):
        docs, before = todo(data, today), len(load(data))
        if before and not len(docs):
            return [f"確かめ: もう全部取れている（取った届出 {before:,} 件・残り 0 件）。続きは要らない"]
        pick = sorted({i for i in (0, 1, len(docs) // 2, len(docs) // 2 + 1, len(docs) - 2, len(docs) - 1) if 0 <= i < len(docs)})
        got, out = _run(data, client, docs.iloc[pick], log)
    L = [f"見た届出 {len(out)} 件: 読めた {got['ok']}・欄が無い {got['empty']}・見られない {got['gone']}・取れなかった {got['bad']}（文は出さない。名前と数だけ）",
         "", "| 要素の名前 | 項目の名前 | どの欄として読んだか | 見つかった届出 | 空でない届出 |", "|---|---|---|---|---|"]
    found, filled = Counter(), Counter()
    for rec, _ in out:
        found.update({(r["element"], r["label"], r["kind"]) for r in rec["rows"]})
        filled.update({(r["element"], r["label"], r["kind"]) for r in rec["rows"] if r["value"].strip()})
    L += [f"| {e} | {lab or '–'} | {NAMES[k]} | {n} | {filled[(e, lab, k)]} |" for (e, lab, k), n in found.items()]
    L += ["", f"- 相手の会社の証券コードが分かった届出: {sum(bool(rec['code']) for rec, _ in out)} 件"]
    for word, (rec, names) in zip(("いちばん古い", "いちばん新しい"), (out[0], out[-1]) if out else ()):
        L.append(f"- {word}届出（{rec['submitDateTime'][:10]}・{rec['source'] or '欄なし'}）の項目の名前 {len(names)} 個: "
                 + "、".join(lab or e for e, lab in names))
    kinds = {k for _, _, k in found}
    bad = [f"読めた届出が {got['ok']} 件"] * (not got["ok"]) + [f"欄が無い届出 {got['empty']} 件"] * bool(got["empty"])
    bad += [f"取れなかった届出 {got['bad']} 件"] * bool(got["bad"]) + [f"「{v}」の欄が見つからない" for k, v in NAMES.items() if k not in kinds]
    L += ["", f"⚠ 確かめ: {'・'.join(bad)}。続きは取らずに、この表を指令役に見せる" if bad
          else "確かめ: 2 つの欄とも見つかった。続きを取ってよい（./cfd edinet holdings）"]
    return L


# --------------------------------------------------------------------------- 様子（数だけ）
def months(data) -> pd.DataFrame:
    """月ごとの、新しい大量保有報告書の数（new）と、欄を読めた数（read）。"""
    t = new_reports(data)
    ok = {r["docID"] for r in load(data) if r["status"] == "ok"}
    m = t["when"].dt.strftime("%Y-%m")
    return pd.DataFrame({"new": m.value_counts(), "read": m[t["docID"].isin(ok)].value_counts()}).fillna(0).astype(int).sort_index()


def first_month(t: pd.DataFrame) -> pd.Period | None:
    """本文が、月の初めからそろっている、最初の月: 読めた割合が 95% 以上の、最初の月（後の月の穴では、始まりをずらさない。様子に出す）。"""
    whole = t.index[t["read"] >= WHOLE * t["new"]]
    return pd.Period(whole[0], "M") if len(whole) else None


def filings(data) -> pd.DataFrame:
    """検証（JM-31）が使う表。新しい大量保有報告書ごとの、出した日と時刻・相手の会社・欄を読めたか・2 つの欄の読み（読めなければ空）・買い取る人の届出か。文は入れない。"""
    cols, recs = ["SubDate", "SubTime", "Code", "Status", "Proposal", "Purpose", "Bid"], {r["docID"]: r for r in load(data)}
    if not recs or not (Path(data) / W.F350).exists():
        return pd.DataFrame(columns=cols, dtype=str)
    codes, rows = _codes(data), []
    for d in new_reports(data).itertuples(index=False):
        r = recs.get(d.docID, {"status": "", "code": "", "rows": []})
        read = [kind([x["value"] for x in r["rows"] if x["kind"] == k]) if r["status"] == "ok" else "" for k, kind in (("proposal", proposal_kind), ("purpose", purpose_kind))]
        bid = BID if is_bid([x["value"] for x in r["rows"]]) else ""
        rows.append((f"{d.when:%Y-%m-%d}", f"{d.when:%H:%M}", r["code"] or codes.get(d.issuerEdinetCode.strip(), ""), r["status"], *read, bid))
    return pd.DataFrame(rows, columns=cols, dtype=str)


def _lists(data, until) -> tuple[list[str], list[str]]:
    """見た一覧の日と、はじめの日から until までの平日のうち、まだ見ていない日（取れなかった日は、記録に残らない）。どちらも古い順。"""
    seen = set(W._table(Path(data) / W.FLISTED, W.COLS_LISTED, need=False)["date"])
    return sorted(seen), [d for x in (pd.bdate_range(min(seen), until) if seen else ()) if (d := f"{x:%Y-%m-%d}") not in seen]


def _few(days: list[str]) -> str:
    return "・".join(days[:5]) + (" ほか" if len(days) > 5 else "")


def gap(data, end: pd.Timestamp, today=None) -> str | None:
    """足りない分のことば（全部そろっていれば ""。まだ 1 件も取っていなければ None）。end ＝ 日足の最後の日。"""
    if not load(data) or not (Path(data) / W.F350).exists():
        return None
    many = len(todo(data, today if today is not None else pd.Timestamp.now(tz="Asia/Tokyo").tz_localize(None)))
    if many:
        return f"まだ取っていない届出が {many:,} 件ある（./cfd edinet holdings）"
    seen, hole = _lists(data, end)
    if not seen or pd.Timestamp(seen[-1]) < pd.Timestamp(end):
        return f"届出の一覧が {seen[-1] if seen else '–'} までしか無くて、日足の終わりに足りない（./cfd edinet holdings）"
    hole = [d for d in hole if d >= f"{first_month(months(data)) or ''}"]                              # 検証の始まりより前の抜けは、効かない
    return f"まだ見ていない届出の一覧が、日足の終わりまでに {len(hole):,} 日ある（{_few(hole)}。./cfd edinet holdings）" if hole else ""


def signs(recs: list[dict]) -> str:
    """読めた届出の、印の数の行。"""
    n = Counter()
    for r in recs:
        said = [(x["kind"], s) for x in r["rows"] for s in sentences(x["value"])]
        a, b = [s for k, s in said if k == "proposal" and not is_blank(s)], [s for k, s in said if k == "purpose" and KEY_WORD in s and not denied(s)]
        n.update({"①": bool(a), "②": bool(b), "どちらか": bool(a or b), "怪しい": bool(a or b) and all(any(w in s for w in DOUBT) for s in a + b)})
    return (f"印の数（2026-12-25 に固定した言葉の一覧で）: 届出 {len(recs):,} 件のうち、① {n['①']:,} 件・② {n['②']:,} 件・どちらか {n['どちらか']:,} 件。そのうち、「無い」に見える言葉（ない・なし・なく・せず・除く など）のある文だけで"
            f"印になった届出 {n['怪しい']:,} 件（読み違いかもしれない数。見るだけ）")


def blanks(data) -> str:
    """「重要提案行為等」の欄が空の届出の数を、様式ごと・年ごとに分けた行（見るだけ。特例の様式には、この欄が無い見込み。ふつうの様式で多い年があれば、読み方の誤りを疑う）。"""
    filled, t = {r["docID"]: any(x["kind"] == "proposal" and x["value"].strip() for x in r["rows"]) for r in load(data) if r["status"] == "ok"}, new_reports(data)
    t = t[t["docID"].isin(filled)]
    t = pd.DataFrame({"year": t["when"].dt.strftime("%Y"), "special": t["docDescription"].map(lambda x: "特例" in unicodedata.normalize("NFKC", x)).astype(bool),
                      "empty": [not filled[i] for i in t["docID"]]})
    count = lambda x: f"{int(x['empty'].sum()):,}/{len(x):,}"
    of = lambda x: f"{count(x)} 件" + (f"（{'・'.join(f'{y} {count(g)}' for y, g in x.groupby('year'))}）" if len(x) else "")
    return f"「重要提案行為等」の欄が空の届出: 特例の様式（名前に「特例」がある届出）{of(t[t['special']])}／ふつうの様式 {of(t[~t['special']])}"


def status_lines(data, today) -> list[str]:
    today, recs, left = pd.Timestamp(today), load(data), todo(data, today)
    n = Counter(r["status"] for r in recs)
    L = [f"取った届出 {len(recs):,} 件: 読めた {n['ok']:,}・欄が無い {n['empty']:,}・見られなくなっていた {n['gone']:,}・取れなかった {n['bad']:,}。"
         f"残り {len(left):,} 件" + (f"（3 秒に 1 件で {len(left) * ED.DOC_INTERVAL / 3600:.1f} 時間ほど。同じコマンドで続きから）" if len(left) else ""),
         f"会社の証券コードが分からない届出 {sum(r['status'] == 'ok' and not r['code'] for r in recs):,} 件"]
    seen, hole = _lists(data, today.normalize() - pd.Timedelta(days=1))
    L.insert(1, f"届出の一覧: {seen[0]}〜{seen[-1]} の平日を見た（きのうまでの平日で、まだ見ていない日" + (f"が {len(hole):,} 日: {_few(hole)}。同じコマンドで続きから）" if hole else "は無い）")
             if seen else "届出の一覧: まだ 1 日も見ていない（同じコマンドで）")
    t = months(data)
    if len(t):
        m = first_month(t)
        L.append("月ごとの割合（新しい大量保有報告書のうち、欄を読めた分）: いちばん古い 3 か月は "
                 + "、".join(f"{i} {r.read}/{r.new}" for i, r in zip(t.index[:3], t.head(3).itertuples())))
        L.append("本文がそろっている最初の月: " + (f"{m}（そこから今月まで {(pd.Period(today, 'M') - m).n + 1} か月）" if m is not None else "まだ無い")
                 + ("。取得が終わると変わる" if len(left) else ""))
        if m is not None:
            L.append(f"31 番の検証には {LEAST} か月が要る: 日足が {m + LEAST - 1} の終わりまであれば届く"
                     f"（{m} の後ろのほうまで、印のある届出が 1 件も無ければ、{m + LEAST} の終わりまで）")
            f = filings(data)
            f = f.loc[((f["Proposal"] == SIGN) | (f["Purpose"] == SIGN)) & (f["Code"] != "") & (f["SubDate"] >= f"{m}-01"), ["SubDate", "Code"]]     # 出た順
            head, soon = f.head(FIRST), f[f["SubDate"] <= f"{m}-{SOON}"]
            L.append(f"印のある届出の、早いほうから {FIRST} 件の日（会社の証券コードが分かるものだけ）: " + ("・".join(head["SubDate"]) or "まだ無い")
                     + (f"（ちがう会社で {head['Code'].nunique()} 社。{m}-{SOON} までの印は {len(soon):,} 件・{soon['Code'].nunique():,} 社）" if len(head) else ""))
        short = t[(t["read"] < WHOLE * t["new"]) & (t.index > str(m))] if m is not None and not len(left) else t.head(0)
        if len(short):
            L.append(f"⚠ その後で、読めた割合が {WHOLE:.0%} に届かない月: " + "、".join(f"{i}（{r.read}/{r.new}）" for i, r in zip(short.index, short.itertuples())))
        L += [signs([r for r in recs if r["status"] == "ok"]), blanks(data)] if n["ok"] else []
    return L
