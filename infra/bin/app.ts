import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { App } from "aws-cdk-lib";

import { buildStacks } from "../lib/app.js";
import { loadConfig, unsetItems } from "../lib/config.js";
import { readDeployEnv } from "../lib/env.js";

// 環境は -c env=dev / prod（make infra-synth ENV=prod）。既定は dev
const app = new App();
const environment = String(app.node.tryGetContext("env") ?? "dev");
const config = loadConfig(environment);

// 設定の account が空なら、リポジトリのルートの .env の AWS_ACCOUNT_ID を使う（無くてもよい）
const envFile = fileURLToPath(new URL("../../.env", import.meta.url));
if (existsSync(envFile)) process.loadEnvFile(envFile);
const deployEnv = readDeployEnv(process.env);
if (!config.account && deployEnv.account) config.account = deployEnv.account;

for (const item of unsetItems(config)) {
  console.warn(`未設定：${item.name}（${item.note}）`);
}

buildStacks(app, config, new Date());
