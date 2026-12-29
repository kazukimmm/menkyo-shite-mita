# data/manual — 人が手で作るデータ

自動で取り込めず、人が調べて手で作るデータを置く。`DATA_MODE=real` のときに読む（架空のサンプルは `data/fixtures`）。

> `support_rules.csv` は、高知県警察「運転免許証の自主返納支援」協賛店一覧（令和8年7月1日現在）の書き起こし。
> 列の説明と、まだやること（要確認 22 件の確認、空の `gtfs_agency_ids`・`applies_in_municipalities`）は
> [support_rules_README.md](support_rules_README.md)。

## rail_kochi/ — 鉄道の時刻表と運賃（GitHub には入っていない）

各社の公式サイトの時刻表・運賃表をもとに、手作業で作ったデータ。元データを配り直さないため、`.gitignore` に入れてある
（docs/open-questions.md #55・#89）。新しい PC では、持っている人からもらって同じ場所に置く。無ければ取り込みを飛ばす（落ちない）。

| ファイル | 使い方 |
|---|---|
| `gtfs_rail_kochi/` | `config/regions/kochi.yaml` の `source: manual` のフィード。pipeline が zip にして、ほかの GTFS と同じように検査し、グラフに入れる |
| `鉄道運賃.csv` | 鉄道の区間の運賃（`rail_fares`）。会社をまたぐときは、つなぎの駅で区切って足す |
| `鉄道時刻表_高知_四万十.csv`・`出典一覧.csv` | 出どころの記録（計算では読まない）。画面に出す一覧は `handmade_rail.sources` |

`stops.txt` の駅の位置は `rehearsal-pipeline fill-rail-stations --region <地域>` が、国土数値情報（鉄道）の駅の線の中心で埋める。
会社と駅名の合わない駅があれば、何も書かずに一覧を出して止まる。

## support_rules.csv — 返納支援の一覧

列の形は2つ読める。**書き起こしの形**（support_rules_README.md。`gtfs_agency_ids`・`documents`・`limits` の列）と、
下の表の形。書き起こしの形は、読むときに次のように下の形へ直す（`make pipeline` の load-support-rules と API の読み込み口が同じ直し方をする）。

| 書き起こし | 直したあと |
|---|---|
| `gtfs_agency_ids` | `agency_ids` |
| `applies_in_municipalities` | 同じ名前のまま |
| `limits`・`documents` | `other_conditions`（「制限。必要な書類：○○」） |
| modes の `community_bus` / `rail` / `none` | `bus` / `train` / `other` |
| value_unit の `yen_per_year` | `yen`（年額であることは type の `annual_voucher` が表す） |
| （列なし）`needs_driving_history_certificate` | 空欄（書類は documents に書いてある） |
| （列なし）`is_sample` | `false` |

### どこで効くか（docs/open-questions.md #50）

- **バス・電車**：`agency_ids` の事業者の区間だけ。空なら費用に入れない
- **タクシー**：乗る場所か降りる場所が `applies_in_municipalities` の市町村にある区間だけ。空なら費用に入れない
- **住んでいる場所の条件**は `municipality_code` と `residence_required` で別に決める。
  `municipality_code` は「誰が使えるか（住んでいる市町村）」、`applies_in_municipalities` は「どこで使えるか」

どちらの列も、候補は `make support-scope` で一覧にできる（書き換えはしない）。確かめてから手で入れる。
要確認の行のうち、デモ地域の結果に影響するものは `make review-support` で出る。

1行 = 1つの支援。UTF-8（BOM 可）。`#` で始まる行はコメント。一覧の値は `|` で区切る。
列名だけ（0件）でもエラーにならず、「支援ルール0件（未入力）」と表示される。

