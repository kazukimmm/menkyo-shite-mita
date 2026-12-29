import { Duration, RemovalPolicy, SecretValue, Stack, type StackProps } from "aws-cdk-lib";
import * as ecr from "aws-cdk-lib/aws-ecr";
import * as iam from "aws-cdk-lib/aws-iam";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as secretsmanager from "aws-cdk-lib/aws-secretsmanager";
import type { Construct } from "constructs";

import type { InfraConfig } from "./config.js";

export interface DataStackProps extends StackProps {
  config: InfraConfig;
}

/** ECR のリポジトリ（Dockerfile ごとに1つ） */
export const IMAGE_NAMES = ["api", "otp", "pipeline"] as const;
export type ImageName = (typeof IMAGE_NAMES)[number];

/** Secrets Manager に置く鍵。中身は {"value": ""} で作り、後から人が入れる */
export const SECRET_ENV_NAMES = ["ODPT_API_KEY", "REINFOLIB_API_KEY"] as const;
export type SecretEnvName = (typeof SECRET_ENV_NAMES)[number];
/** 鍵の JSON のうち、値を入れる欄の名前 */
export const SECRET_FIELD = "value";

/** pipeline のメッシュ（GeoJSON）の置き場。STORAGE=s3 では <地域>/build/mesh/ */
export function meshPrefix(region: string): string {
  return `${region}/build/mesh/`;
}

/**
 * データの置き場。
 * - data バケット：pipeline の raw / clean / build（<地域>/raw/... の形）。公開しない。
 *   CloudFront（同じアカウント）からはメッシュの GeoJSON だけ読める
 * - web バケット：画面（apps/web のビルド結果）。公開しない。CloudFront からだけ読める
 * - ECR：api / otp / pipeline のイメージ
 * - Secrets Manager：ODPT と不動産情報ライブラリの鍵（空で作る）
 */
export class DataStack extends Stack {
  readonly dataBucket: s3.Bucket;
  readonly webBucket: s3.Bucket;
  readonly repositories: Record<ImageName, ecr.Repository>;
  readonly secrets: Record<SecretEnvName, secretsmanager.Secret>;

  constructor(scope: Construct, id: string, props: DataStackProps) {
    super(scope, id, props);
    const { config } = props;
    const prod = config.environment === "prod";
    const removalPolicy = prod ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY;
    const autoDeleteObjects = !prod;

    const privateBucket: s3.BucketProps = {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      removalPolicy,
      autoDeleteObjects,
    };

    this.dataBucket = new s3.Bucket(this, "DataBucket", {
      ...privateBucket,
      versioned: true,
      // 古い版は30日で消す（pipeline は毎週上書きする）
      lifecycleRules: [{ noncurrentVersionExpiration: Duration.days(30) }],
    });
    this.webBucket = new s3.Bucket(this, "WebBucket", privateBucket);

    // CloudFront（OAC）からの読み取りだけを許す。配信は WebStack が作るので、
    // スタックが循環しないよう配信の ARN ではなく「同じアカウントの CloudFront」で絞る。
    const cloudFront = new iam.ServicePrincipal("cloudfront.amazonaws.com");
    const sameAccount = { StringEquals: { "AWS:SourceAccount": this.account } };
    this.webBucket.addToResourcePolicy(
      new iam.PolicyStatement({
        sid: "CloudFrontReadsWeb",
        principals: [cloudFront],
        actions: ["s3:GetObject"],
        resources: [this.webBucket.arnForObjects("*")],
        conditions: sameAccount,
      }),
    );
    this.dataBucket.addToResourcePolicy(
      new iam.PolicyStatement({
        sid: "CloudFrontReadsMeshOnly",
        principals: [cloudFront],
        actions: ["s3:GetObject"],
        resources: [this.dataBucket.arnForObjects(`${meshPrefix(config.app.region)}*`)],
        conditions: sameAccount,
      }),
    );

    const repositories = {} as Record<ImageName, ecr.Repository>;
    for (const name of IMAGE_NAMES) {
      repositories[name] = new ecr.Repository(this, `Repo-${name}`, {
        repositoryName: `rehearsal-${config.environment}/${name}`,
        imageScanOnPush: true,
        lifecycleRules: [{ maxImageCount: 10, description: "新しい10個だけ残す" }],
        removalPolicy,
        emptyOnDelete: !prod,
      });
    }
    this.repositories = repositories;

    const secrets = {} as Record<SecretEnvName, secretsmanager.Secret>;
    for (const envName of SECRET_ENV_NAMES) {
      const slug = envName.toLowerCase().replaceAll("_", "-");
      secrets[envName] = new secretsmanager.Secret(this, `Secret-${slug}`, {
        secretName: `rehearsal/${config.environment}/${slug}`,
        description: `${envName}（中身は後から人が入れる。docs/deploy.md）`,
        // 空の値で作る。ECS は "value" 欄を環境変数に入れ、空なら API・pipeline は未設定として扱う
        secretStringValue: SecretValue.unsafePlainText(JSON.stringify({ [SECRET_FIELD]: "" })),
        removalPolicy,
      });
    }
    this.secrets = secrets;
  }
}
