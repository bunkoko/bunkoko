"""e-Stat のファイル（CSV・xlsx・xls）から点を読む（src/koten/stats/files.py）。"""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

import openpyxl
import pytest
import xlwt

from koten.stats.files import cells, file_points, read_grid
from koten.stats.series import Series, SeriesError, segments

FETCHED = "2026-11-27T00:00:00+09:00"


def make_series(parts: list[dict], period_kind: str = "年") -> Series:
    return Series(
        series_id="t_file",
        themes=("孤独",),
        label="テスト",
        unit="％",
        survey="調査",
        publisher="省",
        source_kind="estat_file",
        period_kind=period_kind,
        selector={"parts": parts},
        table_title="",
        url="",
        latest_known="",
        breaks=(),
        joins=(),
        trend="",
        trend_from="",
        trend_to="",
        trend_note="",
        status="draft",
        checked_by="",
        checked_at="",
        checked_sha="",
        where="",
        note="",
    )


def part(**kw) -> dict:
    base = {"statInfId": "000001", "fileKind": "0", "updated": "2026-01-01", "sheet": ""}
    base.update(kw)
    return base


def fetch_local(*paths: Path):
    """呼ばれた順に、決めたファイルを返す fetch。"""
    it = iter(paths)
    calls: list[tuple[str, str]] = []

    def fetch(url: str, rel: str):
        calls.append((url, rel))
        return next(it), FETCHED

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


def write_xlsx(path: Path, rows: list[list], sheet: str = "表1", fmts: dict | None = None) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for r in rows:
        ws.append(r)
    for ref, f in (fmts or {}).items():
        ws[ref].number_format = f
    wb.save(path)
    return path


def write_xls(
    path: Path,
    rows: list[list],
    sheet: str = "表1",
    fmts: dict | None = None,
    merges: list[tuple[int, int, int, int]] | None = None,
) -> Path:
    """xlwt で .xls を書く。fmts は {"B2": 書式}。merges は (行1, 行2, 列1, 列2)（0 始まり）。
    "#N/A" の文字は Excel のエラーのセルにする。"""
    wb = xlwt.Workbook()
    ws = wb.add_sheet(sheet)
    fmts = fmts or {}
    covered = {
        (r, c)
        for r1, r2, c1, c2 in merges or []
        for r in range(r1, r2 + 1)
        for c in range(c1, c2 + 1)
    }
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if (r, c) in covered:
                continue
            ref = f"{chr(65 + c)}{r + 1}"
            style = xlwt.easyxf(num_format_str=fmts.get(ref, "General"))
            if v is None:
                continue
            if v == "#N/A":
                ws.row(r).set_cell_error(c, "#N/A!", style)  # xlwt の名前。読むと #N/A
            elif isinstance(v, dt.date):
                ws.write(r, c, v, xlwt.easyxf(num_format_str="yyyy/mm/dd"))
            else:
                ws.write(r, c, v, style)
    for r1, r2, c1, c2 in merges or []:
        ws.write_merge(r1, r2, c1, c2, rows[r1][c1])
    wb.save(str(path))
    return path


CSV_ROWS = [
    ["表題", "", "", ""],
    ["", "2021年", "2022年", "2023年"],
    ["孤独感が　ある人", "39.5", "40.0", "40.1"],
]


def write_csv(path: Path, rows: list[list[str]], enc: str) -> Path:
    path.write_bytes("\n".join(",".join(r) for r in rows).encode(enc))
    return path


def test_csv_cp932_and_utf8sig(tmp_path):
    s = make_series([part(values="B3:D3", periods_cells="B2:D2", label_cells=["A3"])])
    a = write_csv(tmp_path / "a.bin", CSV_ROWS, "cp932")
    b = write_csv(tmp_path / "b.bin", CSV_ROWS, "utf-8-sig")
    pa = file_points(s, fetch_local(a))
    pb = file_points(s, fetch_local(b))
    key = lambda ps: [(p.period, p.value, p.mark, p.src_label) for p in ps]  # noqa: E731
    assert (
        key(pa)
        == key(pb)
        == [
            ("2021", "39.5", "", "孤独感が ある人"),
            ("2022", "40.0", "", "孤独感が ある人"),
            ("2023", "40.1", "", "孤独感が ある人"),
        ]
    )
    assert pa[0].fetched_at == FETCHED
    assert pa[0].src_sha == hashlib.sha256(a.read_bytes()).hexdigest()
    assert pa[0].part == "0" and pa[0].series_id == "t_file"


def test_fetch_gets_url_and_rel_path(tmp_path):
    s = make_series([part(statInfId="0003", fileKind="1", values="B3:B3", periods=["2021"])])
    f = fetch_local(write_csv(tmp_path / "a", CSV_ROWS, "utf-8-sig"))
    file_points(s, f)
    assert f.calls == [
        (
            "https://www.e-stat.go.jp/stat-search/file-download?statInfId=0003&fileKind=1",
            "files/0003_1",
        )
    ]


def test_xlsx_row_range_with_marks(tmp_path):
    x = write_xlsx(
        tmp_path / "a.bin",
        [[], [], ["", 2021, 2022, 2023], [], ["x", 39.5, "-", 40.1]],
    )
    s = make_series([part(sheet="表1", values="B5:D5", periods_cells="B3:D3")])
    pts = file_points(s, fetch_local(x))
    assert [(p.period, p.value, p.mark) for p in pts] == [
        ("2021", "39.5", ""),
        ("2022", "", "-"),
        ("2023", "40.1", ""),
    ]


