import { Duration, RemovalPolicy, Stack, type StackProps } from "aws-cdk-lib";
import * as ecs from "aws-cdk-lib/aws-ecs";
import * as iam from "aws-cdk-lib/aws-iam";
import * as logs from "aws-cdk-lib/aws-logs";
import * as scheduler from "aws-cdk-lib/aws-scheduler";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";
import type { Construct } from "constructs";

import { appEnvironment, appSecrets } from "./app-env.js";
import type { ApiStack } from "./api-stack.js";
import { reviewWindow, type InfraConfig } from "./config.js";
import type { DataStack } from "./data-stack.js";
import type { NetworkStack } from "./network-stack.js";
import { pipelineStates } from "./pipeline-steps.js";

export interface BatchStackProps extends StackProps {
  config: InfraConfig;
  network: NetworkStack;
  data: DataStack;
  api: ApiStack;
}

/** EventBridge Scheduler から ECS のタスク数を変えるときの宛先（AWS SDK の呼び出し） */
export const UPDATE_SERVICE_TARGET = "arn:aws:scheduler:::aws-sdk:ecs:updateService";

/**
 * 一括処理：
 * - Step Functions：pipeline のコマンドを Fargate のタスクとして順に動かす。失敗した段で止まり、
 *   「〇〇 で止まりました」の状態で終わる
 * - EventBridge Scheduler：毎週の更新と、審査期間の始まり・終わりに API のタスク数を切り替える
 */
export class BatchStack extends Stack {
  readonly stateMachine: sfn.StateMachine;
  readonly logGroup: logs.LogGroup;

  constructor(scope: Construct, id: string, props: BatchStackProps) {
    super(scope, id, props);
    const { config, network, data, api } = props;

    this.logGroup = new logs.LogGroup(this, "Logs", {
      retention: config.logRetentionDays as logs.RetentionDays,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    const task = new ecs.FargateTaskDefinition(this, "PipelineTask", {
      cpu: config.pipelineTask.cpu,
      memoryLimitMiB: config.pipelineTask.memoryMiB,
      ephemeralStorageGiB: config.pipelineTask.ephemeralStorageGiB,
      runtimePlatform: {
        cpuArchitecture: ecs.CpuArchitecture.X86_64,
        operatingSystemFamily: ecs.OperatingSystemFamily.LINUX,
      },
    });
    data.dataBucket.grantReadWrite(task.taskRole);
    const container = task.addContainer("pipeline", {
      image: ecs.ContainerImage.fromEcrRepository(data.repositories.pipeline, config.imageTag),
      environment: appEnvironment(config),
      secrets: appSecrets(data),
      logging: ecs.LogDrivers.awsLogs({ logGroup: this.logGroup, streamPrefix: "pipeline" }),
    });

    const states = pipelineStates(config.app.region);
    let chain: sfn.Chain | undefined;
    for (const state of states) {
      const run = new tasks.EcsRunTask(this, `Run ${state.name}`, {
        integrationPattern: sfn.IntegrationPattern.RUN_JOB,
        cluster: api.cluster,
        taskDefinition: task,
        launchTarget: new tasks.EcsFargateLaunchTarget({ platformVersion: ecs.FargatePlatformVersion.LATEST }),
        subnets: network.taskSubnets,
        assignPublicIp: network.assignPublicIp,
        containerOverrides: [{ containerDefinition: container, command: state.command }],
        resultPath: sfn.JsonPath.DISCARD,
        taskTimeout: sfn.Timeout.duration(Duration.hours(3)),
      });
      run.addCatch(
        new sfn.Fail(this, `Stopped at ${state.name}`, {
          error: "PipelineStepFailed",
          cause: `${state.name} で止まりました（ログ：CloudWatch Logs の pipeline/）`,
        }),
      );
      chain = chain ? chain.next(run) : sfn.Chain.start(run);
    }
    const done = new sfn.Succeed(this, "Done", { comment: "すべて完了しました" });

    this.stateMachine = new sfn.StateMachine(this, "Pipeline", {
      definitionBody: sfn.DefinitionBody.fromChainable(chain!.next(done)),
      timeout: Duration.hours(12),
      logs: { destination: this.logGroup, level: sfn.LogLevel.ERROR },
    });

    // EventBridge Scheduler の実行役
    const role = new iam.Role(this, "SchedulerRole", {
      assumedBy: new iam.ServicePrincipal("scheduler.amazonaws.com"),
    });
    this.stateMachine.grantStartExecution(role);
    role.addToPolicy(
      new iam.PolicyStatement({ actions: ["ecs:UpdateService"], resources: [api.service.serviceArn] }),
    );

    // 毎週の更新
    new scheduler.CfnSchedule(this, "WeeklyPipeline", {
      description: "毎週 pipeline を動かす",
      scheduleExpression: config.weeklyUpdate,
      scheduleExpressionTimezone: config.scheduleTimezone,
      flexibleTimeWindow: { mode: "OFF" },
      target: { arn: this.stateMachine.stateMachineArn, roleArn: role.roleArn, input: "{}" },
    });

    // 審査期間の始まりと終わりに API のタスク数を切り替える
    const { startAt, endAt } = reviewWindow(config);
    const switchCount = (id: string, at: string, count: number, description: string) =>
      new scheduler.CfnSchedule(this, id, {
        description,
        scheduleExpression: `at(${at})`,
        scheduleExpressionTimezone: config.scheduleTimezone,
        flexibleTimeWindow: { mode: "OFF" },
        target: {
          arn: UPDATE_SERVICE_TARGET,
          roleArn: role.roleArn,
          input: Stack.of(this).toJsonString({
            Cluster: api.cluster.clusterName,
            Service: api.service.serviceName,
            DesiredCount: count,
          }),
        },
      });
    switchCount("ReviewStart", startAt, config.desiredCountDuringReview, "審査期間の始まり：タスク数を増やす");
    switchCount("ReviewEnd", endAt, config.desiredCountOtherwise, "審査期間の終わり：タスク数を戻す");
  }
}
