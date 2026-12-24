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
WRITTEN = ["発行者の経営陣に対し、取締役の選任を提案する。", "株主提案を行う予定です。", "投資先の状況に応じて、重要提案行為等を行うことがある。",
           "状況に応じ重要提案行為等を行う可能性があります。", "経営への助言、重要提案行為を行うこと", "剰余金の配当に関する株主提案権の行使",
           "該当事項はありません。ただし、株主提案を行う。"]
PURPOSE = ["純投資及び状況に応じて重要提案行為等を行うこと",
           "投資一任契約に基づく純投資。状況に応じて重要提案行為等を行うことがある。経営権の取得を目的とするものではありません。",
           "助言ないし重要提案行為等を行うことがある", "重要提案行為等を行ないます", "中長期的な投資。必要に応じて、重要提案行為等を行う可能性がある。",
           "純投資及び重要提案行為等", "純投資 および 状 況 に応じ\n重要提案行為等 を 行うこと"]
NOT_PURPOSE = ["純投資", "政策投資", "重要提案行為等を行う予定はなく、純投資を目的とする。", "純投資（重要提案行為等を行うことは予定していません）",
               "重要提案行為等を行わず、純投資とする", "重要提案行為等を行うことを目的としておらず、純投資です。",
               "純投資であり、重要提案行為等を行わない。", "重要提案行為等を行うことは目的としない。",
               "純投資。なお、重要提案行為等を行う予定はございません。", "重要提案行為等に該当しない純投資", "重要提案行為等は行いません",
               "今は重要提案行為等の予定が無いが、行う可能性はある"]


@pytest.mark.parametrize("text", NOTHING)
def test_column_without_real_content_is_not_a_sign(text):
    assert not H.has_proposal(text)


@pytest.mark.parametrize("text", WRITTEN)
def test_column_with_real_content_is_a_sign(text):
    assert H.has_proposal(text)


@pytest.mark.parametrize("text", PURPOSE)
def test_purpose_that_mentions_proposals_is_a_sign(text):
    assert H.has_purpose(text)


@pytest.mark.parametrize("text", NOT_PURPOSE)
def test_purpose_with_denial_is_not_a_sign(text):
    assert not H.has_purpose(text)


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
            *((f"2022-01-{d:02d}", sign) for d in (20, 12, 27)), ("2022-01-31", {"purpose": "重要提案行為等を行うことがある"}), ("2022-02-01", sign), ("2022-02-02", sign)]
    recs = [_rec(f"d{i}", f"{day} 10:00", **more) for i, (day, more) in enumerate(days)]
    _list_files(tmp_path, [_doc(r["docID"], r["submitDateTime"], issuer="" if r["code"] == "" else "E1") for r in recs])
    _save(tmp_path, recs)
    line, = [x for x in H.status_lines(tmp_path, TODAY) if x.startswith("印のある届出")]
    assert line == "印のある届出の、早いほうから 5 件の日（会社の証券コードが分かるものだけ。言葉の一覧を直すと変わる）: 2022-01-12・2022-01-20・2022-01-27・2022-01-31・2022-02-01"
    _save(tmp_path, [r | {"rows": []} for r in recs])
    assert [x for x in H.status_lines(tmp_path, TODAY) if x.startswith("印のある届出")][0].endswith("）: まだ無い")


def test_without_a_complete_month_the_status_does_not_promise_any_date(tmp_path):
    _list_files(tmp_path, [_doc(f"d{i}", f"2022-01-{i % 28 + 1:02d} 10:00") for i in range(40)])
    _save(tmp_path, [_rec(f"d{i}", f"2022-01-{i % 28 + 1:02d} 10:00", status="ok" if i < 20 else "gone") for i in range(40)])
    text = "\n".join(H.status_lines(tmp_path, TODAY))
    assert "本文がそろっている最初の月: まだ無い" in text and "31 番の検証には" not in text and "印のある届出" not in text