def test_xlsx_number_format_decimals_and_integers(tmp_path):
    x = write_xlsx(
        tmp_path / "a.bin",
        [["", 2021, 2022, 2023], ["x", 40, 40, 1234]],
        fmts={"B2": "0.0", "C2": "#,##0.0", "D2": "General"},
    )
    s = make_series([part(sheet="表1", values="B2:D2", periods_cells="B1:D1")])
    assert [p.value for p in file_points(s, fetch_local(x))] == ["40.0", "40.0", "1234"]


def test_empty_cell_skipped(tmp_path):
    x = write_xlsx(tmp_path / "a.bin", [["", 2021, 2022], ["x", 1.5, None]])
    s = make_series([part(sheet="表1", values="B2:C2", periods_cells="B1:C1")])
    assert [p.period for p in file_points(s, fetch_local(x))] == ["2021"]


def test_column_range_and_multi_letter_columns(tmp_path):
    x = write_xlsx(tmp_path / "a.bin", [[2021, 1.5], [2022, 2.5]])
    s = make_series([part(sheet="表1", values="B1:B2", periods_cells="A1:A2")])
    assert [(p.period, p.value) for p in file_points(s, fetch_local(x))] == [
        ("2021", "1.5"),
        ("2022", "2.5"),
    ]
    wide = [[""] * 26 + ["AA", "AB"], [""] * 26 + ["7", "8"]]
    g = read_grid(write_xlsx(tmp_path / "w.bin", wide), "表1")
    assert cells(g, "AA1:AB1") == ["AA", "AB"]
    assert cells(g, "AA2") == ["7"]


def test_xls_signature_with_junk_is_refused(tmp_path):
    p = tmp_path / "a.bin"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 20)
    with pytest.raises(SeriesError, match=r"Excel（\.xls）として開けない"):
        read_grid(p, "表1")


def test_csv_with_sheet_refused(tmp_path):
    p = write_csv(tmp_path / "a", CSV_ROWS, "utf-8-sig")
    with pytest.raises(SeriesError, match="sheet"):
        read_grid(p, "表1")


def test_unknown_sheet_lists_available(tmp_path):
    x = write_xlsx(tmp_path / "a.bin", [[1]], sheet="表1")
    with pytest.raises(SeriesError, match="表1"):
        read_grid(x, "無い")


def test_two_dimensional_range_refused():
    with pytest.raises(SeriesError):
        cells([["1", "2"], ["3", "4"]], "A1:B2")


def test_cells_outside_grid_are_empty():
    assert cells([["1"]], "A1:C1") == ["1", "", ""]
    assert cells([["1"]], "Z9") == [""]


def test_grid_rows_are_padded(tmp_path):
    g = read_grid(write_csv(tmp_path / "a", [["a"], ["b", "c", "d"]], "utf-8-sig"), "")
    assert [len(r) for r in g] == [3, 3]


def test_period_kind_mismatch(tmp_path):
    p = write_csv(tmp_path / "a", [["", "2021年度"], ["x", "1"]], "utf-8-sig")
    s = make_series([part(values="B2:B2", periods_cells="B1:B1")], period_kind="年")
    with pytest.raises(SeriesError):
        file_points(s, fetch_local(p))


def test_count_mismatch(tmp_path):
    p = write_csv(tmp_path / "a", CSV_ROWS, "utf-8-sig")
    s = make_series([part(values="B3:D3", periods=["2021", "2022"])])
    with pytest.raises(SeriesError, match="数"):
        file_points(s, fetch_local(p))


def test_periods_cells_that_do_not_line_up_are_refused_before_any_fetch():
    s = make_series([part(values="B3:D3", periods_cells="B2:C2")])
    with pytest.raises(SeriesError, match="1 番目の part の periods_cells.*並んでいない"):
        file_points(s, lambda url, rel: pytest.fail("取りに行かない"))


def test_wareki_period_cells_and_average(tmp_path):
    p = write_csv(tmp_path / "a", [["", "令和3年", "令和4年平均"], ["x", "1", "2"]], "utf-8-sig")
    s = make_series([part(values="B2:C2", periods_cells="B1:C1")])
    assert [p.period for p in file_points(s, fetch_local(p))] == ["2021", "2022"]


def test_periods_list_must_be_four_digits(tmp_path):
    p = write_csv(tmp_path / "a", CSV_ROWS, "utf-8-sig")
    s = make_series([part(values="B3:C3", periods=["2021", "22"])])
    with pytest.raises(SeriesError):
        file_points(s, fetch_local(p))


def two_parts(tmp_path, label2="孤独を感じる人", year2="2022"):
    f1 = write_csv(tmp_path / "f1", [["", "2021"], ["孤独感が　ある人", "39.5"]], "utf-8-sig")
    f2 = write_csv(tmp_path / "f2", [["", year2], [label2, "40.1"]], "utf-8-sig")
    s = make_series(
        [
            part(statInfId="1", values="B2:B2", periods_cells="B1:B1", label_cells=["A2"]),
            part(statInfId="2", values="B2:B2", periods_cells="B1:B1", label_cells=["A2"]),
        ]
    )
    return s, fetch_local(f1, f2)


def test_two_parts_with_different_label_text_make_a_break(tmp_path):
    s, f = two_parts(tmp_path)
    pts = file_points(s, f)
    assert [p.part for p in pts] == ["0", "1"]
    assert segments(s, pts) == {"2021": 0, "2022": 1}


