"""読み込んだデータの状態（件数・注意書き）。/health と起動ログで使う。"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from rehearsal.domain.common import Frozen


class DatasetStatus(Frozen):
    name: str
    count: int | None  # None は「読めない・まだ作っていない」
    note: str | None = None
    needs_review: bool = False
    is_sample: bool = False


class RealPart(Frozen):
    """DATA_MODE=real のときに使う部品1つの状態。"""

    name: str
    adapter: str
    implemented: bool
    # None は「件数では分からない」（外の住所検索・経路計算・置き場など）
    has_data: bool | None
    note: str | None = None


class FeedStatus(StrEnum):
    USED = "used"
    EXPIRED = "expired"  # 計算に使う週より前に期限が切れるので、取り込まない


class FeedState(Frozen):
    """時刻表1つを使っているか。"""

    id: str
    name: str
    status: FeedStatus
    valid_from: date | None = None
    valid_to: date | None = None


class FeedStatusFile(Frozen):
    """pipeline（validate-gtfs）が書く、時刻表の一覧。データの版にも入る。"""

    base_week_start: date
    base_week_end: date
    feeds: list[FeedState]
