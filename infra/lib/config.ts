// infra の設定（infra/config/<環境>.json）を読んで確かめる。
// 空欄（account・domainName・certificateArn・budgetEmail など）のままでも合成できる。
// 空欄の項目は unset に並べ、bin/app.ts が「未設定：〇〇」と出す。

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const ENVIRONMENTS = ["dev", "prod"] as const;
export type EnvironmentName = (typeof ENVIRONMENTS)[number];

/** 自分のイメージ（api・otp・pipeline）のタグの既定。latest のような動くタグは使わない */
export const DEFAULT_IMAGE_TAG = "0.1.0";

/** CloudWatch Logs が受け付ける保存日数（短いものだけ。長く置く用途は無い） */
export const LOG_RETENTION_DAYS = [1, 3, 5, 7, 14, 30, 60, 90] as const;

export interface AppSettings {
  /** api と pipeline の REGION（config/regions/<名前>.yaml） */
  region: string;
  dataMode: "fixture" | "real";
  storage: "local";
  supportRulesSource: "csv";
  geocoder: "fixture" | "gsi";
}

export interface InfraConfig {
  environment: EnvironmentName;
  /** 空なら、アカウントに依存しないスタックとして合成だけする */
  account: string;
  region: string;
  /** 空なら CloudFront の既定のドメイン（xxxx.cloudfront.net） */
  domainName: string;
  /** us-east-1 の ACM 証明書（CloudFront 用）。domainName と両方あるときだけ使う */
  certificateArn: string;
  /** 審査期間（日本時間の日付。end の日の終わりまで） */
  reviewPeriod: { start: string; end: string };
  desiredCountDuringReview: number;
  desiredCountOtherwise: number;
  /** 0 または budgetEmail が空なら予算の通知を作らない */
  budgetMonthlyUsd: number;
  budgetEmail: string;
  /** API の CORS で許可する画面のドメイン（CloudFront 経由の同じドメインなら不要） */
  allowedOrigins: string[];
  /** NAT ゲートウェイの数。0 ならタスクをパブリックサブネットに置き、公開 IP で外に出る */
  natGateways: number;
  logRetentionDays: (typeof LOG_RETENTION_DAYS)[number];
  /** WAF：同じ IP から5分間に受け付ける回数 */
  wafRateLimitPer5Minutes: number;
  scheduleTimezone: string;
  /** 毎週の pipeline の実行（EventBridge Scheduler の式） */
  weeklyUpdate: string;
  imageTag: string;
  /** OTP のグラフを S3 から取ってくる初期化コンテナのイメージ */
  awsCliImage: string;
  app: AppSettings;
  apiTask: { cpu: number; memoryMiB: number; otpJavaOptions: string };
  pipelineTask: { cpu: number; memoryMiB: number; ephemeralStorageGiB: number };
}

