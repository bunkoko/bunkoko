"""語りの声を通しで聞くページ（koten listen）：HDD なしで作り、引っかかった文を選べる。"""

from __future__ import annotations

import re
from datetime import datetime

import pytest
from typer.testing import CliRunner

from koten.cli import app
from koten.media import produce
from koten.media.model import MANIFEST, VoiceManifest
from koten.review.listen_page import page
from tests.test_produce_s import SProduce
from tests.test_why_build import env, make, row  # noqa: F401


def _said(t0: float, text: str, kind: str = "talk") -> dict:
    return {"t0": t0, "t1": t0 + 2, "text": text, "reading": "", "kind": kind, "seg_id": "x"}


LINES = [
    {"chapter": "ch1 始めの章", "t0": 0.0},
    _said(0.0, "昼の<十二時半>。"),
    _said(62.5, "おいしい？", "listener"),
    _said(70.0, "名案も何もない。", "quote"),
]


def test_the_page_lets_the_owner_pick_sentences():
    html = page(
        "なぜ<息>つくひまもないのか", LINES, sound="voice/all.wav", seconds=873.2, key="k1",
        made_at=datetime(2027, 1, 1, 18, 30),
    )  # fmt: skip
    assert "<h1>「なぜ&lt;息&gt;つくひまもないのか」を声で聞く</h1>" in html
    assert "14分33秒" in html and 'src="voice/all.wav"' in html
    assert "<h3" in html and "始めの章" in html and "ch1" not in html  # 章の番号は出さない
    rows = re.findall(r'<li class="(\w*)" data-t0="([\d.]+)">', html)
    assert rows == [("", "0.000"), ("listener", "62.500"), ("quote", "70.000")]
    assert "昼の&lt;十二時半&gt;。" in html and "猫：おいしい？" in html and "1:02" in html
    assert html.count('type="checkbox" class="pick"') == 3
    assert "http" not in re.sub(r'http-equiv="[^"]+"', "", html)  # 外のものを読まない


def test_listen_works_without_the_hdd_and_keeps_the_episode_as_it_is(env):  # noqa: F811
    s, conn = env
    p = SProduce(s, make(env).episode_id, conn)
    s.hdd_root.rename(s.hdd_root.with_name("外した HDD"))
    out = produce.step_listen(s, conn, p.eid, client=p.client(), listener_client=p.client())
    folder = s.ssd_root / "listen" / p.eid
    assert out == folder / "index.html" and (folder / "voice" / "all.wav").exists()
    html = out.read_text("utf-8")
    manifest = VoiceManifest.load(folder / MANIFEST)
    said = [x for c in manifest.chapters for seg in c.segments for x in seg.sentences]
    assert html.count('class="pick"') == len(said) > 20
    assert "残業は減ったのに、なぜ息つくひまもないのか" in html
    assert row(env, p.eid)["state"] == "script_done"  # 動画の声は、HDD をつないで作る
    kana = (
        (folder / "kana.txt").read_text("utf-8").splitlines()
    )  # エンジンが読んだかな（偽物は読みを返す）
    assert kana == [f"{x.display}\t{x.reading}" for x in said]


def test_listen_command_explains_what_to_do_when_there_is_no_voice_app(env):  # noqa: F811
    s, conn = env
    make(env)
    out = CliRunner().invoke(
        app, ["listen", "--episode", "latest", "--no-open", "--settings", str(s.path)]
    )
    assert out.exit_code == 1 and "VOICEVOX" in out.output, out.output


def test_listen_refuses_an_episode_without_a_script(env):  # noqa: F811
    s, conn = env
    eid = make(env).episode_id
    conn.execute("UPDATE episodes SET state = 'planned' WHERE episode_id = ?", (eid,))
    conn.commit()
    with pytest.raises(produce.ProduceError, match="台本（script_done）のあと"):
        produce.step_listen(s, conn, eid)
