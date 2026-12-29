import { sampleNotice, type Assumptions } from "../api/client";

/** 偽物やサンプルデータで計算した結果のとき、画面の上に「サンプルデータで表示中」などの帯を出す */
export function SampleNotice({ assumptions }: { assumptions: Assumptions }) {
  const notice = sampleNotice(assumptions);
  if (!notice) return null;
  return (
    <p role="status" className="sample-banner">
      <strong>{notice}</strong>
    </p>
  );
}

/** 結果ではなく画面全体に出す帯（デモモードや見本のメッシュのとき） */
export function SampleBanner({ text }: { text: string }) {
  return (
    <p role="status" className="sample-banner">
      <strong>{text}</strong>
    </p>
  );
}