export class InfraConfigError extends Error {
  constructor(readonly problems: string[]) {
    super(`infra の設定が正しくありません：\n- ${problems.join("\n- ")}`);
    this.name = "InfraConfigError";
  }
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** JSON を確かめて InfraConfig にする。間違いはまとめて InfraConfigError で返す */
export function parseConfig(raw: unknown): InfraConfig {
  const problems: string[] = [];
  if (!isRecord(raw)) throw new InfraConfigError(["JSON のオブジェクトではありません"]);

  const str = (key: string, obj: Record<string, unknown> = raw, where = key): string => {
    const v = obj[key];
    if (typeof v !== "string") {
      problems.push(`${where} は文字列にしてください（空欄は ""）`);
      return "";
    }
    return v.trim();
  };
  const num = (key: string, obj: Record<string, unknown> = raw, where = key, min = 0): number => {
    const v = obj[key];
    if (typeof v !== "number" || !Number.isFinite(v) || v < min) {
      problems.push(`${where} は ${min} 以上の数にしてください`);
      return min;
    }
    return v;
  };
  const oneOf = <T extends string>(
    key: string,
    allowed: readonly T[],
    obj: Record<string, unknown>,
    where: string,
  ): T => {
    const v = obj[key];
    if (typeof v !== "string" || !(allowed as readonly string[]).includes(v)) {
      problems.push(`${where} は ${allowed.join(" / ")} のどれかにしてください`);
      return allowed[0]!;
    }
    return v as T;
  };
  const sub = (key: string): Record<string, unknown> => {
    const v = raw[key];
    if (!isRecord(v)) {
      problems.push(`${key} がありません`);
      return {};
    }
    return v;
  };

  const environment = oneOf("environment", ENVIRONMENTS, raw, "environment");
  const account = str("account");
  if (account && !/^\d{12}$/.test(account)) problems.push("account は12桁の数字にしてください");
  const region = str("region") || "ap-northeast-1";
  const domainName = str("domainName");
  const certificateArn = str("certificateArn");
  if (certificateArn && !certificateArn.startsWith("arn:aws:acm:us-east-1:")) {
    problems.push("certificateArn は us-east-1 の ACM 証明書にしてください（CloudFront の決まり）");
  }

  const period = sub("reviewPeriod");
  const start = str("start", period, "reviewPeriod.start");
  const end = str("end", period, "reviewPeriod.end");
  if (!DATE.test(start) || !DATE.test(end)) {
    problems.push("reviewPeriod の start・end は YYYY-MM-DD にしてください");
  } else if (start > end) {
    problems.push("reviewPeriod は start が end より前になるようにしてください");
  }

  const origins = raw.allowedOrigins;
  let allowedOrigins: string[] = [];
  if (!Array.isArray(origins) || origins.some((o) => typeof o !== "string")) {
    problems.push("allowedOrigins は文字列の配列にしてください（空なら []）");
  } else {
    allowedOrigins = (origins as string[]).map((o) => o.trim().replace(/\/+$/, "")).filter(Boolean);
    for (const o of allowedOrigins) {
      if (!/^https?:\/\//.test(o)) problems.push(`allowedOrigins の ${o} は http(s):// で始めてください`);
    }
  }

  const retention = raw.logRetentionDays;
  if (!(LOG_RETENTION_DAYS as readonly unknown[]).includes(retention)) {
    problems.push(`logRetentionDays は ${LOG_RETENTION_DAYS.join(" / ")} のどれかにしてください`);
  }

  const app = sub("app");
  const apiTask = sub("apiTask");
  const pipelineTask = sub("pipelineTask");

  const config: InfraConfig = {
    environment,
    account,
    region,
    domainName,
    certificateArn,
    reviewPeriod: { start, end },
    desiredCountDuringReview: num("desiredCountDuringReview"),
    desiredCountOtherwise: num("desiredCountOtherwise"),
    budgetMonthlyUsd: num("budgetMonthlyUsd"),
    budgetEmail: str("budgetEmail"),
    allowedOrigins,
    natGateways: num("natGateways"),
    logRetentionDays: (LOG_RETENTION_DAYS as readonly unknown[]).includes(retention)
      ? (retention as InfraConfig["logRetentionDays"])
      : 7,
    wafRateLimitPer5Minutes: num("wafRateLimitPer5Minutes", raw, "wafRateLimitPer5Minutes", 10),
    scheduleTimezone: str("scheduleTimezone") || "Asia/Tokyo",
    weeklyUpdate: str("weeklyUpdate"),
    imageTag: str("imageTag") || DEFAULT_IMAGE_TAG,
    awsCliImage: str("awsCliImage"),
    app: {
      region: str("region", app, "app.region"),
      dataMode: oneOf("dataMode", ["fixture", "real"] as const, app, "app.dataMode"),
      storage: oneOf("storage", ["local"] as const, app, "app.storage"),
      supportRulesSource: oneOf("supportRulesSource", ["csv"] as const, app, "app.supportRulesSource"),
      geocoder: oneOf("geocoder", ["fixture", "gsi"] as const, app, "app.geocoder"),
    },
    apiTask: {
      cpu: num("cpu", apiTask, "apiTask.cpu", 256),
      memoryMiB: num("memoryMiB", apiTask, "apiTask.memoryMiB", 512),
      otpJavaOptions: str("otpJavaOptions", apiTask, "apiTask.otpJavaOptions"),
    },
    pipelineTask: {
      cpu: num("cpu", pipelineTask, "pipelineTask.cpu", 256),
      memoryMiB: num("memoryMiB", pipelineTask, "pipelineTask.memoryMiB", 512),
      ephemeralStorageGiB: num("ephemeralStorageGiB", pipelineTask, "pipelineTask.ephemeralStorageGiB", 21),
    },
  };
  if (!config.app.region) problems.push("app.region（config/regions の地域名）を入れてください");
  if (!/^(cron|rate)\(.+\)$/.test(config.weeklyUpdate)) {
    problems.push("weeklyUpdate は cron(...) か rate(...) にしてください");
  }
  if (!config.awsCliImage) problems.push("awsCliImage を入れてください");
  // 版を固定する：latest や、タグの無いイメージは使わない
  if (config.imageTag === "latest") problems.push("imageTag に latest は使えません（0.1.0 などの版にする）");
  if (config.awsCliImage && !/:[^:/]+$/.test(config.awsCliImage)) {
    problems.push("awsCliImage にタグ（版）を付けてください");
  } else if (config.awsCliImage.endsWith(":latest")) {
    problems.push("awsCliImage に latest は使えません（2.44.5 などの版にする）");
  }
  if (problems.length > 0) throw new InfraConfigError(problems);
  return config;
}

export const CONFIG_DIR = fileURLToPath(new URL("../config/", import.meta.url));

/** infra/config/<環境>.json を読む */
export function loadConfig(environment: string, dir: string = CONFIG_DIR): InfraConfig {
  if (!(ENVIRONMENTS as readonly string[]).includes(environment)) {
    throw new InfraConfigError([`環境は ${ENVIRONMENTS.join(" / ")} のどれかです（指定：${environment}）`]);
  }
  const text = readFileSync(`${dir}${environment}.json`, "utf-8");
  const config = parseConfig(JSON.parse(text));
  if (config.environment !== environment) {
    throw new InfraConfigError([`${environment}.json の environment が ${config.environment} になっています`]);
  }
  return config;
}

/** 空欄のまま（あとで人が埋める）項目と、その結果どう合成しているか */
export function unsetItems(config: InfraConfig): { name: string; note: string }[] {
  const items: { name: string; note: string }[] = [];
  if (!config.account) items.push({ name: "account", note: "合成のみ・デプロイ先未指定" });
  if (!config.domainName || !config.certificateArn) {
    items.push({ name: "domainName / certificateArn", note: "CloudFront の既定のドメインを使う" });
  }
  if (config.budgetMonthlyUsd <= 0 || !config.budgetEmail) {
    items.push({ name: "budgetMonthlyUsd / budgetEmail", note: "予算の通知（BudgetStack）は作らない" });
  }
  if (config.allowedOrigins.length === 0) {
    items.push({ name: "allowedOrigins", note: "CORS は API の既定（CloudFront 経由の同じドメインなら不要）" });
  }
  return items;
}

export function hasBudget(config: InfraConfig): boolean {
  return config.budgetMonthlyUsd > 0 && config.budgetEmail !== "";
}

export function hasCustomDomain(config: InfraConfig): boolean {
  return config.domainName !== "" && config.certificateArn !== "";
}

function nextDay(date: string): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

/** 審査期間の始まりと終わり（scheduleTimezone の時刻。EventBridge Scheduler の at() に渡す形） */
export function reviewWindow(config: InfraConfig): { startAt: string; endAt: string } {
  return {
    startAt: `${config.reviewPeriod.start}T00:00:00`,
    endAt: `${nextDay(config.reviewPeriod.end)}T00:00:00`,
  };
}

/** now を scheduleTimezone の「YYYY-MM-DDTHH:mm:ss」にする */
export function localTime(now: Date, timeZone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "00";
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}:${get("second")}`;
}

/** いまが審査期間かどうか（デプロイしたときのタスク数を決める）。scheduleTimezone の時刻で比べる */
export function isInReview(config: InfraConfig, now: Date): boolean {
  const { startAt, endAt } = reviewWindow(config);
  const t = localTime(now, config.scheduleTimezone);
  return t >= startAt && t < endAt;
}

/** デプロイしたときのタスク数（期間の切り替えは BatchStack のスケジュールが行う） */
export function desiredCountAt(config: InfraConfig, now: Date): number {
  return isInReview(config, now) ? config.desiredCountDuringReview : config.desiredCountOtherwise;
}
