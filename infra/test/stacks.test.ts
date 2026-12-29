import { Match } from "aws-cdk-lib/assertions";
import { beforeAll, describe, expect, it } from "vitest";

import { UPDATE_SERVICE_TARGET } from "../lib/batch-stack.js";
import { meshPrefix } from "../lib/data-stack.js";
import { pipelineStates } from "../lib/pipeline-steps.js";
import { meshRewriteCode } from "../lib/web-stack.js";
import { propsOf, resourcesOf, synth, type Synth } from "./helpers.js";

type Statement = {
  Effect: string;
  Principal?: unknown;
  Resource?: unknown;
  Condition?: unknown;
  Action?: unknown;
};

function statements(policy: Record<string, unknown>): Statement[] {
  return (policy.PolicyDocument as { Statement: Statement[] }).Statement;
}

let dev: Synth;
let prod: Synth;

beforeAll(() => {
  dev = synth("dev");
  prod = synth("prod");
}, 120_000);

describe("WAF", () => {
  it("ALB に付いている", () => {
    const albs = Object.keys(resourcesOf(dev.t.api, "AWS::ElasticLoadBalancingV2::LoadBalancer"));
    expect(albs).toHaveLength(1);
    const wafs = Object.keys(resourcesOf(dev.t.api, "AWS::WAFv2::WebACL"));
    dev.t.api.hasResourceProperties("AWS::WAFv2::WebACLAssociation", {
      ResourceArn: { Ref: albs[0] },
      WebACLArn: { "Fn::GetAtt": [wafs[0], "Arn"] },
    });
  });

  it("IP ごとの回数制限（設定値）", () => {
    dev.t.api.hasResourceProperties("AWS::WAFv2::WebACL", {
      Scope: "REGIONAL",
      Rules: [
        Match.objectLike({
          Action: { Block: {} },
          Statement: {
            RateBasedStatement: Match.objectLike({
              Limit: dev.config.wafRateLimitPer5Minutes,
              AggregateKeyType: "FORWARDED_IP",
              ForwardedIPConfig: { HeaderName: "X-Forwarded-For", FallbackBehavior: "MATCH" },
            }),
          },
        }),
      ],
    });
  });

  it("ALB はインターネットに出さず、VPC の中からだけ受ける", () => {
    dev.t.api.hasResourceProperties("AWS::ElasticLoadBalancingV2::LoadBalancer", { Scheme: "internal" });
    for (const sg of propsOf(dev.t.api, "AWS::EC2::SecurityGroup")) {
      for (const rule of (sg.SecurityGroupIngress as { CidrIp?: unknown }[] | undefined) ?? []) {
        expect(rule.CidrIp).not.toBe("0.0.0.0/0");
      }
    }
  });
});

describe("S3 は公開しない（CloudFront 経由だけ）", () => {
  it.each(["dev", "prod"] as const)("%s：すべてのバケットで公開をふさぐ", (env) => {
    const s = env === "dev" ? dev : prod;
    const buckets = propsOf(s.t.data, "AWS::S3::Bucket");
    expect(buckets).toHaveLength(2);
    for (const b of buckets) {
      expect(b.PublicAccessBlockConfiguration).toEqual({
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      });
      expect(b.WebsiteConfiguration).toBeUndefined();
    }
    // ほかのスタックはバケットを作らない
    for (const t of [s.t.api, s.t.web, s.t.batch, s.t.network]) {
      expect(propsOf(t, "AWS::S3::Bucket")).toHaveLength(0);
    }
  });

  it.each(["dev", "prod"] as const)("%s：バケットポリシーが許すのは同じアカウントの CloudFront だけ", (env) => {
    const s = env === "dev" ? dev : prod;
    for (const policy of propsOf(s.t.data, "AWS::S3::BucketPolicy")) {
      for (const st of statements(policy)) {
        if (st.Effect !== "Allow") continue;
        expect(st.Principal).not.toBe("*");
        expect(st.Principal).not.toEqual({ AWS: "*" });
        // dev は削除用のカスタムリソース（AutoDeleteObjects）にも消す権限がある
        const isAutoDelete =
          JSON.stringify(st.Principal).includes("CustomS3AutoDeleteObjects") &&
          JSON.stringify(st.Action).includes("s3:DeleteObject");
        if (isAutoDelete) {
          expect(env).toBe("dev");
          continue;
        }
        expect(st.Principal).toEqual({ Service: "cloudfront.amazonaws.com" });
        expect(st.Action).toBe("s3:GetObject");
        expect(st.Condition).toEqual({ StringEquals: { "AWS:SourceAccount": expect.anything() } });
      }
    }
  });

  it("data バケットで CloudFront が読めるのはメッシュの GeoJSON だけ", () => {
    const resources = propsOf(prod.t.data, "AWS::S3::BucketPolicy")
      .flatMap(statements)
      .filter((st) => st.Effect === "Allow")
      .map((st) => JSON.stringify(st.Resource));
    const mesh = resources.filter((r) => r.includes(meshPrefix(prod.config.app.region)));
    expect(mesh).toHaveLength(1);
    // もう1つは web バケット全体（画面）
    expect(resources).toHaveLength(2);
  });

  it("CloudFront は OAC で読み、/api/* は ALB（VPC オリジン）へ", () => {
    const [dist] = propsOf(dev.t.web, "AWS::CloudFront::Distribution");
    const cfg = dist!.DistributionConfig as {
      Origins: { S3OriginConfig?: { OriginAccessIdentity: string }; OriginAccessControlId?: unknown; VpcOriginConfig?: unknown }[];
      CacheBehaviors: { PathPattern: string; FunctionAssociations?: unknown[] }[];
    };
    const s3Origins = cfg.Origins.filter((o) => o.S3OriginConfig);
    expect(s3Origins).toHaveLength(2);
    for (const o of s3Origins) {
      expect(o.OriginAccessControlId).toBeDefined();
      expect(o.S3OriginConfig!.OriginAccessIdentity).toBe("");
    }
    expect(cfg.Origins.filter((o) => o.VpcOriginConfig)).toHaveLength(1);
    expect(cfg.CacheBehaviors.map((b) => b.PathPattern).sort()).toEqual(["/api/*", "/data/mesh/*"]);
    dev.t.web.resourceCountIs("AWS::CloudFront::VpcOrigin", 1);
  });

  it("/data/mesh/* は置き場のメッシュに書き換える", () => {
    const code = meshRewriteCode("sample");
    expect(code).toContain("'/sample/build/mesh/'");
    const handler = new Function(`${code}; return handler;`)() as (e: { request: { uri: string } }) => {
      uri: string;
    };
    expect(handler({ request: { uri: "/data/mesh/all.geojson" } }).uri).toBe("/sample/build/mesh/all.geojson");
  });
});

