# 高知県のグラフの置き場

`make pipeline REGION=kochi`（build-otp-graph）が、取り込んだデータをここに集めてグラフを作ります。
手で作るときは、次のファイルを置いてから `make otp-build REGION=kochi` を実行すると、
架空町と同じ手順でグラフ（graph.obj）ができます。置いたファイルはリポジトリに入りません。

| ファイル | 中身 | 名前の決まり |
|---|---|---|
| GTFS の zip（何個でも） | `config/regions/kochi.yaml` の `gtfs_feeds` の時刻表 | 名前に `gtfs` を含める（例 `kochi-bus-gtfs.zip`） |
| OSM | 四国などの抽出（`config/regions/kochi.yaml` の `osm_extract_url`） | `.osm.pbf` か `.osm` |
| 標高 | 標高の GeoTIFF | `dem.tif`（2枚目からは `dem-2.tif` …） |

設定ファイル（build-config.json・router-config.json）は `make otp-build` が infra/otp からコピーします。