def test_two_parts_differing_only_in_whitespace_stay_in_one_segment(tmp_path):
    s, f = two_parts(tmp_path, label2="孤独感がある人")
    pts = file_points(s, f)
    assert segments(s, pts) == {"2021": 0, "2022": 0}


def test_overlapping_years_between_parts_is_refused(tmp_path):
    s, f = two_parts(tmp_path, year2="2021")
    with pytest.raises(SeriesError, match="2021"):
        file_points(s, f)


def test_label_cells_unit_and_sorted(tmp_path):
    rows = [["", "2023", "2021"], ["ラベル", "1", "2"], ["％", "", ""]]
    p = write_csv(tmp_path / "a", rows, "utf-8-sig")
    s = make_series(
        [
            part(
                values="B2:C2",
                periods_cells="B1:C1",
                label_cells=["A2", "A9", "B3"],
                unit_cell="A3",
            )
        ]
    )
    pts = file_points(s, fetch_local(p))
    assert [x.period for x in pts] == ["2021", "2023"]
    assert pts[0].src_label == "ラベル" and pts[0].src_unit == "％"


# --- 修正 1 回目 ---------------------------------------------------------------


def _one(tmp_path, rows, fmts=None, values="B2:B2", periods_cells="B1:B1", **kw):
    x = write_xlsx(tmp_path / "a.bin", rows, fmts=fmts)
    s = make_series([part(sheet="表1", values=values, periods_cells=periods_cells, **kw)])
    return file_points(s, fetch_local(x))


def test_percent_format_renders_as_displayed(tmp_path):
    rows = [["", 2021, 2022, 2023], ["x", 0.395, 0.4, 0.1 + 0.2]]
    pts = _one(
        tmp_path,
        rows,
        values="B2:D2",
        periods_cells="B1:D1",
        fmts={"B2": "0.0%", "C2": "0%", "D2": "0.0%"},
    )
    assert [p.value for p in pts] == ["39.5", "40", "30.0"]


def test_general_non_integral_number(tmp_path):
    pts = _one(tmp_path, [["", 2021], ["x", 39.5]])
    assert pts[0].value == "39.5"


def test_bool_and_date_value_cells_refused(tmp_path):
    import datetime

    with pytest.raises(SeriesError, match="真偽値"):
        _one(tmp_path, [["", 2021], ["x", True]])
    with pytest.raises(SeriesError, match="日付"):
        _one(tmp_path, [["", 2021], ["x", datetime.datetime(2021, 1, 1)]])


def test_date_period_cell_refused(tmp_path):
    import datetime

    with pytest.raises(SeriesError, match="年の欄が日付"):
        rows = [[datetime.datetime(2021, 1, 1)], [1.5]]
        _one(tmp_path, rows, values="A2:A2", periods_cells="A1:A1")


def test_csv_error_and_undecodable_name_the_part(tmp_path):
    s = make_series([part(values="B2:B2", periods_cells="B1:B1")])
    bad = tmp_path / "bad"
    bad.write_bytes(b"\x81\x20\xff\xfe\x80\n")  # utf-8 でも cp932 でも読めない
    with pytest.raises(SeriesError, match="1 番目の part"):
        file_points(s, fetch_local(bad))
    big = tmp_path / "big"
    big.write_text('a,"' + "x" * 200000 + "\n", encoding="utf-8")  # 閉じない引用＋巨大な欄
    with pytest.raises(SeriesError):
        file_points(s, fetch_local(big))


@pytest.mark.parametrize("key", ["statInfId", "fileKind", "values", "periods_cells"])
def test_missing_required_key_is_series_error(tmp_path, key):
    spec = part(values="B2:B2", periods_cells="B1:B1")
    spec.pop(key, None)
    s = make_series([spec])
    p = write_csv(tmp_path / "a", CSV_ROWS, "utf-8-sig")
    with pytest.raises(SeriesError, match=f"1 番目の part.*{key}|1 番目の part.*periods"):
        file_points(s, fetch_local(p))


def test_human_messages_count_parts_from_one(tmp_path):
    s, f = two_parts(tmp_path, year2="2021")
    with pytest.raises(SeriesError, match="1 番目と 2 番目の part"):
        file_points(s, f)


def test_bom_with_ragged_rows(tmp_path):
    p = tmp_path / "a"
    p.write_bytes("﻿,2021,2022\nx,1.5\n".encode())
    s = make_series([part(values="B2:C2", periods_cells="B1:C1")])
    assert [(x.period, x.value) for x in file_points(s, fetch_local(p))] == [("2021", "1.5")]


def test_part_ids_must_be_digits_before_any_fetch():
    s = make_series([part(statInfId="../etc", fileKind="0", values="B3:B3", periods=["2021"])])
    calls = []
    with pytest.raises(SeriesError, match="半角の数字だけ"):
        file_points(s, lambda url, rel: calls.append(rel))
    assert calls == []


# --- 最後の見直しの直し：部分の欄の型・ファイルでない応答（R30・F7） -------------------------


