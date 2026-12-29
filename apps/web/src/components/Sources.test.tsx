import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { RehearsalApi } from "../api/port";
import { Sources } from "./Sources";

afterEach(cleanup);

const show = (is_sample: boolean) => {
  const feeds = vi.fn(async () => [{ id: "a", name: "a", status: "used", valid_from: null, valid_to: null, is_sample }]);
  render(<Sources api={{ feeds } as unknown as RehearsalApi} mapKind="maplibre" />);
  return feeds;
};

it("架空の町を使っているときだけ「架空です」と書く", async () => {
  show(true);
  expect(await screen.findByText(/すべて架空です/)).toBeTruthy();
});

it("本物の地域のデータのときは「架空」と書かない", async () => {
  const feeds = show(false);
  await vi.waitFor(() => expect(feeds).toHaveBeenCalled());
  await Promise.resolve();
  expect(screen.queryByText(/架空/)).toBeNull();
});
