"""fetch-gtfs と validate-gtfs。"""

from __future__ import annotations

import csv
import tempfile
import zipfile
from collections.abc import Mapping
from datetime import date
from io import BytesIO, StringIO
from pathlib import Path

from rehearsal.adapters.gtfs_calendar import (
    CALENDAR,
    CALENDAR_DATES,
    FEED_INFO,
    parse_feed_info,
    parse_service_calendar,
)
from rehearsal.adapters.rail_fares import parse_rail_fares
from rehearsal.core.base_week import FeedPeriod, expired_feeds, last_day
from rehearsal.data_files import CLEAN_GTFS, FEED_STATUS_KEY, RAIL_FARES_KEY, feed_status_json
from rehearsal.domain.dataset import FeedState, FeedStatus, FeedStatusFile
from rehearsal.rehearsal_config import load_holidays, load_rehearsal_settings
from rehearsal_pipeline.fares import apply_fare_table, has_fares, parse_fare_table, table_path
from rehearsal_pipeline.gtfs import zip_gtfs
from rehearsal_pipeline.sources import Fetcher, GtfsValidator
from rehearsal_pipeline.stages import PipelineContext, Report

RAW_GTFS = "raw/gtfs"
ODPT_KEY_PARAM = "acl:consumerKey"


def _fixture_zip(ctx: PipelineContext) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        out = zip_gtfs(ctx.repo_path("data", "fixtures", "gtfs"), Path(tmp) / "feed.zip")
        return out.read_bytes()


def _check_zip(data: bytes) -> None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            if not any(n.endswith(".txt") for n in zf.namelist()):
                raise ValueError("GTFS の表（.txt）がありません")
    except zipfile.BadZipFile as e:
        raise ValueError("zip ではありません") from e


def manual_zip(folder: Path) -> tuple[bytes | None, list[str]]:
    """手で作った GTFS の表をまとめた zip と、位置が空欄の停留所の名前。位置が欠けていれば None。"""
    text = (folder / "stops.txt").read_text(encoding="utf-8-sig")
    blank = [
        r["stop_name"]
        for r in csv.DictReader(StringIO(text))
        if not (r.get("stop_lat") and r.get("stop_lon"))
    ]
    if blank:
        return None, blank
    with tempfile.TemporaryDirectory() as tmp:
        return zip_gtfs(folder, Path(tmp) / "feed.zip").read_bytes(), []


def copy_rail_fares(ctx: PipelineContext, report: Report) -> None:
    """手で作った鉄道の運賃表を確かめて、API が読む置き場に写す。無ければ前回のものを消す。"""
    source = ctx.region.rail_fares
    if source is None:
        return
    path = ctx.repo_path(*source.path.split("/"))
    if not path.is_file():
        ctx.store.delete(RAIL_FARES_KEY)
        report.skip(
            "鉄道の運賃表",
            "ファイルが無いためスキップ（鉄道の区間は「鉄道運賃不明」になる）",
            f"{source.path} を置く（GitHub には入っていない。data/manual/README.md）",
        )
        return
    text = path.read_text(encoding="utf-8-sig")
    table = parse_rail_fares(text, source, name=ctx.rel(path))
    ctx.store.write_bytes(RAIL_FARES_KEY, text.encode("utf-8"))
    report.read(ctx.rel(path))
    report.wrote(RAIL_FARES_KEY)
    report.count("rail_fares", len(table.fares))


