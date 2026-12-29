import * as ecs from "aws-cdk-lib/aws-ecs";

import type { InfraConfig } from "./config.js";
import { SECRET_ENV_NAMES, SECRET_FIELD, type DataStack } from "./data-stack.js";

/**
 * api と pipeline のコンテナに渡す環境変数（.env.example と同じ名前）。
 * 鍵は環境変数の値ではなく Secrets Manager から入れる（appSecrets）。
 */
export function appEnvironment(config: InfraConfig): Record<string, string> {
  return {
    DATA_MODE: config.app.dataMode,
    REGION: config.app.region,
    STORAGE: config.app.storage,
    SUPPORT_RULES_SOURCE: config.app.supportRulesSource,
    GEOCODER: config.app.geocoder,
    AWS_REGION: config.region,
    // ログを日本語のまま出す
    PYTHONUTF8: "1",
    PYTHONIOENCODING: "utf-8",
  };
}

/** 鍵（ODPT・不動産情報ライブラリ）を Secrets Manager の "value" 欄から入れる */
export function appSecrets(data: DataStack): Record<string, ecs.Secret> {
  const secrets: Record<string, ecs.Secret> = {};
  for (const name of SECRET_ENV_NAMES) {
    secrets[name] = ecs.Secret.fromSecretsManager(data.secrets[name], SECRET_FIELD);
  }
  return secrets;
}
