# syntax=docker/dockerfile:1
# OpenTripPlanner（ECS で api と同じタスクに入れる。ビルドの起点はリポジトリのルート）
#   docker build -f infra/otp/Dockerfile -t rehearsal/otp .
# 版は services/api/src/rehearsal/adapters/routing/otp.py の OTP_VERSION とそろえる（テストが検査）。
# グラフ（graph.obj）はイメージに入れない。ECS では graph-fetch コンテナが S3 から
# /var/opentripplanner に置く（infra/lib/api-stack.ts）。手元では -v でグラフのフォルダを渡す：
#   docker run -p 8080:8080 -v ./infra/otp/graphs/sample:/var/opentripplanner rehearsal/otp

# 公式イメージにはシェルも wget も無いので、ヘルスチェック用に静的リンクの busybox を足す
FROM busybox:1.37.0-musl AS busybox

FROM opentripplanner/opentripplanner:2.10.0
COPY --from=busybox /bin/busybox /usr/local/bin/busybox
COPY infra/otp/build-config.json infra/otp/router-config.json /var/opentripplanner/
CMD ["--load", "--serve"]
