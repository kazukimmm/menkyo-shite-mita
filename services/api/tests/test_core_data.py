"""core（距離・メッシュ・時間帯・近くの行き先・支援のまとめ）と domain の型。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from rehearsal.core.geo import haversine_m
from rehearsal.core.mesh import quarter_mesh_bounds, quarter_mesh_center, quarter_mesh_code
from rehearsal.core.open_hours import format_open_windows, parse_open_windows
from rehearsal.core.places import nearby_by_category
from rehearsal.core.support import (
    MSG_EMPTY_TABLE,
    MSG_NEEDS_REVIEW,
    MSG_NONE_FOR_MUNICIPALITY,
    MSG_NOT_FOR_COST,
    rules_for_municipality,
    summarize_support_rules,
)
from rehearsal.domain import (
    Municipality,
    Place,
    PlaceCategory,
    SupportRule,
    TimeWindow,
    Weekday,
)


def test_haversine() -> None:
    assert haversine_m(33.0, 133.0, 33.0, 133.0) == 0
    # 緯度 0.01 度はおよそ 1.11km
    assert haversine_m(33.0, 133.0, 33.01, 133.0) == pytest.approx(1112, rel=0.01)


def test_quarter_mesh_matches_third_mesh() -> None:
    # 東京駅は3次メッシュ 53394611
    code = quarter_mesh_code(35.681236, 139.767125)
    assert code.startswith("53394611")
    assert len(code) == 10


@pytest.mark.parametrize("lat,lon", [(33.7011, 133.2512), (33.5597, 133.5311), (35.0, 135.0)])
def test_quarter_mesh_roundtrip(lat: float, lon: float) -> None:
    code = quarter_mesh_code(lat, lon)
    south, west, north, east = quarter_mesh_bounds(code)
    assert south <= lat < north and west <= lon < east
    assert quarter_mesh_code(*quarter_mesh_center(code)) == code
    # 約 230m × 290m
    assert haversine_m(south, west, north, west) == pytest.approx(231, rel=0.02)


def test_quarter_mesh_rejects_bad_code() -> None:
    with pytest.raises(ValueError):
        quarter_mesh_center("5339461155")


def test_parse_open_windows() -> None:
    windows = parse_open_windows("mon-fri 08:30-12:00,13:30-17:00; sat 08:30-12:00")
    assert windows is not None
    assert list(windows) == [
        Weekday.MON,
        Weekday.TUE,
        Weekday.WED,
        Weekday.THU,
        Weekday.FRI,
        Weekday.SAT,
    ]
    assert [(w.start, w.end) for w in windows[Weekday.MON]] == [
        ("08:30", "12:00"),
        ("13:30", "17:00"),
    ]
    assert Weekday.SUN not in windows
    daily = parse_open_windows("daily 09:00-20:00")
    assert daily is not None and len(daily) == 7
    assert parse_open_windows("") is None
    assert parse_open_windows("不明") is None
    text = "mon,wed 09:00-12:00; sun 10:00-11:00"
    assert parse_open_windows(format_open_windows(parse_open_windows(text))) == parse_open_windows(
        text
    )


@pytest.mark.parametrize("bad", ["mon 9-12", "fri-mon 09:00-10:00", "xyz 09:00-10:00", "mon"])
def test_parse_open_windows_rejects(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_open_windows(bad)


def test_time_window_order() -> None:
    with pytest.raises(ValidationError):
        TimeWindow(start="12:00", end="09:00")


def _place(pid: str, category: PlaceCategory, lat: float) -> Place:
    return Place(
        id=pid,
        category=category,
        name=pid,
        lat=lat,
        lon=133.0,
        municipality_code="99999",
        default_stay_minutes=30,
        open_windows=None,
        source="test",
        is_sample=True,
    )


def test_nearby_by_category_sorts_and_limits() -> None:
    places = [
        _place("far", PlaceCategory.HOSPITAL, 33.02),
        _place("near", PlaceCategory.HOSPITAL, 33.001),
        _place("too-far", PlaceCategory.HOSPITAL, 33.5),
        _place("shop", PlaceCategory.SUPERMARKET, 33.0),
    ]
    result = nearby_by_category(places, 33.0, 133.0, radius_m=5000)
    assert [n.place.id for n in result[PlaceCategory.HOSPITAL]] == ["near", "far"]
    assert result[PlaceCategory.PHARMACY] == []
    limited = nearby_by_category(
        places,
        33.0,
        133.0,
        radius_m=5000,
        categories=[PlaceCategory.HOSPITAL],
        limit_per_category=1,
    )
    assert list(limited) == [PlaceCategory.HOSPITAL]
    assert [n.place.id for n in limited[PlaceCategory.HOSPITAL]] == ["near"]


def _rule(sid: str, code: str, rule_type: str = "half_fare", review: bool = False) -> SupportRule:
    return SupportRule.model_validate(
        {
            "municipality_code": code,
            "support_id": sid,
            "provider": "p",
            "modes": ["bus"],
            "type": rule_type,
            "value_unit": "percent",
            "needs_review": review,
            "source_url": "SAMPLE",
            "is_sample": True,
        }
    )


def test_rules_for_municipality_adds_prefecture_wide() -> None:
    rules = [_rule("wide", "99000"), _rule("own", "99999"), _rule("other", "99998")]
    assert [r.support_id for r in rules_for_municipality(rules, "99999", "99000")] == [
        "own",
        "wide",
    ]
    # 県全域コードそのものを聞いたら二重にしない
    assert [r.support_id for r in rules_for_municipality(rules, "99000", "99000")] == ["wide"]


def test_summary_messages() -> None:
    assert summarize_support_rules([], table_is_empty=True).assumptions == [MSG_EMPTY_TABLE]
    assert summarize_support_rules([], table_is_empty=False).assumptions == [
        MSG_NONE_FOR_MUNICIPALITY
    ]
    summary = summarize_support_rules(
        [_rule("a", "99999", "unknown"), _rule("b", "99999", review=True)], table_is_empty=False
    )
    assert summary.assumptions == [f"{MSG_NEEDS_REVIEW}：b", f"{MSG_NOT_FOR_COST}：a"]
    assert [r.support_id for r in summary.cost_rules] == []


def test_support_rule_value_range() -> None:
    with pytest.raises(ValidationError):
        SupportRule.model_validate(
            {
                **_rule("x", "99999").model_dump(),
                "value_min": 10,
                "value_max": 5,
            }
        )


def test_municipality_requires_polygon() -> None:
    with pytest.raises(ValidationError):
        Municipality(
            code="99999",
            name="x",
            boundary={"type": "Point", "coordinates": [0, 0]},
            is_sample=True,
        )
    with pytest.raises(ValidationError):
        Municipality(
            code="9999",
            name="x",
            boundary={"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
            is_sample=True,
        )
