"""架空町（SAMPLE）の設計図。すべて架空。座標・名前・時刻はここだけで決める。

町のつくり（南が谷、北が山）::

    北  奥集落の家(H3)           坂の上の家(H2)
        奥集落バス停                  |  架空坂（急な坂道）
        上の谷バス停                  |
    南  西口 ─ 中町 ─ 坂下 ─ 架空町駅前 ─ 病院前 ─ 東町   ← 谷の本線（1番：1日8本）
                          駅前の家(H1)

- 1番 架空町線：谷の本線を東西に走る。平日 8本／方向、土日 4本／方向
- 2番 奥集落線：奥集落と駅前を結ぶ。平日 3本（町へ 6:35・7:35、集落へ 19:10）、
  土日 1本（集落へ 10:00）
"""

from __future__ import annotations

from dataclasses import dataclass

MUNICIPALITY_CODE = "99999"
MUNICIPALITY_NAME = "架空町（SAMPLE）"
PREFECTURE_WIDE_CODE = "99000"

# 250m メッシュ 5×4 の外枠（4分の1メッシュの区切りにそろえている）
MESH_SOUTH = 33.7
MESH_WEST = 133.25
MESH_ROWS = 4
MESH_COLS = 5

# 町の境界（経度, 緯度）。メッシュの外枠の内側に収まる、少しいびつな形
TOWN_BOUNDARY: list[tuple[float, float]] = [
    (133.2502, 33.7003),
    (133.2580, 33.7001),
    (133.2655, 33.7004),
    (133.2655, 33.7040),
    (133.2630, 33.7062),
    (133.2600, 33.7080),
    (133.2560, 33.7080),
    (133.2502, 33.7082),
    (133.2502, 33.7003),
]


@dataclass(frozen=True)
class Stop:
    id: str
    name: str
    lat: float
    lon: float


STOPS: list[Stop] = [
    Stop("S01", "西口", 33.70200, 133.25250),
    Stop("S02", "中町", 33.70205, 133.25600),
    Stop("S03", "坂下", 33.70210, 133.25880),
    Stop("S04", "架空町駅前", 33.70220, 133.26000),
    Stop("S05", "病院前", 33.70190, 133.26180),
    Stop("S06", "東町", 33.70280, 133.26420),
    Stop("S07", "奥集落", 33.70680, 133.25230),
    Stop("S08", "上の谷", 33.70450, 133.25260),
]


@dataclass(frozen=True)
class Route:
    id: str
    short_name: str
    long_name: str
    color: str
    fare_id: str
    fare_yen: int
    stops: list[str]  # direction 0 の順
    minutes_between: list[int]  # 隣の停留所までの分
    headsigns: tuple[str, str]  # (direction 0, direction 1)
    # service_id -> (direction 0 の出発時刻, direction 1 の出発時刻)
    departures: dict[str, tuple[list[str], list[str]]]


AGENCY_ID = "sample-bus"
AGENCY_NAME = "架空町営バス（SAMPLE）"
SERVICE_WEEKDAY = "WEEKDAY"
SERVICE_WEEKEND = "WEEKEND"
FEED_START = "20260401"
FEED_END = "20270331"

ROUTES: list[Route] = [
    Route(
        id="R1",
        short_name="1",
        long_name="架空町線（SAMPLE）",
        color="1E64C8",
        fare_id="F1",
        fare_yen=200,
        stops=["S01", "S02", "S03", "S04", "S05", "S06"],
        minutes_between=[2, 2, 1, 1, 2],
        headsigns=("東町", "西口"),
        departures={
            SERVICE_WEEKDAY: (
                ["07:00", "08:30", "10:00", "11:30", "13:00", "14:30", "16:00", "17:30"],
                ["07:30", "09:00", "10:30", "12:00", "13:30", "15:00", "16:30", "18:00"],
            ),
            SERVICE_WEEKEND: (
                ["08:30", "11:30", "14:30", "17:30"],
                ["09:00", "12:00", "15:00", "18:00"],
            ),
        },
    ),
    Route(
        id="R2",
        short_name="2",
        long_name="奥集落線（SAMPLE）",
        color="2E7D32",
        fare_id="F2",
        fare_yen=300,
        stops=["S07", "S08", "S01", "S02", "S03", "S04"],
        minutes_between=[3, 3, 2, 2, 1],
        headsigns=("架空町駅前", "奥集落"),
        departures={
            SERVICE_WEEKDAY: (["06:35", "07:35"], ["19:10"]),
            SERVICE_WEEKEND: ([], ["10:00"]),
        },
    ),
]