def fetch_gtfs(
    ctx: PipelineContext, report: Report, *, fetcher: Fetcher, refresh: bool = False
) -> None:
    region = ctx.region
    file = f"config/regions/{region.id}.yaml"
    odpt_key = ctx.settings.odpt_api_key.get_secret_value() if ctx.settings.odpt_api_key else ""
    fetched = 0
    for feed in region.gtfs_feeds:
        key = f"{RAW_GTFS}/{feed.id}.zip"
        item = f"GTFS：{feed.name}（{feed.id}）"
        if region.is_sample:
            data = _fixture_zip(ctx)
            report.read("data/fixtures/gtfs")
        elif feed.source == "none":
            report.skip(
                item,
                "公開された GTFS が見つからないためスキップ",
                f"公開されたら {file} の {feed.id} に source・url・license を入れる"
                "（docs/open-questions.md）",
            )
            continue
        elif feed.source == "manual":
            folder = ctx.repo_path(*feed.path.split("/"))
            if not (folder / "stops.txt").is_file():
                ctx.store.delete(key)
                report.skip(
                    item,
                    "手で作ったファイルが無いためスキップ",
                    f"{feed.path} に GTFS の表を置く"
                    "（GitHub には入っていない。data/manual/README.md）",
                )
                continue
            zipped, blank = manual_zip(folder)
            if zipped is None:
                ctx.store.delete(key)
                report.skip(
                    item,
                    f"位置が空欄の停留所が {len(blank)} か所あるためスキップ",
                    f"rehearsal-pipeline fill-rail-stations --region {region.id} を動かす",
                )
                continue
            data = zipped
            report.read(feed.path)
        elif not feed.url:
            how = (
                f"ODPT の鍵を取り、{file} の {feed.id} に ODPT の url を入れる"
                if feed.source == "odpt"
                else f"{file} の gtfs_feeds の {feed.id} に url と license を入れる"
            )
            report.skip(item, "URL が未設定のためスキップ", how)
            continue
        elif not feed.license:
            # ライセンスが分からないものは使わない（docs/open-questions.md に書く）
            report.skip(
                item,
                "ライセンスが分からないため使わない",
                f"提供者にライセンスを確かめ、{file} の {feed.id} の license に入れる",
            )
            continue
        elif feed.requires_odpt_key and not odpt_key:
            report.skip(
                f"GTFS：{feed.name}（{feed.id}）",
                "ODPT_API_KEY が未設定のためスキップ",
                ".env の ODPT_API_KEY に公共交通オープンデータセンターの鍵を入れる",
            )
            continue
        elif ctx.store.exists(key) and not refresh:
            report.read(f"{feed.id}：前回取得したもの（--refresh で取り直す）")
            fetched += 1
            continue
        else:
            params = {ODPT_KEY_PARAM: odpt_key} if feed.requires_odpt_key else None
            data = fetcher.get(feed.url, params=params)
            report.read(feed.url.split("?", 1)[0])
        _check_zip(data)
        ctx.store.write_bytes(key, data)
        report.wrote(key)
        fetched += 1
    copy_rail_fares(ctx, report)
    report.count("feeds_configured", len(region.gtfs_feeds))
    report.count("feeds_fetched", fetched)


def with_fare_table(ctx: PipelineContext, report: Report, feed_id: str, key: str) -> bytes:
    """運賃ファイルの無いフィードに、補助テーブル（data/manual/fares/<フィードID>.csv）の運賃を足す。"""
    data = ctx.store.read_bytes(key)
    path = table_path(ctx.repo_root, feed_id)
    if has_fares(data) or not path.exists():
        return data
    rows = parse_fare_table(path.read_text(encoding="utf-8"), name=ctx.rel(path))
    report.read(ctx.rel(path))
    if not rows:
        return data
    applied = apply_fare_table(data, rows)
    report.count(f"fare_table_rules:{feed_id}", applied.rules)
    if applied.unknown_routes:
        report.warn(
            f"{ctx.rel(path)}：GTFS に無い路線 {len(applied.unknown_routes)} 件（飛ばしました）"
        )
    if applied.unknown_stops:
        report.warn(
            f"{ctx.rel(path)}：GTFS に無い停留所 {len(applied.unknown_stops)} 件（飛ばしました）"
        )
    return applied.data


def feed_period(name: str, data: bytes) -> tuple[FeedPeriod, date | None]:
    """時刻表の運行日と有効期間。戻り値は（期限の判断に使うもの, 始まりの日）。"""
    with zipfile.ZipFile(BytesIO(data)) as zf:
        names = set(zf.namelist())

        def text(n: str) -> str | None:
            return zf.read(n).decode("utf-8-sig") if n in names else None

        calendar = parse_service_calendar(text(CALENDAR), text(CALENDAR_DATES))
        info = parse_feed_info(name, text(FEED_INFO) or "")
    return FeedPeriod(calendar=calendar, end=info.end if info else None), (
        info.start if info else None
    )