describe("タスク数を切り替えるスケジュール", () => {
  it.each(["dev", "prod"] as const)("%s：審査期間の始まりと終わりに ECS のタスク数を変える", (env) => {
    const s = env === "dev" ? dev : prod;
    const schedules = propsOf(s.t.batch, "AWS::Scheduler::Schedule");
    const switches = schedules.filter(
      (p) => (p.Target as { Arn: unknown }).Arn === UPDATE_SERVICE_TARGET,
    );
    expect(switches).toHaveLength(2);
    const byAt = Object.fromEntries(
      switches.map((p) => [p.ScheduleExpression as string, JSON.stringify((p.Target as { Input: unknown }).Input)]),
    );
    expect(Object.keys(byAt).sort()).toEqual(["at(2027-01-11T00:00:00)", "at(2027-02-21T00:00:00)"]);
    expect(byAt["at(2027-01-11T00:00:00)"]).toContain(`DesiredCount\\":${s.config.desiredCountDuringReview}`);
    expect(byAt["at(2027-02-21T00:00:00)"]).toContain(`DesiredCount\\":${s.config.desiredCountOtherwise}`);
    for (const p of switches) expect(p.ScheduleExpressionTimezone).toBe(s.config.scheduleTimezone);
  });

  it("毎週の更新は Step Functions を動かす", () => {
    const sm = Object.keys(resourcesOf(dev.t.batch, "AWS::StepFunctions::StateMachine"));
    expect(sm).toHaveLength(1);
    dev.t.batch.hasResourceProperties("AWS::Scheduler::Schedule", {
      ScheduleExpression: dev.config.weeklyUpdate,
      Target: Match.objectLike({ Arn: { Ref: sm[0] } }),
    });
  });

  it("スケジュールの実行役はタスク数を変えられる", () => {
    const actions = propsOf(dev.t.batch, "AWS::IAM::Policy")
      .flatMap(statements)
      .flatMap((st) => [st.Action].flat());
    expect(actions).toContain("ecs:UpdateService");
    expect(actions).toContain("states:StartExecution");
  });

  it("デプロイしたときのタスク数は審査期間かどうかで決める", () => {
    dev.t.api.hasResourceProperties("AWS::ECS::Service", { DesiredCount: dev.config.desiredCountOtherwise });
    const during = synth("prod", () => {}, new Date("2027-01-20T12:00:00+09:00"));
    during.t.api.hasResourceProperties("AWS::ECS::Service", { DesiredCount: 2 });
  });
});