@pytest.mark.parametrize(
    "key,bad",
    [
        ("label_cells", None), ("label_cells", [3]), ("label_cells", "A3"), ("values", None),
        ("values", ["B2:C2"]), ("values", 5), ("periods_cells", ["B1:C1"]), ("periods_cells", 5),
        ("unit_cell", 5), ("unit_cell", None), ("sheet", None), ("statInfId", 1),
    ],
)  # fmt: skip
def test_wrong_types_are_series_errors_before_any_fetch(key, bad):
    spec = part(values="B2:C2", periods_cells="B1:C1", label_cells=["A2"]) | {key: bad}
    with pytest.raises(SeriesError, match=f"1 番目の part.*{key}"):
        file_points(make_series([spec]), lambda url, rel: pytest.fail("取りに行かない"))


@pytest.mark.parametrize("bad", [2021, [2021], None])
def test_explicit_periods_of_the_wrong_type_are_series_errors(bad):
    spec = part(values="B2:B2", periods=bad)
    with pytest.raises(SeriesError, match="1 番目の part.*periods"):
        file_points(make_series([spec]), lambda url, rel: pytest.fail("取りに行かない"))


@pytest.mark.parametrize("parts", [None, "x", 5])
def test_parts_that_are_not_a_list_are_a_series_error(parts):
    s = make_series([])
    s = Series(**{**s.__dict__, "selector": {"parts": parts}})
    with pytest.raises(SeriesError, match="parts"):
        file_points(s, lambda url, rel: pytest.fail("取りに行かない"))


@pytest.mark.parametrize(
    "body,why",
    [
        (b"<!DOCTYPE html><html><body>maintenance</body></html>", "HTML"),
        (b"\xef\xbb\xbf  <html lang='ja'>x</html>", "HTML"),
        (b"%PDF-1.7 ...", "PDF"),
        (b"\x00\x01\x02binary", "中身の分からない"),
        (b"", "空"),
    ],
)  # fmt: skip
def test_bodies_that_are_not_csv_or_xlsx_are_refused(tmp_path, body, why):
    from koten.stats.files import file_problem

    assert why in (file_problem(body) or "")
    p = tmp_path / "a"
    p.write_bytes(body)
    with pytest.raises(SeriesError, match=why):
        read_grid(p, "")


def test_csv_and_xlsx_bodies_pass_the_check(tmp_path):
    from koten.stats.files import file_problem

    csv_p = write_csv(tmp_path / "a", CSV_ROWS, "cp932")
    x = write_xlsx(tmp_path / "b.bin", [[1]])
    assert file_problem(csv_p.read_bytes()) is None and file_problem(x.read_bytes()) is None
    assert file_problem("<参考>,2021\nx,1\n".encode()) is None  # 「<」で始まる見出しの CSV


# --- xlsx の数を、Excel が見せるとおりに（R31） ------------------------------------------------


def _render(value, fmt):
    from koten.stats.files import _render_number

    return _render_number(value, fmt)


ACCOUNTING = '_ * #,##0_ ;_ * \\-#,##0_ ;_ * "-"_ ;_ @_ '
ACCOUNTING_2 = '_ * #,##0.00_ ;_ * \\-#,##0.00_ ;_ * "-"??_ ;_ @_ '


@pytest.mark.parametrize(
    "value,fmt,want",
    [
        # 0 の区画が文字だけ：その文字（印になる。0 にしない）
        (0, '#,##0;"△"#,##0;"-"', "-"),
        (0, '0.0%;"△"0.0%;"-"', "-"),
        (0, '#,##0;"▲ "#,##0;"―"', "―"),
        (0, '#,##0;-#,##0;"－"', "－"),
        (0, '#,##0.0;-#,##0.0;"…"', "…"),
        (0.0, ACCOUNTING, "-"),
        (0, ACCOUNTING_2, "-"),
        (0, "#,##0;-#,##0;", ""),  # 0 の区画が空：Excel は何も出さない（点にしない）
        # 0 の区画に数の桁があれば、数
        (0, "0.0;-0.0;0.0", "0.0"),
        (0, "0.0", "0.0"),
        (0, "General", "0"),
        (0.0001, '#,##0;-#,##0;"-"', "0"),  # 0 ではない
        # 正・負の区画の小数の桁は、その区画から
        (5, '#,##0;"△"#,##0;"-"', "5"),
        (-1.5, '0.0;"△"0.0;"-"', "-1.5"),
        (-1.25, '0.0;"△"0.00', "-1.25"),
        (1.25, '0.0;"△"0.00', "1.3"),
        (-2.5, "0", "-3"),
        # 四捨五入は 0 から遠いほうへ（Excel）
        (0.25, "0.0", "0.3"),
        (-0.25, "0.0", "-0.3"),
        (8.85, "0.0", "8.9"),
        (39.5, "0", "40"),
        (2.5, "0", "3"),
        (1234.56, "#,##0", "1235"),
        (1.005, "0.00", "1.01"),
        (-0.04, "0.0", "0.0"),
        # 数の部分の終わりのカンマ1つごとに 1000 で割る
        (1234567, "#,##0.0,", "1234.6"),
        (1234567890, "#,##0,,", "1235"),
        (1500, "0,", "2"),
        (1234567, '#,##0,"千人"', "1235"),
        # パーセントは 100 倍
        (0.395, "0.0%", "39.5"),
        (0.4, "0%", "40"),
        (0.1 + 0.2, "0.0%", "30.0"),
        # 引用の文字・\x・[..] は数に入れない
        (39.45, '0.0"人"', "39.5"),
        (39.45, "[Red]0.0", "39.5"),
        (39.45, "0.0\\人", "39.5"),
        (1234.5, "[$-411]#,##0", "1235"),
        (78.85, "#,##0.0_ ", "78.9"),
        (-78.85, '#,##0.0_ ;[Red]\\-#,##0.0\\ ', "-78.9"),
        # 文字だけの区画は、正・負でもその文字
        (12, '"x";"x";"x"', "x"),
        # 「#」だけの書式の 0 は空（Excel は何も出さない）
        (0, "#,###", ""),
        # 決まりの外の書式は General の見せ方
        (12345, "0.00E+00", "12345"),
        (1.5, "# ?/?", "1.5"),
        (39.45, "[>=100]0;0.0", "39.45"),
        (39.5, "@", "39.5"),
        (39.5, "General", "39.5"),
        (40, "General", "40"),
        (0.1 + 0.2, "General", "0.3"),  # float の誤差を出さない
        (39.449999999999996, "0.0", "39.5"),
        (0.39449999999999996, "0.0%", "39.5"),
        (1.5e40, "#,##0", "15000000000000000000000000000000000000000"),  # 桁があふれない
    ],
)  # fmt: skip
def test_numbers_render_as_excel_shows_them(value, fmt, want):
    assert _render(value, fmt) == want


