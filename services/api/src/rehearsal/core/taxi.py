"""タクシーの運賃（距離制）。

地域設定の4つの値で決まる一般形：
  道のり ≤ 初乗り距離 なら 初乗り運賃
  それより長ければ 初乗り運賃 + 加算運賃 × ⌈(道のり − 初乗り距離) ÷ 加算距離⌉
時間距離併用（渋滞などで止まっている時間の加算）・迎車料金・深夜割増は入れていない（仮）。
"""

from __future__ import annotations

import math

from rehearsal.domain import TaxiFare


def taxi_fare_yen(distance_m: float, fare: TaxiFare) -> int:
    if distance_m < 0:
        raise ValueError("道のりが負です")
    if distance_m <= fare.initial_distance_m:
        return fare.initial_fare_yen
    steps = math.ceil((distance_m - fare.initial_distance_m) / fare.step_distance_m)
    return fare.initial_fare_yen + steps * fare.step_fare_yen
