// 数・時刻・金額の書き方。時刻は API が地域の時刻（+09:00 など）で返すので、文字のまま切り出す。

export function hhmm(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = /T(\d{2}):(\d{2})/.exec(iso);
  return m ? `${m[1]}:${m[2]}` : "";
}

/** "2027-01-18" → "1月18日" */
export function monthDay(date: string): string {
  const [, m, d] = date.split("-");
  return `${Number(m)}月${Number(d)}日`;
}

export function yen(value: number): string {
  const sign = value < 0 ? "−" : "";
  return `${sign}${Math.abs(Math.round(value)).toLocaleString("ja-JP")}円`;
}

export function minutes(value: number): string {
  const total = Math.round(value);
  if (total < 60) return `${total}分`;
  const rest = total % 60;
  return `${Math.floor(total / 60)}時間${rest ? `${rest}分` : ""}`;
}

export function meters(value: number): string {
  if (value >= 1000) return `${(value / 1000).toFixed(1)}km`;
  return `${Math.round(value / 10) * 10}m`;
}

/** ISO の時刻 → その日の 0 時からの分 */
export function minuteOfDay(iso: string): number {
  const m = /T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(iso);
  if (!m) return 0;
  return Number(m[1]) * 60 + Number(m[2]) + Number(m[3] ?? 0) / 60;
}

export function clockText(minuteOfDayValue: number): string {
  const total = Math.max(0, Math.round(minuteOfDayValue));
  const h = Math.floor(total / 60);
  const m = total % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}
