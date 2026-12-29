import { Tags, type App, type Environment } from "aws-cdk-lib";

import { ApiStack } from "./api-stack.js";
import { BatchStack } from "./batch-stack.js";
import { BudgetStack } from "./budget-stack.js";
import { desiredCountAt, hasBudget, type InfraConfig } from "./config.js";
import { DataStack } from "./data-stack.js";
import { NetworkStack } from "./network-stack.js";
import { WebStack } from "./web-stack.js";

export interface RehearsalStacks {
  network: NetworkStack;
  data: DataStack;
  api: ApiStack;
  web: WebStack;
  batch: BatchStack;
  budget: BudgetStack | undefined;
}

/**
 * スタックをすべて作る。
 * now はデプロイしたときのタスク数を決めるためだけに使う（テストでは日付を渡す）。
 */
export function buildStacks(app: App, config: InfraConfig, now: Date): RehearsalStacks {
  const env: Environment | undefined = config.account
    ? { account: config.account, region: config.region }
    : undefined;
  const prefix = `Rehearsal-${config.environment}`;
  const common = { env, config };

  const network = new NetworkStack(app, `${prefix}-Network`, common);
  const data = new DataStack(app, `${prefix}-Data`, common);
  const api = new ApiStack(app, `${prefix}-Api`, {
    ...common,
    network,
    data,
    desiredCount: desiredCountAt(config, now),
  });
  const web = new WebStack(app, `${prefix}-Web`, { ...common, data, api });
  const batch = new BatchStack(app, `${prefix}-Batch`, { ...common, network, data, api });
  const budget = hasBudget(config) ? new BudgetStack(app, `${prefix}-Budget`, common) : undefined;

  Tags.of(app).add("project", "menkyo-henno-rehearsal");
  Tags.of(app).add("environment", config.environment);
  return { network, data, api, web, batch, budget };
}