@dataclass(frozen=True)
class PlaceSpec:
    id: str
    category: str
    name: str
    lat: float
    lon: float
    stay_minutes: int
    open_windows: str


PLACES: list[PlaceSpec] = [
    PlaceSpec(
        "hosp-1",
        "hospital",
        "架空町中央病院",
        33.70160,
        133.26200,
        120,
        "mon-fri 08:30-12:00,13:30-17:00; sat 08:30-12:00",
    ),
    PlaceSpec(
        "hosp-2",
        "hospital",
        "架空東病院",
        33.70310,
        133.26450,
        120,
        "mon-fri 09:00-12:00,14:00-17:00",
    ),
    PlaceSpec(
        "clinic-1",
        "clinic",
        "架空なかまち診療所",
        33.70240,
        133.25620,
        60,
        "mon,tue,thu,fri 09:00-12:00,15:00-18:00; sat 09:00-12:00",
    ),
    PlaceSpec(
        "super-1", "supermarket", "架空マート駅前店", 33.70180, 133.25960, 40, "daily 09:00-20:00"
    ),
    PlaceSpec(
        "super-2", "supermarket", "架空ストア東町店", 33.70250, 133.26380, 40, "daily 10:00-19:00"
    ),
    PlaceSpec(
        "office-1", "city_office", "架空町役場", 33.70250, 133.26040, 30, "mon-fri 08:30-17:15"
    ),
    PlaceSpec(
        "pharm-1",
        "pharmacy",
        "架空ひまわり薬局",
        33.70200,
        133.26150,
        20,
        "mon-fri 09:00-18:00; sat 09:00-13:00",
    ),
    PlaceSpec(
        "comm-1",
        "community_center",
        "架空町ふれあいセンター",
        33.70220,
        133.26080,
        90,
        "tue-sat 09:00-17:00",
    ),
    PlaceSpec(
        "senior-1",
        "senior_center",
        "架空町老人福祉センター",
        33.70260,
        133.25800,
        120,
        "mon-sat 09:00-16:00",
    ),
]


@dataclass(frozen=True)
class HomeSpec:
    id: str
    label: str
    aliases: list[str]
    lat: float
    lon: float
    scenario: str
    expected: str  # 想定する結果（green / yellow / red）
    note: str
    reading: str


# 見本の家のある市町村（架空）
TOWN_NAME = "架空町（SAMPLE）"
TOWN_READING = "かくうちょう"

HOMES: list[HomeSpec] = [
    HomeSpec(
        "home-station",
        "架空町本町1-2（SAMPLE）",
        ["駅前の家", "本町1-2"],
        33.70245,
        133.25985,
        "near_station",
        "green",
        "架空町駅前バス停まで約30m。行き先はすべて1番（平日8本）の沿線",
        "えきまえのいえ",
    ),
    HomeSpec(
        "home-hill",
        "架空町坂上3-5（SAMPLE）",
        ["坂の上の家", "坂上3-5"],
        33.70620,
        133.25850,
        "hilltop",
        "yellow",
        "坂下バス停まで約450m・高低差約80mの坂道（架空坂）。帰りの上り坂が負担",
        "さかのうえのいえ",
    ),
    HomeSpec(
        "home-hamlet",
        "架空町奥集落7（SAMPLE）",
        ["奥集落の家", "奥集落7"],
        33.70760,
        133.25150,
        "remote_hamlet",
        "red",
        "2番は平日3本（町へ朝2本、集落へ19時台1本）、土日は町へ行く便なし",
        "おくしゅうらくのいえ",
    ),
]

# 将来推計の75歳以上人口（架空）。行 0 が南（谷）、列 0 が西
MESH_POP_75PLUS: list[list[float]] = [
    [18, 32, 45, 60, 38],
    [12, 20, 28, 35, 22],
    [6, 10, 14, 9, 7],
    [9, 4, 3, 2, 1],
]


