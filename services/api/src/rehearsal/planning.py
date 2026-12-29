"""経路エンジン（RoutingEngine）を包んで、計算の中心に渡す「経路を求める関数」を作る。

計算の中心は行きと帰りの問い合わせ（TripQuery）をまとめて渡す。ここでスレッドを使って並列に
問い合わせる。1つの問い合わせは「earliest〜latest に出発する経路を1日分」なので、
出発時刻をずらしながら経路エンジンに何度か聞いて集める。

経路エンジンには毎回「いまの時刻〜latest（長すぎれば max_window まで）」の時間帯を渡す。
時間帯の便を全部受け取れたか、1本も無いと分かれば、その時間帯の先へ進む。

住所や緯度経度はログに出さない。
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta

from rehearsal.core.rehearsal import Planners
from rehearsal.domain import CarRoute, Itinerary, Location, WalkOptions
from rehearsal.domain.rehearsal import CarQuery, TripQuery
from rehearsal.ports import RoutingEngine, RoutingResponseError

logger = logging.getLogger(__name__)

# 同時に問い合わせる数（仮）
DEFAULT_MAX_WORKERS = 8
# 見つからなかったとき（歩く距離の上限で外れたとき）に、次に探し始めるまでの間
DEFAULT_EMPTY_STEP = timedelta(minutes=30)
# 仮: 1回の問い合わせで探す出発の時間帯の長さの上限。長いほど問い合わせは減るが、1回が重くなる
# （架空町・本物の OTP で 3 時間が速かった。docs/perf.md）
DEFAULT_MAX_WINDOW = timedelta(hours=3)
ONE_MINUTE = timedelta(minutes=1)
# 便が多くて途中で切れたとき、時間帯をここまで短くして探し直す
MIN_WINDOW = timedelta(minutes=10)


@dataclass(frozen=True)
class Progress:
    """経路の問い合わせの進み具合。行き先は、その行き先の問い合わせが全部済んだら1つと数える。"""

    places_done: int
    places_total: int
    queries_done: int
    queries_total: int


ProgressFn = Callable[[Progress], None]


class _ProgressCounter:
    """並列に終わる問い合わせを数えて、そのつど知らせる。"""

    def __init__(self, queries: Sequence[TripQuery], notify: ProgressFn) -> None:
        self._left = Counter(self._place(q) for q in queries)
        self._places = len(self._left)
        self._total = len(queries)
        self._done = 0
        self._notify = notify
        self._lock = threading.Lock()
        notify(Progress(0, self._places, 0, self._total))

    @staticmethod
    def _place(q: TripQuery) -> str:
        return q.key.split("|")[1]  # trip_key：向き|行き先|日

    def finished(self, q: TripQuery) -> None:
        with self._lock:
            self._done += 1
            self._left[self._place(q)] -= 1
            places_done = sum(1 for left in self._left.values() if left == 0)
            self._notify(Progress(places_done, self._places, self._done, self._total))


def _key(it: Itinerary) -> tuple[object, ...]:
    return (it.start_time, it.end_time, tuple((leg.mode, leg.trip_id) for leg in it.legs))


def collect_departures(
    engine: RoutingEngine,
    origin: Location,
    destination: Location,
    *,
    earliest: datetime,
    latest: datetime,
    walk: WalkOptions,
    empty_step: timedelta = DEFAULT_EMPTY_STEP,
    max_window: timedelta = DEFAULT_MAX_WINDOW,
) -> tuple[list[Itinerary], Itinerary | None]:
    """earliest〜latest に出発する公共交通の経路（重なりなし・出発順）と、徒歩だけの経路1本。"""
    found: dict[tuple[object, ...], Itinerary] = {}
    walk_only: Itinerary | None = None
    when = earliest
    span = max_window
    while when <= latest:
        # latest ちょうどに出発する便も入るよう、1分足す
        window = min(latest - when + ONE_MINUTE, span)
        search = engine.search_departures(origin, destination, when, window, walk)
        results = search.itineraries
        if walk_only is None:
            walk_only = next((it for it in results if not it.has_transit), None)
        transit = [it for it in results if it.has_transit and when <= it.start_time <= latest]
        for it in transit:
            found[_key(it)] = it
        if search.cut_off and window > MIN_WINDOW:
            # 便が多くて全部は返らなかった。1分ずつ進めると何百回も聞くことになるので、
            # 同じ時刻から半分の時間帯で探し直し、その先も短いまま進む
            span = max(timedelta(minutes=window // ONE_MINUTE // 2), MIN_WINDOW)
            continue
        if search.complete:
            when += window  # この時間帯の便は全部そろった
            continue
        if not transit:
            # 時間帯に便が無ければ時間帯の先から。便はあるのに歩く距離で外れたなら少し先から
            when += window if search.none_in_window else empty_step
            continue
        # 見つかった中で最も早い出発の1分後から、次を探す（必ず先へ進む）
        when = min(it.start_time for it in transit) + ONE_MINUTE
    ordered = sorted(found.values(), key=lambda it: (it.start_time, it.end_time))
    return ordered, walk_only


def _parallel[Q, R](fn: Callable[[Q], R], items: Sequence[Q], max_workers: int) -> list[R]:
    if len(items) <= 1 or max_workers <= 1:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=min(max_workers, len(items))) as pool:
        return list(pool.map(fn, items))


@dataclass(frozen=True)
class EnginePlanners:
    engine: RoutingEngine
    empty_step: timedelta = DEFAULT_EMPTY_STEP
    max_window: timedelta = DEFAULT_MAX_WINDOW
    max_workers: int = DEFAULT_MAX_WORKERS
    on_progress: ProgressFn | None = None

    def transit(self, queries: Sequence[TripQuery]) -> dict[str, list[Itinerary]]:
        counter = _ProgressCounter(queries, self.on_progress) if self.on_progress else None
        return self._departures(queries, counter)

    def less_walking(self, queries: Sequence[TripQuery]) -> dict[str, list[Itinerary]]:
        """あまり歩かず急な坂も避ける経路。足すための経路なので、エンジンの答えが読めない分は空にする。"""
        easy = [
            q.model_copy(update={"walk": q.walk.model_copy(update={"less_walking": True})})
            for q in queries
        ]
        return self._departures(easy, None, skip_unreadable=True)

    def _departures(
        self,
        queries: Sequence[TripQuery],
        counter: _ProgressCounter | None,
        *,
        skip_unreadable: bool = False,
    ) -> dict[str, list[Itinerary]]:
        def run(q: TripQuery) -> list[Itinerary]:
            try:
                return ask(q)
            except RoutingResponseError:
                if not skip_unreadable:
                    raise
                logger.warning("あまり歩かない経路の答えが読めないので、ふつうの経路だけを使います")
                return []

        def ask(q: TripQuery) -> list[Itinerary]:
            transit, walk_only = collect_departures(
                self.engine,
                q.origin,
                q.destination,
                earliest=q.earliest,
                latest=q.latest,
                walk=q.walk,
                empty_step=self.empty_step,
                max_window=self.max_window,
            )
            if counter is not None:
                counter.finished(q)
            return transit + ([walk_only] if walk_only is not None else [])

        return dict(
            zip([q.key for q in queries], _parallel(run, queries, self.max_workers), strict=True)
        )

    def car(self, queries: Sequence[CarQuery]) -> dict[str, CarRoute | None]:
        def run(q: CarQuery) -> CarRoute | None:
            return self.engine.plan_car(q.origin, q.destination)

        return dict(
            zip([q.key for q in queries], _parallel(run, queries, self.max_workers), strict=True)
        )

    def planners(self) -> Planners:
        return Planners(transit=self.transit, car=self.car, less_walking=self.less_walking)
