# 免許返納リハーサル — よく使うコマンド
# 必要なもの: uv, Node.js 22.12 以上, npm（docker は docker-compose で動かすときだけ）
# Windows でも動くよう、各行は uv / npm / node だけを呼ぶ。

# Windows で Python のログ（日本語）が文字化けしないよう、出力を UTF-8 にする
export PYTHONUTF8 := 1
export PYTHONIOENCODING := utf-8

.PHONY: setup dev test test-integration lint typecheck format generate check up down fixtures \
	gtfs-zip validate-gtfs otp-build otp-build-sample otp-up otp-down routing-scenarios expected \
	gen-types demo-results e2e pipeline infra-synth infra-test docker-build \
	precompute-demos data-report sanity support-scope review-support perf e2e-full e2e-compose e2e-compose-down \
	release-data install-data rollback-data e2e-prod compare-prod verify ci web-build contract-test \
	data-report-check ci-clean

## 初回の準備：.env を作り、Python と Node の依存を入れ、API の型を生成する
setup:
	node -e "const fs=require('fs');if(!fs.existsSync('.env')){fs.copyFileSync('.env.example','.env');console.log('.env を .env.example から作りました')}"
	uv sync
	npm install
	npm run generate

## 手元で api（:8000）と web（:5173）を同時に起動する
dev:
	npm run dev

## すべてのテスト
test:
	uv run pytest --cov=rehearsal.core --cov-report=term-missing:skip-covered --cov-fail-under=90
	npm run test

## データの取り込み・前処理・一括計算（1〜9 を順に）。REGION=sample（既定）/ kochi
## 結果は var/storage/<地域>/（raw・clean・build）。未設定の項目は飛ばして一覧を出す
pipeline:
	uv run rehearsal-pipeline all --region $(if $(REGION),$(REGION),sample)

## データの健康診断：pipeline の成果物を読んで docs/data-report-<地域>.md に表で書く。REGION=sample（既定）/ kochi
## OTP も確かめるときは ROUTING_ENGINE=otp と OTP_URL を入れて動かす
data-report:
	uv run rehearsal-pipeline data-report --region $(if $(REGION),$(REGION),sample)

## 結果の妥当性チェック：地域設定の代表地点（sanity_points）で計算し、おかしな結果を警告する
sanity:
	uv run rehearsal-pipeline sanity --region $(if $(REGION),$(REGION),sample)

## 返納支援の使える地域・対象の事業者の候補（見せるだけ）
support-scope:
	uv run rehearsal-pipeline support-scope --region $(if $(REGION),$(REGION),kochi)

## 要確認の返納支援のうち、デモ地域の結果に影響するものだけの一覧
review-support:
	uv run rehearsal-pipeline review-support --region $(if $(REGION),$(REGION),kochi)

## API の負荷試験：同時 5 件を投げて docs/perf.md に記録する。先に API を起動しておく（API_URL、既定 :8000）
API_URL ?= http://127.0.0.1:8000
perf:
	uv run rehearsal-pipeline perf --region $(if $(REGION),$(REGION),sample) --base-url $(API_URL)

## 結合テスト（docker なし）：本物の OTP（架空町）・API・画面をつないで Playwright と axe を通す
## 先に make otp-build-sample と make otp-up（OTP_URL、既定 http://localhost:8080）
e2e-full:
	npm run e2e:full -w apps/web

## 本番と同じ構成（compose.prod.yml）を架空町で起動し、通しテスト・負荷試験・復帰・回数制限を確かめる
## 先に make otp-build-sample。止めるのは make e2e-compose-down。結果は var/compose-check.md
COMPOSE_E2E = docker compose --env-file deploy/e2e.env -p rehearsal-e2e -f compose.prod.yml
E2E_URL = http://127.0.0.1:8088
# 見本の住所の結果は、本物の OTP（架空町）で計算しておく
e2e-compose:
	$(MAKE) otp-up REGION=sample
	$(MAKE) precompute-demos REGION=sample; s=$$?; $(MAKE) otp-down; exit $$s
	uv run python scripts/compose_check.py prepare
	$(COMPOSE_E2E) up -d --build --wait --wait-timeout 600
	E2E_EXPECT_CONTACT=1 E2E_BASE_URL=$(E2E_URL) npm run e2e:full -w apps/web
	$(MAKE) perf API_URL=$(E2E_URL)/api
	uv run python scripts/compose_check.py check --base-url $(E2E_URL)

e2e-compose-down:
	$(COMPOSE_E2E) down

