import { Duration, RemovalPolicy, Stack, type StackProps } from "aws-cdk-lib";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import * as ecs from "aws-cdk-lib/aws-ecs";
import * as elbv2 from "aws-cdk-lib/aws-elasticloadbalancingv2";
import * as logs from "aws-cdk-lib/aws-logs";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import type { Construct } from "constructs";

import { appEnvironment, appSecrets } from "./app-env.js";
import type { InfraConfig } from "./config.js";
import type { DataStack } from "./data-stack.js";
import type { NetworkStack } from "./network-stack.js";

export interface ApiStackProps extends StackProps {
  config: InfraConfig;
  network: NetworkStack;
  data: DataStack;
  /** デプロイしたときのタスク数（bin/app.ts が審査期間かどうかで決める） */
  desiredCount: number;
}

export const API_PORT = 8000;
export const OTP_PORT = 8080;
/** OTP がグラフと router-config.json を読む場所（公式イメージの決まり） */
export const OTP_GRAPH_DIR = "/var/opentripplanner";
/** OTP が問い合わせに答えるかの確認（pipeline の is_ready と同じ GraphQL の問い合わせ） */
const OTP_PING = '{"query":"{ feeds { feedId } }"}';

/** pipeline の build-otp-graph が置き場に置くファイル（steps/otp_graph.py の GRAPH_KEY・ROUTER_CONFIG_KEY） */
export function otpGraphPrefix(region: string): string {
  return `${region}/build/otp/`;
}

/**
 * API：内部の ALB → ECS Fargate（1タスクに api と otp。最初に graph-fetch がグラフを S3 から取る）。
 * - ALB はインターネットに出さない。CloudFront の VPC オリジンからだけ届く（WebStack）
 * - api は otp が問い合わせに答えるようになってから起動する。ALB の /health は api が起動して初めて合格する
 *   ので、ヘルスチェックは OTP のグラフ読み込みが終わってから合格になる
 * - WAF：IP ごとの回数制限（CloudFront が付ける X-Forwarded-For の IP で数える）
 */
export class ApiStack extends Stack {
  readonly cluster: ecs.Cluster;
  readonly service: ecs.FargateService;
  readonly loadBalancer: elbv2.ApplicationLoadBalancer;
  readonly logGroup: logs.LogGroup;
  readonly webAcl: wafv2.CfnWebACL;

