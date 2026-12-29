"""「車なしの1週間」の結果を、アプリの計算とは別のプログラムで計算し直して確かめる。

    uv run python scripts/verify_results.py --region <地域> --api http://127.0.0.1:8088/api

アプリの計算（rehearsal）も OpenTripPlanner も使わず、元のデータ（各社の時刻表 GTFS・鉄道の運賃表・
タクシーの公示運賃・支援の一覧・行き先の一覧）だけを読む。標準ライブラリと yaml だけで動く。

確かめること
  A 便　　：乗る便が、その日の時刻表に本当にあるか（停留所・発着の時刻・運行する日）
  B 運賃　：その便の運賃表の額と同じか。タクシーは公示運賃の式と同じか
  C 時間　：乗り換え・用事の時間・開いている時間・帰る限度に、無理がないか
  D 歩き　：選んだ「歩ける距離」を超えていないか。歩く時間が距離に合うか
  E お金　：1週間の額が、乗る区間の運賃の合計（と支援）と同じか
  F 回数　：頼んだ用事の回数・曜日どおりか
  G 見落とし：「行けない」とした日に、本当は乗れる便が無いか
  H 良い便：選んだ便より、30分以上遅く出られる行き・早く帰れる帰りが無いか
（G と H は、時刻表を別の方法で探し直す。見つかった行き方の歩く道だけ、--roads の OpenTripPlanner に
距離と坂を聞き、本当に歩ける行き方か、もう無いと決まるまで探す）

結果は、1件ずつ根拠を付けて docs/verification-<地域>.md に書く（座標は書かない）。
違いがあれば終了コード 1。
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import hashlib
import io
import json
import math
import sys
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import date, datetime
from itertools import combinations, pairwise
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
JP = dict(zip(DAYS, "月火水木金土日", strict=True))
CHECKS = {
    "A": "便が時刻表にある",
    "B": "運賃が運賃表と同じ",
    "C": "時間に無理がない",
    "D": "歩く距離・時間",
    "E": "1週間の額",
    "F": "用事の回数・曜日",
    "G": "「行けない」に見落としがない",
    "H": "30分以上短くなる別の便が無い",
    "I": "同じ日の用事の時間が重ならない（重ならない行き方があるのに）",
}
HOW_TO_READ = [
    "G と H は、時刻表の上でできる行き方を、4回の乗り継ぎまで機械的に全部探して比べる。",
    "そのため、歩く距離を少し減らすためだけに、反対向きのバスに乗る・1駅だけ乗って次を待つ、",
    "といった行き方も「違い」に数える。アプリが使う OpenTripPlanner は、時間がかかりすぎる",
    "こうした行き方を選ばない（docs/open-questions.md #101）。1件ずつの行き方を下に書く。",
]
NOT_CHECKED = [
    "- **元の時刻表・運賃表そのものの間違い**：アプリもこの検算も同じ公開データを読むので、"
    "データが間違っていれば両方とも同じように間違える",
    "- **当日の遅れ・運休・満員、道路の工事**：時刻表のとおりに走るものとして計算している",
    "- **歩く道の距離と坂**：アプリと同じ OpenTripPlanner と地図に聞いているので、"
    "地図に無い道や階段は、どちらも気づけない",
    "- **計算に入っていない乗り物**：予約して乗る乗合タクシーなど（docs/open-questions.md #103）。"
    "「行けない」と出た所でも、これで行けることがある",
    "- **どの行き先を選ぶか**：アプリが選んだ行き先について確かめた。"
    "ほかの店や病院のほうが行きやすい場合があるかは見ていない（docs/open-questions.md #104）",
    "- **調べていない家**：ここにある家と予定だけを確かめた。ほかの家で違いが無いとまでは言えない",
]
COLORS = {"GREEN": "行ける", "YELLOW": "片道だけ", "RED": "行けない", "FAMILY": "家族の車"}
AGE_LOW = {"under_65": 0, "65_74": 65, "75_84": 75, "85_plus": 85}
WORKERS = 4
Point = tuple[float, float]
Near = list[tuple[tuple[str, str], float, float]]  # 停留所・歩く距離・歩く秒
Found = tuple[float, float, list[str], list[tuple[Point, Point]]]  # 着く秒・歩く距離・便・歩く区間
ROAD_QUERY = """query($o: PlanLabeledLocationInput!, $d: PlanLabeledLocationInput!) {
  w: planConnection(origin: $o, destination: $d, first: 1,
    modes: {directOnly: true, direct: [WALK]},
    preferences: {street: {walk: {speed: 1.0}}}) {
    edges { node { legs { distance duration steps { distance
      elevationProfile { distance elevation } } } } }
  }
}"""
Labels = dict[Any, list[tuple[float, float]]]
RIDES = {"BUS", "RAIL", "TRAM", "FERRY"}


def meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return 111_195 * math.hypot(a[0] - b[0], (a[1] - b[1]) * k)


def secs(text: str) -> int:
    h, m, s = [*text.strip().split(":"), "0"][:3]
    return int(h) * 3600 + int(m) * 60 + int(s)


def hhmm(s: float) -> str:
    return f"{int(s) // 3600}:{int(s) % 3600 // 60:02d}"


def of_day(text: str, day: str) -> float:
    """その日の 0:00 からの秒。"""
    t = datetime.fromisoformat(text)
    return (t.replace(tzinfo=None) - datetime.fromisoformat(day)).total_seconds()


class Timetable:
    """GTFS の zip をそのまま読む。"""

    def __init__(self, folder: Path, used: set[str]) -> None:
        self.stops: dict[tuple[str, str], tuple[str, float, float, str]] = {}
        self.trips: list[dict[str, Any]] = []
        self.calendar: dict[tuple[str, str], dict[str, str]] = {}
        self.exceptions: dict[tuple[str, str, str], str] = {}
        self.fares: dict[str, dict[tuple[str, str, str], int]] = {}
        self.agency: dict[tuple[str, str], str] = {}
        for path in sorted(folder.glob("*.zip")):
            if path.stem in used:
                self._read(path)
        self.by_ends: dict[tuple[str, str], list[int]] = collections.defaultdict(list)
        for i, t in enumerate(self.trips):
            for name in {self.stops[(t["feed"], c[0])][0] for c in t["calls"]}:
                self.by_ends[(name, "")].append(i)

    def _read(self, path: Path) -> None:
        feed, zf = path.stem, zipfile.ZipFile(path)
        names = set(zf.namelist())

        def rows(name: str) -> list[dict[str, str]]:
            if name not in names:
                return []
            return list(csv.DictReader(io.StringIO(zf.read(name).decode("utf-8-sig"))))

        for s in rows("stops.txt"):
            if s.get("stop_lat"):
                at = (float(s["stop_lat"]), float(s["stop_lon"]))
                self.stops[(feed, s["stop_id"])] = (s["stop_name"], *at, s.get("zone_id") or "")
        agencies = [a.get("agency_id") or "" for a in rows("agency.txt")]
        routes = {}
        for r in rows("routes.txt"):
            label = " ".join(x for x in (r.get("route_short_name"), r.get("route_long_name")) if x)
            routes[r["route_id"]] = (label, r.get("agency_id") or agencies[0])
        for c in rows("calendar.txt"):
            self.calendar[(feed, c["service_id"])] = c
        for c in rows("calendar_dates.txt"):
            self.exceptions[(feed, c["service_id"], c["date"])] = c["exception_type"]
        price = {f["fare_id"]: float(f["price"]) for f in rows("fare_attributes.txt")}
        table: dict[tuple[str, str, str], int] = {}
        for f in rows("fare_rules.txt"):
            key = (f.get("route_id") or "", f.get("origin_id") or "", f.get("destination_id") or "")
            yen = round(price[f["fare_id"]])
            table[key] = min(table.get(key, yen), yen)
        self.fares[feed] = table
        calls = collections.defaultdict(list)
        for c in rows("stop_times.txt"):
            calls[c["trip_id"]].append(c)
        for t in rows("trips.txt"):
            seq = sorted(calls[t["trip_id"]], key=lambda c: int(c["stop_sequence"]))
            seq = [c for c in seq if c["departure_time"].strip()]
            if len(seq) < 2:
                continue
            label, agency = routes[t["route_id"]]
            self.trips.append(
                {
                    "feed": feed,
                    "id": t["trip_id"],
                    "route": t["route_id"],
                    "label": label,
                    "agency": agency,
                    "service": t["service_id"],
                    "pattern": hash((feed, t["route_id"], tuple(c["stop_id"] for c in seq))),
                    # 停留所・着・発・乗れる・降りられる
                    "calls": [
                        (
                            c["stop_id"],
                            secs(c["arrival_time"]),
                            secs(c["departure_time"]),
                            (c.get("pickup_type") or "0") != "1",
                            (c.get("drop_off_type") or "0") != "1",
                        )
                        for c in seq
                    ],
                }
            )

    def runs(self, trip: dict[str, Any], day: str) -> bool:
        ymd = day.replace("-", "")
        change = self.exceptions.get((trip["feed"], trip["service"], ymd))
        if change:
            return change == "1"
        c = self.calendar.get((trip["feed"], trip["service"]))
        if not c or not c["start_date"] <= ymd <= c["end_date"]:
            return False
        column = date.fromisoformat(day).strftime("%A").lower()
        return c[column] == "1"

    def fare(self, trip: dict[str, Any], a: str, b: str) -> int | None:
        table = self.fares[trip["feed"]]
        za, zb = self.stops[(trip["feed"], a)][3], self.stops[(trip["feed"], b)][3]
        found = [
            table[(r, *z)]
            for r in (trip["route"], "")
            for z in ((za, zb), ("", ""))
            if (r, *z) in table
        ]
        return min(found) if found else None

    def at(self, stop: tuple[str, str]) -> tuple[float, float]:
        _, lat, lon, _ = self.stops[stop]
        return lat, lon

    def name(self, trip: dict[str, Any], call: tuple[Any, ...]) -> str:
        return self.stops[(trip["feed"], call[0])][0]

    def match(self, leg: dict[str, Any], day: str) -> list[tuple[dict[str, Any], int, int]]:
        """区間と同じ停留所・時刻で走る便。"""
        t0, t1 = of_day(leg["start_time"], day), of_day(leg["end_time"], day)
        out = []
        for i in self.by_ends.get((leg["from_name"], ""), []):
            trip = self.trips[i]
            if not self.runs(trip, day):
                continue
            for x, c in enumerate(trip["calls"]):
                if c[2] != t0 or self.name(trip, c) != leg["from_name"] or not c[3]:
                    continue
                for y in range(x + 1, len(trip["calls"])):
                    d = trip["calls"][y]
                    if d[1] == t1 and self.name(trip, d) == leg["to_name"] and d[4]:
                        out.append((trip, x, y))
        return out


def grid_center(lat: float, lon: float) -> Point:
    """アプリが計算に使う家の位置（緯度 0.75 秒・経度 1.125 秒の升目、約 25m の中心）。"""
    rows, columns = 3600 / 0.75, 3600 / 1.125
    return (
        round((math.floor(lat * rows) + 0.5) / rows, 7),
        round((math.floor(lon * columns) + 0.5) / columns, 7),
    )


def inside(at: Point, geometry: dict[str, Any]) -> bool:
    """点が市町村の範囲（GeoJSON）の中か。境界線を右へ横切る回数が奇数なら中。"""
    lat, lon = at
    polygons = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        polygons = [polygons]
    crossed = 0
    for polygon in polygons:
        for ring in polygon:
            for (x1, y1), (x2, y2) in pairwise(p[:2] for p in ring):
                if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) / (y2 - y1) * (x2 - x1):
                    crossed += 1
    return crossed % 2 == 1


class Roads:
    """歩く道の、本当の距離・秒・急坂があるか（聞いた分は控えておく）。"""

    def __init__(self, url: str | None, saved: Path | None, grade: float, length: float) -> None:
        self.url, self.saved, self.grade, self.length = url, saved, grade, length
        self.known: dict[str, tuple[float, float, bool]] = {}
        if saved and saved.exists():
            text = saved.read_text(encoding="utf-8")
            self.known = {k: (v[0], v[1], v[2]) for k, v in json.loads(text).items()}

    @staticmethod
    def key(a: Point, b: Point) -> str:
        return f"{a[0]},{a[1]}>{b[0]},{b[1]}"

    def get(self, a: Point, b: Point) -> tuple[float, float, bool] | None:
        return self.known.get(self.key(a, b))

    def ask(self, a: Point, b: Point) -> None:
        variables = {
            k: {"location": {"coordinate": {"latitude": p[0], "longitude": p[1]}}}
            for k, p in (("o", a), ("d", b))
        }
        r = urllib.request.Request(
            f"{self.url}/otp/gtfs/v1",
            json.dumps({"query": ROAD_QUERY, "variables": variables}).encode(),
            {"content-type": "application/json"},
        )
        with urllib.request.urlopen(r, timeout=60) as reply:
            edges = json.loads(reply.read())["data"]["w"]["edges"]
        if not edges:
            self.known[self.key(a, b)] = (math.inf, math.inf, False)
            return
        legs = edges[0]["node"]["legs"]
        profile: list[Point] = []
        base = 0.0
        for step in (s for x in legs for s in x["steps"]):
            profile += [
                (base + q["distance"], q["elevation"]) for q in step["elevationProfile"] or []
            ]
            base += step["distance"]
        self.known[self.key(a, b)] = (
            sum(x["distance"] for x in legs),
            sum(x["duration"] for x in legs),
            self.steep(profile),
        )

    def steep(self, profile: list[Point]) -> bool:
        """基準の勾配以上が、基準の長さ以上続くか。ちょうどの所は急坂とする（端数は丸める）。"""
        run = 0.0
        for (d0, z0), (d1, z1) in pairwise(profile):
            if d1 - d0 < 0.05:
                continue
            run = run + d1 - d0 if round((z1 - z0) / (d1 - d0) * 100, 1) >= self.grade else 0.0
            if round(run, 1) >= self.length:
                return True
        return False

    def save(self) -> None:
        if self.saved:
            self.saved.write_text(json.dumps(self.known), encoding="utf-8")


class Search:
    """時刻表だけの経路探し（OpenTripPlanner とは別の方法）。

    乗った回数ごとに「着く時刻と歩いた距離」の良い組を残していく。歩く距離は直線なので、
    本当より短い＝本当は行けないものまで見つける側に倒してある（見落としを探すため）。
    """

    MAX_RIDES = 4
    GRID = 0.01
    TRANSFER = 600
    CHANGE = 120  # 乗り換えにかかる時間（秒）。経路エンジンの既定と同じ

    def __init__(self, tt: Timetable, day: str, speed: float, roads: Roads) -> None:
        self.tt, self.speed, self.roads = tt, speed, roads
        self.avoid_steep = False
        self.trips = [t for t in tt.trips if tt.runs(t, day)]
        self.at_stop: dict[tuple[str, str], list[tuple[int, int, int]]] = collections.defaultdict(
            list
        )
        for i, t in enumerate(self.trips):
            for k, c in enumerate(t["calls"][:-1]):
                if c[3]:
                    self.at_stop[(t["feed"], c[0])].append((c[2], i, k))
        for v in self.at_stop.values():
            v.sort()
        self.grid: dict[tuple[int, int], list[tuple[str, str]]] = collections.defaultdict(list)
        for key, s in tt.stops.items():
            self.grid[(int(s[1] / self.GRID), int(s[2] / self.GRID))].append(key)
        self.near_cache: dict[tuple[Point, int], list[tuple[tuple[str, str], float]]] = {}

    def steps(self, path: Any) -> list[str]:
        out: list[str] = []
        while path:
            path, i, k, n = path
            trip = self.trips[i]
            a, b = trip["calls"][k], trip["calls"][n]
            names = [self.tt.stops[(trip["feed"], c[0])][0] for c in (a, b)]
            out.append(f"{trip['label']} {names[0]} {hhmm(a[2])}→{names[1]} {hhmm(b[1])}")
        return out[::-1]

    def walks(self, start: Point, path: Any, goal: Point) -> list[tuple[Point, Point]]:
        """歩く区間（家 → 停留所、乗り換え、停留所 → 行き先）。"""
        ends: list[Point] = [goal]
        while path:
            path, i, k, n = path
            trip = self.trips[i]
            ends += [self.tt.at((trip["feed"], trip["calls"][x][0])) for x in (n, k)]
        ends.append(start)
        ends.reverse()
        pairs = zip(ends[::2], ends[1::2], strict=True)
        return [(a, b) for a, b in pairs if a != b]

    def walk(self, a: Point, b: Point) -> tuple[float, float]:
        """歩く距離と秒。道を調べてあればその値、まだなら直線（本当より短い）。"""
        real = self.roads.get(a, b)
        if real is None:
            d = meters(a, b)
            return d, d / self.speed
        if self.avoid_steep and real[2]:
            return math.inf, math.inf
        return real[0], real[1]

    def beside(self, s: tuple[str, str]) -> Near:
        """乗り換えで歩ける停留所（直線で 600m まで）。"""
        return self.near(self.tt.at(s), self.TRANSFER)

    def near(self, at: Point, limit: float, *, into: bool = False) -> Near:
        """歩ける停留所。into は停留所から at へ歩くとき。"""
        key = (at, int(limit) // 100 + 1)
        if key not in self.near_cache:
            r = key[1] * 100
            n = int(r / 900) + 1
            gy, gx = int(at[0] / self.GRID), int(at[1] / self.GRID)
            self.near_cache[key] = [
                (s, d)
                for y in range(gy - n, gy + n + 1)
                for x in range(gx - n, gx + n + 1)
                for s in self.grid.get((y, x), [])
                if (d := meters(at, self.tt.at(s))) <= r
            ]
        out: Near = []
        for s, straight in self.near_cache[key]:
            if straight > limit:
                continue
            there = self.tt.at(s)
            d, sec = self.walk(there, at) if into else self.walk(at, there)
            if d <= limit:
                out.append((s, d, sec))
        return out

    def sure(
        self, start: Point, goal: Point, depart: float, limit: float, latest: float
    ) -> Found | None:
        """find と同じ。ただし、歩く道を全部調べ、本当に歩ける行き方だけを返す。"""
        while found := self.find(start, goal, depart, limit, latest):
            unknown = [w for w in found[3] if self.roads.get(*w) is None]
            if not unknown or self.roads.url is None:
                return found
            for a, b in unknown:
                self.roads.ask(a, b)
        return None

    def find(
        self,
        start: Point,
        goal: Point,
        depart: float,
        limit: float,
        latest: float,
    ) -> Found | None:
        """depart 以降に出て、いちばん早く着く行き方。"""
        best: Found | None = None
        walk, walk_s = self.walk(start, goal)
        if walk <= limit:
            best = (depart + walk_s, walk, ["歩き"], [(start, goal)])
        ends = {s: (d, sec) for s, d, sec in self.near(goal, limit, into=True)}
        # 停留所ごとの（時刻・歩いた距離）の良い組。どちらも負けているものは捨てる
        rode: Labels = collections.defaultdict(list)
        stood: Labels = collections.defaultdict(list)

        def better(table: Labels, at: Any, t: float, w: float) -> bool:
            have = table[at]
            if any(a <= t and b <= w for a, b in have):
                return False
            table[at] = [x for x in have if not (t <= x[0] and w <= x[1])]
            table[at].append((t, w))
            return True

        wave: dict[Any, list[tuple[float, float, Any]]] = collections.defaultdict(list)
        for s, d, sec in self.near(start, limit):
            if better(stood, s, depart + sec, d):
                wave[s].append((depart + sec, d, None))
        for _ in range(self.MAX_RIDES):
            landed: list[tuple[float, float, Any, Any]] = []
            for s, entries in wave.items():
                board = self.at_stop.get(s)
                if not board:
                    continue
                for t, w, path in entries:
                    if (t, w) not in stood[s]:
                        continue
                    seen = set()
                    for dep, i, k in board[bisect.bisect_left(board, (t, -1, -1)) :]:
                        if dep > latest or (best and dep >= best[0]):
                            break
                        trip = self.trips[i]
                        # 同じ停留所を同じ順に回る便は、いちばん早いものだけでよい
                        if (trip["pattern"], k) in seen:
                            continue
                        seen.add((trip["pattern"], k))
                        for n in range(k + 1, len(trip["calls"])):
                            c = trip["calls"][n]
                            if c[1] > latest or (best and c[1] >= best[0]):
                                break
                            at = (trip["feed"], c[0])
                            if c[4] and better(rode, at, c[1], w):
                                landed.append((c[1], w, at, (path, i, k, n)))
            wave = collections.defaultdict(list)
            for t, w, s, path in landed:
                if (t, w) not in rode[s]:
                    continue
                if s in ends and w + ends[s][0] <= limit:
                    done = t + ends[s][1]
                    if done <= latest and (best is None or done < best[0]):
                        walks = self.walks(start, path, goal)
                        best = (done, w + ends[s][0], self.steps(path), walks)
                for s2, d, sec in self.beside(s):
                    ready = t + sec + self.CHANGE
                    if w + d <= limit and better(stood, s2, ready, w + d):
                        wave[s2].append((ready, w + d, path))
        return best if best and best[0] <= latest else None


class Verifier:
    def __init__(self, region: str) -> None:
        conf = yaml.safe_load(
            (ROOT / "config/regions" / f"{region}.yaml").read_text(encoding="utf-8")
        )
        self.conf = conf
        self.rules_conf = yaml.safe_load(
            (ROOT / "config/rehearsal.yaml").read_text(encoding="utf-8")
        )
        clean = ROOT / "var/storage" / region / "clean"
        feeds = json.loads((clean / "gtfs_feeds.json").read_text(encoding="utf-8"))["feeds"]
        used = {f["id"] for f in feeds if f["status"] == "used"}
        have = {p.stem for p in (clean / "gtfs").glob("*.zip")}
        expired = {f["id"] for f in feeds if f["status"] != "used"}
        self.tt = Timetable(clean / "gtfs", have - expired)
        self.used_feeds = sorted(used | (have - expired))
        with (clean / "places/places.csv").open(encoding="utf-8-sig") as f:
            self.places = {r["id"]: r for r in csv.DictReader(x for x in f if x[0] != "#")}
        with (clean / "rail_fares.csv").open(encoding="utf-8-sig") as f:
            self.rail = {(r["from_station"], r["to_station"]): r for r in csv.DictReader(f)}
        towns = clean / "municipalities/municipalities.geojson"
        self.towns = json.loads(towns.read_text(encoding="utf-8"))["features"]
        with (ROOT / "data/manual/support_rules.csv").open(encoding="utf-8-sig") as f:
            self.support = [r for r in csv.DictReader(f)]
        self.count: collections.Counter[tuple[str, bool]] = collections.Counter()
        self.bad: list[str] = []
        self.evidence: list[str] = []
        self.searches: dict[str, Search] = {}
        self.where = ""
        self.answers: Path | None = None
        self.roads = self.road_book(None, None)

    def road_book(self, url: str | None, saved: Path | None) -> Roads:
        c = self.rules_conf
        return Roads(url, saved, c["steep_grade_percent"], c["steep_min_length_m"])

    def town(self, at: Point) -> dict[str, str] | None:
        return next((t["properties"] for t in self.towns if inside(at, t["geometry"])), None)

    def check(self, kind: str, ok: bool, text: str) -> bool:
        self.count[(kind, ok)] += 1
        if not ok:
            self.bad.append(f"[{kind}] {self.where}：{text}")
        return ok

    # --- 1つの区間 ---

    def leg(self, leg: dict[str, Any], day: str, walk_factor: bool = True) -> str:
        t0, t1 = of_day(leg["start_time"], day), of_day(leg["end_time"], day)
        name = f"{leg['from_name']} {hhmm(t0)}→{leg['to_name']} {hhmm(t1)}"
        speed = self.rules_conf["walk_speed_mps"]
        if leg["mode"] == "WALK":
            points = leg["elevation"] or []
            up = sum(max(0.0, b[1] - a[1]) for a, b in pairwise(points))
            want = leg["distance_m"] / speed + up * self.rules_conf["uphill_seconds_per_meter"]
            self.check(
                "D",
                # 道のりと坂から出した時間より短くない。長い分は交差点を渡る・階段を使う時間
                want - 5 <= t1 - t0 <= want * 1.4 + 120,
                f"歩き {name}：{leg['distance_m']:.0f}m・上り{up:.0f}m なら "
                f"{want:.0f}秒のはずが {t1 - t0:.0f}秒",
            )
            return f"歩き {leg['distance_m']:.0f}m（{(t1 - t0) / 60:.0f}分）"
        if leg["mode"] == "TAXI":
            f = self.conf["taxi_fare"]
            over = max(0.0, leg["distance_m"] - f["initial_distance_m"])
            steps = math.ceil(over / f["step_distance_m"])
            want = f["initial_fare_yen"] + steps * f["step_fare_yen"]
            self.check(
                "B", want == leg["fare_yen"], f"タクシー {want}円のはずが {leg['fare_yen']}円"
            )
            slow = leg["distance_m"] / (self.rules_conf["taxi_speed_kmh"] / 3.6)
            self.check("C", t1 >= t0, f"タクシーの時刻が逆 {name}（{slow:.0f}秒）")
            return (
                f"タクシー {leg['distance_m'] / 1000:.1f}km＝{f['initial_fare_yen']}円"
                f"＋{f['step_fare_yen']}円×{steps}＝{want}円"
            )
        found = self.tt.match(leg, day)
        if not self.check("A", bool(found), f"時刻表に無い便 {leg['route_name']} {name}"):
            return f"**時刻表に無い** {name}"
        trip = found[0][0]
        text = f"{trip['label']} {name}"
        if leg["mode"] == "RAIL" and trip["feed"].startswith("rail"):
            return self.rail_leg(leg, text, trip)
        fares = {self.tt.fare(t, t["calls"][a][0], t["calls"][b][0]) for t, a, b in found}
        same = leg["fare_yen"] in fares
        shown = "・".join("不明" if f is None else f"{f}円" for f in sorted(fares, key=str))
        self.check("B", same, f"{text} の運賃表は {shown}、結果は {leg['fare_yen']}円")
        return f"{text}（便 `{trip['id']}`・運賃表 {shown}）"

    def rail_leg(self, leg: dict[str, Any], text: str, trip: dict[str, Any]) -> str:
        parts = leg["fare_parts"]
        if leg["fare_yen"] is None:
            known = (leg["from_name"], leg["to_name"]) in self.rail
            self.check("B", not known, f"{text}：運賃表にあるのに運賃不明")
            return f"{text}（便 `{trip['id']}`・運賃不明）"
        express = trip["route"] in self.conf["rail_fares"]["limited_express_routes"]
        shown = []
        for p in parts:
            row = self.rail.get((p["from_name"], p["to_name"]))
            fare = int(row["fare_adult_yen"]) if row else -1
            fee = int(row["limited_express_fee_unreserved_yen"] or 0) if row and express else 0
            joined = p["fare_yen"] == 0 and leg["fare_with_previous"]
            self.check(
                "B",
                (joined or p["fare_yen"] == fare) and p["express_fee_yen"] == fee,
                f"{text}：{p['from_name']}→{p['to_name']} の表は {fare}円＋特急{fee}円、"
                f"結果は {p['fare_yen']}円＋{p['express_fee_yen']}円",
            )
            shown.append(
                f"{p['from_name']}→{p['to_name']} {fare}円" + (f"＋特急{fee}円" if fee else "")
            )
        total = sum(p["fare_yen"] + p["express_fee_yen"] for p in parts)
        self.check("B", total == leg["fare_yen"], f"{text}：会社ごとの合計 {total}円と合わない")
        return f"{text}（便 `{trip['id']}`・運賃表 {'・'.join(shown)}）"

    # --- 1つの結果 ---

    def result(
        self, label: str, home: dict[str, Any], req: dict[str, Any], res: dict[str, Any]
    ) -> None:
        self.where = self.label = label
        legs = {x["id"]: x for x in res["legs"]}
        # 画面の距離は 10m 単位。上限と同じに見える距離までは歩ける（ちょうどは含まない）
        limit = req["walk"]["max_meters"] + self.rules_conf["walk_limit_slack_m"] - 1e-6
        self.evidence.append(f"\n### {label}\n")
        used: list[str] = []
        errands = {e["errand_id"]: e for e in res["errands"]}
        done: collections.Counter[str] = collections.Counter()
        for day in res["week"]:
            for v in day["visits"]:
                done[v["errand_id"]] += 1
                place = self.places[v["place_id"]]
                self.where = f"{label} {JP[day['weekday']]}曜 {v['place_name']}"
                ways = []
                for key in ("outbound", "return_trip"):
                    trip = v[key]
                    used += trip["leg_ids"]
                    ways.append(self.way([legs[i] for i in trip["leg_ids"]], day["date"], limit))
                self.visit_time(v, place, day["date"], legs)
                color = COLORS[v["status"]]
                self.by_family(v, day)
                start, end = (of_day(v[k], day["date"]) for k in ("errand_start", "errand_end"))
                self.evidence.append(
                    f"- **{JP[day['weekday']]}曜 {v['place_name']}（{color}）** "
                    f"用事 {hhmm(start)}〜{hhmm(end)}\n"
                    f"  - 行き：{ways[0]}\n  - 帰り：{ways[1]}"
                )
        self.where = label
        for i, e in enumerate(req["errands"]):
            got = res["errands"][i]
            n = done[got["errand_id"]] + got["unassigned"]
            want = len(e["weekdays"]) if e.get("weekdays") else e["times_per_week"]
            self.check("F", n == want, f"{e['category']} は {want}回のはずが {n}回")
            if e.get("weekdays"):
                days = {DAYS[date.fromisoformat(d).weekday()] for d in got["assigned_dates"]}
                self.check("F", days <= set(e["weekdays"]), f"{e['category']} の曜日が違う {days}")
        self.money(res, [legs[i] for i in used], home)
        for day in res["week"]:
            for v in day["visits"]:
                self.better_trip(home, v, day, legs, limit)
            self.overlaps(home, day, legs, limit)
        self.where = label
        for i, e in enumerate(req["errands"]):
            self.missed(home, e, res["errands"][i], limit, errands)

    def way(self, legs: list[dict[str, Any]], day: str, limit: float) -> str:
        texts = [self.leg(x, day) for x in legs]
        for a, b in pairwise(legs):
            gap = (
                datetime.fromisoformat(b["start_time"]) - datetime.fromisoformat(a["end_time"])
            ).total_seconds()
            self.check("C", gap >= 0, f"乗り継ぎが間に合わない {a['to_name']}（{gap:.0f}秒）")
        walk = sum(x["distance_m"] for x in legs if x["mode"] == "WALK")
        if any(x["mode"] != "TAXI" for x in legs):
            self.check(
                "D", walk <= limit + 0.5, f"歩く距離 {walk:.0f}m が、選んだ {limit}m を超える"
            )
        return " ／ ".join(texts) or "—"

    def windows(
        self, place: dict[str, Any], day: str, errand: dict[str, Any]
    ) -> list[tuple[int, int]]:
        text = place["open_windows"]
        default = self.rules_conf["default_open_window"]
        if text in ("", "不明"):
            spans = [(secs(default["start"]), secs(default["end"]))]
        else:
            # 「tue 09:00-17:00; wed 09:00-17:00」
            today = DAYS[date.fromisoformat(day).weekday()]
            spans = []
            for part in text.split(";"):
                name, _, hours = part.strip().partition(" ")
                if name == today:
                    for h in hours.split(","):
                        opens, closes = h.split("-")
                        spans.append((secs(opens), secs(closes)))
        if errand.get("window"):
            a, b = secs(errand["window"]["start"]), secs(errand["window"]["end"])
            spans = [(max(s, a), min(e, b)) for s, e in spans]
        return spans

    def by_family(self, v: dict[str, Any], day: dict[str, Any]) -> None:
        """家族が送れる日だけ、行きも帰りも家族の車（お金も区間も無い）。"""
        trips = (v["outbound"], v["return_trip"])
        family = [t["by"] == "family" for t in trips]
        want = day["weekday"] in self.family
        self.check(
            "C",
            all(f == want for f in family)
            and (v["status"] == "FAMILY") == want
            and not (want and any(t["leg_ids"] or t["fare_yen"] for t in trips)),
            "家族が送れる日と、家族の車を使う日が合わない",
        )

    def visit_time(
        self, v: dict[str, Any], place: dict[str, Any], day: str, legs: dict[str, Any]
    ) -> None:
        start, end = of_day(v["errand_start"], day), of_day(v["errand_end"], day)
        errand = self.errand_of[v["errand_id"]]
        spans = self.windows(place, day, errand)
        self.check(
            "C",
            any(a <= start and end <= b for a, b in spans),
            f"用事 {hhmm(start)}〜{hhmm(end)} が、開いている時間（と選んだ時間帯）の外",
        )
        stay = (errand.get("stay_minutes") or int(place["default_stay_minutes"])) * 60
        self.check("C", end - start == stay, f"用事の長さが {stay // 60}分でない")
        out, back = v["outbound"], v["return_trip"]
        if out["leg_ids"]:
            self.check(
                "C",
                of_day(legs[out["leg_ids"][-1]]["end_time"], day) <= start,
                "着く前に用事が始まる",
            )
            self.check(
                "C",
                of_day(legs[out["leg_ids"][0]]["start_time"], day)
                >= secs(self.rules_conf["day_start"])
                or out["by"] != "transit",
                "朝の出発が早すぎる",
            )
        if back["leg_ids"]:
            self.check(
                "C",
                of_day(legs[back["leg_ids"][0]]["start_time"], day) >= end,
                "用事が終わる前に出る",
            )
            self.check(
                "C",
                of_day(legs[back["leg_ids"][-1]]["end_time"], day)
                <= secs(self.rules_conf["return_limit"])
                or back["by"] != "transit",
                "帰りが限度より遅い",
            )
        if v["status"] == "FAMILY":
            return
        both = (out["by"] == "transit") + (back["by"] == "transit")
        want = {2: "GREEN", 1: "YELLOW", 0: "RED"}[both]
        self.check("C", want == v["status"], f"色 {v['status']} が、行き帰りの乗り物と合わない")

    # --- お金 ---

    def money(self, res: dict[str, Any], used: list[dict[str, Any]], home: dict[str, Any]) -> None:
        cost = res["week_cost"]
        transit = sum(x["fare_yen"] or 0 for x in used if x["mode"] in RIDES)
        taxi = sum(x["fare_yen"] for x in used if x["mode"] == "TAXI")
        got = {i["category"]: i["yen"] for i in cost["items"] if i["kind"] == "fare"}
        self.check("E", got.get("transit", 0) == transit, f"バス・電車 {transit}円、結果は {got}")
        self.check("E", got.get("taxi", 0) == taxi, f"タクシー {taxi}円、結果は {got}")
        self.check("E", cost["without_support"] == transit + taxi, "支援なしの合計が合わない")
        off, why = self.savings(used, home)
        self.check(
            "E",
            cost["with_support"] == transit + taxi - off,
            f"支援ありは {transit + taxi - off}円のはずが {cost['with_support']}円（{why}）",
        )
        unknown = any(x["mode"] in RIDES and x["fare_yen"] is None for x in used)
        self.check("E", unknown == cost["fare_unknown"], "「運賃不明」の印が合わない")
        self.evidence.append(
            f"- **お金** バス・電車 {transit:,}円 ＋ タクシー {taxi:,}円 ＝ {transit + taxi:,}円。"
            f"支援 −{off:,}円{f'（{why}）' if why else ''} → **{cost['with_support']:,}円**"
        )

    def savings(self, used: list[dict[str, Any]], home: dict[str, Any]) -> tuple[int, str]:
        """使える支援（確認済みのものだけ）で引ける額を、一覧から求め直す。"""
        wide = self.conf["prefecture_wide_code"]
        rules = []
        for r in self.support:
            if r["needs_review"] == "true" or r["municipality_code"] not in (
                home["municipality"],
                wide,
            ):
                continue
            towns = r["applies_in_municipalities"].split("|")
            if (
                r["residence_required"] == "true"
                and r["municipality_code"] == wide
                and towns != [""]
                and not {home["municipality"], wide} & set(towns)
            ):
                continue
            if r["min_age"] and self.age < int(r["min_age"]):
                continue
            rules.append(r)
        unit = self.rules_conf["fare_round_unit_yen"]
        off: dict[str, int] = collections.Counter()
        left: list[list[Any]] = []  # （割引後の額・事業者・タクシーか・市町村）
        for x in used:
            if x["mode"] == "WALK" or not x["fare_yen"]:
                continue
            place = x["id"].split("-", 1)[1].rsplit("-", 3)[0]
            towns = {home["municipality"], self.places[place]["municipality_code"]}
            if x["mode"] == "TAXI":
                agency = ""
            else:
                trip = self.tt.match(x, x["start_time"][:10])
                agency = trip[0][0]["agency"] if trip else ""
            best, who = x["fare_yen"], None
            for r in rules:
                if r["type"] not in ("half_fare", "percent_off", "full_exemption", "special_fare"):
                    continue
                if not self.covers(r, x["mode"], agency, towns):
                    continue
                percent = {"half_fare": 50, "full_exemption": 100}.get(
                    r["type"], float(r["value_min"] or 0)
                )
                price = math.ceil(x["fare_yen"] * (100 - percent) / 100 / unit - 1e-9) * unit
                if price < best:
                    best, who = price, r["support_id"]
            if who:
                off[who] += x["fare_yen"] - best
            left.append([best, x["mode"], agency, towns])
        for r in rules:
            if r["type"] != "annual_voucher":
                continue
            budget = float(r["value_min"]) * 7 / 365
            for taxi in (True, False):
                mine = [
                    y for y in left if (y[1] == "TAXI") == taxi and self.covers(r, y[1], y[2], y[3])
                ]
                use = int(min(budget, sum(y[0] for y in mine)))
                budget -= use
                off[r["support_id"]] += use
                for y in mine:
                    part = min(use, y[0])
                    y[0] -= part
                    use -= part
        off = {k: v for k, v in off.items() if v}
        return sum(off.values()), "・".join(f"{k} {v:,}円" for k, v in off.items())

    @staticmethod
    def covers(r: dict[str, str], mode: str, agency: str, towns: set[str]) -> bool:
        modes = r["modes"].split("|")
        if mode == "TAXI":
            return "taxi" in modes and bool(towns & set(r["applies_in_municipalities"].split("|")))
        kind = {"BUS": ("bus", "community_bus"), "RAIL": ("rail",), "TRAM": ("tram",)}.get(mode, ())
        return bool(set(kind) & set(modes)) and agency in r["gtfs_agency_ids"].split("|")

    # --- もっと良い便 ---

    SLACK = 1800

    def better_trip(
        self,
        home: dict[str, Any],
        v: dict[str, Any],
        day: dict[str, Any],
        legs: dict[str, Any],
        limit: float,
    ) -> None:
        """用事の時間はそのままで、30分以上遅く出る行き・早く帰れる帰りがあるか。"""
        date_ = day["date"]
        self.where = f"{self.label} {JP[day['weekday']]}曜 {v['place_name']}"
        place = self.places[v["place_id"]]
        at, start = (float(place["lat"]), float(place["lon"])), (home["lat"], home["lon"])
        search = self.search(date_)
        begin, end = of_day(v["errand_start"], date_), of_day(v["errand_end"], date_)
        for key in ("outbound", "return_trip"):
            trip = v[key]
            if trip["by"] != "transit":
                continue
            ids = trip["leg_ids"]
            if key == "outbound":
                leave = of_day(legs[ids[0]]["start_time"], date_) + self.SLACK
                found = search.sure(start, at, leave, limit, begin) if leave < begin else None
                text = f"家を出る {hhmm(leave - self.SLACK)}・用事 {hhmm(begin)}"
            else:
                back = of_day(legs[ids[-1]]["end_time"], date_) - self.SLACK
                found = search.sure(at, start, end, limit, back) if back > end else None
                text = f"用事の終わり {hhmm(end)}・家に着く {hhmm(back + self.SLACK)}"
            if found:
                text += f"。別の行き方：{'、'.join(found[2])}"
                text += f"（着 {hhmm(found[0])}・歩き {found[1]:.0f}m）"
            self.check("H", found is None, text)

    def search(self, day: str) -> Search:
        if day not in self.searches:
            speed = self.rules_conf["walk_speed_mps"]
            self.searches[day] = Search(self.tt, day, speed, self.roads)
        self.searches[day].avoid_steep = self.avoid_steep
        return self.searches[day]

    def overlaps(
        self, home: dict[str, Any], day: dict[str, Any], legs: dict[str, Any], limit: float
    ) -> None:
        """同じ日の2つの用事が重なるとき、続けて行ける順番が本当に無いか。"""
        date_ = day["date"]
        self.where = f"{self.label} {JP[day['weekday']]}曜"

        def span(v: dict[str, Any]) -> tuple[float, float]:
            ids = [v["outbound"]["leg_ids"], v["return_trip"]["leg_ids"]]
            return (
                of_day(legs[ids[0][0]]["start_time"] if ids[0] else v["errand_start"], date_),
                of_day(legs[ids[1][-1]]["end_time"] if ids[1] else v["errand_end"], date_),
            )

        for a, b in combinations(day["visits"], 2):
            (a0, a1), (b0, b1) = span(a), span(b)
            text = ""
            if a0 < b1 and b0 < a1 and a["status"] == b["status"] == "GREEN":
                for x, y in ((a, b), (b, a)):
                    one = self.round_trip(home, *self.asked(x), limit, 0, day=date_)
                    two = one and self.round_trip(home, *self.asked(y), limit, one[1][0], day=date_)
                    if one and two:
                        text = (
                            f"{x['place_name']}（{'、'.join(one[0][2] + one[1][2])}・"
                            f"家に着く {hhmm(one[1][0])}）→ {y['place_name']}"
                            f"（{'、'.join(two[0][2] + two[1][2])}・家に着く {hhmm(two[1][0])}）"
                        )
                        break
            self.check("I", not text, text)

    def asked(self, v: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        return self.places[v["place_id"]], self.errand_of[v["errand_id"]]

    def round_trip(
        self,
        home: dict[str, Any],
        place: dict[str, Any],
        errand: dict[str, Any],
        limit: float,
        begin: float,
        *,
        day: str,
    ) -> tuple[Found, Found] | None:
        """begin より後に家を出て、いちばん早く帰れる往復（20分おきに出かけてみる）。"""
        at = (float(place["lat"]), float(place["lon"]))
        start = (home["lat"], home["lon"])
        stay = (errand.get("stay_minutes") or int(place["default_stay_minutes"])) * 60
        end_limit = secs(self.rules_conf["return_limit"])
        early = self.rules_conf["max_early_arrival_minutes"] * 60
        first = max(secs(self.rules_conf["day_start"]), int(begin))
        search = self.search(day)
        for a, b in self.windows(place, day, errand):
            for depart in range(first, b - stay + 1, 1200):
                go = search.sure(start, at, depart, limit, min(b, end_limit) - stay)
                if go is None:
                    break
                if go[2] == ["歩き"]:
                    go = (max(go[0], a), *go[1:])
                if go[0] < a - early:
                    continue
                back = search.sure(at, start, max(go[0], a) + stay, limit, end_limit)
                if back:
                    return go, back
                break
        return None

    # --- 見落とし ---

    def missed(
        self,
        home: dict[str, Any],
        errand: dict[str, Any],
        got: dict[str, Any],
        limit: float,
        _errands: dict[str, Any],
    ) -> None:
        if not got.get("place"):
            return
        place = self.places[got["place"]["id"]]
        for d in got["days"]:
            if not d["available"] or d["status"] == "GREEN":
                continue
            day = d["date"]
            found = self.round_trip(home, place, errand, limit, 0, day=day)
            text = ""
            if found:
                text = (
                    f"{JP[d['weekday']]}曜 {got['place']['name']} は行ける："
                    f"{'、'.join(found[0][2])}（着 {hhmm(found[0][0])}・歩き {found[0][1]:.0f}m）／"
                    f"{'、'.join(found[1][2])}（着 {hhmm(found[1][0])}・歩き {found[1][1]:.0f}m）。"
                    f"結果は {d['status']}（{'・'.join(d['reasons'])}）"
                )
            self.check("G", found is None, text)

    # --- 頼む ---

    def ask(self, api: str, home: dict[str, Any], label: str, req: dict[str, Any]) -> None:
        res = fetch(api, req, self.answers)
        lat, lon = grid_center(home["lat"], home["lon"])
        home = {**home, "lat": lat, "lon": lon}
        self.avoid_steep = req["walk"]["avoid_steep"]
        self.age = AGE_LOW[req["age_group"]]
        self.family = set(req.get("family_pickup_days") or [])
        self.errand_of = {
            e["errand_id"]: q for e, q in zip(res["errands"], req["errands"], strict=True)
        }
        self.result(label, home, req, res)

    def report(self, path: Path, api_note: str) -> None:
        lines = [
            "# 計算の検証（別のプログラムでの検算）",
            "",
            f"- 確かめた日：{date.today()}／対象：{api_note}",
            "- 作り方：`scripts/verify_results.py`。アプリの計算を使わず、"
            "元のデータ（時刻表・運賃表など）から計算し直した。"
            "歩く道の距離と坂だけは OpenTripPlanner に聞いた",
            f"- 使った時刻表：{len(self.used_feeds)} 個（{'、'.join(self.used_feeds)}）",
            "",
            "| 確かめたこと | 合った | 違った |",
            "|---|---:|---:|",
            *(
                f"| {k} {v} | {self.count[(k, True)]:,} | {self.count[(k, False)]:,} |"
                for k, v in CHECKS.items()
            ),
            "",
            "## 違ったもの",
            "",
            *([*HOW_TO_READ, ""] if any(x.startswith(("[G]", "[H]")) for x in self.bad) else []),
            *([f"- {x}" for x in self.bad] or ["なし"]),
            "",
            "## この検算では分からないこと",
            "",
            *NOT_CHECKED,
            "",
            "## 1件ずつの根拠",
            *self.evidence,
        ]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def plans() -> list[tuple[str, dict[str, Any]]]:
    """いろいろな予定。"""
    am, pm = {"start": "06:00", "end": "12:00"}, {"start": "12:00", "end": "18:00"}

    def e(category: str, **kw: Any) -> dict[str, Any]:
        return {"category": category, **kw}

    return [
        (
            "よくある予定・800m",
            {
                "errands": [
                    e("hospital", weekdays=["tue"], window=am),
                    e("supermarket", weekdays=["mon", "fri"], window=am),
                ],
                "walk": {"max_meters": 800, "avoid_steep": True},
                "age_group": "75_84",
            },
        ),
        (
            "市民センター・老人福祉センターなど・500m",
            {
                "errands": [
                    e("community_center", weekdays=["wed"], window=pm),
                    e("senior_center", weekdays=["thu"]),
                    e("city_office", weekdays=["mon"], window=am),
                    e("pharmacy", times_per_week=1),
                ],
                "walk": {"max_meters": 500, "avoid_steep": True},
                "age_group": "65_74",
            },
        ),
        (
            "土日の買い物と診療所・1500m・坂も歩く",
            {
                "errands": [
                    e("supermarket", weekdays=["sat", "sun"], window=pm),
                    e("clinic", times_per_week=2),
                ],
                "walk": {"max_meters": 1500, "avoid_steep": False},
                "age_group": "85_plus",
            },
        ),
    ]


def family_plans() -> list[tuple[str, dict[str, Any]]]:
    """家族が送れる日がある予定（--family のとき）。"""
    am = {"start": "06:00", "end": "12:00"}
    return [
        (
            "家族が月・土に送れる・800m",
            {
                "errands": [
                    {"category": "supermarket", "weekdays": ["mon", "fri"], "window": am},
                    {"category": "pharmacy", "weekdays": ["mon"], "window": am},
                    {"category": "hospital", "times_per_week": 1},
                ],
                "walk": {"max_meters": 800, "avoid_steep": True},
                "age_group": "75_84",
                "family_pickup_days": ["mon", "sat"],
            },
        )
    ]


def more_plans() -> list[tuple[str, dict[str, Any]]]:
    """直すときに使っていない家（more_homes）のための、別の予定。"""
    am, pm = {"start": "06:00", "end": "12:00"}, {"start": "12:00", "end": "18:00"}

    def plan(
        errands: list[dict[str, Any]], max_meters: int, avoid_steep: bool, age: str
    ) -> dict[str, Any]:
        walk = {"max_meters": max_meters, "avoid_steep": avoid_steep}
        return {"errands": errands, "walk": walk, "age_group": age}

    return [
        (
            "通院と薬局・300m",
            plan(
                [
                    {"category": "clinic", "weekdays": ["mon"], "window": am},
                    {"category": "pharmacy", "weekdays": ["mon"], "window": am},
                    {"category": "supermarket", "weekdays": ["sat"], "window": am},
                ],
                300,
                True,
                "85_plus",
            ),
        ),
        (
            "午後の病院と買い物・1000m",
            plan(
                [
                    {"category": "hospital", "weekdays": ["thu"], "window": pm},
                    {"category": "supermarket", "times_per_week": 2},
                    {"category": "senior_center", "weekdays": ["fri"], "window": am},
                ],
                1000,
                True,
                "75_84",
            ),
        ),
        (
            "役場と日曜の買い物・800m・坂も歩く",
            plan(
                [
                    {"category": "city_office", "weekdays": ["wed"]},
                    {"category": "community_center", "weekdays": ["tue"], "window": pm},
                    {"category": "supermarket", "weekdays": ["sun"], "window": am},
                ],
                800,
                False,
                "65_74",
            ),
        ),
    ]


def more_homes(
    stops: dict[tuple[str, str], tuple[str, float, float, str]],
    areas: list[dict[str, Any]],
    count: int,
) -> list[dict[str, Any]]:
    """見本の家のほかに、市町村ごとに count か所。

    選ぶ人の都合が入らないよう、停留所をハッシュの順に並べて取り、そこから 100〜400m ずらす。
    同じ時刻表なら毎回同じ場所になる。
    """
    homes: list[dict[str, Any]] = []
    for area in areas:
        box = area["bbox"]
        taken: list[Point] = []
        ordered = sorted(
            (hashlib.sha256("|".join(key).encode()).digest(), stop) for key, stop in stops.items()
        )
        for digest, (name, lat, lon, _) in ordered:
            if len(taken) == count:
                break
            in_box = box["south"] <= lat <= box["north"] and box["west"] <= lon <= box["east"]
            if not in_box or any(meters((lat, lon), t) < 1000 for t in taken):
                continue
            taken.append((lat, lon))
            angle, away = digest[0] / 256 * 2 * math.pi, 100 + digest[1] / 255 * 300
            homes.append(
                {
                    "id": f"more-{area['code']}-{len(taken)}",
                    "label": f"{name}の近く",
                    "lat": round(lat + math.cos(angle) * away / 111_000, 6),
                    "lon": round(
                        lon + math.sin(angle) * away / 111_000 / math.cos(math.radians(lat)), 6
                    ),
                }
            )
    return homes


def fetch(api: str, req: dict[str, Any], answers: Path | None) -> dict[str, Any]:
    """アプリの答え。answers があれば取っておき、次からは同じものを使う。"""
    body = json.dumps(req, sort_keys=True).encode()
    saved = answers / f"{hashlib.sha256(body).hexdigest()[:16]}.json" if answers else None
    if saved and saved.exists():
        return dict(json.loads(saved.read_text(encoding="utf-8")))
    r = urllib.request.Request(
        f"{api}/rehearsal", data=body, headers={"content-type": "application/json"}
    )
    with urllib.request.urlopen(r, timeout=300) as reply:
        text = reply.read().decode()
    if saved:
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(text, encoding="utf-8")
    return dict(json.loads(text))


def one_home(
    job: tuple[str, str, dict[str, Any], Path | None, str | None, list[tuple[str, dict[str, Any]]]],
) -> tuple[Any, list[str], list[str]]:
    """1軒分（家ごとに別のプロセスで動かす）。"""
    region, api, home, answers, roads, todo = job
    v = Verifier(region)
    v.answers = answers
    v.roads = v.road_book(roads, answers / f"roads-{home['id']}.txt" if answers else None)
    for name, plan in todo:
        req = {"home": {"lat": home["lat"], "lon": home["lon"]}, **plan}
        v.ask(api.rstrip("/"), home, f"{home['label']}・{name}", req)
    v.roads.save()
    return v.count, v.bad, v.evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--region", required=True)
    parser.add_argument("--api", required=True)
    parser.add_argument("--homes", help="この家だけ（カンマ区切り）")
    parser.add_argument(
        "--more", type=int, default=0, help="見本のほかに、市町村ごとにこの数の家を足す"
    )
    parser.add_argument(
        "--family", action="store_true", help="予定を、家族が送れる日があるものに替える"
    )
    parser.add_argument("--out", type=Path)
    parser.add_argument("--answers", type=Path, help="アプリの答えを取っておくフォルダ")
    parser.add_argument("--roads", help="歩く道を調べる OpenTripPlanner の URL")
    parser.add_argument("--fetch-only", action="store_true", help="答えを取るだけ")
    args = parser.parse_args()
    v = Verifier(args.region)
    jobs = [(h, plans()) for h in v.conf["demo_homes"]]
    for h in more_homes(v.tt.stops, v.conf["demo_municipalities"], args.more):
        if town := v.town((h["lat"], h["lon"])):
            h |= {"municipality": town["code"], "label": f"{h['label']}（{town['name']}）"}
            jobs.append((h, more_plans()))
    if args.family:
        jobs = [(h, family_plans()) for h, _ in jobs]
    if args.homes:
        jobs = [(h, todo) for h, todo in jobs if h["id"] in args.homes.split(",")]
    if args.fetch_only:
        asks = [
            {"home": {"lat": h["lat"], "lon": h["lon"]}, **plan}
            for h, todo in jobs
            for _, plan in todo
        ]
        with ThreadPoolExecutor(max_workers=2) as threads:
            for n, _ in enumerate(threads.map(lambda q: fetch(args.api, q, args.answers), asks), 1):
                print(n, "/", len(asks), flush=True)
        return 0
    with ProcessPoolExecutor(max_workers=min(WORKERS, len(jobs))) as pool:
        for part in pool.map(
            one_home,
            [(args.region, args.api, h, args.answers, args.roads, todo) for h, todo in jobs],
        ):
            count, bad, evidence = part
            v.count.update(count)
            v.bad += bad
            v.evidence += evidence
    out = args.out or ROOT / f"docs/verification-{args.region}.md"
    total = sum(len(todo) for _, todo in jobs)
    v.report(out, f"{len(jobs)} か所の家・{total} 通りの予定")
    for k, text in CHECKS.items():
        print(f"{k} {text}：合った {v.count[(k, True)]}・違った {v.count[(k, False)]}")
    for x in v.bad[:40]:
        print("-", x)
    return 1 if v.bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    raise SystemExit(main())
