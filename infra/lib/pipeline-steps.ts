// Step Functions で順に動かす pipeline のコマンド（pipeline/src/rehearsal_pipeline/steps/run.py の STEPS と同じ順）。
// pipeline/tests/test_infra_steps.py が、ここに全部のコマンドが並んでいるかを確かめる。

export interface PipelineState {
  /** Step Functions の状態の名前 */
  name: string;
  /** コンテナに渡すコマンド */
  command: string[];
}

const SINGLE_STEPS = [
  "fetch-gtfs",
  "validate-gtfs",
  "fetch-osm",
  "build-dem",
  "fetch-municipalities",
  "fetch-mesh-population",
  "extract-places",
  "load-support-rules",
] as const;

/**
 * build-otp-graph と compute-mesh は1つのタスクで動かす。
 * compute-mesh は OTP に問い合わせるので、同じタスクの中でグラフを作り、
 * そのまま OTP を起動してから計算する（タスクを分けると OTP の置き場所が要る）。
 */
export function pipelineStates(region: string): PipelineState[] {
  const r = ["--region", region];
  return [
    ...SINGLE_STEPS.map((step) => ({ name: step, command: ["rehearsal-pipeline", step, ...r] })),
    {
      name: "build-otp-graph+compute-mesh",
      command: [
        "sh",
        "-c",
        [
          `rehearsal-pipeline build-otp-graph --region ${region} --runner java`,
          `rehearsal-pipeline otp up --runner java --region ${region}`,
          `ROUTING_ENGINE=otp OTP_URL=http://127.0.0.1:8080 rehearsal-pipeline compute-mesh --region ${region}`,
        ].join(" && "),
      ],
    },
    { name: "build-demo", command: ["rehearsal-pipeline", "build-demo", ...r] },
  ];
}