# 自治体向け地図の見本の色（架空）。行 0 が南、列 0 が西。
# 計算した結果ではなく、見本の住所3軒の結果
# （駅前＝GREEN・坂上＝YELLOW・奥集落＝RED）に合わせて決めた色。
# 本物はメッシュごとに「車なしの1週間」を一括計算して作る（docs/open-questions.md #33）
MESH_STATUS: list[list[str]] = [
    ["YELLOW", "GREEN", "GREEN", "GREEN", "YELLOW"],
    ["YELLOW", "GREEN", "GREEN", "GREEN", "GREEN"],
    ["RED", "YELLOW", "YELLOW", "YELLOW", "RED"],
    ["RED", "RED", "YELLOW", "RED", "RED"],
]


@dataclass(frozen=True)
class SupportSpec:
    municipality_code: str
    support_id: str
    provider: str
    modes: str
    agency_ids: str
    type: str
    area_label: str
    service_names: str
    value_unit: str
    value_min: str
    value_max: str
    min_age: str
    residence_required: str
    needs_driving_history_certificate: str
    other_conditions: str
    how_to_apply: str


SUPPORT_RULES: list[SupportSpec] = [
    SupportSpec(
        MUNICIPALITY_CODE,
        "sample-bus-half",
        "架空町（SAMPLE）",
        "bus",
        AGENCY_ID,
        "half_fare",
        "架空町内",
        "架空町線|奥集落線",
        "percent",
        "50",
        "50",
        "65",
        "true",
        "true",
        "",
        "架空町役場の窓口で運転経歴証明書を見せて申請（SAMPLE）",
    ),
    SupportSpec(
        MUNICIPALITY_CODE,
        "sample-taxi-voucher",
        "架空町（SAMPLE）",
        "taxi",
        "",
        "annual_voucher",
        "架空町内",
        "",
        "yen",
        "6000",
        "6000",
        "65",
        "true",
        "true",
        "年度ごとに1回交付",
        "架空町役場の窓口で申請（SAMPLE）",
    ),
    SupportSpec(
        PREFECTURE_WIDE_CODE,
        "sample-pref-taxi-10off",
        "架空県タクシー協会（SAMPLE）",
        "taxi",
        "",
        "percent_off",
        "架空県全域",
        "",
        "percent",
        "10",
        "10",
        "",
        "",
        "true",
        "乗車時に運転経歴証明書を見せる",
        "乗車時に提示（SAMPLE）",
    ),
]


# --- 「車なしの1週間」の見本の入力（期待値 data/fixtures/expected/ を作るのに使う） ---


@dataclass(frozen=True)
class SampleRequest:
    home_id: str
    expected: str  # 結果の見どころ
    request: dict[str, object]  # RehearsalRequest の形（home は HOMES から入れる）


# 3軒とも同じ用事。歩ける距離と坂の避け方だけを変える
SAMPLE_ERRANDS: list[dict[str, object]] = [
    {"category": "hospital", "times_per_week": 1},
    {"category": "supermarket", "times_per_week": 2},
    {"category": "clinic", "times_per_week": 1, "window": {"start": "15:00", "end": "18:00"}},
]

SAMPLE_REQUESTS: list[SampleRequest] = [
    SampleRequest(
        "home-station",
        "緑が多い（駅前から1番のバスで行ける）",
        {
            "errands": SAMPLE_ERRANDS,
            "walk": {"max_meters": 1000, "avoid_steep": False},
            "age_group": "75_84",
            "family_pickup_days": [],
        },
    ),
    SampleRequest(
        "home-hill",
        "坂で黄が出る（急坂を避けると、帰りの上り坂が使えない）",
        {
            "errands": SAMPLE_ERRANDS,
            "walk": {"max_meters": 1000, "avoid_steep": True},
            "age_group": "75_84",
            "family_pickup_days": [],
        },
    ),
    SampleRequest(
        "home-hamlet",
        "赤が出る（歩けるのは500mまで。2番は朝だけで、1番のバス停は遠い）",
        {
            "errands": SAMPLE_ERRANDS,
            "walk": {"max_meters": 500, "avoid_steep": False},
            "age_group": "85_plus",
            "family_pickup_days": ["sat"],
        },
    ),
]