describe("ログの保存期間", () => {
  it.each(["dev", "prod"] as const)("%s：すべてのロググループに保存期間がある", (env) => {
    const s = env === "dev" ? dev : prod;
    const groups = [s.t.api, s.t.batch].flatMap((t) => propsOf(t, "AWS::Logs::LogGroup"));
    expect(groups.length).toBeGreaterThanOrEqual(2);
    for (const g of groups) expect(g.RetentionInDays).toBe(s.config.logRetentionDays);
    for (const t of [s.t.network, s.t.data, s.t.web]) expect(propsOf(t, "AWS::Logs::LogGroup")).toHaveLength(0);
  });

  it("コンテナのログはそのロググループに出す", () => {
    const [task] = propsOf(dev.t.api, "AWS::ECS::TaskDefinition");
    for (const c of task!.ContainerDefinitions as { LogConfiguration: { LogDriver: string } }[]) {
      expect(c.LogConfiguration.LogDriver).toBe("awslogs");
    }
  });
});

describe("API のタスク", () => {
  type Container = {
    Name: string;
    Essential?: boolean;
    DependsOn?: { ContainerName: string; Condition: string }[];
    HealthCheck?: { Command: string[] };
    Environment?: { Name: string; Value: unknown }[];
    Secrets?: { Name: string }[];
  };
  const containers = (s: Synth) =>
    (propsOf(s.t.api, "AWS::ECS::TaskDefinition")[0]!.ContainerDefinitions as Container[]);

  it("api と otp の2つ（＋グラフを取る初期化コンテナ）", () => {
    const names = containers(dev).map((c) => c.Name).sort();
    expect(names).toEqual(["api", "graph-fetch", "otp"]);
    expect(containers(dev).find((c) => c.Name === "graph-fetch")!.Essential).toBe(false);
  });

  it("api は OTP のグラフ読み込みが終わってから起動する（ヘルスチェックはその後に合格）", () => {
    const byName = Object.fromEntries(containers(dev).map((c) => [c.Name, c]));
    expect(byName.otp!.HealthCheck!.Command.join(" ")).toContain("/otp/gtfs/v1");
    expect(byName.otp!.DependsOn).toEqual([{ ContainerName: "graph-fetch", Condition: "SUCCESS" }]);
    expect(byName.api!.DependsOn).toEqual([{ ContainerName: "otp", Condition: "HEALTHY" }]);
    dev.t.api.hasResourceProperties("AWS::ElasticLoadBalancingV2::TargetGroup", {
      HealthCheckPath: "/health",
      Port: 8000,
    });
  });

  it("鍵は Secrets Manager から入れ、値は環境変数に書かない", () => {
    const api = containers(dev).find((c) => c.Name === "api")!;
    expect(api.Secrets!.map((s) => s.Name).sort()).toEqual(["ODPT_API_KEY", "REINFOLIB_API_KEY"]);
    expect(api.Environment!.map((e) => e.Name)).not.toContain("ODPT_API_KEY");
  });

  it("鍵の入れ物は空で作る", () => {
    for (const p of propsOf(dev.t.data, "AWS::SecretsManager::Secret")) {
      expect(p.SecretString).toBe('{"value":""}');
      expect(p.GenerateSecretString).toBeUndefined();
    }
    dev.t.data.resourceCountIs("AWS::SecretsManager::Secret", 2);
  });
});

describe("データ・ネットワーク・一括処理", () => {
  it("DynamoDB は作らない（返納支援は本番も CSV）", () => {
    dev.t.data.resourceCountIs("AWS::DynamoDB::Table", 0);
  });

  it("ECR は api・otp・pipeline", () => {
    const names = propsOf(dev.t.data, "AWS::ECR::Repository").map((p) => p.RepositoryName).sort();
    expect(names).toEqual(["rehearsal-dev/api", "rehearsal-dev/otp", "rehearsal-dev/pipeline"]);
  });

  it("NAT は1つ。0 にすると NAT を作らず、タスクに公開 IP を付ける", () => {
    dev.t.network.resourceCountIs("AWS::EC2::NatGateway", 1);
    const noNat = synth("dev", (c) => {
      c.natGateways = 0;
    });
    noNat.t.network.resourceCountIs("AWS::EC2::NatGateway", 0);
    noNat.t.api.hasResourceProperties("AWS::ECS::Service", {
      NetworkConfiguration: { AwsvpcConfiguration: Match.objectLike({ AssignPublicIp: "ENABLED" }) },
    });
  });

  it("Step Functions は pipeline のコマンドを順に動かし、失敗した段で止まる", () => {
    const [sm] = propsOf(dev.t.batch, "AWS::StepFunctions::StateMachine");
    const definition = JSON.stringify(sm!.DefinitionString);
    let last = -1;
    for (const state of pipelineStates(dev.config.app.region)) {
      const at = definition.indexOf(`Run ${state.name}`);
      expect(at, state.name).toBeGreaterThan(last);
      last = at;
      expect(definition).toContain(`Stopped at ${state.name}`);
    }
  });

  it("予算は設定が空なら作らず、入れれば作る", () => {
    expect(dev.stacks.budget).toBeUndefined();
    const withBudget = synth("dev", (c) => {
      c.budgetEmail = "ops@example.com";
    });
    expect(withBudget.stacks.budget).toBeDefined();
  });
});
