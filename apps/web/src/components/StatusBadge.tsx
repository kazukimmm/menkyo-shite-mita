import { STATUS_LABEL, type Status } from "../reasons";

/** 状態を色と文字と記号で出す（色だけに頼らない） */
export function StatusBadge({ status, large = false }: { status: Status; large?: boolean }) {
  const s = STATUS_LABEL[status];
  return (
    <span
      className={`status-badge${large ? " status-badge--large" : ""}`}
      style={{ color: s.color, background: s.background, borderColor: s.color }}
      title={s.detail}
    >
      <span aria-hidden="true">{s.mark} </span>
      {s.text}
    </span>
  );
}
