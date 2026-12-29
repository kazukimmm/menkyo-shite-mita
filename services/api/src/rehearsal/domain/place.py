"""行き先（病院・スーパー・役場など）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from rehearsal.domain.common import Frozen, Latitude, Longitude, MunicipalityCode


class PlaceCategory(StrEnum):
    HOSPITAL = "hospital"
    CLINIC = "clinic"
    SUPERMARKET = "supermarket"
    CITY_OFFICE = "city_office"
    PHARMACY = "pharmacy"
    COMMUNITY_CENTER = "community_center"  # 公民館・市民会館・コミュニティセンターなど
    SENIOR_CENTER = "senior_center"  # 老人福祉センター・老人憩の家など
    OTHER = "other"


class Weekday(StrEnum):
    MON = "mon"
    TUE = "tue"
    WED = "wed"
    THU = "thu"
    FRI = "fri"
    SAT = "sat"
    SUN = "sun"


HhMm = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$|^24:00$")]


def hhmm_to_minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


class TimeWindow(Frozen):
    """行ける時間帯（例 08:30〜12:00）。"""

    start: HhMm
    end: HhMm

    @property
    def start_minutes(self) -> int:
        return hhmm_to_minutes(self.start)

    @property
    def end_minutes(self) -> int:
        return hhmm_to_minutes(self.end)

    @model_validator(mode="after")
    def _check_order(self) -> TimeWindow:
        if self.start_minutes >= self.end_minutes:
            raise ValueError(f"時間帯の始まりが終わり以降です：{self.start}-{self.end}")
        return self


class Place(Frozen):
    id: str
    category: PlaceCategory
    name: str
    lat: Latitude
    lon: Longitude
    municipality_code: MunicipalityCode
    default_stay_minutes: int = Field(gt=0, description="ふつうの滞在時間（分）")
    open_windows: dict[Weekday, list[TimeWindow]] | None = Field(
        description="曜日ごとの行ける時間帯。書いていない曜日は休み。None は「不明」"
    )
    source: str
    is_sample: bool


class NearbyPlace(Frozen):
    """近くの行き先と、そこまでの直線距離。"""

    place: Place
    distance_m: float = Field(ge=0)
