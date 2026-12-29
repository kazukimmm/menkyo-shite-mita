// 画面で使う絵。端末ごとに見た目が変わる絵文字は使わず、自前の図形で描く。意味は必ず隣の文字で書く。

import type { ReactNode } from "react";

import type { PlaceCategory } from "../reasons";

export type IconName =
  | PlaceCategory
  | "home"
  | "bus"
  | "train"
  | "taxi"
  | "family"
  | "walk"
  | "wait"
  | "yen"
  | "calendar"
  | "pin"
  | "map"
  | "print"
  | "edit"
  | "skip"
  | "plus"
  | "play";

const ink = "#2b2622";

const SHAPES: Record<IconName, ReactNode> = {
  hospital: (
    <>
      <rect x="6" y="12" width="36" height="30" rx="4" fill="#fff" stroke={ink} />
      <path d="M24 17v14M17 24h14" stroke="#d23c3c" strokeWidth="6" />
      <path d="M20 42v-6h8v6" fill="#bfe0f5" stroke={ink} />
    </>
  ),
  clinic: (
    <>
      <path d="M12 6v12a9 9 0 0 0 18 0V6" fill="none" stroke={ink} strokeWidth="3.5" />
      <path d="M21 27v5a8 8 0 0 0 16 0v-4" fill="none" stroke={ink} strokeWidth="3.5" />
      <circle cx="37" cy="24" r="5" fill="#5bb0de" stroke={ink} />
    </>
  ),
  supermarket: (
    <>
      <path d="M7 18h34l-4 22H11z" fill="#f7c948" stroke={ink} />
      <path d="M15 18l7-11M33 18L26 7" stroke={ink} strokeWidth="3" />
      <path d="M18 25v9M24 25v9M30 25v9" stroke={ink} />
    </>
  ),
  pharmacy: (
    <>
      <rect x="5" y="17" width="38" height="15" rx="7.5" fill="#fff" stroke={ink} transform="rotate(-35 24 24.5)" />
      <path d="M24 24.5 38 14.7a7.5 7.5 0 0 1 2 10.5l-10 8z" fill="#ef8354" stroke={ink} />
    </>
  ),
  city_office: (
    <>
      <path d="M5 18 24 7l19 11z" fill="#8fbf9f" stroke={ink} />
      <path d="M8 40h32M11 20v18M20 20v18M28 20v18M37 20v18" stroke={ink} strokeWidth="3.5" />
    </>
  ),
  community_center: (
    <>
      <path d="M4 20 24 8l20 12z" fill="#6fa8c9" stroke={ink} />
      <path d="M8 20h32v21H8z" fill="#fff" stroke={ink} />
      <path d="M20 41V30h8v11" fill="#c98f5a" stroke={ink} />
      <path d="M12 25h6M30 25h6M12 33h4M32 33h4" stroke={ink} strokeWidth="3" />
    </>
  ),
  senior_center: (
    <>
      <path d="M9 18h26v13a9 9 0 0 1-9 9h-8a9 9 0 0 1-9-9z" fill="#fff" stroke={ink} />
      <path d="M9 24h26v7a9 9 0 0 1-9 9h-8a9 9 0 0 1-9-9z" fill="#8fbf6a" stroke={ink} />
      <path d="M17 13c-3-3 3-4 0-8M27 13c-3-3 3-4 0-8" fill="none" stroke={ink} strokeWidth="3" />
    </>
  ),
  other: <circle cx="24" cy="24" r="14" fill="#f7c948" stroke={ink} />,
  home: (
    <>
      <path d="M10 22v19h28V22" fill="#fff" stroke={ink} />
      <path d="M5 24 24 8l19 16" fill="#ef8354" stroke={ink} strokeWidth="3" />
      <path d="M20 41V29h8v12" fill="#c98f5a" stroke={ink} />
    </>
  ),
  bus: (
    <>
      <rect x="5" y="10" width="38" height="27" rx="5" fill="#2f8f6b" stroke={ink} />
      <path d="M9 15h13v9H9zM26 15h13v9H26z" fill="#dff3fb" stroke={ink} />
      <circle cx="14" cy="38" r="4.5" fill={ink} />
      <circle cx="34" cy="38" r="4.5" fill={ink} />
    </>
  ),
  train: (
    <>
      <path d="M24 9V4M18 4h12" stroke={ink} />
      <rect x="6" y="9" width="36" height="28" rx="5" fill="#c9583f" stroke={ink} />
      <path d="M11 15h11v9H11zM26 15h11v9H26z" fill="#dff3fb" stroke={ink} />
      <path d="M4 42h40" stroke={ink} strokeWidth="3" />
    </>
  ),
  taxi: (
    <>
      <path d="M18 14h12v-5H18z" fill="#fff" stroke={ink} />
      <path d="M5 27l7-2 4-11h16l5 11 6 2v10H5z" fill="#f7c948" stroke={ink} />
      <path d="M17 25l2-7h5v7zM27 25v-7h4l3 7z" fill="#dff3fb" stroke={ink} />
      <circle cx="14" cy="38" r="4.5" fill={ink} />
      <circle cx="34" cy="38" r="4.5" fill={ink} />
    </>
  ),
  family: (
    <>
      <circle cx="16" cy="15" r="7" fill="#f3c9a5" stroke={ink} />
      <circle cx="33" cy="18" r="6" fill="#f3c9a5" stroke={ink} />
      <path d="M5 41c0-10 4-16 11-16s11 6 11 16z" fill="#5bb0de" stroke={ink} />
      <path d="M25 41c0-8 2-14 8-14s10 6 10 14z" fill="#ef8354" stroke={ink} />
    </>
  ),
  walk: (
    <>
      <circle cx="26" cy="8" r="5" fill="#f3c9a5" stroke={ink} />
      <path d="M25 15l-3 13 8 6 2 9M22 28l-5 14M24 17l-9 7M26 17l8 7" fill="none" stroke={ink} strokeWidth="4" />
    </>
  ),
  wait: (
    <>
      <circle cx="24" cy="25" r="17" fill="#fff" stroke={ink} strokeWidth="3" />
      <path d="M24 15v11l7 4" fill="none" stroke={ink} strokeWidth="3.5" />
    </>
  ),
  yen: (
    <>
      <circle cx="24" cy="24" r="18" fill="#f7c948" stroke={ink} strokeWidth="3" />
      <path d="M16 13l8 11 8-11M24 24v12M17 25h14M17 31h14" fill="none" stroke={ink} strokeWidth="3" />
    </>
  ),
  calendar: (
    <>
      <rect x="6" y="10" width="36" height="32" rx="4" fill="#fff" stroke={ink} />
      <path d="M6 19V14a4 4 0 0 1 4-4h28a4 4 0 0 1 4 4v5z" fill="#ef8354" stroke={ink} />
      <path d="M15 6v8M33 6v8" stroke={ink} strokeWidth="3" />
      <path d="M13 26h5M22 26h5M31 26h4M13 34h5M22 34h5" stroke={ink} strokeWidth="4" />
    </>
  ),
  pin: (
    <>
      <path d="M24 44C14 31 10 25 10 19a14 14 0 0 1 28 0c0 6-4 12-14 25z" fill="#ef8354" stroke={ink} />
      <circle cx="24" cy="19" r="5" fill="#fff" stroke={ink} />
    </>
  ),
  map: (
    <>
      <path d="M5 12l12-5 14 5 12-5v29l-12 5-14-5-12 5z" fill="#dff0dd" stroke={ink} />
      <path d="M17 7v29M31 12v29" stroke={ink} />
      <path d="M9 30c8-10 14 4 28-12" fill="none" stroke="#d23c3c" strokeWidth="3" />
    </>
  ),
  print: (
    <>
      <path d="M13 17V6h22v11" fill="#fff" stroke={ink} />
      <rect x="5" y="17" width="38" height="17" rx="3" fill="#cfd8dc" stroke={ink} />
      <path d="M13 28h22v14H13z" fill="#fff" stroke={ink} />
    </>
  ),
  edit: <path d="M8 40l3-11L32 8l8 8-21 21z" fill="none" stroke="currentColor" strokeWidth="4" />,
  skip: (
    <>
      <path d="M12 23v18h24V23" fill="#fff" stroke={ink} />
      <path d="M6 25 24 10l18 15" fill="#b9c4c9" stroke={ink} strokeWidth="3" />
      <path d="M19 29l10 9M29 29l-10 9" stroke={ink} strokeWidth="3" />
    </>
  ),
  plus: <path d="M24 9v30M9 24h30" stroke="currentColor" strokeWidth="6" />,
  play: <path d="M14 8l26 16-26 16z" fill="currentColor" stroke="currentColor" />,
};

export function Icon({ name, size = 32 }: { name: IconName; size?: number }) {
  return (
    <svg
      className="icon"
      viewBox="0 0 48 48"
      width={size}
      height={size}
      fill="none"
      strokeWidth="2.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {SHAPES[name]}
    </svg>
  );
}
