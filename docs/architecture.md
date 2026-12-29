# 設計メモ：全体の形

## 作品が出すもの

1. 用事ごとの判定：行き帰りとも公共交通で行ける（緑）／片道だけ（黄）／行けない（赤）
2. 1週間の時間割
3. 1週間の移動費（返納支援の割引を反映）
4. タクシーか家族の送迎が必要な回数
5. 返す前にやること

すべての数字は地図上の場所（どの区間が原因か）と結びつけて見せる。自治体向けには 250m メッシュごとに同じ計算をした地図も出す。

## 層の分け方

```
apps/web（画面） ──HTTP──▶ services/api（FastAPI）
                               │
                               ├─ rehearsal.domain    … データの型（Pydantic）
                               ├─ rehearsal.core      … 純粋な計算（外部に触れない）
                               ├─ rehearsal.ports     … 読み込み口のインターフェース
                               ├─ rehearsal.adapters  … 読み込み口の実装（偽物／本物）と工場（factory）
                               ├─ rehearsal.settings  … 環境変数（pydantic-settings）
                               ├─ rehearsal.planning  … 経路エンジンを包み、問い合わせを並列に流す
                               ├─ rehearsal.service   … 読み込み口から値を集めて core の計算を呼ぶ
                               └─ rehearsal.api       … エンドポイント・応答の型・変換・置き場・ログ
pipeline（CLI） ── rehearsal を import して一括計算（メッシュ地図など）
packages/contracts/openapi.yaml ── API の形の正本 ──▶ apps/web/src/api/schema.gen.ts（自動生成）
config/regions/*.yaml ── 地域固有の値
```

## 「車なしの1週間」の計算（`rehearsal.core`）

入力 `RehearsalRequest`（自宅・用事と頻度・歩ける距離・急坂を避けるか・年齢・送迎できる曜日）から
出力 `RehearsalResult`（week・errands・legs・week_cost・family_burden・todo・assumptions）を作る。
設定の値は `RehearsalSettings`（既定は `config/rehearsal.yaml`）。経路は引数の `Planners` で求める。

| ファイル | 役目 |
|---|---|
| `base_week.py` | GTFS の運行日と祝日から、祝日・特別な運行の日を含まない基準週を選ぶ |
| `candidates.py` | 用事の種類ごとに、近い行き先を最大 N 件（place_id 指定ならそれだけ）。その中のどこへ行くかは `rehearsal.py` の `choose_primary` |
| `slope.py` | 徒歩区間の標高から、上り坂の分だけ歩く時間を延ばし、急坂（steep_sections）を見つける |
| `round_trip.py` | 1つの用事・1つの日の行きと帰りから、緑・黄・赤と理由コードを決める |
| `weekly.py` | 1週間の回数を、家族が送れる曜日 → 緑 → 黄 → 赤の順に割り当てる。いっぱいの日は、動かせる用事を別の日へ移して空ける |
| `options.py` | 行けない用事の曜日・時刻を、バスや列車に合わせる案。求めてある1日分の便を使い回して計算し、行ける回数が増えるものだけを、乗る便の時刻と一緒に返す |
| `rail_fares.py` | 鉄道の運賃。駅と駅の表から引き、会社をまたぐときはつなぎの駅で区切って足す。特急料金・通しの運賃・運賃不明もここで決める |
| `taxi.py` | 地域設定の4つの値から、道のりのタクシー運賃 |
| `support.py` | 支援の条件（年齢・居住・対象の乗り物）と割引 |
| `cost.py` | 1週間に乗った分の費用（支援なし・あり、内訳と区間の ID） |
| `burden.py` | 家族が送れる曜日は行きも帰りも家族の車、ほかの曜日の公共交通で行けない片道はタクシーにする |
| `todo.py` | 使える支援と申請方法、代わりの行き先 |
| `rehearsal.py` | 上をつなぐ組み立て役。行きと帰りの問い合わせは1回にまとめて `Planners.transit` に渡す |

`rehearsal.planning.EnginePlanners` が RoutingEngine を包み、まとめて受け取った問い合わせをスレッドで並列に流す。
見本の住所3軒の結果は `data/fixtures/expected/` に保存し、`test_rehearsal_snapshot.py` が比べる。

## API（`rehearsal.api`）

形の正本は `packages/contracts/openapi.yaml`。手元では http://localhost:8000/docs で試せる。

| エンドポイント | 中身 |
|---|---|
| `GET /geocode?q=` | 住所の文字列 → 候補（住所・lat・lon） |
| `GET /places?lat=&lon=&category=` | 近くの行き先（種類ごとに近い順） |
| `POST /rehearsal` | 車なしの1週間（legs・errands・week・week_cost・family_burden・todo・assumptions） |
| `POST /rehearsal/jobs` | 計算を受け付け、すぐ job_id を返す |
| `GET /rehearsal/jobs/{job_id}` | 順番待ちの番号・進み具合・結果・失敗の理由（回数制限に数えない） |
| `GET /feeds` | 時刻表の一覧（使っているもの・期限切れで対象外のもの） |
| `GET /demos` | 見本の住所の一覧（データの版に入っているもの） |
| `GET /support?municipality_code=` | 返納支援の一覧（出典 URL と時点つき） |
| `GET /health` | 状態と、各部分が偽物か本物か |