def exclude_expired(ctx: PipelineContext, report: Report, feeds: Mapping[str, bytes]) -> list[str]:
    """計算に使う週より前に期限が切れる時刻表を選び、時刻表の一覧（FEED_STATUS_KEY）に書く。

    feeds は 置き場の key → 中身。取り込まない key を返す。
    """
    if not feeds:
        ctx.store.delete(FEED_STATUS_KEY)
        return []
    names = {f.id: f.name for f in ctx.region.gtfs_feeds}
    ids = {key: key.rsplit("/", 1)[-1].removesuffix(".zip") for key in feeds}
    periods = {key: feed_period(ids[key], data) for key, data in feeds.items()}
    settings = load_rehearsal_settings(ctx.settings.config_dir)
    expired, base = expired_feeds(
        {key: p for key, (p, _) in periods.items()},
        load_holidays(ctx.settings.config_dir),
        settings.base_week_start,
        settings.base_week_search_weeks,
    )
    states = [
        FeedState(
            id=ids[key],
            name=names.get(ids[key], ids[key]),
            status=FeedStatus.EXPIRED if key in expired else FeedStatus.USED,
            valid_from=start,
            valid_to=last_day(period),
        )
        for key, (period, start) in sorted(periods.items())
    ]
    for s in states:
        if s.status is FeedStatus.EXPIRED:
            report.warn(
                f"{s.name}（{s.id}）：対象外（時刻表の期限切れ）。期限 {s.valid_to} が、"
                f"計算に使う週（{base.dates[0]}〜{base.dates[-1]}）の終わりより前"
            )
    status = FeedStatusFile(
        base_week_start=base.dates[0], base_week_end=base.dates[-1], feeds=states
    )
    ctx.store.write_bytes(FEED_STATUS_KEY, feed_status_json(status).encode("utf-8"))
    report.wrote(FEED_STATUS_KEY)
    report.count("feeds_expired", len(expired))
    return expired


def validate_gtfs(ctx: PipelineContext, report: Report, *, validator: GtfsValidator) -> None:
    feeds = sorted(k for k in ctx.store.list_keys(RAW_GTFS) if k.endswith(".zip"))
    use_errors = ctx.config.gtfs_validation.use_feeds_with_errors
    report.read("config/pipeline.yaml（gtfs_validation）")
    if not feeds:
        report.warn("取り込んだ GTFS がありません（fetch-gtfs で未設定のフィードは飛ばしています）")
    accepted: dict[str, bytes] = {}
    with_errors = 0
    undecided = 0
    decisions = {f.id: f.on_validation_errors for f in ctx.region.gtfs_feeds}
    for key in feeds:
        name = key.rsplit("/", 1)[-1]
        report.read(key)
        with tempfile.TemporaryDirectory() as tmp:
            summary = validator.validate(ctx.store.read_bytes(key), Path(tmp))
        # data-report がフィードごとのエラー数を読む
        report.count(f"errors:{name.removesuffix('.zip')}", summary.errors)
        if summary.errors:
            with_errors += 1
            codes = "、".join(f"{c} {n}件" for c, n in sorted(summary.error_codes.items()))
            decision = decisions.get(name.removesuffix(".zip"), "undecided")
            if decision == "undecided":
                undecided += 1
                use = use_errors
                how = "使う（use_feeds_with_errors: true）" if use else "使わない"
                how += "。中身を見て地域設定の on_validation_errors を決める"
            else:
                use = decision == "use"
                how = "使う" if use else "使わない"
                how += "（地域設定の on_validation_errors で決めた）"
            report.warn(f"{name}：エラー {summary.errors} 件（{codes}）。このフィードは{how}")
            if not use:
                continue
        out = f"{CLEAN_GTFS}/{name}"
        accepted[out] = with_fare_table(ctx, report, name.removesuffix(".zip"), key)
    for out in exclude_expired(ctx, report, accepted):
        del accepted[out]
    for out, data in accepted.items():
        ctx.store.write_bytes(out, data)
        report.wrote(out)
    # 前回 clean に入れたが、今回は使わないフィードを消す（何度動かしても同じ結果にする）
    for old in ctx.store.list_keys(CLEAN_GTFS):
        if old not in accepted:
            ctx.store.delete(old)
            report.warn(f"{old} は今回の検証で使わないので消しました")
    report.count("feeds_validated", len(feeds))
    report.count("feeds_with_errors", with_errors)
    report.count("feeds_with_undecided_errors", undecided)
    report.count("feeds_accepted", len(accepted))
    report.read(f"検証ツール：{validator.name}")
    if validator.name == "basic":
        report.warn("gtfs-validator（Java）が使えないため、簡単な検証だけをしました")