## 公開したサイトの確認（本物のデータ）。スクリーンショットは var/prod-check/
##   make e2e-prod BASE_URL=https://… PLACE="画面で押す場所の名前" MUNICIPALITY="市町村名"
e2e-prod:
	E2E_BASE_URL=$(BASE_URL) E2E_PLACE="$(PLACE)" E2E_MUNICIPALITY="$(MUNICIPALITY)" npm run e2e:prod -w apps/web

## デモ住所の結果が、手元（LOCAL_API）と本番（BASE_URL）で同じか比べる
LOCAL_API ?= http://127.0.0.1:8000
compare-prod:
	uv run python scripts/compare_results.py --region $(REGION) --local $(LOCAL_API) --prod $(BASE_URL)/api

## 計算の結果を、時刻表・運賃表などの元のデータから別のプログラムで検算する（API は起動しておく）
## 歩く道も確かめるときは ROADS に OpenTripPlanner の URL を入れる（例 http://localhost:8080）
ROADS ?=
verify:
	uv run python scripts/verify_results.py --region $(REGION) --api $(LOCAL_API) $(if $(ROADS),--roads $(ROADS))

## --- 本番のデータの版（手順は docs/deploy.md） ---
## サーバーには uv を入れないので、無ければ python3 で動かす
PY = $(if $(shell command -v uv 2>/dev/null),uv run python,python3)

## 見本の住所の結果を、画面で選べる条件の数だけ前もって計算する（make release-data が入れる）
## 先に make otp-up（OTP_URL、既定 http://localhost:8080）。計算かデータを変えたら作り直す
precompute-demos:
	uv run rehearsal-pipeline precompute-demos --region $(if $(REGION),$(REGION),sample)

## 手元の成果物を1つのアーカイブにまとめる（var/releases-out/）。REGION=sample（既定）/ kochi
## 先に make pipeline・make otp-build・make precompute-demos
release-data:
	uv run python scripts/data_release.py pack --region $(if $(REGION),$(REGION),sample)

## アーカイブを releases/<日付>/ に展開して切り替える（ARCHIVE=…tar.gz）。RESTART= で、コンテナは作り直さない
RESTART ?= --restart
install-data:
	$(PY) scripts/data_release.py install $(ARCHIVE) $(RESTART)

## 1つ前のデータの版に戻す
rollback-data:
	$(PY) scripts/data_release.py rollback $(RESTART)

## 画面の本番用ビルド
web-build:
	npm run build -w apps/web

## API の契約テスト（実装と packages/contracts/openapi.yaml のずれ）
contract-test:
	uv run pytest services/api/tests/test_contract.py -q

## GitHub Actions（.github/workflows/ci.yml）の push ごとのチェックを手元で同じ順に通す
ci: lint typecheck test contract-test web-build
	$(MAKE) infra-synth ENV=dev
	$(MAKE) infra-synth ENV=prod
	$(MAKE) data-report-check REGION=sample
	$(MAKE) data-report-check REGION=kochi

## CI 用の健康診断：var/ci/ に書き、必須の節がそろっているかだけを見る（docs/ は書き換えない）
CI_REPORT_DIR ?= var/ci
data-report-check:
	uv run rehearsal-pipeline data-report --region $(if $(REGION),$(REGION),sample) --out-dir $(CI_REPORT_DIR) --check

## CI の最後：作業ツリーに変更が無いこと（CI がファイルを書き換えたらここで失敗する）
ci-clean:
	git status --porcelain
	@test -z "$$(git status --porcelain)"
	@echo "作業ツリーに変更なし"

## 画面の通しテスト（Playwright。デモモードで、この PC の Microsoft Edge を使う。PW_CHANNEL=chrome で Chrome）
## 結果画面のスクリーンショットを docs/screenshots/result.png に保存する
e2e:
	npm run e2e -w apps/web

## OTP を使う統合テスト（pytest のマーク integration）。先に make otp-build-sample と make otp-up
## OTP の場所は OTP_URL（空なら http://localhost:8080）
test-integration:
	uv run pytest -m integration

## リント（整形のずれも含む）と、生成した型が契約と一致しているかの確認
lint:
	uv run ruff check .
	uv run ruff format --check .
	npm run lint

## 型チェック
typecheck:
	uv run mypy
	npm run typecheck

## 整形を直す
format:
	uv run ruff format .
	uv run ruff check --fix .

## packages/contracts の OpenAPI から画面側の型を作り直す
generate:
	npm run generate

