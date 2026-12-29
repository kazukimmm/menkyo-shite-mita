"""OTP まわりの pipeline：グラフの置き場の準備・OSM の PBF・経路シナリオ作り（OTP は使わない）。"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import osmium
import pytest

from rehearsal.adapters.common import ROUTING_SCENARIOS_DIR
from rehearsal.adapters.routing import OTP_VERSION, FakeRoutingEngine
from rehearsal.adapters.routing.scenarios import RoutingScenario
from rehearsal.core.routing import walk_only_itinerary
from rehearsal.domain import (
    CarRoute,
    DatasetStatus,
    DepartureSearch,
    Itinerary,
    Leg,
    LegMode,
    Location,
    TimeMode,
    WalkOptions,
)
from rehearsal.regions import load_region
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.settings import find_repo_root
from rehearsal_pipeline import otp
from rehearsal_pipeline.fixtures.build import OSM_PBF_FILE, write_osm_pbf
from rehearsal_pipeline.perf import WALK_CHOICES
from rehearsal_pipeline.routing_scenarios import (
    REFERENCE_DAYS,
    RESPONSE_SAMPLES,
    build_scenarios,
    sample_pairs,
    write_scenarios,
)

ROOT = find_repo_root()
FIXTURES = ROOT / "data" / "fixtures"


def _sample_region_id() -> str:
    return next(
        p.stem
        for p in sorted((ROOT / "config" / "regions").glob("*.yaml"))
        if load_region(ROOT / "config" / "regions", p.stem).is_sample
    )


def test_osm_pbf_is_up_to_date(tmp_path: Path) -> None:
    out = tmp_path / "x.osm.pbf"
    write_osm_pbf(FIXTURES / "osm" / "sample.osm", out)
    assert out.read_bytes() == (FIXTURES / OSM_PBF_FILE).read_bytes(), "make fixtures で作り直す"
    source = osmium.io.FileBuffer(out.read_bytes(), "pbf")
    highways = {
        o.tags.get("highway") for o in osmium.FileProcessor(source) if isinstance(o, osmium.osm.Way)
    }
    assert "footway" in highways


def test_prepare_sample_graph_dir(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    shutil.copytree(
        ROOT / "infra" / "otp", root / "infra" / "otp", ignore=shutil.ignore_patterns("graphs")
    )
    shutil.copytree(FIXTURES, root / "data" / "fixtures")
    region = load_region(ROOT / "config" / "regions", _sample_region_id())
    paths = otp.OtpPaths(root)

    written = {p.name for p in otp.prepare_graph_dir(paths, region)}

    assert {"build-config.json", "router-config.json", otp.DEM_NAME} <= written
    assert any("gtfs" in name and name.endswith(".zip") for name in written)
    assert any(name.endswith(".osm.pbf") for name in written)
    config = json.loads((paths.graph_dir(region.id) / "build-config.json").read_text("utf-8"))
    assert config["fares"] == "gtfs"
    assert config["dem"][0]["source"] == otp.DEM_NAME


def test_prepare_real_region_without_data_explains(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    shutil.copytree(
        ROOT / "infra" / "otp", root / "infra" / "otp", ignore=shutil.ignore_patterns("graphs")
    )
    region = next(
        load_region(ROOT / "config" / "regions", p.stem)
        for p in sorted((ROOT / "config" / "regions").glob("*.yaml"))
        if not load_region(ROOT / "config" / "regions", p.stem).is_sample
    )
    with pytest.raises(FileNotFoundError, match="GTFS"):
        otp.prepare_graph_dir(otp.OtpPaths(root), region)


def test_jar_and_image_use_the_same_version() -> None:
    assert otp.OTP_VERSION == OTP_VERSION
    assert OTP_VERSION in otp.OTP_JAR_URL
    assert f"opentripplanner/opentripplanner:{OTP_VERSION}" == otp.DOCKER_IMAGE
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert otp.DOCKER_IMAGE in compose
    # AWS で使うイメージ（infra/otp/Dockerfile）と、pipeline のイメージに入れる jar も同じ版
    otp_dockerfile = (ROOT / "infra" / "otp" / "Dockerfile").read_text(encoding="utf-8")
    assert f"FROM {otp.DOCKER_IMAGE}" in otp_dockerfile
    pipeline_dockerfile = (ROOT / "pipeline" / "Dockerfile").read_text(encoding="utf-8")
    assert otp.OTP_JAR_URL in pipeline_dockerfile
    assert f"--checksum=sha256:{otp.OTP_JAR_SHA256}" in pipeline_dockerfile
    assert f"/app/.cache/otp/{otp.OTP_JAR}" in pipeline_dockerfile


def test_java_version_is_read_from_java_dash_version(monkeypatch: pytest.MonkeyPatch) -> None:
    class Result:
        stdout = ""
        stderr = 'openjdk version "25.0.5" 2026-10-21 LTS'

    import subprocess

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Result())
    assert otp.java_major_version("java") == 25


class StubEngine:
    """出発時刻に応じて、その後のバス2本と徒歩1本を返す（OTP の代わり）。"""

    name = "stub"

    def __init__(self, departures: list[datetime]) -> None:
        self.departures = departures
        self.calls = 0

    implemented = True

    def describe(self) -> DatasetStatus:
        return DatasetStatus(name="stub", count=None)

    def check(self) -> None:
        return None

    def plan_transit(
        self,
        origin: Location,
        destination: Location,
        time_mode: TimeMode,
        when: datetime,
        walk_options: WalkOptions,
    ) -> list[Itinerary]:
        self.calls += 1
        result = [walk_only_itinerary(origin, destination, time_mode, when, walk_options)]
        for dep in [d for d in self.departures if d >= when][:2]:
            leg = Leg(
                id=f"bus-{dep:%H%M}",
                mode=LegMode.BUS,
                from_name="a",
                to_name="b",
                start_time=dep,
                end_time=dep + timedelta(minutes=10),
                distance_m=1000,
                geometry="",
                route_id="R",
                trip_id=f"T{dep:%H%M}",
                fare_yen=100,
            )
            result.append(Itinerary(start_time=dep, end_time=leg.end_time, legs=[leg]))
        return result

    def search_departures(
        self,
        origin: Location,
        destination: Location,
        earliest: datetime,
        search_window: timedelta,
        walk_options: WalkOptions,
    ) -> DepartureSearch:
        """OTP と同じく、時間帯の中の便だけを返す。"""
        end = earliest + search_window
        found = self.plan_transit(origin, destination, TimeMode.DEPART, earliest, walk_options)
        return DepartureSearch(
            itineraries=[it for it in found if not it.has_transit or it.start_time <= end],
            none_in_window=not any(earliest <= d <= end for d in self.departures),
        )

    def plan_car(self, origin: Location, destination: Location) -> CarRoute:
        raise NotImplementedError


def test_build_scenarios_collects_whole_day_and_reads_back(tmp_path: Path) -> None:
    region = load_region(ROOT / "config" / "regions", _sample_region_id())
    from zoneinfo import ZoneInfo

    from rehearsal_pipeline.routing_scenarios import REFERENCE_WEEKDAY

    tz = ZoneInfo(region.timezone)
    # 朝の便と、間が3時間あいた夕方の便（探す幅を越えても見つけられるか）
    clocks = [(6, 30), (7, 0), (8, 0), (17, 0), (19, 10)]
    departures = [datetime(*REFERENCE_WEEKDAY.timetuple()[:3], h, m, tzinfo=tz) for h, m in clocks]
    pairs = sample_pairs()[:2]
    scenarios = build_scenarios(StubEngine(departures), timezone=region.timezone, pairs=pairs)

    assert len(scenarios) == 2
    for s in scenarios:
        assert s.is_sample and "架空" in s.note and OTP_VERSION in s.source
        assert [it.start_time for it in s.transit_itineraries] == departures
        assert s.walk_only is not None

    written = write_scenarios(scenarios, tmp_path / "routing")
    again = write_scenarios(scenarios, tmp_path / "routing")
    assert [p.read_bytes() for p in written] == [p.read_bytes() for p in again]
    loaded = [RoutingScenario.model_validate_json(p.read_bytes()) for p in written]
    assert loaded == scenarios


def test_saved_scenarios_cover_every_sample_pair() -> None:
    files = {p.name for p in (ROOT / ROUTING_SCENARIOS_DIR).glob("*.json")}
    expected = {
        f"{day_type}__{a.id}__{b.id}.json"
        for day_type, _ in REFERENCE_DAYS
        for a, b in sample_pairs()
    }
    assert files == expected, "make otp-up のあと make routing-scenarios で作り直す"
    assert {s.file_name for s in RESPONSE_SAMPLES} == {
        p.name for p in (FIXTURES / "otp_responses").glob("*.json")
    }
    engine = FakeRoutingEngine([], timezone="UTC")
    assert engine.describe().count == 0


def test_stop_search_covers_the_longest_walk_on_the_screen() -> None:
    """停留所を探す範囲（OTP）が、画面で選べる最長の歩ける距離より狭くならない。"""
    root = find_repo_root()
    config = json.loads((root / "infra/otp/router-config.json").read_text(encoding="utf-8"))
    minutes = int(config["routingDefaults"]["accessEgress"]["maxDuration"].removesuffix("m"))
    speed = load_rehearsal_settings(root / "config").walk_speed_mps
    assert minutes * 60 * speed > max(WALK_CHOICES)
