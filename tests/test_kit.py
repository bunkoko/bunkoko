"""場面の絵の部品（koten.visuals.kit）：姿勢・動き・1 枚の絵。"""

from __future__ import annotations

import math
import re

import pytest

from koten.visuals import kit
from koten.visuals.kit import (
    FLOOR,
    STRIDE,
    Act,
    Wear,
    ik,
    keys,
    mix,
    person,
    picture,
    save,
    sitting,
    standing,
    stride,
    walking,
)
from koten.visuals.pictures import picture_issues


def dist(a, b) -> float:
    return math.dist(a, b)


def test_ik_keeps_the_length_and_bends_the_asked_way():
    e, hand = ik((0, 0), (100, 0), 80, 80, (0, 1))
    assert dist((0, 0), e) == pytest.approx(80) and dist(e, hand) == pytest.approx(80)
    assert hand == pytest.approx((100, 0)) and e[1] > 0  # ひじは下
    assert ik((0, 0), (100, 0), 80, 80, (0, -1))[0][1] < 0
    far = ik((0, 0), (500, 0), 80, 80, (0, 1))[1]  # 届かなければ、伸ばした所まで
    assert far[0] == pytest.approx(160, abs=1)


@pytest.mark.parametrize("pose", [standing(900), sitting(560), sitting(560, -1), walking(900, 0.3)])
def test_a_person_stands_on_the_floor_with_arms_of_the_same_length(pose):
    feet = [leg[-1][1] for leg in pose.legs]
    assert max(feet) + 23 == pytest.approx(FLOOR, abs=10)  # 線の太さの半分だけ上
    for arm in pose.arms:
        shoulder, elbow, hand = arm[-3:]
        assert dist(shoulder, elbow) == pytest.approx(80) and dist(elbow, hand) == pytest.approx(80)


def test_feet_do_not_slide_while_walking():
    """床に着いている足は、体が進んでも同じ所にある。"""
    ankle = [walking(300 + STRIDE * p, p).legs[1][-1] for p in (0.05, 0.2, 0.35, 0.5)]
    assert max(x for x, _ in ankle) - min(x for x, _ in ankle) < 6
    assert all(y == pytest.approx(836, abs=1) for _, y in ankle)
    left = [walking(300 - STRIDE * p, p, -1).legs[1][-1][0] for p in (0.05, 0.5)]
    assert abs(left[0] - left[1]) < 6


def test_stride_walks_there_and_stops_with_feet_together():
    f = stride(300, 1300, 3)
    assert f(0).hip[0] == 300 and f(3).hip[0] == f(3.4).hip[0] == 1300
    assert abs(f(3.4).legs[0][-1][0] - f(3.4).legs[1][-1][0]) == pytest.approx(36)
    assert stride(1300, 300, 2)(2).hip[0] == 300


@pytest.mark.parametrize("way", [500, 586, 747, 1000])
@pytest.mark.parametrize("d", [1, -1])
def test_feet_do_not_slide_when_the_walk_stops(way, d):
    """どの長さを歩いても、床に着いた足が動く長さは、合わせて足 1 つ分（46）より短い。"""
    f = stride(960, 960 + d * way, 3)
    steps = [[leg[-1] for leg in f(i / 40).legs] for i in range(140)]
    slid = 0.0
    for a, b in zip(steps, steps[1:], strict=False):
        slid += sum(abs(q[0] - p[0]) for p, q in zip(a, b, strict=True) if min(p[1], q[1]) > 832)
    assert slid < 46


def test_hands_go_to_their_own_places_when_sitting():
    for d in (1, -1):
        pose = sitting(560, d, hand=(560 + 150 * d, 600), far_hand=(560 + 90 * d, 640))
        assert pose.arms[1][-1] == pytest.approx((560 + 150 * d, 600), abs=1)
        assert pose.arms[0][-1] == pytest.approx((560 + 90 * d, 640), abs=1)


