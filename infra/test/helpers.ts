import { readFileSync } from "node:fs";

import { App } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";

import { buildStacks, type RehearsalStacks } from "../lib/app.js";
import { loadConfig, type InfraConfig } from "../lib/config.js";

/** cdk.json と同じ context（機能フラグ）で App を作る */
export function newApp(): App {
  const cdk = JSON.parse(readFileSync(new URL("../cdk.json", import.meta.url), "utf-8")) as {
    context: Record<string, unknown>;
  };
  return new App({ context: cdk.context });
}

/** 審査期間の外（いまの日付には頼らない） */
export const BEFORE_REVIEW = new Date("2026-12-20T12:00:00+09:00");

export interface Synth {
  config: InfraConfig;
  stacks: RehearsalStacks;
  t: {
    network: Template;
    data: Template;
    api: Template;
    web: Template;
    batch: Template;
  };
}

export function synth(
  environment: "dev" | "prod",
  change: (c: InfraConfig) => void = () => {},
  now: Date = BEFORE_REVIEW,
): Synth {
  const config = loadConfig(environment);
  change(config);
  const stacks = buildStacks(newApp(), config, now);
  return {
    config,
    stacks,
    t: {
      network: Template.fromStack(stacks.network),
      data: Template.fromStack(stacks.data),
      api: Template.fromStack(stacks.api),
      web: Template.fromStack(stacks.web),
      batch: Template.fromStack(stacks.batch),
    },
  };
}

type Resources = Record<string, { Type: string; Properties?: Record<string, unknown> }>;

/** 種類ごとのリソース（論理 ID → 中身） */
export function resourcesOf(template: Template, type: string): Resources {
  return template.findResources(type) as Resources;
}

export function propsOf(template: Template, type: string): Record<string, unknown>[] {
  return Object.values(resourcesOf(template, type)).map((r) => r.Properties ?? {});
}
