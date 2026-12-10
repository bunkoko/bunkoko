"""あらすじ・人物の状況の材料（段3-4）：本文の区切り・場面・古典の材料。"""

import pytest

from koten.normalize.aozora import TEXTS_SCHEMA
from koten.parquet import read_rows, write_rows
from koten.story.material import (
    MaterialError,
    canon_material,
    scene_material,
    synopsis_kind,
    synopsis_material,
    windows_for,
)
from tests.s_fixture import s_env as make_s_env
from tests.test_shiyaku import senv  # noqa: F401


@pytest.fixture
def s_env(settings_file, tmp_path):
    return make_s_env(settings_file, tmp_path)


def put_texts(hdd):
    """clean/aozora/texts.parquet を、チャンクの位置に合う本文で書く。"""
    chunks = read_rows(hdd / "chunks" / "aozora.parquet")
    rows = []
    for wid in sorted({c["work_id"] for c in chunks}):
        mine = sorted((c for c in chunks if c["work_id"] == wid), key=lambda c: c["seq"])
        text = "\n".join(c["text_orig"] for c in mine)
        assert all(text[c["char_start"] : c["char_end"]] == c["text_orig"] for c in mine)
        rows.append(
            {"work_id": wid, "text_orig": text, "sections": "[]", "colophon": "", "gaiji": "[]"}
        )
    write_rows(hdd / "clean" / "aozora" / "texts.parquet", rows, TEXTS_SCHEMA)


def work(hdd, wid):
    return next(
        w for w in read_rows(hdd / "clean" / "aozora" / "works.parquet") if w["work_id"] == wid
    )


def test_synopsis_material_marks_chunks_and_skips_ending(s_env):
    hdd = s_env.require_hdd()
    put_texts(hdd)
    m = synopsis_material(hdd, work(hdd, "aozora:101"))
    assert m.kind == "synopsis" and len(m.windows) == 1
    assert "［c1］" in m.windows[0].text and "［c3］" not in m.windows[0].text
    assert m.row_id == "SY-aozora-101" and m.source_sha and not m.canon
    assert synopsis_material(hdd, work(hdd, "aozora:102")).kind == "about"
    assert synopsis_kind("NDC 913", canon=True) == "about"


def test_long_work_is_cut_into_windows_without_the_ending(s_env):
    hdd = s_env.require_hdd()
    put_texts(hdd)
    m = synopsis_material(hdd, work(hdd, "aozora:102"), limit=80)
    assert len(m.windows) >= 2 and all(len(w.text) <= 80 for w in m.windows)
    assert sorted(n for w in m.windows for n in w.numbers) == [1, 2, 3]
    assert m.all_text == "".join(w.text for w in m.windows)
    with pytest.raises(MaterialError, match="字数"):
        windows_for(
            "あ" * 50,
            [{"chunk_id": "x", "seq": 1, "section": "", "char_start": 0, "char_end": 50}],
            limit=20,
        )


def test_scene_material_span(s_env):
    hdd = s_env.require_hdd()
    put_texts(hdd)
    chunk = read_rows(hdd / "chunks" / "aozora.parquet")
    c2 = next(c for c in chunk if c["chunk_id"] == "aozora:101#2")
    cand = {
        "candidate_id": "aozora:101#2/q1",
        "work_id": "aozora:101",
        "quote_start": c2["char_start"],
        "quote_end": c2["char_end"],
        "quote_text": c2["text_orig"],
    }
    m = scene_material(hdd, cand, before=10, after=5)
    assert m.span == f"{cand['quote_start'] - 10}-{cand['quote_end'] + 5}"
    assert m.passage == cand["quote_text"] and m.kind == "scene" and len(m.windows) == 1
    assert c2["text_orig"] in m.windows[0].text and m.row_id == "SC-aozora-101-2-q1"
    wide = scene_material(hdd, cand)
    assert wide.windows[0].numbers == {1, 2, 3}


def test_missing_text_is_an_error(s_env):
    hdd = s_env.require_hdd()
    with pytest.raises(MaterialError, match="HDD に無い"):
        synopsis_material(hdd, work(hdd, "aozora:101"))  # texts.parquet がまだ無い
    put_texts(hdd)
    with pytest.raises(MaterialError, match="HDD に無い"):
        synopsis_material(hdd, {"work_id": "aozora:999", "ndc": "NDC 913"})


def test_canon_material_blocks_and_english(senv):  # noqa: F811
    cand = {
        "candidate_id": "canon:lunyu:1.2",
        "work_id": "canon:lunyu",
        "passage_key": "lunyu:1.2",
        "quote_text": "有子曰",
        "source_id": "I-orig-1.2",
    }
    m = canon_material(
        senv.conn,
        {
            **cand,
            "passage_key": "lunyu:1.1",
            "candidate_id": "canon:lunyu:1.1",
            "source_id": "I-orig-1.1",
        },
        part="scene",
    )
    assert m.windows[0].blocks[0].label.startswith("本文")
    assert m.windows[0].blocks[0].text == "子曰學而時習之不亦説乎"
    assert any("I-kun-1.1" in b.label for b in m.windows[0].blocks)
    assert m.english.startswith("The Master said") and "Legge" not in m.windows[0].text
    assert "The Master" not in m.windows[0].text
    assert m.canon and m.kind == "scene" and m.span == "lunyu:1.1"
    assert m.row_id == "SC-canon-lunyu-1.1"
    # 前の節は、番号の小さい方だけ
    later = canon_material(senv.conn, cand, part="synopsis")
    assert later.row_id == "SY-canon-lunyu" and later.kind == "about" and later.passage == ""
    assert not any(b.label.startswith("前の節 lunyu:1.2") for b in later.windows[0].blocks)
    assert any(b.label == "前の節 lunyu:1.1" for b in later.windows[0].blocks)
    assert [b.n for b in later.windows[0].blocks] == list(
        range(1, len(later.windows[0].blocks) + 1)
    )