def _patch_values(path: Path, real: dict[str, str]) -> Path:
    """保存した xlsx の <v> の文字を差し替える（openpyxl は短い形で書くため）。"""
    import zipfile

    src = zipfile.ZipFile(path)
    items = {n: src.read(n) for n in src.namelist()}
    src.close()
    xml = items["xl/worksheets/sheet1.xml"].decode()
    for short, long in real.items():
        xml = xml.replace(f"<v>{short}</v>", f"<v>{long}</v>")
    items["xl/worksheets/sheet1.xml"] = xml.encode()
    with zipfile.ZipFile(path, "w") as z:
        for n, b in items.items():
            z.writestr(n, b)
    return path


def test_float_noise_in_the_file_is_removed(tmp_path):
    x = write_xlsx(
        tmp_path / "a.bin",
        [["", 2021, 2022, 2023], ["x", 0.3, 39.45, 0.3945]],
        fmts={"B2": "General", "C2": "0.0", "D2": "0.0%"},
    )
    _patch_values(
        x, {"0.3": "0.30000000000000004", "39.45": "39.449999999999996",
            "0.3945": "0.39449999999999996"},
    )  # fmt: skip
    s = make_series([part(sheet="表1", values="B2:D2", periods_cells="B1:D1")])
    assert [p.value for p in file_points(s, fetch_local(x))] == ["0.3", "39.5", "39.5"]


def test_a_zero_shown_as_a_dash_is_a_mark_in_the_grid_points_and_trend(tmp_path):
    from dataclasses import replace

    from koten.stats.series import verify_trend

    dash = '#,##0;"△"#,##0;"-"'
    x = write_xlsx(
        tmp_path / "a.bin",
        [["", 2019, 2020, 2021, 2022], ["x", 0, 120, 340, 560]],
        fmts={f"{c}2": dash for c in "BCDE"},
    )
    assert read_grid(x, "表1")[1] == ["x", "-", "120", "340", "560"]
    s = make_series([part(sheet="表1", values="B2:E2", periods_cells="B1:E1")])
    pts = file_points(s, fetch_local(x))
    assert [(p.period, p.value, p.mark) for p in pts][0] == ("2019", "", "-")
    trend = replace(s, trend="増加", trend_from="2019", trend_to="2022", trend_note="n")
    ok, why = verify_trend(trend, pts)
    assert not ok and "2019" in why


def test_period_cells_with_footnote_marks_and_line_breaks(tmp_path):
    p = tmp_path / "a"
    p.write_text(',2010 1),平成23年 1),"2013年\n(平成25年)",2014年※\nx,1,2,3,4\n', "utf-8")
    s = make_series([part(values="B2:E2", periods_cells="B1:E1")])
    assert [x.period for x in file_points(s, fetch_local(p))] == ["2010", "2011", "2013", "2014"]


# --- .xls（R38） ----------------------------------------------------------------------


def _xls_grid(tmp_path, rows, fmts=None, merges=None):
    return read_grid(write_xls(tmp_path / "a.bin", rows, fmts=fmts, merges=merges), "表1")


def test_xls_reads_text_numbers_and_empty_cells(tmp_path):
    g = _xls_grid(tmp_path, [["", 2021, 2022], [" ラベル ", 1.5, None], [60.0, "x", ""]])
    assert g == [["", "2021", "2022"], ["ラベル", "1.5", ""], ["60", "x", ""]]


@pytest.mark.parametrize(
    "value,fmt,want",
    [
        (39.449999999999996, "0.0", "39.5"),
        (0, '0.0;-0.0;"-"', "-"),
        (12345, "#,##0,", "12"),
        (0.395, "0.0%", "39.5"),
        (60.0, "General", "60"),
        (-2.5, "0", "-3"),
    ],
)
def test_xls_number_formats_render_as_displayed(tmp_path, value, fmt, want):
    g = _xls_grid(tmp_path, [[value]], fmts={"A1": fmt})
    assert g == [[want]]


def test_xls_percent_renders_like_xlsx(tmp_path):
    g = _xls_grid(tmp_path, [[0.395]], fmts={"A1": "0.0%"})
    assert g == [[_render(0.395, "0.0%")]]


def test_xls_merged_cell_only_top_left_holds_the_value(tmp_path):
    g = _xls_grid(tmp_path, [["合計", None, None], [1, 2, 3]], merges=[(0, 0, 0, 2)])
    assert g[0] == ["合計", "", ""] and g[1] == ["1", "2", "3"]


