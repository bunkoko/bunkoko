"""オーナーが確かめた 2 行（lfs_long_hours・anzen_strong_stress）の凍らせた写しと、その指紋。

写しは b90ddec の台帳（config/stat_series.csv の見出しとオーナーの 2 行、config/stat_points.csv の
その 2 系列の点の全部（15 点と 11 点）、docs/estat/lfs_long_hours.json。anzen_strong_stress は
ファイルの系列で docs/estat のファイルが無い）。作業中の台帳からは写さない：実の台帳の 2 行は、
あとの `stats fetch --refresh` で決まりどおりオーナーの確かめが外れることがあるので、sha を守る
test は実の台帳を読まない。

段2 の新しい決まり（割合の系列・年ごとの注など）を足しても、この写しを今のコードで読んだ指紋が
OWNER_SHAS のままであること（コードの変更でオーナーの確かめを外さない。R2-22・R2-34）を
tests/test_stat_derived.py などが確かめる。
"""

from __future__ import annotations

from pathlib import Path

from koten.stats.series import (
    check_sha,
    load_meta,
    meta_dir_for,
    parse_points,
    parse_series,
    read_point_rows,
    read_series_rows,
)

OWNER_ROWS = Path(__file__).parent / "data" / "owner_rows_20261129"
OWNER_SHAS = {"lfs_long_hours": "5102a8a17e53eefc", "anzen_strong_stress": "a50408e2d06dca8f"}


def owner_shas(root: Path) -> dict[str, str]:
    """root/config の 2 つの CSV を今のコードで読み（parse_series・parse_points）、系列ごとの
    check_sha。点は db.py の load_series と同じに series_id で分け、表の情報は
    root/docs/estat/<series_id>.json（無ければ None）。"""
    config = Path(root) / "config"
    by_series: dict[str, list] = {}
    for p in parse_points(read_point_rows(config)):
        by_series.setdefault(p.series_id, []).append(p)
    meta_dir = meta_dir_for(config)
    return {
        s.series_id: check_sha(s, by_series.get(s.series_id, []), load_meta(meta_dir, s.series_id))
        for s in parse_series(read_series_rows(config))
    }
