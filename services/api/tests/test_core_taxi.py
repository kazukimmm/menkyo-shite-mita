from __future__ import annotations

import pytest

from rehearsal.core.taxi import taxi_fare_yen
from rehearsal_testkit import taxi_fare

FARE = taxi_fare()  # 1000m まで 500円、以後 250m ごとに 100円


@pytest.mark.parametrize(
    ("distance", "yen"),
    [
        (0, 500),
        (999.9, 500),
        (1000, 500),  # 初乗り距離ちょうどは初乗り運賃
        (1000.1, 600),  # 少しでも超えたら1回加算
        (1250, 600),
        (1250.1, 700),
        (3000, 1300),
    ],
)
def test_distance_based_fare(distance: float, yen: int) -> None:
    assert taxi_fare_yen(distance, FARE) == yen


def test_negative_distance_is_rejected() -> None:
    with pytest.raises(ValueError, match="負"):
        taxi_fare_yen(-1, FARE)