def test_xls_bool_date_and_error_cells_are_refused(tmp_path):
    x = write_xls(tmp_path / "a.bin", [["", 2021, 2022], ["x", True, 2.0]])
    with pytest.raises(SeriesError, match="真偽値"):
        file_points(
            make_series([part(sheet="表1", values="B2:C2", periods_cells="B1:C1")]), fetch_local(x)
        )
    d = write_xls(tmp_path / "d.bin", [["", 2021], ["x", dt.date(2021, 1, 2)]])
    with pytest.raises(SeriesError, match="日付"):
        file_points(
            make_series([part(sheet="表1", values="B2:B2", periods_cells="B1:B1")]), fetch_local(d)
        )
    e = write_xls(tmp_path / "e.bin", [["", 2021], ["x", "#N/A"]])
    with pytest.raises(SeriesError, match=r"値のセルが Excel のエラー（#N/A）。数のセルを指す"):
        file_points(
            make_series([part(sheet="表1", values="B2:B2", periods_cells="B1:B1")]), fetch_local(e)
        )
    f = write_xls(tmp_path / "f.bin", [["#N/A", 1], ["x", 2]])
    with pytest.raises(SeriesError, match=r"年の欄が Excel のエラー（#N/A）"):
        file_points(
            make_series([part(sheet="表1", values="A2:A2", periods_cells="A1:A1")]), fetch_local(f)
        )


def test_xls_sheet_rules(tmp_path):
    x = write_xls(tmp_path / "a.bin", [[1]], sheet="表1")
    with pytest.raises(SeriesError, match=r"シート '無い' が無い。あるシート：'表1'"):
        read_grid(x, "無い")
    with pytest.raises(SeriesError, match=r"\.xls は sheet（シートの名前）が要る"):
        read_grid(x, "")


def test_xls_file_problem(tmp_path):
    from koten.stats.files import file_problem

    x = write_xls(tmp_path / "a.bin", [[1]])
    assert file_problem(x.read_bytes()) is None
    why = file_problem(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"junk" * 50)
    assert why and "Excel（.xls）として開けない" in why


def test_xls_and_xlsx_give_the_same_grid(tmp_path):
    rows = [
        ["", 2021, 2022, 2023, 2024],
        ["合計", 0.1 + 0.2, 0, 12345.678, -2.5],
        ["x", "y", None, 7, 60.0],
        [dt.datetime(2021, 1, 2), None, None, None, None],
    ]
    fmts = {"B2": "0.0%", "C2": '0.0;-0.0;"-"', "D2": "#,##0,", "E2": "0", "E3": "General"}
    a = read_grid(write_xlsx(tmp_path / "a.bin", rows, fmts=fmts), "表1")
    b = read_grid(write_xls(tmp_path / "b.bin", rows, fmts=fmts), "表1")
    assert a == b


# --- 年の形（R39）・見出しの空白（R41） ----------------------------------------------------


def test_csv_with_year_and_era_in_parens(tmp_path):
    rows = [
        ["", "1986(昭和61)年", "2019(令和元)年", "2020(令和2)年", "2021(令和3)年"],
        ["x", "1.5", "2.5", "…", "3.5"],
    ]
    p = write_csv(tmp_path / "a", rows, "utf-8-sig")
    pts = file_points(make_series([part(values="B2:E2", periods_cells="B1:E1")]), fetch_local(p))
    assert [(x.period, x.value, x.mark) for x in pts] == [
        ("1986", "1.5", ""), ("2019", "2.5", ""), ("2020", "", "…"), ("2021", "3.5", ""),
    ]  # fmt: skip


def test_label_cell_line_breaks_and_runs_of_space_are_collapsed(tmp_path):
    x = write_xlsx(
        tmp_path / "a.bin", [["", 2021], ["強い不安、悩み\nストレス", 1.5], ["（ ％ ）", None]]
    )
    s = make_series(
        [part(sheet="表1", values="B2:B2", periods_cells="B1:B1", label_cells=["A2", "A3"])]
    )
    pts = file_points(s, fetch_local(x))
    assert pts[0].src_label == "強い不安、悩み ストレス／（ ％ ）"
    assert "\n" not in pts[0].src_label


# --- 追い直し：xlrd は何も出さない・日付の文・R43 ---------------------------------------


def _truncated_xls(tmp_path, cut):
    x = write_xls(tmp_path / "t.bin", [[i, i * 2.5] for i in range(400)])
    data = x.read_bytes()
    p = tmp_path / "cut.bin"
    p.write_bytes(data[: int(len(data) * cut)])
    return p


@pytest.mark.parametrize("cut", [0.5, 0.95])
def test_xlrd_prints_nothing_for_a_truncated_xls(tmp_path, capfd, cut):
    from koten.stats.files import file_problem

    p = _truncated_xls(tmp_path, cut)
    file_problem(p.read_bytes())
    try:
        read_grid(p, "表1")
    except SeriesError:
        pass
    out = capfd.readouterr()
    assert out.out == "" and out.err == ""


def test_xls_date_cell_text_is_the_same_as_xlsx(tmp_path):
    d = write_xls(tmp_path / "d.bin", [["", 2021], ["x", dt.date(2021, 1, 2)]])
    with pytest.raises(SeriesError, match=r"日付のセル（2021-01-02 00:00:00）"):
        file_points(
            make_series([part(sheet="表1", values="B2:B2", periods_cells="B1:B1")]),
            fetch_local(d),
        )