## openapi.yaml（正本）から画面側の TypeScript の型（apps/web/src/api/schema.gen.ts）を作り直す（generate と同じ）
gen-types: generate

## 架空町（SAMPLE）のサンプルデータを作り直す（設計図は pipeline/src/rehearsal_pipeline/fixtures/spec.py）
fixtures:
	uv run rehearsal-pipeline build-fixtures

## サンプルの GTFS を zip にする（data/work/gtfs_sample.zip）
gtfs-zip:
	uv run rehearsal-pipeline gtfs-zip data/fixtures/gtfs data/work/gtfs_sample.zip

## GTFS を MobilityData の gtfs-validator で検証する。Java 17 以上が必要（初回は .cache/gtfs-validator/ に約42MB）
## REGION が空か sample：架空のサンプルを検証する（エラーがあれば失敗）
## REGION=kochi など：その地域のフィードを取り込んで検証する（扱いを決めていない検証エラーがあれば失敗）。
##   SCOPE=demo（既定。デモ地域を走るフィード）/ all（地域全体）
SCOPE ?= demo
validate-gtfs:
	@if [ -z "$(REGION)" ] || [ "$(REGION)" = "sample" ]; then \
		$(MAKE) --no-print-directory gtfs-zip && \
		uv run rehearsal-pipeline validate-gtfs-file data/work/gtfs_sample.zip --out data/work/gtfs-validation; \
	else \
		uv run rehearsal-pipeline fetch-gtfs --region $(REGION) --scope $(SCOPE) && \
		uv run rehearsal-pipeline validate-gtfs --region $(REGION) --scope $(SCOPE) --strict; \
	fi

## --- OpenTripPlanner（版は services/api/src/rehearsal/adapters/routing/otp.py の OTP_VERSION） ---
## 動かし方 OTP_RUNNER：auto（docker があれば docker、無ければ Java 25 以上で jar を動かす）/ docker / java
OTP_RUNNER ?= auto
REGION ?=

## 地域のグラフを作る（infra/otp/graphs/<地域>/ に置いたデータから。例 make otp-build REGION=kochi）
otp-build:
	uv run rehearsal-pipeline otp build --runner $(OTP_RUNNER) $(if $(REGION),--region $(REGION),)

## 架空町のグラフを作る（data/fixtures の GTFS・OSM・標高を infra/otp/graphs/sample/ に置いて作る）
otp-build-sample:
	uv run rehearsal-pipeline otp build --runner $(OTP_RUNNER) --region sample

## OTP を裏で起動し、問い合わせに答えるまで待つ（http://localhost:8080。REGION 空なら sample）
otp-up:
	uv run rehearsal-pipeline otp up --runner $(OTP_RUNNER) --region $(if $(REGION),$(REGION),sample)

## otp-up で起動した OTP を止める
otp-down:
	uv run rehearsal-pipeline otp down --runner $(OTP_RUNNER)

## 動いている OTP（架空町）から、偽物の経路シナリオ data/fixtures/routing/*.json を作り直す
routing-scenarios:
	uv run rehearsal-pipeline routing-scenarios

## 「車なしの1週間」の期待値（data/fixtures/expected）を作り直す。計算を変えたら差分を確かめてから
expected:
	uv run rehearsal-pipeline expected

## デモ用の結果（3つのサンプル住所の API の応答）を data/fixtures/demo に作り直す
demo-results:
	uv run rehearsal-pipeline demo-results

## コミット前にまとめて確認
check: lint typecheck test

## --- AWS（infra。cdk deploy はしない。手順は docs/deploy.md） ---
## CloudFormation のテンプレートを作る（infra/cdk.out）。ENV=dev（既定）/ prod。設定は infra/config/<ENV>.json
ENV ?= dev
infra-synth:
	npm run synth -w infra -- --quiet --no-notices -c env=$(ENV)

## CDK のテスト（assertions）
infra-test:
	npm run test -w infra

## 4つのイメージ（api・otp・proxy・pipeline）を手元で作る。TAG で名前の後ろを変える（既定 local）
TAG ?= local
docker-build:
	docker build -f services/api/Dockerfile -t rehearsal/api:$(TAG) .
	docker build -f infra/otp/Dockerfile -t rehearsal/otp:$(TAG) .
	docker build -f deploy/proxy/Dockerfile -t rehearsal/proxy:$(TAG) .
	docker build -f pipeline/Dockerfile -t rehearsal/pipeline:$(TAG) .

## docker-compose で api と web を起動 / 停止
up:
	docker compose up --build

down:
	docker compose down