| ファイル | 役目 |
|---|---|
| `schemas.py` | 応答の型（正本と同じ名前・形。入力は domain の型をそのまま使う） |
| `convert.py` | core の結果 → 応答。区間の待ち時間・急坂・標高、費用の行（運賃と支援の割引）、前提（assumptions） |
| `deps.py` | 依存性注入。起動時に設定から組み立てた読み込み口を、部品ごとにエンドポイントへ渡す |
| `jobs.py` | 計算の受付と順番待ち。同時に動かす数を CPU の数に絞る。同じ条件は相乗り。入力はログにも結果にも残さない |
| `precomputed.py` | 前もって計算した見本の住所の結果（`var/release/demo`）。別の版のデータや計算で作ったものは使わない |
| `cache.py` | 結果の置き場（`ResultCache`。memory / disk / none を `RESULT_CACHE` で選ぶ）。キーは、家の升目（約 25m）・条件・計算の版（`calc_version.py`）・データの版のハッシュ |
| `logs.py` | ログは処理時間と件数だけ。アクセスログから問い合わせの文字列と接続元を消し、外への問い合わせの URL を出さない |
| `errors.py` | 422 は場所・文・種類だけ（入力の値を返さない）。自宅が地域の外も 422 |

- 結果の `assumptions` に、使った設定値・基準週・データの時点・偽物で動いた部品（`routing=fake` など）・
  サンプルを使ったか・画面に出す注意（「サンプルデータで表示中」）を入れる。
- `week_cost.items` は運賃（支援なし）と支援ごとの割引（負の額）。全部足すと支援ありの合計になる。
  1回だけの券は合計に入れず、`one_time_supports` に分けて出す。
- CORS は `CORS_ALLOW_ORIGINS`（空なら手元の画面 localhost:5173 などだけ）。
- `services/api/tests/test_contract.py` が、FastAPI の出す定義と正本を比べ、実際の応答を正本の JSON Schema で検査する。

## 外部とつながる部分（偽物と本物）

| 部分 | 設定 | 偽物 | 本物 |
|---|---|---|---|
| データ | `DATA_MODE` | `fixture`（data/fixtures の架空サンプル） | `real` |
| 経路計算 | `ROUTING_ENGINE` | `fake` | `otp`（`OTP_URL` が必要） |
| 住所検索 | `GEOCODER` | `fixture` | `gsi` |
| 返納支援ルール | `SUPPORT_RULES_SOURCE` | `csv`（架空の見本） | `csv`（data/manual） |
| データ置き場 | `STORAGE` | `local`（data/fixtures） | `local`（pipeline の成果物 var/storage） |
| 地図（画面） | `VITE_GOOGLE_MAPS_API_KEY` | 簡易表示 | Google Maps |

本物を選んでも必要な値が無いときは、偽物に戻して起動時に警告を出す。現在の状態は `GET /health` の `components` で見られる。

## 読み込み口（ports）と実装（adapters）

| 読み込み口 | 偽物（DATA_MODE=fixture） | 本物（DATA_MODE=real） |
|---|---|---|
| PlaceRepository（近くの行き先を種類ごとに） | CsvPlaceRepository（places_sample.csv） | 同じ実装で var/storage/<地域>/clean/places/places.csv |
| RailFareRepository（鉄道の運賃表） | NoRailFares（運賃表の無い地域） | CsvRailFares（pipeline が置いた `clean/rail_fares.csv`。元は data/manual の手作業の表） |
| SupportRuleRepository（市町村＋県全域の支援） | CsvSupportRuleRepository（support_rules_sample.csv） | 同じ実装で data/manual/support_rules.csv |
| MunicipalityResolver（座標→市町村コード、shapely） | GeoJsonMunicipalityResolver（架空町） | 同じ実装で var/storage/<地域>/clean/municipalities/municipalities.geojson |
| Geocoder（住所→座標の候補） | FixtureGeocoder（サンプル住所3つ） | GsiGeocoder（国土地理院 住所検索API） |
| MeshRepository（市町村ごとの 250m メッシュ） | CsvMeshRepository（meshes_sample.csv） | RealMeshRepository（var/storage/<地域>/clean/mesh/meshes.csv。人口は「不明」がありうる） |
| Storage（ファイルの読み書き） | LocalStorage | LocalStorage |
| RoutingEngine（経路計算。`ports/routing.py`） | FakeRoutingEngine（data/fixtures/routing のシナリオ。無ければ直線距離の徒歩だけ） | OtpRoutingEngine（OpenTripPlanner 2.10.0 の GTFS GraphQL API。5秒で打ち切り） |

経路計算は ROUTING_ENGINE で選ぶ（DATA_MODE ではない）。otp を選んでも OTP_URL が空か、起動時に OTP に繋がらなければ
偽物に戻し、`/health` の `components.routing` に `active: fake` と理由を出す。

どれを使うかは `rehearsal/adapters/factory.py` の `build_adapters()` だけで決める。
DATA_MODE=real では data/fixtures を一切読まない（`tests/test_real_mode.py` が確かめる）。

pipeline が書き、API が読むファイルの場所と形は `rehearsal/data_files.py` の1か所で決める（書く側も読む側もこれを使う）。
どの実装にも `implemented`（実装済みか）の印があり、`adapters/real_parts.py` が集めて `/health` の
`real_parts`・`unimplemented` と、健康診断の「未実装のコード」に出す。新しく骨組みだけを置くときは `implemented = False` にする。

## 今後の予定