def test_whitespace_only_label_inside_one_part_does_not_break():
    from koten.stats.series import segments as seg
    from tests.test_stat_series import point, series

    pts = [
        point(period="2021", src_label="合計", part="0"),
        point(period="2022", src_label=" 　\n", part="0"),
        point(period="2023", src_label="合計", part="0"),
    ]
    assert seg(series(), pts) == {"2021": 0, "2022": 0, "2023": 0}


def test_whitespace_only_label_at_a_part_boundary_then_label_in_the_same_part():
    from tests.test_stat_series import point, series

    pts = [
        point(period="2021", src_label="合計", part="0"),
        point(period="2022", src_label=" 　\n", part="1"),
        point(period="2023", src_label="合計", part="1"),
    ]
    assert segments(series(), pts) == {"2021": 0, "2022": 1, "2023": 1}


def test_part_name_survives_a_reused_grid(tmp_path):
    p = write_csv(tmp_path / "a", [["", "2021", "x"], ["v", "1", "2"]], "utf-8-sig")
    ok = part(values="B2:B2", periods_cells="B1:B1")
    bad = part(values="C2:C2", periods_cells="C1:C1")
    grids: dict = {}
    s = make_series([ok, bad])
    with pytest.raises(SeriesError, match=r"2 番目の part（000001_0）："):
        file_points(s, fetch_local(p, p), grids)
    assert len(grids) == 1
    s2 = make_series([bad])
    with pytest.raises(SeriesError, match=r"1 番目の part（000001_0）："):
        file_points(s2, fetch_local(p), grids)


@pytest.mark.parametrize(
    "value,fmt,want",
    [
        (-5.25, "0.0;@", "-5.3"),
        (-5.0, "0.0;@", "-5.0"),
        (-1.25, '"("??0.0")";"(    "@")"', "-1.3"),
        (0, "0.0;-0.0;@", "0.0"),
        (5.25, "0.0;-0.0;@", "5.3"),
        (1.5, "0.0#", "1.5"),
        (1.256, "0.0#", "1.26"),
        (1.5, "0.0?", "1.5"),
        (2, "0.##", "2"),
        (1.5, "0.00", "1.50"),
    ],
)
def test_r43_text_last_section_and_optional_decimals(tmp_path, value, fmt, want):
    assert _render(value, fmt) == want
    fmts = {"A1": fmt}
    for g in (
        read_grid(write_xlsx(tmp_path / "a.bin", [[value]], fmts=fmts), "表1"),
        read_grid(write_xls(tmp_path / "b.bin", [[value]], fmts=fmts), "表1"),
    ):
        assert g == [[want]]


@pytest.mark.parametrize(
    "value,fmt,want",
    [
        # 「?」も数の桁（0・# と同じ）。「?」だけの区画も数として読む（読めずに点が抜けない）
        (12, "???", "12"),
        (-5, "0;(???)", "-5"),
        (-2.25, "??.?;@", "-2.3"),
        # 0 は今までどおり：「???」は何も出さない（「###」と同じ）。会計の書式の 0 の区画
        # 「"-"??」は、桁が空白になり - だけが見える（印になる）
        (0, "???", ""),
        (0, ACCOUNTING_2, "-"),
    ],
)
def test_question_mark_is_a_digit_placeholder(tmp_path, value, fmt, want):
    assert _render(value, fmt) == want
    fmts = {"A1": fmt}
    for g in (
        read_grid(write_xlsx(tmp_path / "a.bin", [[value]], fmts=fmts), "表1"),
        read_grid(write_xls(tmp_path / "b.bin", [[value]], fmts=fmts), "表1"),
    ):
        assert g == [[want]]


