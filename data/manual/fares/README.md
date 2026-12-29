# 運賃の補助テーブル（data/manual/fares）

運賃ファイル（`fare_attributes.txt`・`fare_rules.txt`、または Fares v2）が無い GTFS に、人が調べた運賃を足すための表。
ファイル名は地域設定（`config/regions/<地域>.yaml`）の `gtfs_feeds` の `id` に合わせて `<id>.csv` にする。

- `make pipeline`（の `validate-gtfs`）が clean に置くときに、GTFS の運賃ファイルとして書き足す。OTP はそれを読む
- 元の GTFS に運賃があるときは使わない（元の GTFS を優先する）
- 表が無い・見出しだけ（空）のフィードの区間は、結果で「運賃不明」になる（0 円にしない）。健康診断の
  「運賃の無いフィード」と「次に人がやること」に出る
- 本物のデータなので「架空」「SAMPLE」は付けない。出典の URL と時点（`as_of`）を必ず入れる

## 列

| 列 | 中身 |
|---|---|
| `kind` | `flat`（均一運賃）か `section`（区間ごとの運賃） |
| `route_id` | 空ならフィードのすべての路線。入れればその路線だけ（GTFS の `routes.txt` の `route_id`） |
| `from_stop_id`・`to_stop_id` | `section` のときの乗る停留所・降りる停留所（`stops.txt` の `stop_id`）。逆向きにも同じ運賃を使う。`flat` では空 |
| `fare_yen` | 大人の普通運賃（円） |
| `source_url` | 出典（事業者・自治体の運賃のページなど） |
| `as_of` | 出典を確かめた日（YYYY-MM-DD） |
| `note` | メモ |

`#` で始まる行は説明として読み飛ばす。

## 例

```csv
kind,route_id,from_stop_id,to_stop_id,fare_yen,source_url,as_of,note
flat,,,,200,https://www.example.lg.jp/bus/fare,2026-12-22,町内均一
section,R1,S001,S010,350,https://www.example.co.jp/fare,2026-12-22,
```
