import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { RehearsalProgress } from "../api/jobs";
import { CalcProgress, MSG_SLOW, progressText } from "./CalcProgress";

const running: RehearsalProgress = {
  status: "running",
  position: null,
  done: 3,
  total: 9,
  percent: 32,
  offline: false,
};

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("計算の進み具合", () => {
  it("順番待ち・調べた数・通信切れを文で出す", () => {
    expect(progressText({ ...running, status: "waiting", position: 4 })).toBe("順番待ち 4番目");
    expect(progressText(running)).toBe("行き先を調べています（3/9）");
    expect(progressText({ ...running, offline: true })).toContain("通信が切れました");
  });

  it("バーを出し、30秒を超えたら混み合っていると伝える", () => {
    render(<CalcProgress progress={running} />);
    expect(screen.getByRole("progressbar", { name: "計算の進み具合" }).getAttribute("value")).toBe("32");
    act(() => vi.advanceTimersByTime(29_000));
    expect(screen.queryByText(MSG_SLOW)).toBeNull();
    act(() => vi.advanceTimersByTime(2_000));
    expect(screen.getByText(MSG_SLOW)).toBeTruthy();
  });
});
