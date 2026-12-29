"""経路計算の差し替え口（RoutingEngine）。

実装は rehearsal.adapters.routing（偽物：FakeRoutingEngine、本物：OtpRoutingEngine）。
どちらを使うかは rehearsal.adapters.factory が ROUTING_ENGINE から決める。
例外のメッセージには住所や緯度経度を入れない。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from rehearsal.domain import (
    CarRoute,
    DatasetStatus,
    DepartureSearch,
    Itinerary,
    Location,
    TimeMode,
    WalkOptions,
)


class RoutingError(Exception):
    """経路計算の失敗（共通の親）。"""


class RoutingUnavailableError(RoutingError):
    """経路エンジンに繋がらない（通信エラー・HTTP エラー）。"""


class RoutingTimeoutError(RoutingUnavailableError):
    """経路エンジンが決められた時間内に応答しない。"""


class RoutingResponseError(RoutingError):
    """経路エンジンの応答が読めない（形が想定と違う・GraphQL のエラー）。"""


class RoutingEngine(Protocol):
    @property
    def name(self) -> str:
        """実装の名前（fake / otp）。"""
        ...

    @property
    def implemented(self) -> bool:
        """実装済みか（False は骨組みのまま）。"""
        ...

    def describe(self) -> DatasetStatus:
        """/health と起動ログに出す状態（偽物ならシナリオの件数）。"""
        ...

    def check(self) -> None:
        """使える状態か確かめる。使えなければ RoutingUnavailableError を出す。"""
        ...

    def plan_transit(
        self,
        origin: Location,
        destination: Location,
        time_mode: TimeMode,
        when: datetime,
        walk_options: WalkOptions,
    ) -> list[Itinerary]:
        """公共交通＋徒歩の経路候補を出発の早い順で返す。

        when はタイムゾーン付き。time_mode が DEPART なら when 以降に出発、
        ARRIVE なら when までに到着する経路。歩く合計が walk_options.max_distance_m を
        超える経路は返さない。見つからなければ空のリスト。
        """
        ...

    def search_departures(
        self,
        origin: Location,
        destination: Location,
        earliest: datetime,
        search_window: timedelta,
        walk_options: WalkOptions,
    ) -> DepartureSearch:
        """earliest〜earliest+search_window に出発する公共交通の経路を、出発の早い順に数本探す。

        徒歩だけの経路（earliest に出発）も入れる。歩く距離の上限の扱いは plan_transit と同じ。
        時間帯より後に出発する経路が混じることはある。時間帯に公共交通の経路が（歩く距離を問わず）
        1本もなければ none_in_window を True にする（呼ぶ側はその時間帯を飛ばしてよい）。
        walk_options.less_walking なら、あまり歩かず急な坂も避ける経路を探す。
        時間帯の経路を全部返せたと分かるときは complete を True にする（呼ぶ側は時間帯の先へ進む）。
        """
        ...

    def plan_car(self, origin: Location, destination: Location) -> CarRoute | None:
        """車の道のりと線の形（タクシー代の計算に使う）。車の道がつながらなければ None。"""
        ...