  constructor(scope: Construct, id: string, props: ApiStackProps) {
    super(scope, id, props);
    const { config, network, data } = props;
    const { vpc } = network;

    this.cluster = new ecs.Cluster(this, "Cluster", {
      vpc,
      containerInsightsV2: ecs.ContainerInsights.DISABLED,
    });

    this.logGroup = new logs.LogGroup(this, "Logs", {
      retention: config.logRetentionDays as logs.RetentionDays,
      removalPolicy: RemovalPolicy.DESTROY,
    });
    const logging = (prefix: string) =>
      ecs.LogDrivers.awsLogs({ logGroup: this.logGroup, streamPrefix: prefix });

    const task = new ecs.FargateTaskDefinition(this, "Task", {
      cpu: config.apiTask.cpu,
      memoryLimitMiB: config.apiTask.memoryMiB,
      runtimePlatform: {
        cpuArchitecture: ecs.CpuArchitecture.X86_64,
        operatingSystemFamily: ecs.OperatingSystemFamily.LINUX,
      },
      volumes: [{ name: "otp-graph" }],
    });
    data.dataBucket.grantRead(task.taskRole);

    // 1) graph-fetch：pipeline が置いたグラフを S3 から取って共有ボリュームに置き、終わる
    const graphPrefix = otpGraphPrefix(config.app.region);
    const fetch = task.addContainer("graph-fetch", {
      image: ecs.ContainerImage.fromRegistry(config.awsCliImage),
      essential: false,
      command: [
        "s3",
        "cp",
        `s3://${data.dataBucket.bucketName}/${graphPrefix}`,
        OTP_GRAPH_DIR,
        "--recursive",
        "--exclude",
        "*",
        "--include",
        "graph.obj",
        "--include",
        "router-config.json",
      ],
      logging: logging("graph-fetch"),
    });
    fetch.addMountPoints({ sourceVolume: "otp-graph", containerPath: OTP_GRAPH_DIR, readOnly: false });

    // 2) otp：グラフを読み込んでから問い合わせに答える
    const otp = task.addContainer("otp", {
      image: ecs.ContainerImage.fromEcrRepository(data.repositories.otp, config.imageTag),
      essential: true,
      command: ["--load", "--serve"],
      environment: { JAVA_TOOL_OPTIONS: config.apiTask.otpJavaOptions },
      portMappings: [{ containerPort: OTP_PORT }],
      logging: logging("otp"),
      healthCheck: {
        // OTP の公式イメージにはシェルも wget も無いので、イメージに入れた busybox で確かめる（infra/otp/Dockerfile）
        command: [
          "CMD",
          "/usr/local/bin/busybox",
          "wget",
          "-q",
          "-O",
          "/dev/null",
          "--header",
          "Content-Type: application/json",
          "--post-data",
          OTP_PING,
          `http://127.0.0.1:${OTP_PORT}/otp/gtfs/v1`,
        ],
        interval: Duration.seconds(30),
        timeout: Duration.seconds(5),
        retries: 10,
        startPeriod: Duration.seconds(300),
      },
    });
    otp.addMountPoints({ sourceVolume: "otp-graph", containerPath: OTP_GRAPH_DIR, readOnly: true });
    otp.addContainerDependencies({ container: fetch, condition: ecs.ContainerDependencyCondition.SUCCESS });

    // 3) api：OTP が答えるようになってから起動する（起動時に OTP に繋がらないと偽物の経路計算に戻るため）
    const environment = {
      ...appEnvironment(config),
      ROUTING_ENGINE: "otp",
      OTP_URL: `http://127.0.0.1:${OTP_PORT}`,
      ...(config.allowedOrigins.length > 0 ? { CORS_ALLOW_ORIGINS: config.allowedOrigins.join(",") } : {}),
    };
    const api = task.addContainer("api", {
      image: ecs.ContainerImage.fromEcrRepository(data.repositories.api, config.imageTag),
      essential: true,
      environment,
      secrets: appSecrets(data),
      portMappings: [{ containerPort: API_PORT }],
      logging: logging("api"),
    });
    api.addContainerDependencies({ container: otp, condition: ecs.ContainerDependencyCondition.HEALTHY });

    this.service = new ecs.FargateService(this, "Service", {
      cluster: this.cluster,
      taskDefinition: task,
      desiredCount: props.desiredCount,
      vpcSubnets: network.taskSubnets,
      assignPublicIp: network.assignPublicIp,
      minHealthyPercent: 100,
      maxHealthyPercent: 200,
      circuitBreaker: { rollback: true },
      // グラフの取得と読み込みに時間がかかる（仮: 15分。docs/open-questions.md #40）
      healthCheckGracePeriod: Duration.minutes(15),
    });

    // 内部の ALB（CloudFront の VPC オリジンから届く。VPC の外からは届かない）
    this.loadBalancer = new elbv2.ApplicationLoadBalancer(this, "Alb", {
      vpc,
      internetFacing: false,
      vpcSubnets: { subnets: vpc.privateSubnets.length > 0 ? vpc.privateSubnets : vpc.isolatedSubnets },
    });
    this.loadBalancer.connections.allowFrom(ec2.Peer.ipv4(vpc.vpcCidrBlock), ec2.Port.tcp(80), "CloudFront の VPC オリジン");
    const listener = this.loadBalancer.addListener("Http", { port: 80, open: false });
    listener.addTargets("Api", {
      port: API_PORT,
      protocol: elbv2.ApplicationProtocol.HTTP,
      targets: [this.service.loadBalancerTarget({ containerName: "api", containerPort: API_PORT })],
      healthCheck: {
        path: "/health",
        healthyHttpCodes: "200",
        interval: Duration.seconds(30),
        healthyThresholdCount: 2,
        unhealthyThresholdCount: 3,
      },
      deregistrationDelay: Duration.seconds(30),
    });

    // WAF：同じ IP から5分間に wafRateLimitPer5Minutes 回を超えたら止める
    this.webAcl = new wafv2.CfnWebACL(this, "Waf", {
      scope: "REGIONAL",
      defaultAction: { allow: {} },
      visibilityConfig: {
        cloudWatchMetricsEnabled: true,
        metricName: `rehearsal-${config.environment}-api`,
        sampledRequestsEnabled: true,
      },
      rules: [
        {
          name: "RateLimitPerIp",
          priority: 0,
          action: { block: {} },
          statement: {
            rateBasedStatement: {
              limit: config.wafRateLimitPer5Minutes,
              evaluationWindowSec: 300,
              // ALB の前に CloudFront があるので、送り元の IP は X-Forwarded-For で数える
              aggregateKeyType: "FORWARDED_IP",
              forwardedIpConfig: { headerName: "X-Forwarded-For", fallbackBehavior: "MATCH" },
            },
          },
          visibilityConfig: {
            cloudWatchMetricsEnabled: true,
            metricName: `rehearsal-${config.environment}-rate-limit`,
            sampledRequestsEnabled: true,
          },
        },
      ],
    });
    new wafv2.CfnWebACLAssociation(this, "WafOnAlb", {
      resourceArn: this.loadBalancer.loadBalancerArn,
      webAclArn: this.webAcl.attrArn,
    });
  }
}
