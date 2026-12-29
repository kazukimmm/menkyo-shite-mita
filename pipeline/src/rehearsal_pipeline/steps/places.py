"""extract-places：行き先マスター（clean/places/places.csv）を作る。

- OSM（clean/osm）から：スーパー（shop=supermarket）・薬局（amenity=pharmacy）・
  役場（amenity=townhall）
- 不動産情報ライブラリ API から：病院・診療所
  （REINFOLIB_API_KEY が空なら OSM の amenity=hospital/clinic/doctors）
- 国土数値情報から：公民館・市民センターと老人福祉センター（steps/facilities.py）
- 最後に手入力を重ねる（data/manual/places_override.csv。
  架空の地域は data/fixtures/places_sample.csv）：
  同じ id か、同じ種類で override_radius_m 以内なら置き換え、それ以外は足す
- その前に、もう無い店・二重の登録・種類の間違い（data/manual/places_closed.csv）を外す
"""

from __future__ import annotations

import csv
from collections.abc import Callable

from rehearsal.adapters.common import DataNotReadyError, describe_error
from rehearsal.core.geo import haversine_m
from rehearsal.data_files import PLACES_KEY, places_csv, row_to_place
from rehearsal.domain import Place, PlaceCategory
from rehearsal_pipeline.sources import ExternalPlace, Fetcher, MedicalFacilitySource
from rehearsal_pipeline.stages import PipelineContext, Report
from rehearsal_pipeline.steps.facilities import ID_PREFIX as KSJ_PREFIX
from rehearsal_pipeline.steps.facilities import facilities
from rehearsal_pipeline.steps.osm import clean_osm_key

MEDICAL = ("hospital", "clinic")
# 入所している人や職員のための医務室など、外から通う所ではないもの（名前で見分ける）
# 仮：docs/open-questions.md #95
NOT_FOR_VISITORS = ("医務室", "老人ホーム")


def _source_label(source_id: str) -> str:
    if source_id.startswith("osm-"):
        return "OSM"
    return "国土数値情報" if source_id.startswith(KSJ_PREFIX) else "不動産情報ライブラリ"


def open_to_visitors(place: ExternalPlace) -> bool:
    return place.category not in MEDICAL or not any(w in place.name for w in NOT_FOR_VISITORS)


def osm_category(tags: dict[str, str]) -> str | None:
    amenity = tags.get("amenity", "")
    if tags.get("shop") == "supermarket":
        return "supermarket"
    if amenity == "pharmacy" or tags.get("healthcare") == "pharmacy":
        return "pharmacy"
    if amenity == "townhall":
        return "city_office"
    if amenity == "hospital":
        return "hospital"
    if amenity in ("clinic", "doctors"):
        return "clinic"
    return None


def osm_places(data: bytes) -> list[ExternalPlace]:
    """点と、面（道で囲んだ建物など）の行き先。面は点の平均を位置にする。"""
    import osmium

    places: list[ExternalPlace] = []
    processor = osmium.FileProcessor(osmium.io.FileBuffer(data, "pbf")).with_locations()
    for obj in processor:
        if not isinstance(obj, (osmium.osm.Node, osmium.osm.Way)):
            continue
        tags = {t.k: t.v for t in obj.tags}
        category = osm_category(tags)
        name = tags.get("name", "").strip()
        if category is None or not name:
            continue
        if isinstance(obj, osmium.osm.Node):
            lat, lon = obj.location.lat, obj.location.lon
            source_id = f"osm-n{obj.id}"
        else:
            locs = [n.location for n in obj.nodes if n.location.valid()]
            if not locs:
                continue
            lat = sum(loc.lat for loc in locs) / len(locs)
            lon = sum(loc.lon for loc in locs) / len(locs)
            source_id = f"osm-w{obj.id}"
        places.append(ExternalPlace(source_id, category, name, round(lat, 7), round(lon, 7)))
    return sorted(places, key=lambda p: p.source_id)


def _read_override(name: str, text: str) -> list[Place]:
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    places = []
    for number, row in enumerate(csv.DictReader(lines), start=2):
        if not any((v or "").strip() for v in row.values()):
            continue
        try:
            places.append(row_to_place(row))
        except ValueError as e:
            raise describe_error(name, number, e) from e
    return places


def read_closed(name: str, text: str) -> set[str]:
    """places_closed.csv の id。"""
    ids: set[str] = set()
    for number, row in enumerate(csv.DictReader(text.splitlines()), start=2):
        if not any((v or "").strip() for v in row.values()):
            continue
        place_id = (row.get("id") or "").strip()
        if not place_id:
            raise ValueError(f"{name} の {number} 行目：id が空です")
        ids.add(place_id)
    return ids


