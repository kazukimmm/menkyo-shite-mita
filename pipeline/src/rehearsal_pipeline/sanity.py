"""結果の妥当性チェック（make sanity REGION=...）。

地域の代表地点（config/regions/<地域>.yaml の sanity_points）を自宅として、標準の用事セット
（config/pipeline.yaml の mesh.errands）で「車なしの1週間」を計算し、おかしな結果を警告する。

- 徒歩：直線距離から考えて短すぎる（速すぎる）／長すぎる
- バス・電車：運賃が 0 円、または極端に高い
- タクシー：道のりが直線距離より短い
- 帰りの便が行きの便より前

しきい値は config/pipeline.yaml の sanity。結果は置き場の build/reports/sanity.json と画面に出す。
地点は id と名前だけを出し、緯度経度は出さない（CLAUDE.md ルール7）。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from rehearsal.adapters.factory import Adapters
from rehearsal.core.geo import haversine_m
from rehearsal.core.polyline import decode_polyline
from rehearsal.domain import SanityPoint
from rehearsal.domain.rehearsal import RehearsalRequest, RehearsalResult
from rehearsal.domain.routing import TRANSIT_MODES, Leg, LegMode
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.service import simulate
from rehearsal_pipeline.config import SanityConfig
from rehearsal_pipeline.stages import REPORTS_DIR, PipelineContext

SANITY_KEY = f"{REPORTS_DIR}/sanity.json"


@dataclass(frozen=True)
class Finding:
    """おかしな結果1つ。"""

    point_id: str
    kind: str
    leg_id: str | None
    detail: str


@dataclass
class SanityReport:
    region: str
    points: int
    findings: list[Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skipped: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "region": self.region,
            "points": self.points,
            "findings": [asdict(f) for f in self.findings],
            "errors": self.errors,
            "skipped": self.skipped,
        }


def _straight_m(leg: Leg) -> float | None:
    points = decode_polyline(leg.geometry)
    if len(points) < 2:
        return None
    (lat1, lon1), (lat2, lon2) = points[0], points[-1]
    return haversine_m(lat1, lon1, lat2, lon2)


def check_leg(leg: Leg, cfg: SanityConfig, walk_speed_mps: float) -> list[tuple[str, str]]:
    """区間1つを確かめ、(種類, 説明) の一覧を返す。"""
    found: list[tuple[str, str]] = []
    seconds = (leg.end_time - leg.start_time).total_seconds()
    straight = _straight_m(leg)
    if leg.mode == LegMode.WALK and straight is not None and straight >= cfg.walk_min_check_m:
        if seconds <= 0 or straight / seconds > cfg.walk_max_speed_mps:
            found.append(
                (
                    "walk_too_short",
                    f"徒歩 {seconds / 60:.1f} 分で直線 {straight:.0f}m（速すぎる）",
                )
            )
        else:
            limit = straight / walk_speed_mps * cfg.walk_max_detour_ratio + cfg.walk_slack_seconds
            if seconds > limit:
                found.append(
                    (
                        "walk_too_long",
                        f"徒歩 {seconds / 60:.1f} 分で直線 {straight:.0f}m"
                        f"（目安の上限 {limit / 60:.0f} 分）",
                    )
                )
    if leg.mode in TRANSIT_MODES and leg.fare_yen is not None:
        if leg.fare_yen == 0:
            found.append(("fare_zero", f"{leg.mode.value} の運賃が 0 円"))
        elif leg.fare_yen > cfg.max_transit_fare_yen:
            found.append(
                (
                    "fare_too_high",
                    f"{leg.mode.value} の運賃が {leg.fare_yen} 円"
                    f"（上限 {cfg.max_transit_fare_yen} 円）",
                )
            )
    taxi_short = (
        leg.mode == LegMode.TAXI
        and straight is not None
        and straight > 0
        and leg.distance_m < straight * cfg.taxi_min_ratio
    )
    if taxi_short and straight is not None:
        found.append(
            (
                "taxi_shorter_than_straight",
                f"タクシーの道のり {leg.distance_m:.0f}m が直線 {straight:.0f}m より短い",
            )
        )
    return found


def check_result(
    point_id: str, result: RehearsalResult, cfg: SanityConfig, walk_speed_mps: float
) -> list[Finding]:
    """計算結果1つを確かめる（純粋な関数）。"""
    findings = [
        Finding(point_id, kind, leg.id, detail)
        for leg in result.legs
        for kind, detail in check_leg(leg, cfg, walk_speed_mps)
    ]
    for day in result.week:
        for visit in day.visits:
            out, back = visit.outbound, visit.return_trip
            if out is None or back is None:
                continue
            if back.start_time < out.end_time:
                findings.append(
                    Finding(
                        point_id,
                        "return_before_outbound",
                        back.leg_ids[0] if back.leg_ids else None,
                        f"{day.date} の {visit.category}：帰りの出発"
                        f" {back.start_time:%H:%M} が行きの到着 {out.end_time:%H:%M} より前",
                    )
                )
    return findings


def point_request(ctx: PipelineContext, point: SanityPoint) -> RehearsalRequest:
    cfg = ctx.config.mesh
    return RehearsalRequest.model_validate(
        {
            "home": {"lat": point.lat, "lon": point.lon},
            "errands": [
                {"category": e.category, "times_per_week": e.times_per_week} for e in cfg.errands
            ],
            "walk": {"max_meters": cfg.walk_max_meters, "avoid_steep": cfg.avoid_steep},
            "age_group": cfg.age_group,
        }
    )


Compute = Callable[[PipelineContext, Adapters, SanityPoint], RehearsalResult]


def _simulate(ctx: PipelineContext, adapters: Adapters, point: SanityPoint) -> RehearsalResult:
    rehearsal_settings = load_rehearsal_settings(ctx.settings.config_dir)
    return simulate(point_request(ctx, point), adapters, ctx.settings, rehearsal_settings)


def run_sanity(ctx: PipelineContext, *, compute: Compute | None = None) -> SanityReport:
    points = ctx.region.sanity_points
    report = SanityReport(region=ctx.region.id, points=len(points))
    if not points:
        report.skipped = (
            f"代表地点が未設定です（config/regions/{ctx.region.id}.yaml の sanity_points）"
        )
    else:
        adapters = ctx.adapters()
        walk_speed = load_rehearsal_settings(ctx.settings.config_dir).walk_speed_mps
        run = compute or _simulate
        for point in points:
            try:
                result = run(ctx, adapters, point)
            except Exception as e:
                # 例外の文に座標が入りうるので、種類だけを残す
                report.errors.append(
                    f"{point.id}（{point.label}）：計算に失敗（{type(e).__name__}）"
                )
                continue
            report.findings += check_result(point.id, result, ctx.config.sanity, walk_speed)
    ctx.store.write_text(
        SANITY_KEY, json.dumps(report.to_dict(), ensure_ascii=False, indent=1) + "\n"
    )
    return report


KIND_LABELS = {
    "walk_too_short": "徒歩が短すぎる",
    "walk_too_long": "徒歩が長すぎる",
    "fare_zero": "運賃が 0 円",
    "fare_too_high": "運賃が極端に高い",
    "taxi_shorter_than_straight": "タクシーが直線より短い",
    "return_before_outbound": "帰りが行きより前",
}


def format_report(report: SanityReport) -> str:
    lines = [f"結果の妥当性チェック（{report.region}、代表地点 {report.points} か所）"]
    if report.skipped:
        lines.append(f"スキップ：{report.skipped}")
        return "\n".join(lines)
    for error in report.errors:
        lines.append(f"失敗：{error}")
    if not report.findings:
        lines.append("おかしな結果は見つかりませんでした")
    for f in report.findings:
        label = KIND_LABELS.get(f.kind, f.kind)
        leg = f"（区間 {f.leg_id}）" if f.leg_id else ""
        lines.append(f"警告：{f.point_id}：{label}{leg}：{f.detail}")
    return "\n".join(lines)