| 列 | 必須 | 内容 | 例 |
|---|---|---|---|
| municipality_code | ○ | 市町村コード（5桁・検査数字なし）。県全域の支援は県の `prefecture_wide_code`（高知県は `39000`） | `39201` |
| support_id | ○ | 支援の ID（ファイル内で重複しない） | `kochi-city-bus-half` |
| provider | ○ | 支援を出しているところ | `高知市` |
| modes | ○ | 対象の乗り物（`bus` `train` `tram` `taxi` `demand` `ferry` `other`） | `bus\|tram` |
| agency_ids |  | 対象の事業者（GTFS の agency_id） | `tosaden` |
| applies_in_municipalities |  | その支援が使える市町村コード（`\|` 区切り）。決まっていなければ空 | `39201\|39204` |
| type | ○ | 種類（下の表）。空欄は `unknown` | `half_fare` |
| area_label |  | 使える範囲の説明 | `市内全域` |
| service_names |  | 対象の路線・サービス名 | `市内線\|郊外線` |
| value_unit | ○ | 値の単位：`percent`（割引率）`yen`（金額）`count`（枚数・回数）`none` | `percent` |
| value_min / value_max |  | 値の幅（決まっていれば同じ値） | `50` / `50` |
| needs_review |  | 内容を確かめる必要があるか。**空欄は true（要確認）** | `false` |
| review_note |  | 何を確かめるか | `対象年齢が要綱と HP で違う` |
| min_age |  | 対象の年齢（以上） | `65` |
| residence_required |  | 住んでいることが条件か | `true` |
| needs_driving_history_certificate |  | 運転経歴証明書が要るか | `true` |
| other_conditions |  | そのほかの条件 | `年度内1回` |
| how_to_apply |  | 申し込み方 | `市役所の窓口で申請` |
| source_url | ○ | 出典の URL（架空のサンプルは `SAMPLE`） | `https://...` |
| as_of |  | 確認した日（YYYY-MM-DD） | `2026-12-01` |
| is_sample |  | 架空のサンプルか。real では true の行は読まない | `false` |

### type（種類）

| type | 意味 | 費用の計算 |
|---|---|---|
| `percent_off` | ○割引 | 使う |
| `half_fare` | 半額 | 使う |
| `full_exemption` | 無料 | 使う |
| `pass_discount` | 定期券・フリーパスの割引 | 使わない（定期券の値段のデータが無い）。「やること」に出す |
| `special_fare` | 特別な運賃・切符 | 単位が `percent` なら割引率として使う。`yen`（1回○円）は使わない |
| `annual_voucher` | 年間の利用券（○円分） | 使う（年額×7÷365（1週間分）を、使える区間の額から引く） |
| `one_time_voucher` | 1回だけの利用券 | 使わない。「1回だけもらえる補助」として別に出す |
| `ticket` | 回数券の配布 | 使わない。金額（円）が分かれば上と同じ、分からなければ「やること」だけ |
| `fee_subsidy` | 手数料などの補助（運賃に効かない） | **使わない** |
| `unknown` | 内容が分からない | **使わない** |

### 要確認（needs_review=true）の行
金額の計算には使わない。「返す前にやること」には「内容を確認中」と付けて出す。

## fares/ — 運賃の補助テーブル

GTFS に運賃ファイルが無いフィードの運賃を、`fares/<フィードID>.csv` に人が調べて書く（均一運賃と区間ごとの運賃）。列と使い方は [fares/README.md](fares/README.md)。

## places_override.csv — 行き先を手で足す表

OSM に載っていない行き先（新しいスーパー・小さな診療所・移動販売の停車場所など）を足す。`id` を OSM の行き先と同じ（`osm-…`）にすると、その行き先の名前や時間を直せる。列は架空のサンプル（`data/fixtures/places_sample.csv`）と同じで、最後に `note`（メモ）がある。

| 列 | 内容 | 例 |
|---|---|---|
| id | 行き先の ID | `manual-001` |
| category | `hospital` `clinic` `supermarket` `city_office` `pharmacy` `other` | `clinic` |
| name | 名前 | |
| lat / lon | 緯度・経度（WGS84） | |
| municipality_code | 市町村コード（5桁） | |
| default_stay_minutes | ふつうの滞在時間（分） | `60` |
| open_windows | 行ける時間帯（下の書き方）。空欄は「不明」 | `mon-fri 09:00-12:00,14:00-17:00; sat 09:00-12:00` |
| source | 出典 | |
| is_sample | 架空か | `false` |
| note | メモ | |

いま入っているのは、高知市・四万十町とその近くのスーパー 53 店（2026-12-24 に各社の公開している店舗一覧で確認）。店は変わるので、公開の前にもう一度見直す。

## places_closed.csv — もう無い店を外す表

OSM に残っている、もう無い店・二重の登録・種類の間違いを `id` で外す。`reason` に理由と確かめた所、`checked_on` に確かめた日を書く。

places_override.csv の open_windows の書き方：`;` で区切って「曜日 時間帯,時間帯」を並べる。曜日は `mon`〜`sun`、範囲 `mon-fri`、毎日 `daily`。書いていない曜日は休み。
