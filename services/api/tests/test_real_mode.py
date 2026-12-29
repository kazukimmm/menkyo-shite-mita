"""DATA_MODE=real：サンプルを読まない。支援ルールの CSV が空でも落ちず「0件（未入力）」と分かる。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rehearsal.adapters.common import (
    FIXTURES_DIR,
    SUPPORT_RULES_MANUAL,
    DataFileError,
    DataNotReadyError,
    SamplePolicy,
)
from rehearsal.adapters.factory import build_adapters
from rehearsal.adapters.geocoder import UnavailableGeocoder
from rehearsal.adapters.real_parts import adapter_classes, unimplemented_adapters
from rehearsal.adapters.storage import LocalStorage
from rehearsal.adapters.support_rules import SUPPORT_RULE_COLUMNS, CsvSupportRuleRepository
from rehearsal.core.support import MSG_EMPTY_TABLE, MSG_NEEDS_REVIEW, summarize_support_rules
from rehearsal.main import create_app
from rehearsal.settings import Settings

MakeSettings = Callable[..., Settings]
HEADER = ",".join(SUPPORT_RULE_COLUMNS) + "\n"


class RecordingStorage(LocalStorage):
    """どのファイルを読もうとしたかを覚える。"""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.touched: list[str] = []

    def read_bytes(self, key: str) -> bytes:
        self.touched.append(key)
        return super().read_bytes(key)

    def exists(self, key: str) -> bool:
        self.touched.append(key)
        return super().exists(key)


def _repo(tmp_path: Path, text: str | None, policy: SamplePolicy) -> CsvSupportRuleRepository:
    storage = LocalStorage(tmp_path)
    if text is not None:
        storage.write_bytes("rules.csv", text.encode("utf-8"))
    return CsvSupportRuleRepository(
        storage, "rules.csv", prefecture_wide_code="39000", policy=policy
    )


def test_header_only_csv_reports_empty(tmp_path: Path) -> None:
    repo = _repo(tmp_path, HEADER, SamplePolicy.EXCLUDE)
    assert repo.is_empty()
    assert repo.find_by_municipality("39201") == []
    status = repo.describe()
    assert (status.count, status.note) == (0, MSG_EMPTY_TABLE)
    summary = summarize_support_rules([], table_is_empty=True)
    assert summary.assumptions == [MSG_EMPTY_TABLE]


def _manual_rules_count(settings: Settings) -> int:
    repo = CsvSupportRuleRepository(
        LocalStorage(settings.repo_root),
        SUPPORT_RULES_MANUAL,
        prefecture_wide_code=settings.load_region().prefecture_wide_code,
        policy=SamplePolicy.EXCLUDE,
    )
    return repo.describe().count or 0


def test_real_mode_reads_manual_rules_without_touching_samples(
    make_settings: MakeSettings, tmp_path: Path
) -> None:
    settings = make_settings(data_mode="real")
    # pipeline を動かす前（行き先・行政区域・メッシュが無い）の状態
    rules = LocalStorage(settings.repo_root).read_bytes(SUPPORT_RULES_MANUAL)
    storage = RecordingStorage(tmp_path)
    storage.write_bytes(SUPPORT_RULES_MANUAL, rules)
    adapters = build_adapters(settings, storage=storage)

    assert not adapters.region.is_sample
    # 全データの状態を出しても落ちない。サンプルには一切触れない
    datasets = {d.name: d for d in adapters.datasets()}
    assert datasets["返納支援ルール"].count == _manual_rules_count(settings)
    assert datasets["行き先"].count is None
    assert SUPPORT_RULES_MANUAL in storage.touched
    assert not [k for k in storage.touched if k.startswith(FIXTURES_DIR)]


def test_real_mode_health_is_ok(make_settings: MakeSettings) -> None:
    settings = make_settings(data_mode="real")
    with TestClient(create_app(settings)) as client:
        body = client.get("/health").json()
    assert body["status"] == "ok"
    support = next(d for d in body["datasets"] if d["name"] == "返納支援ルール")
    assert support["count"] == _manual_rules_count(settings)
    assert support["is_sample"] is False


def test_real_mode_rejects_sample_region(make_settings: MakeSettings) -> None:
    with pytest.raises(ValueError, match="架空の地域"):
        make_settings(data_mode="real", region="sample").load_region()


def test_real_mode_does_not_use_sample_addresses(make_settings: MakeSettings) -> None:
    adapters = build_adapters(make_settings(data_mode="real"))
    assert isinstance(adapters.geocoder, UnavailableGeocoder)
    assert adapters.geocoder.search("架空町本町1-2") == []


def test_missing_real_data_says_what_to_run(make_settings: MakeSettings, tmp_path: Path) -> None:
    adapters = build_adapters(make_settings(data_mode="real"), storage=LocalStorage(tmp_path))
    box = adapters.region.bbox
    with pytest.raises(DataNotReadyError, match="extract-places"):
        adapters.places.find_nearby(box.south, box.west, radius_m=1000)
    with pytest.raises(DataNotReadyError, match="fetch-mesh-population"):
        adapters.meshes.list_cells()
    with pytest.raises(DataNotReadyError, match="fetch-municipalities"):
        adapters.municipalities.resolve(box.south, box.west)


def test_api_answers_503_before_data_is_loaded(make_settings: MakeSettings, tmp_path: Path) -> None:
    settings = make_settings(data_mode="real")
    adapters = build_adapters(settings, storage=LocalStorage(tmp_path))
    box = adapters.region.bbox
    at = {"lat": (box.south + box.north) / 2, "lon": (box.west + box.east) / 2}
    with TestClient(create_app(settings, adapters)) as client:
        res = client.get("/places", params=at)
    assert res.status_code == 503
    assert res.json() == {"detail": "必要なデータがまだ取り込まれていません"}


def test_no_adapter_is_a_skeleton() -> None:
    assert len(adapter_classes()) >= 8
    assert unimplemented_adapters() == []


def test_unimplemented_adapter_is_reported() -> None:
    class Skeleton:
        implemented = False

    assert unimplemented_adapters([Skeleton, CsvSupportRuleRepository]) == ["Skeleton"]


def test_missing_csv_is_also_empty(tmp_path: Path) -> None:
    repo = _repo(tmp_path, None, SamplePolicy.EXCLUDE)
    assert repo.is_empty()
    assert repo.describe().note == MSG_EMPTY_TABLE


ROWS = (
    "39201,city-bus,高知市,bus|tram,tosaden,39201,half_fare,市内,,percent,50,50,"
    "false,,65,true,true,,窓口,https://example.jp/a,2026-12-01,false\n"
    "39201,city-fee,高知市,other,,,fee_subsidy,市内,,yen,1000,1000,"
    "true,手数料か要確認,,,,,窓口,https://example.jp/b,2026-12-01,false\n"
    "39000,pref-taxi,県協会,taxi,,,unknown,県内,,none,,,"
    ",,,,,,,https://example.jp/c,,false\n"
    "39201,sample-row,架空,bus,,,half_fare,,,percent,50,50,"
    "false,,,,,,,SAMPLE,,true\n"
)


def test_review_and_cost_rules(tmp_path: Path) -> None:
    repo = _repo(tmp_path, HEADER + ROWS, SamplePolicy.EXCLUDE)
    rules = repo.find_by_municipality("39201")
    # 市町村の分 + 県全域の分。サンプルの行は real では読まない
    assert [r.support_id for r in rules] == ["city-bus", "city-fee", "pref-taxi"]
    pref = rules[2]
    assert pref.needs_review is True  # 空欄は要確認

    summary = summarize_support_rules(rules, table_is_empty=repo.is_empty())
    assert summary.needs_review
    assert any(a.startswith(MSG_NEEDS_REVIEW) for a in summary.assumptions)
    # unknown と fee_subsidy は費用の計算に使わない
    assert [r.support_id for r in summary.cost_rules] == ["city-bus"]

    status = repo.describe()
    assert status.needs_review and status.count == 3
    assert "架空のサンプル 1 件は読み込まない" in (status.note or "")


def test_fixture_policy_rejects_unmarked_rows(tmp_path: Path) -> None:
    repo = _repo(tmp_path, HEADER + ROWS, SamplePolicy.ONLY)
    with pytest.raises(DataFileError, match="is_sample=true"):
        repo.find_by_municipality("39201")


def test_bad_row_reports_line_without_values(tmp_path: Path) -> None:
    bad = HEADER + "3920,x,高知市,bus,,half_fare,,,percent,,,false,,,,,,,u,,false\n"
    repo = _repo(tmp_path, bad, SamplePolicy.EXCLUDE)
    with pytest.raises(DataFileError, match="2 行目") as info:
        repo.is_empty()
    assert "municipality_code" in str(info.value)
