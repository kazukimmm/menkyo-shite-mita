// CDK が使う環境変数（AWS_ACCOUNT_ID / AWS_REGION）を読む。
// 空欄なら、アカウントに依存しないスタックとして合成だけできる。

export interface DeployEnv {
  account: string | undefined;
  region: string;
  unset: string[];
}

const DEFAULT_REGION = "ap-northeast-1";

export function readDeployEnv(env: Record<string, string | undefined>): DeployEnv {
  const account = env.AWS_ACCOUNT_ID?.trim() || undefined;
  const region = env.AWS_REGION?.trim() || undefined;
  const unset: string[] = [];
  if (!account) unset.push("AWS_ACCOUNT_ID");
  if (!region) unset.push("AWS_REGION");
  return { account, region: region ?? DEFAULT_REGION, unset };
}
