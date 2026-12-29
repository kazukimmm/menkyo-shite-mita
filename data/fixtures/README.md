# data/fixtures — 架空のサンプルデータ（SAMPLE）

ここに置くデータはすべて **架空（SAMPLE）** です。実在の町・人・住所・道・時刻表・運賃・支援制度ではありません。
座標は高知県内の山あいに置いていますが、その場所に「架空町」はありません。

- `DATA_MODE=fixture`（既定）のときだけ読み込む。`DATA_MODE=real` では読み込まない
- どのファイルも「架空」「SAMPLE」の印がある（CSV は先頭のコメント行と `is_sample=true`、GTFS は名前の「（SAMPLE）」と feed_info）
- **手で直さない。** 設計図 `pipeline/src/rehearsal_pipeline/fixtures/spec.py` を直して `make fixtures` で作り直す
  （`pipeline/tests/test_fixtures.py` が、設計図と中身がずれていないかを確かめる）

## 架空町（SAMPLE）

市町村コード `99999`、県全域コード `99000`（架空県）。地域設定は `config/regions/sample.yaml`。

```
北  奥集落の家(H3)           坂の上の家(H2)
    奥集落バス停                  |  架空坂（急な坂道）
    上の谷バス停                  |
南  西口 ─ 中町 ─ 坂下 ─ 架空町駅前 ─ 病院前 ─ 東町   ← 谷の本線（1番）
                      駅前の家(H1)
```

## ファイル

| ファイル | 中身 |
|---|---|
| `municipalities_sample.geojson` | 行政区域：架空町の境界1つ |
| `places_sample.csv` | 行き先：病院2・診療所1・スーパー2・役場1・薬局1（曜日ごとの時間帯つき） |
| `addresses_sample.csv` | 自宅のサンプル住所3つ（住所検索の偽物が返す） |
| `support_rules_sample.csv` | 返納支援3つ：架空町のバス半額、架空町の年間タクシー券6,000円分、架空県全域のタクシー1割引 |
| `meshes_sample.csv` | 架空町を覆う 250m メッシュ 20個（5×4）。75歳以上人口は適当な値 |
| `gtfs/` | 時刻表（GTFS の標準形式）。`make gtfs-zip` で zip にできる |
| `osm/sample.osm` | 道（OSM XML）：谷の本線・急な坂道（架空坂、incline=18%）・奥集落道・歩く人だけの山道・駅前通り |
| `osm/sample.osm.pbf` | 上の OSM を PBF にしたもの（OTP 2 は PBF しか読まない）。`make fixtures` が作る |
| `dem/dem_sample.tif` | 標高（GeoTIFF、約10m 間隔）：坂の上の家と奥集落のまわりが高い |
| `routing/*.json` | 偽物の経路エンジンが返すシナリオ：家3軒×行き先7か所の行き・帰りを、平日（水曜）と土日（土曜）の2種類（84個）。OTP 2.10.0 が架空町のグラフで出した1日分の経路 |
| `expected/*_SAMPLE.json` | 「車なしの1週間」の期待値：家3軒の入力と結果（スナップショットテストが比べる） |
| `demo/*_SAMPLE.json` | デモ用の結果：家3軒の POST /rehearsal の応答と一覧（index_SAMPLE.json）。画面のデモ用ボタンと審査用の事前計算に使う |
| `real_format/*_SAMPLE.*` | 本物と同じ**形式**の小さなデータ（中身は架空町）：行政区域（国土数値情報 N03 の GeoJSON）、行き先（pipeline が書く places.csv）、メッシュ人口（不動産情報ライブラリ XKT013 の応答）。本物の形なので `is_sample` は false か列なし。アプリは読まず、`pipeline/tests/test_real_format.py` だけが使う。`make fixtures` が作る |
| `otp_responses/*_SAMPLE.json` | OTP の応答そのもの（変換部分の単体テストの見本）：坂の上の家→病院（徒歩・バス）、奥集落の家→病院の17時着（バスが消える例）、車 |

`routing/` と `otp_responses/` は `make otp-build-sample` → `make otp-up` → `make routing-scenarios` で作る（手で直さない）。
`demo/` は `make demo-results` で作る（手で直さない）。
`expected/` は `make expected` で作る（入力は `pipeline/src/rehearsal_pipeline/fixtures/spec.py` の `SAMPLE_REQUESTS`。手で直さない）。

## 自宅のサンプル（想定する結果）

| id | 住所（架空） | 想定 | なぜ |
|---|---|---|---|
| home-station | 架空町本町1-2（SAMPLE） | 緑が多い | 架空町駅前バス停まで約30m。行き先はすべて1番（平日8本）の沿線 |
| home-hill | 架空町坂上3-5（SAMPLE） | 坂で黄が出る | 坂下バス停まで約450m・高低差約80m（平均18%）の坂道 |
| home-hamlet | 架空町奥集落7（SAMPLE） | 赤が出る | 2番は平日3本（町へ朝2本、集落へ19時台1本）で帰りまで半日以上待つ。土日は町へ行く便なし |

※ 緑・黄・赤の判定の決まりはまだ無い（docs/open-questions.md の5番）。上は「ふつうの決まりならこうなるはず」という設計の意図。

## GTFS（架空町営バス）

| 路線 | 平日 | 土日 | 運賃 |
|---|---|---|---|
| 1番 架空町線（西口〜東町、8分） | 各方向 8本 | 各方向 4本 | 200円 |
| 2番 奥集落線（奥集落〜架空町駅前、11分） | 町へ 6:35・7:35、集落へ 19:10 | 集落へ 10:00 のみ | 300円 |

- 有効期間 2026-04-01〜2027-03-31。祝日の運休は入れていない
- 検証：`make validate-gtfs`（MobilityData の gtfs-validator 9.0.1）でエラー0件。
  警告は `mixed_case_recommended_field`（名前の「SAMPLE」が大文字だけ）のみで、架空の印として残している