def test_xlrd_prints_nothing_in_a_fresh_process(tmp_path):
    """xlrd の logfile は import 時の stdout に結ばれるので、新しいプロセスで確かめる。"""
    import subprocess
    import sys

    p = _truncated_xls(tmp_path, 0.5)
    code = (
        "import sys\n"
        "from koten.stats.files import file_problem, read_grid\n"
        "d = open(sys.argv[1], 'rb').read()\n"
        "file_problem(d)\n"
        "try:\n"
        "    read_grid(sys.argv[1], '表1')\n"
        "except Exception:\n"
        "    pass\n"
    )
    r = subprocess.run([sys.executable, "-c", code, str(p)], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


# --- 2回目の全体の見直し：シート名の前後の空白（I1）・xlsx のエラーのセル（m1）・年の範囲（m2）・
# openpyxl の英語の警告（m7） -----------------------------------------------------------------


def _sheets(tmp_path, kind, names, rows=(("", 2021), ("x", 1.5))):
    """names のシートが並んだ xlsx か .xls（どのシートも同じ rows）。"""
    path = tmp_path / f"{kind}.bin"
    if kind == "xlsx":
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for name in names:
            ws = wb.create_sheet(name)
            for r in rows:
                ws.append(list(r))
        wb.save(path)
    else:
        wb = xlwt.Workbook()
        for name in names:
            ws = wb.add_sheet(name)
            for i, r in enumerate(rows):
                for j, v in enumerate(r):
                    ws.write(i, j, v)
        wb.save(str(path))
    return path


@pytest.mark.parametrize("kind", ["xlsx", "xls"])
@pytest.mark.parametrize("stored,asked", [(" S", "S"), (" S", " S"), ("S ", "S"), ("S", " S ")])
def test_sheet_name_reads_with_or_without_the_spaces_around_it(tmp_path, kind, stored, asked):
    path = _sheets(tmp_path, kind, ["表紙", stored])
    assert read_grid(path, asked) == [["", "2021"], ["x", "1.5"]]


@pytest.mark.parametrize("kind", ["xlsx", "xls"])
def test_two_sheets_that_differ_only_in_spaces_are_refused(tmp_path, kind):
    path = _sheets(tmp_path, kind, [" S", "S "])
    with pytest.raises(SeriesError, match=r"シート 'S' に当たるシートが2つある.*' S'・'S '"):
        read_grid(path, "S")
    # 同じ名前があれば、そのシート
    assert read_grid(path, " S") == [["", "2021"], ["x", "1.5"]]


@pytest.mark.parametrize("kind", ["xlsx", "xls"])
def test_missing_sheet_lists_the_names_with_their_spaces(tmp_path, kind):
    path = _sheets(tmp_path, kind, [" 第7表-4", "表1"])
    with pytest.raises(SeriesError) as e:
        read_grid(path, "第8表")
    assert str(e.value) == "シート '第8表' が無い。あるシート：' 第7表-4'・'表1'"


def test_file_points_read_a_part_whose_sheet_lost_its_leading_space(tmp_path):
    path = _sheets(tmp_path, "xlsx", [" 第7表-4"])
    s = make_series([part(sheet="第7表-4", values="B2:B2", periods_cells="B1:B1")])
    assert [(p.period, p.value) for p in file_points(s, fetch_local(path))] == [("2021", "1.5")]


def test_xlsx_error_cells_are_refused_like_xls(tmp_path):
    # openpyxl はエラーのセルを '#N/A' の文字（data_type 'e'）で返す。.xls と同じに断る（m1）
    e = write_xlsx(tmp_path / "e.bin", [["", 2020, 2021, 2022], ["x", 12.5, "#DIV/0!", "#N/A"]])
    assert read_grid(e, "表1")[1] == ["x", "12.5", "#DIV/0!", "#N/A"]
    with pytest.raises(SeriesError, match=r"値のセルが Excel のエラー（#DIV/0!）。数のセルを指す"):
        file_points(
            make_series([part(sheet="表1", values="B2:D2", periods_cells="B1:D1")]), fetch_local(e)
        )
    f = write_xlsx(tmp_path / "f.bin", [["#N/A", 1], ["x", 2]])
    with pytest.raises(SeriesError, match=r"年の欄が Excel のエラー（#N/A）"):
        file_points(
            make_series([part(sheet="表1", values="A2:A2", periods_cells="A1:A1")]), fetch_local(f)
        )


@pytest.mark.parametrize("cell", ["5459", "1867", "9999年", "0000"])
def test_period_cells_that_cannot_be_a_year_are_refused(tmp_path, cell):
    # periods_cells が1行ずれて、4 桁の数の行を指したとき（m2）
    p = write_csv(tmp_path / "a", [["", cell, "2021"], ["x", "1", "2"]], "utf-8-sig")
    s = make_series([part(values="B2:C2", periods_cells="B1:C1")])
    with pytest.raises(SeriesError) as e:
        file_points(s, fetch_local(p))
    assert f"年として考えられない：{cell!r}。periods_cells の行（列）を見直す" in str(e.value)


def test_years_from_1868_to_next_year_are_read(tmp_path):
    nxt = str(dt.date.today().year + 1)
    p = write_csv(tmp_path / "a", [["", "1868", nxt], ["x", "1", "2"]], "utf-8-sig")
    s = make_series([part(values="B2:C2", periods_cells="B1:C1")])
    assert [p.period for p in file_points(s, fetch_local(p))] == ["1868", nxt]


def test_explicit_periods_that_cannot_be_a_year_are_refused_before_any_fetch():
    s = make_series([part(values="B2:C2", periods=["5459", "2021"])])
    with pytest.raises(SeriesError, match=r"part の periods は年として考えられない：'5459'"):
        file_points(s, lambda url, rel: pytest.fail("取りに行かない"))


def _unparsable_header(path: Path) -> Path:
    """openpyxl が「Cannot parse header or footer」と警告する見出し（印刷の）を足す。"""
    import zipfile

    src = zipfile.ZipFile(path)
    items = {n: src.read(n) for n in src.namelist()}
    src.close()
    xml = items["xl/worksheets/sheet1.xml"].decode()
    tail = "<headerFooter><oddHeader>abc</oddHeader></headerFooter></worksheet>"
    items["xl/worksheets/sheet1.xml"] = xml.replace("</worksheet>", tail).encode()
    with zipfile.ZipFile(path, "w") as z:
        for n, b in items.items():
            z.writestr(n, b)
    return path


def test_openpyxl_header_warning_is_not_printed(tmp_path):
    """openpyxl の英語の警告（site-packages の場所つき）を出さない（m7。新しいプロセスで）。"""
    import subprocess
    import sys

    x = _unparsable_header(write_xlsx(tmp_path / "a.bin", [["", 2021], ["x", 1.5]]))
    code = (
        "import sys, warnings\n"
        "warnings.simplefilter('default')\n"
        "from koten.stats.files import read_grid\n"
        "print(read_grid(sys.argv[1], '表1'))\n"
    )
    r = subprocess.run([sys.executable, "-c", code, str(x)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[['', '2021'], ['x', '1.5']]" and r.stderr == ""