def test_words_table_shows_short_frequent_wordings_and_keeps_the_rest_local(tmp_path):
    long = "作った長い文で、当社は発行者の経営陣に対して、いろいろな助言を行い、状況に応じて重要提案行為等を行うことがあります"
    no = "作った長い文で、現時点におきましては当該欄に書くことは特段ございません"      # 「該当」も「予定」も無い、長い打ち消し
    recs = [_rec(f"A{i}", "2024-01-05 10:00") for i in range(6)] + [_rec(f"B{i}", "2024-01-05 10:00", purpose=long, proposal=no) for i in range(5)]
    recs += [_rec("C", "2024-01-05 10:00", purpose="珍しい書き方で、重要提案行為等は考えていない", proposal="株主提案をします")]
    _save(tmp_path, recs)
    shown, local = H.words(tmp_path)
    text = "\n".join(shown)
    assert "| 6 | 書き込みなし | 該当事項なし |" in text
    assert "| 5 | 印 | …助言を行い、状況に応じて重要提案行為等を行うことがあります |" in text and long not in text   # 長い文は、言葉の前後と終わりだけ
    assert "| 5 | 実のある書き込み | 作った長い文で、現時点に…くことは特段ございません |" in text                 # 言葉が無ければ、頭と終わりだけ
    assert "珍しい" not in text and "株主提案をします" not in text                                      # 5 回に満たない言い方は、数だけ
    assert "珍しい書き方で、重要提案行為等は考えていない" in "\n".join(local) and "株主提案をします" in "\n".join(local)
    assert "印の数: 届出 12 件のうち、① 6 件・② 5 件・どちらか 6 件" in text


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


def test_command_checks_fetches_shows_status_and_words(tmp_path, capsys):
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
    assert "読めた 4" in capsys.readouterr().out
    path = mod.main([*base, "--words"])
    assert path.name == "holdings_words.md" and "印の数" in path.read_text(encoding="utf-8")
    local = path.with_name("holdings_words_local.txt").read_text(encoding="utf-8")
    assert "コミットしない" in local and "該当事項なし" in local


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
        mod.main([*base, "--status", "--words"])


def test_words_before_anything_was_fetched_says_so(tmp_path):
    _list_files(tmp_path, DOCS)
    with pytest.raises(SystemExit, match="まだ 1 件も"):
        _command().main(["holdings", "--root", str(tmp_path / "edinet"), "--out", str(tmp_path / "out"), "--today", "2026-12-26", "--words"])


# --------------------------------------------------------------------------- 検証が使う表（文は入れない）
def test_the_table_for_the_test_has_signs_but_no_sentences(tmp_path):
    _list_files(tmp_path, [*DOCS, _doc("D5", "2026-06-02 20:30", issuer="E2"), _doc("D6", "2026-06-03 09:00", issuer="E7")])
    write = "状況に応じて重要提案行為等を行うことがある。"
    _save(tmp_path, [_rec("D1", "2021-12-27 09:00", status="gone", code=""), _rec("D2", "2022-01-05 10:00", proposal="株主提案を行う"),
                     _rec("D3", "2024-03-05 15:00", purpose=write, code=""), _rec("D4", "2026-06-01 15:00", code="99840"), _rec("CHG", "2024-03-05 15:00", purpose=write)])
    t = H.filings(tmp_path)
    assert list(t.columns) == ["SubDate", "SubTime", "Code", "Status", "Proposal", "Purpose"] and (t.map(type) == str).all(axis=None)
    assert t.to_numpy().tolist() == [["2021-12-20", "10:00", "72030", "", "", ""], ["2021-12-27", "09:00", "72030", "gone", "", ""],
                                     ["2022-01-05", "10:00", "72030", "ok", H.SIGN, H.NONE], ["2024-03-05", "15:00", "72030", "ok", H.NONE, H.SIGN],
                                     ["2026-06-01", "15:00", "99840", "ok", H.NONE, H.NONE], ["2026-06-02", "20:30", "99840", "", "", ""], ["2026-06-03", "09:00", "", "", "", ""]]
    assert "提案" not in t.to_csv() and "投資" not in t.to_csv()


def test_each_column_is_read_as_a_sign_a_denial_or_nothing_written():
    plan, no_plan, nothing = "株主提案を行う。", "重要提案行為等を行う予定はありません。", "該当事項なし"
    assert [H.proposal_kind(x) for x in ([plan], [nothing, no_plan + plan], [no_plan], [nothing, no_plan], [nothing], [""], [])] == [
        H.SIGN, H.SIGN, H.DENIED, H.DENIED, H.NONE, H.NONE, H.NONE]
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


def test_the_table_is_empty_before_anything_was_fetched(tmp_path):
    assert len(H.filings(tmp_path)) == 0
    _list_files(tmp_path, DOCS)
    assert len(H.filings(tmp_path)) == 0                                             # 届出の一覧だけあって、文を 1 つも取っていない
