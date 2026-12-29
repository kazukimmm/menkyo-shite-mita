import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import {
  CONFIG_DIR,
  ENVIRONMENTS,
  InfraConfigError,
  desiredCountAt,
  hasBudget,
  isInReview,
  loadConfig,
  localTime,
  parseConfig,
  reviewWindow,
  unsetItems,
} from "../lib/config.js";
import { readDeployEnv } from "../lib/env.js";

function raw(environment: string): Record<string, unknown> {
  return JSON.parse(readFileSync(`${CONFIG_DIR}${environment}.json`, "utf-8")) as Record<string, unknown>;
}

describe("infra/config/*.json", () => {
  it.each(ENVIRONMENTS)("%s.json は空欄があっても読める", (env) => {
    const config = loadConfig(env);
    expect(config.environment).toBe(env);
    // 人があとで埋める欄は空のまま置いてある
    expect(config.account).toBe("");
    expect(config.domainName).toBe("");
    expect(config.certificateArn).toBe("");
    expect(config.budgetEmail).toBe("");
    expect(config.region).toBe("ap-northeast-1");
    // 既定の審査期間：提出日から表彰式まで
    expect(config.reviewPeriod).toEqual({ start: "2027-01-11", end: "2027-02-20" });
    expect(config.desiredCountOtherwise).toBe(0);
  });

  it("prod は審査中 2 タスク", () => {
    expect(loadConfig("prod").desiredCountDuringReview).toBe(2);
  });

  it("空欄の項目を一覧にする（予算は作らない）", () => {
    const config = loadConfig("dev");
    const names = unsetItems(config).map((i) => i.name);
    expect(names).toEqual(
      expect.arrayContaining(["account", "domainName / certificateArn", "budgetMonthlyUsd / budgetEmail"]),
    );
    expect(hasBudget(config)).toBe(false);
  });

  it("知らない環境名は断る", () => {
    expect(() => loadConfig("staging")).toThrow(InfraConfigError);
  });
});

describe("parseConfig", () => {
  it("間違いをまとめて返す", () => {
    const bad = {
      ...raw("dev"),
      account: "12345",
      certificateArn: "arn:aws:acm:ap-northeast-1:123456789012:certificate/x",
      reviewPeriod: { start: "2027-02-20", end: "2027-01-11" },
      logRetentionDays: 400,
      allowedOrigins: ["example.jp"],
      weeklyUpdate: "毎週",
    };
    try {
      parseConfig(bad);
      expect.unreachable();
    } catch (e) {
      expect(e).toBeInstanceOf(InfraConfigError);
      const problems = (e as InfraConfigError).problems.join("\n");
      expect(problems).toContain("account");
      expect(problems).toContain("us-east-1");
      expect(problems).toContain("reviewPeriod");
      expect(problems).toContain("logRetentionDays");
      expect(problems).toContain("allowedOrigins");
      expect(problems).toContain("weeklyUpdate");
    }
  });

  it("イメージの版を固定していないと止める", () => {
    for (const bad of [
      { imageTag: "latest" },
      { awsCliImage: "public.ecr.aws/aws-cli/aws-cli:latest" },
      { awsCliImage: "public.ecr.aws/aws-cli/aws-cli" },
    ]) {
      expect(() => parseConfig({ ...raw("dev"), ...bad })).toThrow(InfraConfigError);
    }
    for (const env of ["dev", "prod"]) {
      const config = parseConfig(raw(env));
      expect(config.imageTag).not.toBe("latest");
      expect(config.awsCliImage).toMatch(/:\d+\.\d+\.\d+$/);
    }
  });

  it("予算はメールと金額の両方があるときだけ", () => {
    const config = parseConfig({ ...raw("dev"), budgetEmail: "ops@example.com", budgetMonthlyUsd: 50 });
    expect(hasBudget(config)).toBe(true);
    expect(hasBudget({ ...config, budgetMonthlyUsd: 0 })).toBe(false);
  });
});

describe("審査期間", () => {
  const config = loadConfig("prod");

  it("終わりの日の翌日 0 時に戻す", () => {
    expect(reviewWindow(config)).toEqual({ startAt: "2027-01-11T00:00:00", endAt: "2027-02-21T00:00:00" });
  });

  it("scheduleTimezone の時刻で期間を判定する", () => {
    // 2027-01-10T15:00Z は東京で 2027-01-11 0:00
    expect(localTime(new Date("2027-01-10T15:00:00Z"), config.scheduleTimezone)).toBe("2027-01-11T00:00:00");
    expect(isInReview(config, new Date("2027-01-10T14:59:59Z"))).toBe(false);
    expect(isInReview(config, new Date("2027-01-10T15:00:00Z"))).toBe(true);
    expect(isInReview(config, new Date("2027-02-20T14:59:59Z"))).toBe(true);
    expect(isInReview(config, new Date("2027-02-20T15:00:00Z"))).toBe(false);
  });

  it("デプロイしたときのタスク数", () => {
    expect(desiredCountAt(config, new Date("2027-01-20T00:00:00Z"))).toBe(2);
    expect(desiredCountAt(config, new Date("2026-12-20T00:00:00Z"))).toBe(0);
  });
});

describe("readDeployEnv", () => {
  it("空欄なら既定のリージョンを使い、未設定として返す", () => {
    expect(readDeployEnv({ AWS_ACCOUNT_ID: "", AWS_REGION: "" })).toEqual({
      account: undefined,
      region: "ap-northeast-1",
      unset: ["AWS_ACCOUNT_ID", "AWS_REGION"],
    });
  });
});
