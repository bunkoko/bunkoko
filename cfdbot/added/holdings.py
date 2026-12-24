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
OFTEN, SHORT_TEXT, AROUND = 5, 24, 12               # 言い方の表に出すのは、5 回以上の言い方だけ。24 字より長い文は、言葉の前後と終わりの 12 字ずつ
DONE = ("ok", "empty", "gone")
KEY_WORD = "重要提案行為"
SIGN, DENIED, NONE = "印", "打ち消し", "書き込みなし"      # 検証（JM-31）が使う表での、2 つの欄の読み

# --------------------------------------------------------------------------- 言葉の決まり（2.4 の JM-31。固定する前に、EDINET の文を 1 回だけ見て直す）
DENIAL = ("ない", "無い", "ません", "なし", "無し", "行わず", "行なわず", "予定はなく", "予定なく", "目的とせず", "おらず")
NOT_DENIAL = (("ないし", ""), ("行ない", "行い"), ("行いません", "ません"))     # 「または」の意味・「行い」の別の書き方は、打ち消しに数えない
FILLER = ("該当する", "該当", "特記", "記載", "事項", "特に", "は", "が")
NOTHING = ("", "NA", "なし", "無し", "無", "ない", "無い", "ありません", "ございません", "しない", "しません")
_MARKS = re.compile(r"[、,.\/／・\-‐‑‒–—―ー−－─━_()（）「」【】\[\]:;*※~〜]")


def sentences(text) -> list[str]:
    """文字の幅をそろえ（NFKC）、空白と改行を取って、「。」で分ける。"""
    return [x for x in re.sub(r"\s", "", unicodedata.normalize("NFKC", str(text))).split("。") if x]


def denied(sentence: str) -> bool:
    for a, b in NOT_DENIAL:
        sentence = sentence.replace(a, b)
    return any(w in sentence for w in DENIAL)


def _nothing(sentence: str) -> bool:
    """（ア）「該当事項なし」の類。"""
    rest = _MARKS.sub("", sentence)
    for w in FILLER:
        rest = rest.replace(w, "")
    return rest in NOTHING


def is_blank(sentence: str) -> bool:
    """「重要提案行為等」の欄の文が、書き込みなしと同じか（（ア）「該当事項なし」の類・（イ）行わない、予定は無い、という文）。"""
    return _nothing(sentence) or ((KEY_WORD in sentence or "予定" in sentence) and denied(sentence))


def has_proposal(text) -> bool:
    """① 「重要提案行為等」の欄に、実のある書き込みがある。"""
    return any(not is_blank(x) for x in sentences(text))


def has_purpose(text) -> bool:
    """② 「保有目的」の欄に、「重要提案行為」の言葉があって、打ち消しではない文がある。"""
    return any(KEY_WORD in x and not denied(x) for x in sentences(text))


def proposal_kind(texts: list[str]) -> str:
    """1 つの届出の「重要提案行為等」の欄（持っている人ごとに 1 つ）の読み: 印 ①・打ち消しの文があるだけ・書き込みなし。"""
    said = [x for t in texts for x in sentences(t)]
    return NONE if all(map(_nothing, said)) else DENIED if all(map(is_blank, said)) else SIGN


def purpose_kind(texts: list[str]) -> str:
    """1 つの届出の「保有目的」の欄の読み: 印 ②・「重要提案行為」の言葉は打ち消しの文にだけある・言葉が無い。"""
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
    """検証（JM-31）が使う表。新しい大量保有報告書ごとの、出した日と時刻・相手の会社・欄を読めたか・2 つの欄の読み（読めなければ空）。文は入れない。"""
    cols, recs = ["SubDate", "SubTime", "Code", "Status", "Proposal", "Purpose"], {r["docID"]: r for r in load(data)}
    if not recs or not (Path(data) / W.F350).exists():
        return pd.DataFrame(columns=cols, dtype=str)
    codes, rows = _codes(data), []
    for d in new_reports(data).itertuples(index=False):
        r = recs.get(d.docID, {"status": "", "code": "", "rows": []})
        read = [kind([x["value"] for x in r["rows"] if x["kind"] == k]) if r["status"] == "ok" else "" for k, kind in (("proposal", proposal_kind), ("purpose", purpose_kind))]
        rows.append((f"{d.when:%Y-%m-%d}", f"{d.when:%H:%M}", r["code"] or codes.get(d.issuerEdinetCode.strip(), ""), r["status"], *read))
    return pd.DataFrame(rows, columns=cols, dtype=str)


def gap(data, end: pd.Timestamp, today=None) -> str | None:
    """足りない分のことば（全部そろっていれば ""。まだ 1 件も取っていなければ None）。end ＝ 日足の最後の日。"""
    if not load(data) or not (Path(data) / W.F350).exists():
        return None
    many = len(todo(data, today if today is not None else pd.Timestamp.now(tz="Asia/Tokyo").tz_localize(None)))
    if many:
        return f"まだ取っていない届出が {many:,} 件ある（./cfd edinet holdings）"
    seen = W._table(Path(data) / W.FLISTED, W.COLS_LISTED, need=False)["date"].max()
    short = pd.isna(seen) or pd.Timestamp(seen) < pd.Timestamp(end)
    return f"届出の一覧が {seen} までしか無くて、日足の終わりに足りない（./cfd edinet holdings）" if short else ""


