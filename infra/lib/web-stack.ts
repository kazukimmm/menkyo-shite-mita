import { Annotations, CfnOutput, Stack, type StackProps } from "aws-cdk-lib";
import * as acm from "aws-cdk-lib/aws-certificatemanager";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as s3 from "aws-cdk-lib/aws-s3";
import type { Construct } from "constructs";

import { hasCustomDomain, type InfraConfig } from "./config.js";
import { meshPrefix, type DataStack } from "./data-stack.js";
import type { ApiStack } from "./api-stack.js";

export interface WebStackProps extends StackProps {
  config: InfraConfig;
  data: DataStack;
  api: ApiStack;
}

/** 画面がメッシュの GeoJSON を読む URL の頭（VITE_MESH_GEOJSON_URL=/data/mesh/all.geojson） */
export const MESH_PATH = "/data/mesh/";

/** /data/mesh/<名前> を data バケットの <地域>/build/mesh/<名前> に置き換える CloudFront Function */
export function meshRewriteCode(region: string): string {
  const target = `/${meshPrefix(region)}`;
  return [
    "function handler(event) {",
    "  var request = event.request;",
    `  request.uri = '${target}' + request.uri.substring(${MESH_PATH.length});`,
    "  return request;",
    "}",
  ].join("\n");
}

/**
 * 画面の配信：CloudFront
 * - 既定：web バケット（画面。ハッシュでページを切り替えるので index.html だけで足りる）
 * - /api/*：内部の ALB（VPC オリジン）。キャッシュしない
 * - /data/mesh/*：data バケットのメッシュ（GeoJSON）。ほかの置き場は読めない（DataStack のバケットポリシー）
 * バケットはどちらも公開しない（OAC で CloudFront からだけ読む）。
 */
export class WebStack extends Stack {
  readonly distribution: cloudfront.Distribution;

  constructor(scope: Construct, id: string, props: WebStackProps) {
    super(scope, id, props);
    const { config, data, api } = props;

    // バケットは DataStack のもの。ここで読み直すのは、バケットポリシーを DataStack 側に置いて
    // スタックの循環（Data → Web → Data）を避けるため
    const webBucket = s3.Bucket.fromBucketAttributes(this, "WebBucket", {
      bucketArn: data.webBucket.bucketArn,
      bucketRegionalDomainName: data.webBucket.bucketRegionalDomainName,
    });
    const dataBucket = s3.Bucket.fromBucketAttributes(this, "DataBucket", {
      bucketArn: data.dataBucket.bucketArn,
      bucketRegionalDomainName: data.dataBucket.bucketRegionalDomainName,
    });
    const s3Origin = (bucket: s3.IBucket) =>
      origins.S3BucketOrigin.withOriginAccessControl(bucket, {
        originAccessLevels: [cloudfront.AccessLevel.READ],
      });

    const meshRewrite = new cloudfront.Function(this, "MeshPath", {
      code: cloudfront.FunctionCode.fromInline(meshRewriteCode(config.app.region)),
      runtime: cloudfront.FunctionRuntime.JS_2_0,
      comment: "/data/mesh/* を pipeline の置き場のメッシュに向ける",
    });

    const custom = hasCustomDomain(config);
    this.distribution = new cloudfront.Distribution(this, "Cdn", {
      comment: `免許返納リハーサル（${config.environment}）`,
      defaultRootObject: "index.html",
      priceClass: cloudfront.PriceClass.PRICE_CLASS_200,
      httpVersion: cloudfront.HttpVersion.HTTP2_AND_3,
      ...(custom
        ? {
            domainNames: [config.domainName],
            certificate: acm.Certificate.fromCertificateArn(this, "Certificate", config.certificateArn),
            minimumProtocolVersion: cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
          }
        : {}),
      defaultBehavior: {
        origin: s3Origin(webBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        cachePolicy: cloudfront.CachePolicy.CACHING_OPTIMIZED,
        compress: true,
      },
      additionalBehaviors: {
        "/api/*": {
          origin: origins.VpcOrigin.withApplicationLoadBalancer(api.loadBalancer, {
            protocolPolicy: cloudfront.OriginProtocolPolicy.HTTP_ONLY,
            httpPort: 80,
          }),
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
          allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
          cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
          originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
        },
        [`${MESH_PATH}*`]: {
          origin: s3Origin(dataBucket),
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
          cachePolicy: cloudfront.CachePolicy.CACHING_OPTIMIZED,
          compress: true,
          functionAssociations: [
            { function: meshRewrite, eventType: cloudfront.FunctionEventType.VIEWER_REQUEST },
          ],
        },
      },
    });

    // バケットポリシーは DataStack 側で「同じアカウントの CloudFront だけ」に絞って付けている
    Annotations.of(this.distribution).acknowledgeWarning(
      "@aws-cdk/aws-cloudfront-origins:updateImportedBucketPolicyOac",
      "バケットポリシーは DataStack で付けている",
    );

    new CfnOutput(this, "SiteUrl", {
      value: custom ? `https://${config.domainName}` : `https://${this.distribution.distributionDomainName}`,
      description: "画面の URL（VITE_API_BASE_URL もこの URL）",
    });
    new CfnOutput(this, "DistributionId", { value: this.distribution.distributionId });
    new CfnOutput(this, "WebBucketName", { value: data.webBucket.bucketName });
  }
}