def merge_override(
    base: list[Place], override: list[Place], radius_m: float
) -> tuple[list[Place], int, int]:
    """手入力を重ねる。戻り値は (結果, 置き換えた数, 足した数)。"""
    places = list(base)
    replaced = added = 0
    for new in override:
        # 同じ id があればそれ。無いときだけ、近くの同じ種類のもの
        hit = next((i for i, p in enumerate(places) if p.id == new.id), None)
        if hit is None:
            hit = next(
                (
                    i
                    for i, p in enumerate(places)
                    if p.category == new.category
                    and haversine_m(p.lat, p.lon, new.lat, new.lon) <= radius_m
                ),
                None,
            )
        if hit is None:
            places.append(new)
            added += 1
        else:
            places[hit] = new
            replaced += 1
    return places, replaced, added


def extract_places(
    ctx: PipelineContext,
    report: Report,
    *,
    medical: MedicalFacilitySource | None,
    fetcher: Fetcher,
) -> None:
    region = ctx.region
    cfg = ctx.config.places
    municipalities = ctx.adapters().municipalities

    osm: list[ExternalPlace] = []
    osm_key = clean_osm_key(region.id)
    if ctx.store.exists(osm_key):
        osm = osm_places(ctx.store.read_bytes(osm_key))
        report.read(osm_key)
    else:
        report.warn("OSM がありません（fetch-osm を飛ばしたため）。OSM からの行き先は0件です")

    external: list[ExternalPlace] = []
    if medical is None:
        report.skip(
            "医療機関（不動産情報ライブラリ API）",
            "REINFOLIB_API_KEY が未設定のためスキップ",
            ".env の REINFOLIB_API_KEY に不動産情報ライブラリ API の鍵を入れる",
        )
        report.warn("医療機関は OSM のみ（病院・診療所は OSM に載っているものだけ）")
    else:
        external = medical.facilities(region)
        report.read(medical.name)
        osm = [p for p in osm if p.category not in MEDICAL]

    # 架空の地域は、見本の行き先（places_sample.csv）に入っている
    centers = [] if region.is_sample else facilities(ctx, report, fetcher=fetcher)

    found_all = [*osm, *external, *centers]
    visitable = [p for p in found_all if open_to_visitors(p)]
    report.count("not_for_visitors", len(found_all) - len(visitable))

    resolve: Callable[[float, float], str | None] | None = None
    try:
        if municipalities.describe().count:
            resolve = municipalities.resolve
    except DataNotReadyError:
        pass
    if resolve is None:
        report.skip(
            "行政区域（市町村の境界）",
            "未取り込みのため、行き先の市町村が分からない",
            "fetch-municipalities を先に動かす",
        )
    places: list[Place] = []
    no_municipality = 0
    for found in visitable:
        code = resolve(found.lat, found.lon) if resolve else None
        if code is None:
            no_municipality += 1
            code = region.prefecture_wide_code
        places.append(
            Place(
                id=found.source_id,
                category=PlaceCategory(found.category),
                name=found.name,
                lat=found.lat,
                lon=found.lon,
                municipality_code=code,
                default_stay_minutes=cfg.default_stay_minutes.get(found.category, 60),
                open_windows=None,
                source=_source_label(found.source_id),
                is_sample=region.is_sample,
            )
        )
    if no_municipality:
        report.warn(
            f"市町村が分からない行き先が {no_municipality} 件（県外か、行政区域が未取り込み）。"
            f"県全域のコード {region.prefecture_wide_code} にしました"
        )

    closed_path = ctx.repo_path("data", "manual", "places_closed.csv")
    if not region.is_sample and closed_path.is_file():
        name = ctx.rel(closed_path)
        closed = read_closed(name, closed_path.read_text(encoding="utf-8-sig"))
        report.read(name)
        gone = closed - {p.id for p in places}
        if gone:
            report.warn(f"{name} の id が行き先に無い（もう消えた登録）：{'・'.join(sorted(gone))}")
        report.count("closed_removed", len(closed) - len(gone))
        places = [p for p in places if p.id not in closed]

    override_path = (
        ctx.repo_path("data", "fixtures", "places_sample.csv")
        if region.is_sample
        else ctx.repo_path("data", "manual", "places_override.csv")
    )
    override = (
        _read_override(ctx.rel(override_path), override_path.read_text(encoding="utf-8-sig"))
        if override_path.is_file()
        else []
    )
    report.read(ctx.rel(override_path))
    places, replaced, added = merge_override(places, override, cfg.override_radius_m)
    places.sort(key=lambda p: (p.category.value, p.id))
    text = places_csv(
        places,
        "架空 SAMPLE：架空町の行き先（OSM の見本と手入力の見本から作ったもの）"
        if region.is_sample
        else "",
    )
    ctx.store.write_text(PLACES_KEY, text)
    report.wrote(PLACES_KEY)
    report.count("from_osm", len(osm))
    report.count("from_reinfolib", len(external))
    report.count("from_facilities", len(centers))
    report.count("override_replaced", replaced)
    report.count("override_added", added)
    report.count("places", len(places))
    for category in (c.value for c in PlaceCategory if c is not PlaceCategory.OTHER):
        report.count(f"places_{category}", sum(1 for p in places if p.category == category))
    if not places:
        report.warn("行き先が0件です（OSM と手入力 data/manual/places_override.csv のどちらも空）")
