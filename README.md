# 免許返納してみた — 車のない1週間シミュレーション

**もし、いま免許を返したら、来週の病院と買い物はどうなる？**
家の近くの場所と、いつもの用事を選ぶだけで、車のない1週間を本物の時刻表で計算し、
「行けるか」「いくらかかるか」「どうすれば行けるか」を答える Web アプリです。

**→ [使ってみる](https://13-114-67-29.sslip.io/)**（登録なし・無料。スマホでも PC でも動きます）

公共交通オープンデータチャレンジ2026 応募作品。いまは高知県の高知市と四万十町で使えます。

<p>
  <img src="docs/guide/img/top.jpg" width="190" alt="はじめの画面">
  <img src="docs/guide/img/plan.jpg" width="190" alt="1週間の予定を入れる画面">
  <img src="docs/guide/img/result.jpg" width="190" alt="結果の画面">
  <img src="docs/guide/img/options.jpg" width="190" alt="バスや列車で行ける案の画面">
</p>

## できること

- **1週間をためす**：病院・買い物・役場などの予定を入れると、免許を返した日からの1週間を1日ずつ体験できる
- **お金が分かる**：バスや列車の運賃、返納者の割引、足りないときのタクシー代まで入れた、1週間の合計を出す
- **行ける案が出る**：行けない用事には、「この曜日のこの時刻なら、この便で行ける」という案を出す
- **歩く道も見る**：停留所までの距離だけでなく、坂も計算に入れる。急な坂を避けることもできる
- **家族の車も入れられる**：家族が送れる日は、家族の車で行く1週間にする
- **返す前にやることが分かる**：市町村や県の返納支援と、予約して乗る乗り物を案内する
- **町の担当者には地図**：75歳以上の人が、どの地区で用事に行けなくなるかを見られる

## 使っているデータ

どれか1つでは答えが出ないので、組み合わせて計算しています。

| 知りたいこと | データ |
|---|---|
| その時間に乗れる便と運賃 | バス・路面電車・コミュニティバス・渡船の時刻表（GTFS データリポジトリ）、鉄道の時刻表と運賃表（手作業。このリポジトリには入っていない） |
| 停留所まで歩けるか | 道路の地図（OpenStreetMap）、標高タイル（国土地理院） |
| 用事をすませる場所 | 医療機関（不動産情報ライブラリ）、スーパー・薬局・役場など（OpenStreetMap） |
| どの地区の人が困るか | 将来推計人口（不動産情報ライブラリ）、行政区域（国土数値情報） |
| 返したあとに使える割引 | 市町村・県・事業者の返納支援（公式ページから手作業） |

出典とライセンスは、アプリの「使っているデータについて」と [config/regions/kochi.yaml](config/regions/kochi.yaml) にあります。

## 計算の確かめ方

アプリとは別のプログラムが、元の時刻表と運賃表から計算し直して、結果と突き合わせます（`make verify`）。
2026-12-29 に47か所の家・141通りの予定で確かめ、便・運賃・時間・金額の違いは0件でした。
「行けない」と答えたのに、遠回りをすれば行けるものなどが19件ありました。理由は
[docs/open-questions.md](docs/open-questions.md) の #101 にあります。

## もっと詳しく

- しくみと設計：[docs/architecture.md](docs/architecture.md)
- 開発のルール：[CLAUDE.md](CLAUDE.md)
- 決めたこと・まだ決まっていないこと：[docs/open-questions.md](docs/open-questions.md)

開発中の名前は「免許返納リハーサル」で、プログラムの中では `rehearsal` という名前を使っています。
ここから下は、手元で動かす人・開発する人向けの説明です。鍵や本物のデータがなくても、架空の町のデータで最後まで動きます。

## 必要なもの

| 道具 | 版 | 用途 |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | 0.5 以上 | Python 3.12 と依存の管理（Python 3.12 は uv が自動で入れる） |
| Node.js | 22.12 以上 | 画面・CDK・型生成 |
| make | GNU make | コマンドの入口（Windows は `winget install ezwinports.make`） |
| Docker | 任意 | docker-compose で動かすときだけ |
| Java | 25 以上（任意） | Docker なしで OTP を動かすとき（`winget install Microsoft.OpenJDK.25`）。gtfs-validator は 17 以上 |

## 起動方法（手元）

```sh
make setup   # .env を .env.example から作り、Python と Node の依存を入れ、API の型を生成する
make dev     # api（http://127.0.0.1:8000）と web（http://localhost:5173）を同時に起動する
```

- `.env` は空欄のままで動きます。すべて偽物（fake）と架空のサンプルで動き、起動時に「未設定：〇〇（偽物で動作中）」と出ます。
- 動作確認：`http://127.0.0.1:8000/health` が `{"status":"ok", ...}` と、各部分が偽物か本物かを返します。
  画面（http://localhost:5173）にも同じ状態が出ます。
- API の説明ページ：`http://127.0.0.1:8000/docs`

## 起動方法（docker-compose）

```sh
docker compose up --build   # または make up
```

api が :8000、web が :5173 で起動します。OTP（経路計算エンジン）は profiles で分けてあり、普段は起動しません。

## 経路計算エンジン（OpenTripPlanner）

使っている版は **OpenTripPlanner 2.10.0**（docker イメージ `opentripplanner/opentripplanner:2.10.0`、
または GitHub のリリースの `otp-shaded-2.10.0.jar`）。設定は [infra/otp/](infra/otp/README.md)。

```sh
make otp-build-sample   # 架空町のグラフを作る（data/fixtures の GTFS・OSM・標高から）
make otp-up             # OTP を裏で起動（http://localhost:8080）。問い合わせに答えるまで待つ
make test-integration   # OTP に問い合わせる統合テスト
make otp-down           # 止める
```

- 動かし方は `OTP_RUNNER`：`auto`（docker があれば docker、無ければ Java 25 以上で jar）/ `docker` / `java`
- api から使うときは `.env` に `ROUTING_ENGINE=otp` と `OTP_URL=http://localhost:8080`。
  OTP に繋がらなければ起動時に警告を出して偽物で動きます（`/health` の `components.routing` で分かる）
- 偽物（既定）は `data/fixtures/routing/` のシナリオ（OTP の結果を保存したもの）を返します。
  作り直すときは OTP を起動してから `make routing-scenarios`

## よく使うコマンド

| コマンド | 内容 |
|---|---|
| `make setup` | 初回の準備 |
| `make dev` | api と web を起動 |
| `make test` | すべてのテスト（pytest と vitest）。計算の中心（core）のカバレッジ 90% 未満は失敗 |
| `make lint` | リント（ruff・eslint）と、生成した型が契約と一致しているかの確認 |
| `make typecheck` | 型チェック（mypy・tsc） |
| `make format` | Python の整形を直す |
| `make gen-types`（= `make generate`） | OpenAPI（正本）から画面側の型を作り直す |
| `make check` | lint + typecheck + test（コミット前に） |
| `make fixtures` | 架空町（SAMPLE）のサンプルデータを作り直す |
| `make validate-gtfs` | サンプルの GTFS を MobilityData の gtfs-validator で検証（Java 17 以上。初回は検証ツール約42MBを取得）。`REGION=kochi` ならデモ地域のフィードを取り込んで検証（`SCOPE=all` で県全域） |
| `make test-integration` | OTP に問い合わせる統合テスト（先に `make otp-build-sample` と `make otp-up`） |
| `make otp-build-sample` / `make otp-build REGION=kochi` | OTP のグラフを作る（初回は jar 約191MB を取得。docker なら不要） |
| `make otp-up` / `make otp-down` | OTP を起動・停止 |
| `make routing-scenarios` | 動いている OTP から偽物の経路シナリオと応答の見本を作り直す |
| `make expected` | 「車なしの1週間」の期待値（見本の住所3軒）を作り直す。計算を変えたら差分を確かめてから |
| `make demo-results` | デモ用の結果（見本の住所3軒の API の応答。`data/fixtures/demo`）を作り直す |
| `make pipeline REGION=sample` | データの取り込み・前処理・一括計算（下の1〜11）を順に実行。未設定の項目はスキップして一覧を出す |
| `uv run rehearsal-pipeline status` | pipeline：設定の状態とデータの件数を表示 |
| `make infra-synth`（`ENV=prod`） | AWS の CloudFormation テンプレートを作る（`infra/cdk.out`）。デプロイはしない |
| `make infra-test` | CDK のテスト（WAF・S3 の非公開・タスク数のスケジュール・ログの保存期間など） |
| `make docker-build` | api・otp・proxy・pipeline の4つのイメージを手元で作る（Docker が必要） |
| `make data-report REGION=kochi` | データの健康診断。pipeline の成果物を読んで `docs/data-report-<地域>.md` に表で書き、「次に人がやること」を出す |
| `make support-scope` | 返納支援の「使える地域」と「対象の事業者」の候補を一覧にする（書き換えない） |
| `make review-support` | 要確認の返納支援のうち、デモ地域の結果に影響するものだけを、確かめることと原本の URL つきで一覧にする |
| `make verify REGION=kochi` | 計算の検算。別のプログラムが、時刻表・運賃表などの元のデータから結果を確かめ、根拠を `docs/verification-<地域>.md` に書く。`uv run python scripts/verify_results.py --region kochi --api <URL>/api --more 18` で、見本に無い家も市町村ごとに 18 か所まで足せる |
| `make sanity REGION=sample` | 結果の妥当性チェック。代表地点（地域設定の `sanity_points`）で計算し、おかしな結果を警告する |
| `make e2e-full` | 結合テスト（docker なし）：本物の OTP（架空町）・API・画面をつなぎ、住所入力→用事→結果→内訳→印刷を Playwright で通し、結果画面を axe で検査（先に `make otp-up`） |
| `make e2e-compose` | 本番と同じ構成（`compose.prod.yml`）を架空町で起動し、同じ結合テスト・負荷試験・自動の復帰・回数制限・ログを確かめる（Docker が必要。先に `make otp-build-sample`。止めるのは `make e2e-compose-down`） |
| `make precompute-demos REGION=kochi` | 見本の住所の結果を、画面で選べる条件の数だけ前もって計算する（先に `make otp-up`。`make release-data` が入れる） |
| `make release-data REGION=kochi` | 本番に送るデータの版を1つのアーカイブにまとめる（`var/releases-out/`。一覧とチェックサム付き） |
| `make install-data ARCHIVE=…` / `make rollback-data` | データの版を展開して切り替える / 1つ前の版に戻す（`RESTART=` を付けるとコンテナは作り直さない） |
| `make perf` | API の負荷試験（同時 5 件）。結果を `docs/perf.md` に記録（先に API を起動。場所は `API_URL`） |
| `make ci` | GitHub Actions の push ごとのチェック（lint・型・テスト・契約・画面のビルド・cdk synth・健康診断）を手元で同じ順に |

## データの取り込み・前処理・一括計算（pipeline）

`uv run rehearsal-pipeline <コマンド> --region sample`（または `kochi`）。結果は置き場
（`var/storage/<地域>/`）の `raw` → `clean` → `build` に書く。
各コマンドは「何を読み、何を書いたか、件数、警告、スキップした項目」を `build/reports/<コマンド名>.json` に書く。
何度動かしても同じ結果になる（取得済みのものは取り直さない。`--refresh` で取り直す）。
`--scope demo`（既定）はデモ地域（地域設定の `demo_municipalities` の四角に `demo_margin_km` の余白）と
`scope: demo` のフィードだけを扱う。`--scope all` で地域全体（設定は変えずに広げられる）。
`uv run rehearsal-pipeline list-feeds --region kochi` は GTFS データリポジトリから県のフィード一覧を取り、
デモ地域のバス停の数と、地域設定に入っているかを表で出す。

| # | コマンド | 内容 |
|---|---|---|
| 1 | `fetch-gtfs` | 地域設定の `gtfs_feeds` を取得。URL が空・ライセンスが空・公開されていない（`source: none`）・ODPT の鍵が要るのに `ODPT_API_KEY` が空のフィードはスキップ。手作業の時刻表（`source: manual`）は `path` のフォルダから作る。sample は `data/fixtures/gtfs` を使う |
| 2 | `validate-gtfs` | gtfs-validator（Java 17 以上。無ければ簡単な検証）で検証。エラーのあるフィードを使うかはフィードごとの `on_validation_errors`（決めていなければ `config/pipeline.yaml`）。運賃の無いフィードには `data/manual/fares/<id>.csv` の補助テーブルを足す |
| 3 | `fetch-osm` | `osm_extract_url` から取得し、地域の範囲に切り出す |
| 4 | `build-dem` | 地理院の標高タイルを取り（キャッシュ・1秒間隔）、GeoTIFF につなぐ。枚数が多いときは `--max-tiles` |
| 5 | `fetch-municipalities` | 国土数値情報の行政区域（N03）を地域設定の `municipality_boundaries` から取り、市町村ごとにまとめて簡略化した GeoJSON を書く。`data/raw/<地域>/municipalities.geojson`（か `.zip`）を置けばそちらを使う |
| 6 | `fetch-mesh-population` | `mesh_municipalities` の市町村の 250m メッシュと、将来推計の75歳以上人口（不動産情報ライブラリ API）。`REINFOLIB_API_KEY` が空ならメッシュの形だけ作り、人口は「不明」 |
| 7 | `extract-places` | OSM（スーパー・薬局・役場）と不動産情報ライブラリ API（医療機関）に `data/manual/places_override.csv` を重ねて行き先マスター（`clean/places/places.csv`）を作る。API はこの結果だけを読む |
| 8 | `load-support-rules` | `data/manual/support_rules.csv` を検証し（入力ミスは行番号つきで全部出す）、支援ルールの置き場に入れる |
| 9 | `build-otp-graph` | 上の成果物を `infra/otp/graphs/<地域>` に集めて OTP のグラフを作る。できた `graph.obj` と `router-config.json` は置き場の `build/otp/` にも置く |
| 10 | `compute-mesh` | メッシュごとに標準の用事セットで計算し、市町村ごとの GeoJSON（計算結果だけ）を書く。`--workers` で並列数、止まっても続きから（`--restart` で最初から） |
| 11 | `build-demo` | デモ用の住所（`demo_homes`）の結果を事前計算 |
| — | `all` | 1〜11 を順に実行。失敗したら止まり、どこで止まったかと、スキップした項目の一覧を出す |

不動産情報ライブラリ API は呼びすぎると断られる（HTTP 429）ので、間を空けて待ちながら取る。取ったタイルは
`raw/reinfolib/` に残し、途中で止まっても続きから取る（取り直すときはこのフォルダを消す）。

計算したメッシュを画面の市町村向け地図で見るには、`.env` に
`VITE_MESH_GEOJSON_URL=/pipeline/sample/build/mesh/all.geojson` を入れて `make dev`（開発サーバーが `var/storage` を `/pipeline/` で出す）。

## 本物のデータに切り替える手順

`.env` が空のままなら、偽物の経路計算と架空町（SAMPLE）で最後まで動く。本物に切り替えるときは、
次の順に進め、そのつど `make data-report REGION=kochi` で何が足りないかを確かめる
（`docs/data-report-kochi.md` の「次に人がやること」が空になれば揃っている。
`docs/data-report-*.md` は、人がこのコマンドを実行したときだけ書き換わる。`make ci` と GitHub Actions は
`var/ci/` に書いて、必須の節がそろっているかだけを見る）。

行き先・行政区域・メッシュ・時刻表は、pipeline が `var/storage/<地域>/clean/` に書いたものを API が読む
（ファイルの形は `services/api/src/rehearsal/data_files.py` の1か所で決めている）。
本物に切り替えたときに使う部品と、データの有無は `GET /health` の `real_parts` と、健康診断の
「本物のデータで使う部品」で見られる。コードが骨組みのままの部品があれば「未実装のコード」に出る（今は無い）。

1. **時刻表（GTFS）**：`config/regions/kochi.yaml` の `gtfs_feeds` に、GTFS データリポジトリの高知県の
   52 フィードが URL・ライセンス・出典の表示文・有効期間つきで入っている（デモ地域を走る 13 が `scope: demo`）。
   `make validate-gtfs REGION=kochi` で取り込んで検証する。JR四国・土佐くろしお鉄道は公開された GTFS が無いので、手作業のデータ（[data/manual/README.md](data/manual/README.md)。GitHub には入っていない）を使う
   （docs/open-questions.md #55）。運賃ファイルが無いフィードは `data/manual/fares/` の補助テーブルで補い、
   補えない区間は結果で「運賃不明」と出る（0 円にしない）
2. **道路（OSM）・行き先・人口**：`osm_extract_url` に OSM の抽出（.osm.pbf）の URL を入れる（kochi は
   Geofabrik の四国を設定済み。空だと、スーパー・薬局・役場が 0 件で、OTP のグラフも作れない）。医療機関とメッシュの人口は
   `.env` の `REINFOLIB_API_KEY`。行政区域は URL が設定に入っているので、何もしなくてよい。スーパー・薬局が 0 件の市町村は `data/manual/places_override.csv` に手で足す
3. **返納支援**：`data/manual/support_rules.csv` に市町村・県の支援を、出典の URL と時点つきで入れる
   （列は `data/manual/README.md`）。事業者の指定は GTFS の `agency_id` に合わせる（合わないものはレポートに一覧が出る）
4. **取り込みと前処理**：`make pipeline REGION=kochi`。設定が無い項目はスキップして一覧を出す（落ちない）
5. **経路計算（OTP）**：`make otp-build REGION=kochi` → `make otp-up REGION=kochi`。`.env` に
   `ROUTING_ENGINE=otp` と `OTP_URL=http://localhost:8080` を入れ、`make data-report REGION=kochi` で
   徒歩区間に標高が入るか・運賃が結果に出るかを確かめる（代表地点から実際に問い合わせる）
6. **代表地点と妥当性チェック**：`config/regions/kochi.yaml` の `sanity_points` に代表地点（駅前・坂の上・山間など）を
   入れ、`make sanity REGION=kochi`。歩く時間・運賃・タクシーの道のり・行き帰りの順におかしな結果があれば警告が出る
   （しきい値は `config/pipeline.yaml` の `sanity`）
7. **本物のデータで動かす**：`.env` を `DATA_MODE=real`・`REGION=kochi`・`GEOCODER=gsi` にして `make dev`
   （架空のサンプルは読まなくなる。`GEOCODER` が空だと住所検索の候補は 0 件）。4 を動かす前は、
   `/places` と `/rehearsal` は 503「必要なデータがまだ取り込まれていません」を返す。
   市町村の地図は `VITE_MESH_GEOJSON_URL=/pipeline/kochi/build/mesh/all.geojson`。
   docker compose では `./var/storage` を API のコンテナに読み取り専用で渡している
8. **結合テストと応答時間**：`make e2e-full` と `make perf` で、画面から結果まで通ることと応答時間を確かめる

ネットなしの確かめ：本物と同じ形式の小さなデータ（`data/fixtures/real_format`。中身は架空町）を使い、
`DATA_MODE=real` で取り込みから `/places`・`/rehearsal` まで動くことを
`pipeline/tests/test_real_format.py` が確かめる（`make test` と `make ci` に入っている）。

鍵の値はレポートにもログにも出さない（「設定済みかどうか」だけ）。レポートに住所や緯度経度は書かない。

## 自動チェック（GitHub Actions）

| ワークフロー | いつ | 内容 |
|---|---|---|
| `.github/workflows/ci.yml` | push ごと | lint・型チェック・単体テスト・API の契約テスト・画面のビルド・cdk synth（dev / prod）・データの健康診断（`var/ci/` に書き、必須の節だけ確かめる）・最後に作業ツリーが変わっていないこと（`make ci-clean`）。手元では `make ci` |
| `.github/workflows/integration.yml` | 手動 | 本番と同じ構成（`compose.prod.yml`）を架空町で起動して `make e2e-compose`、OTP の統合テスト、サーバーの準備スクリプト（`scripts/server-setup.sh`）を2回流す確認 |
| `.github/workflows/gitleaks.yml` | push ごと | 鍵や秘密の情報がコミットされていないかの検査（設定は `.gitleaks.toml`） |
| `.github/workflows/deploy.yml` | （無効） | デプロイの自動化はまだ作らない。ファイルだけで、ジョブは `if: false`（手順は docs/deploy.md） |

## 公開（1台のサーバー）

`compose.prod.yml` で proxy（Caddy。画面と HTTPS）・api・otp と、固まったコンテナを再起動する見張り役（healer）を動かす。
外に出るのは proxy の 80・443 だけ。地図は地理院地図だけを使う（Google 地図の鍵は渡さない）。
手順は [docs/deploy.md](docs/deploy.md)、入口の設定は `deploy/proxy/`、データの版の切り替えは `scripts/data_release.py`。

## AWS（infra）

> **今は使っていない。公開は docker compose で行う**（第1候補は AWS Lightsail の1台。
> [docs/open-questions.md](docs/open-questions.md) の #8）。下の AWS CDK（Fargate・ALB など）はデプロイしない。
> `make ci` の `cdk synth` とテストは、壊れていないことを確かめるためだけに残している。

AWS CDK（TypeScript）で、次の6つのスタックに分けています。設定は `infra/config/dev.json`・`prod.json`
（アカウント・ドメイン・予算のメールなどは空欄のままでも `make infra-synth` が通る）。
デプロイの手順は [docs/deploy-aws-cdk.md](docs/deploy-aws-cdk.md)。

| スタック | 中身 |
|---|---|
| Network | VPC（パブリックとプライベート、2つの AZ）。NAT は1つ（`natGateways: 0` で無しにできる） |
| Data | S3（pipeline の置き場・画面）、ECR（api・otp・pipeline）、Secrets Manager（ODPT・不動産情報ライブラリの鍵。空で作る） |
| Api | 内部の ALB → ECS Fargate（1タスクに api と otp）。WAF（IP ごとの回数制限）。ログの保存期間は短く |
| Web | CloudFront：画面（S3）、`/api/*` は ALB、`/data/mesh/*` は pipeline のメッシュ。S3 は公開しない |
| Batch | Step Functions（pipeline を Fargate で順に実行）、EventBridge Scheduler（毎週の更新、審査期間の始まり・終わりのタスク数） |
| Budget | 月の予算と通知（`budgetMonthlyUsd` と `budgetEmail` が両方あるときだけ） |

### 画面のビルドに渡す値

画面は `npm run build -w apps/web` で `apps/web/dist` に作り、Web スタックのバケットに置きます。
`VITE_` で始まる値はビルドのときに画面の中に書き込まれます（**ブラウザに渡る値なので、秘密の値は入れない**）。

```sh
# CloudFront 経由（同じドメイン）なら API の URL はサイトの URL。メッシュは /data/mesh/ から読む
VITE_API_BASE_URL=https://xxxx.cloudfront.net \
VITE_MESH_GEOJSON_URL=/data/mesh/all.geojson \
VITE_GOOGLE_MAPS_API_KEY=AIza... \
VITE_GOOGLE_MAP_ID=... \
npm run build -w apps/web
```

PowerShell なら `$env:VITE_API_BASE_URL="https://xxxx.cloudfront.net"` のように入れてから `npm run build -w apps/web`。
`.env` に書いてもビルドに使われます。

**Google Maps の鍵は Secrets Manager に入れません。** 画面（ブラウザ）が読み込むときに鍵がそのまま見えるため、
隠すことはできないからです。代わりに Google Cloud のコンソールで鍵に制限をかけて守ります。

- アプリケーションの制限：「ウェブサイト」にし、画面の URL（`https://xxxx.cloudfront.net/*` や独自ドメイン）だけを許可する
- API の制限：Maps JavaScript API だけにする
- 予算のアラートと、1日あたりの上限（割り当て）を設定する

鍵が無い・読み込みに失敗したときは、地理院地図（MapLibre）で動きます。

ODPT と不動産情報ライブラリの鍵はサーバー側（api・pipeline）だけが使うので、Secrets Manager に入れます（docs/deploy-aws-cdk.md）。

## 構成

```
apps/web             画面（React + TypeScript + Vite）
services/api         計算と API（Python 3.12 + FastAPI、パッケージ名 rehearsal）
  src/rehearsal/domain   データの型（Pydantic）
  src/rehearsal/core     計算の中心（純粋な関数だけ）
  src/rehearsal/ports    読み込み口のインターフェース（経路計算は ports/routing.py）
  src/rehearsal/adapters 読み込み口の実装（偽物と本物）と、設定から選ぶ工場（factory.py）
pipeline             データ取り込み・前処理・一括計算の CLI（rehearsal を共有）
infra                AWS CDK（TypeScript）と OTP の設定（infra/otp）
packages/contracts   API の OpenAPI 定義（API の形の正本）
config/regions       地域設定（kochi.yaml と、架空町の sample.yaml）
data/fixtures        架空のサンプルデータ（SAMPLE）
data/manual          人が手で作るデータ（返納支援の一覧など）
docs                 設計メモ
```

## 設定（環境変数）

[.env.example](.env.example) に全項目と説明があります。主な切り替え：

| 項目 | 偽物（既定） | 本物 |
|---|---|---|
| `DATA_MODE` | `fixture` | `real` |
| `ROUTING_ENGINE` | `fake` | `otp`（`OTP_URL` が必要） |
| `GEOCODER` | `fixture` | `gsi` |
| `SUPPORT_RULES_SOURCE` | `csv` | `csv`（本番も同じ。読むファイルは `DATA_MODE` で変わる） |
| `STORAGE` | `local` | `local`（本番も同じ。サーバーのディスク） |
| `VITE_API_BASE_URL` | 空（デモモード：見本3軒の結果だけで動く） | `/api`（手元の API）や API の URL |
| `VITE_GOOGLE_MAPS_API_KEY` | 空（地理院地図・MapLibre） | Google Maps（読み込み失敗・認証エラーなら地理院地図に戻る） |
| `CONTACT` | 空（何も出ない。応募の前に必ず入れる） | 「使っているデータについて」のページに出すメールアドレスか URL |
| `VITE_MESH_GEOJSON_URL` | 空（架空町の見本メッシュ） | 市町村の地図のメッシュ GeoJSON |

## 画面

- トップ：「もし、免許を返したら？」と、はじめるボタン・見本の家
- 入力（`#/input`）：1画面に1つだけ聞く。家 → 1週間の予定 → 歩ける距離 → 年齢 → 家族が送れる日（その日の用事は、バスがあっても家族の車で計算する）。
  予定は曜日ごとの「＋」で、用事（病院・買い物・市民センター・老人福祉センターなど）・曜日・時刻・行き先を決めて入れる。はじめは空（曜日は「いつでもいい」にもできる）
- 体験：「今日、免許を返しました」から日曜まで1日ずつ進む。バスで行けないときは、タクシーを呼ぶ・家族に頼む・やめるを選ぶ。
  時刻・運賃・歩く距離はすべて計算の結果で、結果に無い出来事は起こさない（`apps/web/src/play`）
- 結果：ひとことの答えと困るところ（根拠のデータ付き）、選んだ1週間のまとめ、「こうすると、バスや列車で行けます」（用事の曜日や時刻を時刻表に合わせる案。乗る便の時刻と効き目を付けて出す）、1週間の数字、
  1週間の時間割と地図、返す前にやること、お金の内訳。印刷は本人用の A4 縦1枚
- スマホのホーム画面に追加できる（`apps/web/public/manifest.webmanifest`）
- 市町村の地図：`#/area`
- 説明サイト：`docs/guide/index.html` をブラウザで開く（使い方・良いところ・使ったAPIとデータ・技術・仕組み。手元だけで見るもので、アプリの公開には入らない）。写真は `apps/web/scripts/guide-shots.mjs` で撮り直す。数字と文は手書きなので、計算し直したら合わせる
- 結果の画面は入力を URL の `#` 以降に入れる（サーバーには保存しない）
- 地図は `apps/web/src/map` の MapProvider で差し替える（MapLibre／Google）
- 通しテスト：`make e2e`（Playwright、Edge を使う）。結果画面のスクリーンショットを `docs/screenshots/result.png` に保存

地域を足すときは `config/regions/<地域>.yaml` を作り、`REGION=<地域>` にします。