def status_lines(data, today) -> list[str]:
    today, recs, left = pd.Timestamp(today), load(data), todo(data, today)
    n = Counter(r["status"] for r in recs)
    L = [f"取った届出 {len(recs):,} 件: 読めた {n['ok']:,}・欄が無い {n['empty']:,}・見られなくなっていた {n['gone']:,}・取れなかった {n['bad']:,}。"
         f"残り {len(left):,} 件" + (f"（3 秒に 1 件で {len(left) * ED.DOC_INTERVAL / 3600:.1f} 時間ほど。同じコマンドで続きから）" if len(left) else ""),
         f"会社の証券コードが分からない届出 {sum(r['status'] == 'ok' and not r['code'] for r in recs):,} 件"]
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
            days = f.loc[((f["Proposal"] == SIGN) | (f["Purpose"] == SIGN)) & (f["Code"] != "") & (f["SubDate"] >= f"{m}-01"), "SubDate"]           # 出た順
            L.append(f"印のある届出の、早いほうから {FIRST} 件の日（会社の証券コードが分かるものだけ。言葉の一覧を直すと変わる）: " + ("・".join(days.head(FIRST)) or "まだ無い"))
        short = t[(t["read"] < WHOLE * t["new"]) & (t.index > str(m))] if m is not None and not len(left) else t.head(0)
        if len(short):
            L.append(f"⚠ その後で、読めた割合が {WHOLE:.0%} に届かない月: " + "、".join(f"{i}（{r.read}/{r.new}）" for i, r in zip(short.index, short.itertuples())))
    return L


# --------------------------------------------------------------------------- 言い方の表（値動きを見る前に、1 回だけ見て、言葉の一覧を固定する）
def _piece(sentence: str) -> str:
    """表に出す形: 短い文はそのまま。長い文は「重要提案行為」の前後（無ければ、文の頭）と、打ち消しの出やすい文の終わりだけ。"""
    n, i = len(sentence), sentence.find(KEY_WORD)
    if n <= SHORT_TEXT:
        return sentence
    a, b = (0, AROUND) if i < 0 else (max(i - AROUND, 0), i + len(KEY_WORD) + AROUND)
    middle = sentence[a:] if b >= n - AROUND else f"{sentence[a:b]}…{sentence[-AROUND:]}"
    return ("…" if a else "") + middle


def words(data) -> tuple[list[str], list[str]]:
    """言い方の種類ごとの数。1 つ目 ＝ 文書に書いてよい表（よくある短い言い方と、数だけ）、2 つ目 ＝ 手元だけの一覧（全部の文。コミットしない）。"""
    recs = [r for r in load(data) if r["status"] == "ok"]
    column, purpose, signs = Counter(), Counter(), Counter()
    for r in recs:
        texts = {k: [x["value"] for x in r["rows"] if x["kind"] == k] for k in ("purpose", "proposal")}
        for t in texts["proposal"]:
            column.update(("書き込みなし" if is_blank(x) else "実のある書き込み", x) for x in sentences(t))
        for t in texts["purpose"]:
            purpose.update(("打ち消し" if denied(x) else "印", x) for x in sentences(t) if KEY_WORD in x)
        a, b = any(map(has_proposal, texts["proposal"])), any(map(has_purpose, texts["purpose"]))
        signs.update({"①": a, "②": b, "どちらか": a or b, "欄が空": not any(t.strip() for t in texts["proposal"]),
                      "言葉なし": not any(KEY_WORD in x for t in texts["purpose"] for x in sentences(t))})
    L = [f"印の数: 届出 {len(recs):,} 件のうち、① {signs['①']:,} 件・② {signs['②']:,} 件・どちらか {signs['どちらか']:,} 件",
         f"「重要提案行為等」の欄が空の届出 {signs['欄が空']:,} 件・「保有目的」に「{KEY_WORD}」の言葉が無い届出 {signs['言葉なし']:,} 件"]
    local = ["手元だけの一覧（公開された届出の文。コミットしない）"]
    for title, table in (("①「重要提案行為等」の欄の文", column), (f"②「保有目的」の欄の、「{KEY_WORD}」の言葉がある文", purpose)):
        shown, rest = Counter(), Counter()
        for (kind, x), n in table.items():
            shown[(kind, _piece(x))] += n
        L += ["", f"{title}（{OFTEN} 回以上出てきた言い方だけ。{SHORT_TEXT} 字より長い文は、言葉の前後と終わりの {AROUND} 字ずつ）", "", "| 数 | 読み方 | 言い方 |", "|---|---|---|"]
        for (kind, p), n in shown.most_common():
            if n >= OFTEN:
                L.append(f"| {n:,} | {kind} | {p.replace('|', '／')} |")
            else:
                rest[kind] += n
        L.append("- ほかの言い方（表に出さない分）: " + ("、".join(f"{k} {n:,}" for k, n in sorted(rest.items())) or "無し"))
        local += ["", title, *(f"{n:,}\t{kind}\t{x}" for (kind, x), n in sorted(table.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1])))]
    return L, local
