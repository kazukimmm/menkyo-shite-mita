# CLAUDE.md — 免許返納リハーサル

公共交通オープンデータチャレンジ2026 の応募作品。高齢の家族の住所と、いつもの用事（通院・買い物・役場など）と頻度から、
「車なしの1週間」を公共交通の時刻表で再現する Web アプリ。全体像は [README.md](README.md) と [docs/architecture.md](docs/architecture.md)。

## 構成

| 場所 | 中身 |
|---|---|
| `apps/web` | 画面（React + TypeScript + Vite） |
| `services/api` | 計算と API（Python 3.12 + FastAPI）。パッケージ名 `rehearsal` |
| `services/api/src/rehearsal/core` | 計算の中心。純粋な関数だけ |
| `services/api/src/rehearsal/domain` | データの型（Pydantic）。外部に触れない |
| `services/api/src/rehearsal/ports` | 読み込み口のインターフェース（経路計算は `ports/routing.py`） |
| `services/api/src/rehearsal/adapters` | 読み込み口の実装（偽物と本物）。どれを使うかは `adapters/factory.py` だけで決める |
| `pipeline` | データ取り込み・前処理・一括計算の CLI。`rehearsal` を共有パッケージとして使う |
| `infra` | AWS CDK（TypeScript）。`infra/otp` は OpenTripPlanner の設定とグラフの置き場 |
| `packages/contracts` | API の OpenAPI 定義（API の形の正本） |
| `config/regions` | 地域設定（範囲・時刻表フィード・タクシー運賃・タイムゾーン） |
| `data/fixtures` | 架空のサンプルデータ |
| `data/manual` | 人が手で作るデータ（返納支援の一覧など） |
| `docs` | 設計メモ・未決事項 |

コマンド: `make setup` / `make dev` / `make test` / `make lint` / `make typecheck`（まとめて `make check`）。

## 守るルール

1. **外部とつながる部分は必ずインターフェースを通す。** 経路計算・住所検索・返納支援ルール・データ置き場・地図は、
   インターフェース（Python は `typing.Protocol`、画面は TypeScript の interface）を定め、**偽物と本物の両方**を用意する。
   どちらを使うかは設定（環境変数）で決める。呼び出し側で `if 本物なら` と分岐しない。
2. **計算の中心（`services/api/src/rehearsal/core`）は外部に一切触れない純粋な関数だけにする。**
   ネットワーク・ファイル・時刻の取得（`datetime.now()` など）・乱数・環境変数の読み取りをしない。必要な値はすべて引数で受け取る。
   `services/api/tests/test_core_purity.py` が禁止 import と禁止呼び出しを検査している。
3. **鍵や本物のデータがなくても、偽物とサンプルで最後まで動く状態を常に保つ。** `.env` が空でも `make dev` と `make test` が通ること。
   本物を選んだのに必要な値（URL・鍵）が無いときは、偽物に戻して警告ログを出す（落とさない）。
4. **地域固有の値（高知など）をコードに直接書かない。** 範囲・フィード・運賃・タイムゾーンなどは `config/regions/<地域>.yaml` から読む。
   テストでも地域名をハードコードせず、設定から読んだ値を使う（設定ファイル自体の検査は除く）。
5. **API の形は `packages/contracts/openapi.yaml` が正本。** 変えるときは、まず openapi.yaml を変え、
   `make gen-types`（= `make generate`）で画面側の型（`apps/web/src/api/schema.gen.ts`）を作り直し、それから API の実装を合わせる。
   `services/api/tests/test_contract.py` が実装と契約のずれを、`make lint` が生成物の古さを検出する。
6. **架空のサンプルには必ず「架空」「SAMPLE」と書く。** ファイル名またはデータ中に明記し、`DATA_MODE=real` のときは読み込まない。
7. **住所や緯度経度をログに出さない。** 例外メッセージ・デバッグ出力・アクセスログも同じ。必要なら地域メッシュ番号や件数に丸める。
8. **新しい機能には必ずテストを書く。テストが通らない状態でコミットしない。** コミット前に `make check`。
9. **分からない仕様は勝手に決めない。** [docs/open-questions.md](docs/open-questions.md) に書き、仮の値で進める（コード側にも `# 仮:` とコメント）。

## 書き方のメモ

- 架空のサンプル（`data/fixtures`）は手で直さない。`pipeline/src/rehearsal_pipeline/fixtures/spec.py` を直して `make fixtures`。
  GTFS を変えたら `make validate-gtfs` でエラー0件を確かめる。
  経路シナリオ（`data/fixtures/routing`）と OTP の応答の見本（`data/fixtures/otp_responses`）は、
  `make otp-build-sample` → `make otp-up` → `make routing-scenarios` で作り直す。
  「車なしの1週間」の期待値（`data/fixtures/expected`）は、計算を変えたら差分を確かめてから `make expected`。
  デモ用の結果（`data/fixtures/demo`。API の応答の形）は、計算か応答の形を変えたら `make demo-results`。
- pipeline が書き API が読むファイルの形は `rehearsal/data_files.py` の1か所で決める。読み込み口の実装には `implemented` の印を付け、
  骨組みだけのものは `False`（`/health` の `unimplemented` と健康診断の「未実装のコード」に出る）。
- pipeline（`make pipeline REGION=…`）の外とつながる部分（取得・GTFS 検証・標高タイル・医療機関・OTP）は
  `rehearsal_pipeline/sources.py` の差し替え口を通す。テストは偽物を渡し、ネットワークを使わない。
  未設定の項目は落とさず `report.skip(項目, 理由, 埋め方)` で「スキップした項目」に出す。値は `config/pipeline.yaml`。
- 計算の設定の既定値は `config/rehearsal.yaml`（`RehearsalSettings`）。祝日は `config/holidays.yaml`。
- infra（AWS CDK）の設定は `infra/config/<dev|prod>.json`（空欄でも `make infra-synth` が通ること）。`cdk deploy` は人が
  docs/deploy-aws-cdk.md の手順で行う（今は使わない）。地域名やタイムゾーンもこの設定から読み、スタックのコードに書かない。
- 本番は `compose.prod.yml`（proxy・api・otp の3つ。1台のサーバー。手順は docs/deploy.md）。変えたら `make e2e-compose`。
  データの版は `scripts/data_release.py`（サーバーでは標準ライブラリだけで動かすので、依存を足さない）。
- OTP の版は `rehearsal/adapters/routing/otp.py` の `OTP_VERSION` と docker-compose.yml・`infra/otp/Dockerfile` のタグ、`pipeline/Dockerfile` の jar をそろえる（テストが検査）。

- 設定は `rehearsal.settings.get_settings()`（pydantic-settings）から読む。`os.environ` を直接読まない。
- 画面の設定は `apps/web/src/config.ts` から読む。`import.meta.env` を直接読まない。
- Python は ruff（整形とリント）と mypy strict。TypeScript は strict + eslint。
- 鍵の値は API の応答にもログにも出さない（「設定済みかどうか」だけを出す）。
