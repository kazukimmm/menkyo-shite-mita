# AWS CDK でのデプロイ手順（使っていない）

構成は [README の「AWS（infra）」](../README.md#awsinfra)、設定は `infra/config/dev.json`・`prod.json`。
ここでは本番（`prod`）の例を書きます。試すときは `prod` を `dev` に読み替えてください。

> **この手順は今は使いません。** 公開先は1台のサーバー（docker compose。[deploy.md](deploy.md)）です（docs/open-questions.md #8）。
> 置き場は本番も `STORAGE=local`（サーバーのディスク）、返納支援も CSV と決めたので、S3 と DynamoDB の
> 読み込み口は作りません（#40）。**このため、下の AWS（Fargate）構成のままでは、pipeline の成果物が
> API に届かず、本物のデータでは動きません。** 使うことにするなら、共有のディスク（EFS など）か S3 の読み込み口が要ります。

## 0. 準備

- 手元に入れるもの：AWS CLI v2、Docker、Node.js 22.12 以上、uv
- `aws configure`（または `aws sso login`）で、デプロイに使うアカウントにログインしておく
- `infra/config/prod.json` を埋める
  - `account`：12桁のアカウント ID
  - `budgetMonthlyUsd`・`budgetEmail`：予算の通知（空なら作らない）
  - 独自ドメインを使うなら `domainName` と `certificateArn`（**us-east-1** の ACM 証明書）。空なら `xxxx.cloudfront.net`
  - `reviewPeriod`：審査期間（既定は 2027-01-11〜2027-02-20）。この期間だけ API のタスクが動く
- 合成とテストが通ることを確かめる：`make infra-synth ENV=prod` と `make infra-test`

以下のコマンドは、特に断りがなければリポジトリのルートで実行します。`<ACCOUNT>` はアカウント ID です。

## 1. cdk bootstrap（アカウントとリージョンごとに1回）

```sh
cd infra
npx cdk bootstrap aws://<ACCOUNT>/ap-northeast-1 -c env=prod
```

## 2. 置き場と鍵の入れ物を先に作る（Network と Data）

Secrets Manager と ECR は Data スタックが作ります。鍵の入力とイメージの push の前に、この2つだけ先にデプロイします。

```sh
npx cdk deploy Rehearsal-prod-Network Rehearsal-prod-Data -c env=prod
```

## 3. 鍵を Secrets Manager に入れる

入れ物は `{"value": ""}` という中身で作ってあります。`value` 欄に鍵を入れてください。
シェルの履歴に鍵が残らないよう、一時ファイルを使い、終わったら消します。

```sh
# ODPT（公共交通オープンデータセンター）の鍵
printf '{"value":"%s"}' "$(read -rs -p 'ODPT の鍵: ' k; echo "$k")" > /tmp/odpt.json
aws secretsmanager put-secret-value --secret-id rehearsal/prod/odpt-api-key --secret-string file:///tmp/odpt.json
rm /tmp/odpt.json

# 不動産情報ライブラリの鍵
printf '{"value":"%s"}' "$(read -rs -p '不動産情報ライブラリの鍵: ' k; echo "$k")" > /tmp/reinfolib.json
aws secretsmanager put-secret-value --secret-id rehearsal/prod/reinfolib-api-key --secret-string file:///tmp/reinfolib.json
rm /tmp/reinfolib.json
```

鍵が無いあいだは空のままで構いません。その鍵を使う取り込みはスキップされます。
Google Maps の鍵はここには入れません（画面のビルドで渡す。README の「画面のビルドに渡す値」）。

## 4. イメージを作って ECR に push する

```sh
REG=<ACCOUNT>.dkr.ecr.ap-northeast-1.amazonaws.com
aws ecr get-login-password --region ap-northeast-1 | docker login --username AWS --password-stdin $REG

make docker-build TAG=0.1.0
for name in api otp pipeline; do
  docker tag rehearsal/$name:0.1.0 $REG/rehearsal-prod/$name:0.1.0
  docker push $REG/rehearsal-prod/$name:0.1.0
done
```

タグは `infra/config/prod.json` の `imageTag`（既定 `0.1.0`。`latest` は使えない）と合わせます。
作り直したら `imageTag` を `0.1.1` などに上げて、同じタグで push します。

## 5. 残りをデプロイする

```sh
cd infra
npx cdk deploy --all -c env=prod
```

- API のタスク数は、デプロイした日が審査期間なら `desiredCountDuringReview`、それ以外なら `desiredCountOtherwise`（既定 0）になります
- 出力の `SiteUrl` が画面の URL です。`WebBucketName` と `DistributionId` は次の手順で使います

## 6. pipeline を一度動かす

Batch スタックの Step Functions が、pipeline のコマンドを順に Fargate で動かします。普段は毎週月曜 3:00（日本時間）に動きます。

```sh
SM=$(aws stepfunctions list-state-machines --query "stateMachines[?contains(name,'Pipeline')].stateMachineArn" --output text)
aws stepfunctions start-execution --state-machine-arn "$SM"
```

- 止まったときは、状態が「Stopped at 〇〇」で終わります。ログは CloudWatch Logs のバッチのロググループの `pipeline/` にあります
- 各コマンドのレポートは、データのバケットの `<地域>/build/reports/<コマンド名>.json` にあります。
  「スキップした項目」が人があとで埋める欄です
- OTP のグラフは `<地域>/build/otp/graph.obj` に置かれます。API のタスクは起動するたびにここから読みます。
  グラフが無いと API のタスクは起動しません

## 7. 画面を置く

```sh
SITE=https://xxxx.cloudfront.net   # 手順 5 の SiteUrl
VITE_API_BASE_URL=$SITE VITE_MESH_GEOJSON_URL=/data/mesh/all.geojson \
VITE_GOOGLE_MAPS_API_KEY=... VITE_GOOGLE_MAP_ID=... \
npm run build -w apps/web
aws s3 sync apps/web/dist s3://<WebBucketName>/ --delete
aws cloudfront create-invalidation --distribution-id <DistributionId> --paths "/*"
```

Google Maps の鍵には、Google Cloud のコンソールで「ウェブサイトの制限（画面の URL だけ）」と「API の制限
（Maps JavaScript API だけ）」をかけてください（README）。

## 8. 動作確認

審査期間の外は API のタスクが 0 なので、確かめるあいだだけ 1 にします。

```sh
CLUSTER=$(aws ecs list-clusters --query "clusterArns[?contains(@,'Rehearsal-prod-Api')]" --output text)
SERVICE=$(aws ecs list-services --cluster "$CLUSTER" --query "serviceArns[0]" --output text)
aws ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --desired-count 1
```

1. ターゲットが healthy になるまで待つ（OTP のグラフ読み込みの後に合格するので、数分〜15分）。
   `aws elbv2 describe-target-health --target-group-arn <ARN>`
2. `SiteUrl` を開く。見本の家のボタンで結果が出る（画面だけで動く）
3. 住所を入れて計算する（`/api/*` が ALB を通って API に届く）。結果の「前提」に経路計算が OTP と出ていること
4. 市町村向けの地図にメッシュが出る（`/data/mesh/all.geojson`）
5. 同じ IP から短い時間に `wafRateLimitPer5Minutes` 回を超えて呼ぶと 403 になる（WAF）
6. 確かめ終わったら、タスク数を戻す：`aws ecs update-service ... --desired-count 0`

## 9. 審査期間の前に確かめること

- EventBridge Scheduler に、審査期間の始まり（`at(2027-01-11T00:00:00)`）と終わり（`at(2027-02-21T00:00:00)`）の
  スケジュールがあること：`aws scheduler list-schedules`
- 始まる前の日に pipeline を一度動かし、グラフとメッシュが新しいこと
- 予算の通知のメール（`budgetEmail`）が届くこと（AWS Budgets から確認のメールが来る）

## 片付け

- 審査期間の後は、スケジュールでタスク数が 0 に戻ります。ALB・NAT ゲートウェイ・WAF は残るので、
  費用を止めるなら `npx cdk destroy Rehearsal-prod-Web Rehearsal-prod-Batch Rehearsal-prod-Api Rehearsal-prod-Network -c env=prod`
- `prod` の S3・ECR・鍵は、消し忘れ防止のため `cdk destroy` では消えません（RETAIN）。要らなければコンソールで消す
