"""計算の受付と順番待ち。同時に動かす数を CPU の数に絞る。

- 空きがあればすぐ始め、無ければ受け付けた順に待つ。待ちが上限を超えたら BusyError
- 同じ条件の計算が待っているか動いていれば、それに相乗りする（計算は1回）
- ジョブが持つのは、条件のハッシュ・進み具合・結果だけ。入力（丸めた場所と条件）は計算する関数だけが
  持ち、終わったら手放す。住所や緯度経度はログに出さない
- 置き場はこのプロセスのメモリ（API は1プロセス）。再起動すると消えるので、画面はもう一度受け付ける
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field

from rehearsal.adapters.common import DataNotReadyError
from rehearsal.api.schemas import JobProgress, JobStatus, RehearsalJob, RehearsalResponse
from rehearsal.core.base_week import BaseWeekError
from rehearsal.planning import Progress, ProgressFn
from rehearsal.ports import RoutingError

logger = logging.getLogger("rehearsal.api")

MSG_BUSY = "いまは混み合っています。しばらくしてからお試しください"
MSG_ROUTING = "経路計算エンジンが使えません"
MSG_NO_WEEK = "計算に使える週がありません（時刻表の期間など）"
MSG_NOT_READY = "必要なデータがまだ取り込まれていません"
MSG_FAILED = "計算できませんでした。しばらくしてからお試しください"
# 断ったとき・待つときの目安（秒）
BUSY_RETRY_AFTER_S = 30
# 仮: 終わった計算を覚えておく時間と数（通信が切れても、つなぎ直して結果を取れるように）
FINISHED_TTL_S = 600.0
MAX_FINISHED = 40

Run = Callable[[ProgressFn], RehearsalResponse]


class BusyError(Exception):
    """順番待ちがいっぱい。"""


def error_message(error: Exception) -> str:
    """画面に出す理由。例外の文には入力の値が混じりうるので、そのまま出さない。"""
    if isinstance(error, RoutingError):
        return MSG_ROUTING
    if isinstance(error, BaseWeekError):
        return MSG_NO_WEEK
    if isinstance(error, DataNotReadyError):
        return MSG_NOT_READY
    return MSG_FAILED


def _percent(p: Progress) -> int:
    # 問い合わせのあとに、予定と費用のまとめが残る
    return round(95 * p.queries_done / p.queries_total) if p.queries_total else 0


@dataclass
class Job:
    job_id: str
    key: str
    run: Run | None = field(repr=False)
    status: JobStatus = JobStatus.WAITING
    progress: JobProgress = field(default_factory=lambda: JobProgress(done=0, total=0, percent=0))
    result: RehearsalResponse | None = field(default=None, repr=False)
    error: str | None = None
    finished_at: float | None = None
    finished: threading.Event = field(default_factory=threading.Event, repr=False)


class JobQueue:
    def __init__(
        self,
        *,
        max_running: int,
        max_waiting: int,
        clock: Callable[[], float] = time.monotonic,
        finished_ttl_s: float = FINISHED_TTL_S,
        max_finished: int = MAX_FINISHED,
    ) -> None:
        self._max_running = max_running
        self._max_waiting = max_waiting
        self._clock = clock
        self._ttl = finished_ttl_s
        self._max_finished = max_finished
        self._lock = threading.Lock()
        self._waiting: deque[Job] = deque()
        self._running = 0
        self._waiters = 0
        self._active: dict[str, Job] = {}  # 条件のハッシュ → 待っているか動いているジョブ
        self._jobs: OrderedDict[str, Job] = OrderedDict()

    def submit(self, key: str, run: Run) -> Job:
        with self._lock:
            self._forget_old()
            same = self._active.get(key)
            if same is not None:
                return same
            if self._running >= self._max_running and len(self._waiting) >= self._max_waiting:
                logger.warning("rehearsal queue full waiting=%d", len(self._waiting))
                raise BusyError
            job = self._add(key, run)
            self._active[key] = job
            self._waiting.append(job)
            self._start_next()
            return job

    def add_finished(self, key: str, result: RehearsalResponse) -> Job:
        """残っていた結果を、終わったジョブとして渡す。"""
        with self._lock:
            self._forget_old()
            job = self._add(key, None)
            self._finish(job, result, None)
            return job

    def wait(self, job: Job, timeout_s: float) -> None:
        """結果が出るまで待つ。待つ人が多すぎたら断る（待つあいだ、API の手を1つふさぐため）。"""
        with self._lock:
            if self._waiters >= self._max_running + self._max_waiting:
                raise BusyError
            self._waiters += 1
        try:
            if not job.finished.wait(timeout_s):
                raise BusyError
        finally:
            with self._lock:
                self._waiters -= 1

    def view(self, job_id: str) -> RehearsalJob | None:
        with self._lock:
            self._forget_old()
            job = self._jobs.get(job_id)
            return self._view(job) if job is not None else None

    def view_of(self, job: Job) -> RehearsalJob:
        with self._lock:
            return self._view(job)

    # --- ここから下は、鍵（_lock）を取ってから呼ぶ ---

    def _view(self, job: Job) -> RehearsalJob:
        waiting = job.status is JobStatus.WAITING
        return RehearsalJob(
            job_id=job.job_id,
            status=job.status,
            position=self._waiting.index(job) + 1 if waiting else None,
            progress=job.progress,
            result=job.result,
            error=job.error,
        )

    def _add(self, key: str, run: Run | None) -> Job:
        job = Job(secrets.token_urlsafe(16), key, run)
        self._jobs[job.job_id] = job
        return job

    def _start_next(self) -> None:
        while self._waiting and self._running < self._max_running:
            job = self._waiting.popleft()
            job.status = JobStatus.RUNNING
            self._running += 1
            threading.Thread(target=self._work, args=(job,), daemon=True).start()

    def _finish(self, job: Job, result: RehearsalResponse | None, error: str | None) -> None:
        job.run = None
        job.result, job.error = result, error
        job.status = JobStatus.DONE if error is None else JobStatus.FAILED
        if error is None:
            job.progress = job.progress.model_copy(
                update={"done": job.progress.total, "percent": 100}
            )
        job.finished_at = self._clock()
        job.finished.set()

    def _forget_old(self) -> None:
        limit = self._clock() - self._ttl
        done = [j for j in self._jobs.values() if j.finished_at is not None]
        done.sort(key=lambda j: j.finished_at or 0.0)
        for i, job in enumerate(done):
            if (job.finished_at or 0.0) <= limit or i < len(done) - self._max_finished:
                del self._jobs[job.job_id]

    # --- 計算するスレッド ---

    def _work(self, job: Job) -> None:
        def on_progress(p: Progress) -> None:
            job.progress = JobProgress(
                done=p.places_done, total=p.places_total, percent=_percent(p)
            )

        result, error = None, None
        try:
            assert job.run is not None
            result = job.run(on_progress)
        except Exception as e:
            # 例外の文には緯度経度が混じりうるので、種類だけを出す
            logger.warning("rehearsal failed: %s", type(e).__name__)
            error = error_message(e)
        with self._lock:
            self._finish(job, result, error)
            self._active.pop(job.key, None)
            self._running -= 1
            self._start_next()
