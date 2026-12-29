"""受付・順番待ち・進み具合と、結果の使い回し。ログに住所・緯度経度が出ないこと。"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from rehearsal.adapters.storage import LocalStorage
from rehearsal.api import routes
from rehearsal.api.cache import (
    DiskResultCache,
    MemoryResultCache,
    base_scope,
    build_result_cache,
    cache_key,
    full_scope,
)
from rehearsal.api.jobs import MSG_BUSY, MSG_FAILED, MSG_ROUTING, BusyError, Job, JobQueue
from rehearsal.api.precomputed import demo_document, load_precomputed, load_release_id
from rehearsal.api.schemas import JobStatus, RehearsalResponse
from rehearsal.calc_version import calc_version
from rehearsal.core.geo import haversine_m
from rehearsal.core.mesh import home_mesh_center, home_mesh_code, quarter_mesh_code
from rehearsal.domain.rehearsal import RehearsalRequest
from rehearsal.main import create_app
from rehearsal.planning import Progress, ProgressFn
from rehearsal.ports import RoutingUnavailableError
from rehearsal.service import round_home
from rehearsal.settings import Settings, find_repo_root

MakeSettings = Callable[..., Settings]
DEMO = json.loads(
    (find_repo_root() / "data/fixtures/demo/home-hill_SAMPLE.json").read_text(encoding="utf-8")
)
REQUEST: dict[str, Any] = DEMO["request"]
RESPONSE = RehearsalResponse.model_validate(DEMO["response"])
WAIT_S = 10.0


def wait_done(job: Job) -> None:
    assert job.finished.wait(WAIT_S)


class Gate:
    """合図があるまで終わらない計算。同時に動いた数を数える。"""

    def __init__(self) -> None:
        self.go = threading.Event()
        self.lock = threading.Lock()
        self.running = self.peak = self.calls = 0

    def run(self, on_progress: ProgressFn) -> RehearsalResponse:
        with self.lock:
            self.calls += 1
            self.running += 1
            self.peak = max(self.peak, self.running)
        on_progress(Progress(places_done=1, places_total=4, queries_done=5, queries_total=10))
        assert self.go.wait(WAIT_S)
        with self.lock:
            self.running -= 1
        return RESPONSE


def wait_until(condition: Callable[[], bool]) -> None:
    end = time.monotonic() + WAIT_S
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.005)


# --- 順番待ち ---


def test_queue_limits_running_jobs_and_reports_the_position() -> None:
    gate = Gate()
    queue = JobQueue(max_running=2, max_waiting=2)
    jobs = [queue.submit(str(i), gate.run) for i in range(4)]
    assert [queue.view_of(j).position for j in jobs] == [None, None, 1, 2]
    with pytest.raises(BusyError):
        queue.submit("5", gate.run)
    # 同じ条件なら、いっぱいでも相乗りできる（計算は増えない）
    assert queue.submit("3", gate.run) is jobs[3]
    wait_until(lambda: gate.calls == 2)
    view = queue.view_of(jobs[0])
    assert view.status is JobStatus.RUNNING
    assert (view.progress.done, view.progress.total) == (1, 4)
    assert 0 < view.progress.percent < 100
    gate.go.set()
    for job in jobs:
        wait_done(job)
    assert (gate.calls, gate.peak) == (4, 2)
    done = queue.view(jobs[3].job_id)
    assert done is not None and done.status is JobStatus.DONE and done.result == RESPONSE
    assert (done.position, done.progress.percent) == (None, 100)


def test_failed_job_gives_a_reason_without_the_input_and_frees_the_slot(
    caplog: pytest.LogCaptureFixture,
) -> None:
    queue = JobQueue(max_running=1, max_waiting=1)

    def broken(_: ProgressFn) -> RehearsalResponse:
        raise ValueError("lat=12.345678 は使えません")

    def no_otp(_: ProgressFn) -> RehearsalResponse:
        raise RoutingUnavailableError("12.345678")

    with caplog.at_level(logging.DEBUG):
        first, second = queue.submit("a", broken), queue.submit("b", no_otp)
        wait_done(first)
        wait_done(second)
    assert (first.status, first.error) == (JobStatus.FAILED, MSG_FAILED)
    assert second.error == MSG_ROUTING
    assert "12.345678" not in caplog.text


def test_finished_jobs_are_forgotten_after_a_while() -> None:
    now = [0.0]
    queue = JobQueue(
        max_running=1, max_waiting=1, clock=lambda: now[0], finished_ttl_s=10, max_finished=2
    )
    jobs = [queue.add_finished(str(i), RESPONSE) for i in range(3)]
    assert queue.view(jobs[0].job_id) is None  # 数の上限
    assert queue.view(jobs[2].job_id) is not None
    now[0] = 11
    assert queue.view(jobs[2].job_id) is None


def test_job_keeps_no_input_after_it_finished() -> None:
    queue = JobQueue(max_running=1, max_waiting=1)
    job = queue.submit("key", lambda _: RESPONSE)
    wait_done(job)
    assert job.run is None


def test_too_many_people_waiting_for_one_answer_are_refused() -> None:
    gate = Gate()
    queue = JobQueue(max_running=1, max_waiting=0)
    job = queue.submit("a", gate.run)
    waiter = threading.Thread(target=queue.wait, args=(job, WAIT_S))
    waiter.start()
    wait_until(lambda: queue._waiters == 1)
    with pytest.raises(BusyError):
        queue.wait(job, WAIT_S)
    gate.go.set()
    waiter.join(WAIT_S)
    queue.wait(job, WAIT_S)


# --- API ---


@pytest.fixture
def client(make_settings: MakeSettings) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(rate_limit_per_5_minutes=5))) as c:
        yield c


def poll(client: TestClient, job_id: str) -> dict[str, Any]:
    end = time.monotonic() + WAIT_S
    while True:
        res = client.get(f"/rehearsal/jobs/{job_id}")
        assert res.status_code == 200
        body: dict[str, Any] = res.json()
        if body["status"] in ("done", "failed"):
            return body
        assert time.monotonic() < end
        time.sleep(0.01)


def test_job_returns_the_same_result_as_the_direct_call(client: TestClient) -> None:
    accepted = client.post("/rehearsal/jobs", json=REQUEST)
    assert accepted.status_code == 202
    done = poll(client, accepted.json()["job_id"])
    assert done["status"] == "done"
    assert done["result"] == client.post("/rehearsal", json=REQUEST).json()
    # 2回目は、受け付けたときにもう終わっている
    assert client.post("/rehearsal/jobs", json=REQUEST).json()["status"] == "done"
    # 様子を見る回数は、回数制限（5 回）に数えない
    for _ in range(10):
        assert client.get(f"/rehearsal/jobs/{done['job_id']}").status_code == 200


def test_unknown_job_and_home_outside_the_region(client: TestClient) -> None:
    assert client.get("/rehearsal/jobs/no-such-job-0123456789").status_code == 404
    outside = {**REQUEST, "home": {"lat": 0, "lon": 0}}
    assert client.post("/rehearsal/jobs", json=outside).status_code == 422


def test_full_queue_answers_politely(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = Gate()
    monkeypatch.setattr(routes, "rehearse", lambda *_, on_progress, **__: gate.run(on_progress))
    app = create_app(make_settings(server_cpus=1, max_waiting_rehearsals=1, result_cache="none"))
    with TestClient(app) as c:
        bodies = [{**REQUEST, "walk": {"max_meters": m}} for m in (300, 500, 800)]
        first, second = (c.post("/rehearsal/jobs", json=b).json() for b in bodies[:2])
        assert (first["status"], second["status"], second["position"]) == ("running", "waiting", 1)
        for path in ("/rehearsal/jobs", "/rehearsal"):
            refused = c.post(path, json=bodies[2])
            assert (refused.status_code, refused.json()["detail"]) == (503, MSG_BUSY)
            assert int(refused.headers["Retry-After"]) > 0
        gate.go.set()
        assert poll(c, second["job_id"])["status"] == "done"


def test_no_address_or_coordinates_in_logs_or_kept_results(
    make_settings: MakeSettings, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    """入力された場所も、丸めた場所も、ログに出ない。入力された場所は結果にも残らない。"""
    home = {"lat": REQUEST["home"]["lat"] + 0.0000123, "lon": REQUEST["home"]["lon"] + 0.0000123}
    body = {**REQUEST, "home": home}
    lat, lon = home_mesh_center(home["lat"], home["lon"])
    cache = DiskResultCache(tmp_path, 10**7)
    with (
        caplog.at_level(logging.DEBUG),
        TestClient(create_app(make_settings(), result_cache=cache)) as c,
    ):
        job_id = c.post("/rehearsal/jobs", json=body).json()["job_id"]
        result = poll(c, job_id)
        c.get(f"/geocode?q={DEMO['address']}")
    assert "rehearsal errands=" in caplog.text
    for secret in (*home.values(), lat, lon):
        assert f"{secret:.4f}" not in caplog.text
    assert DEMO["address"] not in caplog.text
    assert home_mesh_code(home["lat"], home["lon"]) not in caplog.text
    for secret in home.values():
        assert str(secret) not in json.dumps(result)
    assert len(cache) == 1


# --- 家の場所の丸め・キー ---


def test_home_is_rounded_to_a_small_cell() -> None:
    lat, lon = REQUEST["home"]["lat"], REQUEST["home"]["lon"]
    center = home_mesh_center(lat, lon)
    assert haversine_m(lat, lon, *center) < 20
    assert home_mesh_center(*center) == center
    code = home_mesh_code(lat, lon)
    assert (len(code), code[:10]) == (12, quarter_mesh_code(lat, lon))
    assert home_mesh_code(lat + 0.001, lon) != code


def test_cache_key_uses_the_cell_not_the_exact_place() -> None:
    a = RehearsalRequest.model_validate(REQUEST)
    rounded = round_home(a)
    assert rounded.home != a.home
    assert cache_key(a) == cache_key(rounded)
    far = a.model_copy(update={"home": a.home.model_copy(update={"lat": a.home.lat + 0.001})})
    assert cache_key(far) != cache_key(a)
    longer = a.model_copy(update={"walk": a.walk.model_copy(update={"max_meters": 1})})
    assert cache_key(longer) != cache_key(a)
    assert cache_key(a, scope=full_scope("x", "r1")) != cache_key(a, scope=full_scope("x", "r2"))


# --- ディスク ---


def test_disk_cache_survives_a_restart_and_drops_the_oldest(tmp_path: Path) -> None:
    cache = DiskResultCache(tmp_path, 10**7)
    cache.put("a", RESPONSE)
    one = cache.total_bytes
    assert one > 0
    assert DiskResultCache(tmp_path, 10**7).get("a") == RESPONSE

    small = DiskResultCache(tmp_path, int(one * 2.5))
    small.put("b", RESPONSE)
    assert small.get("a") is not None  # 使ったので新しい扱いになる
    small.put("c", RESPONSE)
    assert small.get("b") is None
    assert small.get("a") is not None and small.get("c") is not None
    assert small.total_bytes <= one * 2.5
    assert small.total_bytes == sum(p.stat().st_size for p in tmp_path.iterdir())
    # 上限を下げて起動すると、その場で減る
    assert len(DiskResultCache(tmp_path, one)) == 1


def test_broken_or_missing_files_are_ignored(tmp_path: Path) -> None:
    cache = DiskResultCache(tmp_path, 10**7)
    cache.put("a", RESPONSE)
    cache.put("b", RESPONSE)
    (tmp_path / "a.json.gz").write_bytes(b"broken")
    (tmp_path / "b.json.gz").unlink()
    assert cache.get("a") is None and cache.get("b") is None
    assert (len(cache), cache.total_bytes) == (0, 0)


def test_disk_cache_needs_a_release_and_a_writable_folder(
    make_settings: MakeSettings, tmp_path: Path
) -> None:
    folder = tmp_path / "results"
    settings = make_settings(result_cache="disk", result_cache_dir=str(folder))
    assert isinstance(build_result_cache(settings, "r1"), DiskResultCache)
    assert isinstance(build_result_cache(settings, None), MemoryResultCache)
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")
    settings = make_settings(result_cache="disk", result_cache_dir=str(blocked / "x"))
    assert isinstance(build_result_cache(settings, "r1"), MemoryResultCache)


# --- 前もって計算した結果 ---


def _release(root: Path, *, release_id: str, base: str) -> None:
    folder = root / "var/release/demo"
    folder.mkdir(parents=True, exist_ok=True)
    (folder.parent / "manifest.json").write_text('{"name": "r1"}', encoding="utf-8")
    home = {k: DEMO[k] for k in ("home_id", "label", "address", "expected", "is_sample")}
    doc = demo_document(
        home, [(RehearsalRequest.model_validate(REQUEST), RESPONSE)], base_scope=base, inputs={}
    )
    doc["release_id"] = release_id
    (folder / "home.json").write_text(json.dumps(doc), encoding="utf-8")


@pytest.mark.parametrize(
    ("release_id", "base", "ready"),
    [("r1", "now", True), ("r0", "now", False), ("r1", "old", False)],
)
def test_precomputed_results_of_another_version_are_not_used(
    tmp_path: Path, release_id: str, base: str, ready: bool
) -> None:
    _release(tmp_path, release_id=release_id, base=base)
    storage = LocalStorage(tmp_path)
    current = load_release_id(storage)
    assert current == "r1"
    scope = full_scope("now", current)
    demos = load_precomputed(storage, release_id=current, base_scope="now", scope=scope)
    assert [h.ready for h in demos.homes] == [ready]
    found = demos.get(cache_key(RehearsalRequest.model_validate(REQUEST), scope=scope))
    assert (found == RESPONSE) is ready
    [status] = demos.describe()
    assert (status.count, status.note is None) == (int(ready), ready)


def test_no_release_means_no_demos(tmp_path: Path, client: TestClient) -> None:
    storage = LocalStorage(tmp_path)
    assert load_release_id(storage) is None
    demos = load_precomputed(storage, release_id=None, base_scope="", scope="")
    assert (demos.homes, demos.describe()) == ([], [])
    assert client.get("/demos").json() == {"demos": []}


def test_demo_is_answered_without_calculating(
    make_settings: MakeSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object, **__: object) -> RehearsalResponse:
        raise AssertionError("計算してはいけない")

    monkeypatch.setattr(routes, "rehearse", fail)
    app = create_app(make_settings(result_cache="none"))
    base = base_scope(app.state.adapters, make_settings())
    _release(tmp_path, release_id="r1", base=base)
    app.state.cache_scope = full_scope(base, "r1")
    app.state.demos = load_precomputed(
        LocalStorage(tmp_path), release_id="r1", base_scope=base, scope=app.state.cache_scope
    )
    with TestClient(app) as c:
        [home] = c.get("/demos").json()["demos"]
        assert home["ready"]
        assert c.post("/rehearsal", json=home["request"]).json() == DEMO["response"]
        assert c.post("/rehearsal/jobs", json=home["request"]).json()["status"] == "done"


def test_calc_version_follows_code_and_config_but_not_line_ends(tmp_path: Path) -> None:
    package, root = tmp_path / "pkg", tmp_path / "root"
    (package / "core").mkdir(parents=True)
    (root / "config").mkdir(parents=True)
    code, config = package / "core/a.py", root / "config/rehearsal.yaml"
    code.write_bytes(b"x = 1\n")
    config.write_bytes(b"a: 1\n")
    first = calc_version(root, package)
    code.write_bytes(b"x = 1\r\n")
    assert calc_version(root, package) == first
    config.write_bytes(b"a: 2\n")
    second = calc_version(root, package)
    code.write_bytes(b"x = 2\n")
    assert len({first, second, calc_version(root, package)}) == 3


# --- 本番の設定 ---


def test_proxy_waits_longer_than_the_longest_calculation() -> None:
    caddy = (find_repo_root() / "deploy/proxy/Caddyfile").read_text(encoding="utf-8")
    line = next(x for x in caddy.splitlines() if "response_header_timeout" in x)
    assert int(line.split()[1].removesuffix("s")) > routes.SYNC_WAIT_S


def test_parallel_numbers_follow_the_cpus(make_settings: MakeSettings) -> None:
    two = make_settings()
    assert two.server_cpus == 2
    assert make_settings(server_cpus=4).otp_parallel == 2 * two.otp_parallel
