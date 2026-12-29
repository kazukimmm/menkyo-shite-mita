# infra/otp — OpenTripPlanner の設定

版は **OpenTripPlanner 2.10.0**（docker イメージ `opentripplanner/opentripplanner:2.10.0`／
jar `otp-shaded-2.10.0.jar`、sha256 `8acd2808…7990`）。Java で動かすときは Java 25 以上が必要。
版を変えるときは `services/api/src/rehearsal/adapters/routing/otp.py` の `OTP_VERSION`、
`pipeline/src/rehearsal_pipeline/otp.py` の jar の sha256、`docker-compose.yml` のタグをそろえ、
GraphQL のフィールド名を新しい版のスキーマで確かめる。

| ファイル | 中身 |
|---|---|
| `build-config.json` | `"fares": "gtfs"`（GTFS の fare_attributes / fare_rules から運賃を出す。指定しないと OTP は運賃を計算しない）、`"dem"`（標高 GeoTIFF を読み、徒歩区間に標高を付ける。離れた範囲は `dem.tif`・`dem-2.tif`…に分かれ、グラフを作るときに置いてあるものを全部並べる） |
| `router-config.json` | 問い合わせの処理を 5 秒で打ち切る（API 側の待ち時間と同じ）。`itineraryFilters` は、時間帯の便をまとめて受け取るときに遅い便・待つ便を OTP が捨てないよう、既定よりゆるめてある。`wheelchairAccessibility` は、あまり歩かず急な坂（10% 超）も避ける探し方のためのもの（車いすで乗れる便かは見ない）。`removeTransitWithHigherCostThanBestOnStreetOnly` は、その探し方で比べる相手に使う自転車より遅いバスを捨てないためのもの。点数を上げすぎると OTP の中で数があふれてエラーになる |
| `graphs/<地域>/` | グラフの置き場。入力と graph.obj はリポジトリに入れない |

## グラフの作り方

```sh
make otp-build-sample          # 架空町：data/fixtures の GTFS・OSM（PBF）・標高を graphs/sample/ に置いて作る
make otp-build REGION=kochi    # 高知県：graphs/kochi/ に置いたデータで作る（置き方は graphs/kochi/README.md）
make otp-up                    # 起動（REGION 空なら sample）。http://localhost:8080/otp/gtfs/v1
make otp-down                  # 停止
```

`OTP_RUNNER=docker` なら docker compose の `otp` サービス（`profiles: ["otp"]`）、
`OTP_RUNNER=java` なら `.cache/otp/` の jar を Java で動かす（既定 `auto` は docker が動いていれば docker、無いか止まっていれば java）。
java のヒープの上限は `OTP_HEAP`（既定 2g。大きさの目安は docs/perf.md）。
java で動かしたときのログは `data/work/otp/otp-<地域>.log`。

## 分かっていること

- OTP 2 は OSM を PBF でしか読まない（XML の .osm は「壊れたファイル」と出て道が入らない）
- 徒歩区間の標高は `Leg.steps[].elevationProfile`（step の始まりからの距離）に入る
- 「歩いたほうが良い」と判断すると公共交通の経路が消える（`WALKING_BETTER_THAN_TRANSIT`）。
  API 側は公共交通と徒歩だけを別々に求めている（docs/open-questions.md #16）
