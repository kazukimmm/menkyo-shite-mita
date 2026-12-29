import { Stack, type StackProps } from "aws-cdk-lib";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import type { Construct } from "constructs";

import type { InfraConfig } from "./config.js";

export interface NetworkStackProps extends StackProps {
  config: InfraConfig;
}

/**
 * VPC：パブリックとプライベートのサブネット（2つの AZ）。
 * NAT ゲートウェイは費用を抑えるため既定で1つ。natGateways=0 なら NAT を作らず、
 * Fargate のタスクはパブリックサブネットに公開 IP 付きで置く（ALB は内部のまま）。
 */
export class NetworkStack extends Stack {
  readonly vpc: ec2.Vpc;
  /** Fargate のタスクを置くサブネット */
  readonly taskSubnets: ec2.SubnetSelection;
  /** タスクに公開 IP を付けるか（NAT が無いときだけ） */
  readonly assignPublicIp: boolean;

  constructor(scope: Construct, id: string, props: NetworkStackProps) {
    super(scope, id, props);
    const withNat = props.config.natGateways > 0;

    this.vpc = new ec2.Vpc(this, "Vpc", {
      maxAzs: 2,
      natGateways: props.config.natGateways,
      subnetConfiguration: [
        { name: "public", subnetType: ec2.SubnetType.PUBLIC, cidrMask: 24 },
        {
          name: "private",
          subnetType: withNat ? ec2.SubnetType.PRIVATE_WITH_EGRESS : ec2.SubnetType.PRIVATE_ISOLATED,
          cidrMask: 24,
        },
      ],
    });
    // S3 と DynamoDB へは NAT を通さずに行く（ゲートウェイ型は無料）
    this.vpc.addGatewayEndpoint("S3", { service: ec2.GatewayVpcEndpointAwsService.S3 });
    this.vpc.addGatewayEndpoint("DynamoDb", { service: ec2.GatewayVpcEndpointAwsService.DYNAMODB });

    this.taskSubnets = {
      subnetType: withNat ? ec2.SubnetType.PRIVATE_WITH_EGRESS : ec2.SubnetType.PUBLIC,
    };
    this.assignPublicIp = !withNat;
  }
}