def test_keys_hold_and_ease_between_poses():
    marks = ((0.5, 10.0), (1.0, 20.0), (2.0, 20.0), (3.0, 0.0))
    assert [keys(t, *marks) for t in (0, 0.5, 0.75, 1.5, 9)] == [10, 10, 15, 20, 0]
    half = mix(sitting(560), sitting(560, droop=1), 0.5)
    assert half.head[1] == pytest.approx((474 + 508) / 2) and half.tilt == 11
    with pytest.raises(ValueError, match="点の数が違う"):
        mix(standing(900), sitting(900), 0.5)


def _attr(svg: str, name: str) -> list[str]:
    return re.findall(rf' {name}="([^"]*)"', svg)


def test_a_drawing_with_motion_passes_the_picture_checks():
    once = Act(1.6)
    wear = Wear(style="long")
    body = once.person(lambda t: sitting(560, droop=keys(t, (0.2, 0.0), (1.4, 1.0))), wear=wear)
    after = Act(2, loop=True, begin=1.6)
    lamp = after.show(kit.dot(900, 300, 40, kit.LAMP), lambda t: 0.7 + 0.3 * math.cos(math.pi * t))
    things = kit.desk(740, 1190) + kit.stack(830, 604, 8) + kit.clock(560, 270, 9, 10)
    svg = picture(things + body + lamp + kit.floor(), play=1.6, loop=2)
    assert picture_issues(svg) == []
    assert set(_attr(svg, "dur")) == {"1.6s", "2s"} and set(_attr(svg, "begin")) == {"0s", "1.6s"}
    still = picture(person(standing(900), wear=Wear(style="bun"), side=0) + kit.glow(900, 400, 300))
    assert picture_issues(still) == [] and "<animate" not in still


def test_every_part_is_plain_svg():
    parts = [
        kit.desk(700, 1200), kit.chair(500, -1), kit.sheet(900, 400, turn=8, scale=0.9),
        kit.window(300, 200, 260, 260), kit.moon(1400, 200), kit.pendant(1100, 300),
        kit.bubble(700, 220, 200, 100, tail=-1), kit.city([(240, 300), (430, 470)]),
        kit.laptop(900, 604), kit.cup(1100, 604), kit.glow(900, 500, 300, sky=True),
        kit.ring(900, 500, 80, 10), kit.fade(kit.rect(1, 2, 3, 4, kit.SKY), 0.5),
        kit.zoom(kit.desk(700, 1200), 1.2, 900), kit.clip("pane", 1, 2, 3, 4, kit.dot(1, 2, 3)),
        person(sitting(560), kit.OTHER), person(walking(900, 0.2), wear=kit.GUEST),
    ]  # fmt: skip
    for x in parts:
        assert picture_issues(picture(x)) == [], x[:80]


def test_a_filled_form_can_change(tmp_path):
    grow = Act(2).shape(lambda t: ((0, 0), (100 + 50 * t, 0), (0, 80)), kit.DARK)
    assert picture_issues(picture(grow, play=2)) == [] and "M0 0L150 0L0 80Z" in grow.replace(
        ",", " "
    )
    assert Act(2).shape(lambda t: ((0, 0), (9, 0), (0, 9)), kit.DARK).count("<animate") == 0


def test_save_writes_the_numbered_pictures(tmp_path, capsys):
    def p01():
        return picture(kit.floor())

    def p02():
        return picture(kit.floor(), play=2)  # 動きが無いのに、動くと書いた絵

    def helper():
        raise AssertionError("p01 の形の名前だけを描く")

    drawings = {"p02": p02, "helper": helper, "p01": p01, "p1": None}
    problems = save(tmp_path / "draw.py", drawings)
    assert sorted(x.name for x in tmp_path.iterdir()) == ["01.svg", "02.svg"]
    assert len(problems) == 1 and problems[0].startswith("02：") and "動きが無い" in problems[0]
    assert "01.svg" in capsys.readouterr().out
